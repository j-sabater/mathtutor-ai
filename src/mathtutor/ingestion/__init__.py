"""Pipeline de ingesta multimodal OCR (Strategy Pattern)."""

from mathtutor.domain.value_objects import OCRResult
from mathtutor.ingestion.pipeline import OCRPipeline
from mathtutor.ingestion.strategies.protocol import OCRRequest, OCRResponse, OCRStrategy

__all__ = [
    "OCRPipeline",
    "OCRResult",
    "OCRStrategy",
    "OCRRequest",
    "OCRResponse",
]
