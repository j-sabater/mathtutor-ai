"""Tests de los modelos del documento intermedio (spec 03 §A3, §A3.1)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from returns.result import Failure, Success

from mathtutor.documents.models import (
    Apuntes,
    EjercicioGenerado,
    ErrorTipico,
    PasoSolucion,
    SerieEjercicios,
    reparto_dificultad,
    validar_reparto,
)


def _ej(dificultad: int) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=dificultad,
        enunciado="Deriva $f(x)=x^2$.",
        objetivo_latex="x^2",
        solucion_latex="2x",
        pasos=[PasoSolucion(latex="2x")],
        conceptos=["DER-01"],
    )


def _serie(dificultades: list[int]) -> SerieEjercicios:
    return SerieEjercicios(
        titulo="Derivadas",
        ejercicios=[_ej(d) for d in dificultades],
        por_que="Practicar.",
    )


def test_reparto_5_es_1_1_3() -> None:
    assert reparto_dificultad(5) == (1, 1, 3)


def test_reparto_8() -> None:
    assert reparto_dificultad(8) == (2, 2, 4)


@pytest.mark.parametrize("n", [1, 2])
def test_reparto_2_lo_decide_el_encargo(n: int) -> None:
    assert reparto_dificultad(n) is None


def test_serie_valida_5() -> None:
    assert validar_reparto(_serie([1, 3, 4, 4, 5]), 5) == Success(None)
    assert validar_reparto(_serie([2, 3, 4, 5, 5]), 5) == Success(None)


def test_serie_desordenada_no_valida() -> None:
    assert isinstance(validar_reparto(_serie([4, 1, 3, 4, 5]), 5), Failure)


def test_serie_con_reparto_incorrecto_no_valida() -> None:
    assert isinstance(validar_reparto(_serie([1, 2, 3, 4, 5]), 5), Failure)


def test_serie_con_numero_incorrecto_no_valida() -> None:
    assert isinstance(validar_reparto(_serie([1, 3, 4, 5]), 5), Failure)


def test_serie_pequena_solo_exige_orden() -> None:
    assert validar_reparto(_serie([2, 4]), 2) == Success(None)
    assert isinstance(validar_reparto(_serie([4, 2]), 2), Failure)


def test_apuntes_exige_2_ejemplos_y_3_practica() -> None:
    base: dict[str, Any] = {
        "titulo": "Regla de la cadena",
        "idea_clave": "Derivar de fuera adentro.",
        "procedimiento": [PasoSolucion(latex="f'(g(x))g'(x)")],
        "errores_tipicos": [
            ErrorTipico(
                patron_codigo="DER-CADENA-01",
                descripcion="Olvida derivar lo de dentro.",
                ejemplo_error_latex="2x",
                correccion_latex="2x\\cdot 3",
            )
        ],
        "ejemplos_resueltos": [_ej(1), _ej(2)],
        "practica": [_ej(2), _ej(3), _ej(4)],
        "por_que": "Base.",
    }
    Apuntes(**base)
    with pytest.raises(ValidationError):
        Apuntes(**{**base, "ejemplos_resueltos": [_ej(1)]})
    with pytest.raises(ValidationError):
        Apuntes(**{**base, "practica": [_ej(2), _ej(3)]})


def test_apuntes_exige_un_error_tipico() -> None:
    with pytest.raises(ValidationError):
        Apuntes(
            titulo="T",
            idea_clave="I",
            procedimiento=[],
            errores_tipicos=[],
            ejemplos_resueltos=[_ej(1), _ej(2)],
            practica=[_ej(2), _ej(3), _ej(4)],
            por_que="x",
        )


def test_dificultad_fuera_de_rango() -> None:
    with pytest.raises(ValidationError):
        _ej(6)
