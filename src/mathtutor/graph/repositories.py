"""Interfaces de repositorio (Protocol) y DTOs para Neo4j."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Result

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
)

# Type alias to help mypy understand Result generics
from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioAplicado,
    ConceptoCoincidencia,
    ContextoReversion,
    Conversacion,
    EstadoAlumna,
    EstadoLinea,
    EstadoPropuesta,
    ObservacionResumen,
    PatronResumen,
    Propuesta,
    VecindarioConcepto,
)


class GraphError(BaseModel):
    """Error de operación en grafo."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    operation: str
    context: dict[str, Any] = Field(default_factory=dict)


# ── DTOs para Repositorio (separados de entidades de dominio) ─────────


class TestRelationDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    concepto: Concepto
    peso: Annotated[float, Field(ge=0.0, le=1.0)]
    es_principal: bool


class EjercicioWithConceptos(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ejercicio: Ejercicio
    tests: list[TestRelationDTO]


class PatronErrorRefDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    codigo: str
    nombre: str
    severidad: int
    paso: int
    confianza: float


class PatronErrorFrequencyDTO(BaseModel):
    """Frecuencia de un patrón de error de la alumna en una ventana temporal."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    codigo: str
    nombre: str
    severidad: int
    frecuencia: int
    ultima_ocurrencia: datetime


class StudentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    alumna_id: str
    mastery: dict[str, float]  # concepto_codigo -> nivel
    errores_recientes: list[PatronErrorRefDTO]
    racha_aciertos: int
    prerequisitos_faltantes: dict[str, list[str]]


class MasteryRecordDTO(BaseModel):
    """Arista :MASTERY_LEVEL de la alumna con los datos de su concepto."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    concepto_codigo: str
    concepto_nombre: str
    bloque: str
    nivel: Annotated[float, Field(ge=0.0, le=1.0)]
    intentos_totales: int
    aciertos_consecutivos: int
    ultima_actualizacion: datetime


class ConceptoWithPrereqs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    concepto: Concepto
    prerequisitos: list[Concepto]
    dependientes: list[Concepto]


# ── Repository Protocols ──────────────────────────────────────────────
#
# Los nombres de método llevan el agregado como prefijo/sufijo (spec 03 §5) para
# que ``GraphRepository`` pueda combinar todos los protocolos sin colisiones y una
# única implementación (``Neo4jRepositories``) los satisfaga a la vez.


class ConceptoRepository(Protocol):
    async def get_concepto_by_codigo(self, codigo: str) -> Result[Concepto, GraphError]: ...
    async def get_concepto_by_id(self, id: str) -> Result[Concepto, GraphError]: ...
    async def get_all_conceptos(self) -> Result[list[Concepto], GraphError]: ...
    async def get_conceptos_by_bloque(
        self, bloque: BloqueConcepto
    ) -> Result[list[Concepto], GraphError]: ...
    async def get_concepto_with_prereqs(
        self, codigo: str
    ) -> Result[ConceptoWithPrereqs, GraphError]: ...
    async def create_concepto(self, concepto: Concepto) -> Result[Concepto, GraphError]: ...
    async def update_concepto(self, concepto: Concepto) -> Result[Concepto, GraphError]: ...
    async def delete_concepto(self, codigo: str) -> Result[None, GraphError]: ...
    async def add_prerequisite(
        self, from_codigo: str, to_codigo: str, tipo: TipoPrerequisito, peso: float
    ) -> Result[None, GraphError]:
        """``(from_codigo)-[:PREREQUISITE_OF]->(to_codigo)``: ``from`` es el prerrequisito."""

    async def remove_prerequisite(
        self, from_codigo: str, to_codigo: str
    ) -> Result[None, GraphError]: ...


class EjercicioRepository(Protocol):
    async def get_ejercicio_by_id(self, id: str) -> Result[Ejercicio, GraphError]: ...
    async def get_ejercicio_with_conceptos(
        self, id: str
    ) -> Result[EjercicioWithConceptos, GraphError]: ...
    async def get_ejercicios_by_tipo_dificultad(
        self, tipo: TipoEjercicio, dificultad: int | None = None
    ) -> Result[list[Ejercicio], GraphError]: ...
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
    ) -> Result[str, GraphError]: ...  # returns ejercicio_id
    async def update_ejercicio(self, ejercicio: Ejercicio) -> Result[Ejercicio, GraphError]: ...
    async def delete_ejercicio(self, id: str) -> Result[None, GraphError]: ...
    async def link_concepto(
        self, ejercicio_id: str, concepto_codigo: str, peso: float, es_principal: bool
    ) -> Result[None, GraphError]: ...


