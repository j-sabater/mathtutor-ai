"""Plantillas LaTeX versionadas y render seguro de documentos (spec 03 §A5).

Todo texto que viene del LLM pasa por aquí antes de llegar al ``.tex``:

* la prosa se escapa (``escape_latex``): ``\\write18`` queda como texto inofensivo;
* cada fragmento matemático pasa por el tokenizador con lista blanca de ``latex_safe`` (sin
  ``latex2sympy``: los pasos ya los leyó el proceso de SymPy) y sale en notación española
  (spec 03 §A2); si no, se rechaza (no se escapa);
* las plantillas ``.j2`` solo reciben cadenas ya seguras.

Orden de ``verificaciones`` en ``render_documento`` (una por elemento, en este orden):
serie: sus ejercicios; ejemplo resuelto: el ejercicio; apuntes: ejemplos resueltos,
práctica y, al final, un ``VerificacionEjercicio`` por error típico (checks de
``verificar_error_tipico``).
"""

from __future__ import annotations

import unicodedata
from datetime import date
from typing import Any, Final

from jinja2 import Environment, PackageLoader, StrictUndefined
from returns.result import Failure, Result, Success

from mathtutor.documents.latex_safe import caracteres_invalidos, sanear_fragmento
from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    PasoSolucion,
    SerieEjercicios,
)
from mathtutor.documents.verification import VerificacionEjercicio

PLANTILLA_VERSION: Final = "v1"

_ENV: Final = Environment(
    loader=PackageLoader("mathtutor.documents", f"templates/{PLANTILLA_VERSION}"),
    block_start_string=r"\BLOCK{",
    block_end_string="}",
    variable_start_string=r"\VAR{",
    variable_end_string="}",
    comment_start_string=r"\#{",
    comment_end_string="}",
    line_statement_prefix=None,
    line_comment_prefix=None,
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)

_ETIQUETAS: Final = {
    "dominio": "Dominio",
    "corte_eje_x": "Corte con el eje X",
    "corte_eje_y": "Corte con el eje Y",
    "asintota_vertical": "Asíntota vertical",
    "asintota_horizontal": "Asíntota horizontal",
    "asintota_oblicua": "Asíntota oblicua",
    "crecimiento": "Crecimiento",
    "decrecimiento": "Decrecimiento",
    "maximo": "Máximo",
    "minimo": "Mínimo",
    "concavidad": "Concavidad",
    "convexidad": "Convexidad",
    "punto_inflexion": "Punto de inflexión",
}

_ESCAPES: Final = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "%": r"\%",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "$": r"\$",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    '"': r"\textquotedbl{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
}


def escape_latex(texto: str) -> str:
    """Escapa los caracteres especiales de LaTeX en prosa."""
    return "".join(_ESCAPES.get(c, c) for c in texto)


def fragmento_matematico_seguro(latex: str) -> Result[str, str]:
    """Valida un fragmento matemático con lista blanca (``latex_safe``); notación española.

    Sin ``latex2sympy``: es trabajo acotado de cadenas. Un fragmento inseguro se rechaza; nunca
    se escapa.
    """
    return sanear_fragmento(latex)


def texto_con_formulas(texto: str) -> Result[str, str]:
    """Escapa la prosa y valida cada fórmula ``$…$``.

    Un ``$`` sin pareja es un error, igual que los caracteres de control. Cada fórmula
    pasa por la lista blanca de ``latex_safe`` (sin ``latex2sympy``).
    """
    motivo = caracteres_invalidos(texto)
    if motivo is not None:
        return Failure(motivo)
    partes = unicodedata.normalize("NFC", texto).split("$")
    if len(partes) % 2 == 0:
        return Failure("'$' sin pareja en el texto")
    salida: list[str] = []
    for i, parte in enumerate(partes):
        if i % 2 == 0:
            salida.append(escape_latex(parte))
            continue
        frag = fragmento_matematico_seguro(parte)
        if isinstance(frag, Failure):
            return Failure(frag.failure())
        salida.append(f"${frag.unwrap()}$")
    return Success("".join(salida))


