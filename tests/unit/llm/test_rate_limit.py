"""TokenBucket: limitador de ritmo cliente (spec 03 §A1.3)."""

from __future__ import annotations

import pytest

from mathtutor.llm.rate_limit import TokenBucket


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.mark.unit
@pytest.mark.asyncio
async def test_41st_acquire_sleeps_one_and_a_half_seconds() -> None:
    clock = _Clock()
    bucket = TokenBucket(40, clock.monotonic, clock.sleep)
    for _ in range(40):
        await bucket.acquire()
    assert clock.sleeps == []
    await bucket.acquire()
    assert clock.sleeps == [pytest.approx(1.5)]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rpm_none_never_sleeps() -> None:
    clock = _Clock()
    bucket = TokenBucket(None, clock.monotonic, clock.sleep)
    for _ in range(500):
        await bucket.acquire()
    assert clock.sleeps == []
