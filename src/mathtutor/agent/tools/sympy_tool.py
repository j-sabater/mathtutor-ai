"""Implementación de SymPyToolProtocol usando latex2sympy2 + SymPy.

Cada operación se ejecuta en un proceso aparte (``SymPyProcessRunner``) con timeout
real de ``timeout_seconds``: una operación que no termina devuelve ``TIMEOUT`` y no
bloquea el bucle de eventos. Los cálculos viven en ``sympy_ops``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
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
    SymPyError,
    SymPyErrorCode,
    SymPyToolProtocol,
)
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner

T = TypeVar("T")


class Latex2SymPyTool(SymPyToolProtocol):
    """Wrapper de latex2sympy2 + SymPy para operaciones matemáticas deterministas."""

    def __init__(
        self, timeout_seconds: float = 10.0, runner: SymPyProcessRunner | None = None
    ) -> None:
        self.timeout = timeout_seconds
        self.runner = runner if runner is not None else SymPyProcessRunner()

    async def _ejecutar(
        self,
        code: SymPyErrorCode,
        fn: Callable[..., T],
        *args: Any,
        latex_input: str | None = None,
    ) -> Result[T, SymPyError]:
        try:
            ok, valor = await self.runner.run(sympy_ops.capturar, fn, *args, timeout_s=self.timeout)
        except TimeoutError:
            return Failure(
                SymPyError(
                    code="TIMEOUT",
                    message=f"SymPy no terminó en {self.timeout:g} s",
                    latex_input=latex_input,
                )
            )
        except Exception as e:  # proceso de trabajo roto: fallo de esta operación
            return Failure(SymPyError(code=code, message=str(e), latex_input=latex_input))
        if not ok:
            return Failure(SymPyError(code=code, message=str(valor), latex_input=latex_input))
        return Success(valor)

    async def parse_latex(self, req: ParseLatexRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar(
            "PARSE_ERROR", sympy_ops.parse_latex, req, latex_input=req.latex
        )

    async def simplify(self, req: SimplifyRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("SIMPLIFY_ERROR", sympy_ops.simplify, req)

    async def equals(self, req: EqualsRequest) -> Result[EqualsResponse, SymPyError]:
        return await self._ejecutar("EQUALS_ERROR", sympy_ops.equals, req)

    async def diff(self, req: DiffRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("DIFF_ERROR", sympy_ops.diff, req)

    async def integrate(self, req: IntegrateRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("INTEGRATE_ERROR", sympy_ops.integrate, req)

    async def limit(self, req: LimitRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("LIMIT_ERROR", sympy_ops.limit, req)

    async def solve(self, req: SolveRequest) -> Result[list[ParseLatexResponse], SymPyError]:
        return await self._ejecutar("SOLVE_ERROR", sympy_ops.solve, req)

    async def nsimplify(self, req: NsimplifyRequest) -> Result[ParseLatexResponse, SymPyError]:
        return await self._ejecutar("NSIMPLIFY_ERROR", sympy_ops.nsimplify, req)
