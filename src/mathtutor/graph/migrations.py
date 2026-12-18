"""Aplicación de migraciones Cypher versionadas (spec 01 §9).

Convención de archivos: ``V{major}.{minor}.{patch}__{descripcion}.cypher`` (los
``*_DOWN.cypher`` son rollbacks manuales y no se aplican). Cada sentencia termina en ``;``
y se ejecuta en su propia transacción (Neo4j no mezcla DDL y escrituras). Las versiones
aplicadas se registran como ``(:_Migration {version})`` (se leen también las ``:Migration``
del runner antiguo).
"""

from __future__ import annotations

import re
from pathlib import Path

from neo4j import AsyncDriver
from returns.result import Failure, Result, Success

from mathtutor.core.logging import get_logger
from mathtutor.graph.repositories import GraphError

logger = get_logger(__name__)

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "scripts" / "migrations"
MIGRATION_PATTERN = re.compile(r"^V(\d+\.\d+\.\d+)__(.+)\.cypher$")


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def discover_migrations(directory: Path) -> list[tuple[str, Path]]:
    """Migraciones ``(versión, ruta)`` ordenadas por versión, sin los ``_DOWN``."""
    found: list[tuple[str, Path]] = []
    for path in directory.glob("V*.cypher"):
        if path.name.endswith("_DOWN.cypher"):
            continue
        match = MIGRATION_PATTERN.match(path.name)
        if match:
            found.append((match.group(1), path))
        else:
            logger.warning("invalid_migration_name", file=path.name)
    return sorted(found, key=lambda item: _version_key(item[0]))


def split_statements(content: str) -> list[str]:
    """Divide un script en sentencias (terminan en ``;`` al final de línea); omite comentarios."""
    statements: list[str] = []
    current: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("--", "//")):
            continue
        current.append(stripped)
        if stripped.endswith(";"):
            statements.append("\n".join(current).rstrip(";").strip())
            current = []
    if current:
        statements.append("\n".join(current).strip())
    return statements


async def _run(
    driver: AsyncDriver, database: str, query: str, params: dict[str, str] | None = None
) -> list[str]:
    """Ejecuta una sentencia en su propia transacción; devuelve la columna ``version`` si existe."""
    records, _, _ = await driver.execute_query(query, params, database_=database)
    return [str(r["version"]) for r in records]


async def apply_migrations(
    driver: AsyncDriver,
    database: str,
    directory: Path,
    target: str | None = None,
) -> Result[list[str], GraphError]:
    """Aplica en orden las migraciones pendientes; devuelve las versiones aplicadas.

    Idempotente: las ya registradas se omiten. ``target`` limita hasta esa versión (inclusive).
    """
    applied_now: list[str] = []
    version = ""
    try:
        await _run(
            driver,
            database,
            "CREATE CONSTRAINT migration_version_unique IF NOT EXISTS "
            "FOR (m:_Migration) REQUIRE m.version IS UNIQUE",
        )
        done = set(
            await _run(
                driver,
                database,
                "MATCH (m:_Migration) RETURN m.version AS version "
                "UNION MATCH (m:Migration) RETURN m.version AS version",
            )
        )
        for version, path in discover_migrations(directory):
            if target is not None and _version_key(version) > _version_key(target):
                break
            if version in done:
                continue
            for statement in split_statements(path.read_text(encoding="utf-8")):
                await _run(driver, database, statement)
            await _run(
                driver,
                database,
                "MERGE (m:_Migration {version: $version}) "
                "SET m.applied_at = datetime(), m.file = $file",
                {"version": version, "file": path.name},
            )
            applied_now.append(version)
            logger.info("migration_applied", version=version)
    except Exception as exc:
        logger.error("migration_failed", version=version, error=str(exc))
        return Failure(
            GraphError(
                code="MIGRATION_FAILED",
                message=str(exc),
                operation="apply_migrations",
                context={"version": version},
            )
        )
    return Success(applied_now)
