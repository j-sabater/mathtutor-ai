"""Verificación SymPy de ejercicios de cálculo (spec 03 §A4, filas de cálculo).

SymPy es el oráculo: estos tests usan el ``Latex2SymPyTool`` real. Solo los tests de
timeout y de error interno usan herramientas que se cuelgan o devuelven basura.
"""

from __future__ import annotations

import asyncio
import time

import pytest
import sympy as sp
from returns.result import Result, Success

from mathtutor.agent.tools.protocols import (
    LimitRequest,
    ParseLatexRequest,
    ParseLatexResponse,
    SymPyError,
)
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion, TipoEjercicioDoc
from mathtutor.documents.verification import (
    CheckResult,
    _es_numero_finito,
    verificar_ejercicio,
)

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


#: Un solo proceso de SymPy para todo el módulo (arrancarlo cuesta).
_RUNNER = SymPyProcessRunner()
_TOOL = Latex2SymPyTool(timeout_seconds=10.0, runner=_RUNNER)


def _tool() -> Latex2SymPyTool:
    return _TOOL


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


async def test_optimizacion_con_objetivo_de_calculo_no_verifica() -> None:
    # Optimización tiene su propia convención (test_verification_estudio.py).
    ej = _ej("optimizacion", "x^2", "0")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert "\\max o \\min" in v.checks[0].detalle


class _LimiteColgado(Latex2SymPyTool):
    """Herramienta real salvo ``limit``, que no termina nunca."""

    async def limit(self, req: LimitRequest) -> Result[ParseLatexResponse, SymPyError]:
        await asyncio.sleep(60)
        raise AssertionError("no debería llegar aquí")


async def test_timeout_sympy_descarta_sin_colgar() -> None:
    ej = _ej("calculo_limite", r"\lim_{x \to 2} \frac{x^2-4}{x-2}", "4", ["4"])

    inicio = time.monotonic()
    v = await verificar_ejercicio(ej, _LimiteColgado(runner=_RUNNER), [], timeout_s=1.0)

    assert time.monotonic() - inicio < 5
    assert not v.verificado
    fallidos = [c for c in v.checks if not c.ok]
    assert fallidos
    assert "timeout" in fallidos[0].detalle


