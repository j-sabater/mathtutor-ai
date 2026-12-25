"""Plantillas LaTeX y render seguro (Fase 4, Task 4)."""

from __future__ import annotations

from datetime import date

import pytest
from returns.result import Failure, Success

from mathtutor.documents.models import (
    Afirmacion,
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
    assert "Incorrecto \\ensuremath{\\times}" in ok
    assert "Correcto \\ensuremath{\\checkmark}" in ok
    # Un error típico que SymPy no confirma no entra en el PDF (RN-10).
    mal = render_documento(_apuntes(), [*base, _ver(ok=False)], FECHA)
    assert isinstance(mal, Failure)
    assert "errores_tipicos[0]" in mal.failure()


def test_apuntes_practica_con_soluciones_al_final() -> None:
    t = _tex(render_documento(_apuntes(), [_ver()] * 6, FECHA), "unico")
    assert "Soluciones de los ejercicios de práctica" in t
    assert t.index("Para practicar") < t.index("Soluciones de los ejercicios de práctica")
    assert t.count("2x\\cos") >= 5  # 2 ejemplos + 3 prácticas con solución


def test_afirmaciones_en_soluciones() -> None:
    ej = _ej(
        tipo="estudio_funcion",
        afirmaciones=[Afirmacion(tipo="asintota_vertical", latex="x=2")],
    )
    t = _tex(render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA), "soluciones")
    assert "Asíntota vertical" in t
    assert "$x=2$" in t
    assert "Asíntota vertical" not in _tex(
        render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA), "enunciados"
    )


def test_notacion_espanola() -> None:
    ej = _ej(solucion_latex="2.5\\sin x", pasos=[PasoSolucion(latex="\\arctan(x)+\\tan x")])
    t = _tex(render_documento(_serie(ejercicios=[ej]), [_ver(paso=False)], FECHA), "soluciones")
    assert "2{,}5\\operatorname{sen} x" in t
    assert "\\operatorname{arctg}(x)+\\operatorname{tg} x" in t
    assert "\\sin" not in t.replace("\\operatorname{sen}", "")
    ej2 = _ej(solucion_latex="(-\\infty, 3) \\cup \\{1, 5\\}")
    assert "(-\\infty, 3) \\cup \\{1, 5\\}" in _tex(
        render_documento(_serie(ejercicios=[ej2]), [_ver()], FECHA), "soluciones"
    )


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


@pytest.mark.parametrize(
    "frag",
    [
        "\\begin{input}{/etc/passwd}",
        "\\UseName{input}{/etc/passwd}",
        "\\InputIfFileExists{/etc/passwd}{}{}",
        "\\scantokens\\expandafter{\\string\\inpu t{/etc/passwd}}",
        "\\ExplSyntaxOn \\use:c{input}{/etc/passwd}",
        "\\loop\\iftrue\\repeat",
        "\\romannumeral 999999999",
        "\\end{document}",
        "\\begin{verbatim}",
        "\\futurelet\\frac\\relax x",
        "\\chardef\\frac=1",
        "\\global\\mathcode`x=1",
        "\\lccode`x=92",
        "\\newenvironment{a}{b}{c}",
        "\\providecommand{\\a}{b}",
        '\\XeTeXpdffile "/etc/x.pdf"',
        "\\output{}",
        "\\endinput",
        "\\href{run:calc}{x}",
        "\\expandafter x",
        "\\jobname",
        "\\operatorname{input}",
        "\\text{\\input{a}}",
        "\\begin{pmatrix} 1",
        "\\begin{pmatrix} 1 \\end{cases}",
        "a & b",
        "\uff3cinput{a}",
        "\u2216input{a}",
        "a~b",
        "x\\\\% fin",
        "x\\% fin",
        "x" * 2001,
        "{" * 51 + "}" * 51,
        "x \\ y\\",
    ],
)
def test_bypasses_rechazados(frag: str) -> None:
    assert isinstance(fragmento_matematico_seguro(frag), Failure)
    assert isinstance(texto_con_formulas(f"a ${frag}$ b"), Failure)


def test_entornos_y_funciones_admitidos() -> None:
    ok = "\\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}"
    assert isinstance(fragmento_matematico_seguro(ok), Success)
    assert isinstance(fragmento_matematico_seguro("\\text{si } x>0"), Success)
    assert isinstance(fragmento_matematico_seguro("\\left( \\frac{a}{b} \\right)"), Success)
    assert isinstance(fragmento_matematico_seguro("{" * 50 + "}" * 50), Success)


