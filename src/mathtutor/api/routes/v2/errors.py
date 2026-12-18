"""Traducción de ``ServiceError`` a respuestas HTTP (404/409/422/503)."""

from __future__ import annotations

from typing import Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from mathtutor.agent.services.proposals import ServiceError

STATUS_POR_CODIGO: Final[dict[str, int]] = {
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "INVALID": 422,
    "GRAPH": 503,
}


class ApiError(Exception):
    """Excepción de transporte que envuelve un ``ServiceError`` (se traduce en el borde HTTP)."""

    def __init__(self, error: ServiceError) -> None:
        super().__init__(error.message)
        self.error = error


async def _handle_api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return JSONResponse(
        status_code=STATUS_POR_CODIGO[exc.error.code], content=exc.error.model_dump(mode="json")
    )


def register_error_handlers(app: FastAPI) -> None:
    """Registra el manejador de ``ApiError``."""
    app.add_exception_handler(ApiError, _handle_api_error)
