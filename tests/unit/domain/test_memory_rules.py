"""Tests de RV-07/08/10 y eventos v2 (spec 01 §5, §7)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from returns.result import Success

from mathtutor.domain.events import (
    PropuestaAprobada,
    PropuestaCreada,
    PropuestaDescartada,
    PropuestaRevertida,
)
from mathtutor.domain.memory import (
    ALUMNA_ID,
    Direccion,
    EstadoPropuesta,
    Intensidad,
    PatronNuevo,
)
from mathtutor.domain.rules import (
    apply_mastery_step,
    validate_estimacion_inicial,
    validate_proposal_transition,
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("d", "i", "expected"),
    [
        ("dificultad", "leve", 0.55),
        ("dificultad", "moderada", 0.45),
        ("dificultad", "fuerte", 0.35),
        ("progreso", "leve", 0.65),
        ("progreso", "moderada", 0.75),
        ("progreso", "fuerte", 0.85),
    ],
)
def test_apply_mastery_step(d: str, i: str, expected: float) -> None:
    assert apply_mastery_step(0.6, Direccion(d), Intensidad(i)) == pytest.approx(expected)


@pytest.mark.unit
def test_apply_mastery_step_clamps_and_neutral() -> None:
    assert apply_mastery_step(0.1, Direccion.DIFICULTAD, Intensidad.FUERTE) == 0.0
    assert apply_mastery_step(0.9, Direccion.PROGRESO, Intensidad.FUERTE) == 1.0
    assert apply_mastery_step(0.4, Direccion.NEUTRA, None) == 0.4
    assert apply_mastery_step(0.4, Direccion.PROGRESO, None) == 0.4


@pytest.mark.unit
@pytest.mark.parametrize(
    ("a", "b", "ok"),
    [
        ("pendiente", "aprobada", True),
        ("pendiente", "descartada", True),
        ("aprobada", "revertida", True),
        ("aprobada", "pendiente", False),
        ("descartada", "aprobada", False),
        ("revertida", "aprobada", False),
        ("pendiente", "revertida", False),
        ("aprobada", "aprobada", False),
    ],
)
def test_validate_proposal_transition(a: str, b: str, ok: bool) -> None:
    r = validate_proposal_transition(EstadoPropuesta(a), EstadoPropuesta(b))
    assert isinstance(r, Success) is ok
    if not ok:
        assert r.failure().code == "INVALID_TRANSITION"


@pytest.mark.unit
def test_validate_estimacion_inicial() -> None:
    assert validate_estimacion_inicial(0.0).unwrap() is None
    assert validate_estimacion_inicial(1.0).unwrap() is None
    assert validate_estimacion_inicial(1.2).failure().code == "BOUND_VIOLATION"
    assert validate_estimacion_inicial(-0.1).failure().code == "BOUND_VIOLATION"


@pytest.mark.unit
def test_alumna_id_constant() -> None:
    assert ALUMNA_ID == "alumna_principal"


@pytest.mark.unit
def test_patron_nuevo_validates_codigo_and_severidad() -> None:
    ok = PatronNuevo(
        codigo="ERR-DER-CADENA",
        nombre="n",
        descripcion="d",
        concepto_codigo="DER-03",
        severidad=2,
    )
    assert ok.ejemplo_latex == ""
    with pytest.raises(ValidationError):
        PatronNuevo(
            codigo="err-x", nombre="n", descripcion="d", concepto_codigo="DER-03", severidad=2
        )
    with pytest.raises(ValidationError):
        PatronNuevo(
            codigo="ERR-DER-CADENA",
            nombre="n",
            descripcion="d",
            concepto_codigo="DER-03",
            severidad=4,
        )


@pytest.mark.unit
def test_v2_events_payloads() -> None:
    c = PropuestaCreada(
        trace_id="t",
        payload={
            "propuesta_id": "p",
            "conversacion_id": "c",
            "tipo": "observacion",
            "cambios": [],
            "patrones": [],
        },
    )
    assert c.event_type == "PropuestaCreada"
    a = PropuestaAprobada(
        trace_id="t",
        payload={"propuesta_id": "p", "observacion_id": "o", "cambios": [], "editada": False},
    )
    assert a.event_type == "PropuestaAprobada"
    assert PropuestaDescartada(trace_id="t", payload={"propuesta_id": "p"}).event_type == (
        "PropuestaDescartada"
    )
    assert (
        PropuestaRevertida(
            trace_id="t", payload={"propuesta_id": "p", "cambios_inversos": []}
        ).event_type
        == "PropuestaRevertida"
    )
