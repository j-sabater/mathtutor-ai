"""Estado global del agente (LangGraph StateGraph)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from mathtutor.domain.value_objects import (
    ErrorClassification,
    GraphUpdateResult,
    PasoMatematico,
    StepValidation,
)

__all__ = [
    "AgentState",
    "ErrorClassification",
    "GraphUpdateResult",
    "OCRResult",
    "PasoMatematico",
    "StepValidation",
    "StreamChunk",
    "StreamChunkType",
]


class OCRResult(BaseModel):
    """Resultado del pipeline OCR híbrido."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    latex_raw: str
    pasos_structurados: list[PasoMatematico]
    strategy_used: str
    confidence: float
    fallback_used: bool
    imagenes_paths: list[str] = Field(default_factory=list)


StreamChunkType = Literal[
    "progress", "partial_result", "tool_call", "node_start", "node_end", "error"
]


class StreamChunk(BaseModel):
    """Chunk de streaming para WebSocket/HTMX."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: StreamChunkType
    node: str
    message: str
    data: dict[str, Any] | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str


class AgentState(BaseModel):
    """Estado global del workflow de corrección (LangGraph)."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    # Identidad y tracking
    trace_id: str = Field(default_factory=lambda: str(uuid4()))
    request_id: str
    alumna_id: str = "alumna_principal"

    # Input
    ejercicio_id: str
    imagenes: list[bytes]  # Subidas multipart

    # Pipeline OCR
    ocr_result: OCRResult | None = None
    ocr_approved: bool = False
    ocr_corrected_latex: str | None = None

    # Corrección
    validaciones: list[StepValidation] = Field(default_factory=list)
    puntuacion_global: float | None = None

    # Clasificación errores
    errores_clasificados: list[ErrorClassification] = Field(default_factory=list)

    # Actualización grafo
    graph_update: GraphUpdateResult | None = None

    # Generación
    ejercicio_recomendado_id: str | None = None
    apunte_generado_url: str | None = None

    # Control de flujo
    current_node: str = "ingest"
    retry_count: int = 0
    max_retries: int = 3
    error: str | None = None

    # Streaming (interno, no serializado)
    stream_queue: Annotated[list[StreamChunk], "internal"] = Field(
        default_factory=list, exclude=True, repr=False
    )
