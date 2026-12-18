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
from mathtutor.graph.repositories import MemoryRepository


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
