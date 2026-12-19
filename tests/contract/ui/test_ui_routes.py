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
