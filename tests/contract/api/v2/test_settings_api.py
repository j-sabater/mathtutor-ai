"""Contrato HTTP de Ajustes (spec 05 §8.4, §14.1): leer, guardar, listar modelos y "Probar"."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from tests.fakes.api_v2 import V2Env, build_v2_env

from mathtutor.core.user_config import CONFIG_FILE, NVIDIA_API_KEY, UserConfig, save_user_config
from mathtutor.documents.store import FileDocumentStore
from mathtutor.domain.memory import ArchivoDocumento, DocumentoDetalle, VerificacionDocumento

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


# ── Carpeta de documentos (spec 05 §8.4, §9.6) ──────────────────────────────
def _env_con_carpeta(tmp_path: Path) -> tuple[V2Env, Path]:
    vieja = tmp_path / "vieja"
    vieja.mkdir()
    env = build_v2_env(store=FileDocumentStore(vieja, tmp_path / "tex"))
    save_user_config(env.settings.app_data_dir, UserConfig(documents_root=str(vieja)))
    return env, vieja


def _registrar(env: V2Env, raiz: Path, ruta: str, datos: bytes) -> None:
    """Un documento de la app con su PDF en ``raiz`` (solo esos se mueven, R26)."""
    destino = raiz / ruta
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    env.repo.detalles["doc-1"] = DocumentoDetalle(
        id="doc-1",
        tipo="serie_ejercicios",
        titulo="Serie",
        version=1,
        archivos=[
            ArchivoDocumento(
                variante="enunciados",
                ruta_relativa=ruta,
                sha256=hashlib.sha256(datos).hexdigest(),
                paginas=1,
            )
        ],
        raiz_documentos=str(raiz),
        plantilla_version="v1",
        prompt_version="v1",
        verificacion=VerificacionDocumento(total=1, verificados=1),
        created_at=datetime(2026, 12, 21, tzinfo=UTC),
    )


def _config(env: V2Env) -> dict[str, object]:
    leido: dict[str, object] = json.loads(
        (env.settings.app_data_dir / CONFIG_FILE).read_text(encoding="utf-8")
    )
    return leido


def test_guardar_otros_ajustes_conserva_la_carpeta(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    with TestClient(env.app) as client:
        resp = client.put("/api/v2/settings", json=_GUARDAR)
        leido = client.get("/api/v2/settings").json()
    assert resp.status_code == 200, resp.text
    assert _config(env)["documents_root"] == str(vieja)
    assert leido["documents_root"] == str(vieja)
    assert env.store.root() == vieja


def test_carpeta_nueva_se_aplica_en_caliente_sin_mover(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    (vieja / "Ejercicios").mkdir()
    (vieja / "Ejercicios" / "a.pdf").write_bytes(b"%PDF")
    nueva = tmp_path / "nueva"
    nueva.mkdir()
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={**_GUARDAR, "documents_root": str(nueva), "mover_documentos": False},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["documents_root"] == str(nueva)
    assert env.store.root() == nueva  # la generación y la API usan ya la carpeta nueva
    assert _config(env)["documents_root"] == str(nueva)
    assert (vieja / "Ejercicios" / "a.pdf").is_file()
    assert not (nueva / "Ejercicios").exists()


def test_carpeta_nueva_moviendo_documentos(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    _registrar(env, vieja, "Ejercicios/a.pdf", b"%PDF")
    (vieja / "Ejercicios" / "del-tutor.pdf").write_bytes(b"%PDF tutor")
    nueva = tmp_path / "nueva"
    nueva.mkdir()
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={**_GUARDAR, "documents_root": str(nueva), "mover_documentos": True},
        )
    assert resp.status_code == 200, resp.text
    assert env.store.root() == nueva
    assert (nueva / "Ejercicios" / "a.pdf").is_file()
    assert not (vieja / "Ejercicios" / "a.pdf").exists()
    assert env.repo.detalles["doc-1"].raiz_documentos == str(nueva)
    # Un PDF que el grafo no conoce es del tutor: no se mueve.
    assert (vieja / "Ejercicios" / "del-tutor.pdf").read_bytes() == b"%PDF tutor"
    assert not (nueva / "Ejercicios" / "del-tutor.pdf").exists()


def test_fallo_al_mover_conserva_la_carpeta_vieja(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    _registrar(env, vieja, "Ejercicios/a.pdf", b"%PDF vieja")
    nueva = tmp_path / "nueva"
    (nueva / "Ejercicios").mkdir(parents=True)
    (nueva / "Ejercicios" / "a.pdf").write_bytes(b"%PDF ya estaba")
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={
                **_GUARDAR,
                "documents_root": str(nueva),
                "mover_documentos": True,
                "nvidia_api_key": "nvapi-no-se-guarda",
            },
        )
    assert resp.status_code == 409, resp.text
    assert "mover" in resp.json()["detail"].lower()
    assert env.store.root() == vieja
    assert _config(env)["documents_root"] == str(vieja)
    assert (vieja / "Ejercicios" / "a.pdf").read_bytes() == b"%PDF vieja"
    assert (nueva / "Ejercicios" / "a.pdf").read_bytes() == b"%PDF ya estaba"
    assert env.repo.detalles["doc-1"].raiz_documentos == str(vieja)
    assert env.app.state.secret_store.get(NVIDIA_API_KEY) is None


@pytest.mark.parametrize("caso", ["no_existe", "es_archivo", "relativa", "vacia"])
def test_carpeta_invalida_es_422(tmp_path: Path, caso: str) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    (tmp_path / "archivo.txt").write_text("x", encoding="utf-8")
    ruta = {
        "no_existe": str(tmp_path / "no-existe"),
        "es_archivo": str(tmp_path / "archivo.txt"),
        "relativa": "docs/relativa",
        "vacia": "   ",
    }[caso]
    with TestClient(env.app) as client:
        resp = client.put("/api/v2/settings", json={**_GUARDAR, "documents_root": ruta})
    assert resp.status_code == 422, resp.text
    assert env.store.root() == vieja
    assert _config(env)["documents_root"] == str(vieja)
    assert not (tmp_path / "no-existe").exists()


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="los permisos POSIX solo se comprueban sin root",
)
def test_carpeta_no_escribible_es_422(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    solo_lectura = tmp_path / "solo-lectura"
    solo_lectura.mkdir()
    solo_lectura.chmod(0o500)
    try:
        with TestClient(env.app) as client:
            resp = client.put(
                "/api/v2/settings", json={**_GUARDAR, "documents_root": str(solo_lectura)}
            )
    finally:
        solo_lectura.chmod(0o700)
    assert resp.status_code == 422, resp.text
    assert env.store.root() == vieja


def test_misma_carpeta_no_se_vuelve_a_validar_ni_mover(tmp_path: Path) -> None:
    env, vieja = _env_con_carpeta(tmp_path)
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={**_GUARDAR, "documents_root": str(vieja), "mover_documentos": True},
        )
    assert resp.status_code == 200, resp.text
    assert env.store.root() == vieja
