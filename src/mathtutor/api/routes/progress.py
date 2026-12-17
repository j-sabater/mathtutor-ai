"""Endpoint GET /api/progress/{alumna_id}: dashboard de progreso (UC-06)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from returns.result import Failure, Success

from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.api.dependencies import get_agent_runtime
from mathtutor.api.schemas.v1.progress import (
    ConceptoProgress,
    PatronErrorFrequency,
    ProgressResponse,
)
from mathtutor.core.logging import get_logger
from mathtutor.domain.entities import RazonRecomendacion
from mathtutor.graph.repositories_impl import WEAK_MASTERY_THRESHOLD

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["progress"])

#: Un prerrequisito por debajo de este mastery cuenta como no dominado (Spec 01 §4).
PREREQ_MASTERY_THRESHOLD = 0.7

_NIVEL: dict[int, Literal["básico", "intermedio", "avanzado"]] = {
    1: "básico",
    2: "intermedio",
    3: "avanzado",
}


@router.get(
    "/progress/{alumna_id}",
    response_model=ProgressResponse,
    summary="Obtener progreso de alumna (Dashboard)",
)
async def get_progress(
    alumna_id: str,
    runtime: AgentRuntime = Depends(get_agent_runtime),  # noqa: B008
) -> ProgressResponse:
    """
    - Mastery por concepto del currículo (0.0 si aún no hay intentos).
    - Top patrones de error (30 días).
    - Racha: intentos con puntuación >= 7 en los últimos 7 días.
    - Próxima recomendación: ejercicio del banco no intentado, priorizando conceptos débiles.
    """
    logger.info("progress_requested", alumna_id=alumna_id)
    repos = runtime.repos

    profile = await repos.get_student_profile(alumna_id)
    if isinstance(profile, Failure):
        if profile.failure().code == "NOT_FOUND":
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Alumna {alumna_id} no encontrada")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, profile.failure().message)

    conceptos = await repos.get_all_conceptos()
    records = await repos.get_mastery_records(alumna_id)
    patrones = await repos.get_top_error_patterns(alumna_id, days=30, limit=5)
    recomendados = await repos.generate_recommendations(alumna_id, limit=1)
    for result in (conceptos, records, patrones, recomendados):
        if isinstance(result, Failure):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, result.failure().message)

    mastery_por_concepto = {r.concepto_codigo: r for r in records.unwrap()}
    nivel_de = {codigo: r.nivel for codigo, r in mastery_por_concepto.items()}

    conceptos_progress = []
    for c in conceptos.unwrap():
        record = mastery_por_concepto.get(c.codigo)
        conceptos_progress.append(
            ConceptoProgress(
                codigo=c.codigo,
                nombre=c.nombre,
                bloque=c.bloque.value,
                mastery=record.nivel if record else 0.0,
                nivel=_NIVEL[c.nivel],
                aciertos_consecutivos=record.aciertos_consecutivos if record else 0,
                intentos_totales=record.intentos_totales if record else 0,
                prerequisitos_faltantes=[
                    p
                    for p in c.prerequisitos_codigos
                    if nivel_de.get(p, 0.0) < PREREQ_MASTERY_THRESHOLD
                ],
            )
        )

    siguiente = await _siguiente_recomendacion(
        runtime, [e.id for e in recomendados.unwrap()], nivel_de
    )

    return ProgressResponse(
        alumna_id=alumna_id,
        conceptos=conceptos_progress,
        patrones_error_top=[
            PatronErrorFrequency(
                codigo=p.codigo,
                nombre=p.nombre,
                severidad=p.severidad,
                frecuencia_30d=p.frecuencia,
                ultima_ocurrencia=p.ultima_ocurrencia.isoformat(),
            )
            for p in patrones.unwrap()
        ],
        racha_actual=profile.unwrap().racha_aciertos,
        siguiente_recomendacion=siguiente,
    )


async def _siguiente_recomendacion(
    runtime: AgentRuntime, ejercicio_ids: list[str], nivel_de: dict[str, float]
) -> dict[str, Any] | None:
    """``{ejercicio_id, concepto, razon}`` del primer ejercicio recomendado."""
    if not ejercicio_ids:
        return None
    detalle = await runtime.repos.get_ejercicio_with_conceptos(ejercicio_ids[0])
    if not isinstance(detalle, Success):
        return None
    principal = next((t for t in detalle.unwrap().tests if t.es_principal), None)
    concepto = principal.concepto.codigo if principal else None
    debil = concepto is not None and nivel_de.get(concepto, 0.0) < WEAK_MASTERY_THRESHOLD
    razon = RazonRecomendacion.REFUERZO if debil else RazonRecomendacion.AVANCE
    return {"ejercicio_id": ejercicio_ids[0], "concepto": concepto, "razon": razon.value}
