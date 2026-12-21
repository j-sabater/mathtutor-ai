"""Verificación de ejercicios generados con SymPy como oráculo (spec 03 §A4, RN-10, P1).

El LLM propone; SymPy decide. Ante la duda se rechaza: un falso "verificado" pone un
resultado erróneo delante de la alumna, un falso rechazo solo cuesta un reintento.

Convención de LaTeX (los prompts de generación deben seguirla)
-------------------------------------------------------------
Todo campo verificable (``objetivo_latex``, ``solucion_latex`` y ``pasos[i].latex``) es una
única expresión que entiende ``latex2sympy2``: sin ``=`` encadenados, con funciones en
notación estándar (``\\sin``, ``\\tan``, ``\\ln``, ``e^{x}``…), una sola variable libre.
La solución es siempre un resultado cerrado: sin ``\\lim``, ``\\int`` ni ``\\frac{d}{dx}``
por resolver (los pasos sí pueden llevarlos).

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

* ``optimizacion``: ``objetivo_latex`` es ``\\max`` o ``\\min``. ``planteamiento_latex[0]``
  es la función objetivo **ya en una variable** (``x(20-x)``, sin ``A(x) =``); el resto
  de elementos son restricciones de esa variable: un intervalo (``(0, 20)``, ``[0, 20]``,
  ``[0, 20)``) o desigualdades (``x > 0``, ``0 < x \\le 20``; ``<``, ``>``, ``\\le``,
  ``\\ge``, ``\\leq``, ``\\geq``). Sin restricciones, el dominio es ℝ. Sin planteamiento
  el ejercicio se descarta. Bien planteado: ``f`` continua en el dominio (un intervalo),
  derivable en su interior y con algún punto crítico (``f' = 0``) en él; el extremo
  absoluto se decide comparando ``f`` en los críticos y en los extremos cerrados, y con
  sus límites en los extremos abiertos (si se alcanza en varios puntos o no se alcanza,
  se descarta). Solución: el punto ``(x_0, f(x_0))``. Pasos: como en ``estudio_funcion``
  (pero un ``\\lim`` solo puede ser de ``f``).
* ``estudio_funcion``: ``objetivo_latex`` es ``f(x)`` a secas, como en
  ``derivar_funcion``. Bien planteado: dominio unión finita de intervalos, ``f'`` y
  ``f''`` continuas en todo el dominio y ceros de ``f``, ``f'``, ``f''`` finitos (las
  funciones trigonométricas, ``\\sqrt{x}`` en el borde o ``|x|`` se descartan) y límites
  en los bordes y en ``\\pm\\infty`` calculables. Hace falta al menos una afirmación. Las
  afirmaciones de un mismo tipo se **unen** y deben dar la respuesta **completa**:

  - ``dominio``, ``crecimiento``, ``decrecimiento``, ``convexidad`` (``f'' > 0``, ∪),
    ``concavidad`` (``f'' < 0``, ∩): conjuntos: intervalos ``(a, b)``, ``[a, b]``,
    ``[a, b)``, ``(-\\infty, 3)`` unidos con ``\\cup``; ``\\mathbb{R}``;
    ``\\mathbb{R} \\setminus \\{1, 2\\}``; ``\\emptyset``. Monotonía y curvatura admiten
    extremos cerrados en los ceros de ``f'``/``f''``.
  - ``corte_eje_x``, ``corte_eje_y``, ``maximo``, ``minimo``, ``punto_inflexion``: **un
    punto** ``(a, b)`` por afirmación, o ``\\emptyset`` si no hay. Máximos, mínimos e
    inflexiones son relativos e interiores (cambio de signo de ``f'`` o ``f''``).
  - ``asintota_vertical``: ``x = a``; ``asintota_horizontal``: ``y = b``;
    ``asintota_oblicua``: ``y = mx + n`` (``m ≠ 0``); una por afirmación, o
    ``\\emptyset``.

  ``solucion_latex`` puede ir vacía; si no, se comprueba como un paso. Cada paso es una
  expresión en ``x`` equivalente a ``f``, ``f'`` o ``f''``; o ``\\lim_{x \\to a} g(x)``
  con ``g ≡ f`` o ``g ≡ f/x``; o un número que sale en el estudio (ceros, críticos,
  ``f`` y ``f''`` en ellos, bordes del dominio, límites, ``m`` y ``n``).

Errores típicos (``verificar_error_tipico``): ``ejemplo_error_latex`` y
``correccion_latex`` son ``A = B`` con la misma ``A`` (``\\frac{d}{dx} \\sin(x^{2})``,
``\\lim…``, ``\\int…\\,dx`` o una expresión algebraica como ``(a+b)^{2}``). Lo correcto es
el valor de ``A`` según SymPy (en ``\\int`` indefinida, una primitiva; ``+ C`` opcional).

Semántica de Bachillerato: la variable es **real** (``\\ln|x|`` es primitiva de ``1/x``) y
las raíces de índice impar son reales (``\\sqrt[3]{-8} = -2``).

Las comprobaciones pesadas (puntos críticos, signos de ``f'``/``f''``, asíntotas) van al
proceso de trabajo (``sympy_ops``); aquí solo se lee la notación.

``CheckResult.paso_indice`` es el índice (desde 0) en ``EjercicioGenerado.pasos``.

Cada llamada a SymPy va envuelta en ``asyncio.wait_for(…, timeout_s)`` y ``Latex2SymPyTool``
la ejecuta en un proceso aparte que se mata si se pasa de tiempo: un timeout es un check
fallido con "timeout" en el detalle, nunca una excepción ni un turno colgado.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

import structlog
import sympy as sp
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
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
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.documents.models import EjercicioGenerado, ErrorTipico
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
    }
)

#: Funciones con puntos no derivables dentro de su dominio.
_NO_DERIVABLES = frozenset(
    {"Abs", "sign", "floor", "ceiling", "frac", "Piecewise", "Heaviside", "DiracDelta"}
    | {"Max", "Min"}
)

_SIN_EVALUAR = (sp.Limit, sp.Integral, sp.Derivative)

#: Expresiones que solo son iguales "a trozos": se comparan en ``x > 0`` y en ``x < 0``.
_A_TROZOS = (sp.Abs, sp.sign, sp.Piecewise)


#: Nombres que ``latex2sympy2`` usa como dirección de ``Limit`` (no son variables).
_DIRECCIONES = frozenset({"+", "-", "+-"})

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
    """Número real finito (sin variables, infinitos ni operaciones pendientes)."""
    return bool(
        isinstance(expr, sp.Expr)
        and not expr.free_symbols
        and not expr.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.AccumBounds, *_SIN_EVALUAR)
        and expr.is_finite is True
        and expr.is_real is True
    )


def _valor_de_limite_valido(expr: SymPyExpr) -> bool:
    if expr in (sp.oo, -sp.oo):
        return True
    return _es_numero_finito(expr)


def _es_infinito_o_raro(expr: SymPyExpr) -> bool:
    return bool(expr.has(sp.oo, -sp.oo, sp.zoo, sp.nan, sp.AccumBounds))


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


def _raices_reales(expr: SymPyExpr) -> SymPyExpr:
    """``x^{p/q}`` con ``q`` impar → raíz real (SymPy usa la raíz compleja principal)."""
    return expr.replace(_es_raiz_impar, lambda e: sp.real_root(e.base, e.exp.q) ** e.exp.p)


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


def _sin_abs(expr: SymPyExpr) -> SymPyExpr:
    return expr.replace(sp.Abs, lambda v: v)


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


def _variables_permitidas(expr: SymPyExpr, permitidas: set[str]) -> Result[None, str]:
    extra = {s.name for s in expr.free_symbols} - permitidas
    if extra:
        return Failure(f"variables no esperadas: {', '.join(sorted(extra))}")
    return Success(None)


def _resultado_cerrado(expr: SymPyExpr) -> Result[None, str]:
    """La solución no puede ser el propio enunciado: nada de ``\\lim``/``\\int``/``d/dx``."""
    if expr.has(*_SIN_EVALUAR):
        return Failure("la solución deja límites, derivadas o integrales sin resolver")
    return Success(None)


# ── Oráculo con timeout ────────────────────────────────────────────────


class _Oraculo:
    """Envuelve ``SymPyToolProtocol``: timeout por llamada y errores como texto."""

    def __init__(
        self, sympy: SymPyToolProtocol, timeout_s: float, runner: SymPyProcessRunner
    ) -> None:
        self._sympy = sympy
        self._timeout = timeout_s
        self._runner = runner

    def _timeout_msg(self, op: str) -> str:
        return f"timeout de SymPy ({self._timeout:g} s) en {op}"

    async def _preparar(self) -> Result[None, str]:
        """Arranca el proceso de SymPy fuera del timeout de cada operación."""
        try:
            await self._runner.iniciar()
        except Exception as e:
            return Failure(f"no arranca el proceso de SymPy: {e}")
        return Success(None)

    async def _llamar(
        self, op: str, llamada: Callable[[], Awaitable[Result[T, SymPyError]]]
    ) -> Result[T, str]:
        listo = await self._preparar()
        if isinstance(listo, Failure):
            return Failure(listo.failure())
        try:
            resultado = await asyncio.wait_for(llamada(), self._timeout)
        except TimeoutError:
            logger.warning("sympy_timeout", operacion=op, timeout_s=self._timeout)
            return Failure(self._timeout_msg(op))
        if isinstance(resultado, Failure):
            err = resultado.failure()
            if err.code == "TIMEOUT":
                return Failure(self._timeout_msg(op))
            return Failure(f"{op}: {err.message}")
        return Success(resultado.unwrap())

    async def local(self, op: str, fn: Callable[..., T], *args: Any) -> Result[T, str]:
        """Operación de ``sympy_ops`` fuera del protocolo, en el mismo proceso aparte."""
        listo = await self._preparar()
        if isinstance(listo, Failure):
            return Failure(listo.failure())
        try:
            ok, valor = await self._runner.run(
                sympy_ops.capturar, fn, *args, timeout_s=self._timeout
            )
        except TimeoutError:
            logger.warning("sympy_timeout", operacion=op, timeout_s=self._timeout)
            return Failure(self._timeout_msg(op))
        except Exception as e:  # proceso de trabajo roto
            return Failure(f"{op}: {e}")
        if not ok:
            return Failure(f"{op}: {valor}")
        return Success(valor)

    async def _expr(
        self, op: str, llamada: Callable[[], Awaitable[Result[ParseLatexResponse, SymPyError]]]
    ) -> Result[SymPyExpr, str]:
        r = await self._llamar(op, llamada)
        if isinstance(r, Failure):
            return Failure(r.failure())
        return Success(sp.sympify(r.unwrap().expr_serialized))

    async def parse(self, latex: str, *, raices_reales: bool = True) -> Result[SymPyExpr, str]:
        normalizado = _SIGNO_SIN_LLAVES.sub(r"^{\1}", latex)
        req = ParseLatexRequest(latex=normalizado)
        r = await self._expr("parse_latex", lambda: self._sympy.parse_latex(req))
        if isinstance(r, Failure):
            return Failure(f"LaTeX no interpretable ({latex!r}): {r.failure()}")
        expr = r.unwrap()
        if not isinstance(expr, sp.Expr):
            return Failure(f"no es una expresión (¿un '=' o un conjunto?): {latex!r}")
        fijada = _fijar_direccion(_realizar(expr), normalizado)
        if isinstance(fijada, Failure) or not raices_reales:
            return fijada
        return Success(_raices_reales(fijada.unwrap()))

    async def diff(self, expr: SymPyExpr, var: SymPyExpr) -> Result[SymPyExpr, str]:
        req = DiffRequest(expr_serialized=sp.srepr(expr), variable=var.name)
        return await self._expr("diff", lambda: self._sympy.diff(req))

    async def integrate(
        self,
        expr: SymPyExpr,
        var: SymPyExpr,
        limites: tuple[SymPyExpr, SymPyExpr] | None = None,
    ) -> Result[SymPyExpr, str]:
        req = IntegrateRequest(
            expr_serialized=sp.srepr(expr),
            variable=var.name,
            limits=(sp.srepr(limites[0]), sp.srepr(limites[1])) if limites else None,
        )
        return await self._expr("integrate", lambda: self._sympy.integrate(req))

    async def limit(
        self, expr: SymPyExpr, var: SymPyExpr, punto: SymPyExpr, direccion: Direccion
    ) -> Result[SymPyExpr, str]:
        req = LimitRequest(
            expr_serialized=sp.srepr(expr),
            variable=var.name,
            point=sp.srepr(punto),
            dir=direccion,
        )
        return await self._expr("limit", lambda: self._sympy.limit(req))

    async def simplify(self, expr: SymPyExpr) -> Result[SymPyExpr, str]:
        req = SimplifyRequest(expr_serialized=sp.srepr(expr))
        return await self._expr("simplify", lambda: self._sympy.simplify(req))

    async def _equals(self, a: SymPyExpr, b: SymPyExpr) -> Result[bool, str]:
        req = EqualsRequest(
            expr1_serialized=sp.srepr(a), expr2_serialized=sp.srepr(b), method="symbolic"
        )
        r = await self._llamar("equals", lambda: self._sympy.equals(req))
        if isinstance(r, Failure):
            return Failure(r.failure())
        return Success(r.unwrap().are_equal)

    async def iguales(self, a: SymPyExpr, b: SymPyExpr) -> Result[bool, str]:
        """``a ≡ b``. Con infinitos o valores raros, solo igualdad estructural.

        Con ``|x|``, ``sign`` o trozos, ``simplify`` no basta (``sign(x)/|x| - 1/x`` no da 0):
        se comprueba por separado en ``x > 0`` y en ``x < 0``.
        """
        if _es_infinito_o_raro(a) or _es_infinito_o_raro(b):
            return Success(bool(a == b) and not a.has(sp.nan, sp.zoo, sp.AccumBounds))
        variables = a.free_symbols | b.free_symbols
        if len(variables) == 1 and (a.has(*_A_TROZOS) or b.has(*_A_TROZOS)):
            (v,) = variables
            t = sp.Symbol(f"{v.name}_t", positive=True)
            for sustituto in (t, -t):
                r = await self._equals(a.xreplace({v: sustituto}), b.xreplace({v: sustituto}))
                if isinstance(r, Failure) or not r.unwrap():
                    return r
            return Success(True)
        return await self._equals(a, b)


async def _comparar(o: _Oraculo, a: SymPyExpr, b: SymPyExpr, que: str) -> Result[None, str]:
    r = await o.iguales(a, b)
    if isinstance(r, Failure):
        return Failure(r.failure())
    if not r.unwrap():
        return Failure(f"{que}: {sp.sstr(a)} no equivale a {sp.sstr(b)}")
    return Success(None)


# ── calculo_limite ─────────────────────────────────────────────────────


async def _paso_limite(
    o: _Oraculo, latex: str, var: SymPyExpr, punto: SymPyExpr, d: Direccion, valor: SymPyExpr
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    paso = r.unwrap()
    permitido = _variables_permitidas(paso, {var.name})
    if isinstance(permitido, Failure):
        return permitido
    v = await (o.limit(paso, var, punto, d) if var in paso.free_symbols else o.simplify(paso))
    if isinstance(v, Failure):
        return Failure(v.failure())
    return await _comparar(o, v.unwrap(), valor, "el paso no tiene el mismo límite")


async def _solucion_limite(o: _Oraculo, latex: str, valor: SymPyExpr) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    s = r.unwrap()
    cerrado = _resultado_cerrado(s)
    if isinstance(cerrado, Failure):
        return cerrado
    sin_vars = _variables_permitidas(s, set())
    if isinstance(sin_vars, Failure):
        return sin_vars
    return await _comparar(o, s, valor, "la solución no es el límite")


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
    checks.append(_check("solucion", await _solucion_limite(o, ej.solucion_latex, valor)))
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check("paso", await _paso_limite(o, paso.latex, var, punto, direccion, valor), i)
        )
    return checks


# ── derivar_funcion ────────────────────────────────────────────────────


async def _equivale_a(
    o: _Oraculo,
    latex: str,
    objetivo: SymPyExpr,
    var: SymPyExpr,
    que: str,
    *,
    es_solucion: bool,
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    expr = r.unwrap()
    if es_solucion:
        cerrado = _resultado_cerrado(expr)
        if isinstance(cerrado, Failure):
            return cerrado
    permitido = _variables_permitidas(expr, {var.name})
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
            await _equivale_a(
                o, ej.solucion_latex, derivada, var, "la solución no es f'", es_solucion=True
            ),
        )
    )
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check(
                "paso",
                await _equivale_a(
                    o, paso.latex, derivada, var, "el paso no equivale a f'", es_solucion=False
                ),
                i,
            )
        )
    return checks


# ── calcular_integral / integral_definida ──────────────────────────────


@dataclass(frozen=True)
class _Integrando:
    """Integrando y su dominio, para comprobar primitivas candidatas (interno)."""

    real: SymPyExpr  # con raíces impares reales: el que se deriva y compara
    principal: SymPyExpr  # tal cual (``continuous_domain`` ya trata las raíces impares)
    var: SymPyExpr
    limites: tuple[SymPyExpr, SymPyExpr] | None = None  # None = toda la recta


async def _es_primitiva(o: _Oraculo, crudo: SymPyExpr, g: _Integrando) -> Result[None, str]:
    """``d/dx F ≡ integrando`` (salvo constante ``C``) y ``F`` sin saltos.

    ``crudo`` es la candidata sin transformar raíces impares. Siempre se exige que sea
    continua donde lo es el integrando: ``x^2 + |x|/x``, ``-\\arctan(1/x)`` o
    ``x^2 + \\frac{x^2-1}{x-1} - x`` tienen la derivada correcta fuera de un punto, pero
    no son primitivas; ``\\ln|x|`` sí lo es de ``1/x``, que tampoco es continua en 0.
    """
    expr = _raices_reales(crudo)
    permitido = _variables_permitidas(expr, {g.var.name, "C"})
    if isinstance(permitido, Failure):
        return permitido
    limites = (sp.srepr(g.limites[0]), sp.srepr(g.limites[1])) if g.limites else (None, None)
    cubre = await o.local(
        "continuous_domain",
        sympy_ops.continuidad_cubre,
        sp.srepr(crudo),
        sp.srepr(g.principal),
        g.var.name,
        *limites,
    )
    if isinstance(cubre, Failure):
        return Failure(f"no se puede decidir si la primitiva es continua ({cubre.failure()})")
    if not cubre.unwrap():
        return Failure("la primitiva tiene saltos o huecos donde el integrando es continuo")
    d = await o.diff(_log_abs_a_log(expr), g.var)
    if isinstance(d, Failure):
        return Failure(d.failure())
    return await _comparar(o, d.unwrap(), g.real, "su derivada no es el integrando")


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
    r = await o.parse(ej.objetivo_latex, raices_reales=False)
    if isinstance(r, Failure):
        return _mal_planteado(r.failure())
    partes = _integral(r.unwrap(), definida=False)
    if isinstance(partes, Failure):
        return _mal_planteado(partes.failure())
    g_principal, var = partes.unwrap()
    g = _Integrando(real=_raices_reales(g_principal), principal=g_principal, var=var)
    primitiva = await o.integrate(g.real, var)
    if isinstance(primitiva, Failure):
        return _mal_planteado(primitiva.failure())
    elemental = _primitiva_elemental(primitiva.unwrap())
    if isinstance(elemental, Failure):
        return _mal_planteado(elemental.failure())

    async def primitiva_de(latex: str, *, es_solucion: bool) -> Result[None, str]:
        p = await o.parse(latex, raices_reales=False)
        if isinstance(p, Failure):
            return Failure(p.failure())
        crudo = p.unwrap()
        if es_solucion:
            cerrado = _resultado_cerrado(crudo)
            if isinstance(cerrado, Failure):
                return cerrado
        return await _es_primitiva(o, crudo, g)

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await primitiva_de(ej.solucion_latex, es_solucion=True)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await primitiva_de(paso.latex, es_solucion=False), i))
    return checks


async def _bien_planteada_definida(
    ej: EjercicioGenerado, o: _Oraculo
) -> Result[tuple[_Integrando, SymPyExpr], str]:
    """Devuelve (integrando, valor exacto) si la integral está bien planteada."""
    # Sin transformar las raíces impares: ``continuous_domain`` ya las trata como reales
    # y no sabe con ``sign``/``|x|``, que es como quedan tras ``real_root``.
    r = await o.parse(ej.objetivo_latex, raices_reales=False)
    if isinstance(r, Failure):
        return Failure(r.failure())
    obj = r.unwrap()
    partes = _integral(obj, definida=True)
    if isinstance(partes, Failure):
        return Failure(partes.failure())
    g_principal, var = partes.unwrap()
    a, b = obj.limits[0][1], obj.limits[0][2]
    if not (_es_numero_finito(a) and _es_numero_finito(b)) or a == b:
        return Failure("los límites de integración deben ser números reales finitos distintos")

    continua = await o.local(
        "continuous_domain",
        sympy_ops.continuo_en_intervalo,
        sp.srepr(g_principal),
        var.name,
        sp.srepr(a),
        sp.srepr(b),
    )
    if isinstance(continua, Failure):
        return Failure(continua.failure())
    if not continua.unwrap():
        return Failure(f"el integrando no es continuo en [{sp.sstr(a)}, {sp.sstr(b)}]")

    g = _raices_reales(g_principal)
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
        return Failure(f"la integral no tiene un valor real finito (SymPy da {sp.sstr(valor)})")

    barrow = F.xreplace({var: b}) - F.xreplace({var: a})
    coherente = await _comparar(o, barrow, valor, "Barrow no coincide con la integral")
    if isinstance(coherente, Failure):
        return Failure(coherente.failure())
    return Success((_Integrando(real=g, principal=g_principal, var=var, limites=(a, b)), valor))


async def _verificar_integral_definida(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    planteada = await _bien_planteada_definida(ej, o)
    if isinstance(planteada, Failure):
        return _mal_planteado(planteada.failure())
    g, valor = planteada.unwrap()

    async def es_valor(expr: SymPyExpr) -> Result[None, str]:
        sin_vars = _variables_permitidas(expr, set())
        if isinstance(sin_vars, Failure):
            return sin_vars
        return await _comparar(o, expr, valor, "no es el valor de la integral")

    async def solucion(latex: str) -> Result[None, str]:
        p = await o.parse(latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        cerrado = _resultado_cerrado(p.unwrap())
        if isinstance(cerrado, Failure):
            return cerrado
        return await es_valor(p.unwrap())

    async def paso_de(latex: str) -> Result[None, str]:
        p = await o.parse(latex, raices_reales=False)
        if isinstance(p, Failure):
            return Failure(p.failure())
        crudo = p.unwrap()
        if g.var in crudo.free_symbols:
            return await _es_primitiva(o, crudo, g)
        return await es_valor(_raices_reales(crudo))

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await solucion(ej.solucion_latex)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await paso_de(paso.latex), i))
    return checks


# ── Lectura de notación: conjuntos, puntos, ecuaciones, restricciones ──


_DELIMITADORES = re.compile(r"\\(?:left|right|[bB]igg?[lr]?)\s*(?=[()\[\]|]|\\\{|\\\})")
_ESPACIADOS = re.compile(r"\\(?:[,;:! ]|quad|qquad)")
_VACIO = re.compile(r"^(?:\\emptyset|\\varnothing|\\\{\s*\\\})$")
_REALES = r"\\mathbb\s*\{?\s*R\s*\}?"
_SOLO_REALES = re.compile(rf"^{_REALES}$")
_REALES_MENOS = re.compile(rf"^{_REALES}\s*(?:\\setminus|\\backslash|-)\s*(\\\{{.*\\\}})$")
_RELACION = re.compile(r"(\\(?:leqslant|geqslant|leq|geq|le|ge|lt|gt)(?![A-Za-z])|<|>)")
_MENOR = {"<": "<", r"\lt": "<", r"\le": "<=", r"\leq": "<=", r"\leqslant": "<="}
_MAYOR = {">": ">", r"\gt": ">", r"\ge": ">=", r"\geq": ">=", r"\geqslant": ">="}
_OBJETIVO_OPT = re.compile(r"^\\?(max|min)$")


def _limpiar(latex: str) -> str:
    """Quita ``\\left``/``\\right`` y espaciados, y colapsa espacios."""
    s = _ESPACIADOS.sub(" ", _DELIMITADORES.sub("", latex))
    return " ".join(s.split())


def _partir(s: str, sep: str = ",") -> list[str]:
    """Parte ``s`` por ``sep`` fuera de paréntesis, corchetes y llaves."""
    partes: list[str] = []
    nivel, actual = 0, ""
    for ch in s:
        if ch in "([{":
            nivel += 1
        elif ch in ")]}":
            nivel -= 1
        if ch == sep and nivel == 0:
            partes.append(actual.strip())
            actual = ""
        else:
            actual += ch
    partes.append(actual.strip())
    return partes


def _igualdad(latex: str) -> tuple[str, str] | None:
    """``A = B`` → ``(A, B)``; ``None`` si no hay exactamente un ``=``."""
    partes = latex.split("=")
    if len(partes) != 2 or not partes[0].strip() or not partes[1].strip():
        return None
    return partes[0].strip(), partes[1].strip()


async def _numero(o: _Oraculo, latex: str, *, infinito: bool = False) -> Result[SymPyExpr, str]:
    """Número real (``±\\infty`` solo si ``infinito``)."""
    s = latex.strip().removeprefix("+").strip()
    if not s or "=" in s:
        return Failure(f"no es un número: {latex!r}")
    r = await o.parse(s)
    if isinstance(r, Failure):
        return r
    v = r.unwrap()
    if v in (sp.oo, -sp.oo) and infinito:
        return Success(v)
    if not _es_numero_finito(v):
        return Failure(f"no es un número real: {latex!r}")
    return Success(v)


async def _finito(o: _Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """``\\{a, b\\}`` → ``FiniteSet(a, b)``."""
    valores = []
    for parte in _partir(latex[2:-2]):
        n = await _numero(o, parte)
        if isinstance(n, Failure):
            return n
        valores.append(n.unwrap())
    return Success(sp.FiniteSet(*valores))


async def _intervalo(o: _Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """``(a, b)``, ``[a, b]``, ``[a, b)``, ``(a, b]``; extremos ``±\\infty`` abiertos."""
    if len(latex) < 2 or latex[0] not in "([" or latex[-1] not in ")]":
        return Failure(f"intervalo no reconocido: {latex!r}")
    partes = _partir(latex[1:-1])
    if len(partes) != 2:
        return Failure(f"intervalo no reconocido: {latex!r}")
    extremos = []
    for parte in partes:
        n = await _numero(o, parte, infinito=True)
        if isinstance(n, Failure):
            return n
        extremos.append(n.unwrap())
    a, b = extremos
    abierto_izq, abierto_der = latex[0] == "(", latex[-1] == ")"
    if (a == -sp.oo and not abierto_izq) or (b == sp.oo and not abierto_der):
        return Failure(f"un extremo infinito va siempre abierto: {latex!r}")
    if a in (sp.oo,) or b in (-sp.oo,) or not bool((b - a).is_extended_positive):
        return Failure(f"intervalo vacío o mal ordenado: {latex!r}")
    return Success(sp.Interval(a, b, abierto_izq, abierto_der))


async def _conjunto(o: _Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """Unión (``\\cup``) de intervalos y de ``\\{…\\}``; ``\\mathbb{R}``; ``\\emptyset``.

    ``\\mathbb{R} \\setminus \\{…\\}`` es ℝ sin esos puntos.
    """
    s = _limpiar(latex)
    if _VACIO.match(s):
        return Success(sp.S.EmptySet)
    piezas = []
    for parte in (p.strip() for p in re.split(r"\\cup(?![A-Za-z])", s)):
        menos = _REALES_MENOS.match(parte)
        if _SOLO_REALES.match(parte):
            r: Result[SymPyExpr, str] = Success(sp.S.Reals)
        elif menos:
            fuera = await _finito(o, menos.group(1))
            r = fuera.map(lambda f: sp.Complement(sp.S.Reals, f))
        elif parte.startswith("\\{") and parte.endswith("\\}"):
            r = await _finito(o, parte)
        else:
            r = await _intervalo(o, parte)
        if isinstance(r, Failure):
            return r
        piezas.append(r.unwrap())
    return Success(sp.Union(*piezas))


async def _punto(o: _Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """``(a, b)`` → ``Tuple(a, b)`` con ``a``, ``b`` reales finitos."""
    s = _limpiar(latex)
    partes = _partir(s[1:-1]) if s.startswith("(") and s.endswith(")") else []
    if len(partes) != 2:
        return Failure(f"se esperaba un punto (a, b): {latex!r}")
    coords = []
    for parte in partes:
        n = await _numero(o, parte)
        if isinstance(n, Failure):
            return n
        coords.append(n.unwrap())
    return Success(sp.Tuple(*coords))


def _semirrecta(izq: SymPyExpr, op: str, der: SymPyExpr, var: SymPyExpr) -> SymPyExpr:
    """``izq op der`` con la variable a un lado → intervalo."""
    estricto = _MENOR.get(op, _MAYOR.get(op)) in ("<", ">")
    if izq == var:
        valor, menor = der, op in _MENOR
    else:
        valor, menor = izq, op in _MAYOR  # a > x  ⇔  x < a
    if menor:
        return sp.Interval(-sp.oo, valor, True, estricto)
    return sp.Interval(valor, sp.oo, estricto, True)


async def _restriccion(o: _Oraculo, latex: str, var: SymPyExpr) -> Result[SymPyExpr, str]:
    """Intervalo (``[0, 20]``) o desigualdades (``x > 0``, ``0 < x \\le 20``) → ``Interval``."""
    s = _limpiar(latex)
    if s[:1] in ("(", "["):
        intervalo = await _intervalo(o, s)
        return intervalo.alt(lambda e: f"restricción no reconocida ({e})")
    trozos = [t.strip() for t in _RELACION.split(s)]
    if len(trozos) not in (3, 5):
        return Failure(f"restricción no reconocida: {latex!r} (usa un intervalo o x > a)")
    ops, terminos = trozos[1::2], trozos[0::2]
    posiciones = [i for i, t in enumerate(terminos) if t == var.name]
    if len(posiciones) != 1 or (len(terminos) == 3 and posiciones != [1]):
        return Failure(f"restricción no reconocida: {latex!r} (la variable es {var.name})")
    valores: list[SymPyExpr] = []
    for i, t in enumerate(terminos):
        if i == posiciones[0]:
            valores.append(var)
            continue
        n = await _numero(o, t)
        if isinstance(n, Failure):
            return Failure(f"restricción no reconocida: {n.failure()}")
        valores.append(n.unwrap())
    dominio: SymPyExpr = sp.S.Reals
    for k, op in enumerate(ops):
        dominio = sp.Intersection(dominio, _semirrecta(valores[k], op, valores[k + 1], var))
    if not isinstance(dominio, sp.Interval) or not dominio.measure.is_extended_positive:
        return Failure(f"restricción vacía: {latex!r}")
    return Success(dominio)


# ── Comprobaciones comunes de optimización y estudio ───────────────────


async def _funcion_de_una_variable(o: _Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """``f(x)`` a secas, derivable, con exactamente una variable."""
    if "=" in latex:
        return Failure("la función va sin 'f(x) =': solo la expresión")
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return r
    f = r.unwrap()
    if f.has(*_SIN_EVALUAR) or f.atoms(sp.core.function.AppliedUndef):
        return Failure("la función no puede llevar límites, derivadas ni integrales")
    if len(f.free_symbols) != 1:
        return Failure("la función debe tener una variable")
    no_derivables = _funciones(f) & _NO_DERIVABLES
    if no_derivables:
        return Failure(f"función con puntos no derivables: {', '.join(sorted(no_derivables))}")
    return Success(f)


async def _alguna_equivalente(
    o: _Oraculo, expr: SymPyExpr, candidatas: list[SymPyExpr]
) -> Result[bool, str]:
    for c in candidatas:
        r = await o.iguales(expr, c)
        if isinstance(r, Failure):
            return r
        if r.unwrap():
            return Success(True)
    return Success(False)


async def _paso_de_analisis(
    o: _Oraculo,
    latex: str,
    var: SymPyExpr,
    funciones: list[SymPyExpr],
    de_limite: list[SymPyExpr],
    numeros: list[str],
) -> Result[None, str]:
    """Paso de optimización o estudio: ``≡ f, f', f''``, un límite o un número notable."""
    if "=" in latex:
        return Failure("un paso es una sola expresión, sin '='")
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    expr = r.unwrap()
    if isinstance(expr, sp.Limit):
        g = expr.args[0]
        if expr.args[1].name != var.name or isinstance(
            _variables_permitidas(g, {var.name}), Failure
        ):
            return Failure("límite en una variable no esperada")
        hay = await _alguna_equivalente(o, g, de_limite)
        if isinstance(hay, Failure):
            return Failure(hay.failure())
        return Success(None) if hay.unwrap() else Failure("el límite no es de la función")
    if expr.has(*_SIN_EVALUAR):
        return Failure("el paso deja límites, derivadas o integrales sin resolver")
    permitido = _variables_permitidas(expr, {var.name})
    if isinstance(permitido, Failure):
        return permitido
    if expr.free_symbols:
        hay = await _alguna_equivalente(o, expr, funciones)
        if isinstance(hay, Failure):
            return Failure(hay.failure())
        return Success(None) if hay.unwrap() else Failure("el paso no equivale a f, f' ni f''")
    i = await o.local("indice_igual", sympy_ops.indice_igual, sp.srepr(expr), numeros)
    if isinstance(i, Failure):
        return Failure(i.failure())
    if i.unwrap() is None:
        return Failure(f"el número {sp.sstr(expr)} no sale en el cálculo")
    return Success(None)


