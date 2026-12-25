"""Verificación SymPy de áreas de recintos y volúmenes de revolución (spec 03 §A4, R36).

Usa el ``Latex2SymPyTool`` real: SymPy es el oráculo. El convenio de los campos está en el
docstring de ``mathtutor.documents.verification``.
"""

from __future__ import annotations

import pytest

from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion
from mathtutor.documents.verification import CheckResult, verificar_ejercicio

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

_RUNNER = SymPyProcessRunner()
_TOOL = Latex2SymPyTool(timeout_seconds=10.0, runner=_RUNNER)


def _checks(checks: list[CheckResult], nombre: str) -> list[CheckResult]:
    return [c for c in checks if c.nombre == nombre]


def _bien_planteado(checks: list[CheckResult]) -> CheckResult:
    (c,) = _checks(checks, "bien_planteado")
    return c


def _area(
    planteamiento: list[str],
    solucion: str,
    pasos: list[str] | None = None,
    objetivo: str = "A",
) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="area_recinto",
        dificultad=3,
        enunciado="Calcula el área del recinto limitado por las dos curvas.",
        objetivo_latex=objetivo,
        planteamiento_latex=planteamiento,
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex=p) for p in (pasos or [])],
        conceptos=["INT-04"],
    )


def _volumen(
    planteamiento: list[str], solucion: str, pasos: list[str] | None = None
) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="volumen_revolucion",
        dificultad=4,
        enunciado="Calcula el volumen al girar el recinto alrededor del eje X.",
        objetivo_latex="V",
        planteamiento_latex=planteamiento,
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex=p) for p in (pasos or [])],
        conceptos=["INT-04"],
    )


# ── area_recinto ──────────────────────────────────────────────────────


async def test_area_entre_dos_curvas_con_pasos() -> None:
    ej = _area(
        ["x", "x^{2}"],
        r"\frac{1}{6}",
        [
            "x - x^{2}",
            r"\frac{x^{2}}{2} - \frac{x^{3}}{3}",
            "0",
            "1",
            r"\int_{0}^{1} (x - x^{2})\,dx",
            r"\frac{1}{6}",
        ],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks
    assert len(_checks(v.checks, "paso")) == 6


async def test_area_solucion_erronea_falla() -> None:
    v = await verificar_ejercicio(_area(["x", "x^{2}"], r"\frac{1}{3}"), _TOOL, [])

    assert not v.verificado
    (sol,) = _checks(v.checks, "solucion")
    assert not sol.ok


async def test_area_con_eje_y_rectas_suma_los_trozos_en_valor_absoluto() -> None:
    # ∫_0^2 (x²−1) dx = 2/3, pero el área es 2/3 + 4/3 = 2: la curva cruza el eje en x = 1.
    ej = _area(
        ["x^{2} - 1", "0", "[0, 2]"],
        "2",
        [r"\frac{x^{3}}{3} - x", r"-\frac{2}{3}", r"\frac{2}{3}", r"\frac{4}{3}", "1"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks


async def test_area_con_la_integral_sin_valor_absoluto_falla() -> None:
    v = await verificar_ejercicio(_area(["x^{2} - 1", "0", "[0, 2]"], r"\frac{2}{3}"), _TOOL, [])

    assert not v.verificado


async def test_area_curvas_que_no_encierran_recinto_se_descarta() -> None:
    v = await verificar_ejercicio(_area(["x", "2x + 1"], "1"), _TOOL, [])

    bien = _bien_planteado(v.checks)
    assert not bien.ok
    assert "dos puntos" in bien.detalle


async def test_area_objetivo_distinto_de_a_se_descarta() -> None:
    v = await verificar_ejercicio(_area(["x", "x^{2}"], r"\frac{1}{6}", objetivo="x"), _TOOL, [])

    bien = _bien_planteado(v.checks)
    assert not bien.ok
    assert "A" in bien.detalle


async def test_area_sin_planteamiento_se_descarta() -> None:
    v = await verificar_ejercicio(_area([], r"\frac{1}{6}"), _TOOL, [])

    assert not _bien_planteado(v.checks).ok


async def test_area_paso_ajeno_falla() -> None:
    v = await verificar_ejercicio(_area(["x", "x^{2}"], r"\frac{1}{6}", ["x^{3}", "7"]), _TOOL, [])

    pasos = _checks(v.checks, "paso")
    assert [p.ok for p in pasos] == [False, False]
    assert not v.verificado


async def test_area_funcion_discontinua_en_el_intervalo_se_descarta() -> None:
    v = await verificar_ejercicio(_area([r"\frac{1}{x}", "0", "[-1, 1]"], "1"), _TOOL, [])

    assert not _bien_planteado(v.checks).ok


# ── volumen_revolucion ────────────────────────────────────────────────


async def test_volumen_de_una_funcion_y_el_eje() -> None:
    ej = _volumen(
        [r"\sqrt{x}", "0", "[0, 4]"],
        r"8\pi",
        [r"\pi x", r"\frac{\pi x^{2}}{2}", r"\pi \int_{0}^{4} x\,dx", "8", r"8\pi"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks


async def test_volumen_entre_dos_curvas_arandela() -> None:
    # V = π ∫_0^1 (x² − x⁴) dx = 2π/15.
    ej = _volumen(["x", "x^{2}"], r"\frac{2\pi}{15}", ["x^{2} - x^{4}"])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks


async def test_volumen_sin_pi_falla() -> None:
    v = await verificar_ejercicio(_volumen([r"\sqrt{x}", "0", "[0, 4]"], "8"), _TOOL, [])

    assert not v.verificado


async def test_volumen_recinto_que_cruza_el_eje_se_descarta() -> None:
    v = await verificar_ejercicio(_volumen(["x", "x - 1", "[0, 2]"], "1"), _TOOL, [])

    bien = _bien_planteado(v.checks)
    assert not bien.ok
    assert "eje" in bien.detalle


async def test_area_entre_rectas_paralelas_con_intervalo() -> None:
    v = await verificar_ejercicio(_area(["x", "x - 1", "[0, 2]"], "2", ["1"]), _TOOL, [])

    assert v.verificado, v.checks
