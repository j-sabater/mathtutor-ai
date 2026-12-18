"""Esquemas HTTP de propuestas y errores (spec 05 §14.1)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from mathtutor.domain.memory import EstadoPropuesta

EstadoPropuestaFiltro = Literal["pending", "approved", "discarded", "reverted"]

ESTADO_POR_FILTRO: dict[str, EstadoPropuesta] = {
    "pending": EstadoPropuesta.PENDIENTE,
    "approved": EstadoPropuesta.APROBADA,
    "discarded": EstadoPropuesta.DESCARTADA,
    "reverted": EstadoPropuesta.REVERTIDA,
}


class ErrorOut(BaseModel):
    """Cuerpo de error de servicio: ``{code, message, codigos}``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal["NOT_FOUND", "CONFLICT", "INVALID", "GRAPH"]
    message: str
    codigos: list[str] = Field(default_factory=list)