class _Saneador:
    """Sanea campos del modelo; recuerda el primer error con el nombre del campo."""

    def __init__(self) -> None:
        self.error: str | None = None

    def _anotar(self, campo: str, r: Result[str, str]) -> str:
        if isinstance(r, Failure):
            if self.error is None:
                self.error = f"{campo}: {r.failure()}"
            return ""
        return r.unwrap()

    def texto(self, campo: str, valor: str) -> str:
        return self._anotar(campo, texto_con_formulas(valor))

    def mate(self, campo: str, valor: str, *, opcional: bool = False) -> str:
        if opcional and not valor.strip():
            return ""
        return self._anotar(campo, fragmento_matematico_seguro(valor))

    def fallo(self, mensaje: str) -> None:
        if self.error is None:
            self.error = mensaje


def _paso_verificado(v: VerificacionEjercicio, indice: int) -> bool:
    return any(c.nombre == "paso" and c.paso_indice == indice and c.ok for c in v.checks)


def _ejercicio(
    s: _Saneador, ej: EjercicioGenerado, v: VerificacionEjercicio, num: int, campo: str
) -> dict[str, Any]:
    if not v.verificado:
        s.fallo(f"{campo}: ejercicio no verificado por SymPy (RN-10)")
    pasos = [
        {
            "latex": s.mate(f"{campo}.pasos[{i}].latex", p.latex),
            "explicacion": s.texto(f"{campo}.pasos[{i}].explicacion", p.explicacion),
            "verificado": _paso_verificado(v, i),
        }
        for i, p in enumerate(ej.pasos)
    ]
    objetivo = s.mate(f"{campo}.objetivo_latex", ej.objetivo_latex, opcional=True)
    planteamiento = [
        s.mate(f"{campo}.planteamiento_latex[{i}]", p) for i, p in enumerate(ej.planteamiento_latex)
    ]
    # R36: en área y volumen el objetivo es solo la letra (A, V) y el planteamiento son las
    # curvas en bruto: no se muestran sueltos, el enunciado ya los dice.
    recinto = ej.tipo in _RECINTOS
    return {
        "num": num,
        "dificultad": ej.dificultad,
        "enunciado": s.texto(f"{campo}.enunciado", ej.enunciado),
        "objetivo": "" if recinto else objetivo,
        # R28a/R35: si el enunciado ya trae su fórmula ($…$), ningún PDF la repite suelta.
        "objetivo_en_enunciado": "$" in ej.enunciado,
        "planteamiento": [] if recinto else planteamiento,
        "pasos": pasos,
        "afirmaciones": [
            {
                "tipo": _ETIQUETAS[a.tipo],
                "latex": s.mate(f"{campo}.afirmaciones[{i}].latex", a.latex),
            }
            for i, a in enumerate(ej.afirmaciones)
        ],
        "solucion": s.mate(f"{campo}.solucion_latex", ej.solucion_latex, opcional=True),
        "solucion_de": _lado_izquierdo(ej.tipo, objetivo),
    }


_IGUALADOS_AL_OBJETIVO = frozenset({"calcular_integral", "integral_definida", "calculo_limite"})
_RECINTOS = frozenset({"area_recinto", "volumen_revolucion"})


def _lado_izquierdo(tipo: str, objetivo: str) -> str:
    """R35: lo que la solución resuelve, para escribir ``objetivo = solución`` en el PDF.

    En una derivada, ``(f)' = f'`` salvo que el objetivo ya venga como ``\\frac{d}{dx}…``;
    en integrales, límites, áreas (``A``) y volúmenes (``V``), el propio objetivo. Vacío si
    no hay objetivo o el tipo no se iguala (optimización y estudio dan puntos o afirmaciones).
    """
    if not objetivo:
        return ""
    if tipo == "derivar_funcion":
        return objetivo if objetivo.startswith("\\frac{d}{dx}") else f"\\left( {objetivo} \\right)'"
    return objetivo if tipo in _IGUALADOS_AL_OBJETIVO | _RECINTOS else ""


def _procedimiento(s: _Saneador, pasos: list[PasoSolucion]) -> list[dict[str, str]]:
    return [
        {
            "latex": s.mate(f"procedimiento[{i}].latex", p.latex, opcional=True),
            "explicacion": s.texto(f"procedimiento[{i}].explicacion", p.explicacion),
        }
        for i, p in enumerate(pasos)
    ]


