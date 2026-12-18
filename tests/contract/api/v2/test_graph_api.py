"""Contrato HTTP del panel del grafo (spec 05 §10, §14.1; spec 01 §4.10)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import AHORA, build_v2_env

from mathtutor.domain.memory import (
    CambioPropuesto,
    Direccion,
    EstadoPropuesta,
    Intensidad,
    ObservacionResumen,
    Propuesta,
    TipoPropuesta,
)

pytestmark = pytest.mark.contract


def _pendiente_sobre(codigo: str) -> Propuesta:
    return Propuesta(
        id="p1",
        conversacion_id="c1",
        tipo=TipoPropuesta.OBSERVACION,
        estado=EstadoPropuesta.PENDIENTE,
        texto_origen="Le cuesta la cadena",
        resumen="Dificultad con la cadena",
        direccion=Direccion.DIFICULTAD,
        intensidad=Intensidad.MODERADA,
        cambios=[
            CambioPropuesto(concepto_codigo=codigo, estimacion_inicial=0.5, nivel_propuesto=0.35)
        ],
        created_at=AHORA,
    )


def test_grafo_devuelve_nodos_con_dominio_pendientes_y_aristas() -> None:
    env = build_v2_env()
    env.repo.add_prerrequisito("DER-02", "DER-01")
    env.repo.add_observacion(
        ObservacionResumen(
            id="o1",
            fecha=AHORA,
            resumen="Bien con la derivada en un punto",
            direccion="progreso",
            conceptos=["DER-01"],
        )
    )
    env.repo.propuestas["p1"] = _pendiente_sobre("DER-02")
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/graph")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    nodos = {n["codigo"]: n for n in body["nodos"]}
    assert set(nodos) == {"DER-01", "DER-02"}
    assert nodos["DER-01"]["nivel"] == 0.5
    assert nodos["DER-01"]["observaciones"] == 1
    assert nodos["DER-01"]["pendiente"] is False
    assert nodos["DER-02"]["nivel"] is None
    assert nodos["DER-02"]["pendiente"] is True
    assert body["aristas"] == [{"origen": "DER-01", "destino": "DER-02"}]


def test_grafo_ignora_propuestas_ya_resueltas() -> None:
    env = build_v2_env()
    env.repo.propuestas["p1"] = _pendiente_sobre("DER-02").model_copy(
        update={"estado": EstadoPropuesta.DESCARTADA}
    )
    with TestClient(env.app) as client:
        nodos = {n["codigo"]: n for n in client.get("/api/v2/graph").json()["nodos"]}
    assert nodos["DER-02"]["pendiente"] is False


def test_detalle_de_concepto_y_404() -> None:
    env = build_v2_env()
    env.repo.add_prerrequisito("DER-02", "DER-01")
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/graph/concepts/DER-02")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["codigo"] == "DER-02"
        assert [p["codigo"] for p in body["prerrequisitos"]] == ["DER-01"]
        assert "frecuencia_evau" in body

        falta = client.get("/api/v2/graph/concepts/NO-EXISTE")
        assert falta.status_code == 404
        assert falta.json()["code"] == "NOT_FOUND"
