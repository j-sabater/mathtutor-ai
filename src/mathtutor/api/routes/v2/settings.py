"""Ajustes (spec 05 §8.4, §14.1): leer, guardar, listar modelos y probarlos."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Final, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import SecretStr
from returns.result import Failure

from mathtutor.agent.conversation.service import ConversationService
from mathtutor.api.dependencies import (
    get_conversation_service,
    get_document_store,
    get_llm_factory,
    get_memory_repository,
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
    load_user_config,
    save_user_config,
)
from mathtutor.documents.store import DocumentStoreSaga, probe_writable
from mathtutor.domain.memory import DocumentoEnRaiz
from mathtutor.graph.repositories import MemoryRepository
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.catalog import list_models

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v2/settings", tags=["v2-settings"])

APP_VERSION: Final = "0.1.0"
_SIN_MEMORIA = "No se pudo registrar el cambio de carpeta en la memoria."

Ajustes = Annotated[Settings, Depends(get_settings)]
Factoria = Annotated[AgentLLMFactory, Depends(get_llm_factory)]
Almacen = Annotated[SecretStore, Depends(get_secret_store)]
Conversaciones = Annotated[ConversationService, Depends(get_conversation_service)]
Documentos = Annotated[DocumentStoreSaga, Depends(get_document_store)]
Memoria = Annotated[MemoryRepository, Depends(get_memory_repository)]


def llm_configurado(settings: Settings) -> bool:
    """``True`` si hay modelo de conversación (o LLM guionizado de test)."""
    return bool(settings.llm_model_chat) or bool(settings.llm_override)


def _ajustes_out(settings: Settings, store: SecretStore, raiz: Path | None) -> AjustesOut:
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
        documents_root=str(raiz) if raiz is not None else None,
        version=APP_VERSION,
        almacen_secretos=store.backend,
    )


def _limpio(valor: str | None) -> str | None:
    valor = (valor or "").strip()
    return valor or None


async def _carpeta_nueva(valor: str | None, actual: Path | None) -> Path | None:
    """Carpeta de documentos pedida si cambia (``None`` si no); 422 si no es utilizable."""
    if valor is None:
        return None
    if not valor.strip():
        raise HTTPException(422, detail="Escribe la ruta de la carpeta de documentos.")
    nueva = Path(valor.strip())
    if not nueva.is_absolute():
        raise HTTPException(422, detail="La carpeta de documentos debe ser una ruta absoluta.")
    if actual is not None and nueva == actual:
        return None
    sonda = await probe_writable(nueva)
    if isinstance(sonda, Failure):
        raise HTTPException(
            422,
            detail=f"La carpeta {nueva} no existe o no se puede escribir en ella. Elige otra.",
        )
    return nueva


@dataclass(frozen=True)
class _CambioCarpeta:
    """Lo que hizo un cambio de carpeta, para deshacerlo exactamente (R26)."""

    movidos: list[str]
    ids: list[str]


async def _cambiar_carpeta(
    documentos: DocumentStoreSaga,
    memoria: MemoryRepository,
    actual: Path | None,
    nueva: Path,
    mover: bool,
) -> _CambioCarpeta:
    """Pasa el almacén a ``nueva``; al mover, solo los PDFs de la app (R25, R26).

    Lee del grafo los documentos con raíz ``actual`` y mueve exactamente sus archivos: los PDFs
    propios del tutor no se tocan. Actualiza ``raiz_documentos`` por id solo en los documentos
    cuyos archivos se movieron. Si mover falla: 409 y nada cambia. Si el grafo falla tras mover:
    vuelven exactamente los archivos movidos, el grafo no cambia y 503.
    """
    docs: list[DocumentoEnRaiz] = []
    if mover and actual is not None:
        leidos = await memoria.list_documentos_en_raiz(str(actual))
        if isinstance(leidos, Failure):
            logger.error("documents_root_graph_failed", error=leidos.failure().message)
            raise HTTPException(503, detail=_SIN_MEMORIA + " La carpeta sigue siendo la anterior.")
        docs = leidos.unwrap()
    rutas = list(dict.fromkeys(a.ruta_relativa for d in docs for a in d.archivos))
    movido = await documentos.move_root(nueva, rutas)
    if isinstance(movido, Failure):
        logger.warning("documents_root_move_failed", error=movido.failure().message)
        raise HTTPException(
            409,
            detail="No se pudieron mover los documentos a la carpeta nueva "
            f"({movido.failure().message}). La carpeta sigue siendo la anterior.",
        )
    movidos = movido.unwrap()
    hechos = set(movidos)
    ids = [d.id for d in docs if any(a.ruta_relativa in hechos for a in d.archivos)]
    if ids and actual is not None:  # solo hay ``ids`` si se movió desde ``actual``
        grafo = await memoria.update_raiz_documentos(ids, str(nueva))
        if isinstance(grafo, Failure):
            logger.error("documents_root_graph_failed", error=grafo.failure().message)
            atras = await documentos.move_root(actual, movidos)
            if isinstance(atras, Failure):
                logger.error("documents_root_rollback_failed", error=atras.failure().message)
                raise HTTPException(
                    500,
                    detail="No se pudo registrar la carpeta nueva en la memoria ni devolver los "
                    f"documentos a la anterior ({atras.failure().message}). Revisa {nueva}.",
                )
            raise HTTPException(
                503,
                detail=_SIN_MEMORIA + " Los documentos se han devuelto a la carpeta anterior, "
                "que sigue siendo la elegida.",
            )
    logger.info("documents_root_changed", movidos=len(movidos), documentos=len(ids))
    return _CambioCarpeta(movidos=movidos, ids=ids)


async def _deshacer_cambio(
    documentos: DocumentStoreSaga,
    memoria: MemoryRepository,
    actual: Path,
    cambio: _CambioCarpeta,
) -> None:
    """Deshace exactamente ``cambio`` (mejor esfuerzo) si no se pudo guardar ``config.json``."""
    if cambio.ids:
        grafo = await memoria.update_raiz_documentos(cambio.ids, str(actual))
        if isinstance(grafo, Failure):
            logger.error("documents_root_rollback_failed", error=grafo.failure().message)
    atras = await documentos.move_root(actual, cambio.movidos)
    if isinstance(atras, Failure):
        logger.error("documents_root_rollback_failed", error=atras.failure().message)


@router.get("")
async def leer_ajustes(settings: Ajustes, store: Almacen, documentos: Documentos) -> AjustesOut:
    """Ajustes vigentes, sin secretos."""
    return _ajustes_out(settings, store, documentos.root())


@router.put("")
async def guardar_ajustes(
    body: AjustesIn,
    request: Request,
    settings: Ajustes,
    store: Almacen,
    factory: Factoria,
    conversaciones: Conversaciones,
    documentos: Documentos,
    memoria: Memoria,
) -> AjustesOut:
    """Guarda los ajustes y los aplica sin reiniciar (el siguiente turno usa el modelo nuevo).

    La carpeta de documentos se valida antes de tocar nada (422). Si cambia, el almacén compartido
    con ``generar_documento`` pasa a la nueva (moviendo o no los PDFs); si mover falla, 409 y
    todo sigue como estaba. Al mover, el grafo pasa los documentos a la carpeta nueva (R25).
    """
    actual = documentos.root()
    nueva = await _carpeta_nueva(body.documents_root, actual)
    raiz_config = (
        str(nueva) if nueva is not None else load_user_config(settings.app_data_dir).documents_root
    )
    config = UserConfig(
        llm_provider=body.llm_provider,
        nvidia_base_url=body.nvidia_base_url.strip(),
        lmstudio_base_url=body.lmstudio_base_url.strip(),
        llm_model_chat=_limpio(body.llm_model_chat),
        llm_model_vision=_limpio(body.llm_model_vision),
        documents_root=raiz_config,
    )
    cambio: _CambioCarpeta | None = None
    if nueva is not None:
        cambio = await _cambiar_carpeta(documentos, memoria, actual, nueva, body.mover_documentos)
    guardado = save_user_config(settings.app_data_dir, config)
    if isinstance(guardado, Failure):
        if cambio is not None and actual is not None:
            await _deshacer_cambio(documentos, memoria, actual, cambio)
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
            "documents_root": documentos.root(),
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
    return _ajustes_out(nuevos, store, documentos.root())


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
