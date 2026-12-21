"""Plantillas LaTeX y render seguro (Fase 4, Task 4)."""

from __future__ import annotations

from datetime import date

import pytest
from returns.result import Failure, Success

from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    ErrorTipico,
    PasoSolucion,
    SerieEjercicios,
)
from mathtutor.documents.render import (
    PLANTILLA_VERSION,
    escape_latex,
    fragmento_matematico_seguro,
    render_documento,
    texto_con_formulas,
)
from mathtutor.documents.verification import CheckResult, VerificacionEjercicio

FECHA = date(2026, 12, 21)


def _ej(**kw: object) -> EjercicioGenerado:
    base: dict[str, object] = {
        "tipo": "derivar_funcion",
        "dificultad": 3,
        "enunciado": "Deriva $f(x)=\\sin(x^{2})$.",
        "objetivo_latex": "\\frac{d}{dx}\\sin(x^{2})",
        "solucion_latex": "2x\\cos(x^{2})",
        "pasos": [PasoSolucion(latex="2x\\cos(x^{2})", explicacion="Regla de la cadena.")],
        "conceptos": ["regla_cadena"],
    }
    base.update(kw)
    return EjercicioGenerado.model_validate(base)


def _ver(ok: bool = True, paso: bool = True) -> VerificacionEjercicio:
    checks = [CheckResult(nombre="bien_planteado", ok=True), CheckResult(nombre="solucion", ok=ok)]
    if paso:
        checks.append(CheckResult(nombre="paso", ok=True, paso_indice=0))
    return VerificacionEjercicio(verificado=ok, checks=checks)


def _serie(**kw: object) -> SerieEjercicios:
    ejs = kw.pop("ejercicios", [_ej(), _ej(dificultad=4)])
    return SerieEjercicios.model_validate(
        {"titulo": "Regla de la cadena", "ejercicios": ejs, "por_que": "Practica la cadena.", **kw}
    )


def _tex(r: object, clave: str) -> str:
    assert isinstance(r, Success), r
    return r.unwrap()[clave]


def test_enunciados_sin_soluciones_ni_por_que_ni_dificultad() -> None:
    r = render_documento(_serie(), [_ver(), _ver()], FECHA)
    assert isinstance(r, Success)
    assert set(r.unwrap()) == {"enunciados", "soluciones"}
    t = r.unwrap()["enunciados"]
    assert "Deriva" in t
    assert "Practica la cadena" not in t
    assert "dificultad" not in t
    assert "2x\\cos" not in t
    assert "Regla de la cadena." not in t


def test_soluciones_con_por_que_y_dificultad() -> None:
    t = _tex(render_documento(_serie(), [_ver(), _ver()], FECHA), "soluciones")
    assert "Practica la cadena" in t
    assert "dificultad 3/5" in t
    assert "2x\\cos(x^{2})" in t


def test_prosa_marcada_no_verificada() -> None:
    t = _tex(render_documento(_serie(), [_ver(), _ver()], FECHA), "soluciones")
    assert t.count("texto explicativo no verificado") >= 3  # explicación x2 + por qué
    sin_check = _tex(render_documento(_serie(), [_ver(paso=False), _ver()], FECHA), "soluciones")
    assert "paso no verificado por SymPy" in sin_check
    assert "paso no verificado" not in t


def _apuntes() -> Apuntes:
    return Apuntes(
        titulo="Derivadas",
        idea_clave="Derivar es medir cambio.",
        procedimiento=[PasoSolucion(latex="(x^{2})'=2x", explicacion="Regla de la potencia.")],
        errores_tipicos=[
            ErrorTipico(
                patron_codigo="ET",
                descripcion="Olvidar la cadena.",
                ejemplo_error_latex="\\frac{d}{dx}\\sin(x^{2})=\\cos(x^{2})",
                correccion_latex="\\frac{d}{dx}\\sin(x^{2})=2x\\cos(x^{2})",
            )
        ],
        ejemplos_resueltos=[_ej(), _ej()],
        practica=[_ej(), _ej(), _ej()],
        por_que="Base.",
    )