# ── optimizacion ───────────────────────────────────────────────────────


async def _dominio_optimizacion(
    o: _Oraculo, restricciones: list[str], var: SymPyExpr
) -> Result[SymPyExpr, str]:
    dominio: SymPyExpr = sp.S.Reals
    for latex in restricciones:
        r = await _restriccion(o, latex, var)
        if isinstance(r, Failure):
            return r
        dominio = sp.Intersection(dominio, r.unwrap())
    if not isinstance(dominio, sp.Interval) or not dominio.measure.is_extended_positive:
        return Failure("las restricciones no dejan un intervalo")
    return Success(dominio)


async def _verificar_optimizacion(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    objetivo = _OBJETIVO_OPT.match(ej.objetivo_latex.strip())
    if not objetivo:
        return _mal_planteado("el objetivo debe ser \\max o \\min")
    if not ej.planteamiento_latex:
        return _mal_planteado(
            "falta el planteamiento: función objetivo en una variable y restricciones"
        )
    fr = await _funcion_de_una_variable(o, ej.planteamiento_latex[0])
    if isinstance(fr, Failure):
        return _mal_planteado(f"función objetivo: {fr.failure()}")
    f = fr.unwrap()
    (var,) = f.free_symbols
    dominio = await _dominio_optimizacion(o, ej.planteamiento_latex[1:], var)
    if isinstance(dominio, Failure):
        return _mal_planteado(dominio.failure())
    extremo = await o.local(
        "extremo_absoluto",
        sympy_ops.extremo_absoluto,
        sp.srepr(f),
        var.name,
        sp.srepr(dominio.unwrap()),
        objetivo.group(1),
    )
    if isinstance(extremo, Failure):
        return _mal_planteado(extremo.failure())
    x_s, v_s, funciones_s, numeros = extremo.unwrap()
    x_opt, v_opt = sp.sympify(x_s), sp.sympify(v_s)
    funciones = [sp.sympify(s) for s in funciones_s]

    async def solucion() -> Result[None, str]:
        p = await _punto(o, ej.solucion_latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        x, v = p.unwrap()
        en_x = await _comparar(o, x, x_opt, "el extremo no está en ese punto")
        if isinstance(en_x, Failure):
            return en_x
        return await _comparar(o, v, v_opt, "el valor del extremo no es ese")

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await solucion()))
    for i, paso in enumerate(ej.pasos):
        r = await _paso_de_analisis(o, paso.latex, var, funciones, funciones[:1], numeros)
        checks.append(_check("paso", r, i))
    return checks


