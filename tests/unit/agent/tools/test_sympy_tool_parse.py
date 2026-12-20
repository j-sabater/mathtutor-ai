"""``Latex2SymPyTool.parse_latex`` debe interpretar el LaTeX igual que ``latex2sympy2``.

El preprocesado solo puede normalizar LaTeX (espaciados, ``\\left``/``\\right``,
``\\dfrac``…), nunca traducirlo a sintaxis Python: ``latex2sympy2`` es un parser de LaTeX.
"""

from __future__ import annotations

import latex2sympy2 as l2s
import pytest
import sympy as sp
from returns.result import Success

from mathtutor.agent.tools.protocols import ParseLatexRequest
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
