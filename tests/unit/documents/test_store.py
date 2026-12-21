"""FileDocumentStore con ``tmp_path`` (spec 03 §A6, Fase 4 Task 6)."""

from __future__ import annotations

import hashlib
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
    r = await store.move_root(nueva, True)
    assert r == Success(2)
    assert store.root() == nueva
    assert (nueva / a.ruta_relativa).exists() and (nueva / b.ruta_relativa).exists()
    assert not (tmp_path / "docs" / a.ruta_relativa).exists()
    assert await store.check(a, str(nueva)) == "ok"


async def test_move_root_sin_mover_solo_cambia_raiz(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    r = await store.move_root(tmp_path / "otra", False)
    assert r == Success(0)
    assert store.root() == tmp_path / "otra"
    assert (tmp_path / "docs" / a.ruta_relativa).exists()


async def test_move_root_conflicto_no_mueve_nada(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = (await store.save("apuntes", "A", FECHA, {"unico": _pdf()})).unwrap()[0]
    destino = tmp_path / "nueva" / a.ruta_relativa
    destino.parent.mkdir(parents=True)
    destino.write_bytes(b"ya estaba")
    r = await store.move_root(tmp_path / "nueva", True)
    assert isinstance(r, Failure) and r.failure().code == "IO"
    assert (tmp_path / "docs" / a.ruta_relativa).exists()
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
