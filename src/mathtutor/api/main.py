"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mathtutor.agent.wiring import build_v2_services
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
from mathtutor.core.config import settings
from mathtutor.core.logging import get_logger, setup_logging
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.graph.session import close_neo4j

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Ciclo de vida: servicios v2 (``build_v2_services``) y, si se pidió, el runtime v1.

    Cierre en orden inverso: runtime v1, turnos en curso, runtime/checkpointer, el driver v2 y,
    con ``include_v1``, el driver singleton de ``graph/session.py`` que abren a demanda las
    dependencias de las rutas v1.
    """
    setup_logging()
    logger.info("app_starting", env=settings.app_env)
    try:
        async with AsyncExitStack() as stack:
            if app.state.include_v1:
                # LIFO: se registra primero para cerrarse después de los servicios v2.
                stack.push_async_callback(close_neo4j)
            services = await stack.enter_async_context(build_v2_services(settings))
            app.state.clock = services.clock
            app.state.memory_repository = services.memory
            app.state.proposal_service = services.proposals
            app.state.event_bus = services.bus
            app.state.conversation_service = services.conversations

            if app.state.include_v1:
                repos = Neo4jRepositories.from_driver(services.driver, settings.neo4j_database)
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
