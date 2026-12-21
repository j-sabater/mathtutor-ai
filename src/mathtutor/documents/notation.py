"""Lectura de la notación de las afirmaciones y restricciones (spec 03 §A3, §A4).

Lee conjuntos (``(a, b) \\cup [c, +\\infty)``, ``\\mathbb{R} \\setminus \\{1\\}``,
``\\emptyset``), puntos ``(a, b)``, ecuaciones ``x = a`` / ``y = mx + n`` y restricciones
(``0 < x \\le 20``). La convención completa está en el docstring de ``verification``.

Aquí solo se trocea el texto y se interpretan los números con el oráculo (que parsea en
el proceso aparte). Nada de lo que viene del LLM se compara, expande, ordena ni consulta
en este proceso (R12): los números son ``Expresion`` (datos planos calculados en el
proceso de trabajo) y los conjuntos se devuelven como ``Conjunto``, una descripción de
datos planos que ``sympy_ops.construir_conjunto`` convierte en un ``Set`` en el proceso
de trabajo, bajo el timeout. Así una expresión adversaria no puede bloquear el bucle de
eventos.
"""

from __future__ import annotations

import re
from typing import Any

from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
from mathtutor.agent.tools.sympy_ops import Expresion
from mathtutor.documents.oracle import Oraculo

#: Descripción de un conjunto en datos planos (``str``, ``bool`` y tuplas), por ejemplo
#: ``("intervalo", "Integer(0)", "oo", True, True)``; ver ``sympy_ops.construir_conjunto``.
Conjunto = tuple[Any, ...]

_DELIMITADORES = re.compile(r"\\(?:left|right|[bB]igg?[lr]?)\s*(?=[()\[\]|]|\\\{|\\\})")
_ESPACIADOS = re.compile(r"\\(?:[,;:! ]|quad|qquad)")
_VACIO = re.compile(r"^(?:\\emptyset|\\varnothing|\\\{\s*\\\})$")
_REALES = r"\\mathbb\s*\{?\s*R\s*\}?"
_SOLO_REALES = re.compile(rf"^{_REALES}$")
_REALES_MENOS = re.compile(rf"^{_REALES}\s*(?:\\setminus|\\backslash|-)\s*(\\\{{.*\\\}})$")
_RELACION = re.compile(r"(\\(?:leqslant|geqslant|leq|geq|le|ge|lt|gt)(?![A-Za-z])|<|>)")
_MENOR = {"<": "<", r"\lt": "<", r"\le": "<=", r"\leq": "<=", r"\leqslant": "<="}
_MAYOR = {">": ">", r"\gt": ">", r"\ge": ">=", r"\geq": ">=", r"\geqslant": ">="}

_MAS_INFINITO = "oo"  # ``srepr(oo)``
_MENOS_INFINITO = "-oo"  # ``srepr(-oo)``


def limpiar(latex: str) -> str:
    """Quita ``\\left``/``\\right`` y espaciados, y colapsa espacios."""
    s = _ESPACIADOS.sub(" ", _DELIMITADORES.sub("", latex))
    return " ".join(s.split())


def es_vacio(latex: str) -> bool:
    """``\\emptyset``, ``\\varnothing`` o ``\\{\\}``."""
    return bool(_VACIO.match(limpiar(latex)))


def partir(s: str, sep: str = ",") -> list[str]:
    """Parte ``s`` por ``sep`` fuera de paréntesis, corchetes y llaves."""
    partes: list[str] = []
    nivel, actual = 0, ""
    for ch in s:
        if ch in "([{":
            nivel += 1
        elif ch in ")]}":
            nivel -= 1
        if ch == sep and nivel == 0:
            partes.append(actual.strip())
            actual = ""
        else:
            actual += ch
    partes.append(actual.strip())
    return partes


def igualdad(latex: str) -> tuple[str, str] | None:
    """``A = B`` → ``(A, B)``; ``None`` si no hay exactamente un ``=``."""
    partes = latex.split("=")
    if len(partes) != 2 or not partes[0].strip() or not partes[1].strip():
        return None
    return partes[0].strip(), partes[1].strip()


async def leer_numero(o: Oraculo, latex: str, *, infinito: bool = False) -> Result[Expresion, str]:
    """Número real (``±\\infty`` solo si ``infinito``)."""
    s = latex.strip().removeprefix("+").strip()
    if not s or "=" in s:
        return Failure(f"no es un número: {latex!r}")
    r = await o.parse(s)
    if isinstance(r, Failure):
        return r
    v = r.unwrap()
    if v.infinito and infinito:
        return Success(v)
    if not v.numero_finito:
        return Failure(f"no es un número real: {latex!r}")
    return Success(v)


async def _finito(o: Oraculo, latex: str) -> Result[Conjunto, str]:
    """``\\{a, b\\}`` → ``("finito", (a, b))``."""
    valores = []
    for parte in partir(latex[2:-2]):
        n = await leer_numero(o, parte)
        if isinstance(n, Failure):
            return Failure(n.failure())
        valores.append(n.unwrap().srepr)
    return Success(("finito", tuple(valores)))


async def _intervalo(o: Oraculo, latex: str) -> Result[Conjunto, str]:
    """``(a, b)``, ``[a, b]``, ``[a, b)``, ``(a, b]``; el orden lo comprueba el proceso aparte."""
    if len(latex) < 2 or latex[0] not in "([" or latex[-1] not in ")]":
        return Failure(f"intervalo no reconocido: {latex!r}")
    partes = partir(latex[1:-1])
    if len(partes) != 2:
        return Failure(f"intervalo no reconocido: {latex!r}")
    extremos = []
    for parte in partes:
        n = await leer_numero(o, parte, infinito=True)
        if isinstance(n, Failure):
            return Failure(n.failure())
        extremos.append(n.unwrap().srepr)
    return Success(("intervalo", extremos[0], extremos[1], latex[0] == "(", latex[-1] == ")"))


