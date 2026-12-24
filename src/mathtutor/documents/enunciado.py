"""El enunciado impreso y lo que resuelve SymPy son el mismo problema (R42).

SymPy resuelve el planteamiento (curvas, intervalo) u objetivo que da el LLM, pero la alumna lee
el enunciado. Aquí se comprueba que coinciden; en caso de duda, el ejercicio se rechaza y se
pide otro. Solo se aplica a los tipos que resuelve SymPy (R41).
"""

from __future__ import annotations

import re
from typing import Final

from returns.result import Failure, Result, Success

from mathtutor.documents.models import EjercicioGenerado
from mathtutor.documents.oracle import Expresion, Oraculo

_FORMULA: Final = re.compile(r"\$([^$]+)\$")
_RECTA: Final = re.compile(r"x\s*=\s*([^=]+)")
#: ``y =`` o ``f(x) =`` delante de una curva.
PREFIJO_CURVA: Final = re.compile(r"^(?:y|[a-zA-Z]\s*\(\s*x\s*\))\s*=\s*")
_EJE: Final = r"\beje\s+(?:de\s+)?(?:las\s+|la\s+)?\$?\s*"
_EJE_X: Final = re.compile(_EJE + r"(?:O?X\b|abscisas?)", re.IGNORECASE)
_EJE_Y: Final = re.compile(_EJE + r"(?:O?Y\b|ord[ei]nadas?)", re.IGNORECASE)
_GIRO_EN_RECTA: Final = re.compile(r"alrededor\s+de\s+(?:la\s+)?recta", re.IGNORECASE)

#: Condiciones que cambian el recinto y que el planteamiento no puede expresar.
_CONDICION: Final = re.compile(
    r"cuadrante|semieje|ejes\s+(?:coordenados|de\s+coordenadas)|por\s+(?:encima|debajo)",
    re.IGNORECASE,
)

#: En un área, "sobre el eje" pide solo lo que queda por encima (en un giro es "alrededor").
_SOBRE_EL_EJE: Final = re.compile(r"sobre\s+el\s+eje", re.IGNORECASE)
#: Intervalo en prosa: "entre $a$ y $b$", "desde $a$ hasta $b$".
_ENTRE: Final = re.compile(r"\b(?:entre|desde)\s+\$([^$]+)\$\s+(?:y|hasta)\s+\$([^$]+)\$")
#: Intervalo como desigualdad: ``a \\le x \\le b``.
_DESIGUALDAD: Final = re.compile(r"(.+?)\s*(?:<|\\leq?\b)\s*x\s*(?:<|\\leq?\b)\s*(.+)")
_COMANDO: Final = re.compile(r"\\[a-zA-Z]+")


def partes_de_lista(texto: str) -> list[str] | None:
    """``[a, b, …]`` partido por sus comas exteriores; ``None`` si no es una lista de 2 o 3."""
    t = texto.strip()
    if not (t.startswith("[") and t.endswith("]")):
        return None
    partes, nivel = [""], 0
    for c in t[1:-1]:
        nivel += (c in "([{") - (c in ")]}")
        if nivel < 0:
            return None
        if c == "," and nivel == 0:
            partes.append("")
        else:
            partes[-1] += c
    partes = [p.strip() for p in partes]
    return partes if len(partes) in (2, 3) and all(partes) else None


def _formulas(ej: EjercicioGenerado) -> list[str]:
    return [f.strip() for f in _FORMULA.findall(ej.enunciado)]


def _es_numero(formula: str) -> bool:
    """Una constante (``0``, ``-1``, ``\\frac{\\pi}{2}``, ``e``): sin variables ni relaciones."""
    return not re.search(r"[a-df-zA-Z=<>,\[]", _COMANDO.sub("", formula))


def _extremos(ej: EjercicioGenerado) -> list[tuple[str, str]]:
    """Intervalos del enunciado: ``[a, b]``, ``a \\le x \\le b`` o "entre a y b"."""
    pares = [
        (p[0], p[1]) for f in _formulas(ej) if (p := partes_de_lista(f)) is not None and len(p) == 2
    ]
    pares += [(m.group(1), m.group(2)) for f in _formulas(ej) if (m := _DESIGUALDAD.fullmatch(f))]
    pares += [(a.strip(), b.strip()) for a, b in _ENTRE.findall(ej.enunciado)]
    return [(a, b) for a, b in pares if _es_numero(a) and _es_numero(b)]


def intervalo_del_enunciado(ej: EjercicioGenerado) -> Result[str | None, str]:
    """``[a, b]`` del enunciado, también en prosa o como rectas ``x = a`` y ``x = b``; ``None``
    si no hay."""
    formulas = _formulas(ej)
    intervalos = {f"[{a}, {b}]" for a, b in _extremos(ej)}
    rectas = list(dict.fromkeys(m.group(1).strip() for f in formulas if (m := _RECTA.fullmatch(f))))
    if rectas and not intervalos:
        if len(rectas) != 2:
            return Failure("el enunciado da un solo extremo del recinto (x = a): da los dos")
        intervalos = {f"[{rectas[0]}, {rectas[1]}]"}
    if not intervalos and any(map(_es_numero, formulas)):
        return Failure(
            "no se entiende el intervalo del enunciado: escribe el intervalo como $[a, b]$"
        )
    if len(intervalos) > 1:
        return Failure("el enunciado nombra varios intervalos")
    return Success(next(iter(intervalos), None))


