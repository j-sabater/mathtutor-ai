"""Endpoint POST /api/intentos/{trace_id}/review: reanuda el workflow (Spec 02 §3.2)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from returns.result import Failure

from mathtutor.agent.workflows.correction_service import (
    ReviewDecision,
    WorkflowStatus,
    load_workflow,
    resume_after_review,
)
from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.api.dependencies import get_agent_runtime
from mathtutor.api.schemas.v1.review import OCRReviewRequest, OCRReviewResponse
from mathtutor.core.logging import get_logger
from mathtutor.domain.rules import validate_latex_parseable

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["review"])


@router.post(
    "/intentos/{trace_id}/review",
    response_model=OCRReviewResponse,
    summary="Revisión humana del LaTeX extraído y corrección automática",
)
async def review_ocr(
    trace_id: str,
    request: OCRReviewRequest,
    runtime: AgentRuntime = Depends(get_agent_runtime),  # noqa: B008
) -> OCRReviewResponse:
    """
    - ``approve``: corrige con el LaTeX del OCR.
    - ``correct``: valida (RV-04) el LaTeX corregido y corrige con él. Si no es
      parseable responde ``correction_invalid`` y el workflow sigue en pausa, de modo
      que se puede volver a enviar.

    La corrección completa (SymPy → clasificación → grafo → recomendación) se ejecuta
    dentro de esta petición; el resultado se lee con ``GET /api/intentos/{id}/correction``.
    """
    logger.info("review_received", trace_id=trace_id, action=request.action)

    view = await load_workflow(runtime.graph, trace_id)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Intento {trace_id} no encontrado")
    if view.status is not WorkflowStatus.INTERRUPTED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"El intento {trace_id} no espera revisión (estado: {view.status.value})",
        )

    if request.action == "correct":
        corrected = (request.corrected_latex or "").strip()
        if not corrected:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "corrected_latex es requerido cuando action='correct'",
            )
        # Una línea por paso: cada una debe ser parseable por SymPy (RV-04).
        for linea in (ln.strip() for ln in corrected.splitlines()):
            if linea and isinstance(validate_latex_parseable(linea), Failure):
                return OCRReviewResponse(
                    status="correction_invalid",
                    trace_id=trace_id,
                    mensaje=f"LaTeX no interpretable por SymPy: {linea}",
                )
        decision = ReviewDecision(action="correct", corrected_latex=corrected)
    else:
        decision = ReviewDecision(action="approve")

    final = await resume_after_review(runtime.graph, trace_id, decision)
    if final.status is WorkflowStatus.FAILED:
        logger.warning("correction_failed", trace_id=trace_id, error=final.state.error)
        return OCRReviewResponse(
            status="accepted",
            trace_id=trace_id,
            mensaje=f"Revisión aceptada, pero la corrección falló: {final.state.error}",
        )

    return OCRReviewResponse(
        status="accepted",
        trace_id=trace_id,
        mensaje="Revisión aceptada. Corrección completada.",
    )
