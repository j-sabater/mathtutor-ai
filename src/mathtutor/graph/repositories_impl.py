"""Implementaciones concretas de repositorios Neo4j (Repository Pattern)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeAlias, TypeVar

from neo4j import AsyncDriver, AsyncTransaction, Query
from returns.result import Failure, Result, Success

from mathtutor.domain.entities import (
    BloqueConcepto,
    Concepto,
    Ejercicio,
    EstadoIntento,
    FuenteEjercicio,
    Intento,
    PatronDeError,
    RazonRecomendacion,
    SesionEstudio,
    TipoEjercicio,
    TipoPrerequisito,
    User,
)
from mathtutor.graph.mappers import (
    map_node_to_concepto,
    map_node_to_ejercicio,
    map_node_to_intento,
    map_node_to_patron,
    map_node_to_sesion,
    require_datetime,
)
from mathtutor.graph.queries import get_query
from mathtutor.graph.repositories import (
    ConceptoRepository,
    ConceptoWithPrereqs,
    EjercicioRepository,
    EjercicioWithConceptos,
    GraphError,
    IntentoRepository,
    MasteryRecordDTO,
    MasteryRepository,
    PatronErrorFrequencyDTO,
    PatronErrorRefDTO,
    PatronErrorRepository,
    RecommendationRepository,
    SesionRepository,
    StudentProfile,
    TestRelationDTO,
)

T = TypeVar("T")

#: Un concepto con mastery por debajo de este umbral se considera débil (Spec 01 §4).
WEAK_MASTERY_THRESHOLD = 0.6

CypherExecutor: TypeAlias = Callable[[str, dict[str, Any]], Awaitable[list[dict[str, Any]]]]
"""Ejecuta una query parametrizada y devuelve los records como dicts."""


def transaction_executor(tx: AsyncTransaction) -> CypherExecutor:
    """Todas las queries dentro de una transacción explícita (commit/rollback externos)."""

    async def _run(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        result = await tx.run(query, params)
        return await result.data()

    return _run


def driver_executor(driver: AsyncDriver, database: str) -> CypherExecutor:
    """Cada query en su propia transacción auto-gestionada por el driver.

    Pensado para el grafo LangGraph, que vive más que una petición HTTP: cada paso de
    la Saga de ``UpdateGraphNode`` se confirma por separado y se compensa si falla uno
    posterior (Spec 02 §3.5).
    """

    async def _run(query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        records, _summary, _keys = await driver.execute_query(
            Query(query), params, database_=database
        )
        return [record.data() for record in records]

    return _run


@dataclass
class Neo4jRepositories(
    ConceptoRepository,
    EjercicioRepository,
    IntentoRepository,
    PatronErrorRepository,
    MasteryRepository,
    RecommendationRepository,
    SesionRepository,
):
    """Implementación unificada de todos los repositorios usando Neo4j."""

    execute_cypher: CypherExecutor

    @classmethod
    def from_transaction(cls, tx: AsyncTransaction) -> Neo4jRepositories:
        return cls(execute_cypher=transaction_executor(tx))

    @classmethod
    def from_driver(cls, driver: AsyncDriver, database: str) -> Neo4jRepositories:
        return cls(execute_cypher=driver_executor(driver, database))

    # ── Helpers ─────────────────────────────────────────────────────────────

    async def _execute(
        self, query: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Ejecuta query y retorna records como dicts."""
        return await self.execute_cypher(query, params or {})

    async def _execute_single(
        self, query: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Ejecuta query y retorna un solo record o None."""
        records = await self._execute(query, params)
        return records[0] if records else None

    def _wrap_result(
        self,
        record: dict[str, Any] | None,
        mapper: Callable[[dict[str, Any]], T],
        error_msg: str = "No encontrado",
    ) -> Result[T, GraphError]:
        """Wrapper común para mapear record a entidad."""
        if record is None:
            return Failure(GraphError(code="NOT_FOUND", message=error_msg, operation="read"))
        try:
            return Success(mapper(record))
        except Exception as e:
            return Failure(GraphError(code="MAPPING_ERROR", message=str(e), operation="map"))

    # ── ConceptoRepository ──────────────────────────────────────────────────

    async def get_concepto_by_codigo(self, codigo: str) -> Result[Concepto, GraphError]:
        query = get_query("conceptos", "read_by_codigo")
        record = await self._execute_single(query, {"codigo": codigo})
        return self._wrap_result(record, map_node_to_concepto, f"Concepto {codigo} no encontrado")

    async def get_concepto_by_id(self, id: str) -> Result[Concepto, GraphError]:
        query = get_query("conceptos", "read_by_id")
        record = await self._execute_single(query, {"id": id})
        return self._wrap_result(record, map_node_to_concepto, f"Concepto {id} no encontrado")

    async def get_all_conceptos(self) -> Result[list[Concepto], GraphError]:
        query = get_query("conceptos", "read_all")
        records = await self._execute(query)
        return Success([map_node_to_concepto(r) for r in records])

    async def get_conceptos_by_bloque(
        self, bloque: BloqueConcepto
    ) -> Result[list[Concepto], GraphError]:
        query = get_query("conceptos", "read_by_bloque")
        records = await self._execute(query, {"bloque": bloque.value})
        return Success([map_node_to_concepto(r) for r in records])

    async def get_concepto_with_prereqs(
        self, codigo: str
    ) -> Result[ConceptoWithPrereqs, GraphError]:
        query = get_query("conceptos", "read_with_prereqs")
        record = await self._execute_single(query, {"codigo": codigo})
        if record is None:
            return Failure(
                GraphError(
                    code="NOT_FOUND", message=f"Concepto {codigo} no encontrado", operation="read"
                )
            )

        data = dict(record)
        concepto = map_node_to_concepto(data.get("c", data))
        prerequisitos = [map_node_to_concepto({"c": p}) for p in data.get("prerequisitos", [])]
        dependientes = [map_node_to_concepto({"c": d}) for d in data.get("dependientes", [])]
        return Success(
            ConceptoWithPrereqs(
                concepto=concepto, prerequisitos=prerequisitos, dependientes=dependientes
            )
        )

    async def create_concepto(self, concepto: Concepto) -> Result[Concepto, GraphError]:
        query = get_query("conceptos", "create")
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
        record = await self._execute_single(query, params)
        return self._wrap_result(record, map_node_to_concepto, "Error creando concepto")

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

    async def update_concepto(self, concepto: Concepto) -> Result[Concepto, GraphError]:
        query = get_query("conceptos", "update")
        params = {
            "id": concepto.id,
            "props": {
                "nombre": concepto.nombre,
                "descripcion": concepto.descripcion,
                "latex_definicion": concepto.latex_definicion,
                "nivel": concepto.nivel,
                "prerequisitos_codigos": concepto.prerequisitos_codigos,
            },
        }
        record = await self._execute_single(query, params)
        return self._wrap_result(record, map_node_to_concepto, "Error actualizando concepto")

    async def delete_concepto(self, codigo: str) -> Result[None, GraphError]:
        query = get_query("conceptos", "delete")
        await self._execute(query, {"codigo": codigo})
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

    async def remove_prerequisite(
        self, from_codigo: str, to_codigo: str
    ) -> Result[None, GraphError]:
        query = get_query("conceptos", "remove_prerequisite")
        await self._execute(query, {"from_codigo": from_codigo, "to_codigo": to_codigo})
        return Success(None)

    # ── EjercicioRepository ─────────────────────────────────────────────────

    async def get_ejercicio_by_id(self, id: str) -> Result[Ejercicio, GraphError]:
        query = get_query("ejercicios", "read_by_id")
        record = await self._execute_single(query, {"id": id})
        return self._wrap_result(record, map_node_to_ejercicio, f"Ejercicio {id} no encontrado")

    async def get_ejercicio_with_conceptos(
        self, id: str
    ) -> Result[EjercicioWithConceptos, GraphError]:
        query = get_query("ejercicios", "read_with_conceptos")
        record = await self._execute_single(query, {"id": id})
        if record is None:
            return Failure(
                GraphError(
                    code="NOT_FOUND", message=f"Ejercicio {id} no encontrado", operation="read"
                )
            )

        data = dict(record)
        ejercicio = map_node_to_ejercicio(data.get("e", data))
        tests = [
            TestRelationDTO(
                concepto=map_node_to_concepto({"c": t["concepto"]}),
                peso=t.get("peso") or 0.0,
                es_principal=bool(t.get("es_principal", False)),
            )
            for t in data.get("tests", [])
            if t.get("concepto") is not None
        ]
        return Success(EjercicioWithConceptos(ejercicio=ejercicio, tests=tests))

    async def get_ejercicios_by_tipo_dificultad(
        self, tipo: TipoEjercicio, dificultad: int | None = None
    ) -> Result[list[Ejercicio], GraphError]:
        query = get_query("ejercicios", "read_by_tipo_dificultad")
        params = {"tipo": tipo.value, "dificultad": dificultad, "limit": 100}
        records = await self._execute(query, params)
        return Success([map_node_to_ejercicio(r) for r in records])

    async def create_exercise(
        self,
        enunciado_latex: str,
        enunciado_texto: str,
        tipo: TipoEjercicio,
        dificultad: int,
        tiempo_estimado: int,
        fuente: FuenteEjercicio,
        solucion_canonica_latex: str | None,
        pasos_solucion: list[str],
        metadata_json: str,
        concepto_codigos: list[str],
        pesos: list[float],
        principales: list[bool],
    ) -> Result[str, GraphError]:
        from mathtutor.domain.entities import generate_id

        ejercicio_id = generate_id()

        query = get_query("ejercicios", "create")
        params = {
            "id": ejercicio_id,
            "enunciado_latex": enunciado_latex,
            "enunciado_texto": enunciado_texto,
            "tipo": tipo.value,
            "dificultad": dificultad,
            "tiempo_estimado": tiempo_estimado,
            "fuente": fuente.value,
            "metadata_json": metadata_json,
            "solucion_canonica_latex": solucion_canonica_latex,
            "pasos_solucion": pasos_solucion,
        }
        await self._execute(query, params)

        # Link conceptos
        link_query = get_query("ejercicios", "link_concepto")
        for codigo, peso, principal in zip(concepto_codigos, pesos, principales, strict=False):
            await self._execute(
                link_query,
                {
                    "ejercicio_id": ejercicio_id,
                    "concepto_codigo": codigo,
                    "peso": peso,
                    "es_principal": principal,
                },
            )

        return Success(ejercicio_id)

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

    async def update_ejercicio(self, ejercicio: Ejercicio) -> Result[Ejercicio, GraphError]:
        query = get_query("ejercicios", "update")
        params = {
            "id": ejercicio.id,
            "props": {
                "enunciado_latex": ejercicio.enunciado_latex,
                "enunciado_texto": ejercicio.enunciado_texto,
                "dificultad": ejercicio.dificultad,
                "tiempo_estimado": ejercicio.tiempo_estimado,
                "metadata_json": ejercicio.metadata_json,
                "solucion_canonica_latex": ejercicio.solucion_canonica_latex,
                "pasos_solucion": ejercicio.pasos_solucion,
            },
        }
        record = await self._execute_single(query, params)
        return self._wrap_result(record, map_node_to_ejercicio, "Error actualizando ejercicio")

    async def delete_ejercicio(self, id: str) -> Result[None, GraphError]:
        query = get_query("ejercicios", "delete")
        await self._execute(query, {"id": id})
        return Success(None)

    async def link_concepto(
        self, ejercicio_id: str, concepto_codigo: str, peso: float, es_principal: bool
    ) -> Result[None, GraphError]:
        query = get_query("ejercicios", "link_concepto")
        await self._execute(
            query,
            {
                "ejercicio_id": ejercicio_id,
                "concepto_codigo": concepto_codigo,
                "peso": peso,
                "es_principal": es_principal,
            },
        )
        return Success(None)

    # ── IntentoRepository ───────────────────────────────────────────────────

    async def get_intento_by_id(self, id: str) -> Result[Intento, GraphError]:
        query = get_query("intentos", "read_by_id")
        record = await self._execute_single(query, {"id": id})
        return self._wrap_result(record, map_node_to_intento, f"Intento {id} no encontrado")

    async def get_intentos_by_ejercicio(
        self, ejercicio_id: str
    ) -> Result[list[Intento], GraphError]:
        query = get_query("intentos", "read_by_ejercicio")
        records = await self._execute(query, {"ejercicio_id": ejercicio_id})
        return Success([map_node_to_intento(r) for r in records])

    async def get_intentos_by_alumna_estado(
        self, alumna_id: str, estado: EstadoIntento | None = None
    ) -> Result[list[Intento], GraphError]:
        query = get_query("intentos", "read_by_alumna_estado")
        params = {"alumna_id": alumna_id, "estado": estado.value if estado else None, "limit": 100}
        records = await self._execute(query, params)
        return Success([map_node_to_intento(r) for r in records])

    async def create_intento(
        self,
        ejercicio_id: str,
        alumna_id: str,
        imagenes: list[str],
        latex_extraido: str,
        pasos_structurados: str,
        estado: EstadoIntento,
        puntuacion: float,
        metadatos_ocr: str,
        intento_id: str | None = None,
    ) -> Result[str, GraphError]:
        from mathtutor.domain.entities import generate_id

        intento_id = intento_id or generate_id()

        query = get_query("intentos", "create")
        params = {
            "id": intento_id,
            "ejercicio_id": ejercicio_id,
            "alumna_id": alumna_id,
            "imagenes": imagenes,
            "latex_extraido": latex_extraido,
            "pasos_structurados": pasos_structurados,
            "estado": estado.value,
            "puntuacion": puntuacion,
            "metadatos_ocr": metadatos_ocr,
        }
        await self._execute(query, params)

        # Link a ejercicio y usuario
        await self._execute(
            get_query("intentos", "link_exercise"),
            {"ejercicio_id": ejercicio_id, "intento_id": intento_id, "orden": 1},
        )
        await self._execute(
            get_query("intentos", "link_user"), {"intento_id": intento_id, "alumna_id": alumna_id}
        )

        return Success(intento_id)

    async def update_intento_estado(
        self, intento_id: str, estado: EstadoIntento
    ) -> Result[None, GraphError]:
        query = get_query("intentos", "update_estado")
        await self._execute(query, {"id": intento_id, "estado": estado.value})
        return Success(None)

    async def update_intento_correccion(
        self, intento_id: str, puntuacion: float, corregido_at: datetime
    ) -> Result[None, GraphError]:
        query = get_query("intentos", "update_correccion")
        await self._execute(query, {"id": intento_id, "puntuacion": puntuacion})
        return Success(None)

    async def link_intento_session(
        self, intento_id: str, sesion_id: str, orden: int
    ) -> Result[None, GraphError]:
        query = get_query("intentos", "link_session")
        await self._execute(
            query, {"intento_id": intento_id, "sesion_id": sesion_id, "orden": orden}
        )
        return Success(None)

    async def delete_intento(self, intento_id: str) -> Result[None, GraphError]:
        query = get_query("intentos", "delete")
        await self._execute(query, {"intento_id": intento_id})
        return Success(None)

    # ── PatronErrorRepository ───────────────────────────────────────────────

    async def get_patron_by_codigo(self, codigo: str) -> Result[PatronDeError, GraphError]:
        query = get_query("patrones", "read_by_codigo")
        record = await self._execute_single(query, {"codigo": codigo})
        return self._wrap_result(record, map_node_to_patron, f"Patrón {codigo} no encontrado")

    async def get_patrones_by_concepto(
        self, concepto_codigo: str
    ) -> Result[list[PatronDeError], GraphError]:
        query = get_query("patrones", "read_by_concepto")
        records = await self._execute(query, {"concepto_codigo": concepto_codigo})
        return Success([map_node_to_patron(r) for r in records])

    async def get_all_patrones(self) -> Result[list[PatronDeError], GraphError]:
        query = get_query("patrones", "read_all")
        records = await self._execute(query)
        return Success([map_node_to_patron(r) for r in records])

    async def create_patron(
        self,
        codigo: str,
        nombre: str,
        descripcion: str,
        concepto_codigo: str,
        severidad: int,
        ejemplo_latex: str,
        correccion_latex: str,
    ) -> Result[PatronDeError, GraphError]:
        from mathtutor.domain.entities import generate_id

        patron_id = generate_id()

        query = get_query("patrones", "create")
        params = {
            "id": patron_id,
            "codigo": codigo,
            "nombre": nombre,
            "descripcion": descripcion,
            "concepto_codigo": concepto_codigo,
            "severidad": severidad,
            "ejemplo_latex": ejemplo_latex,
            "correccion_latex": correccion_latex,
        }
        record = await self._execute_single(query, params)
        return self._wrap_result(record, map_node_to_patron, "Error creando patrón")

    async def increment_frecuencia(self, codigo: str) -> Result[int, GraphError]:
        query = get_query("patrones", "update_frequency")
        record = await self._execute_single(query, {"codigo": codigo})
        if record is None:
            return Failure(
                GraphError(
                    code="NOT_FOUND", message=f"Patrón {codigo} no encontrado", operation="update"
                )
            )
        return Success(record.get("nueva_frecuencia", 0))

    async def link_intento_error(
        self, intento_id: str, patron_codigo: str, paso: int, confianza: float
    ) -> Result[None, GraphError]:
        query = get_query("patrones", "link_intento_error")
        await self._execute(
            query,
            {
                "intento_id": intento_id,
                "patron_codigo": patron_codigo,
                "paso": paso,
                "confianza": confianza,
            },
        )
        return Success(None)

    async def unlink_intento_error(
        self, intento_id: str, patron_codigo: str
    ) -> Result[None, GraphError]:
        query = get_query("patrones", "unlink_intento_error")
        await self._execute(query, {"intento_id": intento_id, "patron_codigo": patron_codigo})
        return Success(None)

    async def get_errores_intento(
        self, intento_id: str
    ) -> Result[list[PatronErrorRefDTO], GraphError]:
        query = get_query("patrones", "get_errores_intento")
        records = await self._execute(query, {"intento_id": intento_id})
        return Success(
            [
                PatronErrorRefDTO(
                    codigo=r["patron_codigo"],
                    nombre=r["patron_nombre"],
                    severidad=r["severidad"],
                    paso=r["paso"],
                    confianza=r["confianza"],
                )
                for r in records
            ]
        )

    # ── MasteryRepository ───────────────────────────────────────────────────

    async def get_mastery(
        self, alumna_id: str, concepto_codigo: str
    ) -> Result[float | None, GraphError]:
        query = get_query("mastery", "get_mastery")
        record = await self._execute_single(
            query, {"alumna_id": alumna_id, "concepto_codigo": concepto_codigo}
        )
        if record is None:
            return Success(None)
        return Success(record.get("nivel", 0.0))

    async def get_all_mastery(self, alumna_id: str) -> Result[dict[str, float], GraphError]:
        query = get_query("mastery", "get_all_mastery")
        records = await self._execute(query, {"alumna_id": alumna_id})
        return Success({r["concepto_codigo"]: r["nivel"] for r in records})

    async def get_mastery_records(
        self, alumna_id: str
    ) -> Result[list[MasteryRecordDTO], GraphError]:
        query = get_query("mastery", "get_all_mastery")
        records = await self._execute(query, {"alumna_id": alumna_id})
        try:
            return Success(
                [
                    MasteryRecordDTO(
                        concepto_codigo=r["concepto_codigo"],
                        concepto_nombre=r["concepto_nombre"],
                        bloque=r["bloque"],
                        nivel=r["nivel"],
                        intentos_totales=r.get("intentos_totales") or 0,
                        aciertos_consecutivos=r.get("aciertos_consecutivos") or 0,
                        ultima_actualizacion=require_datetime(r["ultima_actualizacion"]),
                    )
                    for r in records
                ]
            )
        except Exception as e:
            return Failure(GraphError(code="MAPPING_ERROR", message=str(e), operation="map"))

    async def update_mastery_ewma(
        self, alumna_id: str, concepto_codigo: str, score: float, alpha: float = 0.3
    ) -> Result[float, GraphError]:
        query = get_query("mastery", "update_mastery_ewma")
        record = await self._execute_single(
            query,
            {
                "alumna_id": alumna_id,
                "concepto_codigo": concepto_codigo,
                "nuevo_nivel": score,
                "alpha": alpha,
                "es_correcto": score >= 0.5,
            },
        )
        if record is None:
            return Failure(
                GraphError(code="NOT_FOUND", message="Mastery no encontrado", operation="update")
            )
        return Success(record.get("nuevo_nivel", 0.0))

    async def update_mastery_fields(
        self,
        alumna_id: str,
        concepto_codigo: str,
        nivel: float,
        intentos_totales: int,
        aciertos_consecutivos: int,
    ) -> Result[None, GraphError]:
        query = get_query("mastery", "update_mastery_fields")
        await self._execute(
            query,
            {
                "alumna_id": alumna_id,
                "concepto_codigo": concepto_codigo,
                "nivel": nivel,
                "intentos_totales": intentos_totales,
                "aciertos_consecutivos": aciertos_consecutivos,
            },
        )
        return Success(None)

    # ── RecommendationRepository ────────────────────────────────────────────

    async def get_student_profile(self, alumna_id: str) -> Result[StudentProfile, GraphError]:
        query = get_query("recommendations", "get_student_profile")
        record = await self._execute_single(query, {"alumna_id": alumna_id})
        if record is None:
            return Failure(
                GraphError(
                    code="NOT_FOUND", message=f"Alumna {alumna_id} no encontrada", operation="read"
                )
            )

        try:
            return Success(
                StudentProfile(
                    alumna_id=record["alumna_id"],
                    mastery={m["codigo"]: m["nivel"] for m in record["mastery_data"]},
                    errores_recientes=[
                        PatronErrorRefDTO.model_validate(e) for e in record["errores_recientes"]
                    ],
                    racha_aciertos=record["racha_aciertos"],
                    prerequisitos_faltantes={},
                )
            )
        except Exception as e:
            return Failure(GraphError(code="MAPPING_ERROR", message=str(e), operation="map"))

    async def generate_recommendations(
        self, alumna_id: str, limit: int = 5
    ) -> Result[list[Ejercicio], GraphError]:
        """Ejercicios del banco no intentados, priorizando conceptos débiles (mastery < 0.6)."""
        profile_result = await self.get_student_profile(alumna_id)
        if isinstance(profile_result, Failure):
            return Failure(profile_result.failure())

        profile = profile_result.unwrap()
        weak_conceptos = [
            codigo for codigo, nivel in profile.mastery.items() if nivel < WEAK_MASTERY_THRESHOLD
        ]

        query = get_query("recommendations", "get_recommendations_for_alumna")
        records = await self._execute(
            query, {"alumna_id": alumna_id, "weak_conceptos": weak_conceptos, "limit": limit}
        )
        return Success([map_node_to_ejercicio(r) for r in records])

    async def get_top_error_patterns(
        self, alumna_id: str, days: int = 30, limit: int = 5
    ) -> Result[list[PatronErrorFrequencyDTO], GraphError]:
        """Patrones de error más frecuentes de la alumna en los últimos ``days`` días."""
        query = get_query("patrones", "top_recurrent_patterns")
        records = await self._execute(query, {"alumna_id": alumna_id, "days": days, "limit": limit})
        try:
            return Success(
                [
                    PatronErrorFrequencyDTO(
                        codigo=r["codigo"],
                        nombre=r["nombre"],
                        severidad=r["severidad"],
                        frecuencia=r["frecuencia"],
                        ultima_ocurrencia=require_datetime(r["ultima_ocurrencia"]),
                    )
                    for r in records
                ]
            )
        except Exception as e:
            return Failure(GraphError(code="MAPPING_ERROR", message=str(e), operation="map"))

    async def link_recommendation(
        self, concepto_codigo: str, ejercicio_id: str, razon: RazonRecomendacion, prioridad: int
    ) -> Result[None, GraphError]:
        query = get_query("recommendations", "link_recommendation")
        await self._execute(
            query,
            {
                "concepto_codigo": concepto_codigo,
                "ejercicio_id": ejercicio_id,
                "razon": razon.value,
                "prioridad": prioridad,
            },
        )
        return Success(None)

    async def unlink_recommendation(
        self, concepto_codigo: str, ejercicio_id: str
    ) -> Result[None, GraphError]:
        query = get_query("recommendations", "delete_recommendation")
        await self._execute(
            query, {"concepto_codigo": concepto_codigo, "ejercicio_id": ejercicio_id}
        )
        return Success(None)

    async def get_recommendations_for_concepto(
        self, concepto_codigo: str
    ) -> Result[list[Ejercicio], GraphError]:
        query = get_query("recommendations", "get_recommendations_for_concepto")
        records = await self._execute(query, {"concepto_codigo": concepto_codigo, "limit": 20})
        return Success([map_node_to_ejercicio(r.get("e", r)) for r in records])

    # ── Usuarios ────────────────────────────────────────────────────────────

    async def upsert_user(self, user: User) -> Result[None, GraphError]:
        """Crea o actualiza un usuario por ``id``."""
        await self._execute(
            get_query("usuarios", "upsert"),
            {"id": user.id, "nombre": user.nombre, "email": user.email, "rol": user.rol.value},
        )
        return Success(None)

    # ── SesionRepository ────────────────────────────────────────────────────

    async def create_sesion(self, alumna_id: str, inicio: datetime) -> Result[str, GraphError]:
        from mathtutor.domain.entities import generate_id

        sesion_id = generate_id()

        query = get_query("sesiones", "create")
        params = {"id": sesion_id, "alumna_id": alumna_id, "inicio": inicio.isoformat()}
        await self._execute(query, params)

        await self._execute(
            get_query("sesiones", "link_user"), {"sesion_id": sesion_id, "alumna_id": alumna_id}
        )

        return Success(sesion_id)

    async def close_sesion(
        self, sesion_id: str, fin: datetime, ejercicios_count: int, score_promedio: float
    ) -> Result[None, GraphError]:
        query = get_query("sesiones", "close")
        await self._execute(
            query,
            {
                "id": sesion_id,
                "fin": fin.isoformat(),
                "ejercicios_count": ejercicios_count,
                "score_promedio": score_promedio,
            },
        )
        return Success(None)

    async def get_active_sesion(self, alumna_id: str) -> Result[SesionEstudio | None, GraphError]:
        """Devuelve la sesión más reciente de la alumna si sigue abierta (sin ``fin``)."""
        query = get_query("sesiones", "read_by_alumna")
        record = await self._execute_single(query, {"alumna_id": alumna_id, "limit": 1})
        if record is None:
            return Success(None)
        try:
            sesion = map_node_to_sesion(record)
        except Exception as e:
            return Failure(GraphError(code="MAPPING_ERROR", message=str(e), operation="map"))
        return Success(sesion if sesion.fin is None else None)

    async def get_sesion_by_id(self, id: str) -> Result[SesionEstudio, GraphError]:
        query = get_query("sesiones", "read_by_id")
        record = await self._execute_single(query, {"id": id})
        return self._wrap_result(record, map_node_to_sesion, f"Sesión {id} no encontrada")

    async def delete_sesion(self, id: str) -> Result[None, GraphError]:
        query = get_query("sesiones", "delete")
        await self._execute(query, {"id": id})
        return Success(None)


# ── Factory ────────────────────────────────────────────────────────────────


async def create_repositories(tx: AsyncTransaction) -> Neo4jRepositories:
    """Factory para crear repositorios con transacción inyectada."""
    return Neo4jRepositories.from_transaction(tx)
