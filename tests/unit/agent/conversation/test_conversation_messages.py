"""``to_llm_messages``: traducción del checkpoint al ``AgentLLM`` (spec 03 §A1.5)."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import tool_call

from mathtutor.agent.conversation.messages import to_llm_messages

pytestmark = pytest.mark.unit


def test_skips_ai_message_without_text_or_tool_calls() -> None:
    mensajes = [
        HumanMessage(content="Hola"),
        AIMessage(content=""),
        AIMessage(content="   "),
        HumanMessage(content="¿Sigues?"),
        AIMessage(content="", tool_calls=[tool_call(name="estado_alumna", args={}, id="k1")]),
        ToolMessage(content="{}", tool_call_id="k1"),
        AIMessage(content="Sí."),
    ]

    out = to_llm_messages(mensajes)

    assert [(m.role, m.content) for m in out] == [
        ("user", "Hola"),
        ("user", "¿Sigues?"),
        ("assistant", ""),
        ("tool", "{}"),
        ("assistant", "Sí."),
    ]
    assert out[2].tool_calls[0].name == "estado_alumna"
