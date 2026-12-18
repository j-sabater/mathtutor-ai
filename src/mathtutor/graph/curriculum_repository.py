"""Repositorio del currículo en Neo4j: escrituras idempotentes que usa ``seed_curriculum``."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeAlias

from neo4j import AsyncTransaction
from returns.result import Failure, Result, Success

from mathtutor.domain.entities import Concepto, Ejercicio, TipoPrerequisito, User
from mathtutor.graph.queries import get_query
from mathtutor.graph.repositories import GraphError

CypherExecutor: TypeAlias = Callable[[str, dict[str, Any]], Awaitable[list[dict[str, Any]]]]
"""Ejecuta una query parametrizada y devuelve los records como dicts."""


def transaction_executor(tx: AsyncTransaction) -> CypherExecutor:
    """Todas las queries dentro de una transacción explícita (commit/rollback externos)."""

    async def _run(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        result = await tx.run(query, params)
        return await result.data()

    return _run


@dataclass
class Neo4jCurriculumRepository:
    """Implementa ``SeedRepository`` (``graph/seed.py``) sobre Neo4j."""

    execute_cypher: CypherExecutor

    @classmethod
    def from_transaction(cls, tx: AsyncTransaction) -> Neo4jCurriculumRepository:
        return cls(execute_cypher=transaction_executor(tx))

    async def _execute(
        self, query: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        return await self.execute_cypher(query, params or {})

    async def upsert_concepto(self, concepto: Concepto) -> Result[None, GraphError]:
        """Crea o actualiza un concepto por ``codigo`` (idempotente; conserva el id)."""
        query = get_query("conceptos", "upsert")
        params = {
            "id": concepto.id,
            "codigo": concepto.codigo,
            "nombre": concepto.nombre,
            "bloque": concepto.bloque.value,
            "nivel": concepto.nivel,
            "descripcion": concepto.descripcion,
            "latex_definicion": concepto.latex_definicion,
            "prerequisitos_codigos": concepto.prerequisitos_codigos,
        }
        await self._execute(query, params)
        return Success(None)

    async def add_prerequisite(
        self, from_codigo: str, to_codigo: str, tipo: TipoPrerequisito, peso: float
    ) -> Result[None, GraphError]:
        """``(from_codigo)-[:PREREQUISITE_OF]->(to_codigo)``: ``from`` es el prerrequisito."""
        query = get_query("conceptos", "add_prerequisite")
        await self._execute(
            query,
            {"from_codigo": from_codigo, "to_codigo": to_codigo, "tipo": tipo.value, "peso": peso},
        )
        return Success(None)

    async def upsert_ejercicio(
        self, ejercicio: Ejercicio, tests: list[tuple[str, float, bool]]
    ) -> Result[None, GraphError]:
        """Crea o actualiza un ejercicio por ``id`` y reemplaza sus aristas :TESTS."""
        params = {
            "id": ejercicio.id,
            "enunciado_latex": str(ejercicio.enunciado_latex),
            "enunciado_texto": ejercicio.enunciado_texto,
            "tipo": ejercicio.tipo.value,
            "dificultad": ejercicio.dificultad,
            "tiempo_estimado": ejercicio.tiempo_estimado,
            "fuente": ejercicio.fuente.value,
            "metadata_json": ejercicio.metadata_json,
            "solucion_canonica_latex": (
                str(ejercicio.solucion_canonica_latex)
                if ejercicio.solucion_canonica_latex is not None
                else None
            ),
            "pasos_solucion": ejercicio.pasos_solucion,
        }
        await self._execute(get_query("ejercicios", "upsert"), params)

        link_query = get_query("ejercicios", "link_concepto")
        for codigo, peso, principal in tests:
            linked = await self._execute(
                link_query,
                {
                    "ejercicio_id": ejercicio.id,
                    "concepto_codigo": codigo,
                    "peso": peso,
                    "es_principal": principal,
                },
            )
            if not linked:
                return Failure(
                    GraphError(
                        code="NOT_FOUND",
                        message=f"Concepto {codigo} no existe para :TESTS de {ejercicio.id}",
                        operation="upsert_ejercicio",
                    )
                )
        return Success(None)

    async def upsert_user(self, user: User) -> Result[None, GraphError]:
        """Crea o actualiza un usuario por ``id``."""
        await self._execute(
            get_query("usuarios", "upsert"),
            {"id": user.id, "nombre": user.nombre, "email": user.email, "rol": user.rol.value},
        )
        return Success(None)