def test_caracteres_prosa_de_babel() -> None:
    assert escape_latex('a "b" <c>') == (
        "a \\textquotedbl{}b\\textquotedbl{} \\textless{}c\\textgreater{}"
    )


def test_fragmento_peligroso_en_cada_campo_se_rechaza() -> None:
    mal = "\\begin{input}{/etc/passwd}"
    for campo in ("objetivo_latex", "solucion_latex"):
        r = render_documento(_serie(ejercicios=[_ej(**{campo: mal})]), [_ver()], FECHA)
        assert isinstance(r, Failure)
        assert campo in r.failure()
    r = render_documento(_serie(ejercicios=[_ej(planteamiento_latex=[mal])]), [_ver()], FECHA)
    assert isinstance(r, Failure)
    assert "planteamiento_latex[0]" in r.failure()
    r = render_documento(_serie(titulo=f"T ${mal}$"), [_ver(), _ver()], FECHA)
    assert isinstance(r, Failure)
    assert "titulo" in r.failure()


@pytest.mark.parametrize(
    "texto",
    [
        "a\x0b\x0b5cinput{/etc/passwd} b",
        "a\x0cb",
        "a\x00b",
        "a\x01b",
        "a\x7fb",
        "a\u2028b",
        "a\u2029b",
        "a\u200bb",
    ],
)
def test_caracteres_de_control_rechazados(texto: str) -> None:
    assert isinstance(texto_con_formulas(texto), Failure)
    assert isinstance(texto_con_formulas(f"a ${texto}$"), Failure)
    assert isinstance(fragmento_matematico_seguro(texto), Failure)
    assert texto_con_formulas("a\nb\tc") == Success("a\nb\tc")


@pytest.mark.parametrize(
    "frag",
    [
        "\\lvert x \\rvert",
        "\\lVert x \\rVert",
        "x\\geqslant 0",
        "x\\leqslant 0",
        "\\searrow",
        "\\nearrow",
        "\\nexists",
        "\\longrightarrow",
        "\\Longrightarrow",
        "\\Longleftrightarrow",
        "\\boxed{x}",
        "\\colon",
        "\\stackrel{L'H}{=}",
        "\\overset{L'H}{=}",
        "\\underset{x}{=}",
        "\\operatorname{Dom} f",
        "\\operatorname{Im} f",
        "\\operatorname{Rec} f",
        "\\operatorname{sgn} x",
        "\\begin{array}{c|l} 1 \\\\ \\hline 2 & 3 \\end{array}",
        "1\\\\[1.5em] 2",
        "\\left.\\frac{x}{2}\\right|_0^1",
        "\\left\\{ x \\right\\}",
        "\\left\\lvert x \\right\\rvert",
    ],
)
def test_notacion_evau_admitida(frag: str) -> None:
    assert isinstance(fragmento_matematico_seguro(frag), Success), frag


@pytest.mark.parametrize(
    "frag",
    [
        "x²",
        "é",
        "½",
        "\\fracé{1}{2}",
        "\\left\\begin{pmatrix}1\\end{pmatrix}\\right.",
        "\\begin{array}{p{2.5cm}}1\\end{array}",
        "\\begin{array}{*{99}{c}}1\\end{array}",
        "\\begin{array}{@{\\input}c}1\\end{array}",
        "\\begin{array}{>{x}c}1\\end{array}",
        "\\begin{array}1\\end{array}",
        "1\\\\[99cm]2",
        "1\\\\[\\dimexpr 1pt]2",
        "\\left x",
    ],
)
def test_mas_rechazos(frag: str) -> None:
    assert isinstance(fragmento_matematico_seguro(frag), Failure), frag


def test_decimal_solo_en_contenido() -> None:
    r = fragmento_matematico_seguro("1\\\\[1.5em] 2.5 \\text{3.14}")
    assert r == Success("1\\\\[1.5em] 2{,}5 \\text{3{,}14}")


def test_etiquetas_con_acentos() -> None:
    ej = _ej(
        afirmaciones=[
            Afirmacion(tipo="asintota_vertical", latex="x=2"),
            Afirmacion(tipo="maximo", latex="x=1"),
        ]
    )
    t = _tex(render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA), "soluciones")
    assert "Asíntota vertical" in t
    assert "Máximo" in t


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


# ── R28a: objetivo en el PDF de enunciados ─────────────────────────────


