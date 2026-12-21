"""Ejecución de SymPy en un proceso aparte con timeout real (spec 03 §A4).

SymPy es síncrono y puede no terminar (integrales o límites patológicos). Ejecutarlo en
el bucle de eventos congelaría todo el servidor, y ``asyncio.wait_for`` no puede
interrumpir código síncrono. Aquí cada operación va a un proceso de trabajo; si se pasa
del timeout (o la llamada se cancela), el proceso se mata y el siguiente uso arranca
otro.

Arranque: en Linux se usa ``forkserver`` con SymPy precargado (un proceso nuevo tarda
milisegundos); en Windows, ``spawn``. El arranque no cuenta para el timeout de cada
operación.
"""

from __future__ import annotations

import asyncio
import multiprocessing
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing.context import BaseContext
from typing import Any, TypeVar

import structlog

logger = structlog.get_logger(__name__)

T = TypeVar("T")

_PRECARGA = "mathtutor.agent.tools.sympy_ops"


def _precargar() -> None:
    """Primera tarea del proceso: importa SymPy y latex2sympy2 antes de medir tiempos."""
    import mathtutor.agent.tools.sympy_ops  # noqa: F401


def _contexto() -> BaseContext:
    if "forkserver" in multiprocessing.get_all_start_methods():
        ctx = multiprocessing.get_context("forkserver")
        # Solo surte efecto antes de que arranque el forkserver del intérprete.
        ctx.set_forkserver_preload([_PRECARGA])
        return ctx
    return multiprocessing.get_context("spawn")


class SymPyProcessRunner:
    """Un proceso de trabajo para SymPy, reemplazable si se cuelga.

    Las llamadas concurrentes esperan su turno (``asyncio.Lock``) y cada timeout cuenta
    desde que la llamada entra en el proceso, no desde que se encola. Si una se pasa de
    tiempo, se mata el proceso (solo la ocupa ella) y la siguiente arranca otro; ese
    arranque tampoco cuenta para su timeout.
    """

    def __init__(self, *, startup_timeout_s: float = 120.0) -> None:
        self._startup_timeout = startup_timeout_s
        self._executor: ProcessPoolExecutor | None = None
        self._arranque: Future[None] | None = None
        self._lock: tuple[asyncio.AbstractEventLoop, asyncio.Lock] | None = None

    def _candado(self) -> asyncio.Lock:
        """Lock del bucle de eventos actual (un ``asyncio.Lock`` no sirve en otro bucle)."""
        bucle = asyncio.get_running_loop()
        if self._lock is None or self._lock[0] is not bucle:
            self._lock = (bucle, asyncio.Lock())
        return self._lock[1]

    def _arrancar(self) -> tuple[ProcessPoolExecutor, Future[None]]:
        if self._executor is None or self._arranque is None:
            self._executor = ProcessPoolExecutor(max_workers=1, mp_context=_contexto())
            self._arranque = self._executor.submit(_precargar)
        return self._executor, self._arranque

    def _matar(self, executor: ProcessPoolExecutor) -> None:
        if self._executor is executor:
            self._executor = None
            self._arranque = None
        # API privada de ProcessPoolExecutor: no hay forma pública de matar un worker
        # ocupado, y shutdown() esperaría a que termine.
        procesos: dict[int, Any] = getattr(executor, "_processes", None) or {}
        for proceso in list(procesos.values()):
            proceso.kill()
        executor.shutdown(wait=False, cancel_futures=True)

    async def iniciar(self) -> None:
        """Arranca el proceso (si hace falta) y espera a que tenga SymPy cargado."""
        executor, arranque = self._arrancar()
        try:
            await asyncio.wait_for(
                asyncio.shield(asyncio.wrap_future(arranque)), self._startup_timeout
            )
        except Exception:  # arranque colgado o fallido: el próximo uso empieza de cero
            self._matar(executor)
            raise

    async def run(self, fn: Callable[..., T], *args: Any, timeout_s: float) -> T:
        """Ejecuta ``fn(*args)`` en el proceso de trabajo.

        Raises:
            TimeoutError: si no termina en ``timeout_s`` (el proceso se mata).
            Exception: lo que lance ``fn`` o un ``BrokenProcessPool``.
        """
        # Una llamada en el proceso cada vez: así el timeout no incluye la cola, y un
        # timeout solo mata al worker cuando es esta llamada la que lo tiene ocupado.
        async with self._candado():
            # Arranque (o rearranque tras matar un worker) fuera del timeout.
            await self.iniciar()
            executor, _ = self._arrancar()
            try:
                futuro = executor.submit(fn, *args)
            except RuntimeError:  # pool roto o cerrado entre medias
                self._matar(executor)
                raise
            try:
                return await asyncio.wait_for(asyncio.wrap_future(futuro), timeout_s)
            except (TimeoutError, asyncio.CancelledError):
                if not futuro.done():
                    logger.warning("sympy_worker_colgado", timeout_s=timeout_s)
                    self._matar(executor)
                raise
            except BrokenProcessPool:
                self._matar(executor)
                raise

    def close(self) -> None:
        """Cierra el proceso de trabajo (no espera a la tarea en curso)."""
        if self._executor is not None:
            self._matar(self._executor)
