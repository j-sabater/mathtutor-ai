"""Esquemas HTTP de Ajustes (spec 05 §8.4, §14.1).

Los ajustes se editan desde la UI: los no secretos van a ``config.json`` y la API key al almacén
de secretos (``keyring`` o ``secrets.json`` en desarrollo). La key nunca se devuelve: solo si está
configurada.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from mathtutor.llm.protocol import ModelCapabilities

Proveedor = Literal["nvidia", "lmstudio"]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AjustesOut(_Frozen):
    """Respuesta de ``GET``/``PUT /api/v2/settings``."""

    llm_provider: Proveedor
    llm_model_chat: str | None
    llm_model_vision: str | None
    nvidia_base_url: str
    lmstudio_base_url: str
    nvidia_api_key_configurada: bool
    llm_configurado: bool
    briefing_variant: Literal["grafo", "log_plano"]
    app_data_dir: str
    documents_root: str | None = None
    version: str
    almacen_secretos: Literal["keyring", "archivo"]
    editable: bool = True


class AjustesIn(_Frozen):
    """Cuerpo de ``PUT /api/v2/settings``.

    ``nvidia_api_key``: ``None`` = no tocar la guardada; ``""`` = borrarla; otro valor = guardarla.
    Un modelo vacío o ``None`` deja ese rol sin configurar.

    ``documents_root``: ``None`` = no cambiar la carpeta de documentos; si no, ruta absoluta de
    una carpeta que existe y admite escritura (422 si no). ``mover_documentos`` decide si los PDFs
    de la carpeta anterior se mueven a la nueva o se dejan donde están (spec 05 §9.6).
    """

    llm_provider: Proveedor
    nvidia_base_url: str = Field(min_length=1, max_length=500)
    lmstudio_base_url: str = Field(min_length=1, max_length=500)
    llm_model_chat: str | None = Field(default=None, max_length=200)
    llm_model_vision: str | None = Field(default=None, max_length=200)
    nvidia_api_key: SecretStr | None = None
    documents_root: str | None = Field(default=None, max_length=1000)
    mover_documentos: bool = False


class ErrorLLMOut(_Frozen):
    """Error de la sonda o del catálogo de modelos."""

    code: str
    message: str


class PruebaLLMOut(_Frozen):
    """Respuesta de ``POST /api/v2/settings/llm/test``."""

    ok: bool
    provider: str
    model: str | None
    capacidades: ModelCapabilities | None = None
    error: ErrorLLMOut | None = None


class ModelosIn(_Frozen):
    """Cuerpo de ``POST /api/v2/settings/llm/models``: valores aún sin guardar (opcionales)."""

    llm_provider: Proveedor
    base_url: str | None = Field(default=None, max_length=500)
    nvidia_api_key: SecretStr | None = None


class ModelosOut(_Frozen):
    """Modelos disponibles en el proveedor."""

    provider: str
    modelos: list[str] = Field(default_factory=list)
    error: ErrorLLMOut | None = None
