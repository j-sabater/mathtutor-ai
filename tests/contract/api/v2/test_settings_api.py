"""Contrato HTTP de Ajustes (spec 05 §8.4, §14.1): leer, guardar, listar modelos y "Probar"."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import build_v2_env

from mathtutor.core.user_config import CONFIG_FILE, NVIDIA_API_KEY

pytestmark = pytest.mark.contract


def test_ajustes_no_exponen_secretos() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/settings")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["llm_provider"] == "nvidia"
    assert body["nvidia_api_key_configurada"] is False
    assert body["editable"] is True
    assert body["almacen_secretos"] == "archivo"
    assert body["llm_configurado"] is True  # el LLM guionizado de test cuenta como configurado
    assert "password" not in resp.text.lower() and 'nvidia_api_key"' not in resp.text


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


_GUARDAR = {
    "llm_provider": "lmstudio",
    "nvidia_base_url": "https://integrate.api.nvidia.com/v1",
    "lmstudio_base_url": "http://localhost:1234/v1",
    "llm_model_chat": "qwen-local",
    "llm_model_vision": "",
}


def test_guardar_aplica_en_caliente_y_persiste_sin_secretos() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.put("/api/v2/settings", json={**_GUARDAR, "nvidia_api_key": "nvapi-123"})
        leido = client.get("/api/v2/settings").json()
    assert resp.status_code == 200, resp.text
    assert "nvapi-123" not in resp.text
    assert leido["llm_provider"] == "lmstudio"
    assert leido["llm_model_chat"] == "qwen-local"
    assert leido["llm_model_vision"] is None
    assert leido["nvidia_api_key_configurada"] is True
    # La factoría y el estado de la app usan ya los ajustes nuevos.
    assert env.app.state.llm_factory.settings.llm_model_chat == "qwen-local"
    assert env.app.state.settings.nvidia_api_key.get_secret_value() == "nvapi-123"
    # config.json sin la key; la key en el almacén de secretos.
    config = json.loads((env.settings.app_data_dir / CONFIG_FILE).read_text(encoding="utf-8"))
    assert config["llm_model_chat"] == "qwen-local"
    assert "nvapi-123" not in json.dumps(config)
    assert env.app.state.secret_store.get(NVIDIA_API_KEY) == "nvapi-123"


def test_key_ausente_no_se_toca_y_vacia_se_borra() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        client.put("/api/v2/settings", json={**_GUARDAR, "nvidia_api_key": "nvapi-123"})
        sin_tocar = client.put("/api/v2/settings", json=_GUARDAR).json()
        borrada = client.put("/api/v2/settings", json={**_GUARDAR, "nvidia_api_key": ""}).json()
    assert sin_tocar["nvidia_api_key_configurada"] is True
    assert borrada["nvidia_api_key_configurada"] is False
    assert env.app.state.secret_store.get(NVIDIA_API_KEY) is None


def test_guardar_valida_el_proveedor() -> None:
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.put("/api/v2/settings", json={**_GUARDAR, "llm_provider": "openai"})
    assert resp.status_code == 422


@respx.mock
def test_listar_modelos_usa_la_key_enviada() -> None:
    ruta = respx.get("https://integrate.api.nvidia.com/v1/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "b/m2"}, {"id": "a/m1"}]})
    )
    env = build_v2_env()
    with TestClient(env.app) as client:
        resp = client.post(
            "/api/v2/settings/llm/models",
            json={"llm_provider": "nvidia", "nvidia_api_key": "nvapi-xyz"},
        )
    assert resp.json() == {"provider": "nvidia", "modelos": ["a/m1", "b/m2"], "error": None}
    assert ruta.calls.last.request.headers["Authorization"] == "Bearer nvapi-xyz"


@respx.mock
def test_listar_modelos_key_rechazada() -> None:
    respx.get("http://localhost:1234/v1/models").mock(return_value=httpx.Response(401))
    env = build_v2_env()
    with TestClient(env.app) as client:
        body = client.post("/api/v2/settings/llm/models", json={"llm_provider": "lmstudio"}).json()
    assert body["modelos"] == []
    assert body["error"]["code"] == "AUTH"


def test_probar_vision_sin_modelo() -> None:
    env = build_v2_env()
    env.app.state.settings = env.settings.model_copy(update={"llm_override": None})
    with TestClient(env.app) as client:
        body = client.post("/api/v2/settings/llm/test?role=vision").json()
    assert body["ok"] is False
    assert body["error"]["code"] == "NOT_CONFIGURED"
