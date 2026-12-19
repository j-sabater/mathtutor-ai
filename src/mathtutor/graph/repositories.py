"""Interfaz del repositorio de memoria (Protocol) y error común de la capa de grafo."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Result

from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioAplicado,
    ConceptoCoincidencia,
    ContextoReversion,
    Conversacion,
    EstadoAlumna,
    EstadoLinea,
    EstadoPropuesta,
    GrafoConocimiento,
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
    async def get_grafo(self, alumna_id: str) -> Result[GrafoConocimiento, GraphError]:
        """Panel del grafo (spec 01 §4.10): todos los conceptos con dominio y pendientes."""
