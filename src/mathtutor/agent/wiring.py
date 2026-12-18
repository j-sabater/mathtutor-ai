"""Cableado de los servicios v2 (conversación, propuestas, memoria), compartido por API y CLI.

Vive en ``agent/`` para que la CLI pueda usarlo sin importar FastAPI. Sin estado de módulo (P4):
cada llamada a :func:`build_v2_services` abre su propio driver Neo4j y su propio runtime, y los
cierra en orden inverso al salir del contexto: turnos en curso → runtime/checkpointer → driver.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

import structlog
from neo4j import AsyncDriver, AsyncGraphDatabase
from returns.result import Failure

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.runtime import open_conversation_runtime
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.conversation.tools import build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import Clock, SystemClock
from mathtutor.core.config import Settings
from mathtutor.graph.memory_repository import Neo4jMemoryRepository
from mathtutor.graph.migrations import DEFAULT_MIGRATIONS_DIR, apply_migrations
from mathtutor.llm.agent_factory import AgentLLMFactory

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class V2Services:
    """Servicios v2 vivos mientras dure el contexto de :func:`build_v2_services`."""

    driver: AsyncDriver
    clock: Clock
    memory: Neo4jMemoryRepository
    proposals: ProposalService
    bus: EventBus
    conversations: ConversationService
    settings: Settings
    llm_factory: AgentLLMFactory


def build_v2_services(
    settings: Settings, *, llm_factory: AgentLLMFactory | None = None
) -> AbstractAsyncContextManager[V2Services]:
    """Abre driver Neo4j, migraciones, runtime conversacional y servicios v2.

    Args:
        settings: Configuración (Neo4j, LLM, rutas).
        llm_factory: Factoría de LLM ya construida (tests que necesitan inspeccionar el fake);
            por defecto ``AgentLLMFactory(settings)``.

    Raises:
        RuntimeError: Al entrar, si fallan la conexión o las migraciones.
    """
    return _build(settings, llm_factory)


@asynccontextmanager
async def _build(
    settings: Settings, llm_factory: AgentLLMFactory | None
) -> AsyncIterator[V2Services]:
    async with AsyncExitStack() as stack:
        driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )
        stack.push_async_callback(driver.close)
        await driver.verify_connectivity()
        migrated = await apply_migrations(driver, settings.neo4j_database, DEFAULT_MIGRATIONS_DIR)
        if isinstance(migrated, Failure):
            raise RuntimeError(f"migrations failed: {migrated.failure().message}")

        factory = llm_factory or AgentLLMFactory(settings)
        # LIFO: el cliente HTTP de la factoría se cierra antes que el driver.
        stack.push_async_callback(factory.aclose)
        clock = SystemClock()
        memory = Neo4jMemoryRepository(driver, settings.neo4j_database)
        templates = PromptTemplatesV2()
        proposals = ProposalService(memory, clock)
        bus = EventBus()
        runtime = await stack.enter_async_context(
            open_conversation_runtime(
                checkpoint_path=settings.conversation_checkpoint_path
                or settings.app_data_dir / "conversations.sqlite",
                llm_factory=factory,
                tools=build_tools(memory, proposals),
                briefing=BriefingBuilder(memory, templates, settings.briefing_variant),
                memory=memory,
                templates=templates,
                clock=clock,
                temperature=settings.llm_temperature_chat,
            )
        )
        service = ConversationService(runtime, memory, bus, clock, proveedor=settings.llm_provider)
        # LIFO: el servicio se cierra antes que el runtime/checkpointer, y este antes que el driver.
        stack.push_async_callback(service.aclose)
        yield V2Services(
            driver=driver,
            clock=clock,
            memory=memory,
            proposals=proposals,
            bus=bus,
            conversations=service,
            settings=settings,
            llm_factory=factory,
        )
