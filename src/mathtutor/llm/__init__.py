"""Capa agnóstica de proveedores LLM (Protocol + Adapters + Factory)."""

from mathtutor.llm.factory import LLMFactory
from mathtutor.llm.protocol import (
    LLMError,
    LLMProtocol,
    LLMRequest,
    LLMResponse,
    ToolCallingLLM,
)

__all__ = [
    "LLMProtocol",
    "ToolCallingLLM",
    "LLMRequest",
    "LLMResponse",
    "LLMError",
    "LLMFactory",
]
