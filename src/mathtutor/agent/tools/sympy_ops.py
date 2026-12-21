"""Operaciones SymPy síncronas: se ejecutan en el proceso aparte de ``SymPyProcessRunner``.

Cada función recibe y devuelve datos serializables (peticiones Pydantic, ``srepr``), de
modo que puedan cruzar la frontera entre procesos. ``Latex2SymPyTool`` las lanza con
``capturar`` para que cualquier excepción vuelva como texto y no rompa el proceso.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import latex2sympy2 as l2s
import sympy as sp
from sympy.calculus.util import continuous_domain

from mathtutor.agent.tools.protocols import (
    DiffRequest,
    EqualsRequest,
    EqualsResponse,
    IntegrateRequest,
    LimitRequest,
    NsimplifyRequest,
    ParseLatexRequest,
    ParseLatexResponse,
    SimplifyRequest,
    SolveRequest,
)
from mathtutor.domain.value_objects import SymPyExpr

#: (patrón, reemplazo) aplicados en orden. Todas las salidas siguen siendo LaTeX.
_LATEX_NORMALIZATIONS: list[tuple[str, str]] = [
    (r"\\[dt]frac", r"\\frac"),  # \dfrac, \tfrac → \frac
    (r"\\(?:left|right)\s*\.", ""),  # delimitadores invisibles \left. \right.
    (r"\\left\s*([(\[|])", r"\1"),  # \left( → (
    (r"\\right\s*([)\]|])", r"\1"),  # \right) → )
    (r"\\left\\\{", r"\\{"),
    (r"\\right\\\}", r"\\}"),
    (r"\\mathrm\{d\}", "d"),  # \mathrm{d}x → dx
    (r"\\(?:,|;|:|!|quad|qquad)", " "),  # espaciados
    (r"\\ ", " "),
    (r"\s+", " "),
]


def capturar(fn: Callable[..., Any], *args: Any) -> tuple[bool, Any]:
    """Ejecuta ``fn`` y devuelve ``(True, valor)`` o ``(False, mensaje de error)``."""
    try:
        return True, fn(*args)
    except Exception as e:  # SymPy lanza de todo; el error viaja como texto
        return False, str(e) or type(e).__name__


def preprocess_latex(latex: str) -> str:
    """Normaliza variantes de LaTeX (OCR manuscrito) que ``latex2sympy2`` no acepta.

    Solo transforma LaTeX en LaTeX equivalente: ``latex2sympy2`` es un parser de
    LaTeX, así que traducir a sintaxis Python (``\\frac`` → ``/``, ``\\int`` →
    ``integrate``…) rompería fracciones anidadas, límites e integrales.
    """
    result = latex
    for pattern, repl in _LATEX_NORMALIZATIONS:
        result = re.sub(pattern, repl, result)
    return result.strip()


def _respuesta(expr: SymPyExpr) -> ParseLatexResponse:
    return ParseLatexResponse(
        expr_repr=repr(expr),
        expr_serialized=str(sp.srepr(expr)),
        free_symbols=[str(s) for s in expr.free_symbols],
    )


def _variable(expr: SymPyExpr, nombre: str) -> SymPyExpr:
    """El símbolo ``nombre`` tal como aparece en ``expr`` (conserva supuestos, p. ej. real)."""
    for s in expr.atoms(sp.Symbol):
        if s.name == nombre:
            return s
    return sp.Symbol(nombre)


def parse_latex(req: ParseLatexRequest) -> ParseLatexResponse:
    expr = l2s.latex2sympy(preprocess_latex(req.latex))
    for name, sym_str in req.variables.items():
        expr = expr.xreplace({sp.Symbol(name): sp.Symbol(sym_str)})
    return _respuesta(expr)


def simplify(req: SimplifyRequest) -> ParseLatexResponse:
    expr = sp.sympify(req.expr_serialized)
    if req.target_form == "expanded":
        expr = sp.expand(expr)
    elif req.target_form == "factored":
        expr = sp.factor(expr)
    elif req.target_form == "cancelled":
        expr = sp.cancel(expr)
    else:  # auto
        expr = sp.simplify(expr)
    return _respuesta(expr)


def equals(req: EqualsRequest) -> EqualsResponse:
    e1 = sp.sympify(req.expr1_serialized)
    e2 = sp.sympify(req.expr2_serialized)

    symbolic_equal = False
    numeric_equal = True

    if req.method in ("symbolic", "both"):
        symbolic_equal = sp.simplify(e1 - e2) == 0

    if req.method in ("numeric", "both"):
        variables = list(e1.free_symbols | e2.free_symbols)
        for _ in range(req.numeric_samples):
            # Valores racionales simples para evitar overflow
            subs = {v: sp.Rational(sp.randint(-5, 5), sp.randint(1, 5)) for v in variables}
            try:
                v1 = complex(e1.subs(subs).evalf())
                v2 = complex(e2.subs(subs).evalf())
            except Exception:
                numeric_equal = False
                break
            if abs(v1 - v2) > 1e-10:
                numeric_equal = False
                break

    are_equal = symbolic_equal and numeric_equal
    return EqualsResponse(
        are_equal=are_equal,
        confidence=1.0 if symbolic_equal else (0.9 if numeric_equal else 0.0),
        method_used=req.method,
        difference_simplified=None if are_equal else str(sp.srepr(sp.simplify(e1 - e2))),
    )


def diff(req: DiffRequest) -> ParseLatexResponse:
    expr = sp.sympify(req.expr_serialized)
    return _respuesta(sp.diff(expr, _variable(expr, req.variable), req.order))


def integrate(req: IntegrateRequest) -> ParseLatexResponse:
    expr = sp.sympify(req.expr_serialized)
    var = _variable(expr, req.variable)
    if req.limits:
        lower, upper = req.limits
        lower_sym = sp.sympify(lower) if lower is not None else None
        upper_sym = sp.sympify(upper) if upper is not None else None
        return _respuesta(sp.integrate(expr, (var, lower_sym, upper_sym)))
    return _respuesta(sp.integrate(expr, var))


def limit(req: LimitRequest) -> ParseLatexResponse:
    expr = sp.sympify(req.expr_serialized)
    # El punto puede ser "oo", "-oo", "pi/2", un srepr…
    point = sp.sympify(req.point) if isinstance(req.point, str) else req.point
    return _respuesta(sp.limit(expr, _variable(expr, req.variable), point, dir=req.dir))


def solve(req: SolveRequest) -> list[ParseLatexResponse]:
    expr = sp.sympify(req.expr_serialized)
    domain = getattr(sp, req.domain.capitalize())
    return [_respuesta(s) for s in sp.solve(expr, _variable(expr, req.variable), domain=domain)]


def nsimplify(req: NsimplifyRequest) -> ParseLatexResponse:
    expr = sp.sympify(req.expr_serialized)
    result = sp.nsimplify(
        expr, tolerance=req.tolerance, rational=req.rational, radicals=req.radicals
    )
    return _respuesta(result)


def continuo_en_intervalo(
    expr_serialized: str, variable: str, a_serialized: str, b_serialized: str
) -> bool:
    """¿Es ``expr`` continua en todo el intervalo cerrado entre ``a`` y ``b``?"""
    expr = sp.sympify(expr_serialized)
    a, b = sp.sympify(a_serialized), sp.sympify(b_serialized)
    intervalo = sp.Interval(sp.Min(a, b), sp.Max(a, b))
    return bool(continuous_domain(expr, _variable(expr, variable), intervalo) == intervalo)


#: Si en toda la recta no se puede decidir (singularidades periódicas, como las de
#: ``\ln|\cos x|``), se comprueba en ``[-VENTANA, VENTANA]``, ampliada para cubrir
#: los saltos no periódicos de la candidata (ver ``_ventana``).
VENTANA_CONTINUIDAD = 10

#: Funciones periódicas: son las que hacen indecidible la continuidad en toda la recta.
_PERIODICAS = (sp.sin, sp.cos, sp.tan, sp.cot, sp.sec, sp.csc)


def _no_negativa(u: SymPyExpr, var: SymPyExpr, intervalo: Any) -> bool:
    """¿Se sabe que ``u ≥ 0`` en ``intervalo``? (``1+\\cos x``, ``x^2+1``, ``2+\\sin x``)."""
    if u.is_nonnegative:
        return True
    try:
        return bool(sp.minimum(u, var, intervalo) >= 0)
    except (NotImplementedError, ValueError, TypeError):
        return False


def _log_a_inverso(t: SymPyExpr, var: SymPyExpr, intervalo: Any) -> SymPyExpr | None:
    """``\\ln|u|`` → ``1/u``; ``\\ln u`` → ``1/u`` si ``u ≥ 0`` en ``intervalo``; si no, None."""
    if not isinstance(t, sp.log):
        return None
    u = t.args[0]
    if isinstance(u, sp.Abs):
        return 1 / u.args[0]
    return 1 / u if _no_negativa(u, var, intervalo) else None


def _logs_a_inversos(expr: SymPyExpr, var: SymPyExpr, intervalo: Any) -> SymPyExpr:
    """Sustituye los sumandos ``c\\ln|u|`` y ``c\\ln u`` (``c`` constante) por ``c/u``.

    ``c\\ln|u|``, y ``c\\ln u`` si ``u ≥ 0`` en ``intervalo``, son continuas justo donde
    ``u`` es continua y no nula, como ``c/u``. ``continuous_domain`` no sabe resolver
    ``|u| > 0`` ni ``u > 0`` con ``u`` periódica: para ``\\ln(1+\\cos x)`` devuelve un
    solo periodo. ``\\ln u`` con ``u`` que cambia de signo (``\\ln(\\sin x)``) se deja
    tal cual: solo es continua donde ``u > 0``.

    Solo se tocan sumandos: dentro de una composición (``\\arctan(1/\\ln u)``) los ceros
    de ``\\ln u`` importan y ``1/u`` los ocultaría.
    """
    terminos = []
    for termino in sp.Add.make_args(expr):
        coef, resto = termino.as_independent(var, as_Add=False)
        inverso = _log_a_inverso(resto, var, intervalo)
        terminos.append(termino if inverso is None else coef * inverso)
    return sp.Add(*terminos)


def _ventana(candidata: SymPyExpr, var: SymPyExpr) -> Any:
    """Intervalo de respaldo: ``[-VENTANA, VENTANA]`` ampliado con los saltos no periódicos.

    Cada ``f(u)`` periódica se sustituye por ``1/2 + \\arctan(u)/100`` (acotada, continua
    donde ``u``): lo que queda conserva las discontinuidades que no vienen de la
    periodicidad (``\\arctan(1/(x-20))``), y la ventana se amplía hasta incluirlas.

    Raises:
        ValueError: si esas discontinuidades no están acotadas o no se pueden calcular.
    """
    esqueleto = candidata.replace(
        lambda t: isinstance(t, _PERIODICAS),
        lambda t: sp.Rational(1, 2) + sp.atan(t.args[0]) / 100,
    )
    esqueleto = _logs_a_inversos(esqueleto, var, sp.S.Reals)
    fuera = sp.Complement(sp.S.Reals, continuous_domain(esqueleto, var, sp.S.Reals))
    if fuera.is_empty:
        return sp.Interval(-VENTANA_CONTINUIDAD, VENTANA_CONTINUIDAD)
    inf, sup = fuera.inf, fuera.sup
    if not (inf.is_finite and sup.is_finite):
        raise ValueError("la primitiva tiene discontinuidades no acotadas")
    return sp.Interval(
        sp.Min(-VENTANA_CONTINUIDAD, sp.floor(inf) - 1),
        sp.Max(VENTANA_CONTINUIDAD, sp.ceiling(sup) + 1),
    )


def _cubre(candidata: SymPyExpr, referencia: SymPyExpr, variable: str, intervalo: Any) -> Any:
    """``True``/``False``, o ``None`` si SymPy no sabe comparar los dominios."""
    var = _variable(candidata, variable)
    candidata = _logs_a_inversos(candidata, var, intervalo)
    dominio_ref = continuous_domain(referencia, _variable(referencia, variable), intervalo)
    dominio_cand = continuous_domain(candidata, var, intervalo)
    if dominio_ref == dominio_cand:
        return True
    decision = dominio_ref.is_subset(dominio_cand)
    if decision is None:  # p. ej. ℝ ⊆ (-∞, 0) ∪ (0, ∞): mejor mirar qué sobra
        decision = sp.Complement(dominio_ref, dominio_cand).is_empty
    return decision


def continuidad_cubre(
    candidata_serialized: str,
    referencia_serialized: str,
    variable: str,
    a_serialized: str | None,
    b_serialized: str | None,
) -> bool:
    """¿Es ``candidata`` continua allí donde lo es ``referencia``?

    En el intervalo cerrado entre ``a`` y ``b``; si no se dan, en toda la recta y, si
    eso no se puede decidir, en la ventana de ``_ventana``.
    Descarta primitivas con saltos (``|x|/x``, ``-\\arctan(1/x)``) o huecos
    (``\\frac{x^2-1}{x-1}``), cuya derivada coincide con el integrando fuera de ellos.

    Raises:
        ValueError: si SymPy no puede decidirlo.
    """
    candidata = sp.sympify(candidata_serialized).doit()
    referencia = sp.sympify(referencia_serialized)
    if a_serialized is None or b_serialized is None:
        try:
            decision = _cubre(candidata, referencia, variable, sp.S.Reals)
        except NotImplementedError:
            decision = None
        if decision is not None:
            return bool(decision)
        intervalo = _ventana(candidata, _variable(candidata, variable))
    else:
        a, b = sp.sympify(a_serialized), sp.sympify(b_serialized)
        intervalo = sp.Interval(sp.Min(a, b), sp.Max(a, b))
    decision = _cubre(candidata, referencia, variable, intervalo)
    if decision is None:
        raise ValueError("SymPy no sabe comparar los dominios de continuidad")
    return bool(decision)
