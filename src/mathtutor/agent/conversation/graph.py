"""``ConversationGraph``: build_context → reason ⇄ tools (spec 02 A2, A7).

Cada turno: ``build_context`` prepara el briefing con la memoria aprobada y las propuestas
pendientes de esta conversación; ``reason`` llama al modelo de chat con las herramientas y
retransmite el texto; ``tools`` ejecuta las llamadas pedidas. Un ``LLMError`` no es una
excepción: ``reason`` lo deja en ``error`` y el grafo termina (el ``HumanMessage`` queda en el
checkpoint).

Eventos del stream ``custom`` (``get_stream_writer``), un ``dict`` por evento con la forma
``{"type": <WsEvent.type>, "data": {...}}``:

- ``message.delta``: ``{"texto": str}``
- ``tool.started``: ``{"nombre": str, "etiqueta": str, "tool_call_id": str}``
- ``proposal.created``: ``{"propuesta": <Propuesta en JSON>}``
- ``tool.progress``: ``{"nombre": str, "etiqueta": str, "tool_call_id": str, "texto": str}``
  (herramientas largas, p. ej. ``generar_documento``)
- ``document.created``: ``{"documento_id", "titulo", "tipo", "archivos": [{"variante",
  "paginas"}], "verificados", "total", "descartados", "por_que"}``
- ``tool.finished``: ``{"nombre": str, "etiqueta": str, "tool_call_id": str, "ok": bool}``;
  si falló, además ``"error": {"codigo", "mensaje"[, "tex_id"][, "log"]}`` para la tarjeta
  (el ``log`` de compilación va solo aquí, nunca en el mensaje de herramienta al modelo).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Annotated, Any, TypedDict

import structlog
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import tool_call as lc_tool_call
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from returns.result import Failure

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.messages import message_text, to_llm_messages
from mathtutor.agent.conversation.tools import (
    ToolContext,
    ToolDefinition,
    ToolOutcome,
    run_tool,
    to_tool_specs,
)
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.core.clock import Clock
from mathtutor.domain.memory import EstadoPropuesta, Propuesta
from mathtutor.graph.repositories import MemoryRepository
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.protocol import ToolCall, ToolSpec

logger = structlog.get_logger(__name__)

MAX_TOOL_CALLS_PER_TURN = 8

_SYSTEM_TEMPLATE = "conversation/system"
_TOOL_INTERNAL_ERROR = "Error interno al ejecutar la herramienta {nombre}; inténtalo de otra forma."
_TOOL_LIMIT = (
    "Límite de {n} llamadas a herramientas por turno alcanzado; responde con lo que tienes."
)
_LLM_UNEXPECTED = "Error inesperado al llamar al modelo."


class ConversationState(TypedDict):
    """Estado del hilo de conversación (spec 02 §A2.1 + ``error``/``error_code`` y ``turn_id``).

    ``error_code`` es el ``LLMError.code`` del fallo (p. ej. ``UNAVAILABLE``, ``NOT_CONFIGURED``).
    """

    conversacion_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    briefing: str | None
    propuestas_pendientes: list[str]
    tool_calls_turno: int
    error: str | None
    error_code: str | None
    turn_id: str


def _emit(type_: str, **data: Any) -> None:
    get_stream_writer()({"type": type_, "data": data})


def _emit_dict(type_: str, data: dict[str, Any]) -> None:
    get_stream_writer()({"type": type_, "data": data})


def _error_info(outcome: ToolOutcome) -> dict[str, Any]:
    data = outcome.data
    info = {"codigo": data.get("code", ""), "mensaje": data.get("message", "")}
    if data.get("tex_id"):
        info["tex_id"] = data["tex_id"]
    if outcome.log:
        info["log"] = outcome.log
    return info


def _last_human_text(messages: Sequence[AnyMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return message_text(m.content)
    return ""


def _route_after_reason(state: ConversationState) -> str:
    if state.get("error"):
        return END
    last = state["messages"][-1] if state["messages"] else None
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    return END


def build_conversation_graph(
    *,
    llm_factory: AgentLLMFactory,
    tools: list[ToolDefinition],
    briefing: BriefingBuilder,
    memory: MemoryRepository,
    templates: PromptTemplatesV2,
    clock: Clock,
    temperature: float,
) -> StateGraph[ConversationState]:
    """Construye (sin compilar) el grafo conversacional START→build_context→reason⇄tools."""
    defs = {d.name: d for d in tools}
    specs: list[ToolSpec] = to_tool_specs(tools)

    async def build_context(state: ConversationState) -> dict[str, Any]:
        cid = state["conversacion_id"]
        pendientes: list[Propuesta] = []
        res = await memory.list_propuestas(EstadoPropuesta.PENDIENTE, cid)
        if isinstance(res, Failure):
            logger.warning("pending_proposals_unavailable", conversacion_id=cid, error=str(res))
        else:
            pendientes = res.unwrap()
        brief = await briefing.build(pendientes)
        texto: str | None = None
        if isinstance(brief, Failure):
            # Sin briefing: ``conversation/system.j2`` muestra su texto de respaldo (P7).
            logger.warning("briefing_unavailable", conversacion_id=cid, error=str(brief))
        else:
            texto = brief.unwrap()
        return {
            "briefing": texto,
            "propuestas_pendientes": [p.id for p in pendientes],
            "tool_calls_turno": 0,
            "error": None,
            "error_code": None,
        }

    async def reason(state: ConversationState) -> dict[str, Any]:
        probe = await llm_factory.probe("chat")
        if isinstance(probe, Failure):
            err = probe.failure()
            logger.warning("chat_probe_failed", code=err.code, provider=err.provider)
            return {"error": err.message, "error_code": err.code}
        con_herramientas = (
            probe.unwrap().tools and state.get("tool_calls_turno", 0) < MAX_TOOL_CALLS_PER_TURN
        )
        ofrecidas = specs if con_herramientas else []
        system = templates.render(
            _SYSTEM_TEMPLATE,
            briefing=state.get("briefing"),
            fecha=clock.now().date().isoformat(),
            herramientas_disponibles=[s.name for s in ofrecidas],
        )
        llm = llm_factory.for_role("chat")
        texto: list[str] = []
        llamadas: list[ToolCall] = []
        try:
            async for ev in llm.stream_turn(
                system=system,
                messages=to_llm_messages(state["messages"]),
                tools=ofrecidas,
                temperature=temperature,
            ):
                if ev.type == "text_delta" and ev.text:
                    texto.append(ev.text)
                    _emit("message.delta", texto=ev.text)
                elif ev.type == "tool_call" and ev.tool_call is not None:
                    llamadas.append(ev.tool_call)
                elif ev.type == "error":
                    err_msg = ev.error.message if ev.error else _LLM_UNEXPECTED
                    logger.warning(
                        "chat_turn_failed",
                        code=ev.error.code if ev.error else None,
                        conversacion_id=state["conversacion_id"],
                    )
                    return {
                        "error": err_msg,
                        "error_code": ev.error.code if ev.error else "UNKNOWN",
                    }
        except Exception:
            logger.exception("chat_stream_crashed", conversacion_id=state["conversacion_id"])
            return {"error": _LLM_UNEXPECTED, "error_code": "INTERNAL_ERROR"}
        if llamadas and not ofrecidas:
            logger.warning("tool_calls_ignored", count=len(llamadas), reason="tools_not_offered")
            llamadas = []
        mensaje = AIMessage(
            content="".join(texto),
            tool_calls=[lc_tool_call(name=c.name, args=c.input, id=c.id) for c in llamadas],
            additional_kwargs={"created_at": clock.now().isoformat()},
        )
        return {"messages": [mensaje]}

    async def _ejecutar(call: ToolCall, ctx: ToolContext) -> ToolOutcome:
        try:
            return await run_tool(defs, call, ctx)
        except Exception:
            logger.exception("tool_crashed", tool=call.name, conversacion_id=ctx.conversacion_id)
            return ToolOutcome(
                ok=False,
                data={
                    "code": "INTERNAL_ERROR",
                    "message": _TOOL_INTERNAL_ERROR.format(nombre=call.name),
                },
            )

    async def _emit_proposal(pid: str) -> None:
        res = await memory.get_propuesta(pid)
        if isinstance(res, Failure):
            logger.warning("proposal_event_skipped", propuesta_id=pid, error=str(res))
            return
        _emit("proposal.created", propuesta=res.unwrap().model_dump(mode="json"))

    async def tools_node(state: ConversationState) -> dict[str, Any]:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage):  # _route_after_reason lo garantiza
            return {}
        base_ctx = ToolContext(
            conversacion_id=state["conversacion_id"],
            texto_origen=_last_human_text(state["messages"]),
            emitir=_emit_dict,
        )
        contador = state.get("tool_calls_turno", 0)
        pendientes = list(state.get("propuestas_pendientes") or [])
        nuevos: list[ToolMessage] = []
        for tc in last.tool_calls:
            call = ToolCall(id=tc["id"] or "", name=tc["name"], input=dict(tc["args"]))
            if contador >= MAX_TOOL_CALLS_PER_TURN:
                outcome = ToolOutcome(
                    ok=False,
                    data={
                        "code": "TOOL_LIMIT",
                        "message": _TOOL_LIMIT.format(n=MAX_TOOL_CALLS_PER_TURN),
                    },
                )
            else:
                d = defs.get(call.name)
                etiqueta = d.etiqueta if d else call.name
                info = {"nombre": call.name, "etiqueta": etiqueta, "tool_call_id": call.id}
                _emit("tool.started", **info)
                ctx = base_ctx.model_copy(update={"tool_call_id": call.id})
                outcome = await _ejecutar(call, ctx)
                if outcome.propuesta_id:
                    pendientes.append(outcome.propuesta_id)
                    await _emit_proposal(outcome.propuesta_id)
                if outcome.ok:
                    _emit("tool.finished", **info, ok=True)
                else:
                    _emit("tool.finished", **info, ok=False, error=_error_info(outcome))
                contador += 1
            nuevos.append(
                ToolMessage(
                    content=json.dumps(outcome.data, ensure_ascii=False),
                    tool_call_id=call.id,
                    name=call.name,
                    status="success" if outcome.ok else "error",
                )
            )
        return {
            "messages": nuevos,
            "tool_calls_turno": contador,
            "propuestas_pendientes": pendientes,
        }

    graph = StateGraph(ConversationState)
    graph.add_node("build_context", build_context)
    graph.add_node("reason", reason)
    graph.add_node("tools", tools_node)
    graph.add_edge(START, "build_context")
    graph.add_edge("build_context", "reason")
    graph.add_conditional_edges("reason", _route_after_reason, ["tools", END])
    graph.add_edge("tools", "reason")
    return graph
