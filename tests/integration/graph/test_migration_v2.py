"""Migraciones V2.0.0 y V2.1.0: constraints v2, valores por defecto, retirada v1 e idempotencia."""

from __future__ import annotations

from pathlib import Path

import pytest
from neo4j import AsyncDriver
from returns.result import Success
from tests.integration.conftest import seed

from mathtutor.graph.mappers import map_node_to_concepto
from mathtutor.graph.migrations import apply_migrations, split_statements

pytestmark = pytest.mark.integration

MIGRATIONS = Path(__file__).resolve().parents[3] / "scripts" / "migrations"

V2_CONSTRAINTS = {
    "conversacion_id_unique",
    "propuesta_id_unique",
    "observacion_id_unique",
    "cambio_id_unique",
    "documento_id_unique",
    "valoracion_id_unique",
    "importacion_id_unique",
    "importacion_sha_unique",
}


async def _names(driver: AsyncDriver, command: str) -> set[str]:
    records, _, _ = await driver.execute_query(command)
    return {r["name"] for r in records}


@pytest.mark.asyncio
async def test_apply_twice_creates_v2_constraints_and_is_idempotent(
    neo4j_driver: AsyncDriver,
) -> None:
    first = await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS)
    second = await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS)

    assert first == Success(["1.0.0", "2.0.0", "2.1.0"])
    assert second == Success([])
    assert V2_CONSTRAINTS <= await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")
    assert {"propuesta_estado_idx", "conversacion_estado_idx"} <= await _names(
        neo4j_driver, "SHOW INDEXES YIELD name"
    )
    records, _, _ = await neo4j_driver.execute_query("MATCH (m:_Migration) RETURN m.version AS v")
    assert sorted(r["v"] for r in records) == ["1.0.0", "2.0.0", "2.1.0"]


@pytest.mark.asyncio
async def test_defaults_applied_to_existing_seed_nodes(neo4j_driver: AsyncDriver) -> None:
    await seed(neo4j_driver)  # base v1 ya sembrada, como una BD que se actualiza
    assert isinstance(await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS), Success)

    records, _, _ = await neo4j_driver.execute_query(
        "MATCH (c:Concepto) RETURN count(c) AS total, "
        "count(CASE WHEN c.area = 'analisis' THEN 1 END) AS con_area"
    )
    assert records[0]["total"] > 0
    assert records[0]["total"] == records[0]["con_area"]

    records, _, _ = await neo4j_driver.execute_query(
        "MATCH (e:Ejercicio) RETURN count(e) AS total, "
        "count(CASE WHEN e.verificado = true AND e.fuera_de_alcance_v1 = false THEN 1 END) AS ok"
    )
    assert records[0]["total"] > 0
    assert records[0]["total"] == records[0]["ok"]

    nodes, _, _ = await neo4j_driver.execute_query("MATCH (c:Concepto) RETURN c LIMIT 1")
    concepto = map_node_to_concepto({"c": dict(nodes[0]["c"])})
    assert concepto.codigo


@pytest.mark.asyncio
async def test_seed_after_migration_writes_v2_complete_nodes(migrated_driver: AsyncDriver) -> None:
    records, _, _ = await migrated_driver.execute_query(
        "MATCH (c:Concepto) RETURN count(c) AS total, "
        "count(CASE WHEN c.area = 'analisis' THEN 1 END) AS con_area"
    )
    assert records[0]["total"] > 0
    assert records[0]["total"] == records[0]["con_area"]
    records, _, _ = await migrated_driver.execute_query(
        "MATCH (e:Ejercicio) RETURN count(e) AS total, "
        "count(CASE WHEN e.verificado = true AND e.fuera_de_alcance_v1 = false "
        "AND e.area = 'analisis' THEN 1 END) AS ok"
    )
    assert records[0]["total"] > 0
    assert records[0]["total"] == records[0]["ok"]


@pytest.mark.asyncio
async def test_down_then_apply_recreates_v2_schema(neo4j_driver: AsyncDriver) -> None:
    assert isinstance(await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS), Success)
    down = (MIGRATIONS / "V2.0.0__copiloto_DOWN.cypher").read_text(encoding="utf-8")
    for statement in split_statements(down):
        await neo4j_driver.execute_query(statement, database_="neo4j")
    assert not V2_CONSTRAINTS & await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")

    assert await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS) == Success(["2.0.0"])
    assert V2_CONSTRAINTS <= await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")


V1_RETIRADOS = {"intento_id_unique", "sesion_id_unique"}
V1_INDICES_RETIRADOS = {
    "intento_alumna_estado_idx",
    "intento_ejercicio_idx",
    "recommends_prioridad_idx",
}


@pytest.mark.asyncio
async def test_v2_1_drops_v1_schema_and_down_restores_it(neo4j_driver: AsyncDriver) -> None:
    assert isinstance(await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS), Success)
    assert not V1_RETIRADOS & await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")
    assert not V1_INDICES_RETIRADOS & await _names(neo4j_driver, "SHOW INDEXES YIELD name")

    down = (MIGRATIONS / "V2.1.0__retirar_v1_DOWN.cypher").read_text(encoding="utf-8")
    for statement in split_statements(down):
        await neo4j_driver.execute_query(statement, database_="neo4j")
    assert V1_RETIRADOS <= await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")

    assert await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS) == Success(["2.1.0"])
    assert not V1_RETIRADOS & await _names(neo4j_driver, "SHOW CONSTRAINTS YIELD name")
