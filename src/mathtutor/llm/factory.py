"""Factory para crear proveedores LLM según configuración."""

from __future__ import annotations

from typing import Any

from returns.result import Failure, Result, Success

from mathtutor.core.config import settings
from mathtutor.llm.protocol import LLMError, LLMProtocol


class LLMFactory:
    """Factory que crea instancias de proveedores LLM."""

    @staticmethod
    def create(provider: str | None = None, **kwargs: Any) -> Result[LLMProtocol, LLMError]:
        provider = provider or settings.v1_llm_provider

        if provider == "anthropic":
            return Success(_create_anthropic(**kwargs))
        if provider == "openai":
            return Success(_create_openai(**kwargs))
        if provider == "ollama":
            return Success(_create_ollama(**kwargs))
        return Failure(
            LLMError(
                code="UNKNOWN_PROVIDER",
                message=f"Proveedor no soportado: {provider}",
                provider="factory",
                recoverable=False,
            )
        )


def _create_anthropic(**kwargs: Any) -> LLMProtocol:
    try:
        import anthropic  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "anthropic package not installed. Install with: pip install mathtutor-ai[anthropic]"
        ) from e

    from mathtutor.llm.adapters.anthropic_adapter import AnthropicAdapter

    return AnthropicAdapter(
        api_key=kwargs.get("api_key", settings.anthropic_api_key),
        model=kwargs.get("model", settings.anthropic_model),
    )


def _create_openai(**kwargs: Any) -> LLMProtocol:
    try:
        import openai  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "openai package not installed. Install with: pip install mathtutor-ai[openai]"
        ) from e

    from mathtutor.llm.adapters.openai_adapter import OpenAIAdapter

    return OpenAIAdapter(
        api_key=kwargs.get("api_key", settings.openai_api_key),
        model=kwargs.get("model", settings.openai_model),
    )


def _create_ollama(**kwargs: Any) -> LLMProtocol:
    try:
        import ollama  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "ollama package not installed. Install with: pip install mathtutor-ai[ollama]"
        ) from e

    from mathtutor.llm.adapters.ollama_adapter import OllamaAdapter

    return OllamaAdapter(
        base_url=kwargs.get("base_url", settings.ollama_base_url),
        model=kwargs.get("model", settings.ollama_model),
    )
