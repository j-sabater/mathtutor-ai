"""Contrato HTTP de propuestas (API v2): listar, aprobar, descartar, revertir."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from returns.result import Failure
from tests.fakes.api_v2 import V2Env, build_v2_env

from mathtutor.agent.services.proposals import ProponerObservacionInput
from mathtutor.domain.memory import Direccion, Intensidad

pytestmark = pytest.mark.contract


def _proponer(env: V2Env, client: TestClient) -> tuple[str, str]:
    """Crea una conversación y una propuesta pendiente; devuelve ``(conversacion_id, id)``."""
    cid: str = client.post("/api/v2/conversations", json={}).json()["id"]
    entrada = ProponerObservacionInput(
        resumen="Confunde la regla de la cadena",
        direccion=Direccion.DIFICULTAD,
        intensidad=Intensidad.LEVE,
        conceptos=["DER-01"],
    )
    res = client.portal.call(env.proposals.proponer_observacion, cid, "texto", entrada)  # type: ignore[union-attr]
    assert not isinstance(res, Failure), res
    return cid, res.unwrap().id


def test_listar_filtra_por_estado_y_conversacion() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid, pid = _proponer(env, client)
        pend = client.get("/api/v2/proposals", params={"status": "pending"}).json()
        assert [p["id"] for p in pend] == [pid]
        assert client.get("/api/v2/proposals", params={"status": "approved"}).json() == []
        por_conv = client.get("/api/v2/proposals", params={"conversation_id": cid}).json()
        assert [p["id"] for p in por_conv] == [pid]
        assert client.get("/api/v2/proposals", params={"conversation_id": "otra"}).json() == []
        assert client.get("/api/v2/proposals", params={"status": "bogus"}).status_code == 422


def test_aprobar_descartar_revertir_ciclo() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        _, pid = _proponer(env, client)
        assert client.post(f"/api/v2/proposals/{pid}/revert").status_code == 409
        ok = client.post(f"/api/v2/proposals/{pid}/approve")
        assert ok.status_code == 200
        assert ok.json()["propuesta_id"] == pid
        assert client.post(f"/api/v2/proposals/{pid}/approve").status_code == 409
        assert client.post(f"/api/v2/proposals/{pid}/discard").status_code == 409
        rev = client.post(f"/api/v2/proposals/{pid}/revert")
        assert rev.status_code == 200
        assert rev.json()["propuesta_id"] == pid
        listado = client.get("/api/v2/proposals", params={"status": "reverted"}).json()
        assert [p["id"] for p in listado] == [pid]


def test_descartar() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        _, pid = _proponer(env, client)
        resp = client.post(f"/api/v2/proposals/{pid}/discard")
        assert resp.status_code == 200
        assert resp.json() == {"propuesta_id": pid}


def test_aprobar_con_edicion_y_edicion_invalida() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        _, pid = _proponer(env, client)
        mala = client.post(
            f"/api/v2/proposals/{pid}/approve",
            json={"niveles": [{"concepto_codigo": "NO-EXISTE", "nivel": 0.4}]},
        )
        assert mala.status_code == 422
        assert mala.json()["code"] == "INVALID"
        assert mala.json()["codigos"]
        ok = client.post(
            f"/api/v2/proposals/{pid}/approve",
            json={"niveles": [{"concepto_codigo": "DER-01", "nivel": 0.4}], "resumen": "Editado"},
        )
        assert ok.status_code == 200
        assert ok.json()["editada"] is True


@pytest.mark.parametrize("accion", ["approve", "discard", "revert"])
def test_propuesta_inexistente_da_404(accion: str) -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.post(f"/api/v2/proposals/nope/{accion}")
        assert (resp.status_code, resp.json()["code"]) == (404, "NOT_FOUND")
