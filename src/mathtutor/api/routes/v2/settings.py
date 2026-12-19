"""Ajustes (spec 05 §8.4, §14.1): lectura y prueba del modelo de conversación."""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends
from returns.result import Failure

from mathtutor.api.dependencies import get_llm_factory, get_settings
from mathtutor.api.schemas.v2.settings import AjustesOut, ErrorLLMOut, PruebaLLMOut
from mathtutor.core.config import Settings
from mathtutor.llm.agent_factory import AgentLLMFactory

router = APIRouter(prefix="/api/v2/settings", tags=["v2-settings"])

APP_VERSION: Final = "0.1.0"

Ajustes = Annotated[Settings, Depends(get_settings)]
Factoria = Annotated[AgentLLMFactory, Depends(get_llm_factory)]


def llm_configurado(settings: Settings) -> bool:
    """``True`` si hay modelo de conversación (o LLM guionizado de test)."""
    return bool(settings.llm_model_chat) or bool(settings.llm_override)


@router.get("")
async def leer_ajustes(settings: Ajustes) -> AjustesOut:
    """Ajustes vigentes, sin secretos."""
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
    )


@router.post("/llm/test")
async def probar_llm(settings: Ajustes, factory: Factoria) -> PruebaLLMOut:
    """Sondea el modelo de chat (herramientas, JSON, visión) como ``mathtutor llm probe``."""
    model = settings.llm_model_chat
    if not llm_configurado(settings):
        return PruebaLLMOut(
            ok=False,
            provider=settings.llm_provider,
            model=None,
            error=ErrorLLMOut(
                code="NOT_CONFIGURED",
                message="No hay modelo de conversación: define LLM_MODEL_CHAT en .env.",
            ),
        )
    res = await factory.probe("chat")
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
