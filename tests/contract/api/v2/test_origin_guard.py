"""Comprobación de ``Origin`` (ruling R31): sin CORS comodín; otra web no maneja la API local."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tests.fakes.api_v2 import build_v2_env

pytestmark = pytest.mark.contract

AJENO = "https://evil.example"
PROPIO = "http://testserver"  # origen del TestClient (Host: testserver)


def test_post_con_origin_ajeno_es_403_y_no_crea_nada() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        antes = client.get("/api/v2/conversations").json()
        r = client.post("/api/v2/conversations", json={}, headers={"Origin": AJENO})
        assert r.status_code == 403
        assert client.get("/api/v2/conversations").json() == antes


@pytest.mark.parametrize("metodo", ["put", "patch", "delete"])
def test_otros_metodos_de_escritura_con_origin_ajeno_son_403(metodo: str) -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.request(metodo.upper(), "/api/v2/settings", json={}, headers={"Origin": AJENO})
        assert r.status_code == 403


def test_origin_null_es_403() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.post("/api/v2/conversations", json={}, headers={"Origin": "null"})
        assert r.status_code == 403


def test_mismo_puerto_en_otro_host_es_403() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.post(
            "/api/v2/conversations", json={}, headers={"Origin": "http://testserver.evil.example"}
        )
        assert r.status_code == 403


def test_post_del_mismo_origen_pasa() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.post("/api/v2/conversations", json={}, headers={"Origin": PROPIO})
        assert r.status_code == 201


def test_post_sin_origin_pasa() -> None:  # CLI, scripts y tests
    env = build_v2_env()
    with TestClient(env.app) as client:
        assert client.post("/api/v2/conversations", json={}).status_code == 201


def test_get_con_origin_ajeno_no_se_bloquea_y_no_lleva_cors() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.get("/api/v2/conversations", headers={"Origin": AJENO})
        assert r.status_code == 200
        assert "access-control-allow-origin" not in r.headers


def test_preflight_no_concede_cors() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.options(
            "/api/v2/settings",
            headers={"Origin": AJENO, "Access-Control-Request-Method": "PUT"},
        )
        assert "access-control-allow-origin" not in r.headers
        assert "access-control-allow-credentials" not in r.headers


def test_ws_con_origin_ajeno_se_rechaza() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(f"/ws/v2/conversations/{cid}", headers={"Origin": AJENO}),
        ):
            pass
    assert env.bus.subscriber_count == 0


def test_ws_del_mismo_origen_se_acepta() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with client.websocket_connect(
            f"/ws/v2/conversations/{cid}", headers={"Origin": PROPIO}
        ) as ws:
            assert ws is not None


# ── Host de loopback (R33, DNS rebinding) ──────────────────────────────

REBIND = {"Host": "evil.example:8000", "Origin": "http://evil.example:8000"}


@pytest.mark.parametrize("metodo", ["GET", "PUT"])
def test_host_ajeno_con_origin_coherente_se_rechaza(metodo: str) -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.request(metodo, "/api/v2/settings", json={}, headers=REBIND)
        assert r.status_code in (400, 403)
        assert "nvidia" not in r.text


def test_host_ajeno_sin_origin_tambien_se_rechaza() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        r = client.get("/api/v2/conversations", headers={"Host": "evil.example:8000"})
        assert r.status_code in (400, 403)


def test_ws_con_host_ajeno_se_rechaza() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
    # La URL absoluta fija el Host del handshake (el TestClient usa "testserver" si no).
    with (
        TestClient(env.app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            f"ws://evil.example:8000/ws/v2/conversations/{cid}",
            headers={"Origin": "http://evil.example:8000"},
        ),
    ):
        pass
    assert env.bus.subscriber_count == 0


@pytest.mark.parametrize(
    "base", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000"]
)
def test_hosts_de_loopback_pasan(base: str) -> None:
    env = build_v2_env()
    with TestClient(env.app, base_url=base) as client:
        assert client.get("/api/v2/conversations").status_code == 200
        r = client.post("/api/v2/conversations", json={}, headers={"Origin": base})
        assert r.status_code == 201
        cid = r.json()["id"]
        ws_url = base.replace("http://", "ws://") + f"/ws/v2/conversations/{cid}"
        with client.websocket_connect(ws_url, headers={"Origin": base}) as ws:
            assert ws is not None
