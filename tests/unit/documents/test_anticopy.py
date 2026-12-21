"""Anti-copia de ejercicios generados frente a sus referencias (spec 03 §A9)."""

from __future__ import annotations

import pytest

from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.anticopy import es_copia, similitud_enunciado
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion
from mathtutor.documents.verification import verificar_ejercicio
from mathtutor.domain.entities import Ejercicio, FuenteEjercicio, TipoEjercicio
from mathtutor.domain.value_objects import LatexString

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

_RUNNER = SymPyProcessRunner()
_TOOL = Latex2SymPyTool(timeout_seconds=10.0, runner=_RUNNER)


def _generado(objetivo: str, enunciado: str = "Deriva la función dada.") -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=2,
        enunciado=enunciado,
        objetivo_latex=objetivo,
        solucion_latex="0",
        pasos=[],
        conceptos=["DER-01"],
    )


def _referencia(
    enunciado_latex: str, texto: str = "Calcula la derivada de la función indicada."
) -> Ejercicio:
    return Ejercicio(
        id="REF-1",
        enunciado_latex=LatexString(enunciado_latex),
        enunciado_texto=texto,
        tipo=TipoEjercicio.DERIVAR_FUNCION,
        dificultad=2,
        tiempo_estimado=5,
        fuente=FuenteEjercicio.BANCO_EJERCICIOS,
    )


async def test_copia_equivalente_simbolica() -> None:
    c = await es_copia(_generado(r"x(x+3)"), _referencia(r"x^{2} + 3x"), _TOOL)

    assert c.nombre == "anticopia"
    assert not c.ok
    assert "equivalente" in c.detalle and "REF-1" in c.detalle


async def test_copia_solo_cambian_constantes() -> None:
    c = await es_copia(_generado(r"x^{2} + 5x"), _referencia(r"x^{2} + 3x"), _TOOL)

    assert not c.ok
    assert "constantes" in c.detalle


async def test_copia_limite_con_otras_constantes() -> None:
    gen = _generado(r"\lim_{x \to 3} \frac{x^{2}-9}{x-3}")
    c = await es_copia(gen, _referencia(r"\lim_{x \to 2} \frac{x^{2}-4}{x-2}"), _TOOL)

    assert not c.ok


async def test_copia_enunciado_parecido_08() -> None:
    texto = "Un granjero quiere vallar un terreno rectangular junto a un río con 100 metros"
    gen = _generado(r"\sin(x) e^{x}", enunciado=texto.replace("100", "$200$"))
    ref = _referencia(r"\ln(x) + x^{3}", texto=texto)

    c = await es_copia(gen, ref, _TOOL)

    assert not c.ok
    assert "enunciado" in c.detalle


async def test_similitud_umbral() -> None:
    # Normalización: minúsculas, sin LaTeX, sin números, espacios colapsados.
    assert similitud_enunciado("Calcula $\\int_0^1 x^2 dx$", "calcula  x  dx") == 1.0
    assert similitud_enunciado("abcdefghij", "abcdefghij") == 1.0
    assert similitud_enunciado("aaaaaaaaaa", "bbbbbbbbbb") == 0.0


async def test_no_copia_distinto() -> None:
    gen = _generado(r"e^{2x} \cos(x)", enunciado="Halla f'(x) para la función exponencial.")
    ref = _referencia(r"x^{2} + 3x", texto="Calcula la derivada del polinomio.")

    c = await es_copia(gen, ref, _TOOL)

    assert c.ok, c.detalle


async def test_referencia_no_interpretable_omite_regla_1() -> None:
    # ``enunciado_latex`` que no es una expresión (un conjunto): se omite la regla 1.
    gen = _generado(r"e^{2x} \cos(x)", enunciado="Halla f'(x) para la función exponencial.")
    ref = _referencia(r"\{1, 2\}", texto="Calcula la derivada del polinomio.")

    c = await es_copia(gen, ref, _TOOL)

    assert c.ok, c.detalle


async def test_sin_referencias_anticopia_ok() -> None:
    ej = EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=2,
        enunciado="Deriva.",
        objetivo_latex=r"x^{2}",
        solucion_latex="2x",
        pasos=[PasoSolucion(latex="2x")],
        conceptos=["DER-01"],
    )

    v = await verificar_ejercicio(ej, _TOOL, [])

    assert v.verificado
    anticopia = [c for c in v.checks if c.nombre == "anticopia"]
    assert len(anticopia) == 1 and anticopia[0].ok


async def test_verificar_ejercicio_rechaza_copia_de_una_referencia() -> None:
    ej = EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=2,
        enunciado="Deriva.",
        objetivo_latex=r"x^{2} + 5x",
        solucion_latex="2x + 5",
        pasos=[],
        conceptos=["DER-01"],
    )
    refs = [_referencia(r"e^{x}"), _referencia(r"x^{2} + 3x")]

    v = await verificar_ejercicio(ej, _TOOL, refs)

    assert not v.verificado
    anticopia = [c for c in v.checks if c.nombre == "anticopia"]
    assert [c.ok for c in anticopia] == [True, False]
