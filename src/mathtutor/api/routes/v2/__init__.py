"""Routers de la API v2."""

from mathtutor.api.routes.v2.conversations import router as conversations_router
from mathtutor.api.routes.v2.proposals import router as proposals_router
from mathtutor.api.routes.v2.student import router as student_router
from mathtutor.api.routes.v2.ws import router as ws_router

__all__ = ["conversations_router", "proposals_router", "student_router", "ws_router"]
