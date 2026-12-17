"""Endpoint POST /api/ingest: arranca el CorrectionWorkflow (Spec 02 §1.2)."""

from __future__ import annotations

from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from mathtutor.agent.workflows.correction_service import WorkflowStatus, start_correction
from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.api.dependencies import ImageFetcher, get_agent_runtime, get_image_fetcher
from mathtutor.api.schemas.v1.ingest import IngestRequest, IngestResponse
from mathtutor.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["ingest"])

#: Por debajo de esta confianza OCR se marca el intento como ``error_ocr``.
CONFIDENCE_THRESHOLD = 0.7


@router.post(
    "/ingest",
    response_model=IngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingesta de intento (OCR + inicio del workflow de corrección)",
)
async def ingest_intento(
    request: IngestRequest,
    runtime: AgentRuntime = Depends(get_agent_runtime),  # noqa: B008
    fetch_images: ImageFetcher = Depends(get_image_fetcher),  # noqa: B008
) -> IngestResponse:
    """
    1. Descarga las imágenes.
    2. Ejecuta ``IngestNode`` (OCR híbrido + estructuración en pasos + RV-04).
    3. Deja el workflow pausado antes de ``review_ocr`` y devuelve el LaTeX para revisión.

    ``intento_id`` == ``trace_id``: es el id con el que se persistirá el ``Intento``.
    """
    trace_id = str(uuid4())
    logger.info(
        "ingest_start",
        trace_id=trace_id,
        ejercicio_id=request.ejercicio_id,
        num_images=len(request.imagenes),
    )

    try:
        imagenes = await fetch_images([str(url) for url in request.imagenes])
    except httpx.HTTPError as e:
        logger.error("ingest_download_failed", trace_id=trace_id, error=str(e))
        raise HTTPException(status_code=400, detail=f"Error descargando imágenes: {e}") from e

    view = await start_correction(
        runtime.graph,
        trace_id=trace_id,
        request_id=trace_id,
        ejercicio_id=request.ejercicio_id,
        alumna_id=request.alumna_id,
        imagenes=imagenes,
    )

    ocr = view.state.ocr_result
    if view.status is WorkflowStatus.FAILED or ocr is None:
        logger.warning("ingest_failed", trace_id=trace_id, error=view.state.error)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=view.state.error or "El OCR no produjo resultado",
        )

    requiere_revision = ocr.confidence < CONFIDENCE_THRESHOLD
    logger.info("ingest_complete", trace_id=trace_id, confidence=ocr.confidence)
    return IngestResponse(
        trace_id=trace_id,
        intento_id=trace_id,
        estado="error_ocr" if requiere_revision else "pendiente_revision",
        latex_extraido=ocr.latex_raw,
        pasos_detectados=len(ocr.pasos_structurados),
        confidence=ocr.confidence,
        strategy_used=ocr.strategy_used,
        fallback_used=ocr.fallback_used,
        requiere_revision=requiere_revision,
    )
