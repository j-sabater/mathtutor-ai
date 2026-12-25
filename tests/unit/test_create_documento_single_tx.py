"""``create_documento`` no hace lecturas tras confirmar la transacción (no hay fallo posterior)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from neo4j import AsyncDriver
from returns.result import Success

from mathtutor.domain.memory import ArchivoDocumento, Documento, VerificacionDocumento
from mathtutor.graph.memory_repository import Neo4jMemoryRepository

CREADO = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def data(self) -> list[dict[str, Any]]:
        return self._rows


class _Tx:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def run(self, query: str, params: dict[str, Any]) -> _Result:
        self.queries.append(query)
        if "CREATE (d:Documento" in query:
            return _Result([{"id": params["id"], "created_at": CREADO}])
        return _Result([{"codigo": c} for c in params.get("codigos", [])])


class _Session:
    def __init__(self, driver: _Driver) -> None:
        self._driver = driver

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute_write(self, fn: Any) -> None:
        tx = _Tx()
        await fn(tx)
        self._driver.tx_queries = tx.queries


class _Driver:
    def __init__(self) -> None:
        self.tx_queries: list[str] = []
        self.reads = 0

    def session(self, **_: Any) -> _Session:
        return _Session(self)

    async def execute_query(self, *_: Any, **__: Any) -> Any:
        self.reads += 1
        raise AssertionError("lectura fuera de la transacción")


@pytest.mark.asyncio
async def test_create_documento_returns_db_created_at_without_a_second_read() -> None:
    driver = _Driver()
    repo = Neo4jMemoryRepository(cast(AsyncDriver, driver), "neo4j")
    d = Documento(
        id="d1",
        tipo="apuntes",
        titulo="T",
        archivos=[
            ArchivoDocumento(variante="unico", ruta_relativa="a.pdf", sha256="a" * 64, paginas=1)
        ],
        raiz_documentos="C:/Docs",
        plantilla_version="v1",
        prompt_version="p1",
        verificacion=VerificacionDocumento(total=1, verificados=1),
        created_at=datetime(2000, 1, 1, tzinfo=UTC),
    )
    result = await repo.create_documento(d, "c1", ["DER-03"], [], None)
    assert isinstance(result, Success)
    assert result.unwrap().created_at == CREADO
    assert driver.reads == 0
    assert len(driver.tx_queries) == 3  # crear, conceptos, patrones
