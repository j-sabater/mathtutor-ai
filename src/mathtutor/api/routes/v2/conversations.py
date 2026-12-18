"""Rutas de conversaciones y mensajes (spec 05 §14.1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from returns.result import Failure

from mathtutor.agent.conversation.service import ConversationService, MensajeDTO
from mathtutor.api.dependencies import get_conversation_service
from mathtutor.api.routes.v2.errors import ApiError
from mathtutor.api.schemas.v2 import (
    ConversacionOut,
    CrearConversacionIn,
    EditarConversacionIn,
    EnviarMensajeIn,
    TurnoAceptadoOut,
)
from mathtutor.domain.memory import Conversacion

router = APIRouter(prefix="/api/v2/conversations", tags=["v2-conversations"])

Service = Annotated[ConversationService, Depends(get_conversation_service)]


def _out(c: Conversacion) -> ConversacionOut:
    return ConversacionOut(**c.model_dump())


@router.get("")
async def listar_conversaciones(
    service: Service, incluir_archivadas: bool = False
) -> list[ConversacionOut]:
    """Lista conversaciones (más recientes primero)."""
    res = await service.listar(incluir_archivadas)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return [_out(c) for c in res.unwrap()]


@router.post("", status_code=201)
async def crear_conversacion(body: CrearConversacionIn, service: Service) -> ConversacionOut:
    """Crea una conversación activa."""
    res = await service.crear(body.titulo)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return _out(res.unwrap())


@router.patch("/{conversacion_id}")
async def editar_conversacion(
    conversacion_id: str, body: EditarConversacionIn, service: Service
) -> ConversacionOut:
    """Cambia título y/o archivado."""
    res = await service.editar(conversacion_id, body.titulo, body.archivada)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return _out(res.unwrap())


@router.get("/{conversacion_id}/messages")
async def historial(conversacion_id: str, service: Service) -> list[MensajeDTO]:
    """Historial visible de la conversación."""
    res = await service.historial(conversacion_id)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return res.unwrap()


@router.post("/{conversacion_id}/messages", status_code=202)
async def enviar_mensaje(
    conversacion_id: str, body: EnviarMensajeIn, service: Service
) -> TurnoAceptadoOut:
    """Acepta un mensaje y lanza el turno en segundo plano (eventos por WebSocket)."""
    res = await service.enviar(conversacion_id, body.texto)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return TurnoAceptadoOut(turn_id=res.unwrap())