class IntentoRepository(Protocol):
    async def get_intento_by_id(self, id: str) -> Result[Intento, GraphError]: ...
    async def get_intentos_by_ejercicio(
        self, ejercicio_id: str
    ) -> Result[list[Intento], GraphError]: ...
    async def get_intentos_by_alumna_estado(
        self, alumna_id: str, estado: EstadoIntento | None = None
    ) -> Result[list[Intento], GraphError]: ...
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
    ) -> Result[str, GraphError]: ...  # returns intento_id (el dado o uno nuevo)
    async def update_intento_estado(
        self, intento_id: str, estado: EstadoIntento
    ) -> Result[None, GraphError]: ...
    async def update_intento_correccion(
        self, intento_id: str, puntuacion: float, corregido_at: datetime
    ) -> Result[None, GraphError]: ...
    async def link_intento_session(
        self, intento_id: str, sesion_id: str, orden: int
    ) -> Result[None, GraphError]: ...
    async def delete_intento(self, intento_id: str) -> Result[None, GraphError]: ...


class PatronErrorRepository(Protocol):
    async def get_patron_by_codigo(self, codigo: str) -> Result[PatronDeError, GraphError]: ...
    async def get_patrones_by_concepto(
        self, concepto_codigo: str
    ) -> Result[list[PatronDeError], GraphError]: ...
    async def get_all_patrones(self) -> Result[list[PatronDeError], GraphError]: ...
    async def create_patron(
        self,
        codigo: str,
        nombre: str,
        descripcion: str,
        concepto_codigo: str,
        severidad: int,
        ejemplo_latex: str,
        correccion_latex: str,
    ) -> Result[PatronDeError, GraphError]: ...
    async def increment_frecuencia(self, codigo: str) -> Result[int, GraphError]: ...
    async def link_intento_error(
        self, intento_id: str, patron_codigo: str, paso: int, confianza: float
    ) -> Result[None, GraphError]: ...
    async def unlink_intento_error(
        self, intento_id: str, patron_codigo: str
    ) -> Result[None, GraphError]: ...
    async def get_errores_intento(
        self, intento_id: str
    ) -> Result[list[PatronErrorRefDTO], GraphError]: ...


class MasteryRepository(Protocol):
    async def get_mastery(
        self, alumna_id: str, concepto_codigo: str
    ) -> Result[float | None, GraphError]: ...
    async def get_all_mastery(self, alumna_id: str) -> Result[dict[str, float], GraphError]: ...
    async def get_mastery_records(
        self, alumna_id: str
    ) -> Result[list[MasteryRecordDTO], GraphError]: ...
    async def update_mastery_ewma(
        self, alumna_id: str, concepto_codigo: str, score: float, alpha: float = 0.3
    ) -> Result[float, GraphError]: ...  # returns nuevo_nivel
    async def update_mastery_fields(
        self,
        alumna_id: str,
        concepto_codigo: str,
        nivel: float,
        intentos_totales: int,
        aciertos_consecutivos: int,
    ) -> Result[None, GraphError]: ...


class RecommendationRepository(Protocol):
    async def get_student_profile(self, alumna_id: str) -> Result[StudentProfile, GraphError]: ...
    async def get_top_error_patterns(
        self, alumna_id: str, days: int = 30, limit: int = 5
    ) -> Result[list[PatronErrorFrequencyDTO], GraphError]: ...
    async def generate_recommendations(
        self, alumna_id: str, limit: int = 5
    ) -> Result[list[Ejercicio], GraphError]: ...
    async def link_recommendation(
        self, concepto_codigo: str, ejercicio_id: str, razon: RazonRecomendacion, prioridad: int
    ) -> Result[None, GraphError]: ...
    async def unlink_recommendation(
        self, concepto_codigo: str, ejercicio_id: str
    ) -> Result[None, GraphError]: ...
    async def get_recommendations_for_concepto(
        self, concepto_codigo: str
    ) -> Result[list[Ejercicio], GraphError]: ...


