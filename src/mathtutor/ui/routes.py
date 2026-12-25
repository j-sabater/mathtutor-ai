"""Rutas de la interfaz web (spec 05 §8): página principal y render de mensajes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Final

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, ConfigDict, Field

from mathtutor.api.dependencies import get_settings
from mathtutor.api.routes.v2.settings import APP_VERSION, llm_configurado
from mathtutor.core.config import Settings
from mathtutor.ui.colors import MASTERY_NONE, mastery_stops
from mathtutor.ui.render import render_markdown

UI_DIR: Final = Path(__file__).resolve().parent
STATIC_DIR: Final = UI_DIR / "static"
KATEX_DIR: Final = STATIC_DIR / "vendor" / "katex"
PDFJS_DIR: Final = STATIC_DIR / "vendor" / "pdfjs"
#: URLs locales de PDF.js (módulos ES): nunca un CDN (spec 05 §9.1).
PDFJS_URL: Final = "/static/vendor/pdfjs/pdf.min.mjs"
PDFJS_WORKER_URL: Final = "/static/vendor/pdfjs/pdf.worker.min.mjs"

#: Límite de mensajes por petición de render (el historial se pide en lotes).
MAX_TEXTOS_RENDER: Final = 500

_ENV: Final = Environment(
    loader=FileSystemLoader(UI_DIR / "templates"),
    autoescape=select_autoescape(["html"]),
)

router = APIRouter(tags=["ui"])


class RenderIn(BaseModel):
    """Cuerpo de ``POST /ui/render``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    textos: list[str] = Field(max_length=MAX_TEXTOS_RENDER)


class RenderOut(BaseModel):
    """HTML seguro de cada texto, en el mismo orden."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    html: list[str]


def katex_disponible() -> bool:
    """KaTeX se empaqueta aparte (``scripts/vendor_ui_assets.py``): sin él, fórmulas en crudo."""
    return (KATEX_DIR / "katex.min.js").is_file() and (KATEX_DIR / "katex.min.css").is_file()


def pdfjs_disponible() -> bool:
    """PDF.js vendorizado (visor, spec 05 §9.7); sin él, los PDFs se abren en otra pestaña."""
    return (PDFJS_DIR / "pdf.min.mjs").is_file() and (PDFJS_DIR / "pdf.worker.min.mjs").is_file()


def asset_version() -> str:
    """Versión de los estáticos propios (mtime más reciente): evita JS/CSS viejos en caché."""
    archivos = [*STATIC_DIR.glob("js/*.js"), *STATIC_DIR.glob("css/*.css")]
    return str(max((int(f.stat().st_mtime) for f in archivos), default=0))


def _config_cliente(settings: Settings) -> str:
    config = {
        "version": APP_VERSION,
        "masteryStops": mastery_stops(20),
        "masteryNone": MASTERY_NONE,
        "katex": katex_disponible(),
        "llmConfigurado": llm_configurado(settings),
    }
    # ``</`` escapado: el JSON va dentro de un <script>.
    return json.dumps(config).replace("</", "<\\/")


@router.get("/", response_class=HTMLResponse)
async def pagina_principal(settings: Annotated[Settings, Depends(get_settings)]) -> HTMLResponse:
    """Layout de tres columnas: conversaciones/archivo, chat y visor (spec 05 §8.1)."""
    html = _ENV.get_template("index.html").render(
        config_json=_config_cliente(settings),
        katex=katex_disponible(),
        pdfjs=pdfjs_disponible(),
        pdfjs_url=PDFJS_URL,
        pdfjs_worker_url=PDFJS_WORKER_URL,
        version=APP_VERSION,
        v=asset_version(),
    )
    return HTMLResponse(html)


@router.post("/ui/render")
async def render_mensajes(body: RenderIn) -> RenderOut:
    """Markdown + LaTeX → HTML saneado (spec 05 §9.1); KaTeX lo pinta en el cliente."""
    return RenderOut(html=[render_markdown(t) for t in body.textos])
