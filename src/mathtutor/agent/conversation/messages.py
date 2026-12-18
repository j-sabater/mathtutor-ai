"""Conversión de mensajes LangChain del checkpoint a ``LLMMessage`` (spec 03 §A1.5)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from mathtutor.llm.protocol import LLMMessage, ToolCall


def message_text(content: str | list[str | dict[str, Any]]) -> str:
    """Texto plano de un ``content`` LangChain (cadena o lista de bloques)."""
    if isinstance(content, str):
        return content
    partes: list[str] = []
    for bloque in content:
        if isinstance(bloque, str):
            partes.append(bloque)
        elif bloque.get("type") == "text" and isinstance(bloque.get("text"), str):
            partes.append(bloque["text"])
    return "".join(partes)


def to_llm_messages(messages: Sequence[AnyMessage]) -> list[LLMMessage]:
    """Traduce el historial del checkpoint al formato del ``AgentLLM``.

    ``HumanMessage`` → ``user``, ``AIMessage`` → ``assistant`` (con sus ``tool_calls``),
    ``ToolMessage`` → ``tool`` y ``SystemMessage`` → ``system``. Otros tipos se omiten, y
    también los ``AIMessage`` sin texto ni ``tool_calls``.
    """
    out: list[LLMMessage] = []
    for m in messages:
        texto = message_text(m.content)
        if isinstance(m, HumanMessage):
            out.append(LLMMessage(role="user", content=texto))
        elif isinstance(m, AIMessage):
            if not texto.strip() and not m.tool_calls:
                # Respuesta vacía (turno fallido EMPTY_ANSWER): algunos proveedores rechazan un
                # ``assistant`` sin contenido, lo que rompería la conversación para siempre.
                continue
            calls = [
                ToolCall(id=tc["id"] or "", name=tc["name"], input=dict(tc["args"]))
                for tc in m.tool_calls
            ]
            out.append(LLMMessage(role="assistant", content=texto, tool_calls=calls))
        elif isinstance(m, ToolMessage):
            out.append(LLMMessage(role="tool", content=texto, tool_call_id=m.tool_call_id))
        elif isinstance(m, SystemMessage):
            out.append(LLMMessage(role="system", content=texto))
    return out
