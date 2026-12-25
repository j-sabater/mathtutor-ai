"""OpenAICompatibleLLM con respx (sin red real), spec 03 §A1."""

from __future__ import annotations

import json
from typing import Any, Literal, cast

import httpx
import pytest
import respx
from openai import APITimeoutError
from pydantic import BaseModel, ConfigDict

from mathtutor.llm.openai_compatible import STRUCTURED_TIMEOUT_SECONDS, OpenAICompatibleLLM
from mathtutor.llm.protocol import (
    ConversationStreamEvent,
    LLMContentBlock,
    LLMMessage,
    ModelCapabilities,
    ToolSpec,
)

BASE = "https://nim.test/v1"
URL = f"{BASE}/chat/completions"
SECRET = "nvapi-SECRET-KEY"


class _Out(BaseModel):
    value: int


def _caps(json_schema: bool = True) -> ModelCapabilities:
    return ModelCapabilities(tools=True, json_schema=json_schema, vision=False, context_tokens=8000)


def _llm(
    sleeps: list[float],
    *,
    json_schema: bool = True,
    key: str = SECRET,
    provider: Literal["nvidia", "lmstudio"] = "nvidia",
) -> OpenAICompatibleLLM:
    async def sleep(s: float) -> None:
        sleeps.append(s)

    return OpenAICompatibleLLM(
        provider=provider,
        base_url=BASE,
        api_key=key,
        model="m",
        rpm=None,
        capabilities=_caps(json_schema),
        http_client=httpx.AsyncClient(),
        sleep=sleep,
    )


def _sse(chunks: list[dict[str, Any]]) -> httpx.Response:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def _chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def _usage_chunk() -> dict[str, Any]:
    return {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
    }


async def _run(
    llm: OpenAICompatibleLLM, tools: list[ToolSpec] | None = None
) -> list[ConversationStreamEvent]:
    return [
        e
        async for e in llm.stream_turn(
            system="s",
            messages=[LLMMessage(role="user", content="hola")],
            tools=tools or [],
            temperature=0.3,
        )
    ]


def _completion(content: str, finish: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {"role": "assistant", "content": content},
                }
            ],
        },
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_streamed_text_then_message_end_with_usage() -> None:
    with respx.mock:
        respx.post(URL).mock(
            return_value=_sse(
                [
                    _chunk({"role": "assistant", "content": "Ho"}),
                    _chunk({"content": "la"}),
                    _chunk({}, "stop"),
                    _usage_chunk(),
                ]
            )
        )
        events = await _run(_llm([]))
    assert [e.type for e in events] == ["text_delta", "text_delta", "message_end"]
    assert [e.text for e in events[:2]] == ["Ho", "la"]
    assert events[-1].usage is not None
    assert (events[-1].usage.input_tokens, events[-1].usage.output_tokens) == (7, 3)


def _tc(index: int, **fn: str) -> dict[str, Any]:
    d: dict[str, Any] = {"index": index, "function": fn}
    return d


@pytest.mark.unit
@pytest.mark.asyncio
async def test_two_tool_calls_merged_by_index() -> None:
    chunks = [
        _chunk(
            {
                "tool_calls": [
                    {**_tc(0, name="a", arguments='{"x":'), "id": "i0", "type": "function"}
                ]
            }
        ),
        _chunk(
            {"tool_calls": [{**_tc(1, name="b", arguments='{"y"'), "id": "i1", "type": "function"}]}
        ),
        _chunk({"tool_calls": [_tc(0, arguments=" 1}")]}),
        _chunk({"tool_calls": [_tc(1, arguments=": 2}")]}),
        _chunk({}, "tool_calls"),
    ]
    with respx.mock:
        respx.post(URL).mock(return_value=_sse(chunks))
        events = await _run(_llm([]), [ToolSpec(name="a", description="d", input_schema={})])
    calls = [e.tool_call for e in events if e.type == "tool_call"]
    assert [(c.id, c.name, c.input) for c in calls if c] == [
        ("i0", "a", {"x": 1}),
        ("i1", "b", {"y": 2}),
    ]
    assert events[-1].type == "message_end"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_invalid_json_arguments_marked() -> None:
    chunks = [
        _chunk(
            {
                "tool_calls": [
                    {**_tc(0, name="a", arguments="{not json"), "id": "i0", "type": "function"}
                ]
            }
        ),
        _chunk({}, "tool_calls"),
    ]
    with respx.mock:
        respx.post(URL).mock(return_value=_sse(chunks))
        events = await _run(_llm([]))
    call = events[0].tool_call
    assert call is not None and call.input == {"__invalid_json__": "{not json"}


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finish", "code"), [("length", "TRUNCATED"), ("content_filter", "REFUSED")]
)
async def test_finish_reason_errors(finish: str, code: str) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_sse([_chunk({"content": "x"}, finish)]))
        events = await _run(_llm([]))
    assert events[-1].type == "error"
    assert events[-1].error is not None and events[-1].error.code == code


