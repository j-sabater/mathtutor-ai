"""FakeAgentLLM (spec 04 §A2.2): emite como el adaptador real y registra las llamadas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel
from returns.result import Failure, Success
from tests.fakes.llm import FakeAgentLLM as ReExported

from mathtutor.llm.fake import FakeAgentLLM, ScriptedTurn
from mathtutor.llm.protocol import (
    ConversationStreamEvent,
    LLMContentBlock,
    LLMError,
    LLMMessage,
    ToolCall,
)


class _Out(BaseModel):
    value: int


def _err(code: str = "UNAVAILABLE") -> LLMError:
    return LLMError(code=code, message="boom", provider="fake", recoverable=True)


async def _run(fake: FakeAgentLLM) -> list[ConversationStreamEvent]:
    return [
        e
        async for e in fake.stream_turn(
            system="s",
            messages=[LLMMessage(role="user", content="hola")],
            tools=[],
            temperature=0.3,
            max_tokens=50,
        )
    ]


@pytest.mark.unit
def test_tests_fakes_reexports_the_same_class() -> None:
    assert ReExported is FakeAgentLLM


@pytest.mark.unit
@pytest.mark.asyncio
async def test_text_is_chunked_in_five_characters_then_message_end() -> None:
    fake = FakeAgentLLM()
    fake.script_turns(ScriptedTurn(text="abcdefghijkl"))
    events = await _run(fake)
    assert [e.type for e in events] == ["text_delta"] * 3 + ["message_end"]
    assert [e.text for e in events[:3]] == ["abcde", "fghij", "kl"]
    assert events[-1].usage is not None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_tool_calls_follow_text_and_turns_replay_in_order() -> None:
    call = ToolCall(id="c1", name="t", input={"a": 1})
    fake = FakeAgentLLM()
    fake.script_turns(ScriptedTurn(text="hi", tool_calls=[call]), ScriptedTurn(text="ok"))
    first = await _run(fake)
    assert [e.type for e in first] == ["text_delta", "tool_call", "message_end"]
    assert first[1].tool_call == call
    second = await _run(fake)
    assert second[0].text == "ok"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_calls_are_recorded_with_max_tokens() -> None:
    fake = FakeAgentLLM()
    fake.script_turns(ScriptedTurn(text="x"))
    fake.script_structured(_Out(value=1))
    await _run(fake)
    await fake.generate_structured(
        system="sys",
        content=[LLMContentBlock(type="text", text="q")],
        schema=_Out,
        temperature=0.0,
        max_tokens=9,
    )
    assert [c.kind for c in fake.calls] == ["stream_turn", "generate_structured"]
    assert fake.calls[0].system == "s"
    assert fake.calls[0].max_tokens == 50
    assert fake.calls[1].max_tokens == 9


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fail_with_makes_next_stream_yield_error_then_recovers() -> None:
    fake = FakeAgentLLM()
    fake.script_turns(ScriptedTurn(text="ok"))
    fake.fail_with(_err(), times=1)
    events = await _run(fake)
    assert [e.type for e in events] == ["error"]
    assert events[0].error == _err()
    assert (await _run(fake))[0].type == "text_delta"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_structured_success_failure_and_fail_with() -> None:
    fake = FakeAgentLLM()
    fake.script_structured(_Out(value=2), _err("INVALID_OUTPUT"))

    async def call() -> object:
        return await fake.generate_structured(system="s", content=[], schema=_Out, temperature=0.0)

    first = await call()
    assert isinstance(first, Success)
    assert first.unwrap() == _Out(value=2)
    second = await call()
    assert isinstance(second, Failure)
    assert second.failure().code == "INVALID_OUTPUT"
    fake.fail_with(_err("RATE_LIMITED"))
    third = await call()
    assert isinstance(third, Failure)
    assert third.failure().code == "RATE_LIMITED"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_exhausted_script_is_an_error_not_a_hang() -> None:
    fake = FakeAgentLLM()
    events = await _run(fake)
    assert events[0].type == "error"
    result = await fake.generate_structured(system="s", content=[], schema=_Out, temperature=0.0)
    assert isinstance(result, Failure)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_from_script_loads_turns_and_structured(tmp_path: Path) -> None:
    path = tmp_path / "script.json"
    path.write_text(
        json.dumps(
            {
                "turns": [
                    {"text": "hola", "tool_calls": [{"id": "1", "name": "t", "input": {"k": 1}}]}
                ],
                "structured": [
                    {"value": 5},
                    {"error": _err("REFUSED").model_dump()},
                ],
            }
        ),
        encoding="utf-8",
    )
    fake = FakeAgentLLM.from_script(path)
    events = await _run(fake)
    assert [e.type for e in events] == ["text_delta", "tool_call", "message_end"]
    ok = await fake.generate_structured(system="s", content=[], schema=_Out, temperature=0.0)
    assert ok == Success(_Out(value=5))
    bad = await fake.generate_structured(system="s", content=[], schema=_Out, temperature=0.0)
    assert isinstance(bad, Failure)
    assert bad.failure().code == "REFUSED"
