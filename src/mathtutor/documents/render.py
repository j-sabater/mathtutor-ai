"""Plantillas LaTeX versionadas y render seguro de documentos (spec 03 §A5).

Todo texto que viene del LLM pasa por aquí antes de llegar al ``.tex``:

* la prosa se escapa (``escape_latex``): ``\\write18`` queda como texto inofensivo;
* cada fragmento matemático pasa RV-04 (``validate_latex_parseable``) y una lista de
  comandos prohibidos (``fragmento_matematico_seguro``); si no, se rechaza (no se escapa);
* las plantillas ``.j2`` solo reciben cadenas ya seguras.

Orden de ``verificaciones`` en ``render_documento`` (una por elemento, en este orden):
serie: sus ejercicios; ejemplo resuelto: el ejercicio; apuntes: ejemplos resueltos,
práctica y, al final, un ``VerificacionEjercicio`` por error típico (checks de
``verificar_error_tipico``).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Final

from jinja2 import Environment, PackageLoader, StrictUndefined
from returns.result import Failure, Result, Success

from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    PasoSolucion,
    SerieEjercicios,
)
from mathtutor.documents.verification import VerificacionEjercicio
from mathtutor.domain.rules import validate_latex_parseable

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
}

_PROHIBIDOS: Final = frozenset(
    {
        "input",
        "include",
        "write",
        "write18",
        "openout",
        "openin",
        "read",
        "catcode",
        "def",
        "edef",
        "gdef",
        "xdef",
        "let",
        "csname",
        "endcsname",
        "newcommand",
        "renewcommand",
        "usepackage",
        "immediate",
        "special",
        "directlua",
        "makeatletter",
    }
)

# Nombre de control: letras y '@' (``\foo@bar``), o un único carácter no letra.
_COMANDO: Final = re.compile(r"\\([A-Za-z@]+|.)", re.DOTALL)


def escape_latex(texto: str) -> str:
    """Escapa los caracteres especiales de LaTeX en prosa."""
    return "".join(_ESCAPES.get(c, c) for c in texto)


def _llaves_equilibradas(latex: str) -> bool:
    nivel = 0
    i = 0
    while i < len(latex):
        c = latex[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            nivel += 1
        elif c == "}":
            nivel -= 1
            if nivel < 0:
                return False
        i += 1
    return nivel == 0


def _fragmento(latex: str, *, rv04: bool) -> Result[str, str]:
    """Lista de comandos prohibidos y sintaxis; RV-04 (``latex2sympy``) si ``rv04``."""
    frag = latex.strip()
    if not frag:
        return Failure("fragmento vacío")
    if "^^" in frag:
        return Failure("secuencia '^^' no permitida")
    if "$" in frag:
        return Failure("'$' no permitido dentro de un fragmento")
    if re.search(r"(?<!\\)%", frag):
        return Failure("'%' sin escapar no permitido")
    for m in _COMANDO.finditer(frag):
        nombre = m.group(1)
        if nombre in _PROHIBIDOS or "@" in nombre:
            return Failure(f"comando prohibido: \\{nombre}")
    if not _llaves_equilibradas(frag):
        return Failure("llaves desequilibradas")
    if rv04 and isinstance(validate_latex_parseable(frag), Failure):
        return Failure(f"LaTeX no válido (RV-04): {frag}")
    return Success(frag)


def fragmento_matematico_seguro(latex: str) -> Result[str, str]:
    """Valida una expresión matemática: RV-04 más la lista de comandos prohibidos.

    Returns:
        El fragmento sin espacios de borde, o ``Failure`` con el motivo. Un fragmento
        inseguro se rechaza; nunca se escapa.
    """
    return _fragmento(latex, rv04=True)


def texto_con_formulas(texto: str) -> Result[str, str]:
    """Escapa la prosa y valida cada fórmula ``$…$``.

    Un ``$`` sin pareja es un error. Las fórmulas de la prosa (``x \\in \\mathbb{R}``,
    ``f(x)=…``) no son expresiones de ``latex2sympy``: aquí solo rigen la lista de comandos
    prohibidos y la sintaxis; RV-04 se aplica a los pasos y la solución, que SymPy lee.
    """
    partes = texto.split("$")
    if len(partes) % 2 == 0:
        return Failure("'$' sin pareja en el texto")
    salida: list[str] = []
    for i, parte in enumerate(partes):
        if i % 2 == 0:
            salida.append(escape_latex(parte))
            continue
        frag = _fragmento(parte, rv04=False)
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

    def mate(self, campo: str, valor: str, *, opcional: bool = False, rv04: bool = False) -> str:
        if opcional and not valor.strip():
            return ""
        return self._anotar(campo, _fragmento(valor, rv04=rv04))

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
            "latex": s.mate(f"{campo}.pasos[{i}].latex", p.latex, rv04=True),
            "explicacion": s.texto(f"{campo}.pasos[{i}].explicacion", p.explicacion),
            "verificado": _paso_verificado(v, i),
        }
        for i, p in enumerate(ej.pasos)
    ]
    return {
        "num": num,
        "dificultad": ej.dificultad,
        "enunciado": s.texto(f"{campo}.enunciado", ej.enunciado),
        "objetivo": s.mate(f"{campo}.objetivo_latex", ej.objetivo_latex, opcional=True),
        "planteamiento": [
            s.mate(f"{campo}.planteamiento_latex[{i}]", p)
            for i, p in enumerate(ej.planteamiento_latex)
        ],
        "pasos": pasos,
        "solucion": s.mate(f"{campo}.solucion_latex", ej.solucion_latex, opcional=True, rv04=True),
    }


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
        errores.append(
            {
                "num": i + 1,
                "descripcion": s.texto(f"errores_tipicos[{i}].descripcion", e.descripcion),
                "ejemplo": s.mate(
                    f"errores_tipicos[{i}].ejemplo_error_latex", e.ejemplo_error_latex
                ),
                "correccion": s.mate(f"errores_tipicos[{i}].correccion_latex", e.correccion_latex),
                "verificado": v.verificado,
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
