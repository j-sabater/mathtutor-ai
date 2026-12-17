"""Operaciones sobre el CorrectionWorkflow para la capa API (Spec 02 §3.2 y §4.1).

Un intento de corrección es un *thread* LangGraph cuyo ``thread_id`` es el
``trace_id``; ese mismo valor es el ``intento_id`` con el que ``UpdateGraphNode``
persiste el ``Intento`` en Neo4j. Así la API puede consultar estado y resultado sin
tablas auxiliares: todo sale del checkpointer.

Flujo:
1. :func:`start_correction` ejecuta ``ingest`` y se detiene antes de ``review_ocr``.
2. :func:`resume_after_review` reanuda con la decisión humana y ejecuta el resto
   (correct → classify_errors → update_graph → generate_recommendation).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from mathtutor.agent.state import AgentState
from mathtutor.agent.workflows.main_graph import CompiledAgentGraph

__all__ = [
    "ReviewDecision",
    "WorkflowStatus",
    "WorkflowView",
    "load_workflow",
    "resume_after_review",
    "start_correction",
]


class WorkflowStatus(StrEnum):
    """Estado observable de un thread del workflow."""

    INTERRUPTED = "interrupted"  # pausado antes de review_ocr, esperando revisión humana
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class WorkflowView:
    """Instantánea de un thread: estado del agente + metadatos del checkpoint."""

    trace_id: str
    status: WorkflowStatus
    state: AgentState
    started_at: str | None
    updated_at: str | None

    @property
    def current_node(self) -> str:
        return self.state.current_node


@dataclass(frozen=True)
class ReviewDecision:
    """Decisión humana sobre el LaTeX extraído (payload de ``Command(resume=...)``)."""

    action: Literal["approve", "correct"]
    corrected_latex: str | None = None

    def as_payload(self) -> dict[str, Any]:
        return {"action": self.action, "corrected_latex": self.corrected_latex or ""}


def _config(trace_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": trace_id}}


async def load_workflow(graph: CompiledAgentGraph, trace_id: str) -> WorkflowView | None:
    """Lee el último checkpoint del thread; ``None`` si no existe."""
    snapshot = await graph.aget_state(_config(trace_id))
    if not snapshot.values:
        return None

    state = AgentState.model_validate(snapshot.values)
    if state.error:
        status = WorkflowStatus.FAILED
    elif snapshot.next:
        status = WorkflowStatus.INTERRUPTED
    else:
        status = WorkflowStatus.COMPLETED

    started_at = None
    async for past in graph.aget_state_history(_config(trace_id)):
        started_at = past.created_at  # el historial va del más reciente al más antiguo

    return WorkflowView(
        trace_id=trace_id,
        status=status,
        state=state,
        started_at=started_at,
        updated_at=snapshot.created_at,
    )


async def start_correction(
    graph: CompiledAgentGraph,
    *,
    trace_id: str,
    request_id: str,
    ejercicio_id: str,
    alumna_id: str,
    imagenes: list[bytes],
) -> WorkflowView:
    """Ejecuta ``ingest`` (OCR + estructuración) y pausa antes de ``review_ocr``."""
    initial = AgentState(
        trace_id=trace_id,
        request_id=request_id,
        ejercicio_id=ejercicio_id,
        alumna_id=alumna_id,
        imagenes=imagenes,
    )
    await graph.ainvoke(initial, _config(trace_id))
    view = await load_workflow(graph, trace_id)
    if view is None:  # pragma: no cover - el checkpointer siempre guarda tras ingest
        raise RuntimeError(f"El workflow {trace_id} no dejó checkpoint")
    return view


async def resume_after_review(
    graph: CompiledAgentGraph, trace_id: str, decision: ReviewDecision
) -> WorkflowView:
    """Reanuda el thread pausado en ``review_ocr`` y lo ejecuta hasta el final."""
    await graph.ainvoke(Command(resume=decision.as_payload()), _config(trace_id))
    view = await load_workflow(graph, trace_id)
    if view is None:  # pragma: no cover
        raise RuntimeError(f"El workflow {trace_id} no dejó checkpoint")
    return view