@pytest.mark.unit
@pytest.mark.asyncio
async def test_429_retry_after_then_success() -> None:
    sleeps: list[float] = []
    with respx.mock:
        respx.post(URL).mock(
            side_effect=[
                httpx.Response(
                    429, headers={"Retry-After": "2"}, json={"error": {"message": "slow"}}
                ),
                _sse([_chunk({"content": "ok"}, "stop")]),
            ]
        )
        events = await _run(_llm(sleeps))
    assert sleeps == [2]
    assert events[0].text == "ok"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_four_429_is_rate_limited() -> None:
    sleeps: list[float] = []
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(429, json={"error": {"message": "slow"}}))
        events = await _run(_llm(sleeps))
    assert len(sleeps) == 3
    assert events[-1].error is not None and events[-1].error.code == "RATE_LIMITED"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_connection_errors_are_unavailable_in_spanish_without_key() -> None:
    sleeps: list[float] = []
    with respx.mock:
        route = respx.post(URL).mock(side_effect=httpx.ConnectError("boom"))
        events = await _run(_llm(sleeps))
    assert route.call_count == 4
    err = events[-1].error
    assert err is not None and err.code == "UNAVAILABLE" and err.recoverable
    assert err.message.startswith("No se pudo conectar con NVIDIA")
    assert SECRET not in err.message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_missing_nvidia_key_is_not_configured() -> None:
    events = await _run(_llm([], key=""))
    assert events[-1].error is not None and events[-1].error.code == "NOT_CONFIGURED"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_with_json_schema_sends_response_format() -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_completion('{"value": 3}'))
        result = await _llm([]).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
        )
    body = json.loads(route.calls[0].request.content)
    assert body["response_format"]["type"] == "json_schema"
    assert result.unwrap() == _Out(value=3)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_without_json_schema_puts_schema_in_prompt() -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_completion('{"value": 3}'))
        await _llm([], json_schema=False).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
        )
    body = json.loads(route.calls[0].request.content)
    assert "response_format" not in body
    assert '"value"' in body["messages"][0]["content"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_retries_with_validation_error_then_succeeds() -> None:
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                _completion("nope"),
                _completion('{"value": "x"}'),
                _completion('{"value": 5}'),
            ]
        )
        result = await _llm([]).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
        )
    assert result.unwrap() == _Out(value=5)
    second = json.loads(route.calls[1].request.content)
    assert "validación" in second["messages"][-1]["content"]
    assert "Error de validación" in second["messages"][-1]["content"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_three_invalid_is_invalid_output() -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_completion("nope"))
        result = await _llm([]).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
        )
    assert result.failure().code == "INVALID_OUTPUT"


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 404, 422])
async def test_4xx_is_invalid_request(status: int) -> None:
    with respx.mock:
        route = respx.post(URL).mock(
            return_value=httpx.Response(status, json={"error": {"message": "bad"}})
        )
        events = await _run(_llm([]))
    assert route.call_count == 1
    err = events[-1].error
    assert err is not None and err.code == "INVALID_REQUEST" and not err.recoverable


