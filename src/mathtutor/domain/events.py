"""Eventos de dominio del ciclo de vida de las propuestas (audit log)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def generate_event_id() -> str:
    return str(uuid4())


def now_utc() -> datetime:
    return datetime.now(UTC)


class DomainEvent(BaseModel):
    """Evento base de dominio."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(default_factory=generate_event_id)
    event_type: str
    timestamp: datetime = Field(default_factory=now_utc)
    trace_id: str
    payload: dict[str, Any]


class PropuestaCreada(DomainEvent):
    """El agente crea una propuesta (v2)."""

    event_type: Literal["PropuestaCreada"] = "PropuestaCreada"
    payload: Annotated[
        dict[str, Any],
        Field(
            ...,
            description={
                "propuesta_id": "str",
                "conversacion_id": "str",
                "tipo": "str",
                "cambios": "list[CambioPropuesto]",
                "patrones": "list[str]",
            },
        ),
    ]


class PropuestaAprobada(DomainEvent):
    """El tutor aprueba una propuesta (v2)."""

    event_type: Literal["PropuestaAprobada"] = "PropuestaAprobada"
    payload: Annotated[
        dict[str, Any],
        Field(
            ...,
            description={
                "propuesta_id": "str",
                "observacion_id": "str",
                "cambios": "list[CambioDominio]",
                "editada": "bool",
            },
        ),
    ]


class PropuestaDescartada(DomainEvent):
    """El tutor descarta una propuesta (v2)."""

    event_type: Literal["PropuestaDescartada"] = "PropuestaDescartada"
    payload: Annotated[dict[str, Any], Field(..., description={"propuesta_id": "str"})]


class PropuestaRevertida(DomainEvent):
    """El tutor revierte una propuesta aprobada (v2)."""

    event_type: Literal["PropuestaRevertida"] = "PropuestaRevertida"
    payload: Annotated[
        dict[str, Any],
        Field(..., description={"propuesta_id": "str", "cambios_inversos": "list[CambioDominio]"}),
    ]
