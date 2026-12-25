"""Oráculo SymPy con timeout real y resultados de check (spec 03 §A4).

``Oraculo`` envuelve ``SymPyToolProtocol``: cada llamada va al proceso aparte de
``SymPyProcessRunner`` bajo ``asyncio.wait_for(…, timeout_s)``, y un timeout o un error
vuelven como texto (``Failure``), nunca como excepción. ``parse`` lee la variable como
real, fija la lateralidad de los límites y trata las raíces de índice impar como reales.

R12: este proceso (el del bucle de eventos) no tiene objetos SymPy de lo que escribe el
LLM ni les hace consultas (supuestos, signos, comparaciones, evaluaciones). Las
expresiones viajan como ``Expresion`` (``sympy_ops``): su ``srepr`` y respuestas ya
calculadas en el proceso de trabajo. Aquí solo se leen esos datos planos, se comparan
cadenas y se piden operaciones nuevas.

Lo usan la verificación (``verification``), la lectura de notación (``notation``) y la
anti-copia (``anticopy``).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypeVar

import structlog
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
from mathtutor.agent.tools.sympy_ops import Expresion, es_numero_finito
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner

logger = structlog.get_logger(__name__)

__all__ = [
    "SIN_EVALUAR",
    "CheckResult",
    "Direccion",
    "Expresion",
    "NombreCheck",
    "Oraculo",
    "con_oraculo",
    "es_numero_finito",
    "mal_planteado",
]

T = TypeVar("T")


NombreCheck = Literal["bien_planteado", "solucion", "paso", "metodo_bachillerato", "anticopia"]


Direccion = Literal["+", "-", "+-"]


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nombre: NombreCheck
    ok: bool
    detalle: str = ""
    paso_indice: int | None = None


#: Nombres de las operaciones sin evaluar (``Expresion.sin_evaluar``).
SIN_EVALUAR = frozenset({"Limit", "Integral", "Derivative"})


#: ``\lim_{x \to 0^+}`` → ``\lim_{x \to 0^{+}}`` (``latex2sympy2`` solo acepta la forma con llaves).
_SIGNO_SIN_LLAVES = re.compile(r"\^\s*([+-])(?=\s*(?:\}|\\|$))")


_SUBINDICE_LIM = re.compile(r"\\lim(?:\\limits)?\s*_\s*\{((?:[^{}]|\{[^{}]*\})*)\}")


_SIGNO_LATERAL = re.compile(r"\^\s*\{?\s*([+-])\s*\}?\s*$")


def mal_planteado(detalle: str) -> list[CheckResult]:
    return [CheckResult(nombre="bien_planteado", ok=False, detalle=detalle)]


def _signo_lateral(latex: str) -> Result[str | None, str]:
    """Signo lateral común a todos los ``\\lim`` del LaTeX (``None`` = bilateral)."""
    signos: set[str | None] = set()
    for sub in _SUBINDICE_LIM.findall(_SIGNO_SIN_LLAVES.sub(r"^{\1}", latex)):
        m = _SIGNO_LATERAL.search(sub)
        signos.add(m.group(1) if m else None)
    if len(signos) > 1:
        return Failure("límites con lateralidades distintas en la misma expresión")
    return Success(next(iter(signos), None))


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

    async def _describir(self, op: str, srepr: str) -> Result[Expresion, str]:
        return await self.local(op, sympy_ops.describir, srepr)

    async def _expr(
        self, op: str, llamada: Callable[[], Awaitable[Result[ParseLatexResponse, SymPyError]]]
    ) -> Result[Expresion, str]:
        r = await self._llamar(op, llamada)
        if isinstance(r, Failure):
            return Failure(r.failure())
        return await self._describir(op, r.unwrap().expr_serialized)

    async def parse(self, latex: str, *, raices_reales: bool = True) -> Result[Expresion, str]:
        """``latex`` como expresión de variable real, con la lateralidad de sus ``\\lim``
        y, si ``raices_reales``, con las raíces de índice impar reales (en el proceso de
        trabajo: ``sympy_ops.preparar``).

        Raises:
            RuntimeError: si ``parse_latex`` devuelve un ``srepr`` ilegible (error interno).
        """
        normalizado = _SIGNO_SIN_LLAVES.sub(r"^{\1}", latex)
        signo = _signo_lateral(normalizado)
        if isinstance(signo, Failure):
            return Failure(signo.failure())
        req = ParseLatexRequest(latex=normalizado)
        r = await self._llamar("parse_latex", lambda: self._sympy.parse_latex(req))
        if isinstance(r, Failure):
            return Failure(f"LaTeX no interpretable ({latex!r}): {r.failure()}")
        p = await self.local(
            "parse_latex",
            sympy_ops.preparar,
            r.unwrap().expr_serialized,
            signo.unwrap(),
            raices_reales,
        )
        if isinstance(p, Failure):
            return Failure(f"LaTeX no interpretable ({latex!r}): {p.failure()}")
        expr = p.unwrap()
        if expr == "corrupto":
            raise RuntimeError(f"parse_latex devolvió un srepr ilegible para {latex!r}")
        if not isinstance(expr, Expresion):
            return Failure(f"no es una expresión (¿un '=' o un conjunto?): {latex!r}")
        return Success(expr)

    async def transformar(
        self, op: str, fn: Callable[..., Expresion], *args: Any
    ) -> Result[Expresion, str]:
        """Operación de ``sympy_ops`` que devuelve otra ``Expresion`` (``raices_reales``,
        ``sustituir``, ``barrow``, ``cociente``, ``para_derivar``…)."""
        return await self.local(op, fn, *args)

    async def diff(self, expr: Expresion, var: str) -> Result[Expresion, str]:
        req = DiffRequest(expr_serialized=expr.srepr, variable=var)
        return await self._expr("diff", lambda: self._sympy.diff(req))

    async def integrate(
        self,
        expr: Expresion,
        var: str,
        limites: tuple[Expresion, Expresion] | None = None,
    ) -> Result[Expresion, str]:
        req = IntegrateRequest(
            expr_serialized=expr.srepr,
            variable=var,
            limits=(limites[0].srepr, limites[1].srepr) if limites else None,
        )
        return await self._expr("integrate", lambda: self._sympy.integrate(req))

    async def limit(
        self, expr: Expresion, var: str, punto: Expresion, direccion: Direccion
    ) -> Result[Expresion, str]:
        req = LimitRequest(
            expr_serialized=expr.srepr, variable=var, point=punto.srepr, dir=direccion
        )
        return await self._expr("limit", lambda: self._sympy.limit(req))

    async def simplify(self, expr: Expresion) -> Result[Expresion, str]:
        req = SimplifyRequest(expr_serialized=expr.srepr)
        return await self._expr("simplify", lambda: self._sympy.simplify(req))

    async def _equals(self, a: str, b: str) -> Result[bool, str]:
        req = EqualsRequest(expr1_serialized=a, expr2_serialized=b, method="symbolic")
        r = await self._llamar("equals", lambda: self._sympy.equals(req))
        if isinstance(r, Failure):
            return Failure(r.failure())
        return Success(r.unwrap().are_equal)

    async def iguales(self, a: Expresion, b: Expresion) -> Result[bool, str]:
        """``a ≡ b``. Con infinitos o valores raros, solo igualdad estructural (``srepr``).

        Con ``|x|``, ``sign`` o trozos, ``simplify`` no basta (``sign(x)/|x| - 1/x`` no da 0):
        se comprueba por separado en ``x > 0`` y en ``x < 0``.
        """
        if a.raro or b.raro:
            return Success(a.srepr == b.srepr and not a.invalido)
        if len(a.libres | b.libres) == 1 and (a.a_trozos or b.a_trozos):
            pares = await self.local("a_trozos", sympy_ops.por_signo, a.srepr, b.srepr)
            if isinstance(pares, Failure):
                return Failure(pares.failure())
            for a_s, b_s in pares.unwrap():
                r = await self._equals(a_s, b_s)
                if isinstance(r, Failure) or not r.unwrap():
                    return r
            return Success(True)
        return await self._equals(a.srepr, b.srepr)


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
    except Exception as e:  # respuesta corrupta del oráculo, fallo inesperado…
        logger.exception("verificacion_error_interno", que=que)
        return mal_planteado(f"error interno de verificación: {type(e).__name__}: {e}")
    finally:
        if propio is not None:
            propio.close()
