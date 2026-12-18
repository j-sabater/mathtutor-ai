"""WebSocket de eventos de conversación (spec 05 §14.2): ``/ws/v2/conversations/{id}``."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from returns.result import Failure

from mathtutor.agent.conversation.events import EventBus
from mathtutor.api.dependencies import get_event_bus, get_memory_repository
from mathtutor.graph.repositories import MemoryRepository

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["v2-ws"])

#: Código de cierre WebSocket (rango de aplicación) para una conversación inexistente.
CLOSE_NOT_FOUND = 4404


@router.websocket("/ws/v2/conversations/{conversacion_id}")
async def eventos_conversacion(
    websocket: WebSocket,
    conversacion_id: str,
    bus: Annotated[EventBus, Depends(get_event_bus)],
    repo: Annotated[MemoryRepository, Depends(get_memory_repository)],
) -> None:
    """Emite como JSON los ``WsEvent`` de la conversación y los globales (``memory.updated``)."""
    if isinstance(await repo.get_conversacion(conversacion_id), Failure):
        await websocket.close(code=CLOSE_NOT_FOUND)
        return
    # Suscribir antes de aceptar: el cliente puede enviar un mensaje nada más conectar.
    async with bus.subscribe(conversacion_id) as events:
        await websocket.accept()
        logger.info("ws_v2_connected", conversacion_id=conversacion_id)

        async def _enviar() -> None:
            async for event in events:
                await websocket.send_json(event.model_dump(mode="json"))

        emisor = asyncio.create_task(_enviar())
        try:
            while True:
                await websocket.receive_text()  # lanza WebSocketDisconnect al cerrar el cliente
        except WebSocketDisconnect:
            pass
        finally:
            emisor.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await emisor
            logger.info("ws_v2_disconnected", conversacion_id=conversacion_id)
