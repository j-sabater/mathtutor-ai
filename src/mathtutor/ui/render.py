"""Markdown + LaTeX → HTML seguro para el chat (spec 05 §9.1).

El render se hace en el servidor: ``markdown-it-py`` con HTML crudo desactivado (todo ``<…>``
del texto se escapa y los enlaces ``javascript:`` no se generan). Las fórmulas (``$…$``,
``$$…$$``, ``\\(…\\)``, ``\\[…\\]``) se sacan antes de Markdown para que ``_`` o ``*`` dentro de
ellas no se conviertan en cursiva, y vuelven como ``<span class="math">`` con el LaTeX
escapado; el cliente las pinta con KaTeX (``throwOnError: false``) o, si KaTeX no está, las
muestra como código.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import Final

from markdown_it import MarkdownIt

_MD: Final = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(
    ["table", "strikethrough"]
)

#: Código (bloques con ``` y spans con `) donde no se buscan fórmulas.
_CODIGO: Final = re.compile(r"(```[\s\S]*?(?:```|$)|`[^`\n]*`)")

#: Delimitadores de fórmula, en orden de prioridad: (patrón, en bloque).
_FORMULAS: Final[tuple[tuple[re.Pattern[str], bool], ...]] = (
    (re.compile(r"(?<!\\)\$\$([\s\S]+?)\$\$"), True),
    (re.compile(r"\\\[([\s\S]+?)\\\]"), True),
    (re.compile(r"\\\(([\s\S]+?)\\\)"), False),
    (re.compile(r"(?<![\\$])\$(?![\s$])([^$\n]+?)(?<![\s\\])\$(?!\d)"), False),
)

_ABRE: Final = "\ue000"
_CIERRA: Final = "\ue001"
_MARCA: Final = re.compile(_ABRE + r"(\d+)" + _CIERRA)
_PARRAFO_SOLO_MARCA: Final = re.compile(r"<p>(" + _ABRE + r"\d+" + _CIERRA + r")</p>")


def _sustituidor(formulas: list[tuple[str, bool]], bloque: bool) -> Callable[[re.Match[str]], str]:
    def _sustituir(match: re.Match[str]) -> str:
        formulas.append((match.group(1).strip(), bloque))
        return f"{_ABRE}{len(formulas) - 1}{_CIERRA}"

    return _sustituir


def _proteger(texto: str, formulas: list[tuple[str, bool]]) -> str:
    for patron, bloque in _FORMULAS:
        texto = patron.sub(_sustituidor(formulas, bloque), texto)
    return texto


def _span(tex: str, bloque: bool) -> str:
    return f'<span class="math" data-display="{int(bloque)}">{html.escape(tex)}</span>'


def render_markdown(texto: str) -> str:
    """Convierte un mensaje (Markdown + LaTeX) en HTML sin código ejecutable."""
    formulas: list[tuple[str, bool]] = []
    partes = _CODIGO.split(texto)
    # split con un grupo: las posiciones impares son código y se dejan tal cual.
    protegido = "".join(
        parte if i % 2 else _proteger(parte, formulas) for i, parte in enumerate(partes)
    )
    salida = _MD.render(protegido)
    salida = _PARRAFO_SOLO_MARCA.sub(r"\1", salida)

    def _restaurar(match: re.Match[str]) -> str:
        tex, bloque = formulas[int(match.group(1))]
        return _span(tex, bloque)

    return _MARCA.sub(_restaurar, salida)
