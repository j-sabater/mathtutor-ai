"""Sondas de capacidades (spec 03 §A1.2) con respx; nunca llama a un modelo real."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from returns.result import Failure, Success

from mathtutor.llm.capabilities import probe_capabilities, probe_capabilities_result
from mathtutor.llm.openai_compatible import OpenAICompatibleLLM
from mathtutor.llm.protocol import ModelCapabilities

BASE = "https://nim.test/v1"
URL = f"{BASE}/chat/completions"


def _llm() -> OpenAICompatibleLLM:
    async def sleep(_: float) -> None:
        return None

    return OpenAICompatibleLLM(
        provider="nvidia",
        base_url=BASE,
        api_key="k",
        model="m",
        rpm=None,
        capabilities=ModelCapabilities(
            tools=False, json_schema=False, vision=False, context_tokens=1
        ),
        http_client=httpx.AsyncClient(),
        sleep=sleep,
    )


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


def _kind(request: httpx.Request) -> str:
    body = json.loads(request.content)
    if "tools" in body:
        return "tools"
    if "response_format" in body:
        return "json_schema"
    return "vision"


def _handler(*, tools: bool, schema: bool, vision: bool) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        kind = _kind(request)
        if kind == "tools":
            if not tools:
                return _completion({"role": "assistant", "content": "no"})
            return _completion(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "t1",
                            "type": "function",
                            "function": {"name": "get_number", "arguments": "{}"},
                        }
                    ],
                }
            )
        if kind == "json_schema":
            if not schema:
                return httpx.Response(400, json={"error": {"message": "unsupported"}})
            return _completion({"role": "assistant", "content": '{"value": 3}'})
        body = json.loads(request.content)
        image = body["messages"][-1]["content"][1]["image_url"]["url"]
        assert image.startswith("data:image/png;base64,")
        return _completion({"role": "assistant", "content": "7" if vision else "no veo nada"})

    return handle


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("tools", [True, False])
@pytest.mark.parametrize("schema", [True, False])
@pytest.mark.parametrize("vision", [True, False])
async def test_probe_reports_each_capability(tools: bool, schema: bool, vision: bool) -> None:
    with respx.mock:
        respx.post(URL).mock(side_effect=_handler(tools=tools, schema=schema, vision=vision))
        caps = await probe_capabilities(_llm(), 12345)
    assert caps == ModelCapabilities(
        tools=tools, json_schema=schema, vision=vision, context_tokens=12345
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_invalid_tool_arguments_means_no_tools() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if _kind(request) == "tools":
            return _completion(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "t1",
                            "type": "function",
                            "function": {"name": "get_number", "arguments": "{oops"},
                        }
                    ],
                }
            )
        return _completion({"role": "assistant", "content": "x"})

    with respx.mock:
        respx.post(URL).mock(side_effect=handle)
        caps = await probe_capabilities(_llm(), 1)
    assert caps.tools is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_result_fails_when_provider_unreachable() -> None:
    with respx.mock:
        respx.post(URL).mock(side_effect=httpx.ConnectError("down"))
        result = await probe_capabilities_result(_llm(), 1)
    assert isinstance(result, Failure)
    assert result.failure().code == "UNAVAILABLE"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_probe_result_success_wraps_capabilities() -> None:
    with respx.mock:
        respx.post(URL).mock(side_effect=_handler(tools=True, schema=True, vision=True))
        result = await probe_capabilities_result(_llm(), 7)
    assert isinstance(result, Success)
    assert result.unwrap().context_tokens == 7