def test_enunciados_omiten_objetivo_si_el_enunciado_tiene_formula() -> None:
    # _ej(): el enunciado ya lleva $f(x)=\sin(x^{2})$; el objetivo sería un duplicado.
    r = render_documento(_serie(), [_ver(), _ver()], FECHA)
    enunciados = _tex(r, "enunciados")
    assert "\\frac{d}{dx}" not in enunciados
    # El PDF de soluciones no cambia: sigue mostrando el objetivo.
    assert "\\frac{d}{dx}" in _tex(r, "soluciones")


def test_enunciados_muestran_objetivo_si_el_enunciado_no_tiene_formula() -> None:
    ej = _ej(enunciado="Calcula la derivada de la función siguiente.")
    t = _tex(render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA), "enunciados")
    assert "\\[ \\frac{d}{dx}" in t


# ── R32: el procedimiento de los apuntes no está verificado ────────────


def test_procedimiento_marcado_no_verificado_aunque_no_tenga_explicacion() -> None:
    apuntes = _apuntes().model_copy(
        update={"procedimiento": [PasoSolucion(latex="(x^{2})'=2x", explicacion="")]}
    )
    t = _tex(render_documento(apuntes, [_ver()] * 6, FECHA), "unico")
    seccion = t.split("\\section*{Procedimiento}", 1)[1].split("\\section*", 1)[0]
    assert "no verificad" in seccion
    assert "SymPy" in seccion
    assert "(x^{2})'=2x" in seccion


# ── R35: la solución dice de qué es (no repite el enunciado sin resolver) ──


def _soluciones(ej: EjercicioGenerado) -> str:
    return _tex(render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA), "soluciones")


def test_solucion_de_derivada_con_notacion_prima() -> None:
    ej = _ej(enunciado="Deriva $f(x)=x^{2}+x$.", objetivo_latex="x^{2}+x", solucion_latex="2x+1")
    t = _soluciones(ej)
    assert "\\textbf{Solución:} \\[ \\left( x^{2}+x \\right)' = 2x+1 \\]" in t


def test_solucion_de_derivada_con_objetivo_ya_en_forma_derivada() -> None:
    t = _soluciones(_ej())
    assert "\\[ \\frac{d}{dx}\\operatorname{sen}(x^{2}) = 2x\\cos(x^{2}) \\]" in t


@pytest.mark.parametrize(
    ("tipo", "objetivo", "solucion"),
    [
        ("integral_definida", "\\int_{0}^{1} x\\,dx", "\\frac{1}{2}"),
        ("calcular_integral", "\\int x\\,dx", "\\frac{x^{2}}{2}"),
        ("calculo_limite", "\\lim_{x \\to 0} \\frac{x}{x}", "1"),
    ],
)
def test_solucion_igualada_al_objetivo(tipo: str, objetivo: str, solucion: str) -> None:
    ej = _ej(tipo=tipo, enunciado="Calcula $x$.", objetivo_latex=objetivo, solucion_latex=solucion)
    assert f"\\textbf{{Solución:}} \\[ {objetivo} = {solucion} \\]" in _soluciones(ej)


def test_soluciones_no_repiten_el_objetivo_si_el_enunciado_tiene_formula() -> None:
    ej = _ej(enunciado="Deriva $f(x)=x^{2}+x$.", objetivo_latex="x^{2}+x", solucion_latex="2x+1")
    t = _soluciones(ej)
    # Solo aparece en la línea de la solución, no como fórmula suelta tras el enunciado.
    assert "\\[ x^{2}+x \\]" not in t


# ── R36: área y volumen ────────────────────────────────────────────────


@pytest.mark.parametrize(("tipo", "letra"), [("area_recinto", "A"), ("volumen_revolucion", "V")])
def test_area_y_volumen_sin_planteamiento_suelto(tipo: str, letra: str) -> None:
    ej = _ej(
        tipo=tipo,
        enunciado="Calcula el área del recinto limitado por las curvas.",
        objetivo_latex=letra,
        planteamiento_latex=["x", "x^{2}", "[0, 1]"],
        solucion_latex="\\frac{1}{6}",
    )
    r = render_documento(_serie(ejercicios=[ej]), [_ver()], FECHA)
    enunciados, soluciones = _tex(r, "enunciados"), _tex(r, "soluciones")
    assert f"\\[ {letra} \\]" not in enunciados
    assert f"\\[ {letra} \\]" not in soluciones
    assert "\\[ x^{2} \\]" not in soluciones
    assert f"\\textbf{{Solución:}} \\[ {letra} = \\frac{{1}}{{6}} \\]" in soluciones