def test_error_tipico_marcado_con_cruz() -> None:
    base = [_ver()] * 5
    ok = _tex(render_documento(_apuntes(), [*base, _ver()], FECHA), "unico")
    assert "\\checkmark" in ok
    assert "\\times" not in ok
    mal = _tex(render_documento(_apuntes(), [*base, _ver(ok=False)], FECHA), "unico")
    assert "\\times" in mal
    assert "no verificado por SymPy" in mal
    assert "\\checkmark" not in mal


def test_ejemplo_resuelto_unico() -> None:
    doc = EjemploResuelto(titulo="Ej", ejercicio=_ej(), por_que="Porque sí.")
    assert "\\begin{document}" in _tex(render_documento(doc, [_ver()], FECHA), "unico")


def test_a4_babel_icomma_en_preambulo() -> None:
    t = _tex(render_documento(_serie(), [_ver(), _ver()], FECHA), "enunciados")
    for esperado in (
        "a4paper",
        "12pt",
        "margin=2.5cm",
        "\\usepackage[spanish]{babel}",
        "\\usepackage{icomma}",
        "\\usepackage{amsmath}",
        "\\usepackage{amssymb}",
        "21/12/2026",
        "Regla de la cadena",
    ):
        assert esperado in t
    assert PLANTILLA_VERSION == "v1"


def test_ejercicio_no_verificado_falla() -> None:
    r = render_documento(_serie(), [_ver(), _ver(ok=False)], FECHA)
    assert isinstance(r, Failure)
    assert "ejercicios[1]" in r.failure()


def test_inyeccion_input_rechazada() -> None:
    mal = _ej(enunciado="Calcula $\\input{/etc/passwd}$.")
    r = render_documento(_serie(ejercicios=[mal]), [_ver()], FECHA)
    assert isinstance(r, Failure)
    assert "ejercicios[0].enunciado" in r.failure()
    assert "input" in r.failure()
    paso = _ej(pasos=[PasoSolucion(latex="\\write18{ls}", explicacion="")])
    r2 = render_documento(_serie(ejercicios=[paso]), [_ver()], FECHA)
    assert isinstance(r2, Failure)
    assert "pasos[0].latex" in r2.failure()
    # La prosa con \write18 se escapa: llega como texto, no como comando.
    prosa = _ej(enunciado="Escribe \\write18{ls} aquí.")
    t = _tex(render_documento(_serie(ejercicios=[prosa]), [_ver()], FECHA), "enunciados")
    assert "\\write" not in t.replace("\\textbackslash{}write", "")
    assert "\\textbackslash{}write18\\{ls\\}" in t


@pytest.mark.parametrize(
    "frag",
    [
        "\\include{a}",
        "\\openout1=a",
        "\\openin1=a",
        "\\catcode`\\x=1",
        "\\def\\a{b}",
        "\\csname x\\endcsname",
        "\\newcommand{\\a}{b}",
        "\\usepackage{x}",
        "\\immediate\\write18{x}",
        "\\makeatletter x",
        "x^{2}\\foo@bar",
        "x^^41",
        "{x",
        "x}",
        "a$b",
        "x % c",
    ],
)
def test_fragmentos_peligrosos_rechazados(frag: str) -> None:
    assert isinstance(fragmento_matematico_seguro(frag), Failure)


def test_comando_se_compara_por_token() -> None:
    assert fragmento_matematico_seguro("\\frac{1}{2}") == Success("\\frac{1}{2}")
    assert isinstance(fragmento_matematico_seguro("\\def"), Failure)


def test_dolar_sin_pareja_es_error() -> None:
    assert isinstance(texto_con_formulas("precio $5"), Failure)
    assert texto_con_formulas("sea $x^{2}$ y 5%") == Success("sea $x^{2}$ y 5\\%")


def test_caracteres_especiales_escapados() -> None:
    assert escape_latex("% & # _ { } ~ ^ \\ $") == (
        "\\% \\& \\# \\_ \\{ \\} \\textasciitilde{} \\textasciicircum{} \\textbackslash{} \\$"
    )
