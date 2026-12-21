"""Routers de la API v2."""

from mathtutor.api.routes.v2.conversations import router as conversations_router
from mathtutor.api.routes.v2.documents import router as documents_router
from mathtutor.api.routes.v2.graph import router as graph_router
from mathtutor.api.routes.v2.proposals import router as proposals_router
from mathtutor.api.routes.v2.settings import router as settings_router
from mathtutor.api.routes.v2.student import router as student_router
from mathtutor.api.routes.v2.ws import router as ws_router

__all__ = [
    "conversations_router",
    "documents_router",
    "graph_router",
    "proposals_router",
    "settings_router",
    "student_router",
    "ws_router",
]
