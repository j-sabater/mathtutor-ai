"""``SymPyProcessRunner``: SymPy en un proceso aparte con timeout real (spec 03 §A4)."""

from __future__ import annotations

import asyncio
import operator
import time

import pytest

from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def test_ejecuta_en_el_proceso_de_trabajo() -> None:
    runner = SymPyProcessRunner()
    try:
        assert await runner.run(operator.add, 1, 2, timeout_s=10) == 3
    finally:
        runner.close()


async def test_bloqueo_sincrono_se_corta_sin_congelar_el_bucle() -> None:
    runner = SymPyProcessRunner()
    await runner.iniciar()  # el arranque no cuenta para el timeout
    latidos = 0

    async def latir() -> None:
        nonlocal latidos
        while True:
            await asyncio.sleep(0.05)
            latidos += 1

    latido = asyncio.create_task(latir())
    inicio = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            # time.sleep es síncrono: en el bucle de eventos lo congelaría 30 s.
            await runner.run(time.sleep, 30, timeout_s=0.5)
        assert time.monotonic() - inicio < 5
        assert latidos >= 3  # el bucle siguió vivo mientras el worker estaba bloqueado
        # El worker colgado se ha matado y el siguiente uso arranca otro.
        # El rearranque no cuenta para el timeout de la siguiente operación.
        assert await runner.run(operator.mul, 6, 7, timeout_s=0.5) == 42
    finally:
        latido.cancel()
        runner.close()


async def test_el_timeout_no_cuenta_la_cola_ni_mata_una_llamada_sana() -> None:
    runner = SymPyProcessRunner()
    await runner.iniciar()
    try:
        # A ocupa el proceso 2 s (sano, timeout 10); B llega después con timeout 1.
        llamada_a = asyncio.create_task(runner.run(time.sleep, 2, timeout_s=10))
        await asyncio.sleep(0.1)
        llamada_b = asyncio.create_task(runner.run(abs, -1, timeout_s=1))

        assert await llamada_a is None  # A termina: B no la mata
        assert await llamada_b == 1  # B no gasta su timeout esperando a A
    finally:
        runner.close()
