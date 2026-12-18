"""Estrategias OCR: Protocol e implementaciones."""

from mathtutor.ingestion.strategies.protocol import (
    OCRError,
    OCRRequest,
    OCRResponse,
    OCRStrategy,
)

__all__ = [
    "OCRStrategy",
    "OCRRequest",
    "OCRResponse",
    "OCRError",
]
