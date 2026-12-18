"""Tests de conversión de fechas Neo4j → ``datetime`` en los mappers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from neo4j.time import DateTime as Neo4jDateTime

from mathtutor.graph.mappers import map_node_to_intento


def _intento_props(created_at: object) -> dict[str, object]:
    return {
        "id": "int-1",
        "ejercicio_id": "EJ-DER-001",
        "alumna_id": "alumna_principal",
        "imagenes": [],
        "latex_extraido": "3x^2",
        "pasos_structurados": "[]",
        "estado": "corregido",
        "puntuacion": 7.5,
        "metadatos_ocr": "{}",
        "created_at": created_at,
    }


@pytest.mark.unit
def test_map_intento_accepts_neo4j_datetime() -> None:
    """El driver devuelve ``neo4j.time.DateTime`` para propiedades ``datetime()``."""
    neo_dt = Neo4jDateTime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)

    intento = map_node_to_intento(_intento_props(neo_dt))

    assert isinstance(intento.created_at, datetime)
    assert intento.created_at == datetime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)


@pytest.mark.unit
def test_map_intento_still_accepts_iso_string() -> None:
    intento = map_node_to_intento(_intento_props("2026-12-17T10:30:00+00:00"))

    assert intento.created_at == datetime(2026, 12, 17, 10, 30, 0, tzinfo=UTC)


def _ejercicio_props(pasos: object) -> dict[str, object]:
    return {
        "id": "EJ-DER-001",
        "enunciado_latex": "x^2",
        "enunciado_texto": "Deriva x^2",
        "tipo": "derivar_funcion",
        "dificultad": 1,
        "tiempo_estimado": 5,
        "fuente": "banco_ejercicios",
        "solucion_canonica_latex": "2x",
        "pasos_solucion": pasos,
        "created_at": "2026-12-17T10:30:00+00:00",
        "updated_at": "2026-12-17T10:30:00+00:00",
    }


@pytest.mark.unit
@pytest.mark.parametrize("pasos", [["2x"], '["2x"]'], ids=["lista_neo4j", "json_legacy"])
def test_map_ejercicio_accepts_native_list_and_json(pasos: object) -> None:
    """``create_exercise``/``upsert`` guardan una lista nativa; datos antiguos, JSON."""
    from mathtutor.graph.mappers import map_node_to_ejercicio

    assert map_node_to_ejercicio(_ejercicio_props(pasos)).pasos_solucion == ["2x"]
