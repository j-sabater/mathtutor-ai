"""Esquemas Pydantic versionados para API."""

from mathtutor.api.schemas.v1 import (
    ConceptoProgress,
    CorrectionResult,
    GenerateNoteRequest,
    IngestRequest,
    IngestResponse,
    NoteResponse,
    OCRReviewRequest,
    OCRReviewResponse,
    PatronErrorFrequency,
    ProgressResponse,
    StepFeedback,
)

__all__ = [
    "IngestRequest",
    "IngestResponse",
    "OCRReviewRequest",
    "OCRReviewResponse",
    "CorrectionResult",
    "StepFeedback",
    "ConceptoProgress",
    "PatronErrorFrequency",
    "ProgressResponse",
    "GenerateNoteRequest",
    "NoteResponse",
]