def _contexto(
    s: _Saneador,
    doc: SerieEjercicios | Apuntes | EjemploResuelto,
    ver: list[VerificacionEjercicio],
) -> dict[str, Any]:
    if isinstance(doc, SerieEjercicios):
        return {
            "ejercicios": [
                _ejercicio(s, e, v, i + 1, f"ejercicios[{i}]")
                for i, (e, v) in enumerate(zip(doc.ejercicios, ver, strict=True))
            ],
            "por_que": s.texto("por_que", doc.por_que),
        }
    if isinstance(doc, EjemploResuelto):
        return {
            "ejercicio": _ejercicio(s, doc.ejercicio, ver[0], 1, "ejercicio"),
            "por_que": s.texto("por_que", doc.por_que),
        }
    n_ej = len(doc.ejemplos_resueltos)
    n_pr = len(doc.practica)
    errores = []
    for i, (e, v) in enumerate(zip(doc.errores_tipicos, ver[n_ej + n_pr :], strict=True)):
        if not v.verificado:
            s.fallo(f"errores_tipicos[{i}]: error típico no verificado por SymPy (RN-10)")
        errores.append(
            {
                "num": i + 1,
                "descripcion": s.texto(f"errores_tipicos[{i}].descripcion", e.descripcion),
                "ejemplo": s.mate(
                    f"errores_tipicos[{i}].ejemplo_error_latex", e.ejemplo_error_latex
                ),
                "correccion": s.mate(f"errores_tipicos[{i}].correccion_latex", e.correccion_latex),
            }
        )
    return {
        "idea_clave": s.texto("idea_clave", doc.idea_clave),
        "procedimiento": _procedimiento(s, doc.procedimiento),
        "errores_tipicos": errores,
        "ejemplos": [
            _ejercicio(s, e, ver[i], i + 1, f"ejemplos_resueltos[{i}]")
            for i, e in enumerate(doc.ejemplos_resueltos)
        ],
        "practica": [
            _ejercicio(s, e, ver[n_ej + i], i + 1, f"practica[{i}]")
            for i, e in enumerate(doc.practica)
        ],
        "por_que": s.texto("por_que", doc.por_que),
    }


def _esperadas(doc: SerieEjercicios | Apuntes | EjemploResuelto) -> int:
    if isinstance(doc, SerieEjercicios):
        return len(doc.ejercicios)
    if isinstance(doc, EjemploResuelto):
        return 1
    return len(doc.ejemplos_resueltos) + len(doc.practica) + len(doc.errores_tipicos)


def render_documento(
    doc: SerieEjercicios | Apuntes | EjemploResuelto,
    verificaciones: list[VerificacionEjercicio],
    fecha: date,
) -> Result[dict[str, str], str]:
    """Renderiza un documento a ``.tex``: ``{"enunciados", "soluciones"}`` o ``{"unico"}``.

    Args:
        doc: Documento propuesto por el LLM.
        verificaciones: Una por elemento, en el orden descrito en el módulo.
        fecha: Fecha de la cabecera.

    Returns:
        Los ``.tex``, o ``Failure`` con el campo que falló (fragmento inseguro, ejercicio
        no verificado o número de verificaciones incorrecto). Nunca lanza por contenido.
    """
    if len(verificaciones) != _esperadas(doc):
        return Failure(f"se esperaban {_esperadas(doc)} verificaciones y hay {len(verificaciones)}")
    s = _Saneador()
    ctx = _contexto(s, doc, verificaciones)
    ctx["titulo"] = s.texto("titulo", doc.titulo)
    ctx["fecha"] = fecha.strftime("%d/%m/%Y")
    if s.error is not None:
        return Failure(s.error)
    if isinstance(doc, SerieEjercicios):
        plantillas = {
            "enunciados": "serie_enunciados.tex.j2",
            "soluciones": "serie_soluciones.tex.j2",
        }
    elif isinstance(doc, Apuntes):
        plantillas = {"unico": "apuntes.tex.j2"}
    else:
        plantillas = {"unico": "ejemplo.tex.j2"}
    return Success({k: _ENV.get_template(n).render(**ctx) for k, n in plantillas.items()})
