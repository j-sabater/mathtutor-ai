"""Esquemas HTTP de conversaciones (spec 05 §14.1)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CrearConversacionIn(_Frozen):
    """Cuerpo de ``POST /api/v2/conversations``."""

    titulo: str | None = None


class EditarConversacionIn(_Frozen):
    """Cuerpo de ``PATCH /api/v2/conversations/{id}``; ``None`` deja el campo como está."""

    titulo: str | None = None
    archivada: bool | None = None


class ConversacionOut(_Frozen):
    """Conversación devuelta por la API."""

    id: str
    titulo: str
    estado: Literal["activa", "archivada"]
    created_at: datetime
    updated_at: datetime