async def leer_conjunto(o: Oraculo, latex: str) -> Result[Conjunto, str]:
    """Unión (``\\cup``) de intervalos y de ``\\{…\\}``; ``\\mathbb{R}``; ``\\emptyset``.

    ``\\mathbb{R} \\setminus \\{…\\}`` es ℝ sin esos puntos.
    """
    s = limpiar(latex)
    if _VACIO.match(s):
        return Success(("vacio",))
    piezas: list[Conjunto] = []
    for parte in (p.strip() for p in re.split(r"\\cup(?![A-Za-z])", s)):
        menos = _REALES_MENOS.match(parte)
        if _SOLO_REALES.match(parte):
            r: Result[Conjunto, str] = Success(("reales",))
        elif menos:
            fuera = await _finito(o, menos.group(1))
            r = fuera.map(lambda f: ("menos", ("reales",), f))
        elif parte.startswith("\\{") and parte.endswith("\\}"):
            r = await _finito(o, parte)
        else:
            r = await _intervalo(o, parte)
        if isinstance(r, Failure):
            return r
        piezas.append(r.unwrap())
    return Success(("union", tuple(piezas)))


async def leer_punto(o: Oraculo, latex: str) -> Result[tuple[Expresion, Expresion], str]:
    """``(a, b)`` → ``(a, b)`` con ``a``, ``b`` reales finitos."""
    s = limpiar(latex)
    partes = partir(s[1:-1]) if s.startswith("(") and s.endswith(")") else []
    if len(partes) != 2:
        return Failure(f"se esperaba un punto (a, b): {latex!r}")
    coords = []
    for parte in partes:
        n = await leer_numero(o, parte)
        if isinstance(n, Failure):
            return Failure(n.failure())
        coords.append(n.unwrap())
    return Success((coords[0], coords[1]))


def _semirrecta(izq: str, op: str, der: str, var: str) -> Conjunto:
    """``izq op der`` con la variable a un lado → intervalo no acotado."""
    estricto = _MENOR.get(op, _MAYOR.get(op)) in ("<", ">")
    if izq == var:
        valor, menor = der, op in _MENOR
    else:
        valor, menor = izq, op in _MAYOR  # a > x  ⇔  x < a
    if menor:
        return ("intervalo", _MENOS_INFINITO, valor, True, estricto)
    return ("intervalo", valor, _MAS_INFINITO, estricto, True)


async def leer_restriccion(o: Oraculo, latex: str, var: str) -> Result[Conjunto, str]:
    """Intervalo (``[0, 20]``) o desigualdades (``x > 0``, ``0 < x \\le 20``)."""
    s = limpiar(latex)
    if s[:1] in ("(", "["):
        intervalo = await _intervalo(o, s)
        return intervalo.alt(lambda e: f"restricción no reconocida ({e})")
    trozos = [t.strip() for t in _RELACION.split(s)]
    if len(trozos) not in (3, 5):
        return Failure(f"restricción no reconocida: {latex!r} (usa un intervalo o x > a)")
    ops, terminos = trozos[1::2], trozos[0::2]
    posiciones = [i for i, t in enumerate(terminos) if t == var]
    if len(posiciones) != 1 or (len(terminos) == 3 and posiciones != [1]):
        return Failure(f"restricción no reconocida: {latex!r} (la variable es {var})")
    valores: list[str] = []
    for i, t in enumerate(terminos):
        if i == posiciones[0]:
            valores.append(var)
            continue
        n = await leer_numero(o, t)
        if isinstance(n, Failure):
            return Failure(f"restricción no reconocida: {n.failure()}")
        valores.append(n.unwrap().srepr)
    if len(ops) == 1:
        return Success(_semirrecta(valores[0], ops[0], valores[1], var))
    # Cadena ``a < x < b`` (o ``a > x > b``): un solo intervalo, cuyo orden comprueba
    # ``construir_conjunto``; ``10 < x < 5`` o ``0 < x > 5`` no son restricciones válidas.
    if (ops[0] in _MENOR) != (ops[1] in _MENOR):
        return Failure(
            f"restricción no reconocida: {latex!r} (desigualdades en sentidos distintos)"
        )
    estrictos = [_MENOR.get(op, _MAYOR.get(op)) in ("<", ">") for op in ops]
    if ops[0] in _MENOR:
        return Success(("intervalo", valores[0], valores[2], estrictos[0], estrictos[1]))
    return Success(("intervalo", valores[2], valores[0], estrictos[1], estrictos[0]))


async def leer_asintota(
    o: Oraculo, tipo: str, latex: str, var: str
) -> Result[tuple[str, ...], str]:
    """``x = a`` (vertical), ``y = b`` (horizontal), ``y = mx + n`` (oblicua, ``m ≠ 0``).

    Devuelve los ``srepr`` de ``(a,)``, ``(b,)`` o ``(m, n)``.
    """
    partes = igualdad(limpiar(latex))
    izquierda = var if tipo == "asintota_vertical" else "y"
    if partes is None or partes[0] != izquierda:
        return Failure(f"se esperaba '{izquierda} = …': {latex!r}")
    if tipo != "asintota_oblicua":
        n = await leer_numero(o, partes[1])
        return n.map(lambda v: (v.srepr,))
    r = await o.parse(partes[1])
    if isinstance(r, Failure):
        return Failure(r.failure())
    mn = await o.local("recta", sympy_ops.recta_oblicua, r.unwrap().srepr, var)
    if isinstance(mn, Failure):
        return Failure(f"la recta debe ser m{var} + n con m ≠ 0 ({mn.failure()})")
    return Success(tuple(mn.unwrap()))
