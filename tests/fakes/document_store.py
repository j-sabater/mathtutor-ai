"""``DocumentStoreSaga`` en memoria para los tests del subflujo de generación."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Literal, cast

from returns.result import Failure, Result, Success

from mathtutor.documents.compiler import CompiledPdf
from mathtutor.documents.models import TipoDocumento
from mathtutor.documents.store import StoredFile, StoreError, Variante

_CARPETAS = {"serie_ejercicios": "Ejercicios", "apuntes": "Apuntes", "ejemplo_resuelto": "Ejemplos"}


class FakeDocumentStore:
    """Guarda en diccionarios; ``fail_save``/``fail_tex`` fuerzan errores."""

    def __init__(
        self,
        root: Path | None = Path("/fake-docs"),
        *,
        fail_save: StoreError | None = None,
        fail_tex: StoreError | None = None,
        fail_writable: StoreError | None = None,
    ) -> None:
        self._root = root
        self.fail_save = fail_save
        self.fail_tex = fail_tex
        self.fail_writable = fail_writable
        self.pdfs: dict[str, bytes] = {}
        self.tex: dict[str, dict[str, str]] = {}
        self.logs: dict[str, str] = {}
        self.removed: list[StoredFile] = []

    def root(self) -> Path | None:
        return self._root

    async def save(
        self,
        tipo: TipoDocumento,
        titulo: str,
        fecha: date,
        pdfs: dict[str, CompiledPdf],
        *,
        raiz: Path | None = None,
    ) -> Result[list[StoredFile], StoreError]:
        if (raiz if raiz is not None else self._root) is None:
            return Failure(StoreError(code="NO_ROOT"))
        if self.fail_save is not None:
            return Failure(self.fail_save)
        out: list[StoredFile] = []
        for variante, c in pdfs.items():
            sufijo = "" if variante == "unico" else f" - {variante}"
            ruta = f"{_CARPETAS[tipo]}/{fecha.isoformat()} {titulo}{sufijo}.pdf"
            n = 1
            while ruta in self.pdfs:
                n += 1
                ruta = f"{_CARPETAS[tipo]}/{fecha.isoformat()} {titulo}{sufijo} ({n}).pdf"
            self.pdfs[ruta] = c.pdf
            out.append(
                StoredFile(
                    variante=cast(Variante, variante),
                    ruta_relativa=ruta,
                    sha256=hashlib.sha256(c.pdf).hexdigest(),
                    paginas=c.paginas,
                )
            )
        return Success(out)

    def resolve(self, f: StoredFile, raiz: str) -> Path:
        return Path(raiz) / f.ruta_relativa

    async def check(self, f: StoredFile, raiz: str) -> Literal["ok", "no_encontrado", "modificado"]:
        datos = self.pdfs.get(f.ruta_relativa)
        if datos is None:
            return "no_encontrado"
        return "ok" if hashlib.sha256(datos).hexdigest() == f.sha256 else "modificado"

    async def move_root(self, nueva: Path, archivos: list[str]) -> Result[list[str], StoreError]:
        self._root = nueva
        return Success([r for r in dict.fromkeys(archivos) if r in self.pdfs])

    async def save_tex(
        self, documento_id: str, tex: dict[str, str]
    ) -> Result[list[str], StoreError]:
        if self.fail_tex is not None:
            return Failure(self.fail_tex)
        self.tex[documento_id] = dict(tex)
        return Success([f"{k}.tex" for k in tex])

    async def save_log(self, documento_id: str, log: str) -> Result[None, StoreError]:
        self.logs[documento_id] = log
        return Success(None)

    async def remove(
        self, files: list[StoredFile], *, raiz: Path | None = None
    ) -> Result[int, StoreError]:
        self.removed.extend(files)
        borrados = 0
        for f in files:
            if self.pdfs.pop(f.ruta_relativa, None) is not None:
                borrados += 1
        return Success(borrados)

    async def remove_tex(self, documento_id: str) -> Result[None, StoreError]:
        self.tex.pop(documento_id, None)
        self.logs.pop(documento_id, None)
        return Success(None)

    async def check_writable(self) -> Result[None, StoreError]:
        if self._root is None:
            return Failure(StoreError(code="NO_ROOT"))
        if self.fail_writable is not None:
            return Failure(self.fail_writable)
        return Success(None)
