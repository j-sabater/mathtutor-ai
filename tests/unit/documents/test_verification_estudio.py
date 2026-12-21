"""Verificación SymPy de optimización, estudio de función y errores típicos (spec 03 §A4).

Usa el ``Latex2SymPyTool`` real: SymPy es el oráculo. Las convenciones de LaTeX están
en el docstring de ``mathtutor.documents.verification``.
"""

from __future__ import annotations

import ast
import asyncio
import time
from pathlib import Path

import pytest

from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.models import (
    Afirmacion,
    EjercicioGenerado,
    ErrorTipico,
    PasoSolucion,
)
from mathtutor.documents.verification import (
    CheckResult,
    verificar_ejercicio,
    verificar_error_tipico,
)

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

#: Un solo proceso de SymPy para todo el módulo (arrancarlo cuesta).
_RUNNER = SymPyProcessRunner()
_TOOL = Latex2SymPyTool(timeout_seconds=10.0, runner=_RUNNER)


def _checks(checks: list[CheckResult], nombre: str) -> list[CheckResult]:
    return [c for c in checks if c.nombre == nombre]


def _optimizacion(
    planteamiento: list[str], objetivo: str, solucion: str, pasos: list[str] | None = None
) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="optimizacion",
        dificultad=4,
        enunciado="Dos números suman 20. Halla los que maximizan su producto.",
        objetivo_latex=objetivo,
        planteamiento_latex=planteamiento,
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex=p) for p in (pasos or [])],
        conceptos=["OPT-01"],
    )


def _estudio(
    f: str,
    afirmaciones: list[tuple[str, str]],
    pasos: list[str] | None = None,
    solucion: str = "",
) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="estudio_funcion",
        dificultad=4,
        enunciado=f"Estudia la función $f(x) = {f}$.",
        objetivo_latex=f,
        afirmaciones=[Afirmacion(tipo=t, latex=latex) for t, latex in afirmaciones],
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex=p) for p in (pasos or [])],
        conceptos=["DER-05"],
    )


# ── optimizacion ───────────────────────────────────────────────────────


