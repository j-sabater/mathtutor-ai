"""FileDocumentStore con ``tmp_path`` (spec 03 §A6, Fase 4 Task 6)."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import os
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from returns.result import Failure, Success

from mathtutor.documents.compiler import CompiledPdf
from mathtutor.documents.store import FileDocumentStore, StoredFile

pytestmark = pytest.mark.asyncio

FECHA = date(2026, 12, 21)


def _pdf(contenido: bytes = b"%PDF-1.4 uno", paginas: int = 2) -> CompiledPdf:
    return CompiledPdf(pdf=contenido, paginas=paginas)


def _store(tmp_path: Path, *, con_raiz: bool = True) -> FileDocumentStore:
    return FileDocumentStore(tmp_path / "docs" if con_raiz else None, tmp_path / "tex")


async def test_guarda_en_subcarpeta_con_sha256(tmp_path: Path) -> None:
    store = _store(tmp_path)
    r = await store.save(
        "serie_ejercicios",
        "Límite: ¿x→0?",
        FECHA,
        {"enunciados": _pdf(b"%PDF A"), "soluciones": _pdf(b"%PDF B", 3)},
    )
    assert isinstance(r, Success)
    por_variante = {f.variante: f for f in r.unwrap()}
    e = por_variante["enunciados"]
    assert e.ruta_relativa == "Ejercicios/2026-12-21 Límite ¿x→0 - enunciados.pdf"
    assert e.sha256 == hashlib.sha256(b"%PDF A").hexdigest()
    assert e.paginas == 2 and por_variante["soluciones"].paginas == 3
    assert (tmp_path / "docs" / e.ruta_relativa).read_bytes() == b"%PDF A"
    assert store.resolve(e, str(tmp_path / "docs")) == tmp_path / "docs" / e.ruta_relativa


@pytest.mark.parametrize(
    ("tipo", "carpeta"),
    [("apuntes", "Apuntes"), ("ejemplo_resuelto", "Ejemplos")],
)
async def test_subcarpeta_por_tipo(tmp_path: Path, tipo: str, carpeta: str) -> None:
    r = await _store(tmp_path).save(tipo, "Cadena", FECHA, {"unico": _pdf()})  # type: ignore[arg-type]  # test: tipo en parametrize
    assert r.unwrap()[0].ruta_relativa == f"{carpeta}/2026-12-21 Cadena.pdf"


async def test_colision_mismo_dia_sufijo_2(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for esperado in (
        "2026-12-21 Cadena.pdf",
        "2026-12-21 Cadena (2).pdf",
        "2026-12-21 Cadena (3).pdf",
    ):
        r = await store.save("apuntes", "Cadena", FECHA, {"unico": _pdf()})
        assert r.unwrap()[0].ruta_relativa == f"Apuntes/{esperado}"


async def test_colision_respeta_limite_120(tmp_path: Path) -> None:
    store = _store(tmp_path)
    titulo = "T" * 200
    nombres = []
    for _ in range(3):
        r = await store.save("apuntes", titulo, FECHA, {"unico": _pdf()})
        nombres.append(r.unwrap()[0].ruta_relativa.split("/")[-1])
    assert all(len(n) <= 120 for n in nombres)
    assert len(set(nombres)) == 3
    assert nombres[1].endswith(" (2).pdf") and nombres[1].startswith("2026-12-21 T")
    assert nombres[2].endswith(" (3).pdf")


async def test_colision_con_variante_mantiene_variante(tmp_path: Path) -> None:
    store = _store(tmp_path)
    pdfs = {"enunciados": _pdf(), "soluciones": _pdf()}
    await store.save("serie_ejercicios", "T" * 200, FECHA, pdfs)
    r = await store.save("serie_ejercicios", "T" * 200, FECHA, pdfs)
    nombres = [f.ruta_relativa.split("/")[-1] for f in r.unwrap()]
    assert all(len(n) <= 120 for n in nombres)
    assert any(n.endswith(" - enunciados (2).pdf") for n in nombres)
    assert any(n.endswith(" - soluciones (2).pdf") for n in nombres)


async def test_sin_raiz_no_root(tmp_path: Path) -> None:
    store = _store(tmp_path, con_raiz=False)
    assert store.root() is None
    r = await store.save("apuntes", "X", FECHA, {"unico": _pdf()})
    assert isinstance(r, Failure) and r.failure().code == "NO_ROOT"


async def test_raiz_no_escribible(tmp_path: Path) -> None:
    fichero = tmp_path / "es-un-fichero"
    fichero.write_text("x")
    store = FileDocumentStore(fichero / "sub", tmp_path / "tex")
    r = await store.save("apuntes", "X", FECHA, {"unico": _pdf()})
    assert isinstance(r, Failure) and r.failure().code == "NOT_WRITABLE"


async def test_variante_desconocida_es_io(tmp_path: Path) -> None:
    r = await _store(tmp_path).save("apuntes", "X", FECHA, {"otra": _pdf()})
    assert isinstance(r, Failure) and r.failure().code == "IO"


async def test_check_no_encontrado_y_modificado(tmp_path: Path) -> None:
    store = _store(tmp_path)
    raiz = str(tmp_path / "docs")
    f = (await store.save("apuntes", "X", FECHA, {"unico": _pdf()})).unwrap()[0]
    assert await store.check(f, raiz) == "ok"
    (tmp_path / "docs" / f.ruta_relativa).write_bytes(b"otro")
    assert await store.check(f, raiz) == "modificado"
    (tmp_path / "docs" / f.ruta_relativa).unlink()
    assert await store.check(f, raiz) == "no_encontrado"


@pytest.mark.parametrize(
    "ruta", ["../fuera.pdf", "Apuntes/../../fuera.pdf", "/etc/passwd", "C:/x.pdf"]
)
async def test_rutas_que_escapan_se_rechazan(tmp_path: Path, ruta: str) -> None:
    store = _store(tmp_path)
    (tmp_path / "fuera.pdf").write_bytes(b"x")
    f = StoredFile(variante="unico", ruta_relativa=ruta, sha256="0" * 64, paginas=1)
    raiz = str(tmp_path / "docs")
    assert await store.check(f, raiz) == "no_encontrado"
    with pytest.raises(ValueError, match="fuera de la raíz"):
        store.resolve(f, raiz)
    r = await store.remove([f])
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert (tmp_path / "fuera.pdf").exists()


async def test_move_root_mueve_y_cuenta(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    b = (await store.save("serie_ejercicios", "B", FECHA, {"unico": _pdf()})).unwrap()[0]
    nueva = tmp_path / "nueva"
    r = await store.move_root(nueva, [a.ruta_relativa, b.ruta_relativa])
    assert r == Success([a.ruta_relativa, b.ruta_relativa])
    assert store.root() == nueva
    assert (nueva / a.ruta_relativa).exists() and (nueva / b.ruta_relativa).exists()
    assert not (tmp_path / "docs" / a.ruta_relativa).exists()
    assert await store.check(a, str(nueva)) == "ok"


async def test_move_root_sin_mover_solo_cambia_raiz(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    r = await store.move_root(tmp_path / "otra", [])
    assert r == Success([])
    assert store.root() == tmp_path / "otra"
    assert (tmp_path / "docs" / a.ruta_relativa).exists()


async def test_move_root_conflicto_no_mueve_nada(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    destino = tmp_path / "nueva" / a.ruta_relativa
    destino.parent.mkdir(parents=True)
    destino.write_bytes(b"ya estaba")
    r = await store.move_root(tmp_path / "nueva", [a.ruta_relativa])
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert (tmp_path / "docs" / a.ruta_relativa).exists()
    assert destino.read_bytes() == b"ya estaba"  # nunca se sobrescribe
    assert store.root() == tmp_path / "docs"


async def test_move_root_solo_mueve_los_archivos_indicados(tmp_path: Path) -> None:
    """R26: los PDFs del tutor (en la raíz vieja o ya en la nueva) no se tocan."""
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    vieja, nueva = tmp_path / "docs", tmp_path / "nueva"
    (vieja / "Apuntes" / "mio.pdf").write_bytes(b"del tutor")
    (nueva / "Apuntes").mkdir(parents=True)
    (nueva / "Apuntes" / "otro.pdf").write_bytes(b"ya estaba")
    r = await store.move_root(nueva, [a.ruta_relativa, "Apuntes/no-existe.pdf"])
    assert r == Success([a.ruta_relativa])  # el que ya no está se omite
    assert (vieja / "Apuntes" / "mio.pdf").read_bytes() == b"del tutor"
    # Volver atrás con lo movido deja la nueva como estaba.
    atras = await store.move_root(vieja, r.unwrap())
    assert atras == Success([a.ruta_relativa])
    assert store.root() == vieja
    assert (vieja / a.ruta_relativa).exists()
    assert (nueva / "Apuntes" / "otro.pdf").read_bytes() == b"ya estaba"
    assert not (vieja / "Apuntes" / "otro.pdf").exists()


async def test_move_root_rechaza_rutas_que_escapan(tmp_path: Path) -> None:
    store = _store(tmp_path)
    (tmp_path / "fuera.pdf").write_bytes(b"x")
    r = await store.move_root(tmp_path / "nueva", ["../fuera.pdf"])
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert (tmp_path / "fuera.pdf").exists()
    assert store.root() == tmp_path / "docs"


async def test_remove_borra_lo_escrito(tmp_path: Path) -> None:
    store = _store(tmp_path)
    fs = (
        await store.save(
            "serie_ejercicios", "S", FECHA, {"enunciados": _pdf(), "soluciones": _pdf()}
        )
    ).unwrap()
    r = await store.remove(fs)
    assert r == Success(2)
    assert not any((tmp_path / "docs").rglob("*.pdf"))
    assert await store.remove(fs) == Success(0)  # idempotente


async def test_save_tex_escribe_por_documento(tmp_path: Path) -> None:
    store = _store(tmp_path)
    r = await store.save_tex("doc-1", {"enunciados": "\\a ñ", "soluciones": "\\b"})
    assert isinstance(r, Success)
    assert (tmp_path / "tex" / "doc-1" / "enunciados.tex").read_text(encoding="utf-8") == "\\a ñ"
    assert (await store.remove_tex("doc-1")) == Success(None)
    assert not (tmp_path / "tex" / "doc-1").exists()


async def test_save_log_escribe_junto_a_los_tex(tmp_path: Path) -> None:
    store = _store(tmp_path)
    await store.save_tex("doc-1", {"unico": "ok"})
    assert await store.save_log("doc-1", "! Error ñ") == Success(None)
    assert (tmp_path / "tex" / "doc-1" / "compile.log").read_text(encoding="utf-8") == "! Error ñ"
    assert await store.remove_tex("doc-1") == Success(None)
    assert not (tmp_path / "tex" / "doc-1").exists()
    assert isinstance(await store.save_log("../x", "l"), Failure)


async def test_save_tex_surrogate_no_lanza(tmp_path: Path) -> None:
    store = _store(tmp_path)
    r = await store.save_tex("doc-1", {"unico": "ok", "otro": "mal \ud800"})
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert not (tmp_path / "tex" / "doc-1").exists()


@pytest.mark.parametrize("doc_id", ["../x", "a/b", "", "a\\b", ".."])
async def test_save_tex_id_inseguro(tmp_path: Path, doc_id: str) -> None:
    r = await _store(tmp_path).save_tex(doc_id, {"unico": "x"})
    assert isinstance(r, Failure) and r.failure().code == "IO"


async def test_save_tex_clave_insegura(tmp_path: Path) -> None:
    r = await _store(tmp_path).save_tex("d", {"../x": "x"})
    assert isinstance(r, Failure) and r.failure().code == "IO"


async def test_saves_concurrentes_no_se_pisan(tmp_path: Path) -> None:
    store = _store(tmp_path)
    contenidos = [f"%PDF {i}".encode() for i in range(8)]
    resultados = await asyncio.gather(
        *(store.save("apuntes", "Cadena", FECHA, {"unico": _pdf(c)}) for c in contenidos)
    )
    ficheros = [r.unwrap()[0] for r in resultados]
    assert len({f.ruta_relativa for f in ficheros}) == 8
    assert len(list((tmp_path / "docs" / "Apuntes").iterdir())) == 8  # sin temporales
    for f, c in zip(ficheros, contenidos, strict=True):
        assert f.sha256 == hashlib.sha256(c).hexdigest()
        assert await store.check(f, str(tmp_path / "docs")) == "ok"


async def test_saves_concurrentes_con_variantes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    pdfs = {"enunciados": _pdf(b"E"), "soluciones": _pdf(b"S")}
    rs = await asyncio.gather(*(store.save("serie_ejercicios", "S", FECHA, pdfs) for _ in range(5)))
    rutas = {f.ruta_relativa for r in rs for f in r.unwrap()}
    assert len(rutas) == 10


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="requiere permisos POSIX y no ser root",
)
async def test_carpeta_existente_solo_lectura_es_not_writable(tmp_path: Path) -> None:
    raiz = tmp_path / "docs"
    (raiz / "Apuntes").mkdir(parents=True)
    raiz.chmod(0o500)
    (raiz / "Apuntes").chmod(0o500)
    try:
        r = await FileDocumentStore(raiz, tmp_path / "tex").save(
            "apuntes", "X", FECHA, {"unico": _pdf()}
        )
    finally:
        (raiz / "Apuntes").chmod(0o700)
        raiz.chmod(0o700)
    assert isinstance(r, Failure) and r.failure().code == "NOT_WRITABLE"


async def test_titulo_con_surrogate_no_lanza(tmp_path: Path) -> None:
    r = await _store(tmp_path).save("apuntes", "mal \ud800", FECHA, {"unico": _pdf()})
    assert isinstance(r, Failure) and r.failure().code == "IO"


async def test_save_no_depende_de_hard_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def link_falla(*_a: object, **_k: object) -> None:
        raise OSError(errno.EPERM, "sin hard links")

    monkeypatch.setattr(os, "link", link_falla)
    store = _store(tmp_path)
    r = await store.save("apuntes", "X", FECHA, {"unico": _pdf()})
    assert isinstance(r, Success)
    assert await store.check(r.unwrap()[0], str(tmp_path / "docs")) == "ok"


async def test_fallo_de_escritura_tras_reclamar_no_deja_fichero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_fdopen = os.fdopen

    class _Falla:
        def __init__(self, fd: int) -> None:
            self._f = real_fdopen(fd, "wb")

        def __enter__(self) -> _Falla:
            return self

        def __exit__(self, *a: object) -> None:
            self._f.close()

        def write(self, _d: bytes) -> int:
            raise OSError(errno.ENOSPC, "disco lleno")

    monkeypatch.setattr(os, "fdopen", lambda fd, _m: _Falla(fd))
    store = _store(tmp_path)
    r = await store.save(
        "serie_ejercicios", "X", FECHA, {"enunciados": _pdf(), "soluciones": _pdf()}
    )
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert not list((tmp_path / "docs").rglob("*.pdf"))
    assert not list((tmp_path / "docs").rglob("*.tmp"))


async def test_variante_ocupada_libera_la_primera_y_sube_n(tmp_path: Path) -> None:
    store = _store(tmp_path)
    carpeta = tmp_path / "docs" / "Ejercicios"
    carpeta.mkdir(parents=True)
    (carpeta / "2026-12-21 S - soluciones.pdf").write_bytes(b"ajeno")
    r = await store.save(
        "serie_ejercicios", "S", FECHA, {"enunciados": _pdf(), "soluciones": _pdf()}
    )
    nombres = sorted(f.ruta_relativa.split("/")[-1] for f in r.unwrap())
    assert nombres == ["2026-12-21 S - enunciados (2).pdf", "2026-12-21 S - soluciones (2).pdf"]
    assert not (carpeta / "2026-12-21 S - enunciados.pdf").exists()
    assert (carpeta / "2026-12-21 S - soluciones.pdf").read_bytes() == b"ajeno"


async def test_move_root_fallo_a_medias_hace_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    fs = [
        (await store.save("apuntes", t, FECHA, {"unico": _pdf(t.encode())})).unwrap()[0]
        for t in ("A", "B", "C")
    ]
    real = shutil.move
    llamadas: list[int] = []

    def move_falla_3a(src: Path, dst: Path) -> object:
        if len(llamadas) == 2 and "nueva" in str(dst):
            raise OSError(errno.EIO, "fallo forzado")
        llamadas.append(1)
        return real(src, dst)

    (tmp_path / "nueva" / "Apuntes").mkdir(parents=True)
    (tmp_path / "nueva" / "Apuntes" / "ajeno.pdf").write_bytes(b"ajeno")
    (tmp_path / "docs" / "Apuntes" / "mio.pdf").write_bytes(b"mio")
    monkeypatch.setattr(shutil, "move", move_falla_3a)
    r = await store.move_root(tmp_path / "nueva", [f.ruta_relativa for f in fs])
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert store.root() == tmp_path / "docs"
    for f in fs:
        assert await store.check(f, str(tmp_path / "docs")) == "ok"
        assert not (tmp_path / "nueva" / f.ruta_relativa).exists()
    # Solo se deshicieron los pares movidos: lo ajeno sigue donde estaba.
    assert (tmp_path / "nueva" / "Apuntes" / "ajeno.pdf").read_bytes() == b"ajeno"
    assert (tmp_path / "docs" / "Apuntes" / "mio.pdf").read_bytes() == b"mio"


async def test_fake_cumple_el_protocolo_saga(tmp_path: Path) -> None:
    from tests.fakes.document_store import FakeDocumentStore

    from mathtutor.documents.store import DocumentStoreSaga

    fake: DocumentStoreSaga = FakeDocumentStore()
    real: DocumentStoreSaga = _store(tmp_path)
    fs = (await fake.save("apuntes", "X", FECHA, {"unico": _pdf()})).unwrap()
    assert await fake.check(fs[0], "/fake-docs") == "ok"
    assert await fake.remove(fs) == Success(1)
    assert await fake.check(fs[0], "/fake-docs") == "no_encontrado"
    assert real.root() is not None


# ── check_writable (sonda real antes de generar) ───────────────────────


async def test_check_writable_ok_no_deja_rastro(tmp_path: Path) -> None:
    store = _store(tmp_path)
    (tmp_path / "docs").mkdir()

    r = await store.check_writable()

    assert isinstance(r, Success)
    assert list((tmp_path / "docs").iterdir()) == []


async def test_check_writable_sin_raiz_es_no_root(tmp_path: Path) -> None:
    r = await _store(tmp_path, con_raiz=False).check_writable()

    assert isinstance(r, Failure) and r.failure().code == "NO_ROOT"


async def test_check_writable_carpeta_inexistente_no_escribible(tmp_path: Path) -> None:
    r = await _store(tmp_path).check_writable()

    assert isinstance(r, Failure) and r.failure().code == "NOT_WRITABLE"
    assert not (tmp_path / "docs").exists()  # la sonda no crea la carpeta


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod sin efecto",
)
async def test_check_writable_carpeta_de_solo_lectura(tmp_path: Path) -> None:
    raiz = tmp_path / "docs"
    raiz.mkdir()
    raiz.chmod(0o500)
    try:
        r = await _store(tmp_path).check_writable()
    finally:
        raiz.chmod(0o700)

    assert isinstance(r, Failure) and r.failure().code == "NOT_WRITABLE"


async def test_save_y_remove_con_raiz_explicita_ignoran_la_actual(tmp_path: Path) -> None:
    store = _store(tmp_path)
    otra = tmp_path / "otra"
    otra.mkdir()
    f = (await store.save("apuntes", "X", FECHA, {"unico": _pdf()}, raiz=otra)).unwrap()[0]
    assert (otra / f.ruta_relativa).is_file()
    assert not (tmp_path / "docs" / f.ruta_relativa).exists()
    # Un archivo homónimo en la raíz actual no se toca al compensar en ``otra``.
    (tmp_path / "docs" / "Apuntes").mkdir(parents=True)
    (tmp_path / "docs" / f.ruta_relativa).write_bytes(b"del tutor")
    assert await store.remove([f], raiz=otra) == Success(1)
    assert not (otra / f.ruta_relativa).exists()
    assert (tmp_path / "docs" / f.ruta_relativa).read_bytes() == b"del tutor"


async def test_save_con_raiz_explicita_sin_raiz_actual(tmp_path: Path) -> None:
    otra = tmp_path / "otra"
    otra.mkdir()
    r = await _store(tmp_path, con_raiz=False).save(
        "apuntes", "X", FECHA, {"unico": _pdf()}, raiz=otra
    )
    assert isinstance(r, Success)
