"""Compilador LaTeX → PDF con Tectonic (spec 03 §A5, Fase 4 Task 5).

Tectonic se ejecuta como proceso externo, sin shell, en un directorio temporal propio y en
su propio grupo de procesos (se mata entero al vencer el timeout o al cancelar).

``--untrusted`` solo desactiva shell-escape: NO impide leer ni escribir ficheros arbitrarios
con ``\\input``, ``\\openin`` u ``\\openout``. Por eso ``compile`` rechaza antes de lanzar
el proceso cualquier ``.tex`` con las primitivas de ``_PRIMITIVAS_PROHIBIDAS`` (R17). Nada
lanza por un fallo controlado: binario ausente, timeout y error de LaTeX son ``Failure``.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import os
import re
import shutil
import signal
import tempfile
from pathlib import Path
from typing import Literal, Protocol

import structlog
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader
from returns.result import Failure, Result, Success

logger = structlog.get_logger(__name__)

_LOG_MAX_CHARS = 8000
_NOMBRE_TEX = "documento.tex"
_NOMBRE_PDF = "documento.pdf"
_ESPERA_TRAS_KILL_S = 3.0

_PRIMITIVAS_PROHIBIDAS = (
    "input",
    "include",
    "InputIfFileExists",
    "openin",
    "openout",
    "read",
    "write",
    "immediate",
    "newread",
    "newwrite",
    "closein",
    "closeout",
    "catcode",
    "csname",
    "scantokens",
    "includegraphics",
    "verbatiminput",
    "lstinputlisting",
    "directlua",
    "special",
)
# Palabra de control completa: «\» + letras no seguidas de otra letra (``\inputenc`` no cuenta).
_RE_PROHIBIDAS = re.compile(r"\\(" + "|".join(_PRIMITIVAS_PROHIBIDAS) + r")(?![A-Za-z])")


class CompiledPdf(BaseModel):
    """PDF compilado."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pdf: bytes
    paginas: int
    log: str = ""


class CompileError(BaseModel):
    """Fallo de compilación; ``log`` es lo que se devuelve al LLM para reintentar."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal["NOT_INSTALLED", "TIMEOUT", "LATEX"]
    log: str


class LatexCompilerProtocol(Protocol):
    """Contrato que usa el subflujo de generación (real o fake)."""

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]: ...


def _cola(texto: str) -> str:
    return texto if len(texto) <= _LOG_MAX_CHARS else "…" + texto[-_LOG_MAX_CHARS:]


def _contar_paginas(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


class TectonicCompiler:
    """Compila ``.tex`` con el binario Tectonic."""

    def __init__(self, binary: Path | None, cache_dir: Path) -> None:
        """Crea el compilador.

        Args:
            binary: Ruta al ejecutable; ``None`` lo busca en ``PATH``.
            cache_dir: Caché de paquetes de Tectonic (``TECTONIC_CACHE_DIR``).
        """
        self._binary = binary
        self._cache_dir = cache_dir

    def _resolver_binario(self) -> str | None:
        if self._binary is not None:
            return str(self._binary)
        return shutil.which("tectonic")

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]:
        """Compila ``tex`` a PDF.

        Args:
            tex: Documento LaTeX completo.
            timeout_s: Tiempo máximo; al vencer se mata el grupo de procesos.

        Returns:
            ``CompiledPdf`` o ``CompileError`` (``NOT_INSTALLED``, ``TIMEOUT``, ``LATEX``).
        """
        prohibida = _RE_PROHIBIDAS.search(tex)
        if prohibida is not None:
            return Failure(
                CompileError(
                    code="LATEX",
                    log=f"Primitiva prohibida en el documento: \\{prohibida.group(1)}",
                )
            )
        binario = self._resolver_binario()
        if binario is None:
            return Failure(
                CompileError(code="NOT_INSTALLED", log="No se encontró el binario de Tectonic.")
            )
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.TemporaryDirectory(prefix="mathtutor-tex-")
        except OSError as exc:
            return Failure(CompileError(code="LATEX", log=f"No se pudo preparar el entorno: {exc}"))
        with tmp:
            trabajo = Path(tmp.name)
            try:
                (trabajo / _NOMBRE_TEX).write_text(tex, encoding="utf-8")
            except OSError as exc:
                return Failure(
                    CompileError(code="LATEX", log=f"No se pudo escribir el .tex: {exc}")
                )
            resultado = await self._ejecutar(binario, trabajo, timeout_s)
            if isinstance(resultado, Failure):
                return resultado
            pdf, log = resultado.unwrap()
        try:
            paginas = await asyncio.to_thread(_contar_paginas, pdf)
        except Exception as exc:  # pypdf lanza tipos variados ante un PDF corrupto
            return Failure(CompileError(code="LATEX", log=f"PDF ilegible: {exc}\n{log}"))
        return Success(CompiledPdf(pdf=pdf, paginas=paginas, log=log))

    async def _ejecutar(
        self, binario: str, trabajo: Path, timeout_s: float
    ) -> Result[tuple[bytes, str], CompileError]:
        env = {**os.environ, "TECTONIC_CACHE_DIR": str(self._cache_dir)}
        try:
            proc = await asyncio.create_subprocess_exec(
                binario,
                "-X",
                "compile",
                "--untrusted",
                "--outdir",
                str(trabajo),
                _NOMBRE_TEX,
                cwd=trabajo,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            return Failure(
                CompileError(code="NOT_INSTALLED", log=f"No se pudo ejecutar {binario}: {exc}")
            )
        try:
            salida, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except TimeoutError:
            await _matar_grupo(proc)
            logger.warning("tectonic_timeout", timeout_s=timeout_s)
            return Failure(
                CompileError(code="TIMEOUT", log=f"Tectonic superó {timeout_s:g} s y se mató.")
            )
        except BaseException:  # cancelación u otro fallo: no dejar procesos huérfanos
            await _matar_grupo(proc)
            raise
        log = _cola(salida.decode("utf-8", errors="replace"))
        pdf_path = trabajo / _NOMBRE_PDF
        if proc.returncode != 0 or not pdf_path.is_file():
            return Failure(CompileError(code="LATEX", log=log))
        try:
            return Success((pdf_path.read_bytes(), log))
        except OSError as exc:
            return Failure(CompileError(code="LATEX", log=f"No se pudo leer el PDF: {exc}\n{log}"))


async def _matar_grupo(proc: asyncio.subprocess.Process) -> None:
    """Mata el grupo de procesos entero y espera (acotado) a recoger el hijo directo."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=_ESPERA_TRAS_KILL_S)
