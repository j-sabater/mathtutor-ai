"""Reloj inyectable para lógica dependiente del tiempo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Fuente de tiempo actual (con zona horaria)."""

    def now(self) -> datetime:
        """Devuelve el instante actual."""
        ...


class SystemClock:
    """Reloj real en UTC."""

    def now(self) -> datetime:
        """Devuelve la hora actual en UTC."""
        return datetime.now(UTC)


class FixedClock:
    """Reloj fijo para tests; avanza solo con ``advance``."""

    def __init__(self, instant: datetime) -> None:
        self._instant = instant

    def now(self) -> datetime:
        """Devuelve el instante fijado."""
        return self._instant

    def advance(self, seconds: float) -> None:
        """Avanza el reloj ``seconds`` segundos."""
        self._instant += timedelta(seconds=seconds)
