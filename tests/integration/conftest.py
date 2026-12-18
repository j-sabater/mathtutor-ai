"""Fixtures de integración: Neo4j real en testcontainer (Spec 04 §2.1, AGENTS.md P6).

Un contenedor por sesión de tests; cada test vacía la BD y carga el currículo semilla,
así no comparte datos con otros tests ni con la BD de desarrollo.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncTransaction
from returns.result import Success

from mathtutor.graph.migrations import apply_migrations
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.graph.seed import seed_curriculum

NEO4J_IMAGE = "neo4j:5.26-community"  # misma versión que docker/docker-compose.yml
NEO4J_PASSWORD = "test-password"


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def neo4j_url() -> Iterator[str]:
    if not _docker_available():
        pytest.skip("Docker no disponible: los tests de integración necesitan testcontainers")
    from testcontainers.neo4j import Neo4jContainer

    with Neo4jContainer(image=NEO4J_IMAGE, password=NEO4J_PASSWORD) as container:
        yield container.get_connection_url()


@pytest_asyncio.fixture
async def neo4j_driver(neo4j_url: str) -> AsyncIterator[AsyncDriver]:
    driver = AsyncGraphDatabase.driver(neo4j_url, auth=("neo4j", NEO4J_PASSWORD))
    await driver.execute_query("MATCH (n) DETACH DELETE n")
    try:
        yield driver
    finally:
        await driver.close()


async def seed(driver: AsyncDriver) -> None:
    """Carga el currículo en una transacción, como ``mathtutor seed``."""

    async def _work(tx: AsyncTransaction) -> None:
        result = await seed_curriculum(Neo4jRepositories.from_transaction(tx))
        assert isinstance(result, Success), result

    async with driver.session() as session:
        await session.execute_write(_work)


@pytest_asyncio.fixture
async def seeded_repos(neo4j_driver: AsyncDriver) -> Neo4jRepositories:
    await seed(neo4j_driver)
    return Neo4jRepositories.from_driver(neo4j_driver, "neo4j")


MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "scripts" / "migrations"


@pytest_asyncio.fixture
async def migrated_driver(neo4j_driver: AsyncDriver) -> AsyncDriver:
    """``neo4j_driver`` con currículo sembrado y migraciones v1+v2 aplicadas.

    Se siembra primero y se migra después, como en una BD v1 que se actualiza: así la migración
    pone ``area``/``verificado``/``fuera_de_alcance_v1`` a los nodos semilla.
    """
    await seed(neo4j_driver)
    result = await apply_migrations(neo4j_driver, "neo4j", MIGRATIONS_DIR)
    assert isinstance(result, Success), result
    return neo4j_driver
