"""Contrato de la interfaz web servida por FastAPI (spec 05 §8, §14)."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import build_v2_env

pytestmark = pytest.mark.contract


def test_pagina_principal_tiene_las_tres_columnas_y_el_boton_del_grafo() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    html = resp.text
    for marcador in (
        'id="sidebar"',
        'id="chat"',
        'id="viewer"',
        'id="graph-toggle"',
        'id="settings-open"',
    ):
        assert marcador in html
    assert 'lang="es"' in html
    assert "window.MATHTUTOR" in html  # configuración inicial (paleta de dominio, flags)


def test_estaticos_se_sirven() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        assert client.get("/static/js/app.js").status_code == 200
        assert client.get("/static/js/graph.js").status_code == 200
        css = client.get("/static/css/app.css")
    assert css.status_code == 200
    assert "--brand-600" in css.text


def test_render_de_mensajes_por_lotes() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.post("/ui/render", json={"textos": ["**a** $x^2$", "<b>no</b>"]})
    assert resp.status_code == 200
    html = resp.json()["html"]
    assert len(html) == 2
    assert "<strong>a</strong>" in html[0] and 'class="math"' in html[0]
    assert "<b>" not in html[1]


def test_estaticos_propios_llevan_version_contra_la_cache() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        html = client.get("/").text
    assert re.search(r'/static/js/app\.js\?v=\d+"', html)
    assert re.search(r'/static/css/app\.css\?v=\d+"', html)


# ── Documentos: tarjeta, Archivo y visor PDF (spec 05 §8.3, §9.3, §9.7; Fase 4 Task 11) ──
PDFJS = "/static/vendor/pdfjs/pdf.min.mjs"
PDFJS_WORKER = "/static/vendor/pdfjs/pdf.worker.min.mjs"


@pytest.mark.parametrize("ruta", [PDFJS, PDFJS_WORKER])
def test_pdfjs_se_sirve_como_javascript(ruta: str) -> None:
    """Los navegadores rechazan un módulo ES servido con otro tipo MIME."""
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.get(ruta)
    assert resp.status_code == 200
    tipo = resp.headers["content-type"].split(";")[0].strip()
    assert tipo in ("text/javascript", "application/javascript")


def test_index_carga_documentos_y_pdfjs_local() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        html = client.get("/").text
    assert re.search(r'<script src="/static/js/documents\.js\?v=\d+"></script>', html)
    # PDF.js vendorizado (nunca CDN, spec 05 §9.1): el módulo y su worker, por URL local.
    assert f'data-pdfjs="{PDFJS}"' in html
    assert f'data-pdfjs-worker="{PDFJS_WORKER}"' in html
    assert "cdn" not in html.lower()
    for marcador in ('id="archive-search"', 'id="archive-tree"', 'id="viewer"'):
        assert marcador in html


def test_documents_js_se_sirve() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.get("/static/js/documents.js")
    assert resp.status_code == 200
    assert "window.Documents" in resp.text


def test_app_js_restaura_las_tarjetas_de_documento_al_reabrir() -> None:
    """Spec 05 §8.2 (R27): el historial pide los documentos de la conversación y los redibuja."""
    env = build_v2_env()
    with TestClient(env.app) as client:
        app_js = client.get("/static/js/app.js").text
        docs_js = client.get("/static/js/documents.js").text
    assert "/api/v2/documents?conversation_id=" in app_js
    assert "cardFromListado" in app_js and "cardFromListado: cardFromListado" in docs_js


def test_tarjeta_resume_los_descartes_y_pliega_el_detalle_de_sympy() -> None:
    """R28b: una línea corta por descarte; el detalle de SymPy, plegado y como texto."""
    env = build_v2_env()
    with TestClient(env.app) as client:
        docs_js = client.get("/static/js/documents.js").text
    assert "SymPy no confirmó la solución" in docs_js
    assert "function resumenDescarte" in docs_js
    bloque = docs_js.split("function descartesCard", 1)[1].split("\n  }\n", 1)[0]
    assert '"details"' in bloque and '"summary"' in bloque
    assert "innerHTML" not in bloque
