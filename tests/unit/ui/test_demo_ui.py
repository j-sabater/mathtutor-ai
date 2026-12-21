"""El servidor de demostración de la UI (``tests.fakes.demo_ui``) genera documentos de verdad.

Comprueba la herramienta de desarrollo de la Task 11 de la Fase 4: el PDF falso lleva texto
buscable y la serie inicial de la demo pasa por el subflujo real (SymPy) hasta el Archivo.
"""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from tests.fakes.demo_ui import build_demo, pdf_con_texto

pytestmark = pytest.mark.unit


def test_pdf_con_texto_es_legible_y_buscable() -> None:
    pdf = pdf_con_texto([["Calcula la derivada (1)"], ["Página dos"]])
    lector = PdfReader(io.BytesIO(pdf))
    assert len(lector.pages) == 2
    assert "Calcula la derivada (1)" in lector.pages[0].extract_text()
    assert "gina dos" in lector.pages[1].extract_text()


def test_demo_arranca_con_una_serie_en_el_archivo() -> None:
    env, raiz = build_demo()
    with TestClient(env.app) as client:
        docs = client.get("/api/v2/documents").json()
        assert [d["tipo"] for d in docs] == ["serie_ejercicios"]
        pdf = client.get(f"/api/v2/documents/{docs[0]['id']}/files/enunciados")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert raiz is not None and len(list(raiz.rglob("*.pdf"))) == 2
