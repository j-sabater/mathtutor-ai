"""Anti-copia: un ejercicio generado no puede ser una referencia retocada (spec 03 §A9).

Es copia si se cumple **cualquiera** de las reglas:

1. La expresión principal del generado es simbólicamente equivalente a la de la
   referencia. Para la referencia se usa ``enunciado_latex`` (en el seed es la expresión
   del ejercicio; ``expresion_principal_latex`` llega en la fase 6). Para el generado,
   ``objetivo_latex`` (en ``optimizacion``, ``planteamiento_latex[0]``). Dos límites (o
   integrales, o derivadas) solo se comparan si van al mismo punto (límites, variable).
2. Misma estructura salvo constantes: árbol canónico idéntico
   (``sympy_ops.estructura_canonica``): expandido, cada número y coeficiente, con su
   signo y también el ``1`` implícito, es un comodín; variables renombradas; sin
   lateralidad en los límites. ``x^2+3x`` es copia de ``x^2-5x``, ``2x^2+x`` y ``t^2+3t``.
3. Similitud de enunciado > 0.8 (``difflib.SequenceMatcher``) entre la **prosa** del
   ``enunciado`` generado y la del ``enunciado_texto`` de la referencia (decisión R9 del
   controlador sobre A9): se quitan las fórmulas ``$…$`` y toda palabra con un dígito, un
   operador, ``^`` o de una sola letra; minúsculas y espacios colapsados. Solo se aplica
   si a la prosa generada le quedan al menos ``MIN_PALABRAS_ENUNCIADO`` palabras: los
   enunciados de fórmula ("Calcula la integral indefinida de $5x^3-2x$") se parecen todos
   y de ellos se encargan las reglas 1 y 2.

Si la expresión de la referencia no se puede interpretar, se omiten las reglas 1 y 2 (la
2 también necesita el árbol de la referencia) y se aplica la 3. Si la del generado no se
puede interpretar, o SymPy no llega a decidir la regla 1 (timeout), no se puede descartar
la copia: el check falla.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

import sympy as sp
from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
from mathtutor.agent.tools.protocols import SymPyToolProtocol
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.documents.models import EjercicioGenerado
from mathtutor.documents.oracle import CheckResult, Oraculo, con_oraculo
from mathtutor.domain.entities import Ejercicio
from mathtutor.domain.value_objects import SymPyExpr

#: Por encima de esta similitud de enunciado, es copia (regla 3).
UMBRAL_ENUNCIADO = 0.8

#: Palabras de prosa que debe conservar el enunciado generado para aplicar la regla 3.
MIN_PALABRAS_ENUNCIADO = 8

_FORMULA = re.compile(r"\$[^$]*\$")
_OPERADORES = frozenset("+-*/=^_<>\\{}|()[]")
_BORDE = ".,;:¿?¡!()[]\"'«»"
_NO_LETRA = re.compile(r"[^\w]|[\d_]")


def normalizar_enunciado(texto: str) -> str:
    """Prosa del enunciado: sin ``$…$`` ni palabras-fórmula, en minúsculas.

    Se descarta toda palabra con un dígito, un operador (``+ - * / = ^ _ < > \\ { } |``,
    o paréntesis por dentro, como ``f(x)``) o con una sola letra (``x``, ``y``).
    """
    palabras = []
    for token in _FORMULA.sub(" ", texto.lower()).split():
        t = token.strip(_BORDE)
        if any(c.isdigit() or c in _OPERADORES for c in t):
            continue
        t = _NO_LETRA.sub("", t)
        if len(t) > 1:
            palabras.append(t)
    return " ".join(palabras)


def similitud_enunciado(a: str, b: str) -> float:
    """Ratio de ``SequenceMatcher`` entre los dos enunciados normalizados."""
    return SequenceMatcher(None, normalizar_enunciado(a), normalizar_enunciado(b)).ratio()


def _expresion_principal(generado: EjercicioGenerado) -> str | None:
    if generado.tipo == "optimizacion":
        return generado.planteamiento_latex[0] if generado.planteamiento_latex else None
    return generado.objetivo_latex


async def _equivalentes(o: Oraculo, a: SymPyExpr, b: SymPyExpr) -> Result[bool, str]:
    """Regla 1. Límites, integrales y derivadas: mismo "envoltorio" y cuerpo equivalente."""
    envoltorios = (sp.Limit, sp.Integral, sp.Derivative)
    if isinstance(a, envoltorios) or isinstance(b, envoltorios):
        if type(a) is not type(b) or sp.srepr(a.args[1:]) != sp.srepr(b.args[1:]):
            return Success(False)
        return await o.iguales(a.args[0], b.args[0])
    return await o.iguales(a, b)


async def comprobar_copia(
    o: Oraculo, generado: EjercicioGenerado, referencia: Ejercicio
) -> CheckResult:
    """Las 3 reglas de A9 con un oráculo ya preparado (lo usa ``verificar_ejercicio``)."""

    def copia(motivo: str) -> CheckResult:
        return CheckResult(
            nombre="anticopia", ok=False, detalle=f"copia de {referencia.id}: {motivo}"
        )

    latex_gen = _expresion_principal(generado)
    gen = await o.parse(latex_gen, raices_reales=False) if latex_gen else None
    if gen is None or isinstance(gen, Failure):
        motivo = gen.failure() if isinstance(gen, Failure) else "sin expresión principal"
        return copia(f"no se puede descartar ({motivo})")
    ref = await o.parse(referencia.enunciado_latex, raices_reales=False)

    if isinstance(ref, Success):
        iguales = await _equivalentes(o, gen.unwrap(), ref.unwrap())
        if isinstance(iguales, Failure):
            return copia(f"no se puede descartar la equivalencia ({iguales.failure()})")
        if iguales.unwrap():
            return copia("expresión simbólicamente equivalente")
        estructuras = []
        for expr in (gen.unwrap(), ref.unwrap()):
            e = await o.local("estructura", sympy_ops.estructura_canonica, sp.srepr(expr))
            if isinstance(e, Failure):
                return copia(f"no se puede descartar ({e.failure()})")
            estructuras.append(e.unwrap())
        if estructuras[0] == estructuras[1]:
            return copia("misma estructura, solo cambian las constantes")

    prosa = normalizar_enunciado(generado.enunciado)
    if len(prosa.split()) < MIN_PALABRAS_ENUNCIADO:
        return CheckResult(nombre="anticopia", ok=True)
    similitud = similitud_enunciado(generado.enunciado, referencia.enunciado_texto)
    if similitud > UMBRAL_ENUNCIADO:
        return copia(f"enunciado demasiado parecido (similitud {similitud:.2f})")
    return CheckResult(nombre="anticopia", ok=True)


async def es_copia(
    generado: EjercicioGenerado,
    referencia: Ejercicio,
    sympy: SymPyToolProtocol,
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> CheckResult:
    """Check ``anticopia`` de ``generado`` frente a ``referencia`` (``ok`` = no es copia).

    Nunca lanza: un error inesperado es un check fallido.
    """

    async def comprobar(o: Oraculo) -> list[CheckResult]:
        return [await comprobar_copia(o, generado, referencia)]

    (check,) = await con_oraculo(sympy, timeout_s, runner, comprobar, "anticopia")
    if check.nombre != "anticopia":  # error interno: ``con_oraculo`` da ``bien_planteado``
        return CheckResult(nombre="anticopia", ok=False, detalle=check.detalle)
    return check
