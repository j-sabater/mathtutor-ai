"""Documento intermedio: lo que devuelve el LLM (spec 03 §A3, §A3.1)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Failure, Result, Success

TipoDocumento = Literal["serie_ejercicios", "apuntes", "ejemplo_resuelto"]

# Mismos valores que `domain.entities.TipoEjercicio` (mapeo 1:1 al guardar en el grafo).
TipoEjercicioDoc = Literal[
    "calculo_limite",
    "derivar_funcion",
    "calcular_integral",
    "integral_definida",
    "optimizacion",
    "estudio_funcion",
    "area_recinto",
    "volumen_revolucion",
]

Dificultad = Annotated[int, Field(ge=1, le=5)]


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PasoSolucion(_Modelo):
    latex: str
    explicacion: str = ""


class Afirmacion(_Modelo):
    tipo: Literal[
        "dominio",
        "corte_eje_x",
        "corte_eje_y",
        "asintota_vertical",
        "asintota_horizontal",
        "asintota_oblicua",
        "crecimiento",
        "decrecimiento",
        "maximo",
        "minimo",
        "concavidad",
        "convexidad",
        "punto_inflexion",
    ]
    latex: str


class ErrorTipico(_Modelo):
    patron_codigo: str
    descripcion: str
    ejemplo_error_latex: str
    correccion_latex: str


class EjercicioGenerado(_Modelo):
    tipo: TipoEjercicioDoc
    dificultad: Dificultad
    enunciado: str
    objetivo_latex: str
    planteamiento_latex: list[str] = Field(default_factory=list)
    afirmaciones: list[Afirmacion] = Field(default_factory=list)
    solucion_latex: str
    pasos: list[PasoSolucion]
    conceptos: list[str]
    patrones_objetivo: list[str] = Field(default_factory=list)
    referencia_id: str | None = None


class SerieEjercicios(_Modelo):
    titulo: str
    ejercicios: list[EjercicioGenerado]
    por_que: str


class Apuntes(_Modelo):
    titulo: str
    idea_clave: str
    procedimiento: list[PasoSolucion]
    errores_tipicos: Annotated[list[ErrorTipico], Field(min_length=1)]
    ejemplos_resueltos: Annotated[list[EjercicioGenerado], Field(min_length=2, max_length=2)]
    practica: Annotated[list[EjercicioGenerado], Field(min_length=3)]
    por_que: str


class EjemploResuelto(_Modelo):
    titulo: str
    ejercicio: EjercicioGenerado
    por_que: str


def reparto_dificultad(n: int) -> tuple[int, int, int] | None:
    """Reparto (fácil, medio, difícil) de una serie de ``n`` ejercicios (A3.1).

    Devuelve ``None`` si ``n <= 2``: el reparto lo decide el encargo.
    """
    if n <= 2:
        return None
    facil = max(1, round(0.2 * n))
    medio = max(1, round(0.2 * n))
    return facil, medio, n - facil - medio


def _categoria(dificultad: int) -> int:
    """0 = fácil (1-2), 1 = medio (3), 2 = difícil (4-5)."""
    if dificultad <= 2:
        return 0
    return 1 if dificultad == 3 else 2


def validar_reparto(serie: SerieEjercicios, n: int) -> Result[None, str]:
    """Comprueba número, orden de fácil a difícil y reparto de la serie (A3.1)."""
    dificultades = [e.dificultad for e in serie.ejercicios]
    if len(dificultades) != n:
        return Failure(f"La serie debe tener {n} ejercicios y tiene {len(dificultades)}.")
    if dificultades != sorted(dificultades):
        return Failure("Los ejercicios deben ir ordenados de fácil a difícil.")
    esperado = reparto_dificultad(n)
    if esperado is None:
        return Success(None)
    real = (
        sum(1 for d in dificultades if _categoria(d) == 0),
        sum(1 for d in dificultades if _categoria(d) == 1),
        sum(1 for d in dificultades if _categoria(d) == 2),
    )
    if real != esperado:
        return Failure(f"Reparto (fácil, medio, difícil) esperado {esperado} y recibido {real}.")
    return Success(None)