class SesionRepository(Protocol):
    async def create_sesion(
        self, alumna_id: str, inicio: datetime
    ) -> Result[str, GraphError]: ...  # returns sesion_id
    async def close_sesion(
        self, sesion_id: str, fin: datetime, ejercicios_count: int, score_promedio: float
    ) -> Result[None, GraphError]: ...
    async def get_active_sesion(
        self, alumna_id: str
    ) -> Result[SesionEstudio | None, GraphError]: ...
    async def get_sesion_by_id(self, id: str) -> Result[SesionEstudio, GraphError]: ...
    async def delete_sesion(self, id: str) -> Result[None, GraphError]: ...


# ── Aggregate GraphRepository (fachada unificada) ────────────────────


class GraphRepository(
    ConceptoRepository,
    EjercicioRepository,
    IntentoRepository,
    PatronErrorRepository,
    MasteryRepository,
    RecommendationRepository,
    SesionRepository,
    Protocol,
):
    """Interfaz unificada para acceso al grafo de conocimiento."""


class MemoryRepository(Protocol):
    """Memoria de la alumna: conversaciones, propuestas y lecturas (spec 01 §4.7-4.9).

    ``approve_propuesta``, ``discard_propuesta`` y ``revert_propuesta`` son atómicas y fallan con
    ``CONFLICT`` si la propuesta ya no está en el estado esperado (sin efectos parciales).
    El parámetro ``ahora`` está sin usar por ahora: los instantes los fija la BD con ``datetime()``.
    ``revert_propuesta`` calcula los niveles a restaurar dentro de la transacción bloqueada.
    """

    async def create_conversacion(self, c: Conversacion) -> Result[Conversacion, GraphError]: ...
    async def get_conversacion(self, id: str) -> Result[Conversacion, GraphError]: ...
    async def list_conversaciones(
        self, incluir_archivadas: bool
    ) -> Result[list[Conversacion], GraphError]: ...
    async def update_conversacion(
        self, id: str, titulo: str | None, estado: str | None, ahora: datetime
    ) -> Result[Conversacion, GraphError]: ...
    async def touch_conversacion(self, id: str, ahora: datetime) -> Result[None, GraphError]: ...
    async def create_propuesta(self, p: Propuesta) -> Result[Propuesta, GraphError]: ...
    async def get_propuesta(self, id: str) -> Result[Propuesta, GraphError]: ...
    async def list_propuestas(
        self, estado: EstadoPropuesta | None, conversacion_id: str | None
    ) -> Result[list[Propuesta], GraphError]: ...
    async def get_niveles(
        self, alumna_id: str, codigos: list[str]
    ) -> Result[dict[str, float | None], GraphError]:
        """``NOT_FOUND`` con ``context["codigos"]`` si algún código no existe."""

    async def existing_patrones(self, codigos: list[str]) -> Result[set[str], GraphError]: ...
    async def approve_propuesta(
        self,
        p: Propuesta,
        alumna_id: str,
        observacion_id: str | None,
        cambios: list[CambioAAplicar],
        ahora: datetime,
    ) -> Result[list[CambioAplicado], GraphError]:
        """Aplica ``cambios`` (nivel según ``nivel_a_aplicar``); devuelve los niveles reales."""

    async def discard_propuesta(self, id: str, ahora: datetime) -> Result[None, GraphError]: ...
    async def get_reversion_context(
        self, propuesta_id: str, alumna_id: str
    ) -> Result[list[ContextoReversion], GraphError]: ...
    async def revert_propuesta(
        self, propuesta_id: str, alumna_id: str, ahora: datetime
    ) -> Result[None, GraphError]: ...
    async def get_estado_alumna(
        self, alumna_id: str, max_observaciones: int
    ) -> Result[EstadoAlumna, GraphError]: ...
    async def get_vecindario(
        self, codigo: str, alumna_id: str, max_observaciones: int, max_documentos: int
    ) -> Result[VecindarioConcepto, GraphError]: ...
    async def get_historial(
        self, codigo: str | None, desde: datetime | None, limite: int
    ) -> Result[list[ObservacionResumen], GraphError]: ...
    async def buscar_conceptos(
        self, texto: str, limite: int
    ) -> Result[list[ConceptoCoincidencia], GraphError]: ...
    async def buscar_patrones(
        self, texto: str | None, concepto: str | None, limite: int
    ) -> Result[list[PatronResumen], GraphError]: ...
    async def get_estado_linea(self, alumna_id: str) -> Result[EstadoLinea, GraphError]: ...
