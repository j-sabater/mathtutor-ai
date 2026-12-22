"""Entidades de dominio puras (sin dependencias de infraestructura)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mathtutor.domain.value_objects import LatexString


class BloqueConcepto(StrEnum):
    """Bloques curriculares de Matemáticas II."""

    LIMITES = "Límites"
    DERIVADAS = "Derivadas"
    INTEGRALES = "Integrales"
    OPTIMIZACION = "Optimización"
    CONTINUIDAD = "Continuidad"


class TipoEjercicio(StrEnum):
    """Tipos de ejercicios soportados."""

    CALCULO_LIMITE = "calculo_limite"
    DERIVAR_FUNCION = "derivar_funcion"
    CALCULAR_INTEGRAL = "calcular_integral"
    INTEGRAL_DEFINIDA = "integral_definida"
    OPTIMIZACION = "optimizacion"
    ESTUDIO_FUNCION = "estudio_funcion"
    AREA_RECINTO = "area_recinto"
    VOLUMEN_REVOLUCION = "volumen_revolucion"


class FuenteEjercicio(StrEnum):
    """Origen del ejercicio."""

    MANUAL = "manual"
    GENERADO_IA = "generado_ia"
    EVAU_2023 = "evau_2023"
    BANCO_EJERCICIOS = "banco_ejercicios"
    # spec 01 §2.1.2 (v2)
    GENERADO = "generado"
    EVAU_MADRID = "evau_madrid"
    MATERIAL_PROPIO = "material_propio"


class TipoPrerequisito(StrEnum):
    """Tipos de prerrequisito entre conceptos."""

    HARD = "hard"
    SOFT = "soft"


class RolUsuario(StrEnum):
    """Roles de usuario."""

    STUDENT = "student"
    TEACHER = "teacher"


def generate_id() -> str:
    """Genera UUID v7-like (timestamp + random)."""
    return str(uuid4())


def now_utc() -> datetime:
    """Timestamp UTC actual."""
    return datetime.now(UTC)


class Concepto(BaseModel):
    """Concepto curricular atómico (Matemáticas II: Cálculo)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(default_factory=generate_id)
    codigo: Annotated[str, Field(min_length=1, pattern=r"^[A-Z]{3}-\d{2}$")]
    nombre: Annotated[str, Field(min_length=1)]
    bloque: BloqueConcepto
    nivel: Annotated[int, Field(ge=1, le=3)]
    descripcion: str
    latex_definicion: str  # Definición legible, no necesariamente parseable por SymPy
    prerequisitos_codigos: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=now_utc)
    updated_at: datetime = Field(default_factory=now_utc)

    @field_validator("codigo")
    @classmethod
    def validate_codigo_format(cls, v: str) -> str:
        if not v.upper().startswith(("LIM", "DER", "INT", "OPT", "CON")):
            raise ValueError(
                "Código debe empezar con prefijo de bloque válido (LIM, DER, INT, OPT, CON)"
            )
        return v.upper()


class Ejercicio(BaseModel):
    """Instancia de problema asignable a la alumna."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(default_factory=generate_id)
    enunciado_latex: LatexString
    enunciado_texto: Annotated[str, Field(min_length=1)]
    tipo: TipoEjercicio
    dificultad: Annotated[int, Field(ge=1, le=5)]
    tiempo_estimado: Annotated[int, Field(ge=1, le=120)]
    fuente: FuenteEjercicio
    metadata_json: str = "{}"
    solucion_canonica_latex: LatexString | None = None
    pasos_solucion: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=now_utc)
    updated_at: datetime = Field(default_factory=now_utc)


class User(BaseModel):
    """Alumna/Profesor (MVP: single-user simplificado)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(min_length=1)]
    nombre: Annotated[str, Field(min_length=1)]
    email: str | None = None
    rol: RolUsuario = RolUsuario.STUDENT
    created_at: datetime = Field(default_factory=now_utc)