# ── estudio_funcion ────────────────────────────────────────────────────

_TIPOS_CONJUNTO = frozenset({"dominio", "crecimiento", "decrecimiento", "concavidad", "convexidad"})
_TIPOS_PUNTO = frozenset({"corte_eje_x", "corte_eje_y", "maximo", "minimo", "punto_inflexion"})


async def _asintota(o: _Oraculo, tipo: str, latex: str, var: SymPyExpr) -> Result[SymPyExpr, str]:
    """``x = a`` (vertical), ``y = b`` (horizontal), ``y = mx + n`` (oblicua, ``m ≠ 0``)."""
    partes = _igualdad(_limpiar(latex))
    izquierda = var.name if tipo == "asintota_vertical" else "y"
    if partes is None or partes[0] != izquierda:
        return Failure(f"se esperaba '{izquierda} = …': {latex!r}")
    if tipo != "asintota_oblicua":
        return await _numero(o, partes[1])
    r = await o.parse(partes[1])
    if isinstance(r, Failure):
        return r
    recta = sp.expand(r.unwrap())
    if not recta.free_symbols <= {var} or recta.has(*_SIN_EVALUAR):
        return Failure(f"la recta debe ser m{var.name} + n: {latex!r}")
    m = recta.diff(var)
    n = sp.expand(recta - m * var)
    if not (_es_numero_finito(m) and _es_numero_finito(n)) or m == 0:
        return Failure(f"la recta debe ser m{var.name} + n con m ≠ 0: {latex!r}")
    return Success(sp.Tuple(m, n))


