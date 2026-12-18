"""Contrato HTTP de conversaciones, mensajes y estado de la alumna (API v2)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import build_v2_env

from mathtutor.api.main import create_app
from mathtutor.llm.fake import FakeAgentLLM, ScriptedTurn
from mathtutor.llm.protocol import ConversationStreamEvent

pytestmark = pytest.mark.contract


def _crear(client: TestClient, titulo: str | None = None) -> str:
    resp = client.post("/api/v2/conversations", json={"titulo": titulo})
    assert resp.status_code == 201, resp.text
    cid: str = resp.json()["id"]
    return cid


def test_crear_listar_y_editar_conversacion() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = _crear(client, "Derivadas")
        lista = client.get("/api/v2/conversations").json()
        assert [c["id"] for c in lista] == [cid]
        assert lista[0]["titulo"] == "Derivadas"
        assert lista[0]["estado"] == "activa"

        editada = client.patch(f"/api/v2/conversations/{cid}", json={"titulo": "Límites"})
        assert editada.status_code == 200
        assert editada.json()["titulo"] == "Límites"

        client.patch(f"/api/v2/conversations/{cid}", json={"archivada": True})
        assert client.get("/api/v2/conversations").json() == []
        archivadas = client.get("/api/v2/conversations", params={"incluir_archivadas": True})
        assert [c["estado"] for c in archivadas.json()] == ["archivada"]


def test_patch_errores_404_y_422() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = _crear(client, "x")
        vacio = client.patch(f"/api/v2/conversations/{cid}", json={"titulo": "  "})
        assert vacio.status_code == 422
        assert vacio.json()["code"] == "INVALID"
        assert set(vacio.json()) == {"code", "message", "codigos"}
        falta = client.patch("/api/v2/conversations/nope", json={"titulo": "a"})
        assert falta.status_code == 404
        assert falta.json()["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v2/conversations", {"titulo": "a", "extra": 1}),
        ("patch", "/api/v2/conversations/x", {"titulo": "a", "extra": 1}),
        ("post", "/api/v2/conversations/x/messages", {"texto": "a", "extra": 1}),
        ("post", "/api/v2/proposals/x/approve", {"resumen": "a", "extra": 1}),
    ],
)
def test_campos_desconocidos_dan_422(method: str, path: str, body: dict[str, object]) -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        assert client.request(method, path, json=body).status_code == 422


def test_enviar_mensaje_202_e_historial() -> None:
    env = build_v2_env()
    env.llm.script_turns(ScriptedTurn(text="Hola, ¿qué repasamos?"))
    with TestClient(env.app) as client:
        cid = _crear(client)
        resp = client.post(f"/api/v2/conversations/{cid}/messages", json={"texto": "Hola"})
        assert resp.status_code == 202
        assert resp.json()["turn_id"]
        # Espera a que el turno acabe dentro del bucle del cliente.
        client.portal.call(env.service.esperar, cid)  # type: ignore[union-attr]
        msgs = client.get(f"/api/v2/conversations/{cid}/messages").json()
        assert [(m["rol"], m["texto"]) for m in msgs] == [
            ("tutor", "Hola"),
            ("asistente", "Hola, ¿qué repasamos?"),
        ]


def test_enviar_mensaje_errores() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = _crear(client)
        vacio = client.post(f"/api/v2/conversations/{cid}/messages", json={"texto": " "})
        assert (vacio.status_code, vacio.json()["code"]) == (422, "INVALID")
        falta = client.post("/api/v2/conversations/nope/messages", json={"texto": "a"})
        assert (falta.status_code, falta.json()["code"]) == (404, "NOT_FOUND")
        assert client.get("/api/v2/conversations/nope/messages").status_code == 404


class _GatedLLM(FakeAgentLLM):
    """LLM que no responde hasta que se abre ``gate`` (turno en curso determinista)."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()

    async def stream_turn(self, **kwargs: Any) -> AsyncIterator[ConversationStreamEvent]:
        await self.gate.wait()
        async for ev in super().stream_turn(**kwargs):
            yield ev


def test_segundo_mensaje_con_turno_en_curso_da_409() -> None:
    llm = _GatedLLM()
    llm.script_turns(ScriptedTurn(text="uno"))
    env = build_v2_env(llm=llm)
    with TestClient(env.app) as client:
        cid = _crear(client)
        url = f"/api/v2/conversations/{cid}/messages"
        assert client.post(url, json={"texto": "a"}).status_code == 202
        segundo = client.post(url, json={"texto": "b"})
        assert (segundo.status_code, segundo.json()["code"]) == (409, "CONFLICT")
        client.portal.call(llm.gate.set)  # type: ignore[union-attr]
        client.portal.call(env.service.esperar, cid)  # type: ignore[union-attr]


def test_student_status() -> None:
    env = build_v2_env()
    env.repo.bloque_actual = "Derivadas"
    with TestClient(env.app) as client:
        body = client.get("/api/v2/student/status").json()
    assert body["bloque_actual"] == "Derivadas"
    assert body["pendientes"] == 0


def test_rutas_v1_solo_con_include_v1() -> None:
    sin = set(create_app().openapi()["paths"])
    con = set(create_app(include_v1=True).openapi()["paths"])
    assert "/health" in sin
    assert "/api/v2/conversations" in sin
    assert not any(p.startswith(("/api/ingest", "/api/correction")) for p in sin)
    assert any(p.startswith("/api/ingest") for p in con)
    assert "/api/v2/conversations" in con
