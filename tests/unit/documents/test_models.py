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
    TipoEjercicioDoc,
    ordenar_serie,
    reparto_dificultad,
    secuencia_dificultad,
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


def _mixta(*ejercicios: tuple[TipoEjercicioDoc, int]) -> SerieEjercicios:
    return SerieEjercicios(
        titulo="Mixta",
        ejercicios=[_ej(d).model_copy(update={"tipo": t}) for t, d in ejercicios],
        por_que="Practicar.",
    )


def _resumen(serie: SerieEjercicios) -> list[tuple[str, int]]:
    return [(e.tipo, e.dificultad) for e in serie.ejercicios]


def test_ordenar_serie_de_un_tipo_va_de_facil_a_dificil() -> None:
    dificultades = [e.dificultad for e in ordenar_serie(_serie([4, 1, 5, 3, 4])).ejercicios]
    assert dificultades == [1, 3, 4, 4, 5]


def test_ordenar_serie_por_bloques_respeta_el_orden_de_los_bloques() -> None:
    serie = _mixta(
        ("integral_definida", 3),
        ("integral_definida", 1),
        ("area_recinto", 4),
        ("area_recinto", 3),
        ("volumen_revolucion", 4),
        ("volumen_revolucion", 4),
    )
    assert _resumen(ordenar_serie(serie)) == [
        ("integral_definida", 1),
        ("integral_definida", 3),
        ("area_recinto", 3),
        ("area_recinto", 4),
        ("volumen_revolucion", 4),
        ("volumen_revolucion", 4),
    ]


def test_ordenar_serie_mezclada_sin_bloques_ordena_toda_la_serie() -> None:
    serie = _mixta(
        ("calculo_limite", 4),
        ("derivar_funcion", 1),
        ("calculo_limite", 3),
    )
    assert _resumen(ordenar_serie(serie)) == [
        ("derivar_funcion", 1),
        ("calculo_limite", 3),
        ("calculo_limite", 4),
    ]


#: Plan real de NVIDIA para "5 integrales definidas, 5 áreas y 3 volúmenes" (3/4/6, no 3/3/7).
_PLAN_13: list[tuple[TipoEjercicioDoc, int]] = [
    *(("integral_definida", d) for d in (1, 2, 2, 3, 3)),
    *(("area_recinto", d) for d in (3, 3, 4, 4, 5)),
    *(("volumen_revolucion", d) for d in (4, 4, 5)),
]


def test_serie_larga_por_bloques_admite_uno_de_diferencia_por_nivel() -> None:
    assert reparto_dificultad(13) == (3, 3, 7)
    assert validar_reparto(_mixta(*_PLAN_13), 13) == Success(None)


def test_serie_larga_con_dos_de_diferencia_no_valida() -> None:
    plan = [(t, 3 if d == 4 else d) for t, d in _PLAN_13]
    assert isinstance(validar_reparto(_mixta(*plan), 13), Failure)


def test_serie_por_bloques_admite_el_reparto_de_cada_bloque() -> None:
    """7 + 6: por bloques toca 2/2/9; el de 13 seguidos sería 3/3/7."""
    plan: list[tuple[TipoEjercicioDoc, int]] = [
        *(("integral_definida", d) for d in (2, 3, 4, 4, 4, 5, 5)),
        *(("area_recinto", d) for d in (2, 3, 4, 4, 4, 5)),
    ]
    assert validar_reparto(_mixta(*plan), 13) == Success(None)


@pytest.mark.parametrize(
    ("n", "secuencia"),
    [(3, [2, 3, 4]), (5, [2, 3, 4, 4, 5]), (8, [1, 2, 3, 3, 4, 4, 4, 5]), (2, None)],
)
def test_secuencia_dificultad(n: int, secuencia: list[int] | None) -> None:
    assert secuencia_dificultad(n) == secuencia


def test_reparto_por_bloques_incorrecto_dice_las_dificultades_de_cada_bloque() -> None:
    plan = [(t, 1) for t, _ in _PLAN_13]
    motivo = validar_reparto(_mixta(*plan), 13).failure()
    assert "integral_definida: 2, 3, 4, 4, 5; " in motivo
    assert "volumen_revolucion: 2, 3, 4" in motivo


def test_bloque_desordenado_no_valida() -> None:
    plan = [*_PLAN_13[:5], *reversed(_PLAN_13[5:10]), *_PLAN_13[10:]]
    assert isinstance(validar_reparto(_mixta(*plan), 13), Failure)
