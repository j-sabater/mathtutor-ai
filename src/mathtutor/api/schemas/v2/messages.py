"""Esquemas HTTP de mensajes (spec 05 §14.1)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EnviarMensajeIn(_Frozen):
    """Cuerpo de ``POST /api/v2/conversations/{id}/messages``."""

    texto: str


class TurnoAceptadoOut(_Frozen):
    """Respuesta ``202`` al enviar un mensaje: el turno corre en segundo plano."""

    turn_id: str
