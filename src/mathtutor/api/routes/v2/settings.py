"""Ajustes (spec 05 §8.4, §14.1): leer, guardar, listar modelos y probarlos."""

from __future__ import annotations

from typing import Annotated, Final, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import SecretStr
from returns.result import Failure

from mathtutor.agent.conversation.service import ConversationService
from mathtutor.api.dependencies import (
    get_conversation_service,
    get_llm_factory,
    get_secret_store,
    get_settings,
)
from mathtutor.api.schemas.v2.settings import (
    AjustesIn,
    AjustesOut,
    ErrorLLMOut,
    ModelosIn,
    ModelosOut,
    PruebaLLMOut,
)
from mathtutor.core.config import Settings
from mathtutor.core.logging import get_logger
from mathtutor.core.user_config import (
    NVIDIA_API_KEY,
    SecretStore,
    UserConfig,
    apply_user_config,
    save_user_config,
)
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.catalog import list_models

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v2/settings", tags=["v2-settings"])

APP_VERSION: Final = "0.1.0"

Ajustes = Annotated[Settings, Depends(get_settings)]
Factoria = Annotated[AgentLLMFactory, Depends(get_llm_factory)]
Almacen = Annotated[SecretStore, Depends(get_secret_store)]
Conversaciones = Annotated[ConversationService, Depends(get_conversation_service)]


def llm_configurado(settings: Settings) -> bool:
    """``True`` si hay modelo de conversación (o LLM guionizado de test)."""
    return bool(settings.llm_model_chat) or bool(settings.llm_override)


def _ajustes_out(settings: Settings, store: SecretStore) -> AjustesOut:
    return AjustesOut(
        llm_provider=settings.llm_provider,
        llm_model_chat=settings.llm_model_chat,
        llm_model_vision=settings.llm_model_vision,
        nvidia_base_url=settings.nvidia_base_url,
        lmstudio_base_url=settings.lmstudio_base_url,
        nvidia_api_key_configurada=bool(settings.nvidia_api_key.get_secret_value()),
        llm_configurado=llm_configurado(settings),
        briefing_variant=settings.briefing_variant,
        app_data_dir=str(settings.app_data_dir),
        version=APP_VERSION,
        almacen_secretos=store.backend,
    )


def _limpio(valor: str | None) -> str | None:
    valor = (valor or "").strip()
    return valor or None


@router.get("")
async def leer_ajustes(settings: Ajustes, store: Almacen) -> AjustesOut:
    """Ajustes vigentes, sin secretos."""
    return _ajustes_out(settings, store)


@router.put("")
async def guardar_ajustes(
    body: AjustesIn,
    request: Request,
    settings: Ajustes,
    store: Almacen,
    factory: Factoria,
    conversaciones: Conversaciones,
) -> AjustesOut:
    """Guarda los ajustes y los aplica sin reiniciar (el siguiente turno usa el modelo nuevo)."""
    config = UserConfig(
        llm_provider=body.llm_provider,
        nvidia_base_url=body.nvidia_base_url.strip(),
        lmstudio_base_url=body.lmstudio_base_url.strip(),
        llm_model_chat=_limpio(body.llm_model_chat),
        llm_model_vision=_limpio(body.llm_model_vision),
    )
    guardado = save_user_config(settings.app_data_dir, config)
    if isinstance(guardado, Failure):
        raise HTTPException(500, detail=guardado.failure())

    if body.nvidia_api_key is not None:
        key = body.nvidia_api_key.get_secret_value().strip()
        res = store.set(NVIDIA_API_KEY, key) if key else store.delete(NVIDIA_API_KEY)
        if isinstance(res, Failure):
            raise HTTPException(500, detail=res.failure())
    else:
        key = settings.nvidia_api_key.get_secret_value()

    # Los modelos de config son la elección explícita del tutor: vacío = sin configurar.
    nuevos = apply_user_config(settings, config, None).model_copy(
        update={
            "llm_model_chat": config.llm_model_chat,
            "llm_model_vision": config.llm_model_vision,
            "nvidia_api_key": SecretStr(key),
        }
    )
    request.app.state.settings = nuevos
    await factory.reconfigure(nuevos)
    conversaciones.set_proveedor(nuevos.llm_provider)
    logger.info(
        "settings_saved",
        provider=nuevos.llm_provider,
        model_chat=nuevos.llm_model_chat,
        model_vision=nuevos.llm_model_vision,
        secret_backend=store.backend,
    )
    return _ajustes_out(nuevos, store)


@router.post("/llm/models")
async def listar_modelos(body: ModelosIn, settings: Ajustes) -> ModelosOut:
    """Modelos del proveedor indicado; usa los valores guardados si no se envían otros."""
    nvidia = body.llm_provider == "nvidia"
    base_url = _limpio(body.base_url) or (
        settings.nvidia_base_url if nvidia else settings.lmstudio_base_url
    )
    key = ""
    if nvidia:
        enviada = body.nvidia_api_key.get_secret_value().strip() if body.nvidia_api_key else ""
        key = enviada or settings.nvidia_api_key.get_secret_value()
    async with httpx.AsyncClient() as client:
        res = await list_models(client, provider=body.llm_provider, base_url=base_url, api_key=key)
    if isinstance(res, Failure):
        e = res.failure()
        return ModelosOut(
            provider=body.llm_provider, error=ErrorLLMOut(code=e.code, message=e.message)
        )
    return ModelosOut(provider=body.llm_provider, modelos=res.unwrap())


@router.post("/llm/test")
async def probar_llm(
    settings: Ajustes,
    factory: Factoria,
    role: Annotated[Literal["chat", "vision"], Query()] = "chat",
) -> PruebaLLMOut:
    """Sondea el modelo guardado del rol (herramientas, JSON, visión) como ``llm probe``."""
    model = settings.llm_model_chat if role == "chat" else settings.llm_model_vision
    if not model and not settings.llm_override:
        nombre = "conversación" if role == "chat" else "visión"
        return PruebaLLMOut(
            ok=False,
            provider=settings.llm_provider,
            model=None,
            error=ErrorLLMOut(
                code="NOT_CONFIGURED",
                message=f"No hay modelo de {nombre}: elígelo en Ajustes y guarda.",
            ),
        )
    res = await factory.probe(role)
    if isinstance(res, Failure):
        e = res.failure()
        return PruebaLLMOut(
            ok=False,
            provider=settings.llm_provider,
            model=model,
            error=ErrorLLMOut(code=e.code, message=e.message),
        )
    return PruebaLLMOut(
        ok=True, provider=settings.llm_provider, model=model, capacidades=res.unwrap()
    )
