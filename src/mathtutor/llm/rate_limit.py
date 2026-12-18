"""Limitador de ritmo cliente (token bucket) para proveedores con tope de peticiones/min."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable


class TokenBucket:
    """Cubo de fichas con capacidad ``rpm`` y recarga continua de ``rpm`` por minuto.

    ``rpm=None`` desactiva el límite (LM Studio local).
    """

    def __init__(
        self,
        rpm: int | None,
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._rpm = rpm
        self._monotonic = monotonic
        self._sleep = sleep
        self._tokens = float(rpm) if rpm is not None else 0.0
        self._last = monotonic()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        assert self._rpm is not None
        now = self._monotonic()
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(float(self._rpm), self._tokens + elapsed * self._rpm / 60.0)

    async def acquire(self) -> None:
        """Espera (si hace falta) hasta disponer de una ficha y la consume."""
        if self._rpm is None:
            return
        async with self._lock:
            self._refill()
            if self._tokens < 1.0:
                await self._sleep((1.0 - self._tokens) * 60.0 / self._rpm)
                self._refill()
            self._tokens = max(0.0, self._tokens - 1.0)
