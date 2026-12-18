"""Core: configuración, logging y reloj."""

from mathtutor.core.config import Settings, settings
from mathtutor.core.logging import get_logger, setup_logging

__all__ = ["settings", "Settings", "get_logger", "setup_logging"]
