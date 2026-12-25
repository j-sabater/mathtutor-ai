"""Saneado de fragmentos matemáticos del LLM: tokenizador con lista blanca.

Lo que escribe el LLM nunca llega al ``.tex`` si no es matemática reconocida. Se recorre
el fragmento token a token (cadenas, sin SymPy ni ``latex2sympy``: trabajo acotado):

* solo se admiten las secuencias de control de ``_PALABRAS`` y ``_SIMBOLOS_PERMITIDOS``, más
  ``\\operatorname{<nombre admitido>}``, ``\\text{<prosa simple>}`` y
  ``\\begin``/``\\end`` de entornos matriciales admitidos y bien emparejados;
* ``%``, ``$``, ``#``, ``~``, ``@``, ``^^`` y los caracteres no alfanuméricos fuera de
  ASCII se rechazan (``\\\\``, ``\\%``… son un token cada uno, así que ``\\\\%`` no engaña);
* límites: ``MAX_CARACTERES`` por fragmento y ``MAX_ANIDAMIENTO`` de llaves.

La salida usa la notación española (spec 03 §A2): ``\\sin`` → ``\\operatorname{sen}``, etc.,
y el punto decimal entre dígitos pasa a ``{,}``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from returns.result import Failure, Result, Success

MAX_CARACTERES: Final = 2000
MAX_ANIDAMIENTO: Final = 50

_GRIEGAS: Final = (
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu "
    "xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega "
    "Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega"
)
_FUNCIONES: Final = (
    "cos cot tan sec csc arcsin arccos arctan sinh cosh tanh ln log exp lim sup inf max min "
    "det gcd deg dim ker arg sin"
)
_SIMBOLOS_TEX: Final = (
    "leq geq le ge neq ne approx equiv sim cong propto ll gg in notin ni subset supset "
    "subseteq supseteq cap cup setminus emptyset varnothing forall exists neg land lor lnot "
    "to rightarrow leftarrow Rightarrow Leftarrow Leftrightarrow leftrightarrow mapsto "
    "implies iff pm mp cdot cdots ldots dots vdots ddots times div infty partial nabla "
    "prime circ ast star bullet angle perp parallel mid lfloor rfloor lceil rceil langle "
    "rangle vert Vert lvert rvert lVert rVert geqslant leqslant searrow nearrow nexists "
    "longrightarrow Longrightarrow Longleftrightarrow colon hline"
)
_ESTRUCTURA: Final = (
    "sum prod int iint oint frac dfrac tfrac sqrt left right big Big bigg Bigg mathbb mathrm "
    "mathbf mathcal mathit overline underline hat bar vec tilde binom limits nolimits boxed "
    "stackrel overset underset "
    "displaystyle quad qquad"
)

_PALABRAS: Final = frozenset(" ".join((_GRIEGAS, _FUNCIONES, _SIMBOLOS_TEX, _ESTRUCTURA)).split())

#: ``\\<carácter>`` admitidos: espacios, llaves, ``\\|``, ``\\&``, ``\\_`` y salto ``\\\\``.
#: ``\\%`` y ``\\#`` se rechazan: ``%`` no tiene sitio en un fragmento.
_SIMBOLOS_PERMITIDOS: Final = frozenset(",;:! {}|&_\\")

_ENTORNOS: Final = frozenset(
    {"pmatrix", "bmatrix", "vmatrix", "Vmatrix", "matrix", "cases", "array", "aligned"}
)
_NOMBRES_OPERADOR: Final = frozenset(
    {
        "sen",
        "tg",
        "arcsen",
        "arccos",
        "arctg",
        "cotg",
        "cosec",
        "sec",
        "sgn",
        "mcd",
        "mcm",
        "rg",
        "Re",
        "Im",
        "Dom",
        "Rec",
        "sin",
        "tan",
        "cot",
        "csc",
        "arcsin",
        "arctan",
    }
)

#: Notación española (spec 03 §A2). Las claves son palabras de control sin la barra.
_ESPANOL: Final = {
    "sin": "sen",
    "tan": "tg",
    "cot": "cotg",
    "csc": "cosec",
    "arcsin": "arcsen",
    "arctan": "arctg",
    "arccos": "arccos",
}

_PALABRA: Final = re.compile(r"[A-Za-z]+")
_GRUPO_NOMBRE: Final = re.compile(r"\s*\{([A-Za-z]+)\}")
_GRUPO_TEXTO: Final = re.compile(r"\s*\{([^\\{}$%&#_^~@`]*)\}")
_COLUMNAS: Final = re.compile(r"\s*\{([lcr|]+)\}")
#: ``\\[<longitud>]``: número <= 10 y unidad simple. Cualquier otro ``\\[`` se rechaza.
_SALTO_OPCIONAL: Final = re.compile(r"\s*\[\s*(\d+(?:\.\d+)?)\s*(pt|em|ex|cm|mm|in)\s*\]")
_CON_DELIMITADOR: Final = frozenset({"left", "right", "big", "Big", "bigg", "Bigg"})
_DECIMAL: Final = re.compile(r"(?<=\d)\.(?=\d)")
_DELIM_LETRAS: Final = frozenset(
    "lvert rvert lVert rVert langle rangle lfloor rfloor lceil rceil vert Vert".split()
)
_TRAS_DELIMITADOR: Final = re.compile(r"\s*(?:[()\[\].|/<>]|\\[{}|]|\\([A-Za-z]+))")
_PUNTUACION: Final = frozenset("+-*/=<>()[]|.,;:!'?^_ ")


def _caracter_texto_valido(c: str) -> bool:
    return c.isalnum() or c in _PUNTUACION


def caracteres_invalidos(texto: str) -> str | None:
    """Motivo si hay caracteres de control o de formato (salvo ``\\n`` y ``\\t``) o separadores.

    ``^^K`` (U+000B) es de categoría 7 para TeX y escribe ``\\``: se rechazan todos.
    """
    for c in texto:
        if c in "\n\t":
            continue
        if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp"):
            return f"carácter de control no permitido: U+{ord(c):04X}"
    return None


def sanear_fragmento(latex: str) -> Result[str, str]:
    """Devuelve el fragmento con notación española o ``Failure`` con el motivo."""
    motivo = caracteres_invalidos(latex)
    if motivo is not None:
        return Failure(motivo)
    frag = " ".join(unicodedata.normalize("NFC", latex).split())
    if not frag:
        return Failure("fragmento vacío")
    if len(frag) > MAX_CARACTERES:
        return Failure(f"fragmento demasiado largo (más de {MAX_CARACTERES} caracteres)")
    if "^^" in frag:
        return Failure("secuencia '^^' no permitida")
    salida: list[str] = []
    llaves = 0
    entornos: list[str] = []
    i = 0
    n = len(frag)
    while i < n:
        c = frag[i]
        if c == "\\":
            if i + 1 >= n:
                return Failure("barra invertida al final")
            palabra = _PALABRA.match(frag, i + 1)
            if palabra is None:
                simbolo = frag[i + 1]
                if simbolo == "\\":
                    salto = _SALTO_OPCIONAL.match(frag, i + 2)
                    if salto is not None:
                        if float(salto.group(1)) > 10:
                            return Failure("salto de línea demasiado largo")
                        salida.append(frag[i : salto.end()])
                        i = salto.end()
                        continue
                    if frag[i + 2 :].lstrip().startswith("["):
                        return Failure("\\\\[ no permitido salvo con una longitud simple")
                if simbolo not in _SIMBOLOS_PERMITIDOS:
                    return Failure(f"secuencia no permitida: \\{simbolo}")
                salida.append(c + simbolo)
                i += 2
                continue
            nombre = palabra.group(0)
            i = palabra.end()
            if nombre in ("begin", "end"):
                grupo = _GRUPO_NOMBRE.match(frag, i)
                if grupo is None or grupo.group(1) not in _ENTORNOS:
                    return Failure(f"entorno no permitido tras \\{nombre}")
                entorno = grupo.group(1)
                if nombre == "begin":
                    entornos.append(entorno)
                elif not entornos or entornos.pop() != entorno:
                    return Failure(f"\\end{{{entorno}}} sin emparejar")
                salida.append(f"\\{nombre}{{{entorno}}}")
                i = grupo.end()
                if nombre == "begin" and entorno == "array":
                    cols = _COLUMNAS.match(frag, i)
                    if cols is None:
                        return Failure("\\begin{array} necesita columnas l, c, r y |")
                    salida.append(f"{{{cols.group(1)}}}")
                    i = cols.end()
            elif nombre == "operatorname":
                grupo = _GRUPO_NOMBRE.match(frag, i)
                if grupo is None or grupo.group(1) not in _NOMBRES_OPERADOR:
                    return Failure("\\operatorname con un nombre no permitido")
                nom = grupo.group(1)
                salida.append(f"\\operatorname{{{_ESPANOL.get(nom, nom)}}}")
                i = grupo.end()
            elif nombre == "text":
                grupo = _GRUPO_TEXTO.match(frag, i)
                if grupo is None or not all(_caracter_texto_valido(t) for t in grupo.group(1)):
                    return Failure("\\text solo admite texto simple")
                salida.append(f"\\text{{{_DECIMAL.sub('{,}', grupo.group(1))}}}")
                i = grupo.end()
            elif nombre in _ESPANOL:
                salida.append(f"\\operatorname{{{_ESPANOL[nombre]}}}")
            elif nombre in _PALABRAS:
                if nombre in _CON_DELIMITADOR:
                    delim = _TRAS_DELIMITADOR.match(frag, i)
                    if delim is None or (delim.group(1) and delim.group(1) not in _DELIM_LETRAS):
                        return Failure(f"\\{nombre} necesita un delimitador")
                salida.append(f"\\{nombre}")
            else:
                return Failure(f"comando no permitido: \\{nombre}")
            continue
        if c == "{":
            llaves += 1
            if llaves > MAX_ANIDAMIENTO:
                return Failure(f"llaves anidadas más de {MAX_ANIDAMIENTO} niveles")
        elif c == "}":
            llaves -= 1
            if llaves < 0:
                return Failure("llaves desequilibradas")
        elif c == "&":
            if not entornos:
                return Failure("'&' fuera de un entorno")
        elif c == "." and 0 < i < n - 1 and frag[i - 1].isdigit() and frag[i + 1].isdigit():
            salida.append("{,}")
            i += 1
            continue
        elif not (c.isascii() and (c.isalnum() or c in "+-*/=<>()[]|.,;:!'?^_ {}")):
            return Failure(f"carácter no permitido: {c!r}")
        salida.append(c)
        i += 1
    if llaves != 0:
        return Failure("llaves desequilibradas")
    if entornos:
        return Failure(f"\\begin{{{entornos[-1]}}} sin cerrar")
    return Success("".join(salida))
