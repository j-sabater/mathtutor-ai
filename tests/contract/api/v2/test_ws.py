"""Contrato del WebSocket ``/ws/v2/conversations/{id}``."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tests.fakes.api_v2 import V2Env, build_v2_env

from mathtutor.agent.services.proposals import ProponerObservacionInput
from mathtutor.domain.memory import Direccion, Intensidad
from mathtutor.llm.fake import ScriptedTurn

pytestmark = pytest.mark.contract


def _hasta(ws: Any, tipo: str) -> list[dict[str, Any]]:
    vistos: list[dict[str, Any]] = []
    while True:
        ev = ws.receive_json()
        vistos.append(ev)
        if ev["type"] == tipo:
            return vistos


def test_ws_recibe_turno_completo() -> None:
    env = build_v2_env()
    env.llm.script_turns(ScriptedTurn(text="Hola, ¿qué repasamos?"))
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with client.websocket_connect(f"/ws/v2/conversations/{cid}") as ws:
            turn_id = client.post(
                f"/api/v2/conversations/{cid}/messages", json={"texto": "Hola"}
            ).json()["turn_id"]
            eventos = _hasta(ws, "turn.finished")
    tipos = [e["type"] for e in eventos]
    assert tipos[0] == "turn.started"
    assert tipos[-1] == "turn.finished"
    assert "message.delta" in tipos
    assert {e["turn_id"] for e in eventos} == {turn_id}
    assert eventos[-1]["data"]["texto"] == "Hola, ¿qué repasamos?"


def _proponer(env: V2Env, client: TestClient, cid: str) -> str:
    entrada = ProponerObservacionInput(
        resumen="r",
        direccion=Direccion.DIFICULTAD,
        intensidad=Intensidad.LEVE,
        conceptos=["DER-01"],
    )
    res = client.portal.call(env.proposals.proponer_observacion, cid, "t", entrada)  # type: ignore[union-attr]
    return str(res.unwrap().id)


@pytest.mark.parametrize("accion", ["approve", "discard"])
def test_ws_recibe_memory_updated_tras_resolver(accion: str) -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        pid = _proponer(env, client, cid)
        with client.websocket_connect(f"/ws/v2/conversations/{cid}") as ws:
            assert client.post(f"/api/v2/proposals/{pid}/{accion}").status_code == 200
            ev = ws.receive_json()
    assert ev["type"] == "memory.updated"
    assert ev["conversacion_id"] == "*"


def test_ws_conversacion_inexistente_se_cierra() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client, pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/v2/conversations/nope"):
            pass
    assert exc.value.code == 4404
    assert env.bus.subscriber_count == 0


def test_ws_se_desuscribe_al_desconectar() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with client.websocket_connect(f"/ws/v2/conversations/{cid}"):
            assert env.bus.subscriber_count == 1
    assert env.bus.subscriber_count == 0
