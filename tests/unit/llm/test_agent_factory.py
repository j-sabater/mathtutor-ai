"""AgentLLMFactory (spec 03 §A1.5 + §A12)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from pydantic import BaseModel, SecretStr
from returns.result import Failure, Success

from mathtutor.core.config import Settings
from mathtutor.llm.agent_factory import AgentLLMFactory, ModelRef
from mathtutor.llm.fake import FakeAgentLLM
from mathtutor.llm.openai_compatible import OpenAICompatibleLLM

NV = "https://nim.test/v1"
LM = "http://lm.test/v1"


class _Out(BaseModel):
    value: int


def _settings(**over: Any) -> Settings:
    base: dict[str, Any] = {
        "llm_provider": "nvidia",
        "nvidia_base_url": NV,
        "lmstudio_base_url": LM,
        "nvidia_api_key": SecretStr("k"),
        "llm_model_chat": "chat-m",
        "llm_model_vision": "vis-m",
        "llm_context_tokens": 4000,
        "app_env": "test",
    }
    base.update(over)
    return Settings(_env_file=None).model_copy(update=base)


def _factory(settings: Settings | None = None) -> AgentLLMFactory:
    return AgentLLMFactory(settings or _settings(), http_client=httpx.AsyncClient())


def _completion(message: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        },
    )


@pytest.mark.unit
def test_adapters_are_cached_per_provider_and_model() -> None:
    f = _factory()
    assert f.for_role("chat") is f.for_role("chat")
    assert f.for_role("chat") is not f.for_role("vision")
    assert isinstance(f.for_role("chat"), OpenAICompatibleLLM)


@pytest.mark.unit
def test_same_model_for_both_roles_shares_adapter() -> None:
    f = _factory(_settings(llm_model_vision="chat-m"))
    assert f.for_role("chat") is f.for_role("vision")


@pytest.mark.unit
def test_with_models_returns_copy_and_does_not_mutate_original() -> None:
    f = _factory()
    g = f.with_models(chat=ModelRef(provider="lmstudio", model="local"))
    assert g is not f
    assert g.for_role("chat") is not f.for_role("chat")
    # vision sin cambios: mismo adaptador cacheado
    assert g.for_role("vision") is f.for_role("vision")
    # el original sigue apuntando al modelo de ajustes
    assert f.for_role("chat") is f.for_role("chat")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_not_configured_adapter_yields_error_on_every_call() -> None:
    f = _factory(_settings(llm_model_chat=None))
    llm = f.for_role("chat")
    events = [e async for e in llm.stream_turn(system="s", messages=[], tools=[], temperature=0.0)]
    assert [e.type for e in events] == ["error"]
    assert events[0].error is not None
    assert events[0].error.code == "NOT_CONFIGURED"
    assert events[0].error.message.startswith("Elige un modelo en Ajustes")
    assert "LLM_MODEL_CHAT" in events[0].error.message
    result = await llm.generate_structured(system="s", content=[], schema=_Out, temperature=0.0)
    assert isinstance(result, Failure)
    assert result.failure().code == "NOT_CONFIGURED"
    probe = await f.probe("chat")
    assert isinstance(probe, Failure)
    assert probe.failure().code == "NOT_CONFIGURED"


@pytest.mark.unit
def test_override_refused_outside_test_env() -> None:
    f = _factory(_settings(llm_override="fake:x.json", app_env="development"))
    with pytest.raises(RuntimeError, match="MATHTUTOR_LLM"):
        f.for_role("chat")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_override_loads_fake_script_in_test_env(tmp_path: Path) -> None:
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"turns": [{"text": "hola"}]}), encoding="utf-8")
    f = _factory(_settings(llm_override=f"fake:{script}"))
    llm = f.for_role("chat")
    assert isinstance(llm, FakeAgentLLM)
    assert f.for_role("vision") is llm
    events = [e async for e in llm.stream_turn(system="s", messages=[], tools=[], temperature=0)]
    assert events[0].text == "hola"
    probe = await f.probe("chat")
    assert isinstance(probe, Success)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_is_lazy_cached_and_applied_to_adapter() -> None:
    f = _factory()
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        if "tools" in body:
            return _completion(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "t",
                            "type": "function",
                            "function": {"name": "get_number", "arguments": "{}"},
                        }
                    ],
                }
            )
        if "response_format" in body:
            return _completion({"role": "assistant", "content": '{"value": 1}'})
        return _completion({"role": "assistant", "content": "7"})

    with respx.mock:
        respx.post(f"{NV}/chat/completions").mock(side_effect=handle)
        first = await f.probe("chat")
        second = await f.probe("chat")
    assert isinstance(first, Success)
    assert first.unwrap().context_tokens == 4000
    assert first.unwrap().tools and first.unwrap().vision
    assert second == first
    assert calls == 3  # tres sondas, una sola vez
    assert f.for_role("chat").capabilities == first.unwrap()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_aclose_closes_only_an_owned_http_client() -> None:
    propia = AgentLLMFactory(_settings())
    propia.for_role("chat")  # crea su propio cliente HTTP
    cliente_propio = propia._http  # acceso interno: el cliente no se expone
    assert cliente_propio is not None
    copia = propia.with_models(chat=ModelRef(provider="nvidia", model="otro"))
    await copia.aclose()  # la copia comparte el cliente, no lo posee
    assert not cliente_propio.is_closed
    await propia.aclose()
    assert cliente_propio.is_closed

    inyectado = httpx.AsyncClient()
    ajena = AgentLLMFactory(_settings(), http_client=inyectado)
    ajena.for_role("chat")
    await ajena.aclose()
    assert not inyectado.is_closed
    await inyectado.aclose()