@pytest.mark.unit
@pytest.mark.asyncio
async def test_sse_error_event_mid_stream_is_error_event() -> None:
    body = (
        f"data: {json.dumps(_chunk({'content': 'a'}))}\n\n"
        'data: {"error": {"message": "overloaded"}}\n\n'
    )
    with respx.mock:
        respx.post(URL).mock(
            return_value=httpx.Response(
                200, content=body.encode(), headers={"content-type": "text/event-stream"}
            )
        )
        events = await _run(_llm([]))
    assert events[0].type == "text_delta"
    assert events[-1].type == "error"
    assert events[-1].error is not None and events[-1].error.code == "UNAVAILABLE"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_max_tokens_reaches_request_body() -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_sse([_chunk({"content": "x"}, "stop")]))
        async for _ in _llm([]).stream_turn(
            system="s",
            messages=[LLMMessage(role="user", content="h")],
            tools=[],
            temperature=0.3,
            max_tokens=77,
        ):
            pass
        assert json.loads(route.calls[0].request.content)["max_tokens"] == 77
    with respx.mock:
        route2 = respx.post(URL).mock(return_value=_completion('{"value": 1}'))
        await _llm([]).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
            max_tokens=55,
        )
        assert json.loads(route2.calls[0].request.content)["max_tokens"] == 55


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_empty_choices_is_invalid_output() -> None:
    empty = httpx.Response(
        200,
        json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": []},
    )
    with respx.mock:
        respx.post(URL).mock(return_value=empty)
        result = await _llm([]).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Out,
            temperature=0.0,
        )
    assert result.failure().code == "INVALID_OUTPUT"


async def _estructurada(llm: OpenAICompatibleLLM) -> Any:
    return await llm.generate_structured(
        system="s",
        content=[LLMContentBlock(type="text", text="q")],
        schema=_Out,
        temperature=0.0,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_turns_reasoning_off_on_nvidia_only() -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_completion('{"value": 3}'))
        await _estructurada(_llm([]))
        await _estructurada(_llm([], provider="lmstudio"))
    nvidia, lmstudio = (json.loads(c.request.content) for c in route.calls)
    assert nvidia["chat_template_kwargs"] == {"enable_thinking": False}
    assert "chat_template_kwargs" not in lmstudio


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_drops_reasoning_switch_when_model_rejects_it() -> None:
    llm = _llm([])
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                httpx.Response(400, json={"error": {"message": "unknown field"}}),
                _completion('{"value": 3}'),
                _completion('{"value": 4}'),
            ]
        )
        assert (await _estructurada(llm)).unwrap() == _Out(value=3)
        assert (await _estructurada(llm)).unwrap() == _Out(value=4)
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert ["chat_template_kwargs" in b for b in bodies] == [True, False, False]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_slow_response_fails_without_retrying(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    llm = _llm(sleeps)
    timeouts: list[Any] = []

    async def lento(**kwargs: Any) -> Any:
        timeouts.append(kwargs.get("timeout"))
        raise APITimeoutError(request=cast(Any, httpx.Request("POST", URL)))

    monkeypatch.setattr(llm._client.chat.completions, "create", lento)
    err = (await _estructurada(llm)).failure()
    assert err.code == "UNAVAILABLE" and err.recoverable
    assert "tardó demasiado" in err.message
    assert timeouts == [STRUCTURED_TIMEOUT_SECONDS] and sleeps == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_repairs_echoed_schema_without_another_request() -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_completion('{"$defs": {}, "value": 3}'))
        result = await _estructurada(_llm([], json_schema=False))
    assert result.unwrap() == _Out(value=3)
    assert route.call_count == 1
    assert (
        "no repitas el esquema"
        in json.loads(route.calls[0].request.content)["messages"][0]["content"]
    )


class _Anidada(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[_Estricta]


class _Estricta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "texto",
    [
        '{"items": [{"value": 3}], "referencia_id": null}',
        '{"items": [{"value": 3, "nota": "x"}], "$defs": {}}',
    ],
)
async def test_structured_ignores_extra_fields(texto: str) -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_completion(texto))
        result = await _llm([], json_schema=False).generate_structured(
            system="s",
            content=[LLMContentBlock(type="text", text="q")],
            schema=_Anidada,
            temperature=0.0,
        )
    assert result.unwrap() == _Anidada(items=[_Estricta(value=3)])
    assert route.call_count == 1
