"""Endpoint GET /api/workflows/{trace_id}/status (estado del CorrectionWorkflow)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from mathtutor.agent.workflows.correction_service import WorkflowStatus, load_workflow
from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.api.dependencies import get_agent_runtime
from mathtutor.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["agent"])


class WorkflowStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str
    current_node: str
    status: Literal["interrupted", "completed", "failed"]
    error: str | None = None


_STATUS: dict[WorkflowStatus, Literal["interrupted", "completed", "failed"]] = {
    WorkflowStatus.INTERRUPTED: "interrupted",
    WorkflowStatus.COMPLETED: "completed",
    WorkflowStatus.FAILED: "failed",
}


@router.get(
    "/workflows/{trace_id}/status",
    response_model=WorkflowStatusResponse,
    summary="Obtener estado de workflow",
)
async def get_workflow_status(
    trace_id: str,
    runtime: AgentRuntime = Depends(get_agent_runtime),  # noqa: B008
) -> WorkflowStatusResponse:
    """Estado del thread según el último checkpoint de LangGraph.

    ``interrupted`` = pausado esperando ``POST /api/intentos/{trace_id}/review``.
    """
    view = await load_workflow(runtime.graph, trace_id)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Workflow {trace_id} no encontrado")
    return WorkflowStatusResponse(
        trace_id=trace_id,
        current_node=view.current_node,
        status=_STATUS[view.status],
        error=view.state.error,
    )
