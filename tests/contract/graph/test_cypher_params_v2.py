"""Contrato de las queries Cypher v2: solo ``$params`` y los nombres que usa el repositorio."""

from __future__ import annotations

import re

import pytest

from mathtutor.graph.queries import CYPHER_QUERIES

pytestmark = pytest.mark.contract

# Parámetros que cada query declara (contrato con Neo4jMemoryRepository).
EXPECTED_PARAMS: dict[str, dict[str, set[str]]] = {
    "conversaciones": {
        "create_conversacion": {"id", "titulo"},
        "get_conversacion": {"id"},
        "list_conversaciones": {"incluir_archivadas"},
        "update_conversacion": {"id", "titulo", "estado"},
        "touch_conversacion": {"id"},
    },
    "propuestas": {
        "create_propuesta": {
            "id",
            "conversacion_id",
            "tipo",
            "texto_origen",
            "resumen",
            "direccion",
            "intensidad",
            "cambios_json",
            "patrones",
            "patrones_nuevos_json",
            "bloque_actual",
        },
        "get_propuesta": {"id"},
        "list_propuestas": {"estado", "conversacion_id"},
        "bloquear_propuesta": {"propuesta_id"},
        "bloquear_alumna": {"alumna_id"},
        "aprobar_comprobar": {"propuesta_id"},
        "aprobar_crear_observacion": {
            "propuesta_id",
            "observacion_id",
            "resumen",
            "direccion",
            "intensidad",
        },
        "aprobar_aplicar_cambio": {
            "propuesta_id",
            "observacion_id",
            "alumna_id",
            "cambio_id",
            "concepto_codigo",
            "nivel_nuevo",
        },
        "aprobar_enlazar_patron": {"propuesta_id", "observacion_id", "codigo"},
        "aprobar_crear_patron": {
            "propuesta_id",
            "id",
            "codigo",
            "nombre",
            "descripcion",
            "concepto_codigo",
            "severidad",
            "ejemplo_latex",
            "correccion_latex",
        },
        "aprobar_marcar": {
            "propuesta_id",
            "resumen",
            "editada",
            "cambios_json",
            "patrones",
            "patrones_nuevos_json",
        },
        "descartar": {"id"},
        "reversion_contexto": {"propuesta_id", "alumna_id"},
        "revertir_cambio": {
            "propuesta_id",
            "alumna_id",
            "cambio_id",
            "concepto_codigo",
            "nivel_restaurado",
        },
        "revertir_borrar_mastery": {
            "propuesta_id",
            "alumna_id",
            "cambio_id",
            "concepto_codigo",
        },
        "revertir_marcar": {"propuesta_id"},
        "revertir_patron_referencias": {"propuesta_id", "codigos"},
        "revertir_borrar_patron": {"propuesta_id", "codigos"},
    },
    "memoria": {
        "vecindario": {"codigo", "alumna_id", "max_observaciones", "max_documentos"},
        "niveles": {"codigos", "alumna_id"},
        "estado_alumna": {"alumna_id", "max_observaciones"},
        "bloque_actual": set(),
        "historial_observaciones": {"concepto_codigo", "incluir_revertidas", "limite"},
        "todos_conceptos_texto": set(),
        "buscar_patrones": {"texto", "concepto_codigo", "limite"},
        "patrones_existentes": {"codigos"},
        "conceptos_existentes": {"codigos"},
        "contar_pendientes": set(),
        "estado_linea": {"alumna_id"},
        "grafo_panel": {"alumna_id"},
    },
}

_PARAM = re.compile(r"\$([A-Za-z_]\w*)")
# Interpolación estilo f-string/format dentro del Cypher: {nombre}, %s, %(x)s
_INTERPOLATION = re.compile(r"\{\s*[A-Za-z_]\w*\s*\}|%\(?\w*\)?s")


def _code(query: str) -> str:
    return "\n".join(ln for ln in query.splitlines() if not ln.strip().startswith("//"))


def _all_cases() -> list[tuple[str, str]]:
    return [(cat, name) for cat, names in EXPECTED_PARAMS.items() for name in names]


@pytest.mark.parametrize(("category", "name"), _all_cases())
def test_query_exists_and_declares_only_expected_params(category: str, name: str) -> None:
    assert name in CYPHER_QUERIES[category], f"falta {category}.{name}"
    code = _code(CYPHER_QUERIES[category][name])
    assert code.strip(), f"{category}.{name} vacía"
    assert set(_PARAM.findall(code)) == EXPECTED_PARAMS[category][name]


@pytest.mark.parametrize(("category", "name"), _all_cases())
def test_query_has_no_string_interpolation(category: str, name: str) -> None:
    code = _code(CYPHER_QUERIES[category][name])
    assert not _INTERPOLATION.search(code)
    assert not any(ln.strip().startswith("--") for ln in code.splitlines()), (
        "Cypher no admite comentarios '--'; usa '//'"
    )


@pytest.mark.parametrize("category", list(EXPECTED_PARAMS))
def test_no_unexpected_queries(category: str) -> None:
    assert set(CYPHER_QUERIES[category]) == set(EXPECTED_PARAMS[category])
