"""Oráculo SymPy con timeout real y resultados de check (spec 03 §A4).

``Oraculo`` envuelve ``SymPyToolProtocol``: cada llamada va al proceso aparte de
``SymPyProcessRunner`` bajo ``asyncio.wait_for(…, timeout_s)``, y un timeout o un error
vuelven como texto (``Failure``), nunca como excepción. ``parse`` lee la variable como
real, fija la lateralidad de los límites y trata las raíces de índice impar como reales.

Lo usan la verificación (``verification``), la lectura de notación (``notation``) y la
anti-copia (``anticopy``).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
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


SIN_EVALUAR = (sp.Limit, sp.Integral, sp.Derivative)


#: Expresiones que solo son iguales "a trozos": se comparan en ``x > 0`` y en ``x < 0``.
_A_TROZOS = (sp.Abs, sp.sign, sp.Piecewise)


#: Nombres que ``latex2sympy2`` usa como dirección de ``Limit`` (no son variables).
_DIRECCIONES = frozenset({"+", "-", "+-"})


#: ``\lim_{x \to 0^+}`` → ``\lim_{x \to 0^{+}}`` (``latex2sympy2`` solo acepta la forma con llaves).
_SIGNO_SIN_LLAVES = re.compile(r"\^\s*([+-])(?=\s*(?:\}|\\|$))")


_SUBINDICE_LIM = re.compile(r"\\lim(?:\\limits)?\s*_\s*\{((?:[^{}]|\{[^{}]*\})*)\}")


_SIGNO_LATERAL = re.compile(r"\^\s*\{?\s*([+-])\s*\}?\s*$")


def mal_planteado(detalle: str) -> list[CheckResult]:
    return [CheckResult(nombre="bien_planteado", ok=False, detalle=detalle)]


def es_numero_finito(expr: SymPyExpr) -> bool:
    """Número real finito (sin variables, infinitos ni operaciones pendientes)."""
    return bool(
        isinstance(expr, sp.Expr)
        and not expr.free_symbols
        and not expr.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.AccumBounds, *SIN_EVALUAR)
        and expr.is_finite is True
        and expr.is_real is True
    )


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


def raices_impares_reales(expr: SymPyExpr) -> SymPyExpr:
    """``x^{p/q}`` con ``q`` impar → raíz real (SymPy usa la raíz compleja principal)."""
    return expr.replace(_es_raiz_impar, lambda e: sp.real_root(e.base, e.exp.q) ** e.exp.p)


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


class Oraculo:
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
        return Success(raices_impares_reales(fijada.unwrap()))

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


async def con_oraculo(
    sympy: SymPyToolProtocol,
    timeout_s: float,
    runner: SymPyProcessRunner | None,
    comprobar: Callable[[Oraculo], Awaitable[list[CheckResult]]],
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
        return await comprobar(Oraculo(sympy, timeout_s, runner))
    except Exception as e:  # SymPy puede lanzar en sympify, xreplace, is_real…
        logger.exception("verificacion_error_interno", que=que)
        return mal_planteado(f"error interno de verificación: {type(e).__name__}: {e}")
    finally:
        if propio is not None:
            propio.close()
