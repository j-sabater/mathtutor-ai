"""Verificación SymPy de ejercicios de cálculo (spec 03 §A4, filas de cálculo).

SymPy es el oráculo: estos tests usan el ``Latex2SymPyTool`` real. Solo el test de
timeout usa una herramienta falsa que se cuelga.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from returns.result import Result

from mathtutor.agent.tools.protocols import LimitRequest, ParseLatexResponse, SymPyError
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion, TipoEjercicioDoc
from mathtutor.documents.verification import CheckResult, verificar_ejercicio

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def _ej(
    tipo: TipoEjercicioDoc,
    objetivo: str,
    solucion: str,
    pasos: list[str] | None = None,
) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo=tipo,
        dificultad=3,
        enunciado="Calcula.",
        objetivo_latex=objetivo,
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex=p) for p in (pasos or [])],
        conceptos=["X-01"],
    )


def _checks(checks: list[CheckResult], nombre: str) -> list[CheckResult]:
    return [c for c in checks if c.nombre == nombre]


def _tool() -> Latex2SymPyTool:
    return Latex2SymPyTool(timeout_seconds=10.0)


# ── calculo_limite ─────────────────────────────────────────────────────


async def test_limite_correcto_verifica() -> None:
    ej = _ej(
        "calculo_limite",
        r"\lim_{x \to 2} \frac{x^2-4}{x-2}",
        "4",
        [r"\lim_{x \to 2} \frac{(x-2)(x+2)}{x-2}", r"\lim_{x \to 2} (x+2)", "4"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks
    assert all(c.ok for c in v.checks)
    assert len(_checks(v.checks, "paso")) == 3


async def test_limite_solucion_erronea_falla_solucion() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 0} \frac{\sin(x)}{x}", "0", ["0"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert _checks(v.checks, "bien_planteado")[0].ok
    assert not _checks(v.checks, "solucion")[0].ok


async def test_paso_de_limite_incoherente_marca_paso_indice() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 2} \frac{x^2-4}{x-2}", "4", ["x+2", "5"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert _checks(v.checks, "solucion")[0].ok
    fallidos = [c for c in _checks(v.checks, "paso") if not c.ok]
    assert [c.paso_indice for c in fallidos] == [1]


async def test_limite_infinito_correcto_verifica() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 0^{+}} \frac{1}{x}", r"\infty", [r"\infty"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_limite_bilateral_inexistente_no_bien_planteado() -> None:
    # latex2sympy2 lee \lim_{x \to 0} como límite por la derecha: sin signo es bilateral.
    ej = _ej("calculo_limite", r"\lim_{x \to 0} \frac{1}{x}", r"\infty")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "bien_planteado")[0].ok


async def test_limite_sustituible_no_bien_planteado() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 2} (x^2+1)", "5")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert "sustitución" in _checks(v.checks, "bien_planteado")[0].detalle


# ── derivar_funcion ────────────────────────────────────────────────────


async def test_derivada_cadena_correcta() -> None:
    ej = _ej("derivar_funcion", r"\sin(x^2)", r"2x\cos(x^2)", [r"\cos(x^2)\cdot 2x"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_derivada_erronea_falla_solucion_y_paso() -> None:
    ej = _ej("derivar_funcion", r"\sin(x^2)", r"\cos(x^2)", [r"\cos(x^2)"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "solucion")[0].ok
    assert not _checks(v.checks, "paso")[0].ok


async def test_derivada_con_valor_absoluto_no_bien_planteada() -> None:
    ej = _ej("derivar_funcion", r"|x|", r"\frac{x}{|x|}")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "bien_planteado")[0].ok


# ── calcular_integral ──────────────────────────────────────────────────


async def test_integral_por_partes_verifica() -> None:
    ej = _ej(
        "calcular_integral",
        r"\int x e^{x} dx",
        r"x e^{x} - e^{x} + C",
        [r"x e^{x} - \int e^{x} dx", r"x e^{x} - e^{x} + C"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_integral_no_elemental_no_bien_planteado() -> None:
    ej = _ej("calcular_integral", r"\int e^{-x^2} dx", r"\frac{\sqrt{\pi}}{2} erf(x) + C")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    bien = _checks(v.checks, "bien_planteado")[0]
    assert not bien.ok
    assert "erf" in bien.detalle


async def test_integral_primitiva_erronea_falla_solucion() -> None:
    ej = _ej("calcular_integral", r"\int 3x^2 dx", r"x^3 + x + C")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "solucion")[0].ok


# ── integral_definida ──────────────────────────────────────────────────


async def test_integral_definida_barrow() -> None:
    ej = _ej(
        "integral_definida",
        r"\int_{0}^{2} (x^2+1) dx",
        r"\frac{14}{3}",
        [r"\frac{x^3}{3} + x", r"\frac{8}{3} + 2", r"\frac{14}{3}"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_integral_definida_barrow_mal_evaluado_marca_paso() -> None:
    ej = _ej(
        "integral_definida",
        r"\int_{0}^{2} (x^2+1) dx",
        r"\frac{14}{3}",
        [r"\frac{x^3}{3} + x", r"\frac{8}{3} + 1"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    fallidos = [c for c in _checks(v.checks, "paso") if not c.ok]
    assert [c.paso_indice for c in fallidos] == [1]


async def test_integral_definida_discontinua_no_bien_planteada() -> None:
    ej = _ej("integral_definida", r"\int_{-1}^{1} \frac{1}{x^3} dx", "0")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "bien_planteado")[0].ok


# ── Robustez ───────────────────────────────────────────────────────────


async def test_objetivo_no_parseable_no_bien_planteado() -> None:
    ej = _ej("derivar_funcion", r"\frac{x", "1")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "bien_planteado")[0].ok


async def test_tipo_no_soportado_todavia() -> None:
    ej = _ej("optimizacion", "x^2", "0")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert "tipo no soportado todavía" in v.checks[0].detalle


class _LimiteColgado(Latex2SymPyTool):
    """Herramienta real salvo ``limit``, que no termina nunca."""

    async def limit(self, req: LimitRequest) -> Result[ParseLatexResponse, SymPyError]:
        await asyncio.sleep(60)
        raise AssertionError("no debería llegar aquí")


async def test_timeout_sympy_descarta_sin_colgar() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 2} \frac{x^2-4}{x-2}", "4", ["4"])

    inicio = time.monotonic()
    v = await verificar_ejercicio(ej, _LimiteColgado(), [], timeout_s=0.1)

    assert time.monotonic() - inicio < 5
    assert not v.verificado
    fallidos = [c for c in v.checks if not c.ok]
    assert fallidos
    assert "timeout" in fallidos[0].detalle
