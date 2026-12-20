"""Verificación de ejercicios generados con SymPy como oráculo (spec 03 §A4, RN-10, P1).

El LLM propone; SymPy decide. Ante la duda se rechaza: un falso "verificado" pone un
resultado erróneo delante de la alumna, un falso rechazo solo cuesta un reintento.

Convención de LaTeX (los prompts de generación deben seguirla)
-------------------------------------------------------------
Todo campo verificable (``objetivo_latex``, ``solucion_latex`` y ``pasos[i].latex``) es una
única expresión que entiende ``latex2sympy2``: sin ``=`` encadenados, con funciones en
notación estándar (``\\sin``, ``\\tan``, ``\\ln``, ``e^{x}``…), una sola variable libre.

* ``calculo_limite``: objetivo ``\\lim_{x \\to a} f(x)``. ``a`` puede ser un número,
  ``\\infty`` o ``-\\infty``. Laterales con ``a^{+}`` / ``a^{-}`` (``a^+`` también vale).
  Sin signo, el límite es **bilateral** (``latex2sympy2`` lo leería por la derecha: aquí
  se corrige). La solución es el valor (``4``, ``\\infty``, ``-\\infty``). Cada paso es o
  bien otro ``\\lim_{x \\to a} g(x)``, o bien una expresión ``g(x)`` (se toma su límite en
  el mismo punto) o bien un valor; su límite debe ser el del objetivo.
  Se exige indeterminación: si sustituir ``x = a`` ya da un número finito, el ejercicio
  no está bien planteado.
* ``derivar_funcion``: objetivo es la función ``f(x)`` a secas (``\\sin(x^2)``, sin
  ``f(x) =`` ni ``\\frac{d}{dx}``). Solución y pasos: expresiones equivalentes a ``f'(x)``.
* ``calcular_integral``: objetivo ``\\int g(x)\\,dx``. Solución: una primitiva, con
  ``+ C`` opcional. Cada paso: una expresión cuya derivada es ``g(x)`` (puede contener
  ``\\int`` sin resolver, p. ej. ``x e^{x} - \\int e^{x} dx`` en partes).
* ``integral_definida``: objetivo ``\\int_{a}^{b} g(x)\\,dx`` con ``a``, ``b`` números
  finitos. Solución: el valor exacto. Pasos: o una primitiva en ``x`` (se comprueba como en
  ``calcular_integral``; ``\\left[F(x)\\right]_a^b`` se lee como ``F(x)``) o un número
  (evaluación de Barrow), que debe valer lo mismo que la integral.

``CheckResult.paso_indice`` es el índice (desde 0) en ``EjercicioGenerado.pasos``.

Cada llamada a SymPy va envuelta en ``asyncio.wait_for(…, timeout_s)``: un timeout es un
check fallido con "timeout" en el detalle, nunca una excepción ni un turno colgado.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Literal, TypeVar

import structlog
import sympy as sp
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success
from sympy.calculus.util import continuous_domain

from mathtutor.agent.tools.protocols import (
    DiffRequest,
    EqualsRequest,
    IntegrateRequest,
    LimitRequest,
    ParseLatexRequest,
    ParseLatexResponse,
    SimplifyRequest,
    SymPyError,
    SymPyToolProtocol,
)
from mathtutor.documents.models import EjercicioGenerado
from mathtutor.domain.entities import Ejercicio
from mathtutor.domain.value_objects import SymPyExpr

logger = structlog.get_logger(__name__)

T = TypeVar("T")

NombreCheck = Literal["bien_planteado", "solucion", "paso", "metodo_bachillerato", "anticopia"]
Direccion = Literal["+", "-", "+-"]


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nombre: NombreCheck
    ok: bool
    detalle: str = ""
    paso_indice: int | None = None


class VerificacionEjercicio(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verificado: bool
    checks: list[CheckResult]


#: Funciones que delatan una primitiva no elemental (fuera de Bachillerato).
_NO_ELEMENTALES = frozenset(
    {
        "erf",
        "erfc",
        "erfi",
        "erf2",
        "Si",
        "Ci",
        "Shi",
        "Chi",
        "li",
        "Li",
        "Ei",
        "expint",
        "E1",
        "gamma",
        "uppergamma",
        "lowergamma",
        "loggamma",
        "polygamma",
        "fresnels",
        "fresnelc",
        "polylog",
        "lerchphi",
        "zeta",
        "hyper",
        "meijerg",
        "LambertW",
        "elliptic_e",
        "elliptic_f",
        "elliptic_k",
        "elliptic_pi",
        "besselj",
        "bessely",
        "Piecewise",
    }
)

#: Funciones con puntos no derivables dentro de su dominio.
_NO_DERIVABLES = frozenset(
    {"Abs", "sign", "floor", "ceiling", "frac", "Piecewise", "Heaviside", "DiracDelta"}
    | {"Max", "Min"}
)

_SIN_EVALUAR = (sp.Limit, sp.Integral, sp.Derivative)

#: ``\lim_{x \to 0^+}`` → ``\lim_{x \to 0^{+}}`` (``latex2sympy2`` solo acepta la forma con llaves).
_SIGNO_SIN_LLAVES = re.compile(r"\^\s*([+-])(?=\s*(?:\}|\\|$))")
_SUBINDICE_LIM = re.compile(r"\\lim(?:\\limits)?\s*_\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
_SIGNO_LATERAL = re.compile(r"\^\s*\{?\s*([+-])\s*\}?\s*$")


# ── Resultados de check ────────────────────────────────────────────────


def _check(
    nombre: NombreCheck, resultado: Result[None, str], paso_indice: int | None = None
) -> CheckResult:
    if isinstance(resultado, Failure):
        return CheckResult(
            nombre=nombre, ok=False, detalle=resultado.failure(), paso_indice=paso_indice
        )
    return CheckResult(nombre=nombre, ok=True, paso_indice=paso_indice)


def _mal_planteado(detalle: str) -> list[CheckResult]:
    return [CheckResult(nombre="bien_planteado", ok=False, detalle=detalle)]


# ── Utilidades simbólicas locales (baratas, sin cálculo pesado) ───────


def _funciones(expr: SymPyExpr) -> set[str]:
    nombres = {type(f).__name__ for f in expr.atoms(sp.Function)}
    if expr.has(sp.Piecewise):
        nombres.add("Piecewise")
    return nombres


def _es_numero_finito(expr: SymPyExpr) -> bool:
    return bool(
        isinstance(expr, sp.Expr)
        and not expr.free_symbols
        and not expr.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.AccumBounds, *_SIN_EVALUAR)
        and expr.is_finite is True
    )


def _valor_de_limite_valido(expr: SymPyExpr) -> bool:
    if expr in (sp.oo, -sp.oo):
        return True
    return _es_numero_finito(expr)


def _es_infinito_o_raro(expr: SymPyExpr) -> bool:
    return bool(expr.has(sp.oo, -sp.oo, sp.zoo, sp.nan, sp.AccumBounds))


def _direccion(signo: str | None, punto: SymPyExpr) -> Direccion:
    if punto == sp.oo:
        return "-"
    if punto == -sp.oo:
        return "+"
    if signo == "+":
        return "+"
    if signo == "-":
        return "-"
    return "+-"


def _signo_lateral(latex: str) -> Result[str | None, str]:
    """Signo lateral común a todos los ``\\lim`` del LaTeX (``None`` = bilateral)."""
    signos: set[str | None] = set()
    for sub in _SUBINDICE_LIM.findall(_SIGNO_SIN_LLAVES.sub(r"^{\1}", latex)):
        m = _SIGNO_LATERAL.search(sub)
        signos.add(m.group(1) if m else None)
    if len(signos) > 1:
        return Failure("límites con lateralidades distintas en la misma expresión")
    return Success(next(iter(signos), None))


def _fijar_direccion(expr: SymPyExpr, latex: str) -> Result[SymPyExpr, str]:
    """Sustituye la dirección que pone ``latex2sympy2`` (siempre ``+``) por la del LaTeX."""
    if not expr.has(sp.Limit):
        return Success(expr)
    signo = _signo_lateral(latex)
    if isinstance(signo, Failure):
        return Failure(signo.failure())
    s = signo.unwrap()
    return Success(
        expr.replace(
            lambda e: isinstance(e, sp.Limit),
            lambda e: sp.Limit(e.args[0], e.args[1], e.args[2], dir=_direccion(s, e.args[2])),
        )
    )


# ── Oráculo con timeout ────────────────────────────────────────────────


class _Oraculo:
    """Envuelve ``SymPyToolProtocol``: timeout real por llamada y errores como texto."""

    def __init__(self, sympy: SymPyToolProtocol, timeout_s: float) -> None:
        self._sympy = sympy
        self._timeout = timeout_s

    def _timeout_msg(self, op: str) -> str:
        return f"timeout de SymPy ({self._timeout:g} s) en {op}"

    async def _llamar(self, op: str, llamada: Awaitable[Result[T, SymPyError]]) -> Result[T, str]:
        try:
            resultado = await asyncio.wait_for(llamada, self._timeout)
        except TimeoutError:
            logger.warning("sympy_timeout", operacion=op, timeout_s=self._timeout)
            return Failure(self._timeout_msg(op))
        if isinstance(resultado, Failure):
            err = resultado.failure()
            if err.code == "TIMEOUT":
                return Failure(self._timeout_msg(op))
            return Failure(f"{op}: {err.message}")
        return Success(resultado.unwrap())

    async def local(self, op: str, fn: Callable[[], T]) -> Result[T, str]:
        """Cálculo SymPy local en un hilo, con el mismo timeout."""
        try:
            return Success(await asyncio.wait_for(asyncio.to_thread(fn), self._timeout))
        except TimeoutError:
            logger.warning("sympy_timeout", operacion=op, timeout_s=self._timeout)
            return Failure(self._timeout_msg(op))
        except Exception as e:  # SymPy lanza de todo; aquí es un fallo de verificación
            return Failure(f"{op}: {e}")

    async def _expr(
        self, op: str, llamada: Awaitable[Result[ParseLatexResponse, SymPyError]]
    ) -> Result[SymPyExpr, str]:
        r = await self._llamar(op, llamada)
        if isinstance(r, Failure):
            return Failure(r.failure())
        return Success(sp.sympify(r.unwrap().expr_serialized))

    async def parse(self, latex: str) -> Result[SymPyExpr, str]:
        normalizado = _SIGNO_SIN_LLAVES.sub(r"^{\1}", latex)
        r = await self._expr(
            "parse_latex", self._sympy.parse_latex(ParseLatexRequest(latex=normalizado))
        )
        if isinstance(r, Failure):
            return Failure(f"LaTeX no interpretable ({latex!r}): {r.failure()}")
        expr = r.unwrap()
        if not isinstance(expr, sp.Expr):
            return Failure(f"no es una expresión (¿un '=' o un conjunto?): {latex!r}")
        return _fijar_direccion(expr, normalizado)

    async def diff(self, expr: SymPyExpr, var: SymPyExpr) -> Result[SymPyExpr, str]:
        req = DiffRequest(expr_serialized=sp.srepr(expr), variable=str(var))
        return await self._expr("diff", self._sympy.diff(req))

    async def integrate(
        self,
        expr: SymPyExpr,
        var: SymPyExpr,
        limites: tuple[SymPyExpr, SymPyExpr] | None = None,
    ) -> Result[SymPyExpr, str]:
        req = IntegrateRequest(
            expr_serialized=sp.srepr(expr),
            variable=str(var),
            limits=(sp.srepr(limites[0]), sp.srepr(limites[1])) if limites else None,
        )
        return await self._expr("integrate", self._sympy.integrate(req))

    async def limit(
        self, expr: SymPyExpr, var: SymPyExpr, punto: SymPyExpr, direccion: Direccion
    ) -> Result[SymPyExpr, str]:
        req = LimitRequest(
            expr_serialized=sp.srepr(expr),
            variable=str(var),
            point=sp.srepr(punto),
            dir=direccion,
        )
        return await self._expr("limit", self._sympy.limit(req))

    async def simplify(self, expr: SymPyExpr) -> Result[SymPyExpr, str]:
        req = SimplifyRequest(expr_serialized=sp.srepr(expr))
        return await self._expr("simplify", self._sympy.simplify(req))

    async def iguales(self, a: SymPyExpr, b: SymPyExpr) -> Result[bool, str]:
        """``a ≡ b``. Con infinitos o valores raros, solo igualdad estructural."""
        if _es_infinito_o_raro(a) or _es_infinito_o_raro(b):
            return Success(bool(a == b) and not a.has(sp.nan, sp.zoo, sp.AccumBounds))
        req = EqualsRequest(
            expr1_serialized=sp.srepr(a), expr2_serialized=sp.srepr(b), method="symbolic"
        )
        r = await self._llamar("equals", self._sympy.equals(req))
        if isinstance(r, Failure):
            return Failure(r.failure())
        return Success(r.unwrap().are_equal)


async def _comparar(o: _Oraculo, a: SymPyExpr, b: SymPyExpr, que: str) -> Result[None, str]:
    r = await o.iguales(a, b)
    if isinstance(r, Failure):
        return Failure(r.failure())
    if not r.unwrap():
        return Failure(f"{que}: {sp.sstr(a)} no equivale a {sp.sstr(b)}")
    return Success(None)


def _variables_permitidas(expr: SymPyExpr, permitidas: set[SymPyExpr]) -> Result[None, str]:
    extra = expr.free_symbols - permitidas
    if extra:
        nombres = ", ".join(sorted(str(s) for s in extra))
        return Failure(f"variables no esperadas: {nombres}")
    return Success(None)


# ── calculo_limite ─────────────────────────────────────────────────────


async def _paso_limite(
    o: _Oraculo, latex: str, var: SymPyExpr, punto: SymPyExpr, d: Direccion, valor: SymPyExpr
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    paso = r.unwrap()
    permitido = _variables_permitidas(paso, {var})
    if isinstance(permitido, Failure):
        return permitido
    v = await (o.limit(paso, var, punto, d) if var in paso.free_symbols else o.simplify(paso))
    if isinstance(v, Failure):
        return Failure(v.failure())
    return await _comparar(o, v.unwrap(), valor, "el paso no tiene el mismo límite")


async def _verificar_limite(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return _mal_planteado(r.failure())
    obj = r.unwrap()
    if not isinstance(obj, sp.Limit):
        return _mal_planteado("el objetivo debe ser \\lim_{x \\to a} f(x)")
    f, var, punto, d = obj.args[0], obj.args[1], obj.args[2], str(obj.args[3])
    direccion: Direccion = "+" if d == "+" else "-" if d == "-" else "+-"
    if f.free_symbols != {var} or f.has(*_SIN_EVALUAR):
        return _mal_planteado(f"f(x) debe depender solo de {var} y no anidar límites/integrales")
    if punto.free_symbols or not (_es_numero_finito(punto) or punto in (sp.oo, -sp.oo)):
        return _mal_planteado(f"punto del límite no válido: {sp.sstr(punto)}")

    valor_r = await o.limit(f, var, punto, direccion)
    if isinstance(valor_r, Failure):
        return _mal_planteado(f"el límite no se puede calcular: {valor_r.failure()}")
    valor = valor_r.unwrap()
    if not _valor_de_limite_valido(valor):
        return _mal_planteado(f"el límite no existe (SymPy da {sp.sstr(valor)})")

    sustituido = f.xreplace({var: punto})
    if _es_numero_finito(sustituido):
        return _mal_planteado(
            f"sustitución directa da {sp.sstr(sustituido)}: no hay indeterminación que resolver"
        )

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    sol = await o.parse(ej.solucion_latex)
    if isinstance(sol, Failure):
        checks.append(_check("solucion", Failure(sol.failure())))
    else:
        s = sol.unwrap()
        sin_vars = _variables_permitidas(s, set())
        checks.append(
            _check(
                "solucion",
                sin_vars
                if isinstance(sin_vars, Failure)
                else await _comparar(o, s, valor, "la solución no es el límite"),
            )
        )
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check("paso", await _paso_limite(o, paso.latex, var, punto, direccion, valor), i)
        )
    return checks


# ── derivar_funcion ────────────────────────────────────────────────────


async def _equivale_a(
    o: _Oraculo, latex: str, objetivo: SymPyExpr, var: SymPyExpr, que: str
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    expr = r.unwrap()
    permitido = _variables_permitidas(expr, {var})
    if isinstance(permitido, Failure):
        return permitido
    return await _comparar(o, expr, objetivo, que)


async def _verificar_derivada(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return _mal_planteado(r.failure())
    f = r.unwrap()
    if f.has(*_SIN_EVALUAR) or f.atoms(sp.core.function.AppliedUndef):
        return _mal_planteado("el objetivo debe ser la función a derivar, sin d/dx ni f(x) =")
    if len(f.free_symbols) != 1:
        return _mal_planteado("la función debe tener exactamente una variable")
    (var,) = f.free_symbols
    no_derivables = _funciones(f) & _NO_DERIVABLES
    if no_derivables:
        return _mal_planteado(
            f"función con puntos no derivables: {', '.join(sorted(no_derivables))}"
        )
    d = await o.diff(f, var)
    if isinstance(d, Failure):
        return _mal_planteado(d.failure())
    derivada = d.unwrap()
    if derivada.has(sp.Derivative):
        return _mal_planteado("SymPy no puede derivar la función")

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(
        _check(
            "solucion",
            await _equivale_a(o, ej.solucion_latex, derivada, var, "la solución no es f'"),
        )
    )
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check(
                "paso",
                await _equivale_a(o, paso.latex, derivada, var, "el paso no equivale a f'"),
                i,
            )
        )
    return checks


# ── calcular_integral / integral_definida ──────────────────────────────

_C = sp.Symbol("C")


async def _es_primitiva(
    o: _Oraculo, expr: SymPyExpr, integrando: SymPyExpr, var: SymPyExpr
) -> Result[None, str]:
    """``d/dx expr ≡ integrando`` (primitiva salvo constante ``C``)."""
    permitido = _variables_permitidas(expr, {var, _C})
    if isinstance(permitido, Failure):
        return permitido
    d = await o.diff(expr, var)
    if isinstance(d, Failure):
        return Failure(d.failure())
    return await _comparar(o, d.unwrap(), integrando, "su derivada no es el integrando")


def _primitiva_elemental(primitiva: SymPyExpr) -> Result[None, str]:
    if primitiva.has(sp.Integral):
        return Failure("SymPy no encuentra primitiva")
    raras = _funciones(primitiva) & _NO_ELEMENTALES
    if raras:
        return Failure(f"primitiva no elemental ({', '.join(sorted(raras))})")
    return Success(None)


def _integral(obj: SymPyExpr, definida: bool) -> Result[tuple[SymPyExpr, SymPyExpr], str]:
    forma = "\\int_{a}^{b} g(x)\\,dx" if definida else "\\int g(x)\\,dx"
    if not isinstance(obj, sp.Integral) or len(obj.limits) != 1:
        return Failure(f"el objetivo debe ser {forma}")
    limite = obj.limits[0]
    if (len(limite) == 3) != definida:
        return Failure(f"el objetivo debe ser {forma}")
    g, var = obj.function, limite[0]
    if not g.free_symbols <= {var} or g.has(*_SIN_EVALUAR):
        return Failure(f"el integrando debe depender solo de {var}")
    return Success((g, var))


async def _verificar_integral(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return _mal_planteado(r.failure())
    partes = _integral(r.unwrap(), definida=False)
    if isinstance(partes, Failure):
        return _mal_planteado(partes.failure())
    g, var = partes.unwrap()
    primitiva = await o.integrate(g, var)
    if isinstance(primitiva, Failure):
        return _mal_planteado(primitiva.failure())
    elemental = _primitiva_elemental(primitiva.unwrap())
    if isinstance(elemental, Failure):
        return _mal_planteado(elemental.failure())

    async def primitiva_de(latex: str) -> Result[None, str]:
        p = await o.parse(latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        return await _es_primitiva(o, p.unwrap(), g, var)

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await primitiva_de(ej.solucion_latex)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await primitiva_de(paso.latex), i))
    return checks


async def _bien_planteada_definida(
    ej: EjercicioGenerado, o: _Oraculo
) -> Result[tuple[SymPyExpr, SymPyExpr, SymPyExpr], str]:
    """Devuelve (integrando, variable, valor exacto) si la integral está bien planteada."""
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    obj = r.unwrap()
    partes = _integral(obj, definida=True)
    if isinstance(partes, Failure):
        return Failure(partes.failure())
    g, var = partes.unwrap()
    a, b = obj.limits[0][1], obj.limits[0][2]
    if not (_es_numero_finito(a) and _es_numero_finito(b)) or a == b:
        return Failure("los límites de integración deben ser números finitos distintos")
    if not (a.is_real and b.is_real):
        return Failure("los límites de integración deben ser reales")

    intervalo = sp.Interval(sp.Min(a, b), sp.Max(a, b))
    dominio = await o.local("continuous_domain", lambda: continuous_domain(g, var, intervalo))
    if isinstance(dominio, Failure):
        return Failure(dominio.failure())
    if dominio.unwrap() != intervalo:
        return Failure(f"el integrando no es continuo en {sp.sstr(intervalo)}")

    primitiva = await o.integrate(g, var)
    if isinstance(primitiva, Failure):
        return Failure(primitiva.failure())
    F = primitiva.unwrap()
    elemental = _primitiva_elemental(F)
    if isinstance(elemental, Failure):
        return Failure(elemental.failure())

    valor_r = await o.integrate(g, var, (a, b))
    if isinstance(valor_r, Failure):
        return Failure(valor_r.failure())
    valor = valor_r.unwrap()
    if not _es_numero_finito(valor):
        return Failure(f"la integral no tiene un valor finito (SymPy da {sp.sstr(valor)})")

    barrow = F.xreplace({var: b}) - F.xreplace({var: a})
    coherente = await _comparar(o, barrow, valor, "Barrow no coincide con la integral")
    if isinstance(coherente, Failure):
        return Failure(coherente.failure())
    return Success((g, var, valor))


async def _verificar_integral_definida(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    planteada = await _bien_planteada_definida(ej, o)
    if isinstance(planteada, Failure):
        return _mal_planteado(planteada.failure())
    g, var, valor = planteada.unwrap()

    async def valor_de(latex: str) -> Result[None, str]:
        p = await o.parse(latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        expr = p.unwrap()
        sin_vars = _variables_permitidas(expr, set())
        if isinstance(sin_vars, Failure):
            return sin_vars
        return await _comparar(o, expr, valor, "no es el valor de la integral")

    async def paso_de(latex: str) -> Result[None, str]:
        p = await o.parse(latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        expr = p.unwrap()
        if var in expr.free_symbols:
            return await _es_primitiva(o, expr, g, var)
        return await valor_de(latex)

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await valor_de(ej.solucion_latex)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await paso_de(paso.latex), i))
    return checks


# ── Punto de entrada ───────────────────────────────────────────────────


async def verificar_ejercicio(
    ej: EjercicioGenerado,
    sympy: SymPyToolProtocol,
    referencias: list[Ejercicio],
    *,
    timeout_s: float = 10.0,
) -> VerificacionEjercicio:
    """Verifica un ejercicio generado según la tabla de spec 03 §A4.

    Args:
        ej: Ejercicio propuesto por el LLM.
        sympy: Oráculo SymPy.
        referencias: Ejercicios de referencia para la anti-copia (aún sin usar).
        timeout_s: Límite por llamada a SymPy (``sympy_timeout_seconds``).

    Returns:
        ``verificado`` es ``True`` solo si hay checks y todos son ``ok``.
    """
    del referencias  # la anti-copia (A9) llega con la Tarea 3
    o = _Oraculo(sympy, timeout_s)
    if ej.tipo == "calculo_limite":
        checks = await _verificar_limite(ej, o)
    elif ej.tipo == "derivar_funcion":
        checks = await _verificar_derivada(ej, o)
    elif ej.tipo == "calcular_integral":
        checks = await _verificar_integral(ej, o)
    elif ej.tipo == "integral_definida":
        checks = await _verificar_integral_definida(ej, o)
    else:
        checks = _mal_planteado(f"tipo no soportado todavía: {ej.tipo}")
    verificado = bool(checks) and all(c.ok for c in checks)
    if not verificado:
        logger.info(
            "ejercicio_no_verificado",
            tipo=ej.tipo,
            fallos=[c.detalle for c in checks if not c.ok],
        )
    return VerificacionEjercicio(verificado=verificado, checks=checks)
