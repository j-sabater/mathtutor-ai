"""Contrato HTTP de Ajustes en el MVP (spec 05 §8.4, §14.1): lectura y "Probar"."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import build_v2_env

pytestmark = pytest.mark.contract


def test_ajustes_no_exponen_secretos() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/settings")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["llm_provider"] == "nvidia"
    assert body["nvidia_api_key_configurada"] is False
    assert body["editable"] is False
    assert body["llm_configurado"] is True  # el LLM guionizado de test cuenta como configurado
    texto = resp.text.lower()
    assert "password" not in texto and "secret" not in texto


def test_probar_modelo_devuelve_capacidades() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.post("/api/v2/settings/llm/test")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert set(body["capacidades"]) == {"tools", "json_schema", "vision", "context_tokens"}
    assert body["error"] is None


def test_sin_modelo_el_chat_no_esta_configurado() -> None:
    env = build_v2_env()
    env.app.state.settings = env.settings.model_copy(
        update={"llm_override": None, "llm_model_chat": None}
    )
    with TestClient(env.app) as client:
        body = client.get("/api/v2/settings").json()
        probe = client.post("/api/v2/settings/llm/test").json()
    assert body["llm_configurado"] is False
    assert probe["ok"] is False
    assert probe["error"]["code"] == "NOT_CONFIGURED"
