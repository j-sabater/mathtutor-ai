"""Conversión de mensajes LangChain del checkpoint a ``LLMMessage`` (spec 03 §A1.5)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage

from mathtutor.llm.protocol import LLMMessage, ToolCall

_INTERRUMPIDA = json.dumps(
    {"code": "INTERRUPTED", "message": "Operación interrumpida; no se completó."},
    ensure_ascii=False,
)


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

    Si un turno se cortó tras ``reason`` y antes de escribir los ``ToolMessage``, el checkpoint
    guarda llamadas sin resultado, que los servidores compatibles con OpenAI rechazan siempre.
    Cada llamada huérfana recibe, justo tras los resultados de su ``assistant``, un resultado de
    error sintético (``INTERRUPTED``): así el modelo sabe que la operación no se completó, en
    vez de borrar del historial lo que intentó.
    """
    out: list[LLMMessage] = []
    pendientes: list[str] = []

    def _cerrar_pendientes() -> None:
        out.extend(
            LLMMessage(role="tool", content=_INTERRUMPIDA, tool_call_id=i) for i in pendientes
        )
        pendientes.clear()

    for m in messages:
        texto = message_text(m.content)
        if isinstance(m, ToolMessage):
            if m.tool_call_id in pendientes:
                pendientes.remove(m.tool_call_id)
            out.append(LLMMessage(role="tool", content=texto, tool_call_id=m.tool_call_id))
            continue
        _cerrar_pendientes()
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
            pendientes.extend(c.id for c in calls)
        elif isinstance(m, SystemMessage):
            out.append(LLMMessage(role="system", content=texto))
    _cerrar_pendientes()
    return out
