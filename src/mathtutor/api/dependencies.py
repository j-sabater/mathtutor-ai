"""Dependencias FastAPI de la API v2.

Los servicios de larga vida (driver Neo4j, runtime de conversación) los crea el ``lifespan`` de
``api/main.py`` con ``build_v2_services`` y se guardan en ``app.state``; aquí solo se leen. Los
tests sustituyen estas dependencias con ``app.dependency_overrides``.
"""

from __future__ import annotations

from starlette.requests import HTTPConnection

from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import Clock
from mathtutor.core.config import Settings
from mathtutor.core.user_config import SecretStore, select_secret_store
from mathtutor.documents.store import DocumentStoreSaga
from mathtutor.graph.repositories import MemoryRepository
from mathtutor.llm.agent_factory import AgentLLMFactory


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


def get_settings(conn: HTTPConnection) -> Settings:
    """Ajustes con los que arrancaron los servicios."""
    settings: Settings = conn.app.state.settings
    return settings


def get_llm_factory(conn: HTTPConnection) -> AgentLLMFactory:
    """Factoría de LLM compartida con el agente (cachea adaptadores y capacidades)."""
    factory: AgentLLMFactory = conn.app.state.llm_factory
    return factory


def get_secret_store(conn: HTTPConnection) -> SecretStore:
    """Almacén de secretos (``keyring`` o ``secrets.json``) elegido al arrancar."""
    store: SecretStore | None = getattr(conn.app.state, "secret_store", None)
    if store is None:
        settings: Settings = conn.app.state.settings
        store = select_secret_store(settings.app_data_dir)
        conn.app.state.secret_store = store
    return store


def get_document_store(conn: HTTPConnection) -> DocumentStoreSaga:
    """Almacén de documentos compartido con ``generar_documento`` (carpeta en caliente)."""
    store: DocumentStoreSaga = conn.app.state.document_store
    return store
