"""TectonicCompiler con ejecutables falsos: ``make test`` nunca llama a Tectonic real."""

from __future__ import annotations

import stat
import sys
import time
from pathlib import Path

import pytest
from returns.result import Failure, Success
from tests.fakes.compiler import FakeLatexCompiler, minimal_pdf

from mathtutor.documents.compiler import CompileError, TectonicCompiler

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(sys.platform == "win32", reason="ejecutables falsos son scripts POSIX"),
]


def _script(tmp_path: Path, cuerpo: str) -> Path:
    path = tmp_path / "fake-tectonic"
    path.write_text("#!/bin/sh\n" + cuerpo, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


async def test_binario_ausente_not_installed(tmp_path: Path) -> None:
    comp = TectonicCompiler(tmp_path / "no-existe", tmp_path / "cache")
    r = await comp.compile("\\documentclass{article}")
    assert isinstance(r, Failure)
    assert r.failure().code == "NOT_INSTALLED"


async def test_sin_binario_en_path_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    r = await TectonicCompiler(None, tmp_path / "cache").compile("x")
    assert isinstance(r, Failure)
    assert r.failure().code == "NOT_INSTALLED"


async def test_timeout_mata_proceso(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    binario = _script(tmp_path, f'echo $$ > "{pidfile}"\nexec sleep 30\n')
    t0 = time.monotonic()
    r = await TectonicCompiler(binario, tmp_path / "cache").compile("x", timeout_s=0.5)
    assert time.monotonic() - t0 < 10
    assert isinstance(r, Failure)
    assert r.failure().code == "TIMEOUT"
    pid = int(pidfile.read_text())
    assert not Path(f"/proc/{pid}").exists()  # el proceso está muerto y recogido


async def test_error_latex_devuelve_log(tmp_path: Path) -> None:
    binario = _script(tmp_path, 'echo "! Undefined control sequence."\nexit 1\n')
    r = await TectonicCompiler(binario, tmp_path / "cache").compile("\\foo")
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
    r = await TectonicCompiler(binario, cache).compile("hola")
    assert isinstance(r, Success)
    assert r.unwrap().paginas == 2
    assert r.unwrap().pdf.startswith(b"%PDF")
    lineas = args.read_text().splitlines()
    assert "--untrusted" in lineas[0]
    assert "compile" in lineas[0]
    assert lineas[1] == str(cache)


async def test_exito_sin_pdf_es_error_latex(tmp_path: Path) -> None:
    binario = _script(tmp_path, "exit 0\n")
    r = await TectonicCompiler(binario, tmp_path / "cache").compile("x")
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"


async def test_pdf_corrupto_es_error_latex(tmp_path: Path) -> None:
    binario = _script(tmp_path, "echo basura > documento.pdf\n")
    r = await TectonicCompiler(binario, tmp_path / "cache").compile("x")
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
