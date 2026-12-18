"""``to_llm_messages``: traducción del checkpoint al ``AgentLLM`` (spec 03 §A1.5)."""

from __future__ import annotations

import json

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


def test_orphan_tool_calls_get_synthetic_error_result() -> None:
    """Turno cortado tras ``reason``: la llamada sin resultado no debe envenenar la conversación."""
    mensajes = [
        HumanMessage(content="Registra que falla la cadena"),
        AIMessage(
            content="Voy a mirar.",
            tool_calls=[
                tool_call(name="estado_alumna", args={}, id="k1"),
                tool_call(name="historial", args={}, id="k2"),
            ],
        ),
        ToolMessage(content="{}", tool_call_id="k1"),
        HumanMessage(content="¿Sigues ahí?"),
    ]

    out = to_llm_messages(mensajes)

    assert [m.role for m in out] == ["user", "assistant", "tool", "tool", "user"]
    assert out[2].tool_call_id == "k1" and out[2].content == "{}"
    assert out[3].tool_call_id == "k2"
    assert json.loads(out[3].content) == {
        "code": "INTERRUPTED",
        "message": "Operación interrumpida; no se completó.",
    }


def test_orphan_tool_calls_at_the_end_are_closed() -> None:
    mensajes = [
        HumanMessage(content="Hola"),
        AIMessage(content="", tool_calls=[tool_call(name="estado_alumna", args={}, id="k1")]),
    ]

    out = to_llm_messages(mensajes)

    assert [(m.role, m.tool_call_id) for m in out] == [
        ("user", None),
        ("assistant", None),
        ("tool", "k1"),
    ]
