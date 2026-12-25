"""Operaciones SymPy síncronas: se ejecutan en el proceso aparte de ``SymPyProcessRunner``.

Cada función recibe y devuelve datos serializables (peticiones Pydantic, ``srepr``), de
modo que puedan cruzar la frontera entre procesos. ``Latex2SymPyTool`` las lanza con
``capturar`` para que cualquier excepción vuelva como texto y no rompa el proceso.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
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


#: Más cifras que esto no es un número de Bachillerato: se rechaza antes de serializar.
LIMITE_CIFRAS = 30

_TOPE = 10**LIMITE_CIFRAS

#: Funciones enteras que ``sympify`` evaluaría al reconstruir (``(10!)!`` no acabaría).
#: Con argumento entero mayor que este tope su valor pasa de ``LIMITE_CIFRAS`` cifras.
_TOPE_COMBINATORIO = 100

_COMBINATORIAS_1 = (sp.factorial, sp.factorial2, sp.subfactorial, sp.gamma)


def _demasiado_grande() -> ValueError:
    return ValueError(f"número demasiado grande (más de {LIMITE_CIFRAS} cifras)")


def _comprobar_numero(e: Any) -> None:
    """Rechaza un racional con numerador o denominador de más de ``LIMITE_CIFRAS`` cifras
    (comparación exacta con ``10^LIMITE_CIFRAS``) o un ``Float`` con más de
    ``LIMITE_CIFRAS`` cifras significativas o un exponente fuera de ese rango."""
    if isinstance(e, sp.Rational):
        if abs(int(e.p)) >= _TOPE or int(e.q) >= _TOPE:
            raise _demasiado_grande()
    elif isinstance(e, sp.Float):
        if round(e._prec / math.log2(10)) - 1 > LIMITE_CIFRAS:  # bits → cifras (mpmath)
            raise _demasiado_grande()
        _, mantisa, exponente, bits = e._mpf_
        # |e| ≈ 2^(exponente + bits); 100 bits ≈ 30 cifras decimales.
        if mantisa and abs(exponente + bits) > 100:
            raise _demasiado_grande()


def _sin_explosion(func: Any, args: tuple[Any, ...]) -> None:
    """Rechaza, sin calcularlas, las evaluaciones exactas cuyo resultado tendría seguro más
    de ``LIMITE_CIFRAS`` cifras (``2^{10^{20}}``, ``(10^{6})!``). Lo que se escape de
    estas cotas lo para el timeout del proceso de trabajo."""
    if func is sp.Pow:
        base, exp = args
        if isinstance(base, sp.Rational) and isinstance(exp, sp.Rational):
            m = max(abs(int(base.p)), int(base.q))
            if m > 1 and abs(exp) * math.log10(m) > LIMITE_CIFRAS + 1:
                raise _demasiado_grande()
    elif func in _COMBINATORIAS_1:
        (n,) = args
        if isinstance(n, sp.Rational) and abs(n) > _TOPE_COMBINATORIO:
            raise _demasiado_grande()
    elif func is sp.binomial:
        n, k = args
        if isinstance(n, sp.Integer) and isinstance(k, sp.Integer):
            if n > 2 * _TOPE_COMBINATORIO and min(abs(k), abs(n - k)) > _TOPE_COMBINATORIO:
                raise _demasiado_grande()
    elif func in (sp.RisingFactorial, sp.FallingFactorial):
        _, k = args
        if isinstance(k, sp.Rational) and abs(k) > _TOPE_COMBINATORIO:
            raise _demasiado_grande()


#: Tope del valor absoluto de cualquier exponente (R12): ``\\pi^{10^{9}}`` o
#: ``\\cos(e^{10^{9}})`` obligarían a una consulta de signo a evaluar con miles de
#: millones de bits. Se rechaza antes de reconstruir nada.
TOPE_EXPONENTE = 10**6

_LOG10_TOPE_EXPONENTE = math.log10(TOPE_EXPONENTE)

_LOG10_2 = math.log10(2)

_LOG10_E = math.log10(math.e)


def _exponente_demasiado_grande() -> ValueError:
    return ValueError(f"exponente demasiado grande (más de {TOPE_EXPONENTE} en valor absoluto)")


def _cota_exponente(x: Any, memo: dict[Any, float]) -> float:
    """Cota de ``log10 |x|`` para un exponente; lanza si ``|x|`` puede pasar del tope."""
    if isinstance(x, sp.Rational):
        if abs(int(x.p)) > TOPE_EXPONENTE * int(x.q):
            raise _exponente_demasiado_grande()
        return math.log10(max(abs(int(x.p)) / int(x.q), 1.0))
    if isinstance(x, sp.Float):
        _, mantisa, exponente, bits = x._mpf_
        if mantisa and (exponente + bits) * _LOG10_2 > _LOG10_TOPE_EXPONENTE:
            raise _exponente_demasiado_grande()
        return 0.0 if not mantisa else max((exponente + bits) * _LOG10_2, 0.0)
    cota = _cota_log10(x, memo)
    if cota > _LOG10_TOPE_EXPONENTE + 1e-9:  # margen de redondeo: ``10^{6}`` pasa
        raise _exponente_demasiado_grande()
    return cota


def _cota_log10(e: Any, memo: dict[Any, float]) -> float:
    """Cota superior de ``log10 max(|e|, 1)`` **sin evaluar** ``e`` (variables: 1).

    Por el camino comprueba cada exponente (``Pow`` y ``exp``) con ``_cota_exponente``.
    Solo hace aritmética de ``float`` sobre el árbol: nunca pregunta supuestos a SymPy.
    """
    if e in memo:
        return memo[e]
    cota: float
    if isinstance(e, sp.Rational):
        cota = math.log10(max(abs(int(e.p)), int(e.q)))
    elif isinstance(e, sp.Float):
        _, mantisa, exponente, bits = e._mpf_
        cota = abs(exponente + bits) * _LOG10_2 if mantisa else 0.0
    elif not isinstance(e, sp.Basic) or not e.args:
        cota = 0.5 if isinstance(e, sp.NumberSymbol) else 0.0  # π, e; variables, ∞, i
    elif isinstance(e, sp.Pow):
        base, exp = e.args
        cota = _cota_log10(base, memo) * 10 ** _cota_exponente(exp, memo)
    elif isinstance(e, sp.exp):
        cota = _LOG10_E * 10 ** _cota_exponente(e.args[0], memo)
    elif isinstance(e, sp.Mul):
        cota = sum(_cota_log10(a, memo) for a in e.args)
    elif isinstance(e, (*_COMBINATORIAS_1, sp.binomial, sp.RisingFactorial, sp.FallingFactorial)):
        n = max(_cota_log10(a, memo) for a in e.args)
        cota = 10 ** min(n, 300.0) * max(n, 1.0)  # n! ≤ n^n
    else:
        cota = max(_cota_log10(a, memo) for a in e.args)
        if isinstance(e, sp.Add):
            cota += math.log10(len(e.args))
    memo[e] = cota
    return cota


def comprobar_exponentes(expr: Any) -> None:
    """Rechaza ``expr`` si algún exponente puede pasar de ``TOPE_EXPONENTE`` en valor
    absoluto, sea numérico (``x^{10^{7}}``) o simbólico (``\\pi^{e^{20}}``), también
    con base simbólica (``\\pi^{10^{9}}``, ``e^{10^{9}}``).

    Raises:
        ValueError: si hay un exponente demasiado grande.
    """
    _cota_log10(expr, {})


def _acotar(expr: Any) -> Any:
    """``expr`` reconstruida de abajo arriba **evaluando** lo que ``sympify`` evaluaría
    (potencias enteras, factoriales, binomiales…), rechazando cualquier número de más de
    ``LIMITE_CIFRAS`` cifras y cualquier exponente de más de ``TOPE_EXPONENTE``
    (``comprobar_exponentes``, antes de reconstruir).

    Se ejecuta en el proceso de trabajo, bajo el timeout: si una evaluación se dispara, el
    proceso muere y la comprobación falla (lo seguro). Las constantes simbólicas
    (``e^{1000}``, ``\\pi``) se quedan como están.

    Raises:
        ValueError: si hay un número o un exponente demasiado grande.
    """
    comprobar_exponentes(expr)
    hechos: dict[Any, Any] = {}

    def visitar(e: Any) -> Any:
        if e in hechos:
            return hechos[e]
        if not isinstance(e, sp.Basic) or not e.args:
            if isinstance(e, sp.Number):
                _comprobar_numero(e)
            hechos[e] = e
            return e
        args = tuple(visitar(a) for a in e.args)
        _sin_explosion(e.func, args)
        r = e.func(*args) if args != e.args or e.is_number else e
        if isinstance(r, sp.Basic):
            for a in (r, *r.args):
                if isinstance(a, sp.Number):
                    _comprobar_numero(a)
        hechos[e] = r
        return r

    resultado = visitar(expr)
    for nodo in sp.preorder_traversal(resultado):
        if isinstance(nodo, sp.Number):
            _comprobar_numero(nodo)
    return resultado


def _serializar(expr: Any) -> str:
    """``srepr`` de ``expr`` evaluada y acotada (``_acotar``).

    El proceso principal reconstruye la expresión con ``sympify``, que **evalúa** las
    operaciones pendientes: ``(10!)!`` o ``10^{10^{7}}`` lo bloquearían (y ``srepr`` no
    puede escribir enteros de más de 4300 cifras). Por eso se evalúa y comprueba aquí, en
    el proceso de trabajo y bajo el timeout: al principal solo llegan números acotados.

    Raises:
        ValueError: si hay un número demasiado grande.
    """
    return str(sp.srepr(_acotar(expr)))


def _respuesta(expr: SymPyExpr) -> ParseLatexResponse:
    acotada = _acotar(expr)
    return ParseLatexResponse(
        expr_repr=repr(acotada),
        expr_serialized=str(sp.srepr(acotada)),
        free_symbols=[str(s) for s in acotada.free_symbols],
    )


def _variable(expr: SymPyExpr, nombre: str) -> SymPyExpr:
    """El símbolo ``nombre`` tal como aparece en ``expr`` (conserva supuestos, p. ej. real)."""
    for s in expr.atoms(sp.Symbol):
        if s.name == nombre:
            return s
    return sp.Symbol(nombre)


# ── Expresiones del LLM descritas para el proceso principal (R12) ─────
#
# El proceso principal no hace ninguna consulta de supuestos, signo, comparación ni
# evaluación sobre expresiones que vienen del LLM: no tiene objetos SymPy, solo el
# ``srepr`` (que reenvía aquí) y esta descripción en datos planos, calculada aquí bajo
# el timeout. Toda transformación (raíces impares reales, sustituir, Barrow…) también se
# hace aquí y vuelve como otra descripción.

#: Operaciones que se quedan sin evaluar (``\\lim``, ``\\int``, ``d/dx``).
SIN_EVALUAR = (sp.Limit, sp.Integral, sp.Derivative)

#: Expresiones que solo son iguales "a trozos": se comparan en ``x > 0`` y en ``x < 0``.
_A_TROZOS = (sp.Abs, sp.sign, sp.Piecewise)

#: Nombres que ``latex2sympy2`` usa como dirección de ``Limit`` (no son variables).
_DIRECCIONES = frozenset({"+", "-", "+-"})


@dataclass(frozen=True)
class Expresion:
    """Una expresión del LLM tal como la ve el proceso principal: datos planos.

    ``srepr`` solo sirve para devolverla a este proceso; el resto son respuestas ya
    calculadas aquí. ``cuerpo`` y ``cola`` (``srepr`` de ``args[1:]``) describen un
    ``Limit``, ``Integral`` o ``Derivative``; ``variable``, ``punto`` y ``direccion``, un
    ``Limit``; ``variable``, ``limites`` (extremos del primer límite) y ``forma_limites``
    (longitud de cada límite: 1 indefinida, 3 definida), una ``Integral``.
    """

    srepr: str
    texto: str
    libres: frozenset[str]
    clase: str
    sin_evaluar: frozenset[str]
    funciones: frozenset[str]
    indefinidas: bool
    numero_finito: bool
    infinito: int
    raro: bool
    invalido: bool
    a_trozos: bool
    cuerpo: Expresion | None = None
    cola: str = ""
    variable: str = ""
    punto: Expresion | None = None
    direccion: str = ""
    limites: tuple[Expresion, ...] = ()
    forma_limites: tuple[int, ...] = ()


def es_numero_finito(expr: SymPyExpr) -> bool:
    """Número real finito (sin variables, infinitos ni operaciones pendientes)."""
    return bool(
        isinstance(expr, sp.Expr)
        and not expr.free_symbols
        and not expr.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.AccumBounds, *SIN_EVALUAR)
        and expr.is_finite is True
        and expr.is_real is True
    )


def _describir(expr: SymPyExpr) -> Expresion:
    """Descripción de ``expr`` acotada (``_acotar``: números y exponentes).

    Raises:
        ValueError: si hay un número o un exponente demasiado grande.
    """
    e = _acotar(expr)
    funciones = {type(f).__name__ for f in e.atoms(sp.Function)}
    if e.has(sp.Piecewise):
        funciones.add("Piecewise")
    extra: dict[str, Any] = {}
    if isinstance(e, SIN_EVALUAR):
        extra["cuerpo"] = _describir(e.args[0])
        extra["cola"] = str(sp.srepr(e.args[1:]))
    if isinstance(e, sp.Limit):
        extra["variable"] = e.args[1].name
        extra["punto"] = _describir(e.args[2])
        extra["direccion"] = str(e.args[3])
    elif isinstance(e, sp.Integral):
        extra["variable"] = e.limits[0][0].name
        extra["limites"] = tuple(_describir(x) for x in e.limits[0][1:])
        extra["forma_limites"] = tuple(len(lim) for lim in e.limits)
    return Expresion(
        srepr=str(sp.srepr(e)),
        texto=sp.sstr(e),
        libres=frozenset(s.name for s in e.free_symbols),
        clase=type(e).__name__,
        sin_evaluar=frozenset(t.__name__ for t in SIN_EVALUAR if e.has(t)),
        funciones=frozenset(funciones),
        indefinidas=bool(e.atoms(sp.core.function.AppliedUndef)),
        numero_finito=es_numero_finito(e),
        infinito=1 if e == sp.oo else -1 if e == -sp.oo else 0,
        raro=bool(e.has(sp.oo, -sp.oo, sp.zoo, sp.nan, sp.AccumBounds)),
        invalido=bool(e.has(sp.nan, sp.zoo, sp.AccumBounds)),
        a_trozos=bool(e.has(*_A_TROZOS)),
        **extra,
    )


def _realizar(expr: SymPyExpr) -> SymPyExpr:
    """Todas las variables pasan a ser reales (también las ligadas de ``\\int``/``\\lim``)."""
    reales = {
        s: sp.Symbol(s.name, real=True) for s in expr.atoms(sp.Symbol) if s.name not in _DIRECCIONES
    }
    return expr.xreplace(reales)


def _es_raiz_impar(e: SymPyExpr) -> bool:
    return bool(
        e.is_Pow
        and e.exp.is_Rational
        and e.exp.q > 1
        and e.exp.q % 2 == 1
        and e.base.is_nonnegative is not True
    )


def raices_impares_reales(expr: SymPyExpr) -> SymPyExpr:
    """``x^{p/q}`` con ``q`` impar → raíz real (SymPy usa la raíz compleja principal)."""
    return expr.replace(_es_raiz_impar, lambda e: sp.real_root(e.base, e.exp.q) ** e.exp.p)


def _direccion(signo: str | None, punto: SymPyExpr) -> str:
    if punto == sp.oo:
        return "-"
    if punto == -sp.oo:
        return "+"
    if signo in ("+", "-"):
        return signo
    return "+-"


def preparar(srepr: str, signo: str | None, raices_reales: bool) -> Expresion | str:
    """Lo que ``Oraculo.parse`` hace tras ``parse_latex``: variables reales, lateralidad
    ``signo`` (``None`` = bilateral) en los ``\\lim`` y, si ``raices_reales``, raíces de
    índice impar reales.

    Returns:
        La descripción, ``"corrupto"`` si ``srepr`` no se puede leer o ``"no_expr"`` si
        no es una expresión (una igualdad, un conjunto…).
    """
    try:
        expr = sp.sympify(srepr)
    except Exception:  # respuesta de ``parse_latex`` ilegible
        return "corrupto"
    if not isinstance(expr, sp.Expr):
        return "no_expr"
    expr = _realizar(expr)
    if expr.has(sp.Limit):
        expr = expr.replace(
            lambda e: isinstance(e, sp.Limit),
            lambda e: sp.Limit(e.args[0], e.args[1], e.args[2], dir=_direccion(signo, e.args[2])),
        )
    if raices_reales:
        expr = raices_impares_reales(expr)
    return _describir(expr)


def describir(srepr: str) -> Expresion:
    """Descripción de una expresión ya serializada (resultado de otra operación)."""
    return _describir(sp.sympify(srepr))


def raices_reales(srepr: str) -> Expresion:
    """La expresión con las raíces de índice impar reales."""
    return _describir(raices_impares_reales(sp.sympify(srepr)))


def sustituir(srepr: str, variable: str, valor_srepr: str) -> Expresion:
    """``expr`` con ``variable`` sustituida por ``valor`` (``xreplace``)."""
    expr = sp.sympify(srepr)
    return _describir(expr.xreplace({_variable(expr, variable): sp.sympify(valor_srepr)}))


def barrow(primitiva_srepr: str, variable: str, a_srepr: str, b_srepr: str) -> Expresion:
    """``F(b) - F(a)``."""
    F = sp.sympify(primitiva_srepr)
    var = _variable(F, variable)
    a, b = sp.sympify(a_srepr), sp.sympify(b_srepr)
    return _describir(F.xreplace({var: b}) - F.xreplace({var: a}))


def cociente(srepr: str, variable: str) -> Expresion:
    """``f / x``."""
    expr = sp.sympify(srepr)
    return _describir(expr / _variable(expr, variable))


def _sin_abs(expr: SymPyExpr) -> SymPyExpr:
    return expr.replace(sp.Abs, lambda v: v)


def _log_abs_a_log(expr: SymPyExpr) -> SymPyExpr:
    """``\\ln|u|`` → ``\\ln u`` para derivar: ``(\\ln|u|)' = u'/u`` donde ``u ≠ 0``.

    Solo si el argumento es ``|u|`` entero (``|a|/|b|`` cuenta como ``|a/b|``); en
    ``\\ln(1 + |x|)`` el valor absoluto no se toca. Los saltos los vigila la continuidad.
    """

    def es_log_de_abs(t: SymPyExpr) -> bool:
        if not isinstance(t, sp.log):
            return False
        arg = t.args[0]
        return bool(arg.has(sp.Abs) and sp.Abs(_sin_abs(arg)) == arg)

    return expr.replace(es_log_de_abs, lambda t: sp.log(_sin_abs(t.args[0])))


def para_derivar(srepr: str) -> Expresion:
    """Candidata a primitiva lista para derivar: raíces impares reales y ``\\ln|u|`` →
    ``\\ln u``."""
    return _describir(_log_abs_a_log(raices_impares_reales(sp.sympify(srepr))))


def por_signo(a_srepr: str, b_srepr: str) -> list[tuple[str, str]]:
    """``(a, b)`` con su única variable ``v`` sustituida por ``t`` y por ``-t`` (``t > 0``).

    Raises:
        ValueError: si no hay exactamente una variable.
    """
    a, b = sp.sympify(a_srepr), sp.sympify(b_srepr)
    variables = a.free_symbols | b.free_symbols
    if len(variables) != 1:
        raise ValueError("se esperaba una sola variable")
    (v,) = variables
    t = sp.Symbol(f"{v.name}_t", positive=True)
    return [(_serializar(a.xreplace({v: s})), _serializar(b.xreplace({v: s}))) for s in (t, -t)]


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
    diferencia: str | None = None
    if not are_equal:
        try:
            diferencia = _serializar(sp.simplify(e1 - e2))
        except ValueError:  # diferencia con números enormes (10^{40}x^2): distintas igual
            diferencia = None
    return EqualsResponse(
        are_equal=are_equal,
        confidence=1.0 if symbolic_equal else (0.9 if numeric_equal else 0.0),
        method_used=req.method,
        difference_simplified=diferencia,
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


# ── Análisis de funciones: optimización y estudio de función ──────────
#
# Todo lo que sigue se ejecuta en el proceso de trabajo. Ante cualquier duda (SymPy no
# sabe resolver, devuelve conjuntos infinitos, un signo no se puede decidir) se lanza
# ``ValueError``: el llamador lo convierte en un ejercicio no verificado.

#: Valores no válidos como resultado de un límite o de una evaluación.
_RAROS = (sp.nan, sp.zoo, sp.AccumBounds)

#: Puntos de prueba para buscar un testigo numérico de que dos expresiones difieren.
_PRUEBAS = tuple(
    sp.Rational(p, q)
    for p, q in ((7, 3), (-5, 2), (1, 7), (13, 5), (-2, 7), (11, 4), (-19, 6), (3, 11))
)


def _signo(v: SymPyExpr) -> int:
    """Signo exacto (−1, 0, 1) de un número real o ±∞.

    Raises:
        ValueError: si no es un número real o el signo no se puede decidir.
    """
    v = sp.sympify(v)
    if v == sp.oo:
        return 1
    if v == -sp.oo:
        return -1
    if v.free_symbols or v.has(*_RAROS, sp.Limit, sp.Integral, sp.Derivative):
        raise ValueError(f"no es un número real: {sp.sstr(v)}")
    if v.is_zero:
        return 0
    if v.is_positive:
        return 1
    if v.is_negative:
        return -1
    if sp.simplify(v) == 0:
        return 0
    n = v.evalf(60)
    if n.is_real and n.is_Number and abs(n) > sp.Float("1e-45", 60):
        return 1 if n > 0 else -1
    raise ValueError(f"no se puede decidir el signo de {sp.sstr(v)}")


def _iguales_num(a: SymPyExpr, b: SymPyExpr) -> bool:
    """``a = b`` para números reales o ±∞ (``False`` si no se puede demostrar)."""
    a, b = sp.sympify(a), sp.sympify(b)
    if a in (sp.oo, -sp.oo) or b in (sp.oo, -sp.oo):
        return bool(a == b)
    try:
        return _signo(a - b) == 0
    except ValueError:
        return False


def _componentes(dominio: Any) -> list[Any]:
    """Intervalos (no degenerados) que forman ``dominio``.

    Raises:
        ValueError: si el dominio no es una unión finita de intervalos.
    """
    partes = dominio.args if isinstance(dominio, sp.Union) else (dominio,)
    if dominio is sp.S.EmptySet or not all(
        isinstance(p, sp.Interval) and p.measure.is_extended_positive for p in partes
    ):
        raise ValueError(f"dominio no calculable como unión de intervalos: {dominio}")
    return list(partes)


def _ceros(g: SymPyExpr, var: SymPyExpr, dominio: Any) -> list[SymPyExpr]:
    ceros = sp.solveset(g, var, dominio)
    if not isinstance(ceros, sp.FiniteSet) and ceros is not sp.S.EmptySet:
        raise ValueError(f"no se pueden calcular los ceros de {sp.sstr(g)}: {ceros}")
    return sorted(ceros, key=lambda c: float(c))  # reales: ``solveset`` en un dominio real


def _punto_de_prueba(tramo: Any) -> SymPyExpr:
    a, b = tramo.start, tramo.end
    if a == -sp.oo and b == sp.oo:
        return sp.Integer(0)
    if a == -sp.oo:
        return sp.floor(b) - 1
    if b == sp.oo:
        return sp.ceiling(a) + 1
    return (a + b) / 2


def _tramos(
    g: SymPyExpr, var: SymPyExpr, dominio: Any, ceros: list[SymPyExpr]
) -> list[tuple[Any, int]]:
    """Intervalos abiertos de ``dominio`` sin los ``ceros`` de ``g``, con el signo de ``g``.

    ``g`` es continua en ``dominio`` y solo se anula en ``ceros``: su signo es constante
    en cada tramo y basta con evaluarla en un punto.
    """
    resto = dominio - sp.FiniteSet(*ceros)
    tramos = []
    for c in _componentes(resto):
        abierto = sp.Interval.open(c.start, c.end)
        signo = _signo(g.xreplace({var: _punto_de_prueba(abierto)}))
        if signo == 0:
            raise ValueError(f"{sp.sstr(g)} se anula fuera de sus ceros calculados")
        tramos.append((abierto, signo))
    return tramos


def _union(tramos: list[tuple[Any, int]], signo: int) -> Any:
    return sp.Union(*(t for t, s in tramos if s == signo))


def _signo_en(tramos: list[tuple[Any, int]], extremo: SymPyExpr, lado: str) -> int | None:
    """Signo en el tramo que acaba (``lado='-'``) o empieza (``'+'``) en ``extremo``."""
    for t, s in tramos:
        if (lado == "-" and t.end == extremo) or (lado == "+" and t.start == extremo):
            return s
    return None


def _cambios_de_signo(
    f: SymPyExpr, var: SymPyExpr, ceros: list[SymPyExpr], tramos: list[tuple[Any, int]]
) -> dict[tuple[int, int], list[tuple[SymPyExpr, SymPyExpr]]]:
    """Puntos ``(c, f(c))`` agrupados por (signo a la izquierda, signo a la derecha)."""
    grupos: dict[tuple[int, int], list[tuple[SymPyExpr, SymPyExpr]]] = {}
    for c in ceros:
        izq, der = _signo_en(tramos, c, "-"), _signo_en(tramos, c, "+")
        if izq is None or der is None or izq == der:
            continue
        grupos.setdefault((izq, der), []).append((c, sp.simplify(f.xreplace({var: c}))))
    return grupos


def _limite(f: SymPyExpr, var: SymPyExpr, punto: SymPyExpr, lado: str) -> SymPyExpr:
    """Límite lateral: número real, ±∞ o ``AccumBounds`` (no existe).

    Raises:
        ValueError: si SymPy no lo resuelve o da algo que no es un límite real.
    """
    v = sp.limit(f, var, punto, dir=lado)
    if isinstance(v, sp.AccumBounds):
        return v
    if v in (sp.oo, -sp.oo):
        return v
    if v.has(sp.Limit, sp.nan, sp.zoo) or v.free_symbols or v.is_real is not True:
        raise ValueError(f"límite no calculable en {sp.sstr(punto)}{lado}: {sp.sstr(v)}")
    return v


def _es_finito(v: SymPyExpr) -> bool:
    return not isinstance(v, sp.AccumBounds) and v not in (sp.oo, -sp.oo)


def extremo_absoluto(
    f_serialized: str, variable: str, dominio_desc: tuple[Any, ...], buscar: str
) -> tuple[Expresion, Expresion, list[Expresion], list[str]]:
    """Extremo absoluto (``buscar`` = ``"max"`` o ``"min"``) de ``f`` en un intervalo.

    Puntos críticos con ``solve(f' = 0)`` en el interior; el extremo se decide comparando
    ``f`` en ellos y en los extremos cerrados del intervalo, y con los límites en los
    extremos abiertos o infinitos (criterio de los extremos).

    Returns:
        ``(x*, f(x*), [f, f', f''], números notables)``: descritos los tres primeros,
        en ``srepr`` los números. Los números
        notables son los que un paso puede citar: puntos críticos, ``f`` en cada
        candidato, ``f''`` en los críticos y los límites finitos en los extremos.

    Raises:
        ValueError: si el problema no está bien planteado o SymPy no puede decidirlo.
    """
    f = sp.sympify(f_serialized)
    var = _variable(f, variable)
    dominio = construir_conjunto(dominio_desc)
    if not isinstance(dominio, sp.Interval) or not dominio.measure.is_extended_positive:
        raise ValueError(f"el dominio debe ser un intervalo: {dominio}")
    if continuous_domain(f, var, dominio) != dominio:
        raise ValueError("la función no es continua en todo el dominio")
    f1 = sp.diff(f, var)
    f2 = sp.diff(f1, var)
    interior = sp.Interval.open(dominio.start, dominio.end)
    if continuous_domain(f1, var, interior) != interior:
        raise ValueError("la función no es derivable en el interior del dominio")
    criticos = _ceros(f1, var, interior)
    if not criticos:
        raise ValueError("no hay puntos críticos en el interior del dominio")

    candidatos = list(criticos)
    limites: list[SymPyExpr] = []
    for extremo, abierto, lado in (
        (dominio.start, dominio.left_open, "+"),
        (dominio.end, dominio.right_open, "-"),
    ):
        if abierto or extremo in (sp.oo, -sp.oo):
            limites.append(_limite(f, var, extremo, lado))
        else:
            candidatos.append(extremo)

    sentido = 1 if buscar == "max" else -1
    valores = [(c, sp.simplify(f.xreplace({var: c}))) for c in candidatos]
    mejor: list[tuple[SymPyExpr, SymPyExpr]] = []
    for c, v in valores:
        comparacion = _signo(v - mejor[0][1]) * sentido if mejor else 1
        if comparacion > 0:
            mejor = [(c, v)]
        elif comparacion == 0:
            mejor.append((c, v))
    nombre = "máximo" if sentido == 1 else "mínimo"
    if len(mejor) > 1:
        raise ValueError(f"el {nombre} absoluto se alcanza en varios puntos")
    x_opt, v_opt = mejor[0]
    for lim in limites:
        if isinstance(lim, sp.AccumBounds):
            raise ValueError("la función oscila en un extremo del dominio")
        if _signo(lim - v_opt) * sentido > 0:
            raise ValueError(f"no hay {nombre} absoluto: en un extremo abierto f lo supera")
    numeros = (
        criticos
        + [v for _, v in valores]
        + [sp.simplify(f2.xreplace({var: c})) for c in criticos]
        + [lim for lim in limites if _es_finito(lim)]
    )
    return (
        _describir(x_opt),
        _describir(v_opt),
        [_describir(f), _describir(f1), _describir(f2)],
        [_serializar(n) for n in numeros],
    )


@dataclass(frozen=True)
class _Recinto:
    """Cálculo de un recinto (objetos SymPy: no sale de este proceso)."""

    var: SymPyExpr
    h: SymPyExpr
    cortes: list[SymPyExpr]
    puntos: list[SymPyExpr]
    trozos: list[SymPyExpr]
    factor: SymPyExpr
    suma: SymPyExpr
    total: SymPyExpr


def _calcular_recinto(
    f_serialized: str,
    g_serialized: str,
    variable: str,
    intervalo_desc: tuple[Any, ...] | None,
    volumen: bool,
) -> _Recinto:
    """Cortes, trozos y total del recinto (ver ``recinto``)."""
    f, g = sp.sympify(f_serialized), sp.sympify(g_serialized)
    var = _variable(f + g, variable)
    if var not in (f + g).free_symbols and var not in (f - g).free_symbols:
        raise ValueError("las curvas deben depender de la variable")
    if intervalo_desc is None:
        cortes = _ceros(f - g, var, sp.S.Reals)
        if len(cortes) < 2:
            raise ValueError(
                "las curvas no encierran un recinto: deben cortarse en al menos dos puntos "
                "(o dar el intervalo [a, b])"
            )
        a, b = cortes[0], cortes[-1]
    else:
        intervalo = construir_conjunto(intervalo_desc)
        if (
            not isinstance(intervalo, sp.Interval)
            or intervalo.left_open
            or intervalo.right_open
            or not (es_numero_finito(intervalo.start) and es_numero_finito(intervalo.end))
        ):
            raise ValueError("el intervalo debe ser cerrado y finito: [a, b]")
        a, b = intervalo.start, intervalo.end
        cortes = _ceros(f - g, var, intervalo)
    cerrado = sp.Interval(a, b)
    for curva in (f, g):
        if continuous_domain(curva, var, cerrado) != cerrado:
            raise ValueError(f"{sp.sstr(curva)} no es continua en [{sp.sstr(a)}, {sp.sstr(b)}]")
    abierto = sp.Interval.open(a, b)
    if volumen and not g.is_zero:
        producto = f * g
        for _tramo, signo in _tramos(producto, var, abierto, _ceros(producto, var, abierto)):
            if signo < 0:
                raise ValueError("el recinto cruza el eje de giro: f y g tienen signos distintos")

    h = f**2 - g**2 if volumen else f - g
    if sp.integrate(h, var).has(sp.Integral):
        raise ValueError("SymPy no encuentra primitiva elemental del integrando")
    puntos = [a, *_ceros(h, var, abierto), b]
    factor = sp.pi if volumen else sp.Integer(1)
    trozos: list[SymPyExpr] = []
    for p, q in zip(puntos, puntos[1:], strict=False):
        v = sp.simplify(sp.integrate(h, (var, p, q)))
        if not es_numero_finito(v):
            raise ValueError(f"la integral entre {sp.sstr(p)} y {sp.sstr(q)} no es un número")
        trozos.append(v)
    suma = sp.simplify(sum((sp.Abs(v) for v in trozos), sp.Integer(0)))
    total = sp.simplify(factor * suma)
    if _signo(total) <= 0:
        raise ValueError("el recinto no tiene área positiva")
    return _Recinto(var, h, cortes, puntos, trozos, factor, suma, total)


def recinto(
    f_serialized: str,
    g_serialized: str,
    variable: str,
    intervalo_desc: tuple[Any, ...] | None,
    volumen: bool,
) -> tuple[list[Expresion], list[str], Expresion]:
    """Área del recinto entre ``f`` y ``g`` o volumen al girarlo alrededor del eje X (R36).

    Sin ``intervalo_desc``, el recinto va del primer al último corte de ``f`` y ``g`` (hacen
    falta dos). Con él (un intervalo cerrado finito ``[a, b]``), va de ``a`` a ``b``. El
    integrando ``h`` es ``f − g`` (área) o ``f² − g²`` (volumen); el intervalo se parte en
    los ceros de ``h`` y se suman los valores absolutos de cada trozo (por ``π`` en el
    volumen). En el volumen, el recinto no puede cruzar el eje de giro (``f·g ≥ 0``).

    Returns:
        ``(integrandos, números notables, total)``: los integrandos que un paso puede citar
        (``±h`` y, en el volumen, ``±π·h``), en ``srepr`` los números (extremos, cortes, cada
        trozo con signo, en valor absoluto y por ``π``, y el total) y el total descrito.

    Raises:
        ValueError: si el recinto no está bien planteado o SymPy no puede decidirlo.
    """
    r = _calcular_recinto(f_serialized, g_serialized, variable, intervalo_desc, volumen)
    h, factor, total = r.h, r.factor, r.total
    numeros = [*r.puntos, *r.cortes, r.suma, total]
    for v in r.trozos:
        numeros += [v, -v, sp.Abs(v), factor * v, factor * sp.Abs(v)]
    integrandos = [h, -h] + ([sp.pi * h, -sp.pi * h] if volumen else [])
    return (
        [_describir(i) for i in integrandos],
        [_serializar(sp.simplify(n)) for n in numeros],
        _describir(total),
    )


#: Solución y pasos (LaTeX, explicación) escritos por SymPy.
Resolucion = tuple[str, list[tuple[str, str]]]


def _tex(expr: SymPyExpr) -> str:
    return str(sp.latex(expr, ln_notation=True, inv_trig_style="full"))


def _primitiva_real(h: SymPyExpr, var: SymPyExpr, a: SymPyExpr, b: SymPyExpr) -> SymPyExpr:
    """Primitiva de ``h`` con cada ``ln u`` escrito como ``ln(−u)`` si ``u < 0`` en ``(a, b)``."""
    medio = (a + b) / 2

    def real(u: SymPyExpr) -> SymPyExpr:
        v = u.subs(var, medio)
        return sp.log(-u) if v.is_real and v.is_negative else sp.log(u)

    return sp.integrate(h, var).replace(sp.log, real)


def _barrow_tex(F: SymPyExpr, var: SymPyExpr, a: SymPyExpr, b: SymPyExpr) -> str:
    fa, fb = (sp.simplify(F.subs(var, x)) for x in (a, b))
    return rf"{_tex(fb)} - \left({_tex(fa)}\right)"


def resolver_definida(g_serialized: str, variable: str, a_srepr: str, b_srepr: str) -> Resolucion:
    """Primitiva, regla de Barrow y valor exacto de ``∫_a^b g`` (ya comprobada bien planteada)."""
    g, a, b = sp.sympify(g_serialized), sp.sympify(a_srepr), sp.sympify(b_srepr)
    var = _variable(g, variable)
    F = _primitiva_real(g, var, a, b)
    pasos = [
        (_tex(F), "Una primitiva del integrando."),
        (_barrow_tex(F, var, a, b), "Regla de Barrow: extremo superior menos extremo inferior."),
    ]
    return _tex(sp.simplify(sp.integrate(g, (var, a, b)))), pasos


def resolver_recinto(
    f_serialized: str,
    g_serialized: str,
    variable: str,
    intervalo_desc: tuple[Any, ...] | None,
    volumen: bool,
) -> Resolucion:
    """Solución exacta y pasos del área o el volumen de un recinto (ver ``recinto``).

    Raises:
        ValueError: si el recinto no está bien planteado o SymPy no puede decidirlo.
    """
    r = _calcular_recinto(f_serialized, g_serialized, variable, intervalo_desc, volumen)
    a, b = r.puntos[0], r.puntos[-1]
    h = r.h
    signos = {_signo(v) for v in r.trozos}
    if signos == {-1}:
        h = -h
    h = sp.expand(h)
    F = _primitiva_real(h, r.var, a, b)

    if intervalo_desc is None:
        pasos = [(_tex(c), "Las curvas se cortan en este valor de $x$.") for c in r.cortes]
    else:
        pasos = [
            (_tex(c), "Dentro del intervalo, las curvas se cortan en este valor de $x$.")
            for c in r.puntos[1:-1]
        ]
    if volumen:
        que = "Función que se integra: diferencia de los cuadrados de las curvas."
    elif len(signos) == 1:
        que = "Función que se integra: curva de arriba menos curva de abajo."
    else:
        que = "Función que se integra: diferencia de las dos curvas."
    pasos += [(_tex(h), que), (_tex(F), "Una primitiva suya.")]

    falta_pi = " Falta multiplicar por $\\pi$." if volumen else ""
    varios = len(r.trozos) > 1
    for i, (p, q, v) in enumerate(zip(r.puntos, r.puntos[1:], r.trozos, strict=False), 1):
        integral = rf"\int_{{{_tex(p)}}}^{{{_tex(q)}}} \left({_tex(h)}\right)\,d{_tex(r.var)}"
        if varios:
            pasos.append((integral, f"Integral en el trozo {i}."))
            pasos.append((_tex(sp.Abs(v)), f"Valor absoluto de la integral del trozo {i}."))
        else:
            pasos.append((integral, "Integral entre los extremos del recinto."))
            pasos.append((_barrow_tex(F, r.var, p, q), f"Regla de Barrow.{falta_pi}"))
    if varios:
        pasos.append((_tex(r.suma), f"Suma de todos los trozos.{falta_pi}"))
    return _tex(r.total), pasos


def analizar_funcion(
    f_serialized: str, variable: str
) -> tuple[dict[str, str], list[Expresion], list[str]]:
    """Estudio completo de ``f`` (dominio, cortes, asíntotas, monotonía, curvatura).

    Exige que ``f``, ``f'`` y ``f''`` sean continuas en todo el dominio, que el dominio
    sea una unión finita de intervalos y que los ceros de ``f``, ``f'`` y ``f''`` sean
    finitos: así el signo de ``f'`` y ``f''`` en cada tramo es exacto. Los extremos y
    puntos de inflexión son interiores (cambio de signo a ambos lados).

    Returns:
        Diccionario de ``srepr``: ``dominio``, ``f``, ``f1``, ``f2``, ``cortes_x`` (ceros
        de ``f``), ``corte_y``, ``f1_pos``, ``f1_neg``, ``f1_ceros``, ``f2_pos``,
        ``f2_neg``, ``f2_ceros``, ``maximos``, ``minimos``, ``inflexiones``,
        ``asintotas_v``, ``asintotas_h`` y ``asintotas_o`` (pares ``(m, n)``); ``f``,
        ``f'`` y ``f''`` descritas; y los ``srepr`` de los números que un paso puede
        citar.

    Raises:
        ValueError: si algo de lo anterior no se puede calcular.
    """
    f = sp.sympify(f_serialized)
    var = _variable(f, variable)
    try:
        dominio = continuous_domain(f, var, sp.S.Reals)
    except NotImplementedError as e:
        raise ValueError("dominio no calculable") from e
    componentes = _componentes(dominio)
    f1 = sp.diff(f, var)
    f2 = sp.diff(f1, var)
    for g, nombre in ((f1, "f'"), (f2, "f''")):
        if continuous_domain(g, var, dominio) != dominio:
            raise ValueError(f"{nombre} no es continua en todo el dominio")
    ceros_f = _ceros(f, var, dominio)
    ceros_f1 = _ceros(f1, var, dominio)
    ceros_f2 = _ceros(f2, var, dominio)
    tramos_f1 = _tramos(f1, var, dominio, ceros_f1)
    tramos_f2 = _tramos(f2, var, dominio, ceros_f2)
    cambios_f1 = _cambios_de_signo(f, var, ceros_f1, tramos_f1)
    cambios_f2 = _cambios_de_signo(f, var, ceros_f2, tramos_f2)
    inflexiones = cambios_f2.get((1, -1), []) + cambios_f2.get((-1, 1), [])

    numeros: list[SymPyExpr] = [*ceros_f, *ceros_f1, *ceros_f2]
    corte_y: list[tuple[SymPyExpr, SymPyExpr]] = []
    if dominio.contains(0) is sp.true:
        corte_y.append((sp.Integer(0), sp.simplify(f.xreplace({var: 0}))))
    for c in ceros_f1:
        numeros += [sp.simplify(f.xreplace({var: c})), sp.simplify(f2.xreplace({var: c}))]
    numeros += [v for _, v in inflexiones] + [v for _, v in corte_y]

    verticales: list[SymPyExpr] = []
    for c in componentes:
        for extremo, lado in ((c.start, "+"), (c.end, "-")):
            if extremo in (sp.oo, -sp.oo):
                continue
            lim = _limite(f, var, extremo, lado)
            if _es_finito(lim):
                numeros.append(lim)
            elif lim in (sp.oo, -sp.oo) and extremo not in verticales:
                verticales.append(extremo)
            numeros.append(extremo)

    horizontales: list[SymPyExpr] = []
    oblicuas: list[tuple[SymPyExpr, SymPyExpr]] = []
    for infinito, lado, acotado in ((sp.oo, "-", dominio.sup), (-sp.oo, "+", dominio.inf)):
        if acotado != infinito:
            continue
        lim = _limite(f, var, infinito, lado)
        if isinstance(lim, sp.AccumBounds):
            continue
        if _es_finito(lim):
            numeros.append(lim)
            if not any(_iguales_num(lim, h) for h in horizontales):
                horizontales.append(lim)
            continue
        m = _limite(f / var, var, infinito, lado)
        if not _es_finito(m) or _signo(m) == 0:
            continue
        n = _limite(f - m * var, var, infinito, lado)
        if not _es_finito(n):
            continue
        numeros += [m, n]
        if not any(_iguales_num(m, a) and _iguales_num(n, b) for a, b in oblicuas):
            oblicuas.append((m, n))

    def puntos(ps: list[tuple[SymPyExpr, SymPyExpr]]) -> str:
        return _serializar(sp.FiniteSet(*(sp.Tuple(a, b) for a, b in ps)))

    def numeros_srepr(ns: list[SymPyExpr]) -> str:
        return _serializar(sp.Tuple(*ns))

    analisis = {
        "dominio": _serializar(dominio),
        "f": _serializar(f),
        "f1": _serializar(f1),
        "f2": _serializar(f2),
        "cortes_x": puntos([(c, sp.Integer(0)) for c in ceros_f]),
        "corte_y": puntos(corte_y),
        "f1_pos": _serializar(_union(tramos_f1, 1)),
        "f1_neg": _serializar(_union(tramos_f1, -1)),
        "f1_ceros": _serializar(sp.FiniteSet(*ceros_f1)),
        "f2_pos": _serializar(_union(tramos_f2, 1)),
        "f2_neg": _serializar(_union(tramos_f2, -1)),
        "f2_ceros": _serializar(sp.FiniteSet(*ceros_f2)),
        "maximos": puntos(cambios_f1.get((1, -1), [])),
        "minimos": puntos(cambios_f1.get((-1, 1), [])),
        "inflexiones": puntos(inflexiones),
        "asintotas_v": numeros_srepr(verticales),
        "asintotas_h": numeros_srepr(horizontales),
        "asintotas_o": puntos(oblicuas),
    }
    return (
        analisis,
        [_describir(f), _describir(f1), _describir(f2)],
        [_serializar(n) for n in numeros],
    )


def _mismos_puntos(afirmados: Any, reales: Any) -> bool:
    """Mismo conjunto de puntos (o de números), con igualdad exacta coordenada a coordenada."""
    a = [p if isinstance(p, sp.Tuple) else sp.Tuple(p) for p in afirmados]
    r = [p if isinstance(p, sp.Tuple) else sp.Tuple(p) for p in reales]
    if len(a) != len(r):
        return False
    libres = list(r)
    for p in a:
        par = next(
            (
                q
                for q in libres
                if len(q) == len(p) and all(_iguales_num(u, v) for u, v in zip(p, q, strict=True))
            ),
            None,
        )
        if par is None:
            return False
        libres.remove(par)
    return True


def _subconjunto(a: Any, b: Any) -> bool:
    """``a ⊆ b``. Raises ValueError si SymPy no lo puede decidir."""
    decision = a.is_subset(b)
    if decision is None:
        decision = sp.Complement(a, b).is_empty
    if decision is None:
        raise ValueError(f"no se puede comparar {a} con {b}")
    return bool(decision)


#: Afirmación de intervalos → (conjunto donde el signo es estricto, ceros que se toleran).
_INTERVALOS = {
    "crecimiento": ("f1_pos", "f1_ceros"),
    "decrecimiento": ("f1_neg", "f1_ceros"),
    "convexidad": ("f2_pos", "f2_ceros"),
    "concavidad": ("f2_neg", "f2_ceros"),
}

#: Afirmación de puntos o valores → clave del análisis.
_PUNTOS = {
    "corte_eje_x": "cortes_x",
    "corte_eje_y": "corte_y",
    "maximo": "maximos",
    "minimo": "minimos",
    "punto_inflexion": "inflexiones",
    "asintota_vertical": "asintotas_v",
    "asintota_horizontal": "asintotas_h",
    "asintota_oblicua": "asintotas_o",
}


def comprobar_afirmacion(analisis: dict[str, str], tipo: str, afirmado: tuple[Any, ...]) -> bool:
    """¿Es ``afirmado`` la respuesta completa y correcta para ``tipo``?

    * ``dominio``: el mismo conjunto.
    * Intervalos (crecimiento…): ``S ⊆ C ⊆ S ∪ Z``, con ``S`` donde ``f'`` (o ``f''``)
      tiene el signo estricto y ``Z`` sus ceros: se admiten extremos cerrados.
    * Puntos y asíntotas: el mismo conjunto, coordenada a coordenada.

    ``afirmado`` es un ``Conjunto`` (``construir_conjunto``) en los tipos de conjunto y,
    en los de puntos y asíntotas, una tupla de puntos, cada uno una tupla de ``srepr``
    (``(a, b)``, ``(a,)`` o ``(m, n)``).

    Raises:
        ValueError: si el tipo no existe o SymPy no puede decidir.
    """
    if tipo in _PUNTOS:
        puntos = [sp.Tuple(*(sp.sympify(s) for s in p)) for p in afirmado]
        return _mismos_puntos(puntos, sp.sympify(analisis[_PUNTOS[tipo]]))
    afirmado = construir_conjunto(afirmado)
    if tipo == "dominio":
        dominio = sp.sympify(analisis["dominio"])
        return _subconjunto(afirmado, dominio) and _subconjunto(dominio, afirmado)
    if tipo in _INTERVALOS:
        estricto, ceros = (sp.sympify(analisis[k]) for k in _INTERVALOS[tipo])
        return _subconjunto(estricto, afirmado) and _subconjunto(
            afirmado, sp.Union(estricto, ceros)
        )
    raise ValueError(f"tipo de afirmación desconocido: {tipo}")


def indice_igual(expr_serialized: str, candidatos_serialized: list[str]) -> int | None:
    """Índice del primer candidato numéricamente igual (exacto) a ``expr``, o ``None``."""
    expr = sp.sympify(expr_serialized)
    for i, c in enumerate(candidatos_serialized):
        if _iguales_num(expr, sp.sympify(c)):
            return i
    return None


def evaluar(expr_serialized: str) -> str:
    """``doit()`` de ``expr``. Raises ValueError si queda algo sin evaluar."""
    v = sp.sympify(expr_serialized).doit()
    if v.has(sp.Limit, sp.Integral, sp.Derivative, *_RAROS):
        raise ValueError(f"no se puede evaluar: {sp.sstr(v)}")
    return _serializar(v)


def testigo_distintas(a_serialized: str, b_serialized: str) -> bool:
    """¿Hay un punto donde ``a`` y ``b`` valen números reales finitos distintos?

    Es una prueba positiva de que no son equivalentes (un ``False`` no prueba nada).
    Con valores sin variables, ±∞ cuenta como valor (límites infinitos).
    """
    a = sp.sympify(a_serialized).doit()
    b = sp.sympify(b_serialized).doit()
    variables = sorted(a.free_symbols | b.free_symbols, key=lambda s: s.name)
    if not variables:
        validos = all(
            v in (sp.oo, -sp.oo) or (not v.has(*_RAROS) and v.is_real is True) for v in (a, b)
        )
        if not validos:
            return False
        if a in (sp.oo, -sp.oo) or b in (sp.oo, -sp.oo):
            return bool(a != b)
    for i in range(len(_PRUEBAS)):
        sustitucion = {v: _PRUEBAS[(i + 3 * j) % len(_PRUEBAS)] for j, v in enumerate(variables)}
        va = a.xreplace(sustitucion).evalf(30)
        vb = b.xreplace(sustitucion).evalf(30)
        if not all(v.is_Number and v.is_real and v.is_finite for v in (va, vb)):
            continue
        if abs(va - vb) > sp.Float("1e-12") * (1 + abs(va) + abs(vb)):
            return True
    return False


def construir_conjunto(desc: tuple[Any, ...]) -> Any:
    """Construye el ``Set`` que describe ``desc`` (ver ``documents.notation.Conjunto``).

    Formas: ``("vacio",)``, ``("reales",)``, ``("finito", (s, …))``,
    ``("intervalo", a, b, abierto_izq, abierto_der)``, ``("menos", A, B)``,
    ``("union", (A, …))`` e ``("interseccion", (A, …))``; ``s``, ``a``, ``b`` son ``srepr``.
    Se construye aquí, en el proceso de trabajo, porque ordenar o unir números que vienen
    del LLM puede costar mucho.

    Raises:
        ValueError: si un intervalo está vacío o mal ordenado, un extremo infinito va
            cerrado o la forma no existe.
    """
    forma = desc[0]
    if forma == "vacio":
        return sp.S.EmptySet
    if forma == "reales":
        return sp.S.Reals
    if forma == "finito":
        return sp.FiniteSet(*(sp.sympify(s) for s in desc[1]))
    if forma == "intervalo":
        a, b = sp.sympify(desc[1]), sp.sympify(desc[2])
        abierto_izq, abierto_der = bool(desc[3]), bool(desc[4])
        if (a == -sp.oo and not abierto_izq) or (b == sp.oo and not abierto_der):
            raise ValueError("un extremo infinito va siempre abierto")
        if _signo(b - a) <= 0:
            raise ValueError(f"intervalo vacío o mal ordenado: ({sp.sstr(a)}, {sp.sstr(b)})")
        return sp.Interval(a, b, abierto_izq, abierto_der)
    if forma == "menos":
        return sp.Complement(construir_conjunto(desc[1]), construir_conjunto(desc[2]))
    if forma == "union":
        return sp.Union(*(construir_conjunto(d) for d in desc[1]))
    if forma == "interseccion":
        return sp.Intersection(*(construir_conjunto(d) for d in desc[1]))
    raise ValueError(f"conjunto desconocido: {forma}")


def recta_oblicua(expr_serialized: str, variable: str) -> tuple[str, str]:
    """``mx + n`` → ``(m, n)`` serializados, con ``m ≠ 0`` y ambos números reales.

    Raises:
        ValueError: si la expresión no es una recta no horizontal en ``variable``.
    """
    expr = sp.sympify(expr_serialized)
    var = _variable(expr, variable)
    if not expr.free_symbols <= {var} or expr.has(sp.Limit, sp.Integral, sp.Derivative):
        raise ValueError("no es una recta en la variable")
    recta = sp.expand(expr)
    m = sp.diff(recta, var)
    n = sp.expand(recta - m * var)
    for coef in (m, n):
        if coef.free_symbols or coef.has(*_RAROS, sp.oo, -sp.oo) or coef.is_real is not True:
            raise ValueError("no es una recta mx + n")
    if _signo(m) == 0:
        raise ValueError("pendiente nula")
    return _serializar(m), _serializar(n)


#: Operaciones sin evaluar que la anti-copia compara por su cuerpo (sin lateralidad).
_ENVOLTORIOS = (sp.Limit, sp.Integral, sp.Derivative)


def estructura_canonica(expr_serialized: str) -> str:
    """Árbol de ``expr`` sin constantes, para la anti-copia (spec 03 §A9 regla 2).

    Se expande y se lee cada sumando como ``coeficiente·término``: el coeficiente (con su
    signo, también ``1`` implícito) y todo número son un mismo comodín ``K``. Las
    variables se renombran ``_0``, ``_1``… por orden alfabético; los sumandos y factores
    se ordenan. De un límite se ignora la lateralidad, pero ``±\\infty`` no es un número
    más (``x \\to 0`` y ``x \\to \\infty`` son distintos). Así ``x^2+3x``, ``x^2-5x``,
    ``2x^2+x`` y ``t^2+3t`` dan la misma estructura, y ``e^{2x}\\cos x`` otra.
    """
    expr = sp.sympify(expr_serialized)
    nombres = sorted({s.name for s in expr.atoms(sp.Symbol)} - {"+", "-", "+-"})
    renombrar = {n: f"_{i}" for i, n in enumerate(nombres)}

    def termino(e: SymPyExpr) -> str:
        if e in (sp.oo, -sp.oo, sp.zoo):  # un punto infinito no es una constante más
            return str(e)
        coef, resto = e.as_coeff_Mul()
        del coef  # cualquier número (y signo) es el comodín
        if resto.is_Number or resto == 1:
            return "K"
        return f"K*{nucleo(resto)}"

    def nucleo(e: SymPyExpr) -> str:
        if e in (sp.oo, -sp.oo, sp.zoo):
            return str(e)
        if e.is_Number:
            return "K"
        if isinstance(e, sp.Symbol):
            return str(renombrar.get(e.name, e.name))
        if isinstance(e, sp.Add):
            return "Add(" + ",".join(sorted(termino(t) for t in e.args)) + ")"
        if isinstance(e, sp.Mul):
            factores = sorted(nucleo(f) for f in e.args if not f.is_Number)
            return factores[0] if len(factores) == 1 else "Mul(" + ",".join(factores) + ")"
        if isinstance(e, sp.Limit):
            cuerpo, var, punto = e.args[0], e.args[1], e.args[2]
            return f"Limit({termino(sp.expand(cuerpo))},{nucleo(var)},{termino(punto)})"
        if isinstance(e, _ENVOLTORIOS):
            resto = ",".join(nucleo(a) for a in e.args[1:])
            return f"{type(e).__name__}({termino(sp.expand(e.args[0]))},{resto})"
        if isinstance(e, sp.Tuple):
            return "(" + ",".join(nucleo(a) for a in e.args) + ")"
        if not e.args:
            return str(e)  # constantes con nombre: pi, E
        return f"{type(e).__name__}(" + ",".join(termino(a) for a in e.args) + ")"

    if isinstance(expr, _ENVOLTORIOS):
        return nucleo(expr)
    return termino(sp.expand(expr))
