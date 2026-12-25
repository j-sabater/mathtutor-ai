"""TectonicCompiler con ejecutables falsos: ``make test`` nunca llama a Tectonic real."""

from __future__ import annotations

import asyncio
import stat
import sys
import time
from datetime import date
from pathlib import Path

import pytest
from returns.result import Failure, Success
from tests.fakes.compiler import FakeLatexCompiler, minimal_pdf

from mathtutor.documents.compiler import (
    CompileError,
    TectonicCompiler,
    compile_timeout,
    preambulo_v1,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(sys.platform == "win32", reason="ejecutables falsos son scripts POSIX"),
]


_BASE = preambulo_v1()
TEX_OK = _BASE + "\\begin{document}x\\end{document}"


def _script(tmp_path: Path, cuerpo: str) -> Path:
    path = tmp_path / "fake-tectonic"
    path.write_text("#!/bin/sh\n" + cuerpo, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


async def test_binario_ausente_not_installed(tmp_path: Path) -> None:
    comp = TectonicCompiler(tmp_path / "no-existe", tmp_path / "cache")
    r = await comp.compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "NOT_INSTALLED"


async def test_sin_binario_en_path_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    r = await TectonicCompiler(None, tmp_path / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "NOT_INSTALLED"


async def test_timeout_mata_proceso(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    binario = _script(tmp_path, f'echo $$ > "{pidfile}"\nexec sleep 30\n')
    t0 = time.monotonic()
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK, timeout_s=0.5)
    assert time.monotonic() - t0 < 10
    assert isinstance(r, Failure)
    assert r.failure().code == "TIMEOUT"
    pid = int(pidfile.read_text())
    assert not Path(f"/proc/{pid}").exists()  # el proceso está muerto y recogido


async def test_error_latex_devuelve_log(tmp_path: Path) -> None:
    binario = _script(tmp_path, 'echo "! Undefined control sequence."\nexit 1\n')
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert "Undefined control sequence" in r.failure().log


async def test_exito_cuenta_paginas_y_usa_flags_seguros(tmp_path: Path) -> None:
    origen = tmp_path / "origen.pdf"
    origen.write_bytes(minimal_pdf(2))
    args = tmp_path / "args"
    binario = _script(
        tmp_path,
        f'echo "$@" > "{args}"\necho "$TECTONIC_CACHE_DIR" >> "{args}"\n'
        f'cp "{origen}" documento.pdf\n',
    )
    cache = tmp_path / "cache"
    r = await TectonicCompiler(binario, cache).compile(TEX_OK)
    assert isinstance(r, Success)
    assert r.unwrap().paginas == 2
    assert r.unwrap().pdf.startswith(b"%PDF")
    lineas = args.read_text().splitlines()
    assert "--untrusted" in lineas[0]
    assert "compile" in lineas[0]
    assert lineas[1] == str(cache)


async def test_exito_sin_pdf_es_error_latex(tmp_path: Path) -> None:
    binario = _script(tmp_path, "exit 0\n")
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"


async def test_pdf_corrupto_es_error_latex(tmp_path: Path) -> None:
    binario = _script(tmp_path, "echo basura > documento.pdf\n")
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"


async def test_fake_compiler_guionizado() -> None:
    fake = FakeLatexCompiler(errores=[CompileError(code="LATEX", log="boom")], paginas=3)
    primero = await fake.compile("a")
    segundo = await fake.compile("b")
    assert isinstance(primero, Failure)
    assert isinstance(segundo, Success)
    assert segundo.unwrap().paginas == 3
    assert fake.llamadas == ["a", "b"]


_PRIMITIVAS = [
    "input", "include", "InputIfFileExists", "openin", "openout", "read", "write",
    "immediate", "newread", "newwrite", "closein", "closeout", "catcode", "csname",
    "scantokens", "includegraphics", "verbatiminput", "lstinputlisting", "directlua", "special",
]  # fmt: skip


@pytest.mark.parametrize("nombre", _PRIMITIVAS)
async def test_primitiva_prohibida_rechazada_sin_lanzar_binario(
    tmp_path: Path, nombre: str
) -> None:
    marca = tmp_path / "lanzado"
    binario = _script(tmp_path, f'touch "{marca}"\nexit 0\n')
    tex = f"\\documentclass{{article}}\\begin{{document}}\\{nombre}{{/etc/passwd}}\\end{{document}}"
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(tex)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert nombre in r.failure().log
    assert not marca.exists()


async def test_inputenc_y_prefijos_no_son_primitivas_prohibidas(tmp_path: Path) -> None:
    origen = tmp_path / "o.pdf"
    origen.write_bytes(minimal_pdf())
    binario = _script(tmp_path, f'cp "{origen}" documento.pdf\n')
    tex = TEX_OK.replace("x\\end", "\\readable\\writer\\end")
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(tex)
    assert isinstance(r, Success)


async def test_documentos_reales_pasan_el_filtro(tmp_path: Path) -> None:
    from tests.unit.documents.test_render_documento import _apuntes, _ej, _serie, _ver

    from mathtutor.documents.models import EjemploResuelto
    from mathtutor.documents.render import render_documento

    fecha = date(2026, 12, 21)
    casos = [
        render_documento(_serie(), [_ver(), _ver()], fecha),
        render_documento(
            EjemploResuelto(titulo="Ej", ejercicio=_ej(), por_que="Porque sí."), [_ver()], fecha
        ),
        render_documento(_apuntes(), [_ver()] * 6, fecha),
    ]
    origen = tmp_path / "o.pdf"
    origen.write_bytes(minimal_pdf())
    binario = _script(tmp_path, f'cp "{origen}" documento.pdf\n')
    n = 0
    for caso in casos:
        assert isinstance(caso, Success), caso
        for tex in caso.unwrap().values():
            res = await TectonicCompiler(binario, tmp_path / "cache").compile(tex)
            assert isinstance(res, Success), res
            n += 1
    assert n == 4


def _vivo(pid: int) -> bool:
    try:
        return "Z" not in Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False


async def test_timeout_con_nieto_reteniendo_stdout_vuelve_pronto(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    binario = _script(tmp_path, f'sleep 30 &\necho $! > "{pids}"\nexec sleep 30\n')
    t0 = time.monotonic()
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK, timeout_s=0.5)
    assert time.monotonic() - t0 < 0.5 + 3.5
    assert isinstance(r, Failure)
    assert r.failure().code == "TIMEOUT"
    await asyncio.sleep(0.2)
    assert not _vivo(int(pids.read_text()))


async def test_cancelacion_mata_proceso_y_nieto(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    binario = _script(tmp_path, f'sleep 30 &\necho $! > "{pids}"\nexec sleep 30\n')
    tarea = asyncio.create_task(TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK))
    for _ in range(100):
        if pids.exists() and pids.read_text().strip():
            break
        await asyncio.sleep(0.05)
    nieto = int(pids.read_text())
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    await asyncio.sleep(0.2)
    assert not _vivo(nieto)


async def test_binario_no_ejecutable_not_installed(tmp_path: Path) -> None:
    malo = tmp_path / "malo"
    malo.write_bytes(b"\x00\x01basura")
    malo.chmod(0o755)
    r = await TectonicCompiler(malo, tmp_path / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "NOT_INSTALLED"


async def test_cache_dir_no_creable_es_error_controlado(tmp_path: Path) -> None:
    bloque = tmp_path / "fichero"
    bloque.write_text("no soy un directorio")
    binario = _script(tmp_path, "exit 0\n")
    r = await TectonicCompiler(binario, bloque / "cache").compile(TEX_OK)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert "preparar" in r.failure().log


_DOC = "\\documentclass{article}\\begin{document}%s\\end{document}"
_RECHAZADOS_R19 = [
    "\\^^69nput{/tmp/f}",
    "^^5cinput{/tmp/f}",
    "\\makeatletter\\@@input{/tmp/f}",
    "\\@firstoftwo{a}{b}",
    "\\makeatother",
    "\\ExplSyntaxOn",
    "\\ExplSyntaxOff",
    "\\usepackage{verbatim}",
    "\\RequirePackage{x}",
    "\\documentclass{article}",
    "\\begin{document}",
    "\\XeTeXpdffile{x}",
    "\\XeTeXpicfile{x}",
    "\\pdffiledump{x}",
    "\\pdfximage{x}",
    "\\uppercase{a}",
    "\\lowercase{a}",
    "\\expandafter\\relax",
    "\\string\\x",
    "\\let\\a\\b",
    "\\def\\a{b}",
    "\\gdef\\a{b}",
    "\\edef\\a{b}",
    "\\xdef\\a{b}",
    "\\newcommand{\\a}{b}",
    "\\renewcommand{\\a}{b}",
    "\\providecommand{\\a}{b}",
    "\\DeclareRobustCommand{\\a}{b}",
    "\\protected\\def",
]


@pytest.mark.parametrize("cuerpo", _RECHAZADOS_R19)
async def test_r19_rechazado_sin_lanzar_binario(tmp_path: Path, cuerpo: str) -> None:
    marca = tmp_path / "lanzado"
    binario = _script(tmp_path, f'touch "{marca}"\nexit 0\n')
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(_DOC % cuerpo)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert not marca.exists()


async def test_preambulo_propio_permitido_y_left_right_pasan(tmp_path: Path) -> None:
    origen = tmp_path / "o.pdf"
    origen.write_bytes(minimal_pdf())
    binario = _script(tmp_path, f'cp "{origen}" documento.pdf\n')
    pre = "\\documentclass{article}\\usepackage{amsmath}"
    tex = pre + "\\begin{document}$\\left(x\\right)$\\end{document}"
    comp = TectonicCompiler(binario, tmp_path / "cache", allowed_preambles=frozenset({pre}))
    r = await comp.compile(tex)
    assert isinstance(r, Success), r
    r2 = await TectonicCompiler(binario, tmp_path / "cache").compile(tex)
    assert isinstance(r2, Failure)


_PRE_MALOS = {
    "extra_paquete": _BASE + "\\usepackage{fancyvrb}",
    "opciones_distintas": _BASE.replace("a4paper,margin=2.5cm", "a4paper,margin=0cm"),
    "paquete_ruta": _BASE + "\\usepackage{/tmp/x}",
    "clase_ruta": _BASE.replace(
        "\\documentclass[12pt,a4paper]{article}", "\\documentclass{/tmp/x}"
    ),
}


@pytest.mark.parametrize("nombre", list(_PRE_MALOS))
async def test_preambulo_no_permitido_rechazado_sin_lanzar_binario(
    tmp_path: Path, nombre: str
) -> None:
    marca = tmp_path / "lanzado"
    binario = _script(tmp_path, f'touch "{marca}"\nexit 0\n')
    tex = _PRE_MALOS[nombre] + "\\begin{document}x\\end{document}"
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(tex)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert "preámbulo" in r.failure().log
    assert not marca.exists()


async def test_sin_begin_document_rechazado(tmp_path: Path) -> None:
    marca = tmp_path / "lanzado"
    binario = _script(tmp_path, f'touch "{marca}"\nexit 0\n')
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(_BASE + "x")
    assert isinstance(r, Failure)
    assert "begin{document}" in r.failure().log
    assert not marca.exists()


# ── Timeout de la primera compilación (R30) ────────────────────────────


async def test_compile_timeout_primera_vez_si_la_cache_falta_o_esta_vacia(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    assert compile_timeout(cache, normal_s=60, first_run_s=300) == 300  # no existe
    cache.mkdir()
    assert compile_timeout(cache, normal_s=60, first_run_s=300) == 300  # vacía
    (cache / "bundle").write_bytes(b"x")
    assert compile_timeout(cache, normal_s=60, first_run_s=300) == 60  # ya caliente


async def test_compile_timeout_nunca_baja_del_normal(tmp_path: Path) -> None:
    assert compile_timeout(tmp_path / "no", normal_s=90, first_run_s=30) == 90


async def test_cache_fria_usa_el_timeout_de_primera_vez(tmp_path: Path) -> None:
    binario = _script(tmp_path, "sleep 1\nexit 1\n")
    comp = TectonicCompiler(binario, tmp_path / "cache", first_run_timeout_s=30)
    r = await comp.compile(TEX_OK, timeout_s=0.3)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"  # no TIMEOUT: con la caché fría el margen es 30 s


async def test_cache_caliente_usa_el_timeout_normal(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "bundle").write_bytes(b"x")
    binario = _script(tmp_path, "sleep 5\nexit 1\n")
    comp = TectonicCompiler(binario, cache, first_run_timeout_s=30)
    r = await comp.compile(TEX_OK, timeout_s=0.3)
    assert isinstance(r, Failure)
    assert r.failure().code == "TIMEOUT"


async def test_timeout_sin_killpg_mata_el_proceso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows no tiene ``os.killpg``: el timeout no debe lanzar ``AttributeError`` (M-3)."""
    monkeypatch.delattr("os.killpg")
    pidfile = tmp_path / "pid"
    binario = _script(tmp_path, f'echo $$ > "{pidfile}"\nexec sleep 30\n')
    r = await TectonicCompiler(binario, tmp_path / "cache").compile(TEX_OK, timeout_s=0.5)
    assert isinstance(r, Failure)
    assert r.failure().code == "TIMEOUT"
    assert not Path(f"/proc/{int(pidfile.read_text())}").exists()
