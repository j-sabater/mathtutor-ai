"""EventBus: suscripción por conversación, memory.updated global, desbordes (spec 03 A11)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from mathtutor.agent.conversation.events import EventBus, EventType, WsEvent
from mathtutor.core.clock import FixedClock

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)

pytestmark = pytest.mark.unit


def _evento(conv: str, n: int = 0, tipo: EventType = "message.delta") -> WsEvent:
    return WsEvent(
        type=tipo,
        conversacion_id=conv,
        turn_id="t1",
        data={"n": n},
        timestamp=AHORA,
    )


@pytest.mark.asyncio
async def test_suscriptor_recibe_solo_su_conversacion_y_memory_updated() -> None:
    bus = EventBus()
    async with bus.subscribe("c1") as it:
        bus.publish(_evento("c2", 1))
        bus.publish(_evento("c1", 2))
        bus.publish_memory_updated(FixedClock(AHORA))
        primero = await asyncio.wait_for(anext(it), 1)
        segundo = await asyncio.wait_for(anext(it), 1)
    assert primero.data == {"n": 2}
    assert segundo.type == "memory.updated"
    assert segundo.conversacion_id == "*"
    assert segundo.turn_id == ""
    assert segundo.timestamp == AHORA


@pytest.mark.asyncio
async def test_suscripcion_none_recibe_todo() -> None:
    bus = EventBus()
    async with bus.subscribe(None) as it:
        bus.publish(_evento("c1", 1))
        bus.publish(_evento("c2", 2))
        a = await asyncio.wait_for(anext(it), 1)
        b = await asyncio.wait_for(anext(it), 1)
    assert [a.conversacion_id, b.conversacion_id] == ["c1", "c2"]


@pytest.mark.asyncio
async def test_salir_del_contexto_cancela_la_suscripcion() -> None:
    bus = EventBus()
    async with bus.subscribe("c1"):
        assert bus.subscriber_count == 1
    assert bus.subscriber_count == 0
    bus.publish(_evento("c1"))  # sin suscriptores: no falla


@pytest.mark.asyncio
async def test_desbordamiento_descarta_los_mas_antiguos() -> None:
    bus = EventBus()
    async with bus.subscribe("c1") as it:
        for n in range(1005):
            bus.publish(_evento("c1", n))
        primero = await asyncio.wait_for(anext(it), 1)
    assert primero.data == {"n": 5}