async def _afirmado(
    o: _Oraculo, tipo: str, latexs: list[str], var: SymPyExpr
) -> Result[SymPyExpr, str]:
    """Une las afirmaciones de un tipo en un conjunto (intervalos) o una tupla (puntos)."""
    if tipo in _TIPOS_CONJUNTO:
        conjuntos = []
        for latex in latexs:
            c = await _conjunto(o, latex)
            if isinstance(c, Failure):
                return c
            conjuntos.append(c.unwrap())
        return Success(sp.Union(*conjuntos))
    elementos = []
    for latex in latexs:
        if _VACIO.match(_limpiar(latex)):
            continue
        e = await (_punto(o, latex) if tipo in _TIPOS_PUNTO else _asintota(o, tipo, latex, var))
        if isinstance(e, Failure):
            return e
        elementos.append(e.unwrap())
    return Success(sp.Tuple(*elementos))


async def _comprobar_tipo(
    o: _Oraculo, analisis: dict[str, str], tipo: str, latexs: list[str], var: SymPyExpr
) -> Result[None, str]:
    afirmado = await _afirmado(o, tipo, latexs, var)
    if isinstance(afirmado, Failure):
        return Failure(f"{tipo}: {afirmado.failure()}")
    r = await o.local(
        "comprobar_afirmacion",
        sympy_ops.comprobar_afirmacion,
        analisis,
        tipo,
        sp.srepr(afirmado.unwrap()),
    )
    if isinstance(r, Failure):
        return Failure(f"{tipo}: no se puede comprobar ({r.failure()})")
    if not r.unwrap():
        return Failure(f"{tipo}: la afirmación es falsa o incompleta")
    return Success(None)


