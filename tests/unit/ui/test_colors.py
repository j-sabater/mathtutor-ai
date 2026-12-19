"""Escala de dominio gris → ámbar → teal interpolada en OKLCH (spec 05 §7.1)."""

from __future__ import annotations

import pytest

from mathtutor.ui.colors import (
    MASTERY_HIGH,
    MASTERY_LOW,
    MASTERY_NONE,
    mastery_color,
    mastery_stops,
)

pytestmark = pytest.mark.unit


def test_extremos_y_sin_datos() -> None:
    assert mastery_color(None) == MASTERY_NONE
    assert mastery_color(0.0) == MASTERY_LOW.lower()
    assert mastery_color(1.0) == MASTERY_HIGH.lower()


def test_valores_fuera_de_rango_se_acotan() -> None:
    assert mastery_color(-0.3) == mastery_color(0.0)
    assert mastery_color(1.7) == mastery_color(1.0)


def test_punto_medio_no_es_gris_turbio() -> None:
    # Interpolar en OKLCH conserva croma: el medio no debe ser casi gris (r≈g≈b).
    medio = mastery_color(0.5)
    r, g, b = (int(medio[i : i + 2], 16) for i in (1, 3, 5))
    assert max(r, g, b) - min(r, g, b) > 40


def test_paradas_para_el_cliente() -> None:
    stops = mastery_stops(10)
    assert len(stops) == 11
    assert stops[0] == mastery_color(0.0) and stops[-1] == mastery_color(1.0)
    assert all(s.startswith("#") and len(s) == 7 for s in stops)
