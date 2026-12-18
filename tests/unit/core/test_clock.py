"""Tests del reloj inyectable."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mathtutor.core.clock import FixedClock, SystemClock


@pytest.mark.unit
def test_fixed_clock_returns_given_instant() -> None:
    t = datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("Europe/Madrid"))
    assert FixedClock(t).now() == t


@pytest.mark.unit
def test_fixed_clock_advance() -> None:
    t = datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("Europe/Madrid"))
    clock = FixedClock(t)
    clock.advance(90)
    assert (clock.now() - t).total_seconds() == 90


@pytest.mark.unit
def test_system_clock_is_utc_aware() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None and now.utcoffset().total_seconds() == 0  # type: ignore[union-attr]