def _ejes(ej: EjercicioGenerado) -> Result[None, str]:
    condicion = _CONDICION.search(ej.enunciado)
    if condicion is None and ej.tipo == "area_recinto":
        condicion = _SOBRE_EL_EJE.search(ej.enunciado)
    if condicion is not None:
        return Failure(
            f"el enunciado añade una condición que el planteamiento no recoge "
            f"(«{condicion.group()}»): describe el recinto solo con sus curvas y su intervalo"
        )
    if ej.tipo == "volumen_revolucion":
        if (
            _EJE_Y.search(ej.enunciado)
            or _GIRO_EN_RECTA.search(ej.enunciado)
            or not _EJE_X.search(ej.enunciado)
        ):
            return Failure("el enunciado debe pedir el giro alrededor del eje X, y solo de ese eje")
    elif _EJE_Y.search(ej.enunciado):
        return Failure("el enunciado no puede usar el eje Y: da el recinto con curvas y = f(x)")
    return Success(None)


async def _misma(o: Oraculo, a: str, b: str) -> Result[bool, str]:
    if "".join(a.split()) == "".join(b.split()):
        return Success(True)
    expresiones: list[Expresion] = []
    for latex in (a, b):
        r = await o.parse(latex)
        if isinstance(r, Failure):
            return Failure(r.failure())
        expresiones.append(r.unwrap())
    return await o.iguales(*expresiones)


async def comprobar_recinto(ej: EjercicioGenerado, o: Oraculo) -> Result[None, str]:
    """Las curvas del enunciado (``$y = …$``) son las del planteamiento, y el eje, el X."""
    ejes = _ejes(ej)
    if isinstance(ejes, Failure):
        return ejes
    curvas = ej.planteamiento_latex[:2]
    vistas: set[str] = set()
    for formula in _formulas(ej):
        prefijo = PREFIJO_CURVA.match(formula)
        if prefijo is None:
            continue
        for curva in curvas:
            r = await _misma(o, formula[prefijo.end() :], curva)
            if isinstance(r, Failure):
                return Failure(r.failure())
            if r.unwrap():
                vistas.add(curva)
                break
        else:
            return Failure(f"{formula} (enunciado) no es ninguna curva del planteamiento")
    for curva in curvas:
        if curva not in vistas and curva.strip() != "0":
            return Failure(f"la curva y = {curva} no está en el enunciado como $y = …$")
    return Success(None)


def _integral_en_prosa(ej: EjercicioGenerado) -> str | None:
    """``\\int_{a}^{b} f dx`` de "la integral de $f$ entre $a$ y $b$"; ``None`` si no se lee."""
    intervalo = intervalo_del_enunciado(ej)
    if isinstance(intervalo, Failure) or (texto := intervalo.unwrap()) is None:
        return None
    limites = partes_de_lista(texto)
    funciones = [
        PREFIJO_CURVA.sub("", f)
        for f in _formulas(ej)
        if not (
            _es_numero(f) or partes_de_lista(f) or _RECTA.fullmatch(f) or _DESIGUALDAD.fullmatch(f)
        )
    ]
    if len(funciones) > 1:
        funciones = [f for f in funciones if f != "x"]  # "para $x$ entre…"
    if limites is None or len(funciones) != 1:
        return None
    return rf"\int_{{{limites[0]}}}^{{{limites[1]}}} ({funciones[0]}) \, dx"


async def comprobar_integral(ej: EjercicioGenerado, o: Oraculo) -> Result[None, str]:
    """La integral del enunciado es la del objetivo (sin fórmulas, el PDF imprime el objetivo)."""
    formulas = _formulas(ej)
    if not formulas:
        return Success(None)
    objetivo = await o.parse(ej.objetivo_latex, raices_reales=False)
    if isinstance(objetivo, Failure):
        return Failure(objetivo.failure())
    esperada = objetivo.unwrap()
    integrales = [f for f in formulas if r"\int" in f]
    if not integrales:
        leida_en_prosa = _integral_en_prosa(ej)
        if leida_en_prosa is None:
            return Failure(r"escribe en el enunciado la integral completa, $\int_{a}^{b} g(x)\,dx$")
        integrales = [leida_en_prosa]
    for formula in integrales:
        r = await o.parse(formula, raices_reales=False)
        if isinstance(r, Failure):
            return Failure(r.failure())
        leida = r.unwrap()
        if leida.srepr == esperada.srepr:
            continue
        if (
            leida.cuerpo is None
            or esperada.cuerpo is None
            or [x.srepr for x in leida.limites] != [x.srepr for x in esperada.limites]
        ):
            return Failure("la integral del enunciado no es la del objetivo")
        iguales = await o.iguales(leida.cuerpo, esperada.cuerpo)
        if isinstance(iguales, Failure):
            return Failure(iguales.failure())
        if not iguales.unwrap():
            return Failure("la integral del enunciado no es la del objetivo")
    return Success(None)
