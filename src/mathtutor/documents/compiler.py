"""Compilador LaTeX → PDF con Tectonic (spec 03 §A5, Fase 4 Task 5).

Tectonic se ejecuta como proceso externo, sin shell, en un directorio temporal propio y en
su propio grupo de procesos (se mata entero al vencer el timeout o al cancelar).

``--untrusted`` solo desactiva shell-escape: NO impide leer ni escribir ficheros arbitrarios
con ``\\input``, ``\\openin`` u ``\\openout``, ni sus variantes ofuscadas (``\\^^69nput``,
``\\@@input``). La defensa principal es la lista blanca de Task 4 (``render``); el filtro de
``_motivo_rechazo`` es defensa en profundidad (R17/R19) y rechaza, antes de lanzar el proceso,
primitivas de ficheros, ``^^``, secuencias de control con ``@``, definiciones/expansión y
paquetes o clases fuera del preámbulo. Además el preámbulo debe ser exactamente uno de
``allowed_preambles`` (R20; por defecto el de las plantillas v1), porque cualquier paquete
cargado en el preámbulo (``fancyvrb``, ``csvsimple``…) puede leer ficheros.
Nada lanza por un fallo controlado: binario ausente, timeout y error de LaTeX son ``Failure``.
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
from importlib import resources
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
    "makeatletter",
    "makeatother",
    "ExplSyntaxOn",
    "ExplSyntaxOff",
    "uppercase",
    "lowercase",
    "expandafter",
    "string",
    "let",
    "def",
    "gdef",
    "edef",
    "xdef",
    "newcommand",
    "renewcommand",
    "providecommand",
    "DeclareRobustCommand",
    "protected",
)
# Palabra de control completa: «\» + letras no seguidas de otra letra (``\inputenc`` no cuenta).
_RE_PROHIBIDAS = re.compile(r"\\(" + "|".join(_PRIMITIVAS_PROHIBIDAS) + r")(?![A-Za-z])")
_RE_ARROBA = re.compile(r"\\[A-Za-z@]*@")
_RE_FICHERO = re.compile(r"\\[A-Za-z]*(?:file|ximage|pic)[A-Za-z]*(?![A-Za-z])", re.IGNORECASE)
_RE_FUERA_DE_PREAMBULO = re.compile(
    r"\\(?:usepackage|RequirePackage|documentclass)(?![A-Za-z])|\\begin\s*\{document\}"
)
_BEGIN_DOCUMENT = re.compile(r"\\begin\s*\{document\}")

_RE_COMENTARIO_JINJA = re.compile(r"^\\#\{.*\}[ \t]*$", re.MULTILINE)


def _normalizar_preambulo(texto: str) -> str:
    return " ".join(texto.split())


def preambulo_v1() -> str:
    """Preámbulo constante de las plantillas v1, normalizado (sin ``\\VAR``)."""
    base = (
        resources.files("mathtutor.documents")
        .joinpath("templates", "v1", "_base.tex.j2")
        .read_text(encoding="utf-8")
    )
    base = _RE_COMENTARIO_JINJA.sub("", base)
    return _normalizar_preambulo(base.split("\\begin{document}", 1)[0])


def _motivo_rechazo(tex: str, allowed_preambles: frozenset[str]) -> str | None:
    """Motivo por el que ``tex`` no se compila, o ``None`` si pasa el filtro."""
    if "^^" in tex:
        return "secuencia ^^ prohibida"
    if (m := _RE_PROHIBIDAS.search(tex)) is not None:
        return f"primitiva prohibida: \\{m.group(1)}"
    if (m := _RE_ARROBA.search(tex)) is not None:
        return f"secuencia de control con @ prohibida: {m.group(0)}"
    if (m := _RE_FICHERO.search(tex)) is not None:
        return f"secuencia de ficheros/imágenes prohibida: {m.group(0)}"
    inicio = _BEGIN_DOCUMENT.search(tex)
    if inicio is not None and (m := _RE_FUERA_DE_PREAMBULO.search(tex, inicio.end())) is not None:
        return f"{m.group(0)} no permitido dentro del documento"
    if inicio is None:
        return "falta \\begin{document}"
    if _normalizar_preambulo(tex[: inicio.start()]) not in allowed_preambles:
        return "el preámbulo no es uno de los permitidos"
    return None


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


def _cache_vacia(cache_dir: Path) -> bool:
    """``True`` si la caché no existe, está vacía o no se puede leer."""
    try:
        with os.scandir(cache_dir) as entradas:
            return next(entradas, None) is None
    except OSError:
        return True


def compile_timeout(cache_dir: Path, *, normal_s: float, first_run_s: float) -> float:
    """Timeout de una compilación (ruling R30).

    La primera compilación descarga los paquetes de Tectonic (~90 s): si la caché falta o está
    vacía se usa ``first_run_s``; si no, ``normal_s``. Nunca baja de ``normal_s``.
    """
    return max(normal_s, first_run_s) if _cache_vacia(cache_dir) else normal_s


class TectonicCompiler:
    """Compila ``.tex`` con el binario Tectonic."""

    def __init__(
        self,
        binary: Path | None,
        cache_dir: Path,
        *,
        allowed_preambles: frozenset[str] | None = None,
        first_run_timeout_s: float | None = None,
    ) -> None:
        """Crea el compilador.

        Args:
            binary: Ruta al ejecutable; ``None`` lo busca en ``PATH``.
            cache_dir: Caché de paquetes de Tectonic (``TECTONIC_CACHE_DIR``).
            allowed_preambles: Preámbulos admitidos (espacios normalizados); ``None`` usa
                el de las plantillas v1.
            first_run_timeout_s: Timeout mientras la caché falta o está vacía (primera
                compilación, R30); ``None`` usa siempre el ``timeout_s`` de ``compile``.
        """
        self._allowed = (
            allowed_preambles if allowed_preambles is not None else frozenset({preambulo_v1()})
        )
        self._binary = binary
        self._cache_dir = cache_dir
        self._first_run_timeout = first_run_timeout_s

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
            timeout_s: Tiempo máximo; al vencer se mata el grupo de procesos. Con la caché
                fría se usa ``first_run_timeout_s`` si es mayor (R30).

        Returns:
            ``CompiledPdf`` o ``CompileError`` (``NOT_INSTALLED``, ``TIMEOUT``, ``LATEX``).
        """
        motivo = _motivo_rechazo(tex, self._allowed)
        if motivo is not None:
            return Failure(CompileError(code="LATEX", log=f"Documento rechazado: {motivo}"))
        binario = self._resolver_binario()
        if binario is None:
            return Failure(
                CompileError(code="NOT_INSTALLED", log="No se encontró el binario de Tectonic.")
            )
        if self._first_run_timeout is not None:
            timeout_s = await asyncio.to_thread(
                compile_timeout,
                self._cache_dir,
                normal_s=timeout_s,
                first_run_s=self._first_run_timeout,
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
    killpg = getattr(os, "killpg", None)  # no existe en Windows: allí solo se mata el hijo
    if killpg is not None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=_ESPERA_TRAS_KILL_S)
