"""Tectonic real (spec 04): se salta si el binario no está instalado."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest
from returns.result import Failure, Success

from mathtutor.documents.compiler import TectonicCompiler, preambulo_v1
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion, SerieEjercicios
from mathtutor.documents.render import render_documento
from mathtutor.documents.verification import CheckResult, VerificacionEjercicio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

if shutil.which("tectonic") is None:
    pytest.skip("Tectonic no instalado (ver AGENTS.md §5)", allow_module_level=True)


def _compilador(tmp_path: Path) -> TectonicCompiler:
    # Caché persistente de usuario: la primera compilación descarga paquetes (~90 s).
    return TectonicCompiler(None, Path.home() / ".cache" / "mathtutor-tectonic")


async def test_compila_documento_real(tmp_path: Path) -> None:
    ej = EjercicioGenerado.model_validate(
        {
            "tipo": "derivar_funcion",
            "dificultad": 3,
            "enunciado": "Deriva $f(x)=\\sin(x^{2})$ (¿qué sale?).",
            "objetivo_latex": "\\frac{d}{dx}\\sin(x^{2})",
            "solucion_latex": "2x\\cos(x^{2})",
            "pasos": [PasoSolucion(latex="2x\\cos(x^{2})", explicacion="Regla de la cadena.")],
            "conceptos": ["regla_cadena"],
        }
    )
    serie = SerieEjercicios(titulo="Regla de la cadena", ejercicios=[ej], por_que="Practica.")
    ver = VerificacionEjercicio(
        verificado=True,
        checks=[
            CheckResult(nombre="bien_planteado", ok=True),
            CheckResult(nombre="solucion", ok=True),
            CheckResult(nombre="paso", ok=True, paso_indice=0),
        ],
    )
    r = render_documento(serie, [ver], date(2026, 12, 21))
    assert isinstance(r, Success)
    for clave in ("enunciados", "soluciones"):
        pdf = await _compilador(tmp_path).compile(r.unwrap()[clave], timeout_s=240)
        assert isinstance(pdf, Success), pdf
        assert pdf.unwrap().paginas == 1
        assert pdf.unwrap().pdf.startswith(b"%PDF")


async def test_error_latex_real(tmp_path: Path) -> None:
    tex = preambulo_v1() + "\\begin{document}\\nonexistentcommand\\end{document}"
    r = await _compilador(tmp_path).compile(tex, timeout_s=120)
    assert isinstance(r, Failure)
    assert r.failure().code == "LATEX"
    assert "nonexistentcommand" in r.failure().log
