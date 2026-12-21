"""``Latex2SymPyTool.parse_latex`` debe interpretar el LaTeX igual que ``latex2sympy2``.

El preprocesado solo puede normalizar LaTeX (espaciados, ``\\left``/``\\right``,
``\\dfrac``…), nunca traducirlo a sintaxis Python: ``latex2sympy2`` es un parser de LaTeX.
"""

from __future__ import annotations

import latex2sympy2 as l2s
import pytest
import sympy as sp
from returns.result import Success

from mathtutor.agent.tools import sympy_ops
from mathtutor.agent.tools.protocols import EqualsRequest, ParseLatexRequest
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.graph.seed import EJERCICIOS

_SEED_LATEX = sorted(
    {p for s in EJERCICIOS for p in s.ejercicio.pasos_solucion}
    | {s.ejercicio.enunciado_latex for s in EJERCICIOS}
)


#: Una sola herramienta (y un solo proceso de SymPy) para todo el módulo.
_TOOL = Latex2SymPyTool(timeout_seconds=10.0)


async def _parse(latex: str) -> sp.Expr:
    result = await _TOOL.parse_latex(ParseLatexRequest(latex=latex, variables={}))
    assert isinstance(result, Success), result
    return sp.sympify(result.unwrap().expr_serialized)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("latex", _SEED_LATEX)
async def test_parse_matches_latex2sympy_on_seed_latex(latex: str) -> None:
    expected = l2s.latex2sympy(latex)
    parsed = await _parse(latex)

    assert sp.simplify(parsed.doit() - expected.doit()) == 0


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("latex", "equivalent"),
    [
        (r"\dfrac{1}{x}", r"\frac{1}{x}"),
        (r"\left( x + 1 \right)^2", r"(x+1)^2"),
        (r"3\,x^2 - 6\, x", r"3x^2 - 6x"),
        (r"\tfrac{x}{2}", r"\frac{x}{2}"),
        (r"\left. x^2 \right.", r"x^2"),
    ],
)
async def test_parse_normalizes_handwriting_ocr_variants(latex: str, equivalent: str) -> None:
    parsed = await _parse(latex)

    assert sp.simplify(parsed - l2s.latex2sympy(equivalent)) == 0


# ── Números acotados: se evalúan en el proceso de trabajo ──────────────


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("latex", "esperado"),
    [
        (r"e^{10}", sp.exp(10)),
        (r"2^{20}", sp.Integer(2**20)),
        (r"10^{6}", sp.Integer(10**6)),
        (r"10^{29}", sp.Integer(10**29)),  # 30 cifras: justo en el límite
        (r"5!", sp.Integer(120)),
        (r"\binom{100}{50}", sp.binomial(100, 50)),
        (r"(1+\sqrt{2})^{40}", (1 + sp.sqrt(2)) ** 40),
        (r"e^{10^{6}}", sp.exp(10**6)),  # constante simbólica: se queda simbólica
        (r"x^{10^{6}}", sp.Symbol("x") ** 10**6),  # exponente justo en el tope (R12)
    ],
)
async def test_numeros_legitimos_pasan(latex: str, esperado: sp.Expr) -> None:
    result = await _TOOL.parse_latex(ParseLatexRequest(latex=latex, variables={}))
    assert isinstance(result, Success), result
    assert result.unwrap().expr_serialized == sp.srepr(esperado)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "latex",
    [
        r"10^{30}",
        r"(10!)!",
        r"((4!)!)!",
        r"2^{500!}",
        r"(500!)^{10^{7}}",
        r"x^{500!}",
        r"\frac{10^{40}}{3}",
        r"1.5^{10^{7}}",
        "0." + "1" * 5000,
        # Exponentes de más de 10^6 (R12), aunque la base sea simbólica.
        r"e^{10^{7}}",
        r"x^{10^{7}}",
        r"\pi^{10^{9}}",
        r"\sin(\pi^{10^{9}})",
        r"\sqrt[3]{\cos(e^{10^{9}})}",
        r"2^{-10^{7}}",
        r"\pi^{e^{20}}",
        r"x^{10^{7} x}",
    ],
)
async def test_numeros_enormes_se_rechazan(latex: str) -> None:
    result = await _TOOL.parse_latex(ParseLatexRequest(latex=latex, variables={}))
    assert not isinstance(result, Success)
    assert "demasiado grande" in str(result.failure())


@pytest.mark.unit
def test_equals_con_diferencia_enorme_es_distinto_sin_error() -> None:
    x = sp.Symbol("x")
    r = sympy_ops.equals(
        EqualsRequest(
            expr1_serialized=sp.srepr(10**40 * x**2),
            expr2_serialized=sp.srepr(sp.Integer(0)),
            method="symbolic",
        )
    )
    assert not r.are_equal
    assert r.difference_simplified is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_entero_de_mas_de_4300_cifras_falla_limpio() -> None:
    # ``latex2sympy2`` ya no puede leerlo: error de interpretación, no excepción.
    result = await _TOOL.parse_latex(ParseLatexRequest(latex="7" * 5000, variables={}))
    assert not isinstance(result, Success)