async def test_optimizacion_extremo_correcto() -> None:
    ej = _optimizacion(
        [r"x(20-x)", r"0 < x < 20"],
        r"\max",
        r"(10, 100)",
        [r"20x - x^{2}", r"20 - 2x", "10", "-2", "100"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks
    assert len(_checks(v.checks, "paso")) == 5


async def test_optimizacion_sin_planteamiento_se_descarta() -> None:
    ej = _optimizacion([], r"\max", r"(10, 100)")

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    bien = _checks(v.checks, "bien_planteado")
    assert len(bien) == 1 and not bien[0].ok
    assert "planteamiento" in bien[0].detalle


async def test_optimizacion_solucion_erronea_falla() -> None:
    ej = _optimizacion([r"x(20-x)", r"[0, 20]"], r"\max", r"(10, 90)", ["21"])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    assert _checks(v.checks, "bien_planteado")[0].ok
    assert not _checks(v.checks, "solucion")[0].ok
    assert not _checks(v.checks, "paso")[0].ok


async def test_optimizacion_minimo_con_restricciones_en_desigualdades() -> None:
    # Caja de base cuadrada y volumen 32: superficie S(x) = x^2 + 128/x, x > 0.
    ej = _optimizacion(
        [r"x^{2} + \frac{128}{x}", r"x > 0"],
        r"\min",
        r"(4, 48)",
        [r"2x - \frac{128}{x^{2}}", "4", "48"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks


@pytest.mark.parametrize(
    ("planteamiento", "objetivo", "motivo"),
    [
        ([r"x^{2} - 2x", r"x > 0"], r"\max", "máximo"),  # crítico en 1, pero crece sin cota
        ([r"x(20-x)", r"0 < x < 20"], r"\text{mejor}", "objetivo"),
        ([r"x(20-x)", r"x + y = 20"], r"\max", "restricción"),
        ([r"x y", r"0 < x < 20"], r"\max", "una variable"),
        ([r"x(20-x)", r"10 < x < 5"], r"\max", "intervalo vacío"),  # cadena falsa
        ([r"x(20-x)", r"0 < x > 5"], r"\max", "restricción"),  # sentidos distintos
        ([r"x(20-x)", r"10 < 5 < x"], r"\max", "restricción"),
    ],
)
async def test_optimizacion_mal_planteada(
    planteamiento: list[str], objetivo: str, motivo: str
) -> None:
    ej = _optimizacion(planteamiento, objetivo, r"(10, 100)")

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    bien = _checks(v.checks, "bien_planteado")[0]
    assert not bien.ok and motivo in bien.detalle, bien.detalle


# ── estudio_funcion ────────────────────────────────────────────────────


async def test_estudio_asintota_vertical_correcta() -> None:
    ej = _estudio(
        r"\frac{1}{x-2}",
        [
            ("dominio", r"\mathbb{R} \setminus \{2\}"),
            ("asintota_vertical", "x = 2"),
            ("asintota_horizontal", "y = 0"),
        ],
        [r"\lim_{x \to 2^{+}} \frac{1}{x-2}", r"-\frac{1}{(x-2)^{2}}"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks
    assert len(_checks(v.checks, "solucion")) == 3


async def test_estudio_afirmacion_falsa_falla() -> None:
    ej = _estudio(r"\frac{1}{x-2}", [("asintota_vertical", "x = 3")])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    sol = _checks(v.checks, "solucion")
    assert len(sol) == 1 and not sol[0].ok
    assert "asintota_vertical" in sol[0].detalle


async def test_estudio_completo_verifica() -> None:
    ej = _estudio(
        r"x^{3} - 3x",
        [
            ("dominio", r"\mathbb{R}"),
            ("corte_eje_x", r"(-\sqrt{3}, 0)"),
            ("corte_eje_x", r"(0, 0)"),
            ("corte_eje_x", r"(\sqrt{3}, 0)"),
            ("corte_eje_y", r"(0, 0)"),
            ("crecimiento", r"(-\infty, -1) \cup (1, +\infty)"),
            ("decrecimiento", r"(-1, 1)"),
            ("maximo", r"(-1, 2)"),
            ("minimo", r"(1, -2)"),
            ("convexidad", r"(0, +\infty)"),
            ("concavidad", r"(-\infty, 0)"),
            ("punto_inflexion", r"(0, 0)"),
            ("asintota_vertical", r"\emptyset"),
        ],
        [r"3x^{2} - 3", "6x", "2", "-2"],
        solucion=r"3x^{2} - 3",
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, [c for c in v.checks if not c.ok]


@pytest.mark.parametrize(
    ("tipo", "latex"),
    [
        ("crecimiento", r"\mathbb{R}"),  # falso: decrece en (-1, 1)
        ("crecimiento", r"(1, +\infty)"),  # incompleto: falta (-\infty, -1)
        ("maximo", r"(-1, 3)"),  # ordenada mal
        ("punto_inflexion", r"\emptyset"),  # sí tiene en (0, 0)
        ("dominio", r"(0, +\infty)"),
    ],
)
async def test_estudio_afirmacion_falsa_o_incompleta(tipo: str, latex: str) -> None:
    ej = _estudio(r"x^{3} - 3x", [(tipo, latex)])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    assert not _checks(v.checks, "solucion")[0].ok


async def test_estudio_paso_falso_falla() -> None:
    ej = _estudio(r"x^{3} - 3x", [("maximo", r"(-1, 2)")], [r"3x^{2} + 3"])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    assert not _checks(v.checks, "paso")[0].ok


async def test_estudio_asintota_oblicua() -> None:
    ej = _estudio(
        r"\frac{x^{2}+1}{x-1}",
        [("asintota_oblicua", "y = x + 1"), ("asintota_horizontal", r"\emptyset")],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado, v.checks


async def test_estudio_funcion_periodica_no_se_puede_verificar() -> None:
    ej = _estudio(r"\sin(x)", [("dominio", r"\mathbb{R}")])

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert not v.verificado
    assert not _checks(v.checks, "bien_planteado")[0].ok


async def test_estudio_sin_afirmaciones_no_verifica() -> None:
    v = await verificar_ejercicio(_estudio(r"x^{2}", []), _TOOL, [])

    assert not v.verificado


# ── errores típicos ────────────────────────────────────────────────────


async def test_error_tipico_que_en_realidad_es_correcto_falla() -> None:
    e = ErrorTipico(
        patron_codigo="ERR-REGLA-CADENA",
        descripcion="Olvidar la derivada interior.",
        ejemplo_error_latex=r"\frac{d}{dx} \sin(x^{2}) = 2x \cos(x^{2})",
        correccion_latex=r"\frac{d}{dx} \sin(x^{2}) = 2x \cos(x^{2})",
    )

    checks = await verificar_error_tipico(e, _TOOL)

    assert not all(c.ok for c in checks)
    bien = _checks(checks, "bien_planteado")[0]
    assert not bien.ok and "incorrecto" in bien.detalle


@pytest.mark.parametrize(
    ("error", "correccion"),
    [
        (r"\frac{d}{dx} \sin(x^{2}) = \cos(x^{2})", r"\frac{d}{dx} \sin(x^{2}) = 2x\cos(x^{2})"),
        (r"(a+b)^{2} = a^{2} + b^{2}", r"(a+b)^{2} = a^{2} + 2ab + b^{2}"),
        (r"\lim_{x \to 0} \frac{\sin(x)}{x} = 0", r"\lim_{x \to 0} \frac{\sin(x)}{x} = 1"),
        (r"\int \frac{1}{x} dx = \ln(x) + C", r"\int \frac{1}{x} dx = \ln|x| + C"),
        (
            r"\int x \cos(x) dx = \frac{x^{2}}{2} \sin(x) + C",
            r"\int x \cos(x) dx = x\sin(x) + \cos(x) + C",
        ),
    ],
)
async def test_error_tipico_valido_verifica(error: str, correccion: str) -> None:
    e = ErrorTipico(
        patron_codigo="ERR-X",
        descripcion="Error típico.",
        ejemplo_error_latex=error,
        correccion_latex=correccion,
    )

    checks = await verificar_error_tipico(e, _TOOL)

    assert checks and all(c.ok for c in checks), checks


@pytest.mark.parametrize(
    ("error", "correccion", "motivo"),
    [
        # la corrección también está mal
        (r"\frac{d}{dx} x^{3} = x^{2}", r"\frac{d}{dx} x^{3} = 3x", "solucion"),
        # no tratan la misma expresión
        (r"\frac{d}{dx} x^{3} = x^{2}", r"\frac{d}{dx} x^{2} = 2x", "bien_planteado"),
        # sin "=": no hay nada que comprobar
        (r"\cos(x^{2})", r"2x\cos(x^{2})", "bien_planteado"),
    ],
)
async def test_error_tipico_mal_planteado_falla(error: str, correccion: str, motivo: str) -> None:
    e = ErrorTipico(
        patron_codigo="ERR-X",
        descripcion="Error típico.",
        ejemplo_error_latex=error,
        correccion_latex=correccion,
    )

    checks = await verificar_error_tipico(e, _TOOL)

    fallidos = [c for c in checks if not c.ok]
    assert fallidos and fallidos[0].nombre == motivo, checks


# ── Entradas adversarias: nada pesado en el bucle de eventos ───────────


@pytest.mark.parametrize(
    ("tipo", "latex"),
    [
        ("asintota_oblicua", "y = (x+1)^{3000}"),  # expandir: decenas de segundos
        ("crecimiento", r"(-\infty, \sin(10^{20}) - (1+\sqrt{2})^{900})"),
        # Potencias enteras sin evaluar: ``sympify`` las calcularía en este proceso.
        ("crecimiento", r"(0, 10^{10^{7}})"),
        ("asintota_vertical", r"x = 7^{7^{8}}"),
        ("maximo", r"(9^{9^{7}}, 1)"),
        # Factoriales: el valor, no el argumento, es lo que explota.
        ("crecimiento", r"(0, (10!)!)"),
        ("maximo", r"(((4!)!)!, 1)"),
        ("crecimiento", r"(0, 2^{500!})"),
        ("crecimiento", r"(0, (500!)^{10^{7}})"),
        ("asintota_vertical", "x = " + "7" * 5000),  # srepr no escribe >4300 cifras
        # Constantes simbólicas con exponente enorme: una consulta de signo (``is_*``,
        # ``Abs``, ``Interval``) evaluaría con miles de millones de bits (R12).
        ("asintota_vertical", r"x = \sqrt[3]{\sin(\pi^{10^{9}})}"),
        ("maximo", r"(\sqrt[3]{\sin(\pi^{10^{9}})}, 1)"),
        ("crecimiento", r"(\sqrt[3]{\sin(\pi^{10^{9}})}, 1)"),
        ("asintota_vertical", r"x = \sqrt[3]{\cos(e^{10^{9}})}"),
        ("maximo", r"(\sqrt[3]{\cos(e^{10^{9}})}, 1)"),
        ("crecimiento", r"(\sqrt[3]{\cos(e^{10^{9}})}, 1)"),
        # Por debajo del tope de exponentes: lo para el timeout del proceso de trabajo,
        # nunca una consulta en el proceso principal.
        ("asintota_vertical", r"x = \sqrt[3]{\sin(\pi^{10^{6}})}"),
        ("crecimiento", r"(\sqrt[3]{\cos(e^{10^{6}})}, 1)"),
    ],
)
async def test_afirmacion_adversaria_no_bloquea_el_bucle(tipo: str, latex: str) -> None:
    await _TOOL.runner.iniciar()  # el arranque en frío no cuenta
    hueco_max = 0.0

    async def latido() -> None:
        nonlocal hueco_max
        anterior = time.monotonic()
        while True:
            await asyncio.sleep(0.05)
            ahora = time.monotonic()
            hueco_max = max(hueco_max, ahora - anterior)
            anterior = ahora

    tarea = asyncio.create_task(latido())
    inicio = time.monotonic()
    ej = _estudio(r"\frac{x^{2}}{x-1}", [(tipo, latex)])
    try:
        v = await verificar_ejercicio(ej, _TOOL, [], timeout_s=2.0)
    finally:
        tarea.cancel()
    transcurrido = time.monotonic() - inicio

    assert not v.verificado
    assert not any("error interno" in c.detalle for c in v.checks), v.checks
    assert transcurrido < 12, transcurrido
    assert hueco_max < 1.0, hueco_max  # el bucle nunca se bloqueó


@pytest.mark.parametrize("modulo", ["oracle", "notation", "verification", "anticopy", "generation"])
async def test_proceso_principal_sin_sympy(modulo: str) -> None:
    # R12: estos módulos corren en el bucle de eventos y no tocan SymPy; todo lo que
    # pregunta algo a una expresión del LLM va al proceso de trabajo (``sympy_ops``).
    ruta = Path(__file__).parents[3] / "src" / "mathtutor" / "documents" / f"{modulo}.py"
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    importados = {
        n.name.split(".")[0]
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Import)
        for n in nodo.names
    } | {
        (nodo.module or "").split(".")[0]
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.ImportFrom)
    }
    assert "sympy" not in importados
