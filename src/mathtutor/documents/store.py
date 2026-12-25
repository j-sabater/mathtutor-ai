"""Almacén de documentos en disco (spec 03 §A6, Fase 4 Task 6).

Las rutas que se guardan y devuelven son relativas a la raíz (``Ejercicios/<nombre>.pdf``) y
nunca pueden salir de ella. Toda E/S es síncrona y se ejecuta con ``asyncio.to_thread``; ningún
método lanza por problemas de disco: devuelven ``Result`` con ``StoreError``.
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal, Protocol, cast, get_args

import structlog
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success

from mathtutor.documents.compiler import CompiledPdf
from mathtutor.documents.models import TipoDocumento
from mathtutor.domain.rules import safe_document_filename

logger = structlog.get_logger(__name__)

Variante = Literal["enunciados", "soluciones", "unico"]
_VARIANTES: tuple[str, ...] = get_args(Variante)
_MAX_NOMBRE = 120
_SUBCARPETAS: dict[str, str] = {
    "serie_ejercicios": "Ejercicios",
    "apuntes": "Apuntes",
    "ejemplo_resuelto": "Ejemplos",
}


class StoredFile(BaseModel):
    """Un PDF guardado: ruta relativa a la raíz, SHA-256 (RN-13) y páginas."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    variante: Variante
    ruta_relativa: str
    sha256: str
    paginas: int


