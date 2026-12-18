"""Eventos de conversación y bus en proceso (spec 03 A11, spec 05 §14.2)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field

from mathtutor.core.clock import Clock

logger = structlog.get_logger(__name__)

EventType = Literal[
    "turn.started",
    "message.delta",
    "tool.started",
    "tool.progress",
    "tool.finished",
    "proposal.created",
    "document.created",
    "turn.finished",
    "turn.failed",
    "memory.updated",
    "llm.unavailable",
]

QUEUE_MAXSIZE = 1000


class WsEvent(BaseModel):
    """Evento emitido durante un turno de conversación.

    Attributes:
        type: Tipo de evento.
        conversacion_id: Conversación origen (``"*"`` para eventos globales).
        turn_id: Identificador del turno (vacío si es global).
        data: Carga útil específica del tipo.
        timestamp: Instante de emisión.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: EventType
    conversacion_id: str
    turn_id: str
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime


class _Subscriber:
    def __init__(self, conversacion_id: str | None) -> None:
        self.conversacion_id = conversacion_id
        self.queue: asyncio.Queue[WsEvent] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)

    def wants(self, event: WsEvent) -> bool:
        return (
            self.conversacion_id is None
            or event.conversacion_id == self.conversacion_id
            or event.type == "memory.updated"
        )

    def offer(self, event: WsEvent) -> None:
        if self.queue.full():
            self.queue.get_nowait()
            logger.warning(
                "event_dropped",
                reason="subscriber_queue_full",
                conversacion_id=event.conversacion_id,
                event_type=event.type,
            )
        self.queue.put_nowait(event)


class EventBus:
    """Bus pub/sub en proceso; ``publish`` nunca bloquea al emisor."""

    def __init__(self) -> None:
        self._subscribers: set[_Subscriber] = set()

    @property
    def subscriber_count(self) -> int:
        """Número de suscriptores activos."""
        return len(self._subscribers)

    def subscribe(
        self, conversacion_id: str | None
    ) -> AbstractAsyncContextManager[AsyncIterator[WsEvent]]:
        """Suscribe a una conversación (``None`` = todas) mientras dure el contexto."""
        return self._subscription(conversacion_id)

    @asynccontextmanager
    async def _subscription(
        self, conversacion_id: str | None
    ) -> AsyncIterator[AsyncIterator[WsEvent]]:
        sub = _Subscriber(conversacion_id)
        self._subscribers.add(sub)

        async def _iterate() -> AsyncIterator[WsEvent]:
            while True:
                yield await sub.queue.get()

        try:
            yield _iterate()
        finally:
            self._subscribers.discard(sub)

    def publish(self, event: WsEvent) -> None:
        """Entrega el evento a los suscriptores interesados sin bloquear."""
        for sub in tuple(self._subscribers):
            if sub.wants(event):
                sub.offer(event)

    def publish_memory_updated(self, clock: Clock) -> None:
        """Emite ``memory.updated`` global a todos los suscriptores."""
        self.publish(
            WsEvent(
                type="memory.updated",
                conversacion_id="*",
                turn_id="",
                timestamp=clock.now(),
            )
        )
