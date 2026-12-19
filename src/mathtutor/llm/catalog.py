"""Catálogo de modelos de un proveedor OpenAI-compatible (``GET /models``, spec 05 §8.4)."""

from __future__ import annotations

import httpx
from returns.result import Failure, Result, Success

from mathtutor.llm.protocol import LLMError


async def list_models(
    client: httpx.AsyncClient, *, provider: str, base_url: str, api_key: str = ""
) -> Result[list[str], LLMError]:
    """Lista los identificadores de modelo del proveedor, ordenados.

    Args:
        client: Cliente HTTP (inyectable en tests).
        provider: ``nvidia`` o ``lmstudio`` (solo para el error).
        base_url: URL base OpenAI-compatible (``.../v1``).
        api_key: Key Bearer; vacía para LM Studio.
    """
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    url = f"{base_url.rstrip('/')}/models"
    try:
        response = await client.get(url, headers=headers, timeout=15.0)
    except httpx.HTTPError as exc:
        return Failure(
            LLMError(
                code="UNAVAILABLE",
                message=f"No se pudo conectar con {provider}: {type(exc).__name__}.",
                provider=provider,
                recoverable=True,
            )
        )
    if response.status_code in (401, 403):
        return Failure(
            LLMError(
                code="AUTH",
                message="El proveedor rechazó la API key.",
                provider=provider,
                recoverable=False,
            )
        )
    if response.is_error:
        return Failure(
            LLMError(
                code="UNAVAILABLE",
                message=f"El proveedor respondió HTTP {response.status_code}.",
                provider=provider,
                recoverable=True,
            )
        )
    try:
        data = response.json().get("data", [])
        ids = sorted({str(m["id"]) for m in data})
    except (ValueError, AttributeError, KeyError, TypeError):
        return Failure(
            LLMError(
                code="BAD_RESPONSE",
                message="Respuesta de /models no reconocida.",
                provider=provider,
                recoverable=False,
            )
        )
    return Success(ids)
