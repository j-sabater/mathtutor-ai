"""Tests de conversión de fechas Neo4j → ``datetime`` en los mappers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from neo4j.time import DateTime as Neo4jDateTime

from mathtutor.graph.mappers import map_record_to_conversacion

ESPERADO = datetime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)


def _row(instante: object) -> dict[str, object]:
    return {
        "id": "c1",
        "titulo": "Regla de la cadena",
        "estado": "activa",
        "created_at": instante,
        "updated_at": instante,
    }


@pytest.mark.unit
def test_map_conversacion_accepts_neo4j_datetime() -> None:
    """El driver devuelve ``neo4j.time.DateTime`` para propiedades ``datetime()``."""
    instante = Neo4jDateTime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)
    conversacion = map_record_to_conversacion(_row(instante))

    assert conversacion.created_at == ESPERADO


@pytest.mark.unit
def test_map_conversacion_accepts_iso_string() -> None:
    conversacion = map_record_to_conversacion(_row("2026-12-17T10:30:00+00:00"))

    assert conversacion.updated_at == ESPERADO


@pytest.mark.unit
def test_map_conversacion_rejects_missing_datetime() -> None:
    with pytest.raises(ValueError):
        map_record_to_conversacion(_row(None))
