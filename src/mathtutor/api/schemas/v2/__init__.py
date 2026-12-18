"""Esquemas de la API v2 (spec 05 §14)."""

from mathtutor.api.schemas.v2.conversations import (
    ConversacionOut,
    CrearConversacionIn,
    EditarConversacionIn,
)
from mathtutor.api.schemas.v2.messages import EnviarMensajeIn, TurnoAceptadoOut
from mathtutor.api.schemas.v2.proposals import ErrorOut, EstadoPropuestaFiltro

__all__ = [
    "ConversacionOut",
    "CrearConversacionIn",
    "EditarConversacionIn",
    "EnviarMensajeIn",
    "ErrorOut",
    "EstadoPropuestaFiltro",
    "TurnoAceptadoOut",
]
