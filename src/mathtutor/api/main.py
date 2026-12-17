"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
from mathtutor.core.config import settings
from mathtutor.core.logging import get_logger, setup_logging
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.graph.session import close_neo4j, get_session_manager, init_neo4j

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Ciclo de vida: driver Neo4j + runtime del agente (grafo compilado + checkpointer)."""
    setup_logging()
    logger.info("app_starting", env=settings.app_env)
    await init_neo4j()
    repos = Neo4jRepositories.from_driver(get_session_manager().driver, settings.neo4j_database)
    try:
        async with open_agent_runtime(
            repos=repos,
            ocr_pipeline=build_ocr_pipeline(settings),
            checkpoint_path=settings.langgraph_checkpoint_path,
            sympy_timeout_seconds=settings.sympy_timeout_seconds,
            llm=build_llm(settings),
        ) as runtime:
            app.state.agent_runtime = runtime
            logger.info("app_started")
            yield
    finally:
        logger.info("app_shutting_down")
        await close_neo4j()
        logger.info("app_shutdown_complete")


def create_app() -> FastAPI:
    """Factory para crear la aplicación FastAPI."""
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

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if settings.app_env == "development" else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers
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
