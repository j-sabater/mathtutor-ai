"""Endpoint GET /api/intentos/{intento_id}/correction: resultado de la corrección."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from returns.result import Success

from mathtutor.agent.workflows.correction_service import (
    WorkflowStatus,
    WorkflowView,
    load_workflow,
)
from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.api.dependencies import get_agent_runtime
from mathtutor.api.schemas.v1.correction import CorrectionResult, StepFeedback
from mathtutor.core.logging import get_logger
from mathtutor.domain.value_objects import MasterySnapshot, PatronErrorRef

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["correction"])


def _duracion_ms(view: WorkflowView) -> int:
    """Tiempo desde la ingesta hasta el último checkpoint (incluye la revisión humana)."""
    if not view.started_at or not view.updated_at:
        return 0
    delta = datetime.fromisoformat(view.updated_at) - datetime.fromisoformat(view.started_at)
    return max(0, int(delta.total_seconds() * 1000))


@router.get(
    "/intentos/{intento_id}/correction",
    response_model=CorrectionResult,
    summary="Obtener resultado de corrección de un intento",
)
async def get_correction(
    intento_id: str,
    runtime: AgentRuntime = Depends(get_agent_runtime),  # noqa: B008
) -> CorrectionResult:
    """Puntuación, feedback por paso, errores, mastery actualizado y recomendación.

    ``intento_id`` es el ``trace_id`` devuelto por ``POST /api/ingest``.
    """
    view = await load_workflow(runtime.graph, intento_id)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Intento {intento_id} no encontrado")
    if view.status is WorkflowStatus.INTERRUPTED:
        raise HTTPException(status.HTTP_409_CONFLICT, "El intento está pendiente de revisión")
    if view.status is WorkflowStatus.FAILED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"La corrección falló: {view.state.error}")

    state = view.state
    actualizados = state.graph_update.mastery_actualizado if state.graph_update else {}
    mastery: list[MasterySnapshot] = []
    if actualizados:
        records = await runtime.repos.get_mastery_records(state.alumna_id)
        if isinstance(records, Success):
            mastery = [
                MasterySnapshot(
                    concepto_codigo=r.concepto_codigo,
                    nivel=r.nivel,
                    aciertos_consecutivos=r.aciertos_consecutivos,
                    ultima_actualizacion=r.ultima_actualizacion,
                )
                for r in records.unwrap()
                if r.concepto_codigo in actualizados
            ]

    return CorrectionResult(
        trace_id=state.trace_id,
        intento_id=state.trace_id,
        puntuacion=state.puntuacion_global or 0.0,
        pasos_feedback=[
            StepFeedback(
                paso=v.paso_numero,
                latex_original=v.latex_original,
                latex_normalizado=v.latex_normalizado,
                es_correcto=v.es_correcto,
                feedback=v.mensaje_feedback,
                sugerencia=v.sugerencia_correccion,
                patron_error_codigo=v.tipo_error,
            )
            for v in state.validaciones
        ],
        errores_detectados=[
            PatronErrorRef(codigo=e.patron_codigo, paso=e.paso, confianza=e.confianza)
            for e in state.errores_clasificados
        ],
        mastery_actualizado=mastery,
        ejercicio_recomendado_id=state.ejercicio_recomendado_id,
        apunte_generado_url=state.apunte_generado_url,
        duracion_ms=_duracion_ms(view),
    )
