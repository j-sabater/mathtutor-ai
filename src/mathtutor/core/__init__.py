"""Core: configuración, logging, excepciones base."""

from mathtutor.core.config import Settings, settings
from mathtutor.core.exceptions import (
    ConfigurationError,
    GraphTransactionError,
    LLMProviderError,
    MathTutorError,
    NotFoundError,
    OCRPipelineError,
    SymPyValidationError,
    ValidationError,
)
from mathtutor.core.logging import get_logger, setup_logging

__all__ = [
    "settings",
    "Settings",
    "get_logger",
    "setup_logging",
    "MathTutorError",
    "OCRPipelineError",
    "SymPyValidationError",
    "GraphTransactionError",
    "LLMProviderError",
    "ValidationError",
    "NotFoundError",
    "ConfigurationError",
]
