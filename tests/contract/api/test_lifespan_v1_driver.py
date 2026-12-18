"""``lifespan``: con ``include_v1`` cierra el driver singleton de v1 tras los servicios v2."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

import mathtutor.api.main as main_mod
from mathtutor.api.main import create_app, lifespan

pytestmark = pytest.mark.contract


def _patch(monkeypatch: pytest.MonkeyPatch, orden: list[str]) -> None:
    @asynccontextmanager
    async def fake_v2(_settings: Any) -> AsyncIterator[Any]:
        yield SimpleNamespace(
            clock=None, memory=None, proposals=None, bus=None, conversations=None, driver=None
        )
        orden.append("v2_cerrado")

    @asynccontextmanager
    async def fake_v1_runtime(**_kw: Any) -> AsyncIterator[Any]:
        yield object()
        orden.append("v1_runtime_cerrado")

    async def fake_close_neo4j() -> None:
        orden.append("close_neo4j")

    monkeypatch.setattr(main_mod, "build_v2_services", fake_v2)
    monkeypatch.setattr(main_mod, "open_agent_runtime", fake_v1_runtime)
    monkeypatch.setattr(main_mod, "build_ocr_pipeline", lambda _s: None)
    monkeypatch.setattr(main_mod, "build_llm", lambda _s: None)
    monkeypatch.setattr(
        main_mod.Neo4jRepositories, "from_driver", classmethod(lambda cls, *_a: None)
    )
    monkeypatch.setattr(main_mod, "close_neo4j", fake_close_neo4j)


@pytest.mark.asyncio
async def test_include_v1_closes_v1_driver_after_v2_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orden: list[str] = []
    _patch(monkeypatch, orden)

    async with lifespan(create_app(include_v1=True)):
        assert orden == []

    assert orden == ["v1_runtime_cerrado", "v2_cerrado", "close_neo4j"]


@pytest.mark.asyncio
async def test_without_v1_the_v1_driver_is_not_touched(monkeypatch: pytest.MonkeyPatch) -> None:
    orden: list[str] = []
    _patch(monkeypatch, orden)

    async with lifespan(create_app()):
        pass

    assert orden == ["v2_cerrado"]
