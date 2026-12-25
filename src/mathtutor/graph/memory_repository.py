"""Repositorio de memoria conversacional sobre Neo4j (spec 01 §4.7-4.9).

Las lecturas usan ``driver.execute_query``; aprobar, descartar y revertir ejecutan todas sus
sentencias en UNA transacción (``execute_write``). Un ``CONFLICT``/``NOT_FOUND`` dentro de la
transacción se señala con una excepción privada para que el driver haga rollback completo
(devolver un ``Failure`` desde la función transaccional confirmaría los cambios parciales).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, TypeVar

import structlog
from neo4j import AsyncDriver, AsyncManagedTransaction, Query
from neo4j.exceptions import DriverError, Neo4jError
from returns.result import Failure, Result, Success

from mathtutor.domain.entities import Ejercicio, FuenteEjercicio
from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioAplicado,
    ConceptoCoincidencia,
    ContextoReversion,
    Conversacion,
    Documento,
    DocumentoDetalle,
    DocumentoEnRaiz,
    DocumentoListado,
    EjercicioDocumento,
    EstadoAlumna,
    EstadoLinea,
    EstadoPropuesta,
    GrafoConocimiento,
    ObservacionResumen,
    PatronResumen,
    Propuesta,
    TipoPropuesta,
    Valoracion,
    VecindarioConcepto,
)
from mathtutor.domain.proposals import (
    compute_reversion,
    con_niveles_aplicados,
    conceptos_con_pendientes,
    nivel_a_aplicar,
    rank_conceptos,
)
from mathtutor.graph.curriculum_repository import CypherExecutor
from mathtutor.graph.mappers import (
    map_record_to_conversacion,
    map_record_to_created_at,
    map_record_to_documento_detalle,
    map_record_to_documento_en_raiz,
    map_record_to_documento_listado,
    map_record_to_ejercicio,
    map_record_to_estado_alumna,
    map_record_to_estado_linea,
    map_record_to_nodo_grafo,
    map_record_to_propuesta,
    map_record_to_valoracion,
    map_record_to_vecindario,
    map_to_observacion_resumen,
)
from mathtutor.graph.queries import get_query
from mathtutor.graph.repositories import GraphError

_log = structlog.get_logger(__name__)

T = TypeVar("T")

MAX_DOCUMENTOS = 200
MAX_REFERENCIAS = 200
Rows = list[dict[str, Any]]


class _Abort(Exception):  # noqa: N818 - señal interna de rollback, no un error público
    """Aborta la transacción en curso (rollback) y transporta el ``GraphError`` a devolver."""

    def __init__(self, error: GraphError) -> None:
        super().__init__(error.message)
        self.error = error


def _err(code: str, message: str, operation: str, **context: Any) -> GraphError:
    return GraphError(code=code, message=message, operation=operation, context=context)


def _json_cambios(p: Propuesta) -> str:
    return json.dumps([c.model_dump(mode="json") for c in p.cambios])


def _json_patrones(p: Propuesta) -> str:
    return json.dumps([n.model_dump(mode="json") for n in p.patrones_nuevos])


def _pesos_tests(conceptos: list[str]) -> list[tuple[str, float]]:
    """Reparto de ``:TESTS`` (suma 1.0, spec 01 §2.2): el primer concepto es el principal."""
    unicos = list(dict.fromkeys(conceptos))
    resto = round(1 / len(unicos), 4)
    return [
        (c, resto if i else round(1 - resto * (len(unicos) - 1), 4)) for i, c in enumerate(unicos)
    ]


def _faltan(pedidos: list[str], encontrados: list[str]) -> list[str]:
    return sorted(set(pedidos) - set(encontrados))


class Neo4jMemoryRepository:
    """Implementa ``MemoryRepository`` con las queries de ``graph/queries``."""

    def __init__(self, driver: AsyncDriver, database: str) -> None:
        self._driver = driver
        self._database = database

    # ── Helpers ─────────────────────────────────────────────────────────────

    async def _read(self, category: str, name: str, params: dict[str, Any]) -> Rows:
        records, _summary, _keys = await self._driver.execute_query(
            Query(get_query(category, name)), params, database_=self._database
        )
        return [record.data() for record in records]

    async def _guard(
        self, operation: str, work: Callable[[], Awaitable[Result[T, GraphError]]]
    ) -> Result[T, GraphError]:
        try:
            return await work()
        except _Abort as abort:
            return Failure(abort.error)
        except Neo4jError as exc:
            _log.error("graph.memory.db_error", operation=operation, error=str(exc))
            return Failure(_err("DB_ERROR", str(exc), operation))
        except DriverError as exc:
            _log.error("graph.memory.driver_error", operation=operation, error=str(exc))
            return Failure(_err("DB_ERROR", str(exc), operation))
        except (ValueError, KeyError, TypeError) as exc:
            return Failure(_err("MAPPING_ERROR", str(exc), operation))

    async def _write(
        self, operation: str, work: Callable[[CypherExecutor], Awaitable[None]]
    ) -> Result[None, GraphError]:
        async def _tx(tx: AsyncManagedTransaction) -> None:
            async def _run_in_tx(query: str, params: dict[str, Any]) -> Rows:
                result = await tx.run(query, params)
                return await result.data()

            await work(_run_in_tx)

        async def _run() -> Result[None, GraphError]:
            async with self._driver.session(database=self._database) as session:
                await session.execute_write(_tx)
            return Success(None)

        return await self._guard(operation, _run)

    @staticmethod
    async def _tx_rows(
        run: CypherExecutor, category: str, name: str, params: dict[str, Any]
    ) -> Rows:
        return await run(get_query(category, name), params)

    # ── Conversaciones ──────────────────────────────────────────────────────

    async def create_conversacion(self, c: Conversacion) -> Result[Conversacion, GraphError]:
        async def _go() -> Result[Conversacion, GraphError]:
            rows = await self._read(
                "conversaciones", "create_conversacion", {"id": c.id, "titulo": c.titulo}
            )
            return Success(map_record_to_conversacion(rows[0]))

        return await self._guard("create_conversacion", _go)

    async def get_conversacion(self, id: str) -> Result[Conversacion, GraphError]:
        async def _go() -> Result[Conversacion, GraphError]:
            rows = await self._read("conversaciones", "get_conversacion", {"id": id})
            if not rows:
                return Failure(
                    _err("NOT_FOUND", f"Conversación {id} no existe", "get_conversacion")
                )
            return Success(map_record_to_conversacion(rows[0]))

        return await self._guard("get_conversacion", _go)

    async def list_conversaciones(
        self, incluir_archivadas: bool
    ) -> Result[list[Conversacion], GraphError]:
        async def _go() -> Result[list[Conversacion], GraphError]:
            rows = await self._read(
                "conversaciones", "list_conversaciones", {"incluir_archivadas": incluir_archivadas}
            )
            return Success([map_record_to_conversacion(r) for r in rows])

        return await self._guard("list_conversaciones", _go)

    async def update_conversacion(
        self, id: str, titulo: str | None, estado: str | None, ahora: datetime
    ) -> Result[Conversacion, GraphError]:
        async def _go() -> Result[Conversacion, GraphError]:
            rows = await self._read(
                "conversaciones",
                "update_conversacion",
                {"id": id, "titulo": titulo, "estado": estado},
            )
            if not rows:
                return Failure(
                    _err("NOT_FOUND", f"Conversación {id} no existe", "update_conversacion")
                )
            return Success(map_record_to_conversacion(rows[0]))

        return await self._guard("update_conversacion", _go)

    async def touch_conversacion(self, id: str, ahora: datetime) -> Result[None, GraphError]:
        async def _go() -> Result[None, GraphError]:
            rows = await self._read("conversaciones", "touch_conversacion", {"id": id})
            if not rows:
                return Failure(
                    _err("NOT_FOUND", f"Conversación {id} no existe", "touch_conversacion")
                )
            return Success(None)

        return await self._guard("touch_conversacion", _go)

    # ── Propuestas ──────────────────────────────────────────────────────────

    async def create_propuesta(self, p: Propuesta) -> Result[Propuesta, GraphError]:
        async def _go() -> Result[Propuesta, GraphError]:
            rows = await self._read(
                "propuestas",
                "create_propuesta",
                {
                    "id": p.id,
                    "conversacion_id": p.conversacion_id,
                    "tipo": p.tipo.value,
                    "texto_origen": p.texto_origen,
                    "resumen": p.resumen,
                    "direccion": p.direccion.value if p.direccion else None,
                    "intensidad": p.intensidad.value if p.intensidad else None,
                    "cambios_json": _json_cambios(p),
                    "patrones": list(p.patrones),
                    "patrones_nuevos_json": _json_patrones(p),
                    "bloque_actual": p.bloque_actual,
                },
            )
            if not rows:
                return Failure(
                    _err(
                        "NOT_FOUND",
                        f"Conversación {p.conversacion_id} no existe",
                        "create_propuesta",
                    )
                )
            return Success(map_record_to_propuesta(rows[0]))

        return await self._guard("create_propuesta", _go)

    async def get_propuesta(self, id: str) -> Result[Propuesta, GraphError]:
        async def _go() -> Result[Propuesta, GraphError]:
            rows = await self._read("propuestas", "get_propuesta", {"id": id})
            if not rows:
                return Failure(_err("NOT_FOUND", f"Propuesta {id} no existe", "get_propuesta"))
            return Success(map_record_to_propuesta(rows[0]))

        return await self._guard("get_propuesta", _go)

    async def list_propuestas(
        self, estado: EstadoPropuesta | None, conversacion_id: str | None
    ) -> Result[list[Propuesta], GraphError]:
        async def _go() -> Result[list[Propuesta], GraphError]:
            rows = await self._read(
                "propuestas",
                "list_propuestas",
                {
                    "estado": estado.value if estado else None,
                    "conversacion_id": conversacion_id,
                },
            )
            return Success([map_record_to_propuesta(r) for r in rows])

        return await self._guard("list_propuestas", _go)

    # ── Lecturas auxiliares para construir propuestas ───────────────────────

    async def get_niveles(
        self, alumna_id: str, codigos: list[str]
    ) -> Result[dict[str, float | None], GraphError]:
        async def _go() -> Result[dict[str, float | None], GraphError]:
            if not codigos:
                return Success({})
            rows = await self._read(
                "memoria", "niveles", {"alumna_id": alumna_id, "codigos": codigos}
            )
            desconocidos = [r["codigo"] for r in rows if not r["existe"]]
            if desconocidos:
                return Failure(
                    _err(
                        "NOT_FOUND",
                        "Conceptos inexistentes: " + ", ".join(desconocidos),
                        "get_niveles",
                        codigos=desconocidos,
                    )
                )
            return Success({r["codigo"]: r["nivel"] for r in rows})

        return await self._guard("get_niveles", _go)

    async def existing_patrones(self, codigos: list[str]) -> Result[set[str], GraphError]:
        async def _go() -> Result[set[str], GraphError]:
            if not codigos:
                return Success(set())
            rows = await self._read("memoria", "patrones_existentes", {"codigos": codigos})
            return Success({r["codigo"] for r in rows})

        return await self._guard("existing_patrones", _go)

    async def existing_conceptos(self, codigos: list[str]) -> Result[set[str], GraphError]:
        async def _go() -> Result[set[str], GraphError]:
            if not codigos:
                return Success(set())
            rows = await self._read("memoria", "conceptos_existentes", {"codigos": codigos})
            return Success({r["codigo"] for r in rows})

        return await self._guard("existing_conceptos", _go)

    # ── Resolución de propuestas (transaccional) ────────────────────────────

    async def approve_propuesta(
        self,
        p: Propuesta,
        alumna_id: str,
        observacion_id: str | None,
        cambios: list[CambioAAplicar],
        ahora: datetime,
    ) -> Result[list[CambioAplicado], GraphError]:
        """Aprueba ``p`` aplicando ``cambios`` en una transacción (spec 01 §4.8).

        Orden: bloqueo de la propuesta → comprobar pendiente (CONFLICT) → bloqueo de la alumna
        → leer niveles reales → patrones nuevos → Observacion → cambios (nivel según
        ``nivel_a_aplicar`` sobre el nivel real) → enlaces de patrones → marcar aprobada con los
        niveles aplicados. ``ahora`` se reserva: los instantes los fija la BD con ``datetime()``.
        """
        op = "approve_propuesta"
        es_patron = p.tipo == TipoPropuesta.PATRON
        if not es_patron and observacion_id is None:
            return Failure(_err("INVALID", "Falta observacion_id", op))

        aplicados: list[CambioAplicado] = []

        async def _work(run: CypherExecutor) -> None:
            aplicados.clear()  # la transacción gestionada puede reintentarse
            actuales: dict[str, float | None] = {}
            pid = {"propuesta_id": p.id}
            if not await self._tx_rows(run, "propuestas", "bloquear_propuesta", pid):
                raise _Abort(_err("NOT_FOUND", f"Propuesta {p.id} no existe", op))
            if not await self._tx_rows(run, "propuestas", "aprobar_comprobar", pid):
                raise _Abort(_err("CONFLICT", f"Propuesta {p.id} no está pendiente", op))
            if cambios:
                # Serializa las aprobaciones de la alumna: la lectura siguiente ve el nivel
                # confirmado por cualquier aprobación concurrente (sin actualizaciones perdidas).
                await self._tx_rows(run, "propuestas", "bloquear_alumna", {"alumna_id": alumna_id})
                codigos = [c.concepto_codigo for c in cambios]
                niveles = await self._tx_rows(
                    run, "memoria", "niveles", {"alumna_id": alumna_id, "codigos": codigos}
                )
                actuales = {r["codigo"]: r["nivel"] for r in niveles}
                desconocidos = [r["codigo"] for r in niveles if not r["existe"]]
                if desconocidos:
                    raise _Abort(
                        _err(
                            "NOT_FOUND",
                            "Conceptos inexistentes: " + ", ".join(desconocidos),
                            op,
                            codigos=desconocidos,
                        )
                    )
            for n in p.patrones_nuevos:
                await self._tx_rows(
                    run,
                    "propuestas",
                    "aprobar_crear_patron",
                    {
                        **pid,
                        "id": n.codigo,
                        "codigo": n.codigo,
                        "nombre": n.nombre,
                        "descripcion": n.descripcion,
                        "concepto_codigo": n.concepto_codigo,
                        "severidad": n.severidad,
                        "ejemplo_latex": n.ejemplo_latex,
                        "correccion_latex": n.correccion_latex,
                    },
                )
            if not es_patron:
                oid = {**pid, "observacion_id": observacion_id}
                creada = await self._tx_rows(
                    run,
                    "propuestas",
                    "aprobar_crear_observacion",
                    {
                        **oid,
                        "resumen": p.resumen,
                        "direccion": p.direccion.value if p.direccion else "neutra",
                        "intensidad": p.intensidad.value if p.intensidad else None,
                    },
                )
                if not creada:
                    raise _Abort(_err("CONFLICT", f"Propuesta {p.id} no está pendiente", op))
                for c in cambios:
                    aplicado = await self._tx_rows(
                        run,
                        "propuestas",
                        "aprobar_aplicar_cambio",
                        {
                            **oid,
                            "alumna_id": alumna_id,
                            "cambio_id": c.cambio_id,
                            "concepto_codigo": c.concepto_codigo,
                            "nivel_nuevo": nivel_a_aplicar(c, actuales.get(c.concepto_codigo)),
                        },
                    )
                    if aplicado:
                        aplicados.append(
                            CambioAplicado(
                                cambio_id=aplicado[0]["cambio_id"],
                                concepto_codigo=aplicado[0]["concepto_codigo"],
                                nivel_anterior=aplicado[0]["nivel_anterior"],
                                nivel_nuevo=aplicado[0]["nivel_nuevo"],
                            )
                        )
                    else:
                        raise _Abort(
                            _err(
                                "NOT_FOUND",
                                f"No se pudo aplicar el cambio de {c.concepto_codigo}",
                                op,
                                codigos=[c.concepto_codigo],
                            )
                        )
                for codigo in p.patrones:
                    enlazado = await self._tx_rows(
                        run,
                        "propuestas",
                        "aprobar_enlazar_patron",
                        {**oid, "codigo": codigo},
                    )
                    if not enlazado:
                        raise _Abort(
                            _err("NOT_FOUND", f"Patrón {codigo} no existe", op, codigos=[codigo])
                        )
            marcada = await self._tx_rows(
                run,
                "propuestas",
                "aprobar_marcar",
                {
                    **pid,
                    "resumen": p.resumen,
                    "editada": p.editada,
                    "cambios_json": _json_cambios(con_niveles_aplicados(p, aplicados)),
                    "patrones": list(p.patrones),
                    "patrones_nuevos_json": _json_patrones(p),
                },
            )
            if not marcada:
                raise _Abort(_err("CONFLICT", f"Propuesta {p.id} no está pendiente", op))

        escrito = await self._write(op, _work)
        if isinstance(escrito, Failure):
            return Failure(escrito.failure())
        return Success(list(aplicados))

    async def discard_propuesta(self, id: str, ahora: datetime) -> Result[None, GraphError]:
        op = "discard_propuesta"

        async def _work(run: CypherExecutor) -> None:
            if not await self._tx_rows(
                run, "propuestas", "bloquear_propuesta", {"propuesta_id": id}
            ):
                raise _Abort(_err("NOT_FOUND", f"Propuesta {id} no existe", op))
            if not await self._tx_rows(run, "propuestas", "descartar", {"id": id}):
                raise _Abort(_err("CONFLICT", f"Propuesta {id} no está pendiente", op))

        return await self._write(op, _work)

    async def get_reversion_context(
        self, propuesta_id: str, alumna_id: str
    ) -> Result[list[ContextoReversion], GraphError]:
        async def _go() -> Result[list[ContextoReversion], GraphError]:
            propuesta = await self.get_propuesta(propuesta_id)
            if isinstance(propuesta, Failure):
                return Failure(propuesta.failure())
            estimaciones = {
                c.concepto_codigo: c.estimacion_inicial for c in propuesta.unwrap().cambios
            }
            rows = await self._read(
                "propuestas",
                "reversion_contexto",
                {"propuesta_id": propuesta_id, "alumna_id": alumna_id},
            )
            return Success(
                [
                    ContextoReversion(
                        concepto_codigo=r["concepto_codigo"],
                        nivel_anterior=r["nivel_anterior"],
                        nivel_nuevo=r["nivel_nuevo"],
                        nivel_actual=r["nivel_actual"],
                        hubo_cambios_posteriores=bool(r["hubo_cambios_posteriores"]),
                        estimacion_inicial=estimaciones.get(r["concepto_codigo"]),
                    )
                    for r in rows
                ]
            )

        return await self._guard("get_reversion_context", _go)

    async def revert_propuesta(
        self, propuesta_id: str, alumna_id: str, ahora: datetime
    ) -> Result[None, GraphError]:
        """Revierte una propuesta aprobada (spec 01 §4.9); CONFLICT si no está aprobada.

        Los niveles a restaurar se calculan DENTRO de la transacción bloqueada (tras
        ``revertir_marcar``) para no perder cambios concurrentes.
        """
        op = "revert_propuesta"

        async def _work(run: CypherExecutor) -> None:
            pid = {"propuesta_id": propuesta_id}
            if not await self._tx_rows(run, "propuestas", "bloquear_propuesta", pid):
                raise _Abort(_err("NOT_FOUND", f"Propuesta {propuesta_id} no existe", op))
            fila = await self._tx_rows(run, "propuestas", "get_propuesta", {"id": propuesta_id})
            propuesta = map_record_to_propuesta(fila[0])
            codigos_patron = [n.codigo for n in propuesta.patrones_nuevos]
            es_patron = propuesta.tipo == TipoPropuesta.PATRON
            if es_patron and codigos_patron:
                refs = await self._tx_rows(
                    run,
                    "propuestas",
                    "revertir_patron_referencias",
                    {**pid, "codigos": codigos_patron},
                )
                en_uso = [r["codigo"] for r in refs if r["referencias"] > 0]
                if en_uso:
                    raise _Abort(
                        _err(
                            "CONFLICT",
                            "Patrones en uso: " + ", ".join(en_uso),
                            op,
                            codigos=en_uso,
                        )
                    )
            if not await self._tx_rows(run, "propuestas", "revertir_marcar", pid):
                raise _Abort(_err("CONFLICT", f"Propuesta {propuesta_id} no está aprobada", op))
            estimaciones = {c.concepto_codigo: c.estimacion_inicial for c in propuesta.cambios}
            contexto = await self._tx_rows(
                run,
                "propuestas",
                "reversion_contexto",
                {**pid, "alumna_id": alumna_id},
            )
            for fila_ctx in contexto:
                codigo = fila_ctx["concepto_codigo"]
                restaurado = compute_reversion(
                    ContextoReversion(
                        concepto_codigo=codigo,
                        nivel_anterior=fila_ctx["nivel_anterior"],
                        nivel_nuevo=fila_ctx["nivel_nuevo"],
                        nivel_actual=fila_ctx["nivel_actual"],
                        hubo_cambios_posteriores=bool(fila_ctx["hubo_cambios_posteriores"]),
                        estimacion_inicial=estimaciones.get(codigo),
                    )
                )
                params: dict[str, Any] = {
                    **pid,
                    "alumna_id": alumna_id,
                    "cambio_id": uuid.uuid4().hex,
                    "concepto_codigo": codigo,
                }
                if restaurado is None:
                    filas = await self._tx_rows(
                        run, "propuestas", "revertir_borrar_mastery", params
                    )
                else:
                    filas = await self._tx_rows(
                        run,
                        "propuestas",
                        "revertir_cambio",
                        {**params, "nivel_restaurado": restaurado},
                    )
                if not filas:
                    raise _Abort(
                        _err(
                            "NOT_FOUND",
                            f"No se pudo revertir el cambio de {codigo}",
                            op,
                            codigos=[codigo],
                        )
                    )
            if es_patron and codigos_patron:
                await self._tx_rows(
                    run, "propuestas", "revertir_borrar_patron", {**pid, "codigos": codigos_patron}
                )

        return await self._write(op, _work)

    # ── Lecturas de memoria ─────────────────────────────────────────────────

    async def get_estado_alumna(
        self, alumna_id: str, max_observaciones: int
    ) -> Result[EstadoAlumna, GraphError]:
        async def _go() -> Result[EstadoAlumna, GraphError]:
            rows = await self._read(
                "memoria",
                "estado_alumna",
                {"alumna_id": alumna_id, "max_observaciones": max_observaciones},
            )
            return Success(map_record_to_estado_alumna(rows[0]))

        return await self._guard("get_estado_alumna", _go)

    async def get_vecindario(
        self, codigo: str, alumna_id: str, max_observaciones: int, max_documentos: int
    ) -> Result[VecindarioConcepto, GraphError]:
        async def _go() -> Result[VecindarioConcepto, GraphError]:
            rows = await self._read(
                "memoria",
                "vecindario",
                {
                    "codigo": codigo,
                    "alumna_id": alumna_id,
                    "max_observaciones": max_observaciones,
                    "max_documentos": max_documentos,
                },
            )
            if not rows:
                return Failure(
                    _err(
                        "NOT_FOUND",
                        f"Concepto {codigo} no existe",
                        "get_vecindario",
                        codigos=[codigo],
                    )
                )
            return Success(map_record_to_vecindario(rows[0]))

        return await self._guard("get_vecindario", _go)

    async def get_historial(
        self, codigo: str | None, desde: datetime | None, limite: int
    ) -> Result[list[ObservacionResumen], GraphError]:
        async def _go() -> Result[list[ObservacionResumen], GraphError]:
            rows = await self._read(
                "memoria",
                "historial_observaciones",
                {"concepto_codigo": codigo, "incluir_revertidas": False, "limite": limite},
            )
            # Orden descendente por fecha + LIMIT en la query: filtrar por fecha después es exacto.
            resultado = [map_to_observacion_resumen(r) for r in rows]
            if desde is not None:
                resultado = [o for o in resultado if o.fecha >= desde]
            return Success(resultado)

        return await self._guard("get_historial", _go)

    async def buscar_conceptos(
        self, texto: str, limite: int
    ) -> Result[list[ConceptoCoincidencia], GraphError]:
        async def _go() -> Result[list[ConceptoCoincidencia], GraphError]:
            rows = await self._read("memoria", "todos_conceptos_texto", {})
            catalogo = [(r["codigo"], r["nombre"], r["descripcion"] or "") for r in rows]
            return Success(rank_conceptos(texto, catalogo, limite))

        return await self._guard("buscar_conceptos", _go)

    async def buscar_patrones(
        self, texto: str | None, concepto: str | None, limite: int
    ) -> Result[list[PatronResumen], GraphError]:
        async def _go() -> Result[list[PatronResumen], GraphError]:
            rows = await self._read(
                "memoria",
                "buscar_patrones",
                {"texto": texto or "", "concepto_codigo": concepto, "limite": limite},
            )
            return Success([PatronResumen.model_validate(r) for r in rows])

        return await self._guard("buscar_patrones", _go)

    async def get_estado_linea(self, alumna_id: str) -> Result[EstadoLinea, GraphError]:
        async def _go() -> Result[EstadoLinea, GraphError]:
            rows = await self._read("memoria", "estado_linea", {"alumna_id": alumna_id})
            return Success(map_record_to_estado_linea(rows[0]))

        return await self._guard("get_estado_linea", _go)

    async def get_grafo(self, alumna_id: str) -> Result[GrafoConocimiento, GraphError]:
        pendientes = await self.list_propuestas(EstadoPropuesta.PENDIENTE, None)
        if isinstance(pendientes, Failure):
            return Failure(pendientes.failure())
        con_pendiente = conceptos_con_pendientes(pendientes.unwrap())

        async def _go() -> Result[GrafoConocimiento, GraphError]:
            rows = await self._read("memoria", "grafo_panel", {"alumna_id": alumna_id})
            return Success(
                GrafoConocimiento(
                    nodos=[map_record_to_nodo_grafo(r, r["codigo"] in con_pendiente) for r in rows]
                )
            )

        return await self._guard("get_grafo", _go)

    # ── Documentos y valoraciones ───────────────────────────────────────────

    async def create_documento(
        self,
        d: Documento,
        conversacion_id: str,
        conceptos: list[str],
        patrones: list[str],
        version_de: str | None,
    ) -> Result[Documento, GraphError]:
        op = "create_documento"
        if any(e.ejercicio.fuente != FuenteEjercicio.GENERADO for e in d.ejercicios):
            return Failure(_err("INVALID", "Los ejercicios de un documento son generados", op))
        base = {"id": d.id}

        created_at: list[datetime] = []

        async def _work(run: CypherExecutor) -> None:
            created_at.clear()  # la transacción gestionada puede reintentarse
            creado = await self._tx_rows(
                run,
                "documentos",
                "crear_documento",
                {
                    "id": d.id,
                    "conversacion_id": conversacion_id,
                    "tipo": d.tipo,
                    "titulo": d.titulo,
                    "version": d.version,
                    "archivos_json": json.dumps([a.model_dump(mode="json") for a in d.archivos]),
                    "raiz_documentos": d.raiz_documentos,
                    "plantilla_version": d.plantilla_version,
                    "prompt_version": d.prompt_version,
                    "verificacion_json": json.dumps(d.verificacion.model_dump(mode="json")),
                    "encargo_json": d.encargo.model_dump_json() if d.encargo else None,
                },
            )
            if not creado:
                raise _Abort(_err("NOT_FOUND", f"Conversación {conversacion_id} no existe", op))
            created_at.append(map_record_to_created_at(creado[0]))
            if version_de is not None and not await self._tx_rows(
                run, "documentos", "enlazar_version", {**base, "version_de": version_de}
            ):
                raise _Abort(_err("NOT_FOUND", f"Documento {version_de} no existe", op))
            for query, kind, codigos in (
                ("enlazar_conceptos", "Conceptos", conceptos),
                ("enlazar_patrones", "Patrones", patrones),
            ):
                pedidos = list(dict.fromkeys(codigos))
                filas = await self._tx_rows(run, "documentos", query, {**base, "codigos": pedidos})
                faltan = _faltan(pedidos, [r["codigo"] for r in filas])
                if faltan:
                    raise _Abort(
                        _err(
                            "NOT_FOUND",
                            f"{kind} inexistentes: " + ", ".join(faltan),
                            op,
                            codigos=faltan,
                        )
                    )
            for orden, item in enumerate(d.ejercicios, start=1):
                await self._crear_ejercicio(run, d.id, orden, item, op)

        async def _go() -> Result[Documento, GraphError]:
            escrito = await self._write(op, _work)
            if isinstance(escrito, Failure):
                return Failure(escrito.failure())
            return Success(d.model_copy(update={"created_at": created_at[0]}))

        return await self._guard(op, _go)

    async def _crear_ejercicio(
        self, run: CypherExecutor, documento_id: str, orden: int, item: EjercicioDocumento, op: str
    ) -> None:
        e: Ejercicio = item.ejercicio
        await self._tx_rows(
            run,
            "documentos",
            "crear_ejercicio",
            {
                "id": documento_id,
                "ejercicio_id": e.id,
                "orden": orden,
                "enunciado_latex": str(e.enunciado_latex),
                "enunciado_texto": e.enunciado_texto,
                "tipo": e.tipo.value,
                "dificultad": e.dificultad,
                "tiempo_estimado": e.tiempo_estimado,
                "metadata_json": e.metadata_json,
                "solucion_canonica_latex": (
                    str(e.solucion_canonica_latex) if e.solucion_canonica_latex else None
                ),
                "expresion_principal_latex": item.expresion_principal_latex,
                "pasos_solucion": list(e.pasos_solucion),
            },
        )
        for i, (codigo, peso) in enumerate(_pesos_tests(item.conceptos)):
            enlazado = await self._tx_rows(
                run,
                "ejercicios",
                "link_concepto",
                {
                    "ejercicio_id": e.id,
                    "concepto_codigo": codigo,
                    "peso": peso,
                    "es_principal": i == 0,
                },
            )
            if not enlazado:
                raise _Abort(
                    _err("NOT_FOUND", f"Concepto {codigo} no existe", op, codigos=[codigo])
                )

    async def get_documento(self, id: str) -> Result[DocumentoDetalle, GraphError]:
        async def _go() -> Result[DocumentoDetalle, GraphError]:
            rows = await self._read("documentos", "get_documento", {"id": id})
            if not rows:
                return Failure(_err("NOT_FOUND", f"Documento {id} no existe", "get_documento"))
            return Success(map_record_to_documento_detalle(rows[0]))

        return await self._guard("get_documento", _go)

    async def list_documentos(
        self,
        tipo: str | None,
        texto: str | None,
        limite: int,
        conversacion_id: str | None = None,
    ) -> Result[list[DocumentoListado], GraphError]:
        async def _go() -> Result[list[DocumentoListado], GraphError]:
            rows = await self._read(
                "documentos",
                "list_documentos",
                {
                    "tipo": tipo,
                    "texto": (texto.strip() or None) if texto is not None else None,
                    "limite": max(1, min(limite, MAX_DOCUMENTOS)),
                    "conversacion_id": conversacion_id,
                },
            )
            return Success([map_record_to_documento_listado(r) for r in rows])

        return await self._guard("list_documentos", _go)

    async def list_documentos_en_raiz(self, raiz: str) -> Result[list[DocumentoEnRaiz], GraphError]:
        async def _go() -> Result[list[DocumentoEnRaiz], GraphError]:
            rows = await self._read("documentos", "documentos_en_raiz", {"raiz": raiz})
            return Success([map_record_to_documento_en_raiz(r) for r in rows])

        return await self._guard("list_documentos_en_raiz", _go)

    async def update_raiz_documentos(self, ids: list[str], nueva: str) -> Result[int, GraphError]:
        async def _go() -> Result[int, GraphError]:
            if not ids:
                return Success(0)
            rows = await self._read(
                "documentos",
                "actualizar_raiz_documentos",
                {"ids": ids, "nueva": nueva},
            )
            return Success(int(rows[0]["n"]) if rows else 0)

        return await self._guard("update_raiz_documentos", _go)

    async def create_valoracion(
        self, v: Valoracion, documento_id: str
    ) -> Result[Valoracion, GraphError]:
        async def _go() -> Result[Valoracion, GraphError]:
            rows = await self._read(
                "documentos",
                "crear_valoracion",
                {
                    "id": v.id,
                    "documento_id": documento_id,
                    "positiva": v.positiva,
                    "motivo": v.motivo,
                    "comentario": v.comentario,
                },
            )
            if not rows:
                return Failure(
                    _err("NOT_FOUND", f"Documento {documento_id} no existe", "create_valoracion")
                )
            return Success(map_record_to_valoracion(rows[0]))

        return await self._guard("create_valoracion", _go)

    async def get_referencias(self, codigo: str, n: int) -> Result[list[Ejercicio], GraphError]:
        async def _go() -> Result[list[Ejercicio], GraphError]:
            rows = await self._read(
                "documentos",
                "referencias",
                {"codigo": codigo, "n": max(1, min(n, MAX_REFERENCIAS))},
            )
            referencias: list[Ejercicio] = []
            for row in rows:
                try:
                    referencias.append(map_record_to_ejercicio(row))
                except ValueError as exc:  # referencia ilegible: se omite, no rompe la generación
                    _log.warning(
                        "graph.memory.referencia_ilegible",
                        ejercicio_id=row.get("id"),
                        error=str(exc),
                    )
            return Success(referencias)

        return await self._guard("get_referencias", _go)