class _LimiteBloqueante(Latex2SymPyTool):
    """Herramienta real salvo ``limit``, que bloquea la CPU (síncrono) en el proceso."""

    async def limit(self, req: LimitRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("LIMIT_ERROR", time.sleep, 30)


async def test_timeout_con_bloqueo_sincrono_no_congela_el_bucle() -> None:
    runner = SymPyProcessRunner()
    tool = _LimiteBloqueante(timeout_seconds=0.5, runner=runner)
    await runner.iniciar()  # el arranque no cuenta para el timeout
    latidos = 0

    async def latir() -> None:
        nonlocal latidos
        while True:
            await asyncio.sleep(0.05)
            latidos += 1

    latido = asyncio.create_task(latir())
    ej = _ej("calculo_limite", r"\lim_{x \to 2} \frac{x^2-4}{x-2}", "4", ["4"])
    inicio = time.monotonic()
    try:
        v = await verificar_ejercicio(ej, tool, [], timeout_s=0.5)
        assert time.monotonic() - inicio < 5
        assert latidos >= 3
        assert not v.verificado
        assert "timeout" in v.checks[0].detalle
        # El proceso colgado se reemplaza: la herramienta sigue sirviendo.
        sano = Latex2SymPyTool(timeout_seconds=10.0, runner=runner)
        derivada = _ej("derivar_funcion", r"\sin(x^2)", r"2x\cos(x^2)")
        assert (await verificar_ejercicio(derivada, sano, [])).verificado
    finally:
        latido.cancel()
        runner.close()


# ── La solución debe ser un resultado, no el enunciado (CRITICAL 1) ───


@pytest.mark.parametrize(
    ("tipo", "objetivo", "solucion"),
    [
        ("calcular_integral", r"\int x e^{x} dx", r"\int x e^{x} dx"),
        ("derivar_funcion", r"\sin(x^2)", r"\frac{d}{dx}\sin(x^2)"),
        (
            "calculo_limite",
            r"\lim_{x \to 2} \frac{x^2-4}{x-2}",
            r"\lim_{x \to 2} \frac{x^2-4}{x-2}",
        ),
        ("integral_definida", r"\int_{0}^{2} (x^2+1) dx", r"\int_{0}^{2} (x^2+1) dx"),
    ],
)
async def test_solucion_sin_resolver_falla(
    tipo: TipoEjercicioDoc, objetivo: str, solucion: str
) -> None:
    v = await verificar_ejercicio(_ej(tipo, objetivo, solucion), _tool(), [])

    assert not v.verificado
    sol = _checks(v.checks, "solucion")[0]
    assert not sol.ok
    assert "sin resolver" in sol.detalle


# ── Variable real y raíces impares ─────────────────────────────────────


async def test_primitiva_de_uno_entre_x_con_valor_absoluto() -> None:
    ej = _ej("calcular_integral", r"\int \frac{1}{x} dx", r"\ln|x| + C", [r"\ln|x| + C"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_integral_definida_raiz_cubica_real() -> None:
    ej = _ej("integral_definida", r"\int_{-1}^{1} \sqrt[3]{x} dx", "0")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_valor_complejo_no_es_numero_finito() -> None:
    assert not _es_numero_finito(sp.I)
    assert not _es_numero_finito(1 + 2 * sp.I)
    assert _es_numero_finito(sp.Rational(14, 3))


# ── Nunca lanza ────────────────────────────────────────────────────────


class _ParseCorrupto(Latex2SymPyTool):
    """Devuelve un ``srepr`` que ``sympify`` no puede leer."""

    async def parse_latex(self, req: ParseLatexRequest) -> Result[ParseLatexResponse, SymPyError]:
        return Success(
            ParseLatexResponse(expr_repr="?", expr_serialized="Symbol(", free_symbols=[])
        )


async def test_excepcion_interna_es_check_fallido() -> None:
    ej = _ej("derivar_funcion", r"\sin(x^2)", r"2x\cos(x^2)")

    v = await verificar_ejercicio(ej, _ParseCorrupto(runner=_RUNNER), [])

    assert not v.verificado
    assert v.checks[0].nombre == "bien_planteado"
    assert "error interno" in v.checks[0].detalle


# ── Primitivas con saltos (su derivada coincide a cada lado del salto) ─


@pytest.mark.parametrize(
    ("objetivo", "solucion"),
    [
        (r"\int 2x dx", r"x^2 + \frac{|x|}{x}"),
        (r"\int \cos(x) dx", r"\sin(x) + \frac{|x|}{x} + C"),
    ],
)
async def test_primitiva_con_salto_no_verifica(objetivo: str, solucion: str) -> None:
    v = await verificar_ejercicio(_ej("calcular_integral", objetivo, solucion), _tool(), [])

    assert not v.verificado
    sol = _checks(v.checks, "solucion")[0]
    assert not sol.ok
    assert "saltos" in sol.detalle


async def test_integral_definida_paso_primitiva_con_salto_falla() -> None:
    ej = _ej("integral_definida", r"\int_{-1}^{2} 2x dx", "3", [r"x^2 + \frac{|x|}{x}", "3"])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    fallidos = [c for c in _checks(v.checks, "paso") if not c.ok]
    assert [c.paso_indice for c in fallidos] == [0]


# ── Continuidad de la primitiva siempre, y \ln|u| (fix round 3) ───────


@pytest.mark.parametrize(
    ("objetivo", "solucion"),
    [
        (r"\int \frac{1}{1+x^2} dx", r"-\arctan\left(\frac{1}{x}\right) + C"),
        (r"\int 2x dx", r"x^2 + \frac{x^2-1}{x-1} - x"),
    ],
)
async def test_primitiva_discontinua_sin_valor_absoluto_no_verifica(
    objetivo: str, solucion: str
) -> None:
    v = await verificar_ejercicio(_ej("calcular_integral", objetivo, solucion), _tool(), [])

    assert not v.verificado
    sol = _checks(v.checks, "solucion")[0]
    assert not sol.ok
    assert "saltos o huecos" in sol.detalle


async def test_integral_definida_paso_arctan_de_inverso_falla() -> None:
    ej = _ej(
        "integral_definida",
        r"\int_{-1}^{1} \frac{1}{1+x^2} dx",
        r"\frac{\pi}{2}",
        [r"-\arctan\left(\frac{1}{x}\right)"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert _checks(v.checks, "solucion")[0].ok
    fallidos = [c for c in _checks(v.checks, "paso") if not c.ok]
    assert [c.paso_indice for c in fallidos] == [0]


@pytest.mark.parametrize(
    ("objetivo", "solucion"),
    [
        (r"\int \frac{1}{x-1} dx", r"\ln|x-1| + C"),
        (r"\int \frac{2x}{x^2-1} dx", r"\ln|x^2-1| + C"),
        (r"\int \frac{1}{x^2-4} dx", r"\frac{1}{4}\ln\left|\frac{x-2}{x+2}\right| + C"),
        (r"\int \tan(x) dx", r"-\ln|\cos(x)| + C"),
    ],
)
async def test_primitivas_con_logaritmo_de_valor_absoluto_verifican(
    objetivo: str, solucion: str
) -> None:
    ej = _ej("calcular_integral", objetivo, solucion, [solucion])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_integral_definida_tangente_con_paso_logaritmico() -> None:
    ej = _ej(
        "integral_definida",
        r"\int_{0}^{\frac{\pi}{3}} \tan(x) dx",
        r"\ln(2)",
        [r"-\ln|\cos(x)|", r"-\ln\left(\frac{1}{2}\right)", r"\ln(2)"],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


# ── \ln u sin valor absoluto con u periódica y no negativa (fix round 4) ──


@pytest.mark.parametrize(
    ("objetivo", "solucion"),
    [
        (r"\int \frac{\sin(x)}{1+\cos(x)} dx", r"-\ln(1+\cos(x)) + C"),
        (r"\int -\frac{\cos(x)}{1-\sin(x)} dx", r"\ln(1-\sin(x)) + C"),
        (r"\int \frac{\cos(x)}{2+\sin(x)} dx", r"\ln(2+\sin(x)) + C"),
    ],
)
async def test_primitivas_logaritmo_de_periodica_no_negativa_verifican(
    objetivo: str, solucion: str
) -> None:
    ej = _ej("calcular_integral", objetivo, solucion, [solucion])

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


@pytest.mark.parametrize(
    ("a", "b", "valor"),
    [
        (r"-\frac{\pi}{2}", "0", r"-\ln(2)"),
        (r"-\frac{\pi}{2}", r"\frac{\pi}{2}", "0"),
        ("7", "8", r"\ln(1+\cos(7)) - \ln(1+\cos(8))"),
    ],
)
async def test_integral_definida_paso_logaritmo_de_periodica_verifica(
    a: str, b: str, valor: str
) -> None:
    ej = _ej(
        "integral_definida",
        rf"\int_{{{a}}}^{{{b}}} \frac{{\sin(x)}}{{1+\cos(x)}} dx",
        valor,
        [r"-\ln(1+\cos(x))", valor],
    )

    v = await verificar_ejercicio(ej, _tool(), [])

    assert v.verificado, v.checks


async def test_logaritmo_de_periodica_que_cambia_de_signo_no_verifica() -> None:
    ej = _ej("calcular_integral", r"\int \frac{\cos(x)}{\sin(x)} dx", r"\ln(\sin(x)) + C")

    v = await verificar_ejercicio(ej, _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "solucion")[0].ok


# ── \ln dentro de composiciones: sus ceros importan (fix round 5) ──────


@pytest.mark.parametrize(
    ("objetivo", "solucion"),
    [
        (
            r"\int 2x dx",
            r"x^2 + \arctan\left(\frac{1}{\ln(x^2+\frac{1}{2})}\right)"
            r" + \arctan\left(\ln(x^2+\frac{1}{2})\right) + C",
        ),
        (
            r"\int \frac{1}{x} dx",
            r"\ln|x| + \arctan\left(\frac{1}{\ln|x|}\right) + \arctan\left(\ln|x|\right) + C",
        ),
    ],
)
async def test_logaritmo_dentro_de_composicion_con_salto_no_verifica(
    objetivo: str, solucion: str
) -> None:
    v = await verificar_ejercicio(_ej("calcular_integral", objetivo, solucion), _tool(), [])

    assert not v.verificado
    assert not _checks(v.checks, "solucion")[0].ok
