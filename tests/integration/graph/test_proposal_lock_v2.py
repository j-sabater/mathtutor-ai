"""Las queries de resolución de propuestas se serializan: solo una transacción gana."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from neo4j import AsyncDriver

from mathtutor.graph.queries import get_query

pytestmark = pytest.mark.integration

_BASE: dict[str, Any] = {
    "texto_origen": "t",
    "resumen": "r",
    "direccion": "dificultad",
    "intensidad": "leve",
    "cambios_json": "[]",
    "patrones": [],
    "patrones_nuevos_json": "[]",
    "bloque_actual": None,
}


async def _crear_propuesta(driver: AsyncDriver) -> None:
    await driver.execute_query(
        get_query("conversaciones", "create_conversacion"), {"id": "c1", "titulo": "t"}
    )
    await driver.execute_query(
        get_query("propuestas", "create_propuesta"),
        {"id": "p1", "conversacion_id": "c1", "tipo": "estado_curricular", **_BASE},
    )


async def _rows(tx: Any, name: str, params: dict[str, Any]) -> list[Any]:
    result = await tx.run(get_query("propuestas", name), params)
    return [r async for r in result]


async def _carrera(
    driver: AsyncDriver, guarded: str, guarded_params: dict[str, Any], then: str | None = None
) -> None:
    """tx1 gana el bloqueo y resuelve; tx2 espera el lock y su sentencia guardada da 0 filas."""
    lock = {"propuesta_id": "p1"}
    async with driver.session() as s1, driver.session() as s2:
        tx1 = await s1.begin_transaction()
        tx2 = await s2.begin_transaction()
        assert await _rows(tx1, "bloquear_propuesta", lock)
        assert await _rows(tx1, guarded, guarded_params)
        espera = asyncio.create_task(_rows(tx2, "bloquear_propuesta", lock))
        await asyncio.sleep(1)  # tx2 queda bloqueada esperando el lock de tx1
        assert not espera.done()
        if then:
            assert await _rows(tx1, then, {**_MARCAR, **lock})
        await tx1.commit()
        assert await asyncio.wait_for(espera, 10)  # el lock se obtiene, la propuesta existe
        assert await _rows(tx2, guarded, guarded_params) == []
        await tx2.rollback()


_MARCAR: dict[str, Any] = {
    "resumen": "r",
    "editada": False,
    "cambios_json": "[]",
    "patrones": [],
    "patrones_nuevos_json": "[]",
}


@pytest.mark.asyncio
async def test_concurrent_approvals_only_one_wins(neo4j_driver: AsyncDriver) -> None:
    await _crear_propuesta(neo4j_driver)
    await _carrera(neo4j_driver, "aprobar_comprobar", {"propuesta_id": "p1"}, then="aprobar_marcar")


@pytest.mark.asyncio
async def test_concurrent_discards_only_one_wins(neo4j_driver: AsyncDriver) -> None:
    await _crear_propuesta(neo4j_driver)
    await _carrera(neo4j_driver, "descartar", {"id": "p1"})


@pytest.mark.asyncio
async def test_concurrent_reverts_only_one_wins(neo4j_driver: AsyncDriver) -> None:
    await _crear_propuesta(neo4j_driver)
    await neo4j_driver.execute_query('MATCH (p:Propuesta {id: "p1"}) SET p.estado = "aprobada"')
    await _carrera(neo4j_driver, "revertir_marcar", {"propuesta_id": "p1"})
