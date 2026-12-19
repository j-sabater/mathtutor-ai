"""Esquemas HTTP de Ajustes (spec 05 §8.4, §14.1).

MVP: los ajustes se leen pero no se editan desde la UI (``editable=False``); se cambian en
``.env`` hasta que exista ``config.json`` + ``keyring`` (fase de escritorio). Nunca se devuelve
la API key: solo si está configurada.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from mathtutor.llm.protocol import ModelCapabilities


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AjustesOut(_Frozen):
    """Respuesta de ``GET /api/v2/settings``."""

    llm_provider: Literal["nvidia", "lmstudio"]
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
    editable: bool = False


class ErrorLLMOut(_Frozen):
    """Error de la sonda del modelo."""

    code: str
    message: str


class PruebaLLMOut(_Frozen):
    """Respuesta de ``POST /api/v2/settings/llm/test`` (modelo de conversación)."""

    ok: bool
    provider: str
    model: str | None
    capacidades: ModelCapabilities | None = None
    error: ErrorLLMOut | None = None
