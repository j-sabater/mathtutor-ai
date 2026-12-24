"""Documento intermedio: lo que devuelve el LLM (spec 03 §A3, §A3.1)."""

from __future__ import annotations

from itertools import groupby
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
    solucion_latex: str = ""
    pasos: list[PasoSolucion] = Field(default_factory=list)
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


def secuencia_dificultad(n: int) -> list[int] | None:
    """Dificultades de una serie (o bloque) de ``n`` ejercicios con su reparto (A3.1, R38)."""
    reparto = reparto_dificultad(n)
    if reparto is None:
        return None
    facil, medio, dificil = reparto
    cincos = max(1, dificil // 3) if dificil > 1 else 0
    faciles = [2] if facil == 1 else [1] + [2] * (facil - 1)
    return [*faciles, *[3] * medio, *[4] * (dificil - cincos), *[5] * cincos]


def _categoria(dificultad: int) -> int:
    """0 = fácil (1-2), 1 = medio (3), 2 = difícil (4-5)."""
    if dificultad <= 2:
        return 0
    return 1 if dificultad == 3 else 2


def _bloques(serie: SerieEjercicios) -> list[list[EjercicioGenerado]]:
    """Tramos seguidos de ejercicios del mismo tipo."""
    return [list(tramo) for _, tramo in groupby(serie.ejercicios, key=lambda e: e.tipo)]


def _por_bloques(bloques: list[list[EjercicioGenerado]]) -> bool:
    """Cada tipo ocupa un único tramo y hay más de uno (R38)."""
    return len(bloques) > 1 and len({b[0].tipo for b in bloques}) == len(bloques)


def ordenar_serie(serie: SerieEjercicios) -> SerieEjercicios:
    """Ordena de fácil a difícil sin pedírselo al LLM (R38).

    Si la serie viene por bloques de tipos distintos (dos o más ejercicios cada uno), conserva
    el orden de los bloques y ordena dentro de cada uno; si no, ordena la serie entera.
    """
    bloques = _bloques(serie)
    if not (_por_bloques(bloques) and all(len(b) > 1 for b in bloques)):
        bloques = [serie.ejercicios]
    ordenados = [e for b in bloques for e in sorted(b, key=lambda e: e.dificultad)]
    return serie.model_copy(update={"ejercicios": ordenados})


def validar_orden(serie: SerieEjercicios) -> Result[None, str]:
    """De fácil a difícil en toda la serie o dentro de cada bloque de un tipo (A3.1, R38)."""

    def creciente(ejercicios: list[EjercicioGenerado]) -> bool:
        dificultades = [e.dificultad for e in ejercicios]
        return dificultades == sorted(dificultades)

    bloques = _bloques(serie)
    if creciente(serie.ejercicios) or (_por_bloques(bloques) and all(map(creciente, bloques))):
        return Success(None)
    return Failure("Los ejercicios deben ir ordenados de fácil a difícil.")


def _niveles(dificultades: list[int]) -> tuple[int, int, int]:
    """Cuántos ejercicios hay de cada nivel (fácil, medio, difícil)."""
    niveles = [_categoria(d) for d in dificultades]
    return niveles.count(0), niveles.count(1), niveles.count(2)


def _reparto_por_bloques(serie: SerieEjercicios) -> tuple[int, int, int] | None:
    """Suma del reparto de cada bloque; un bloque de 1 o 2 cuenta tal como viene."""
    bloques = _bloques(serie)
    if not _por_bloques(bloques):
        return None
    repartos = [reparto_dificultad(len(b)) or _niveles([e.dificultad for e in b]) for b in bloques]
    return sum(r[0] for r in repartos), sum(r[1] for r in repartos), sum(r[2] for r in repartos)


def _cerca(real: tuple[int, int, int], esperado: tuple[int, int, int] | None, n: int) -> bool:
    margen = 1 if n > 5 else 0
    return esperado is not None and all(
        abs(r - e) <= margen for r, e in zip(real, esperado, strict=True)
    )


def _dificultades_pedidas(serie: SerieEjercicios) -> str:
    """Secuencia de dificultad de la serie o de cada bloque, para la corrección del LLM."""
    bloques = _bloques(serie)
    if not _por_bloques(bloques):
        bloques = [serie.ejercicios]
    textos = []
    for b in bloques:
        secuencia = secuencia_dificultad(len(b)) or [e.dificultad for e in b]
        nombre = f"{b[0].tipo}: " if len(bloques) > 1 else ""
        textos.append(nombre + ", ".join(map(str, secuencia)))
    return "; ".join(textos)


def validar_reparto(serie: SerieEjercicios, n: int) -> Result[None, str]:
    """Comprueba número, orden de fácil a difícil y reparto de la serie (A3.1).

    Con más de 5 ejercicios cada nivel puede desviarse en uno, y una serie por bloques también
    puede seguir el reparto de cada bloque (R38).
    """
    dificultades = [e.dificultad for e in serie.ejercicios]
    if len(dificultades) != n:
        return Failure(f"La serie debe tener {n} ejercicios y tiene {len(dificultades)}.")
    orden = validar_orden(serie)
    if isinstance(orden, Failure):
        return orden
    esperado = reparto_dificultad(n)
    if esperado is None:
        return Success(None)
    real = _niveles(dificultades)
    if _cerca(real, esperado, n) or _cerca(real, _reparto_por_bloques(serie), n):
        return Success(None)
    motivo = f"Reparto (fácil, medio, difícil) esperado {esperado} y recibido {real}."
    return Failure(
        f"{motivo} Usa ejercicios de estas dificultades: {_dificultades_pedidas(serie)}."
    )