class StoreError(BaseModel):
    """Fallo del almacén."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal["NO_ROOT", "NOT_WRITABLE", "IO"]
    message: str = ""


class DocumentStore(Protocol):
    """Contrato de spec 03 §A6."""

    def root(self) -> Path | None: ...

    async def save(
        self,
        tipo: TipoDocumento,
        titulo: str,
        fecha: date,
        pdfs: dict[str, CompiledPdf],
        *,
        raiz: Path | None = None,
    ) -> Result[list[StoredFile], StoreError]:
        """Guarda en ``raiz`` (la de la generación) o, sin ella, en la raíz actual."""
        ...

    def resolve(self, f: StoredFile, raiz: str) -> Path: ...

    async def check(
        self, f: StoredFile, raiz: str
    ) -> Literal["ok", "no_encontrado", "modificado"]: ...

    async def move_root(
        self, nueva: Path, archivos: list[str]
    ) -> Result[list[str], StoreError]: ...


class DocumentStoreSaga(DocumentStore, Protocol):
    """``DocumentStore`` + lo que necesita el subflujo de generación (guardar .tex, compensar)."""

    async def save_tex(
        self, documento_id: str, tex: dict[str, str]
    ) -> Result[list[str], StoreError]: ...

    async def remove(
        self, files: list[StoredFile], *, raiz: Path | None = None
    ) -> Result[int, StoreError]:
        """Borra ``files`` de ``raiz`` (donde los guardó la saga) o de la raíz actual."""
        ...

    async def remove_tex(self, documento_id: str) -> Result[None, StoreError]: ...

    async def save_log(self, documento_id: str, log: str) -> Result[None, StoreError]:
        """Guarda ``compile.log`` junto a los ``.tex`` de ``documento_id``."""
        ...

    async def check_writable(self) -> Result[None, StoreError]:
        """Comprueba de verdad que se puede escribir en la raíz (antes de generar)."""
        ...


def _io(exc: Exception) -> StoreError:
    return StoreError(code="IO", message=f"{type(exc).__name__}: {exc}")


def _error_os(exc: Exception) -> StoreError:
    """Permisos o sistema de ficheros de solo lectura -> NOT_WRITABLE; el resto -> IO."""
    if isinstance(exc, PermissionError) or (
        isinstance(exc, OSError) and exc.errno in (errno.EACCES, errno.EROFS, errno.EPERM)
    ):
        return StoreError(code="NOT_WRITABLE", message=f"{type(exc).__name__}: {exc}")
    return _io(exc)


def _borrar_mejor_esfuerzo(rutas: list[Path]) -> None:
    for ruta in rutas:
        try:
            ruta.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("store.cleanup_failed", path=str(ruta), error=str(exc))


def _reclamar_y_escribir(destino: Path, datos: bytes, reclamados: list[Path]) -> None:
    """Crea ``destino`` en exclusiva (``FileExistsError`` si ya existe) y escribe ``datos``.

    Si la escritura falla, el fichero reclamado se borra (mejor esfuerzo) antes de propagar.
    """
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    fd = os.open(destino, flags, 0o644)
    reclamados.append(destino)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(datos)
    except BaseException:
        _borrar_mejor_esfuerzo([reclamados.pop()])
        raise


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for bloque in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _dentro_de(raiz: Path, ruta_relativa: str) -> Path | None:
    """``raiz / ruta_relativa`` si es relativa y no sale de la raíz; si no, ``None``."""
    if not ruta_relativa or "\x00" in ruta_relativa:
        return None
    if PurePosixPath(ruta_relativa).is_absolute() or PureWindowsPath(ruta_relativa).anchor:
        return None
    base = raiz.resolve()
    destino = (base / ruta_relativa).resolve()
    if destino == base or not destino.is_relative_to(base):
        return None
    return destino


def _nombre_unico(fecha: date, titulo: str, variante: str | None, n: int) -> str:
    """Nombre RV-09 con sufijo `` (n)``, recortando el título para no pasar de 120."""
    nombre = safe_document_filename(fecha, titulo, variante)
    if n == 1:
        return nombre
    sufijo = f" ({n})"
    recorte = titulo
    while len(nombre) + len(sufijo) > _MAX_NOMBRE and len(recorte) > 1:
        exceso = len(nombre) + len(sufijo) - _MAX_NOMBRE
        recorte = recorte[: max(1, len(recorte) - exceso)]
        nombre = safe_document_filename(fecha, recorte, variante)
    return nombre[: -len(".pdf")] + sufijo + ".pdf"


def _escribir_atomico(destino: Path, datos: bytes) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=destino.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(datos)
        os.replace(tmp, destino)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class FileDocumentStore:
    """Implementación en disco de ``DocumentStore`` + ``save_tex``/``remove`` para la saga."""

    def __init__(self, root: Path | None, tex_dir: Path) -> None:
        self._root = root
        self._tex_dir = tex_dir

    def root(self) -> Path | None:
        return self._root

    # ── PDFs ────────────────────────────────────────────────────────────
    async def save(
        self,
        tipo: TipoDocumento,
        titulo: str,
        fecha: date,
        pdfs: dict[str, CompiledPdf],
        *,
        raiz: Path | None = None,
    ) -> Result[list[StoredFile], StoreError]:
        """Guarda los PDFs en ``raiz`` o, sin ella, en la raíz actual.

        La saga de generación pasa la raíz que capturó al empezar: si el tutor cambia la carpeta
        mientras tanto, los archivos van donde dirá el grafo (``raiz_documentos``).
        """
        destino = raiz if raiz is not None else self._root
        if destino is None:
            return Failure(StoreError(code="NO_ROOT", message="No hay carpeta de documentos"))
        desconocidas = [k for k in pdfs if k not in _VARIANTES]
        if desconocidas or not pdfs:
            return Failure(StoreError(code="IO", message=f"Variantes no válidas: {desconocidas}"))
        return await asyncio.to_thread(self._save_sync, destino, tipo, titulo, fecha, pdfs)

    def _save_sync(
        self,
        root: Path,
        tipo: TipoDocumento,
        titulo: str,
        fecha: date,
        pdfs: dict[str, CompiledPdf],
    ) -> Result[list[StoredFile], StoreError]:
        try:
            titulo.encode("utf-8")
        except UnicodeEncodeError as exc:
            return Failure(_io(exc))
        carpeta = root / _SUBCARPETAS[tipo]
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return Failure(StoreError(code="NOT_WRITABLE", message=f"{type(exc).__name__}: {exc}"))
        reclamados: list[Path] = []
        try:
            n = 1
            while True:
                destinos = {
                    v: carpeta / _nombre_unico(fecha, titulo, None if v == "unico" else v, n)
                    for v in pdfs
                }
                try:
                    for variante, destino in destinos.items():
                        _reclamar_y_escribir(destino, pdfs[variante].pdf, reclamados)
                    break
                except FileExistsError:
                    _borrar_mejor_esfuerzo(reclamados)
                    reclamados = []
                    n += 1
            guardados = [
                StoredFile(
                    variante=cast(Variante, variante),
                    ruta_relativa=f"{_SUBCARPETAS[tipo]}/{destino.name}",
                    sha256=hashlib.sha256(pdfs[variante].pdf).hexdigest(),
                    paginas=pdfs[variante].paginas,
                )
                for variante, destino in destinos.items()
            ]
        except (OSError, UnicodeError) as exc:
            _borrar_mejor_esfuerzo(reclamados)
            return Failure(_error_os(exc))
        return Success(guardados)

    def resolve(self, f: StoredFile, raiz: str) -> Path:
        """Ruta absoluta del fichero; ``ValueError`` si la ruta relativa sale de la raíz."""
        destino = _dentro_de(Path(raiz), f.ruta_relativa)
        if destino is None:
            raise ValueError(f"Ruta fuera de la raíz: {f.ruta_relativa!r}")
        return Path(raiz) / PurePosixPath(f.ruta_relativa)

    async def check(self, f: StoredFile, raiz: str) -> Literal["ok", "no_encontrado", "modificado"]:
        return await asyncio.to_thread(self._check_sync, f, raiz)

    @staticmethod
    def _check_sync(f: StoredFile, raiz: str) -> Literal["ok", "no_encontrado", "modificado"]:
        try:
            destino = _dentro_de(Path(raiz), f.ruta_relativa)
            if destino is None or not destino.is_file():
                return "no_encontrado"
            return "ok" if _sha256(destino) == f.sha256 else "modificado"
        except OSError:
            return "no_encontrado"

    async def remove(
        self, files: list[StoredFile], *, raiz: Path | None = None
    ) -> Result[int, StoreError]:
        """Borra los PDFs indicados (saga); idempotente. Devuelve cuántos existían.

        ``raiz``: donde se guardaron (la saga pasa la misma que a ``save``); sin ella, la actual.
        """
        if not files:
            return Success(0)
        origen = raiz if raiz is not None else self._root
        if origen is None:
            return Failure(StoreError(code="NO_ROOT", message="No hay carpeta de documentos"))
        return await asyncio.to_thread(self._remove_sync, origen, files)

    @staticmethod
    def _remove_sync(root: Path, files: list[StoredFile]) -> Result[int, StoreError]:
        destinos: list[Path] = []
        for f in files:
            destino = _dentro_de(root, f.ruta_relativa)
            if destino is None:
                return Failure(
                    StoreError(code="IO", message=f"Ruta fuera de la raíz: {f.ruta_relativa!r}")
                )
            destinos.append(destino)
        borrados = 0
        try:
            for destino in destinos:
                if destino.is_file():
                    destino.unlink()
                    borrados += 1
        except OSError as exc:
            return Failure(_io(exc))
        return Success(borrados)

    async def move_root(self, nueva: Path, archivos: list[str]) -> Result[list[str], StoreError]:
        """Pasa la raíz a ``nueva`` moviendo exactamente ``archivos`` (rutas relativas).

        Nunca recorre la carpeta (los PDFs propios del tutor no se tocan) ni sobrescribe: si un
        destino ya existe no se mueve nada. Un archivo que ya no está en la raíz actual se omite.
        Si falla a medias, deshace solo lo que movió y la raíz no cambia. Devuelve las rutas
        movidas; ``move_root(anterior, movidas)`` las devuelve a su sitio (R26).
        """
        antigua = self._root
        resultado = await asyncio.to_thread(self._move_sync, antigua, nueva, archivos)
        if isinstance(resultado, Success):
            self._root = nueva
        return resultado

    @staticmethod
    def _move_sync(
        antigua: Path | None, nueva: Path, archivos: list[str]
    ) -> Result[list[str], StoreError]:
        try:
            nueva.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return Failure(StoreError(code="NOT_WRITABLE", message=f"{type(exc).__name__}: {exc}"))
        if not archivos or antigua is None:
            return Success([])
        candidatos: list[tuple[str, Path, Path]] = []
        for ruta in dict.fromkeys(archivos):
            origen, destino = _dentro_de(antigua, ruta), _dentro_de(nueva, ruta)
            if origen is None or destino is None:
                return Failure(StoreError(code="IO", message=f"Ruta fuera de la raíz: {ruta!r}"))
            candidatos.append((ruta, origen, destino))
        if not antigua.is_dir() or antigua.resolve() == nueva.resolve():
            return Success([])
        pares = [(r, o, d) for r, o, d in candidatos if o.is_file()]
        existentes = [r for r, _, d in pares if d.exists()]
        if existentes:
            return Failure(StoreError(code="IO", message=f"Ya existen en destino: {existentes}"))
        movidos: list[tuple[str, Path, Path]] = []
        try:
            for ruta, origen, destino in pares:
                destino.parent.mkdir(parents=True, exist_ok=True)
                if destino.exists():  # apareció entre la comprobación y el movimiento
                    raise FileExistsError(errno.EEXIST, "Ya existe en destino", str(destino))
                shutil.move(origen, destino)
                movidos.append((ruta, origen, destino))
        except OSError as exc:
            for _, origen, destino in reversed(movidos):
                try:
                    shutil.move(destino, origen)
                except OSError as exc_rb:
                    logger.error("store.rollback_failed", path=str(destino), error=str(exc_rb))
            return Failure(_error_os(exc))
        return Success([ruta for ruta, _, _ in movidos])

    # ── .tex ────────────────────────────────────────────────────────────
    async def save_tex(
        self, documento_id: str, tex: dict[str, str]
    ) -> Result[list[str], StoreError]:
        """Guarda ``{variante}.tex`` en ``tex_dir/{documento_id}/``; devuelve los nombres."""
        return await asyncio.to_thread(self._save_tex_sync, documento_id, tex)

    def _save_tex_sync(
        self, documento_id: str, tex: dict[str, str]
    ) -> Result[list[str], StoreError]:
        nombres = [documento_id, *tex]
        if not tex or any(not _es_componente(n) for n in nombres):
            return Failure(StoreError(code="IO", message="Identificador o variante no válidos"))
        try:
            datos = {k: v.encode("utf-8") for k, v in tex.items()}
        except UnicodeEncodeError as exc:
            return Failure(_io(exc))
        carpeta = self._tex_dir / documento_id
        try:
            for clave, contenido in datos.items():
                _escribir_atomico(carpeta / f"{clave}.tex", contenido)
        except OSError as exc:
            shutil.rmtree(carpeta, ignore_errors=True)
            return Failure(_io(exc))
        return Success([f"{k}.tex" for k in datos])

    async def save_log(self, documento_id: str, log: str) -> Result[None, StoreError]:
        """Guarda ``compile.log`` en ``tex_dir/{documento_id}/`` (junto a los ``.tex``)."""
        return await asyncio.to_thread(self._save_log_sync, documento_id, log)

    def _save_log_sync(self, documento_id: str, log: str) -> Result[None, StoreError]:
        if not _es_componente(documento_id):
            return Failure(StoreError(code="IO", message="Identificador no válido"))
        try:
            _escribir_atomico(self._tex_dir / documento_id / "compile.log", log.encode("utf-8"))
        except (OSError, UnicodeEncodeError) as exc:
            return Failure(_io(exc))
        return Success(None)

    # ── Escritura ───────────────────────────────────────────────────────
    async def check_writable(self) -> Result[None, StoreError]:
        """Crea y borra un archivo temporal en la raíz (fuera del bucle de eventos).

        Es la única comprobación fiable en Windows: ``os.access`` ignora las ACL.
        ``NO_ROOT`` sin carpeta; ``NOT_WRITABLE`` si no existe o no se puede escribir.
        """
        if self._root is None:
            return Failure(StoreError(code="NO_ROOT", message="No hay carpeta de documentos"))
        return await probe_writable(self._root)

    async def remove_tex(self, documento_id: str) -> Result[None, StoreError]:
        """Borra el directorio de ``.tex`` de un documento (saga)."""
        if not _es_componente(documento_id):
            return Failure(StoreError(code="IO", message="Identificador no válido"))
        await asyncio.to_thread(shutil.rmtree, self._tex_dir / documento_id, True)
        return Success(None)


async def probe_writable(carpeta: Path) -> Result[None, StoreError]:
    """Sonda real de escritura de ``carpeta`` (fuera del bucle de eventos).

    Crea y borra un archivo temporal: es la única comprobación fiable en Windows (``os.access``
    ignora las ACL). ``NOT_WRITABLE`` si no existe, no es carpeta o no admite escritura. La usan
    ``check_writable`` y Ajustes, antes de aceptar una carpeta nueva.
    """
    return await asyncio.to_thread(_probe_writable_sync, carpeta)


def _probe_writable_sync(root: Path) -> Result[None, StoreError]:
    if not root.is_dir():
        return Failure(StoreError(code="NOT_WRITABLE", message=f"No existe la carpeta {root}"))
    try:
        fd, nombre = tempfile.mkstemp(prefix=".mathtutor-prueba-", dir=root)
    except OSError as exc:
        error = _error_os(exc)
        return Failure(StoreError(code="NOT_WRITABLE", message=error.message))
    try:
        os.close(fd)
    finally:
        _borrar_mejor_esfuerzo([Path(nombre)])
    return Success(None)


def _es_componente(nombre: str) -> bool:
    """Un único componente de ruta, sin separadores, ``..`` ni unidades."""
    return (
        bool(nombre)
        and nombre not in {".", ".."}
        and "\x00" not in nombre
        and not any(c in nombre for c in "/\\:")
    )
