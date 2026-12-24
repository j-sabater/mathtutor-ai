"""Modelos de memoria v2: conversaciones, propuestas y read models (spec 01 §2.1.7-2.1.10)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from mathtutor.domain.entities import Ejercicio

ALUMNA_ID = "alumna_principal"

Nivel = Annotated[float, Field(ge=0.0, le=1.0)]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TipoPropuesta(StrEnum):
    OBSERVACION = "observacion"
    ESTADO_CURRICULAR = "estado_curricular"
    PATRON = "patron"


class EstadoPropuesta(StrEnum):
    PENDIENTE = "pendiente"
    APROBADA = "aprobada"
    DESCARTADA = "descartada"
    REVERTIDA = "revertida"


class Direccion(StrEnum):
    DIFICULTAD = "dificultad"
    PROGRESO = "progreso"
    NEUTRA = "neutra"


class Intensidad(StrEnum):
    LEVE = "leve"
    MODERADA = "moderada"
    FUERTE = "fuerte"


class CambioPropuesto(_Frozen):
    concepto_codigo: str
    nivel_anterior: float | None = None
    estimacion_inicial: float | None = None
    nivel_propuesto: float


class PatronNuevo(_Frozen):
    """Patrón de error propuesto por el tutor IA (spec 03 §A7)."""

    codigo: Annotated[str, Field(pattern=r"^ERR-[A-Z0-9-]{3,40}$")]
    nombre: str
    descripcion: str
    concepto_codigo: str
    severidad: Annotated[int, Field(ge=1, le=3)]
    ejemplo_latex: str = ""
    correccion_latex: str = ""


class Propuesta(_Frozen):
    id: str
    conversacion_id: str
    tipo: TipoPropuesta
    estado: EstadoPropuesta
    texto_origen: str
    resumen: str
    direccion: Direccion | None = None
    intensidad: Intensidad | None = None
    cambios: list[CambioPropuesto] = Field(default_factory=list)
    patrones: list[str] = Field(default_factory=list)
    patrones_nuevos: list[PatronNuevo] = Field(default_factory=list)
    bloque_actual: str | None = None
    editada: bool = False
    created_at: datetime
    resuelta_at: datetime | None = None


class Conversacion(_Frozen):
    id: str
    titulo: str
    estado: Literal["activa", "archivada"]
    created_at: datetime
    updated_at: datetime


class NivelEditado(_Frozen):
    concepto_codigo: str
    nivel: float


class EdicionPropuesta(_Frozen):
    niveles: list[NivelEditado] = Field(default_factory=list)
    resumen: str | None = None
    patrones: list[str] | None = None


class CambioAAplicar(_Frozen):
    """Cambio de dominio a aplicar al aprobar (spec 01 §4.8).

    ``nivel_nuevo`` se calculó sobre ``nivel_previsto``. Si hay paso RV-07 (``direccion``) y el
    nivel real al aprobar difiere de ``nivel_previsto``, el paso se recalcula sobre el nivel real
    (``nivel_a_aplicar``). Sin ``direccion`` (nivel editado por el tutor) se aplica tal cual.
    """

    cambio_id: str
    concepto_codigo: str
    nivel_nuevo: float
    nivel_previsto: float | None = None
    direccion: Direccion | None = None
    intensidad: Intensidad | None = None


class CambioAplicado(_Frozen):
    """Cambio efectivamente aplicado: niveles reales anterior y nuevo."""

    cambio_id: str
    concepto_codigo: str
    nivel_anterior: float | None
    nivel_nuevo: float


class Reversion(_Frozen):
    cambio_id: str
    concepto_codigo: str
    nivel_restaurado: float | None  # None = borrar la arista :MASTERY_LEVEL


class ContextoReversion(_Frozen):
    concepto_codigo: str
    nivel_anterior: float | None
    nivel_nuevo: float
    nivel_actual: float | None
    hubo_cambios_posteriores: bool
    estimacion_inicial: float | None


# ── Read models (también salidas de herramientas, spec 03 §A8) ───────────


class NivelConcepto(_Frozen):
    codigo: str
    nombre: str
    nivel: float | None = None


class ObservacionResumen(_Frozen):
    id: str
    fecha: datetime
    resumen: str
    direccion: str
    intensidad: str | None = None
    conceptos: list[str] = Field(default_factory=list)
    patrones: list[str] = Field(default_factory=list)


class EstadoAlumna(_Frozen):
    bloque_actual: str | None = None
    conceptos: list[NivelConcepto] = Field(default_factory=list)
    pendientes: int = 0
    ultimas_observaciones: list[ObservacionResumen] = Field(default_factory=list)


class PrerrequisitoNivel(_Frozen):
    codigo: str
    nombre: str
    nivel: float | None = None


class DocumentoResumen(_Frozen):
    id: str
    titulo: str
    tipo: str
    fecha: datetime
    valoraciones: list[dict[str, Any]] = Field(default_factory=list)


TipoDocumentoGrafo = Literal["serie_ejercicios", "apuntes", "ejemplo_resuelto"]
VarianteArchivo = Literal["enunciados", "soluciones", "unico"]
MotivoValoracion = Literal[
    "muy_facil", "muy_dificil", "no_es_su_problema", "error", "poco_estilo_evau", "otro"
]


class ArchivoDocumento(_Frozen):
    """Un PDF del documento: ruta relativa a la raíz y SHA-256 (RN-13)."""

    variante: VarianteArchivo
    ruta_relativa: str
    sha256: str
    paginas: int


class DescartadoDocumento(_Frozen):
    motivo: str


class VerificacionDocumento(_Frozen):
    """Resumen de verificación (spec 01 §2.1.11 ``verificacion_json``)."""

    total: int
    verificados: int
    descartados: list[DescartadoDocumento] = Field(default_factory=list)


class EjercicioDocumento(_Frozen):
    """Ejercicio generado que contiene un documento (``:CONTIENE``) y los conceptos que evalúa.

    ``ejercicio.fuente`` debe ser ``generado``; se guarda siempre con ``verificado = true``
    (RN-10: solo entran en un documento ejercicios verificados por SymPy).
    """

    ejercicio: Ejercicio
    conceptos: list[str] = Field(min_length=1)
    expresion_principal_latex: str | None = None


#: Máximo de ejercicios de una serie, también sumando sus bloques (spec 03 §A8).
MAX_EJERCICIOS: Final = 20


class BloqueEncargo(_Frozen):
    """Parte de una serie que se pide al LLM por separado (spec 03 §A3.1, R43)."""

    descripcion: Annotated[
        str, Field(min_length=1, description="Qué ejercicios lleva el bloque, sin decir cuántos")
    ]
    n: Annotated[int, Field(ge=1, le=MAX_EJERCICIOS, description="Cuántos ejercicios")]


class EncargoDocumento(_Frozen):
    """Lo que se pidió al generar un documento; se guarda para poder regenerarlo igual."""

    texto: str
    n_ejercicios: int | None = None
    bloques: list[BloqueEncargo] = Field(default_factory=list)


class Documento(_Frozen):
    """Material generado (spec 01 §2.1.11). ``created_at`` lo fija la BD al crear."""

    id: str
    tipo: TipoDocumentoGrafo
    titulo: str
    version: Annotated[int, Field(ge=1)] = 1
    archivos: list[ArchivoDocumento]
    raiz_documentos: str
    plantilla_version: str
    prompt_version: str
    verificacion: VerificacionDocumento
    ejercicios: list[EjercicioDocumento] = Field(default_factory=list)
    encargo: EncargoDocumento | None = None
    created_at: datetime


class Valoracion(_Frozen):
    """Opinión del tutor sobre un documento (spec 01 §2.1.12). ``created_at`` lo fija la BD."""

    id: str
    positiva: bool
    motivo: MotivoValoracion | None = None
    comentario: str | None = None
    created_at: datetime


class ConceptoDocumento(_Frozen):
    """Concepto que trabaja un documento (``:TRABAJA``)."""

    codigo: str
    nombre: str


class ArchivoResumen(_Frozen):
    """Variante de un PDF del documento, sin ruta (lista del Archivo)."""

    variante: VarianteArchivo
    paginas: int


class DocumentoListado(_Frozen):
    """Elemento de la lista del Archivo: lo necesario para pintarlo sin pedir el detalle."""

    id: str
    titulo: str
    tipo: TipoDocumentoGrafo
    version: int
    fecha: datetime
    conceptos: list[ConceptoDocumento] = Field(default_factory=list)
    archivos: list[ArchivoResumen] = Field(default_factory=list)
    valoraciones: list[dict[str, Any]] = Field(default_factory=list)
    #: Resumen de verificación (tarjeta restaurada al reabrir la conversación, spec 05 §8.2).
    verificacion: VerificacionDocumento | None = None


class DocumentoEnRaiz(_Frozen):
    """Documento de la app con sus archivos en una raíz (mover la carpeta, R26)."""

    id: str
    archivos: list[ArchivoDocumento]


class DocumentoDetalle(_Frozen):
    """Documento con su contexto: origen, versión anterior, conceptos, patrones y valoraciones."""

    id: str
    tipo: TipoDocumentoGrafo
    titulo: str
    version: int
    archivos: list[ArchivoDocumento]
    raiz_documentos: str
    plantilla_version: str
    prompt_version: str
    verificacion: VerificacionDocumento
    created_at: datetime
    conversacion_id: str | None = None
    version_de: str | None = None
    conceptos: list[str] = Field(default_factory=list)
    patrones: list[str] = Field(default_factory=list)
    ejercicios_ids: list[str] = Field(default_factory=list)
    valoraciones: list[Valoracion] = Field(default_factory=list)
    #: ``None`` en los documentos creados antes de guardarlo.
    encargo: EncargoDocumento | None = None


class VecindarioConcepto(_Frozen):
    codigo: str
    nombre: str
    bloque: str
    nivel: float | None = None
    prerrequisitos: list[PrerrequisitoNivel] = Field(default_factory=list)
    observaciones: list[ObservacionResumen] = Field(default_factory=list)
    documentos: list[DocumentoResumen] = Field(default_factory=list)
    frecuencia_evau: int = 0


class ConceptoCoincidencia(_Frozen):
    codigo: str
    nombre: str
    puntuacion: float


class PatronResumen(_Frozen):
    codigo: str
    nombre: str
    descripcion: str
    concepto_codigo: str
    severidad: int


class EstadoLinea(_Frozen):
    bloque_actual: str | None = None
    pendientes: int = 0
    ultima_observacion: datetime | None = None
    ultimo_cambio: NivelConcepto | None = None


class NodoGrafo(_Frozen):
    """Concepto en el panel del grafo (spec 01 §4.10, spec 05 §10).

    ``pendiente`` es ``True`` si alguna propuesta pendiente cambia su dominio;
    ``dependientes`` son los conceptos a los que apunta ``:PREREQUISITE_OF``.
    """

    codigo: str
    nombre: str
    area: str | None = None
    bloque: str
    nivel: float | None = None
    observaciones: int = 0
    ultima_observacion: datetime | None = None
    pendiente: bool = False
    dependientes: list[str] = Field(default_factory=list)


class GrafoConocimiento(_Frozen):
    """Lectura completa del panel: un nodo por concepto, ordenados por bloque y código."""

    nodos: list[NodoGrafo] = Field(default_factory=list)
