"""Dependencias FastAPI (DI para runtime del agente, repositorios, LLM, OCR, etc.).

Los objetos de larga vida (driver Neo4j, grafo compilado) los crea el ``lifespan`` de
``api/main.py`` y se guardan en ``app.state``; aquí solo se leen. Los tests sustituyen
estas dependencias con ``app.dependency_overrides``.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence

import httpx
from fastapi import Request
from neo4j import AsyncSession, AsyncTransaction
from returns.result import Failure
from starlette.requests import HTTPConnection

from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.agent.tools.error_classifier import ErrorClassifierEngine
from mathtutor.agent.tools.protocols import SymPyToolProtocol
from mathtutor.agent.workflows.main_graph import AgentRuntime
from mathtutor.core.clock import Clock
from mathtutor.core.config import Settings, settings
from mathtutor.core.logging import get_logger
from mathtutor.graph.repositories import MemoryRepository
from mathtutor.graph.session import get_neo4j_session, get_neo4j_transaction
from mathtutor.ingestion.pipeline import OCRPipeline
from mathtutor.llm.factory import LLMFactory
from mathtutor.llm.protocol import LLMProtocol

logger = get_logger(__name__)

#: Descarga las imágenes de un intento a partir de sus URLs.
ImageFetcher = Callable[[Sequence[str]], Awaitable[list[bytes]]]


# ── Agent runtime ──────────────────────────────────────────────────────


def get_agent_runtime(request: Request) -> AgentRuntime:
    """Grafo compilado + repositorios abiertos por el ``lifespan``."""
    runtime: AgentRuntime = request.app.state.agent_runtime
    return runtime


async def _download_images(urls: Sequence[str]) -> list[bytes]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        images: list[bytes] = []
        for url in urls:
            resp = await client.get(url)
            resp.raise_for_status()
            images.append(resp.content)
        return images


def get_image_fetcher() -> ImageFetcher:
    """Descarga HTTP de imágenes (sustituible en tests)."""
    return _download_images


# ── API v2 (servicios abiertos por el lifespan en ``app.state``) ───────


def get_conversation_service(conn: HTTPConnection) -> ConversationService:
    """Servicio de conversaciones (turnos en segundo plano)."""
    service: ConversationService = conn.app.state.conversation_service
    return service


def get_proposal_service(conn: HTTPConnection) -> ProposalService:
    """Servicio de aprobación/descarte/reversión de propuestas."""
    service: ProposalService = conn.app.state.proposal_service
    return service


def get_memory_repository(conn: HTTPConnection) -> MemoryRepository:
    """Repositorio de memoria de la alumna (Neo4j)."""
    repo: MemoryRepository = conn.app.state.memory_repository
    return repo


def get_event_bus(conn: HTTPConnection) -> EventBus:
    """Bus de eventos del chat."""
    bus: EventBus = conn.app.state.event_bus
    return bus


def get_clock(conn: HTTPConnection) -> Clock:
    """Reloj de la aplicación."""
    clock: Clock = conn.app.state.clock
    return clock


# ── Database Dependencies ──────────────────────────────────────────────


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency para sesión Neo4j (read)."""
    async for session in get_neo4j_session():
        yield session


async def get_db_transaction() -> AsyncGenerator[AsyncTransaction, None]:
    """Dependency para transacción Neo4j (write)."""
    async for tx in get_neo4j_transaction():
        yield tx


# ── Builders usados por el lifespan ────────────────────────────────────


def build_llm(config: Settings) -> LLMProtocol | None:
    """Proveedor LLM configurado, o ``None`` si falta la clave, el paquete o el proveedor.

    Sin LLM el flujo de corrección funciona igual (el LLM no corrige: P1); solo la
    recomendación pasa a elegir ejercicios existentes en lugar de generarlos.
    """
    missing_key = (config.v1_llm_provider == "anthropic" and not config.anthropic_api_key) or (
        config.v1_llm_provider == "openai" and not config.openai_api_key
    )
    if missing_key:
        logger.warning("llm_disabled", provider=config.v1_llm_provider, reason="missing_api_key")
        return None
    try:
        result = LLMFactory.create(config.v1_llm_provider)
    except RuntimeError as e:  # paquete opcional del proveedor no instalado
        logger.warning("llm_disabled", provider=config.v1_llm_provider, reason=str(e))
        return None
    if isinstance(result, Failure):
        logger.warning(
            "llm_disabled", provider=config.v1_llm_provider, reason=str(result.failure())
        )
        return None
    return result.unwrap()


def build_ocr_pipeline(config: Settings) -> OCRPipeline:
    """Pipeline OCR híbrido (local → fallback) según configuración."""
    # Importar aquí: las estrategias cargan dependencias opcionales pesadas
    from mathtutor.ingestion.strategies.api_mathpix import MathpixStrategy
    from mathtutor.ingestion.strategies.local_pix2text import Pix2TextStrategy

    local = None
    fallback = None

    if config.ocr_local_enabled:
        local = Pix2TextStrategy(
            model_path=config.ocr_local_model,
            device=config.ocr_local_device,
        )

    fallback_enabled = (
        config.ocr_fallback_enabled
        and config.ocr_fallback_provider == "mathpix"
        and config.mathpix_app_id
    )
    if fallback_enabled:
        fallback = MathpixStrategy(
            app_id=config.mathpix_app_id,
            app_key=config.mathpix_app_key,
        )

    return OCRPipeline(
        local_strategy=local,
        fallback_strategy=fallback,
        confidence_threshold=0.7,
    )


# ── Dependencias sueltas (endpoints que no pasan por el grafo) ─────────


async def get_llm() -> LLMProtocol:
    """Dependency para proveedor LLM configurado."""
    result = LLMFactory.create()
    if isinstance(result, Failure):
        raise RuntimeError(f"LLM initialization failed: {result.failure()}")
    return result.unwrap()


async def get_ocr_pipeline() -> OCRPipeline:
    """Dependency para pipeline OCR híbrido (local + fallback)."""
    return build_ocr_pipeline(settings)


async def get_sympy_tool() -> SymPyToolProtocol:
    """Dependency para herramienta SymPy determinista."""
    from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool

    return Latex2SymPyTool(timeout_seconds=settings.sympy_timeout_seconds)


async def get_error_classifier() -> ErrorClassifierEngine:
    """Dependency para motor de clasificación de errores."""
    from mathtutor.agent.tools.error_classifier import create_error_classifier

    return create_error_classifier()
