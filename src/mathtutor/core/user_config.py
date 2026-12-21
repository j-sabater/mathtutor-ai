"""Ajustes editables desde la UI (spec 05 §8.4): ``config.json`` + almacén de secretos.

Prioridad de valores: ``.env`` < ``config.json`` < secreto guardado. ``config.json`` vive en la
carpeta de datos de la app y nunca contiene la API key. La key se guarda con ``keyring``
(Administrador de credenciales de Windows); si no hay un backend real de ``keyring`` (WSL o Linux
sin Secret Service), en ``secrets.json`` con permisos 600 en la misma carpeta (excepción de
desarrollo documentada en spec 05 §8.4).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.core.config import Settings
from mathtutor.core.logging import get_logger

logger = get_logger(__name__)

CONFIG_FILE: Final = "config.json"
SECRETS_FILE: Final = "secrets.json"
KEYRING_SERVICE: Final = "MathTutor"
NVIDIA_API_KEY: Final = "nvidia_api_key"


class UserConfig(BaseModel):
    """Contenido de ``config.json``: solo valores no secretos; ``None`` = usar ``.env``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    llm_provider: Literal["nvidia", "lmstudio"] | None = None
    nvidia_base_url: str | None = None
    lmstudio_base_url: str | None = None
    llm_model_chat: str | None = None
    llm_model_vision: str | None = None
    documents_root: str | None = None


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        if mode is not None:
            os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_user_config(data_dir: Path) -> UserConfig:
    """Lee ``config.json``; si falta o es inválido devuelve una configuración vacía."""
    path = data_dir / CONFIG_FILE
    if not path.is_file():
        return UserConfig()
    try:
        return UserConfig.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        logger.warning("user_config_invalid", path=str(path), error=str(exc))
        return UserConfig()


def save_user_config(data_dir: Path, config: UserConfig) -> Result[None, str]:
    """Escribe ``config.json`` de forma atómica."""
    try:
        _write_atomic(data_dir / CONFIG_FILE, config.model_dump_json(indent=2))
    except OSError as exc:
        return Failure(f"No se pudo guardar {CONFIG_FILE}: {exc}")
    return Success(None)


class SecretStore(Protocol):
    """Almacén de secretos de la app (API keys)."""

    @property
    def backend(self) -> Literal["keyring", "archivo"]: ...

    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> Result[None, str]: ...

    def delete(self, name: str) -> Result[None, str]: ...


class KeyringSecretStore:
    """Secretos en el almacén del sistema (Windows: Administrador de credenciales)."""

    @property
    def backend(self) -> Literal["keyring", "archivo"]:
        return "keyring"

    def get(self, name: str) -> str | None:
        import keyring
        from keyring.errors import KeyringError

        try:
            value = keyring.get_password(KEYRING_SERVICE, name)
        except KeyringError as exc:
            logger.warning("keyring_get_failed", name=name, error=type(exc).__name__)
            return None
        return value or None

    def set(self, name: str, value: str) -> Result[None, str]:
        import keyring
        from keyring.errors import KeyringError

        try:
            keyring.set_password(KEYRING_SERVICE, name, value)
        except KeyringError as exc:
            return Failure(f"No se pudo guardar el secreto en keyring: {type(exc).__name__}")
        return Success(None)

    def delete(self, name: str) -> Result[None, str]:
        import keyring
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except PasswordDeleteError:
            return Success(None)
        except KeyringError as exc:
            return Failure(f"No se pudo borrar el secreto de keyring: {type(exc).__name__}")
        return Success(None)


class FileSecretStore:
    """Respaldo de desarrollo: ``secrets.json`` con permisos 600 (solo el usuario)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def backend(self) -> Literal["keyring", "archivo"]:
        return "archivo"

    def _read(self) -> dict[str, str]:
        if not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _write(self, data: dict[str, str]) -> Result[None, str]:
        try:
            _write_atomic(self._path, json.dumps(data), mode=0o600)
        except OSError as exc:
            return Failure(f"No se pudo guardar {self._path.name}: {exc}")
        return Success(None)

    def get(self, name: str) -> str | None:
        return self._read().get(name) or None

    def set(self, name: str, value: str) -> Result[None, str]:
        data = self._read()
        data[name] = value
        return self._write(data)

    def delete(self, name: str) -> Result[None, str]:
        data = self._read()
        if name not in data:
            return Success(None)
        del data[name]
        return self._write(data)


def _keyring_usable() -> bool:
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return False
    backend = keyring.get_keyring()
    # El backend "fail" (o uno sin prioridad) significa que no hay almacén real del sistema.
    return not isinstance(backend, fail.Keyring) and getattr(backend, "priority", 0) > 0


def select_secret_store(data_dir: Path) -> SecretStore:
    """``keyring`` si hay un backend real; si no, ``secrets.json`` en la carpeta de datos."""
    if _keyring_usable():
        return KeyringSecretStore()
    return FileSecretStore(data_dir / SECRETS_FILE)


def apply_user_config(settings: Settings, config: UserConfig, nvidia_key: str | None) -> Settings:
    """Superpone ``config.json`` y el secreto guardado sobre los ajustes de ``.env``."""
    update: dict[str, object] = {k: v for k, v in config.model_dump().items() if v is not None}
    if nvidia_key:
        update["nvidia_api_key"] = SecretStr(nvidia_key)
    return settings.model_copy(update=update)


def effective_settings(settings: Settings, store: SecretStore | None = None) -> Settings:
    """Ajustes efectivos al arrancar: ``.env`` + ``config.json`` + secreto guardado."""
    store = store or select_secret_store(settings.app_data_dir)
    config = load_user_config(settings.app_data_dir)
    return apply_user_config(settings, config, store.get(NVIDIA_API_KEY))