async def _verificar_estudio(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    fr = await _funcion_de_una_variable(o, ej.objetivo_latex)
    if isinstance(fr, Failure):
        return _mal_planteado(fr.failure())
    f = fr.unwrap()
    (var,) = f.free_symbols
    if not ej.afirmaciones:
        return _mal_planteado("estudio sin afirmaciones que comprobar")
    analisis_r = await o.local(
        "analizar_funcion", sympy_ops.analizar_funcion, sp.srepr(f), var.name
    )
    if isinstance(analisis_r, Failure):
        return _mal_planteado(f"estudio no calculable: {analisis_r.failure()}")
    analisis = analisis_r.unwrap()
    funciones = [sp.sympify(analisis[k]) for k in ("f", "f1", "f2")]
    numeros = [sp.srepr(n) for n in sp.sympify(analisis["numeros"])]

    por_tipo: dict[str, list[str]] = {}
    for a in ej.afirmaciones:
        por_tipo.setdefault(a.tipo, []).append(a.latex)

    async def paso(latex: str) -> Result[None, str]:
        return await _paso_de_analisis(
            o, latex, var, funciones, [funciones[0], funciones[0] / var], numeros
        )

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    for tipo, latexs in por_tipo.items():
        checks.append(_check("solucion", await _comprobar_tipo(o, analisis, tipo, latexs, var)))
    if ej.solucion_latex.strip():
        checks.append(_check("solucion", await paso(ej.solucion_latex)))
    for i, p in enumerate(ej.pasos):
        checks.append(_check("paso", await paso(p.latex), i))
    return checks


# ── Errores típicos de los apuntes ─────────────────────────────────────


async def _no_es_primitiva(o: _Oraculo, crudo: SymPyExpr, g: _Integrando) -> Result[None, str]:
    """Prueba positiva de que ``crudo`` no es primitiva: derivada distinta o salto/hueco."""
    d = await o.diff(_raices_reales(crudo), g.var)
    if isinstance(d, Failure):
        return Failure(d.failure())
    testigo = await o.local(
        "testigo", sympy_ops.testigo_distintas, sp.srepr(d.unwrap()), sp.srepr(g.real)
    )
    if isinstance(testigo, Success) and testigo.unwrap():
        return Success(None)
    cubre = await o.local(
        "continuous_domain",
        sympy_ops.continuidad_cubre,
        sp.srepr(crudo),
        sp.srepr(g.principal),
        g.var.name,
        None,
        None,
    )
    if isinstance(cubre, Success) and not cubre.unwrap():
        return Success(None)
    return Failure("no se demuestra que el ejemplo sea incorrecto")


async def _verificar_error_tipico(e: ErrorTipico, o: _Oraculo) -> list[CheckResult]:
    error, correccion = _igualdad(e.ejemplo_error_latex), _igualdad(e.correccion_latex)
    if error is None or correccion is None:
        return _mal_planteado("el ejemplo y la corrección deben ser 'A = B' (A: lo que se calcula)")
    lados = []
    for latex in (error[0], correccion[0], error[1], correccion[1]):
        r = await o.parse(latex, raices_reales=False)
        if isinstance(r, Failure):
            return _mal_planteado(r.failure())
        lados.append(r.unwrap())
    a, a_corr, b_error, b_corr = lados
    if sp.srepr(a) != sp.srepr(a_corr):
        return _mal_planteado("el ejemplo y la corrección no tratan la misma expresión")
    for b in (b_error, b_corr):
        cerrado = _resultado_cerrado(b)
        if isinstance(cerrado, Failure):
            return _mal_planteado(cerrado.failure())

    indefinida = isinstance(a, sp.Integral) and len(a.limits) == 1 and len(a.limits[0]) == 1
    permitidas = {s.name for s in a.free_symbols} | ({"C"} if indefinida else set())
    for b in (b_error, b_corr):
        permitido = _variables_permitidas(b, permitidas)
        if isinstance(permitido, Failure):
            return _mal_planteado(permitido.failure())

    if indefinida:
        g_principal, var = a.function, a.limits[0][0]
        g = _Integrando(real=_raices_reales(g_principal), principal=g_principal, var=var)
        incorrecto = await _no_es_primitiva(o, b_error, g)
        correcto = await _es_primitiva(o, b_corr, g)
    else:
        v = await o.local("evaluar", sympy_ops.evaluar, sp.srepr(_raices_reales(a)))
        if isinstance(v, Failure):
            return _mal_planteado(f"no se puede calcular {sp.sstr(a)}: {v.failure()}")
        valor = sp.sympify(v.unwrap())
        testigo = await o.local(
            "testigo",
            sympy_ops.testigo_distintas,
            sp.srepr(_raices_reales(b_error)),
            sp.srepr(valor),
        )
        incorrecto = (
            Success(None)
            if isinstance(testigo, Success) and testigo.unwrap()
            else Failure("no se demuestra que el ejemplo sea incorrecto")
        )
        correcto = await _comparar(o, _raices_reales(b_corr), valor, "la corrección no es correcta")
    return [_check("bien_planteado", incorrecto), _check("solucion", correcto)]


# ── Punto de entrada ───────────────────────────────────────────────────


async def _verificar_por_tipo(ej: EjercicioGenerado, o: _Oraculo) -> list[CheckResult]:
    if ej.tipo == "calculo_limite":
        return await _verificar_limite(ej, o)
    if ej.tipo == "derivar_funcion":
        return await _verificar_derivada(ej, o)
    if ej.tipo == "calcular_integral":
        return await _verificar_integral(ej, o)
    if ej.tipo == "integral_definida":
        return await _verificar_integral_definida(ej, o)
    if ej.tipo == "optimizacion":
        return await _verificar_optimizacion(ej, o)
    if ej.tipo == "estudio_funcion":
        return await _verificar_estudio(ej, o)
    return _mal_planteado(f"tipo no soportado: {ej.tipo}")


async def _con_oraculo(
    sympy: SymPyToolProtocol,
    timeout_s: float,
    runner: SymPyProcessRunner | None,
    comprobar: Callable[[_Oraculo], Awaitable[list[CheckResult]]],
    que: str,
) -> list[CheckResult]:
    """Ejecuta ``comprobar`` con un oráculo; nunca lanza (error = ``bien_planteado`` fallido).

    ``runner`` por defecto: el de ``sympy`` si es un ``Latex2SymPyTool``; si no, uno
    propio que se cierra al terminar.
    """
    propio: SymPyProcessRunner | None = None
    if runner is None:
        del_tool = getattr(sympy, "runner", None)
        if isinstance(del_tool, SymPyProcessRunner):
            runner = del_tool
        else:
            runner = propio = SymPyProcessRunner()
    try:
        return await comprobar(_Oraculo(sympy, timeout_s, runner))
    except Exception as e:  # SymPy puede lanzar en sympify, xreplace, is_real…
        logger.exception("verificacion_error_interno", que=que)
        return _mal_planteado(f"error interno de verificación: {type(e).__name__}: {e}")
    finally:
        if propio is not None:
            propio.close()


async def verificar_ejercicio(
    ej: EjercicioGenerado,
    sympy: SymPyToolProtocol,
    referencias: list[Ejercicio],
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> VerificacionEjercicio:
    """Verifica un ejercicio generado según la tabla de spec 03 §A4 y la anti-copia (A9).

    Args:
        ej: Ejercicio propuesto por el LLM.
        sympy: Oráculo SymPy.
        referencias: Ejercicios de referencia: un check ``anticopia`` por cada una (uno
            ``ok`` con "sin referencias" si no hay ninguna).
        timeout_s: Límite por llamada a SymPy (``sympy_timeout_seconds``).
        runner: Proceso de SymPy para las operaciones fuera del protocolo. Por defecto,
            el de ``sympy`` si es un ``Latex2SymPyTool``; si no, uno propio.

    Returns:
        ``verificado`` es ``True`` solo si hay checks y todos son ``ok``. Nunca lanza:
        un error inesperado es un ``bien_planteado`` fallido.
    """
    # Importación diferida: ``anticopy`` usa el oráculo y ``CheckResult`` de este módulo.
    from mathtutor.documents.anticopy import comprobar_copia

    async def comprobar(o: _Oraculo) -> list[CheckResult]:
        checks = await _verificar_por_tipo(ej, o)
        if not referencias:
            return [*checks, CheckResult(nombre="anticopia", ok=True, detalle="sin referencias")]
        for ref in referencias:
            checks.append(await comprobar_copia(o, ej, ref))
        return checks

    checks = await _con_oraculo(sympy, timeout_s, runner, comprobar, ej.tipo)
    verificado = bool(checks) and all(c.ok for c in checks)
    if not verificado:
        logger.info(
            "ejercicio_no_verificado",
            tipo=ej.tipo,
            fallos=[c.detalle for c in checks if not c.ok],
        )
    return VerificacionEjercicio(verificado=verificado, checks=checks)


async def verificar_error_tipico(
    e: ErrorTipico,
    sympy: SymPyToolProtocol,
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> list[CheckResult]:
    """Comprueba un error típico de unos apuntes (spec 03 §A4).

    Convención: ``ejemplo_error_latex`` y ``correccion_latex`` son ``A = B`` con la misma
    ``A`` (lo que se calcula: ``\\frac{d}{dx}…``, ``\\lim…``, ``\\int…`` o una expresión
    algebraica). Lo correcto es el valor de ``A`` según SymPy.

    Returns:
        ``bien_planteado``: el ejemplo es de verdad incorrecto (hay prueba positiva: un
        punto donde difieren, o, en una integral indefinida, un salto o hueco).
        ``solucion``: la corrección es correcta. Nunca lanza.
    """
    return await _con_oraculo(
        sympy,
        timeout_s,
        runner,
        lambda o: _verificar_error_tipico(e, o),
        "error_tipico",
    )
