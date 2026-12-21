"""Contrato de las queries Cypher de documentos y valoraciones (solo ``$params``)."""

from __future__ import annotations

import re

import pytest

from mathtutor.graph.queries import CYPHER_QUERIES

pytestmark = pytest.mark.contract

EXPECTED_PARAMS: dict[str, set[str]] = {
    "get_documento": {"id"},
    "list_documentos": {"tipo", "texto", "limite"},
    "crear_documento": {
        "id",
        "conversacion_id",
        "tipo",
        "titulo",
        "version",
        "archivos_json",
        "raiz_documentos",
        "plantilla_version",
        "prompt_version",
        "verificacion_json",
    },
    "enlazar_version": {"id", "version_de"},
    "enlazar_conceptos": {"id", "codigos"},
    "enlazar_patrones": {"id", "codigos"},
    "crear_ejercicio": {
        "id",
        "ejercicio_id",
        "orden",
        "enunciado_latex",
        "enunciado_texto",
        "tipo",
        "dificultad",
        "tiempo_estimado",
        "metadata_json",
        "solucion_canonica_latex",
        "expresion_principal_latex",
        "pasos_solucion",
    },
    "crear_valoracion": {"id", "documento_id", "positiva", "motivo", "comentario"},
    "referencias": {"codigo", "n"},
}

_PARAM = re.compile(r"\$([A-Za-z_]\w*)")
_INTERPOLATION = re.compile(r"\{\s*[A-Za-z_]\w*\s*\}|%\(?\w*\)?s")


def _code(query: str) -> str:
    return "\n".join(ln for ln in query.splitlines() if not ln.strip().startswith("//"))


@pytest.mark.parametrize("name", list(EXPECTED_PARAMS))
def test_query_declares_only_expected_params(name: str) -> None:
    code = _code(CYPHER_QUERIES["documentos"][name])
    assert code.strip()
    assert set(_PARAM.findall(code)) == EXPECTED_PARAMS[name]


@pytest.mark.parametrize("name", list(EXPECTED_PARAMS))
def test_query_has_no_interpolation_or_double_dash_comments(name: str) -> None:
    code = _code(CYPHER_QUERIES["documentos"][name])
    assert not _INTERPOLATION.search(code)
    assert not any(ln.strip().startswith("--") for ln in code.splitlines())


def test_no_unexpected_queries() -> None:
    assert set(CYPHER_QUERIES["documentos"]) == set(EXPECTED_PARAMS)


def test_text_search_is_not_regex_nor_fulltext() -> None:
    """El texto del LLM/tutor solo se usa con CONTAINS: nada de ``=~`` ni índices Lucene."""
    code = _code(CYPHER_QUERIES["documentos"]["list_documentos"])
    assert "=~" not in code
    assert "fulltext" not in code.lower()
    assert "CONTAINS toLower($texto)" in code


def test_exercises_are_always_generated_and_verified() -> None:
    """RN-10: ``fuente`` y ``verificado`` son literales de la query, no parámetros."""
    code = _code(CYPHER_QUERIES["documentos"]["crear_ejercicio"])
    assert 'fuente: "generado"' in code
    assert "verificado: true" in code
