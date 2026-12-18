"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from returns.result import Failure

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.runtime import open_conversation_runtime
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.conversation.tools import build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.agent.workflows.main_graph import open_agent_runtime
from mathtutor.api.dependencies import build_llm, build_ocr_pipeline
from mathtutor.api.routes import (
    agent_router,
    correction_router,
    ingest_router,
    notes_router,
    progress_router,
    review_router,
    websocket_router,
)
from mathtutor.api.routes.v2 import (
    conversations_router,
    proposals_router,
    student_router,
    ws_router,
)
from mathtutor.api.routes.v2.errors import register_error_handlers
from mathtutor.core.clock import SystemClock
from mathtutor.core.config import settings
from mathtutor.core.logging import get_logger, setup_logging
from mathtutor.graph.memory_repository import Neo4jMemoryRepository
from mathtutor.graph.migrations import DEFAULT_MIGRATIONS_DIR, apply_migrations
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.graph.session import close_neo4j, get_session_manager, init_neo4j
from mathtutor.llm.agent_factory import AgentLLMFactory

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Ciclo de vida: driver Neo4j, migraciones, runtime conversacional (y v1 si se pidió).

    Cierre en orden inverso: primero los turnos en curso (``ConversationService.aclose``), luego
    el runtime/checkpointer y por último el driver.
    """
    setup_logging()
    logger.info("app_starting", env=settings.app_env)
    await init_neo4j()
    try:
        async with AsyncExitStack() as stack:
            driver = get_session_manager().driver
            migrated = await apply_migrations(
                driver, settings.neo4j_database, DEFAULT_MIGRATIONS_DIR
            )
            if isinstance(migrated, Failure):
                raise RuntimeError(f"migrations failed: {migrated.failure().message}")

            clock = SystemClock()
            memory = Neo4jMemoryRepository(driver, settings.neo4j_database)
            templates = PromptTemplatesV2()
            proposals = ProposalService(memory, clock)
            bus = EventBus()
            runtime = await stack.enter_async_context(
                open_conversation_runtime(
                    checkpoint_path=settings.conversation_checkpoint_path
                    or settings.app_data_dir / "conversations.sqlite",
                    llm_factory=AgentLLMFactory(settings),
                    tools=build_tools(memory, proposals),
                    briefing=BriefingBuilder(memory, templates, settings.briefing_variant),
                    memory=memory,
                    templates=templates,
                    clock=clock,
                    temperature=settings.llm_temperature_chat,
                )
            )
            service = ConversationService(
                runtime, memory, bus, clock, proveedor=settings.llm_provider
            )
            # LIFO: el servicio se cierra antes que el runtime/checkpointer.
            stack.push_async_callback(service.aclose)
            app.state.clock = clock
            app.state.memory_repository = memory
            app.state.proposal_service = proposals
            app.state.event_bus = bus
            app.state.conversation_service = service

            if app.state.include_v1:
                repos = Neo4jRepositories.from_driver(driver, settings.neo4j_database)
                app.state.agent_runtime = await stack.enter_async_context(
                    open_agent_runtime(
                        repos=repos,
                        ocr_pipeline=build_ocr_pipeline(settings),
                        checkpoint_path=settings.langgraph_checkpoint_path,
                        sympy_timeout_seconds=settings.sympy_timeout_seconds,
                        llm=build_llm(settings),
                    )
                )
            logger.info("app_started", include_v1=app.state.include_v1)
            yield
    finally:
        logger.info("app_shutting_down")
        await close_neo4j()
        logger.info("app_shutdown_complete")


def create_app(*, include_v1: bool = False) -> FastAPI:
    """Factory para crear la aplicación FastAPI.

    Args:
        include_v1: Monta las rutas v1 (congeladas) y abre su runtime de agente. Por defecto
            solo se sirve la API v2 y ``/health``.
    """
    app = FastAPI(
        title="MathTutor-AI API",
        description=(
            "API REST para sistema agéntico de tutoría matemática (Matemáticas II: Cálculo)"
        ),
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url="/redoc" if settings.app_env != "production" else None,
    )
    app.state.include_v1 = include_v1

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if settings.app_env == "development" else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers
    register_error_handlers(app)
    app.include_router(conversations_router)
    app.include_router(proposals_router)
    app.include_router(student_router)
    app.include_router(ws_router)
    if include_v1:
        app.include_router(ingest_router)
        app.include_router(review_router)
        app.include_router(correction_router)
        app.include_router(progress_router)
        app.include_router(notes_router)
        app.include_router(agent_router)
        app.include_router(websocket_router)

    # Health check
    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()


def run() -> None:
    """Entry point para uvicorn."""
    import uvicorn

    uvicorn.run(
        "mathtutor.api.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.app_env == "development",
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
