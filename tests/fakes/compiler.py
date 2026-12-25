"""Doble de ``LatexCompilerProtocol`` para tests (nunca llama a Tectonic)."""

from __future__ import annotations

import io

from pypdf import PdfWriter
from returns.result import Failure, Result, Success

from mathtutor.documents.compiler import CompiledPdf, CompileError


def minimal_pdf(paginas: int = 1) -> bytes:
    """PDF válido de ``paginas`` páginas A4 en blanco."""
    writer = PdfWriter()
    for _ in range(paginas):
        writer.add_blank_page(width=595.28, height=841.89)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class FakeLatexCompiler:
    """Devuelve un PDF mínimo o los errores guionizados, en orden.

    Con ``errores`` no vacío, cada llamada consume el siguiente error; agotados, devuelve
    un PDF. Guarda los ``.tex`` recibidos en ``llamadas``.
    """

    def __init__(self, errores: list[CompileError] | None = None, paginas: int = 1) -> None:
        self._errores = list(errores or [])
        self._paginas = paginas
        self.llamadas: list[str] = []

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]:
        self.llamadas.append(tex)
        if self._errores:
            return Failure(self._errores.pop(0))
        return Success(CompiledPdf(pdf=minimal_pdf(self._paginas), paginas=self._paginas))
