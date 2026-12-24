"""SymPy escribe la solución y los pasos de los ejercicios de integral definida (R41).

En ``integral_definida``, ``area_recinto`` y ``volumen_revolucion`` el LLM propone el enunciado
y el planteamiento; la solución y los pasos se calculan aquí (P1: el LLM no calcula) y pasan
después por la misma verificación que los demás ejercicios (spec 03 §A4). Se resuelve el recinto
o la integral del enunciado (R42, ``enunciado``). Los objetos SymPy
viven en el proceso de trabajo (R12): aquí solo llega el LaTeX.
"""

from __future__ import annotations

from typing import Final

from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
from mathtutor.agent.tools.protocols import SymPyToolProtocol
from mathtutor.agent.tools.sympy_ops import Resolucion
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.documents.enunciado import (
    PREFIJO_CURVA,
    comprobar_integral,
    comprobar_recinto,
    intervalo_del_enunciado,
    partes_de_lista,
)
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion
from mathtutor.documents.oracle import CheckResult, Oraculo, con_oraculo, mal_planteado
from mathtutor.documents.verification import bien_planteada_definida, leer_recinto

#: Tipos cuya solución escribe SymPy.
TIPOS_RESUELTOS: Final = frozenset({"integral_definida", "area_recinto", "volumen_revolucion"})


def separar_planteamiento(planteamiento: list[str]) -> list[str]:
    """``["[f, g]"]`` o ``["[f, g]", "[a, b]"]`` → ``[f, g]`` o ``[f, g, "[a, b]"]``.

    También quita comillas y ``$`` de los extremos, textos vacíos y el ``y =`` o ``f(x) =`` de
    delante. Son desvíos de formato habituales de los modelos, no cambian las curvas.
    """
    limpio = [PREFIJO_CURVA.sub("", p.strip(' "$')) for p in planteamiento]
    planteamiento = [p for p in limpio if p]
    if len(planteamiento) not in (1, 2):
        return planteamiento
    curvas = partes_de_lista(planteamiento[0])
    if curvas is None or (len(planteamiento) == 2 and len(curvas) != 2):
        return planteamiento
    return [*curvas, *planteamiento[1:]]


async def _resolver_definida(ej: EjercicioGenerado, o: Oraculo) -> Result[Resolucion, str]:
    planteada = await bien_planteada_definida(ej, o)
    if isinstance(planteada, Failure):
        return Failure(planteada.failure())
    igual = await comprobar_integral(ej, o)
    if isinstance(igual, Failure):
        return Failure(igual.failure())
    g, _valor = planteada.unwrap()
    assert g.limites is not None  # siempre los lleva una integral definida
    a, b = g.limites
    return await o.local(
        "resolver_definida", sympy_ops.resolver_definida, g.real.srepr, g.var, a.srepr, b.srepr
    )


async def _calcular_recinto(ej: EjercicioGenerado, o: Oraculo) -> Result[Resolucion, str]:
    volumen = ej.tipo == "volumen_revolucion"
    leido = await leer_recinto(ej, o, volumen)
    if isinstance(leido, Failure):
        return Failure(leido.failure())
    f, g, var, intervalo = leido.unwrap()
    return await o.local(
        "recinto", sympy_ops.resolver_recinto, f.srepr, g.srepr, var, intervalo, volumen
    )


async def _resolver_recinto(
    ej: EjercicioGenerado, o: Oraculo
) -> Result[tuple[EjercicioGenerado, Resolucion], str]:
    """Resuelve el recinto del enunciado (R42) y devuelve también su planteamiento."""
    curvas, propio = ej.planteamiento_latex[:2], ej.planteamiento_latex[2:]
    pedido = intervalo_del_enunciado(ej)
    if isinstance(pedido, Failure):
        return Failure(pedido.failure())
    intervalo = pedido.unwrap()
    ej = ej.model_copy(
        update={"planteamiento_latex": curvas + ([intervalo] if intervalo is not None else [])}
    )
    r = await _calcular_recinto(ej, o)
    if propio and intervalo is None:
        # El intervalo solo sobra si son los cortes de las curvas; si no, el enunciado no lo dice.
        otro = await _calcular_recinto(
            ej.model_copy(update={"planteamiento_latex": [*curvas, *propio]}), o
        )
        if isinstance(otro, Failure):
            return Failure(otro.failure())
        if isinstance(r, Failure) or r.unwrap()[0] != otro.unwrap()[0]:
            return Failure(f"el intervalo {propio[0]} no está en el enunciado")
    if isinstance(r, Failure):
        return Failure(r.failure())
    igual = await comprobar_recinto(ej, o)
    if isinstance(igual, Failure):
        return Failure(igual.failure())
    return Success((ej, r.unwrap()))


async def resolver_ejercicio(
    ej: EjercicioGenerado,
    sympy: SymPyToolProtocol,
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> Result[EjercicioGenerado, str]:
    """``ej`` con la solución y los pasos calculados por SymPy; los demás tipos, tal cual.

    Returns:
        ``Failure`` con el motivo si el ejercicio está mal planteado o SymPy no puede con él.
    """
    if ej.tipo not in TIPOS_RESUELTOS:
        return Success(ej)
    if ej.tipo != "integral_definida":
        ej = ej.model_copy(
            update={
                "objetivo_latex": "V" if ej.tipo == "volumen_revolucion" else "A",
                "planteamiento_latex": separar_planteamiento(ej.planteamiento_latex),
            }
        )
    resueltos: list[EjercicioGenerado] = []

    async def trabajo(o: Oraculo) -> list[CheckResult]:
        if ej.tipo == "integral_definida":
            r = (await _resolver_definida(ej, o)).map(lambda x: (ej, x))
        else:
            r = await _resolver_recinto(ej, o)
        if isinstance(r, Failure):
            return mal_planteado(r.failure())
        base, (solucion, pasos) = r.unwrap()
        resueltos.append(
            base.model_copy(
                update={
                    "solucion_latex": solucion,
                    "pasos": [PasoSolucion(latex=x, explicacion=e) for x, e in pasos],
                }
            )
        )
        return []

    fallos = await con_oraculo(sympy, timeout_s, runner, trabajo, ej.tipo)
    if fallos:
        return Failure(f"bien_planteado: {fallos[0].detalle}")
    return Success(resueltos[0])
