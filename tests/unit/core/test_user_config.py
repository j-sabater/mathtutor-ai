"""Ajustes editables: ``config.json``, almacén de secretos y prioridad de valores (spec 05 §8.4)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from pydantic import SecretStr
from returns.result import Success

from mathtutor.core import user_config as uc
from mathtutor.core.config import Settings


def _settings(tmp_path: Path, **kw: object) -> Settings:
    base = Settings(_env_file=None)
    return base.model_copy(update={"app_data_dir": tmp_path, **kw})


def test_config_ausente_o_invalido_es_vacio(tmp_path: Path) -> None:
    assert uc.load_user_config(tmp_path) == uc.UserConfig()
    (tmp_path / uc.CONFIG_FILE).write_text("{no json", encoding="utf-8")
    assert uc.load_user_config(tmp_path) == uc.UserConfig()


def test_config_ida_y_vuelta_sin_secretos(tmp_path: Path) -> None:
    cfg = uc.UserConfig(llm_provider="lmstudio", llm_model_chat="qwen")
    assert uc.save_user_config(tmp_path, cfg) == Success(None)
    assert uc.load_user_config(tmp_path) == cfg
    assert "key" not in (tmp_path / uc.CONFIG_FILE).read_text(encoding="utf-8")


def test_secretos_en_archivo_con_permisos_600(tmp_path: Path) -> None:
    store = uc.FileSecretStore(tmp_path / uc.SECRETS_FILE)
    assert store.backend == "archivo"
    assert store.get(uc.NVIDIA_API_KEY) is None
    assert store.set(uc.NVIDIA_API_KEY, "nvapi-x") == Success(None)
    assert store.get(uc.NVIDIA_API_KEY) == "nvapi-x"
    if os.name == "posix":
        mode = stat.S_IMODE((tmp_path / uc.SECRETS_FILE).stat().st_mode)
        assert mode == 0o600
    assert store.delete(uc.NVIDIA_API_KEY) == Success(None)
    assert store.get(uc.NVIDIA_API_KEY) is None
    assert store.delete("no-existe") == Success(None)


def test_sin_backend_real_de_keyring_se_usa_el_archivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uc, "_keyring_usable", lambda: False)
    assert uc.select_secret_store(tmp_path).backend == "archivo"
    monkeypatch.setattr(uc, "_keyring_usable", lambda: True)
    assert uc.select_secret_store(tmp_path).backend == "keyring"


def test_prioridad_env_config_secreto(tmp_path: Path) -> None:
    s = _settings(tmp_path, llm_model_chat="env-model", nvidia_api_key=SecretStr("env-key"))
    cfg = uc.UserConfig(llm_model_chat="ui-model")
    out = uc.apply_user_config(s, cfg, "stored-key")
    assert out.llm_model_chat == "ui-model"
    assert out.nvidia_api_key.get_secret_value() == "stored-key"
    assert out.llm_provider == s.llm_provider  # None en config → valor de .env
    sin_secreto = uc.apply_user_config(s, uc.UserConfig(), None)
    assert sin_secreto.nvidia_api_key.get_secret_value() == "env-key"


def test_ajustes_efectivos_leen_disco(tmp_path: Path) -> None:
    store = uc.FileSecretStore(tmp_path / uc.SECRETS_FILE)
    store.set(uc.NVIDIA_API_KEY, "k")
    uc.save_user_config(tmp_path, uc.UserConfig(llm_provider="lmstudio"))
    out = uc.effective_settings(_settings(tmp_path), store)
    assert out.llm_provider == "lmstudio"
    assert out.nvidia_api_key.get_secret_value() == "k"
