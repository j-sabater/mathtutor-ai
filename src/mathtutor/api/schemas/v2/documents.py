"""Esquemas HTTP de documentos (spec 05 §8.3, §14.1; spec 01 §2.1.11–2.1.12).

Ninguna respuesta lleva rutas absolutas del equipo: cada archivo se identifica por su variante y
se sirve o se muestra en el explorador a través de la API.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from mathtutor.domain.memory import (
    ArchivoResumen,
    ConceptoDocumento,
    MotivoValoracion,
    TipoDocumentoGrafo,
    Valoracion,
    VarianteArchivo,
    VerificacionDocumento,
)

EstadoArchivo = Literal["ok", "no_encontrado", "modificado"]

MAX_COMENTARIO = 2000


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ValoracionResumenOut(_Frozen):
    """Valoración en la lista del Archivo."""

    positiva: bool
    motivo: MotivoValoracion | None = None


class DocumentoListaOut(_Frozen):
    """Elemento de ``GET /api/v2/documents`` (más recientes primero).

    Lleva los conceptos y las variantes de los PDFs para que el Archivo pinte cada elemento (una
    serie = un elemento con dos PDFs) sin pedir el detalle de cada fila.
    """

    id: str
    titulo: str
    tipo: TipoDocumentoGrafo
    version: int
    fecha: datetime
    conceptos: list[ConceptoDocumento] = Field(default_factory=list)
    archivos: list[ArchivoResumen] = Field(default_factory=list)
    valoraciones: list[ValoracionResumenOut] = Field(default_factory=list)
    #: ``✓ verificados/total`` y descartados, para redibujar la tarjeta del chat (spec 05 §8.2).
    verificacion: VerificacionDocumento | None = None


class ArchivoOut(_Frozen):
    """Un PDF del documento y si sigue en disco tal cual se generó (RN-13)."""

    variante: VarianteArchivo
    nombre: str
    paginas: int
    estado: EstadoArchivo


class DocumentoOut(_Frozen):
    """Detalle de ``GET /api/v2/documents/{id}``."""

    id: str
    tipo: TipoDocumentoGrafo
    titulo: str
    version: int
    created_at: datetime
    conversacion_id: str | None
    version_de: str | None
    conceptos: list[str]
    patrones: list[str]
    verificacion: VerificacionDocumento
    archivos: list[ArchivoOut]
    valoraciones: list[Valoracion]


class ValorarIn(_Frozen):
    """Cuerpo de ``POST /api/v2/documents/{id}/rating`` (👍/👎 + motivo de spec 01 §2.1.12)."""

    positiva: bool
    motivo: MotivoValoracion | None = None
    comentario: str | None = Field(default=None, max_length=MAX_COMENTARIO)
