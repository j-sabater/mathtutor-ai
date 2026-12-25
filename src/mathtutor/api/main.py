"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from mathtutor.agent.wiring import build_v2_services
from mathtutor.api.origin_guard import OriginGuardMiddleware
from mathtutor.api.routes.v2 import (
    conversations_router,
    documents_router,
    graph_router,
    proposals_router,
    settings_router,
    student_router,
    ws_router,
)
from mathtutor.api.routes.v2.errors import register_error_handlers
from mathtutor.core.config import settings
from mathtutor.core.logging import get_logger, setup_logging
from mathtutor.core.user_config import effective_settings, select_secret_store
from mathtutor.ui.routes import STATIC_DIR
from mathtutor.ui.routes import router as ui_router

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Ciclo de vida: abre los servicios v2 (``build_v2_services``) y los cierra al salir."""
    setup_logging()
    logger.info("app_starting", env=settings.app_env)
    try:
        store = select_secret_store(settings.app_data_dir)
        efectivos = effective_settings(settings, store)
        async with build_v2_services(efectivos) as services:
            app.state.clock = services.clock
            app.state.memory_repository = services.memory
            app.state.proposal_service = services.proposals
            app.state.event_bus = services.bus
            app.state.conversation_service = services.conversations
            app.state.settings = services.settings
            app.state.llm_factory = services.llm_factory
            app.state.secret_store = store
            app.state.document_store = services.documents
            logger.info("app_started")
            yield
    finally:
        logger.info("app_shutdown_complete")


def create_app(*, extra_hosts: str | None = None) -> FastAPI:
    """Factory para crear la aplicación FastAPI (API v2, interfaz web y ``/health``).

    Args:
        extra_hosts: Nombres de ``Host`` admitidos además de loopback, separados por comas
            (R33); ``None`` usa ``ALLOWED_HOSTS`` de la configuración.
    """
    app = FastAPI(
        title="MathTutor-AI API",
        description="API del copiloto del tutor (Matemáticas II: Cálculo)",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.app_env != "production" else None,
        redoc_url="/redoc" if settings.app_env != "production" else None,
    )

    # Sin CORS: la interfaz se sirve desde el mismo origen. Las escrituras y los WebSocket con
    # un ``Origin`` ajeno se rechazan (R31): otra web no puede manejar la API local.
    # Solo ``Host`` de loopback (o ``ALLOWED_HOSTS``) en todo HTTP/WS: frena el DNS rebinding (R33).
    app.add_middleware(
        OriginGuardMiddleware,
        extra_hosts=settings.allowed_hosts if extra_hosts is None else extra_hosts,
    )

    # Routers
    register_error_handlers(app)
    app.include_router(conversations_router)
    app.include_router(proposals_router)
    app.include_router(student_router)
    app.include_router(graph_router)
    app.include_router(documents_router)
    app.include_router(settings_router)
    app.include_router(ws_router)

    # Interfaz web (spec 05): página, render de mensajes y estáticos (sin CDN).
    app.include_router(ui_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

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
