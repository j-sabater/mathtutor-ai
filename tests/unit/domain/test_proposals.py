"""Tests de la aritmética de propuestas (spec 01 §2.1.8, RN-05)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioPropuesto,
    ContextoReversion,
    Direccion,
    EdicionPropuesta,
    EstadoPropuesta,
    Intensidad,
    NivelEditado,
    Propuesta,
    TipoPropuesta,
)
from mathtutor.domain.proposals import (
    apply_edits,
    build_cambios_estado_curricular,
    build_cambios_observacion,
    compute_reversion,
    nivel_a_aplicar,
    rank_conceptos,
)


def _propuesta() -> Propuesta:
    return Propuesta(
        id="p1",
        conversacion_id="c1",
        tipo=TipoPropuesta.OBSERVACION,
        estado=EstadoPropuesta.PENDIENTE,
        texto_origen="le cuesta la cadena",
        resumen="r",
        direccion=Direccion.DIFICULTAD,
        intensidad=Intensidad.MODERADA,
        cambios=[
            CambioPropuesto(
                concepto_codigo="DER-03",
                nivel_anterior=0.6,
                estimacion_inicial=None,
                nivel_propuesto=0.45,
            )
        ],
        created_at=datetime(2026, 12, 18, tzinfo=UTC),
    )


@pytest.mark.unit
def test_build_cambios_uses_estimate_when_no_level() -> None:
    r = build_cambios_observacion(
        ["DER-03"], {"DER-03": None}, {"DER-03": 0.5}, Direccion.DIFICULTAD, Intensidad.MODERADA
    ).unwrap()
    assert r == [
        CambioPropuesto(
            concepto_codigo="DER-03",
            nivel_anterior=None,
            estimacion_inicial=0.5,
            nivel_propuesto=0.35,
        )
    ]


@pytest.mark.unit
def test_build_cambios_uses_current_level() -> None:
    r = build_cambios_observacion(
        ["DER-04"], {"DER-04": 0.7}, {}, Direccion.PROGRESO, Intensidad.LEVE
    ).unwrap()
    assert r[0].nivel_anterior == 0.7
    assert r[0].estimacion_inicial is None
    assert r[0].nivel_propuesto == pytest.approx(0.75)


@pytest.mark.unit
def test_build_cambios_missing_estimate_lists_codes() -> None:
    e = build_cambios_observacion(
        ["DER-03", "DER-04"],
        {"DER-03": None, "DER-04": 0.7},
        {},
        Direccion.PROGRESO,
        Intensidad.LEVE,
    ).failure()
    assert e.code == "MISSING_ESTIMATE"
    assert e.codigos == ["DER-03"]


@pytest.mark.unit
def test_build_cambios_estimate_out_of_bounds_and_empty() -> None:
    e = build_cambios_observacion(
        ["DER-03"], {"DER-03": None}, {"DER-03": 1.5}, Direccion.PROGRESO, Intensidad.LEVE
    ).failure()
    assert e.code == "OUT_OF_BOUNDS"
    assert e.codigos == ["DER-03"]
    e2 = build_cambios_observacion([], {}, {}, Direccion.PROGRESO, Intensidad.LEVE).failure()
    assert e2.code == "EMPTY"


@pytest.mark.unit
def test_estado_curricular_only_sets_unknown_concepts() -> None:
    r = build_cambios_estado_curricular(
        ["INT-01", "INT-02"], {"INT-01": None, "INT-02": 0.4}, {"INT-01": 0.2}
    ).unwrap()
    assert [c.concepto_codigo for c in r] == ["INT-01"]
    assert r[0].nivel_propuesto == 0.2
    assert r[0].estimacion_inicial == 0.2
    assert r[0].nivel_anterior is None


@pytest.mark.unit
def test_estado_curricular_missing_estimate() -> None:
    e = build_cambios_estado_curricular(["INT-01"], {"INT-01": None}, {}).failure()
    assert e.code == "MISSING_ESTIMATE"
    assert e.codigos == ["INT-01"]


@pytest.mark.unit
def test_apply_edits_sets_exact_level_and_flags_edited() -> None:
    p = apply_edits(
        _propuesta(),
        EdicionPropuesta(
            niveles=[NivelEditado(concepto_codigo="DER-03", nivel=0.5)], resumen="nuevo"
        ),
    ).unwrap()
    assert p.cambios[0].nivel_propuesto == 0.5
    assert p.resumen == "nuevo"
    assert p.editada is True


@pytest.mark.unit
def test_apply_edits_patrones() -> None:
    p = apply_edits(_propuesta(), EdicionPropuesta(patrones=["ERR-X-YYY"])).unwrap()
    assert p.patrones == ["ERR-X-YYY"]
    assert p.editada is True


@pytest.mark.unit
def test_apply_edits_rejects_unknown_concept_and_out_of_bounds() -> None:
    e = apply_edits(
        _propuesta(),
        EdicionPropuesta(niveles=[NivelEditado(concepto_codigo="XXX-01", nivel=0.5)]),
    ).failure()
    assert e.code == "INVALID_EDIT"
    e2 = apply_edits(
        _propuesta(),
        EdicionPropuesta(niveles=[NivelEditado(concepto_codigo="DER-03", nivel=1.5)]),
    ).failure()
    assert e2.code == "OUT_OF_BOUNDS"


@pytest.mark.unit
def test_compute_reversion_restores_previous_when_no_later_change() -> None:
    ctx = ContextoReversion(
        concepto_codigo="DER-03",
        nivel_anterior=0.6,
        nivel_nuevo=0.45,
        nivel_actual=0.45,
        hubo_cambios_posteriores=False,
        estimacion_inicial=None,
    )
    assert compute_reversion(ctx) == 0.6


@pytest.mark.unit
def test_compute_reversion_none_when_edge_was_created() -> None:
    ctx = ContextoReversion(
        concepto_codigo="DER-03",
        nivel_anterior=None,
        nivel_nuevo=0.35,
        nivel_actual=0.35,
        hubo_cambios_posteriores=False,
        estimacion_inicial=0.5,
    )
    assert compute_reversion(ctx) is None


@pytest.mark.unit
def test_compute_reversion_inverse_delta_when_later_change() -> None:
    ctx = ContextoReversion(
        concepto_codigo="DER-03",
        nivel_anterior=0.6,
        nivel_nuevo=0.45,
        nivel_actual=0.60,
        hubo_cambios_posteriores=True,
        estimacion_inicial=None,
    )
    assert compute_reversion(ctx) == pytest.approx(0.75)


@pytest.mark.unit
def test_compute_reversion_inverse_delta_uses_estimate_when_edge_was_created() -> None:
    ctx = ContextoReversion(
        concepto_codigo="DER-03",
        nivel_anterior=None,
        nivel_nuevo=0.35,
        nivel_actual=0.5,
        hubo_cambios_posteriores=True,
        estimacion_inicial=0.5,
    )
    assert compute_reversion(ctx) == pytest.approx(0.65)


@pytest.mark.unit
def test_compute_reversion_clamps() -> None:
    ctx = ContextoReversion(
        concepto_codigo="DER-03",
        nivel_anterior=0.9,
        nivel_nuevo=0.1,
        nivel_actual=0.9,
        hubo_cambios_posteriores=True,
        estimacion_inicial=None,
    )
    assert compute_reversion(ctx) == 1.0


@pytest.mark.unit
def test_rank_conceptos_matches_accentless_and_partial() -> None:
    r = rank_conceptos(
        "regla de la cadena",
        [("DER-03", "Regla de la cadena", "..."), ("DER-02", "Reglas de derivación", "...")],
    )
    assert r[0].codigo == "DER-03"


@pytest.mark.unit
def test_rank_conceptos_accents_description_and_limit() -> None:
    r = rank_conceptos(
        "derivacion",
        [
            ("DER-02", "Reglas de derivación", "x"),
            ("INT-01", "Primitivas", "método inverso de la derivación"),
            ("LIM-01", "Límites", "nada"),
        ],
        limite=2,
    )
    assert [c.codigo for c in r] == ["DER-02", "INT-01"]
    assert r[0].puntuacion > r[1].puntuacion > 0


@pytest.mark.unit
def test_rank_conceptos_empty_when_no_overlap() -> None:
    assert rank_conceptos("zzz", [("DER-02", "Reglas", "x")]) == []


@pytest.mark.unit
def test_estado_curricular_all_known_or_empty_is_success_empty() -> None:
    assert build_cambios_estado_curricular(["INT-02"], {"INT-02": 0.4}, {}).unwrap() == []
    assert build_cambios_estado_curricular([], {}, {}).unwrap() == []


@pytest.mark.unit
def test_builders_dedupe_conceptos_preserving_order() -> None:
    r = build_cambios_observacion(
        ["DER-03", "DER-04", "DER-03"],
        {"DER-03": 0.6, "DER-04": 0.7},
        {},
        Direccion.DIFICULTAD,
        Intensidad.LEVE,
    ).unwrap()
    assert [c.concepto_codigo for c in r] == ["DER-03", "DER-04"]
    r2 = build_cambios_estado_curricular(
        ["INT-01", "INT-01"], {"INT-01": None}, {"INT-01": 0.2}
    ).unwrap()
    assert [c.concepto_codigo for c in r2] == ["INT-01"]


def _a_aplicar(**kw: object) -> CambioAAplicar:
    base: dict[str, object] = {
        "cambio_id": "cd1",
        "concepto_codigo": "DER-02",
        "nivel_nuevo": 0.25,
        "nivel_previsto": 0.40,
        "direccion": Direccion.DIFICULTAD,
        "intensidad": Intensidad.FUERTE,
    }
    base.update(kw)
    return CambioAAplicar.model_validate(base)


def test_nivel_a_aplicar_keeps_value_when_level_unchanged() -> None:
    assert nivel_a_aplicar(_a_aplicar(), 0.40) == 0.25


def test_nivel_a_aplicar_recomputes_step_from_current_level() -> None:
    # Otra propuesta aprobada antes movió 0.40 → 0.25: el paso se aplica sobre 0.25.
    assert nivel_a_aplicar(_a_aplicar(nivel_nuevo=0.15), 0.25) == pytest.approx(0.0)
    assert nivel_a_aplicar(_a_aplicar(intensidad=Intensidad.MODERADA), 0.25) == pytest.approx(0.10)


def test_nivel_a_aplicar_estimate_based_change_rebases_on_new_level() -> None:
    cambio = _a_aplicar(nivel_previsto=None, nivel_nuevo=0.35, intensidad=Intensidad.MODERADA)
    assert nivel_a_aplicar(cambio, None) == 0.35
    assert nivel_a_aplicar(cambio, 0.35) == pytest.approx(0.20)


def test_nivel_a_aplicar_without_step_keeps_absolute_value() -> None:
    # Nivel editado por el tutor (o propuesta sin paso RV-07): se respeta tal cual.
    editado = _a_aplicar(direccion=None, intensidad=None, nivel_nuevo=0.7)
    assert nivel_a_aplicar(editado, 0.10) == 0.7
