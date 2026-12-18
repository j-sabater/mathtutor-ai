"""Cargador de plantillas Jinja2 del agente conversacional v2 (P7).

Vive aparte de ``PromptRegistry`` (v1) porque este resuelve el directorio ``versions/v*`` más
alto y no debe mezclarse con el árbol ``v2/``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound

DEFAULT_V2_DIR = Path(__file__).resolve().parent / "v2"


class PromptTemplatesV2:
    """Renderiza plantillas ``.j2`` de ``agent/prompts/v2`` con ``StrictUndefined``."""

    def __init__(self, base: Path = DEFAULT_V2_DIR) -> None:
        self._base = base
        self._env = Environment(
            loader=FileSystemLoader(str(base)),
            undefined=StrictUndefined,
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=False,
        )

    def render(self, name: str, **ctx: Any) -> str:
        """Renderiza ``name`` (p. ej. ``conversation/system.j2``; la extensión es opcional).

        Raises:
            FileNotFoundError: la plantilla no existe.
            jinja2.UndefinedError: falta una variable del contexto.
        """
        filename = name if name.endswith(".j2") else f"{name}.j2"
        try:
            template = self._env.get_template(filename)
        except TemplateNotFound as exc:
            raise FileNotFoundError(f"Plantilla no encontrada: {self._base / filename}") from exc
        return template.render(**ctx)
