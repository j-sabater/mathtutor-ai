"""Verificación de ejercicios generados con SymPy como oráculo (spec 03 §A4, RN-10, P1).

El LLM propone; SymPy decide. Ante la duda se rechaza: un falso "verificado" pone un
resultado erróneo delante de la alumna, un falso rechazo solo cuesta un reintento.

Convención de LaTeX (los prompts de generación deben seguirla)
-------------------------------------------------------------
Todo campo verificable (``objetivo_latex``, ``solucion_latex`` y ``pasos[i].latex``) es una
única expresión que entiende ``latex2sympy2``: sin ``=`` encadenados, con funciones en
notación estándar (``\\sin``, ``\\tan``, ``\\ln``, ``e^{x}``…), una sola variable libre.
La solución es siempre un resultado cerrado: sin ``\\lim``, ``\\int`` ni ``\\frac{d}{dx}``
por resolver (los pasos sí pueden llevarlos).

* ``calculo_limite``: objetivo ``\\lim_{x \\to a} f(x)``. ``a`` puede ser un número,
  ``\\infty`` o ``-\\infty``. Laterales con ``a^{+}`` / ``a^{-}`` (``a^+`` también vale).
  Sin signo, el límite es **bilateral** (``latex2sympy2`` lo leería por la derecha: aquí
  se corrige). La solución es el valor (``4``, ``\\infty``, ``-\\infty``). Cada paso es o
  bien otro ``\\lim_{x \\to a} g(x)``, o bien una expresión ``g(x)`` (se toma su límite en
  el mismo punto) o bien un valor; su límite debe ser el del objetivo.
  Se exige indeterminación: si sustituir ``x = a`` ya da un número finito, el ejercicio
  no está bien planteado.
* ``derivar_funcion``: objetivo es la función ``f(x)`` a secas (``\\sin(x^2)``, sin
  ``f(x) =`` ni ``\\frac{d}{dx}``). Solución y pasos: expresiones equivalentes a ``f'(x)``.
* ``calcular_integral``: objetivo ``\\int g(x)\\,dx``. Solución: una primitiva, con
  ``+ C`` opcional. Cada paso: una expresión cuya derivada es ``g(x)`` (puede contener
  ``\\int`` sin resolver, p. ej. ``x e^{x} - \\int e^{x} dx`` en partes).
* ``integral_definida``: objetivo ``\\int_{a}^{b} g(x)\\,dx`` con ``a``, ``b`` números
  finitos. Solución: el valor exacto. Pasos: o una primitiva en ``x`` (se comprueba como en
  ``calcular_integral``; ``\\left[F(x)\\right]_a^b`` se lee como ``F(x)``) o un número
  (evaluación de Barrow), que debe valer lo mismo que la integral.

* ``optimizacion``: ``objetivo_latex`` es ``\\max`` o ``\\min``. ``planteamiento_latex[0]``
  es la función objetivo **ya en una variable** (``x(20-x)``, sin ``A(x) =``); el resto
  de elementos son restricciones de esa variable: un intervalo (``(0, 20)``, ``[0, 20]``,
  ``[0, 20)``) o desigualdades (``x > 0``, ``0 < x \\le 20``; ``<``, ``>``, ``\\le``,
  ``\\ge``, ``\\leq``, ``\\geq``). Sin restricciones, el dominio es ℝ. Sin planteamiento
  el ejercicio se descarta. Bien planteado: ``f`` continua en el dominio (un intervalo),
  derivable en su interior y con algún punto crítico (``f' = 0``) en él; el extremo
  absoluto se decide comparando ``f`` en los críticos y en los extremos cerrados, y con
  sus límites en los extremos abiertos (si se alcanza en varios puntos o no se alcanza,
  se descarta). Solución: el punto ``(x_0, f(x_0))``. Pasos: como en ``estudio_funcion``
  (pero un ``\\lim`` solo puede ser de ``f``).
* ``estudio_funcion``: ``objetivo_latex`` es ``f(x)`` a secas, como en
  ``derivar_funcion``. Bien planteado: dominio unión finita de intervalos, ``f'`` y
  ``f''`` continuas en todo el dominio y ceros de ``f``, ``f'``, ``f''`` finitos (las
  funciones trigonométricas, ``\\sqrt{x}`` en el borde o ``|x|`` se descartan) y límites
  en los bordes y en ``\\pm\\infty`` calculables. Hace falta al menos una afirmación. Las
  afirmaciones de un mismo tipo se **unen** y deben dar la respuesta **completa**:

  - ``dominio``, ``crecimiento``, ``decrecimiento``, ``convexidad`` (``f'' > 0``, ∪),
    ``concavidad`` (``f'' < 0``, ∩): conjuntos: intervalos ``(a, b)``, ``[a, b]``,
    ``[a, b)``, ``(-\\infty, 3)`` unidos con ``\\cup``; ``\\mathbb{R}``;
    ``\\mathbb{R} \\setminus \\{1, 2\\}``; ``\\emptyset``. Monotonía y curvatura admiten
    extremos cerrados en los ceros de ``f'``/``f''``.
  - ``corte_eje_x``, ``corte_eje_y``, ``maximo``, ``minimo``, ``punto_inflexion``: **un
    punto** ``(a, b)`` por afirmación, o ``\\emptyset`` si no hay. Máximos, mínimos e
    inflexiones son relativos e interiores (cambio de signo de ``f'`` o ``f''``).
  - ``asintota_vertical``: ``x = a``; ``asintota_horizontal``: ``y = b``;
    ``asintota_oblicua``: ``y = mx + n`` (``m ≠ 0``); una por afirmación, o
    ``\\emptyset``.

  ``solucion_latex`` puede ir vacía; si no, se comprueba como un paso. Cada paso es una
  expresión en ``x`` equivalente a ``f``, ``f'`` o ``f''``; o ``\\lim_{x \\to a} g(x)``
  con ``g ≡ f`` o ``g ≡ f/x``; o un número que sale en el estudio (ceros, críticos,
  ``f`` y ``f''`` en ellos, bordes del dominio, límites, ``m`` y ``n``).

Errores típicos (``verificar_error_tipico``): ``ejemplo_error_latex`` y
``correccion_latex`` son ``A = B`` con la misma ``A`` (``\\frac{d}{dx} \\sin(x^{2})``,
``\\lim…``, ``\\int…\\,dx`` o una expresión algebraica como ``(a+b)^{2}``). Lo correcto es
el valor de ``A`` según SymPy (en ``\\int`` indefinida, una primitiva; ``+ C`` opcional).

Semántica de Bachillerato: la variable es **real** (``\\ln|x|`` es primitiva de ``1/x``) y
las raíces de índice impar son reales (``\\sqrt[3]{-8} = -2``).

Las comprobaciones pesadas (puntos críticos, signos de ``f'``/``f''``, asíntotas) van al
proceso de trabajo (``sympy_ops``); aquí solo se lee la notación.

``CheckResult.paso_indice`` es el índice (desde 0) en ``EjercicioGenerado.pasos``.

Cada llamada a SymPy va envuelta en ``asyncio.wait_for(…, timeout_s)`` y ``Latex2SymPyTool``
la ejecuta en un proceso aparte que se mata si se pasa de tiempo: un timeout es un check
fallido con "timeout" en el detalle, nunca una excepción ni un turno colgado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import structlog
import sympy as sp
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success

from mathtutor.agent.tools import sympy_ops
from mathtutor.agent.tools.protocols import SymPyToolProtocol
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.documents.anticopy import comprobar_copia
from mathtutor.documents.models import EjercicioGenerado, ErrorTipico
from mathtutor.documents.notation import (
    Conjunto,
    es_vacio,
    igualdad,
    leer_asintota,
    leer_conjunto,
    leer_punto,
    leer_restriccion,
)
from mathtutor.documents.oracle import (
    SIN_EVALUAR,
    CheckResult,
    Direccion,
    NombreCheck,
    Oraculo,
    con_oraculo,
    es_numero_finito,
    mal_planteado,
    raices_impares_reales,
)
from mathtutor.domain.entities import Ejercicio
from mathtutor.domain.value_objects import SymPyExpr

__all__ = [
    "CheckResult",
    "VerificacionEjercicio",
    "es_numero_finito",
    "verificar_ejercicio",
    "verificar_error_tipico",
]

logger = structlog.get_logger(__name__)


class VerificacionEjercicio(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verificado: bool
    checks: list[CheckResult]


#: Funciones que delatan una primitiva no elemental (fuera de Bachillerato).
_NO_ELEMENTALES = frozenset(
    {
        "erf",
        "erfc",
        "erfi",
        "erf2",
        "Si",
        "Ci",
        "Shi",
        "Chi",
        "li",
        "Li",
        "Ei",
        "expint",
        "E1",
        "gamma",
        "uppergamma",
        "lowergamma",
        "loggamma",
        "polygamma",
        "fresnels",
        "fresnelc",
        "polylog",
        "lerchphi",
        "zeta",
        "hyper",
        "meijerg",
        "LambertW",
        "elliptic_e",
        "elliptic_f",
        "elliptic_k",
        "elliptic_pi",
        "besselj",
        "bessely",
    }
)

#: Funciones con puntos no derivables dentro de su dominio.
_NO_DERIVABLES = frozenset(
    {"Abs", "sign", "floor", "ceiling", "frac", "Piecewise", "Heaviside", "DiracDelta"}
    | {"Max", "Min"}
)


# ── Resultados de check ────────────────────────────────────────────────


def _check(
    nombre: NombreCheck, resultado: Result[None, str], paso_indice: int | None = None
) -> CheckResult:
    if isinstance(resultado, Failure):
        return CheckResult(
            nombre=nombre, ok=False, detalle=resultado.failure(), paso_indice=paso_indice
        )
    return CheckResult(nombre=nombre, ok=True, paso_indice=paso_indice)


# ── Utilidades simbólicas locales (baratas, sin cálculo pesado) ───────


def _funciones(expr: SymPyExpr) -> set[str]:
    nombres = {type(f).__name__ for f in expr.atoms(sp.Function)}
    if expr.has(sp.Piecewise):
        nombres.add("Piecewise")
    return nombres


def _valor_de_limite_valido(expr: SymPyExpr) -> bool:
    if expr in (sp.oo, -sp.oo):
        return True
    return es_numero_finito(expr)


def _log_abs_a_log(expr: SymPyExpr) -> SymPyExpr:
    """``\\ln|u|`` → ``\\ln u`` para derivar: ``(\\ln|u|)' = u'/u`` donde ``u ≠ 0``.

    Solo si el argumento es ``|u|`` entero (``|a|/|b|`` cuenta como ``|a/b|``); en
    ``\\ln(1 + |x|)`` el valor absoluto no se toca. Los saltos los vigila la continuidad.
    """

    def es_log_de_abs(t: SymPyExpr) -> bool:
        if not isinstance(t, sp.log):
            return False
        arg = t.args[0]
        return bool(arg.has(sp.Abs) and sp.Abs(_sin_abs(arg)) == arg)

    return expr.replace(es_log_de_abs, lambda t: sp.log(_sin_abs(t.args[0])))


def _sin_abs(expr: SymPyExpr) -> SymPyExpr:
    return expr.replace(sp.Abs, lambda v: v)


def _variables_permitidas(expr: SymPyExpr, permitidas: set[str]) -> Result[None, str]:
    extra = {s.name for s in expr.free_symbols} - permitidas
    if extra:
        return Failure(f"variables no esperadas: {', '.join(sorted(extra))}")
    return Success(None)


def _resultado_cerrado(expr: SymPyExpr) -> Result[None, str]:
    """La solución no puede ser el propio enunciado: nada de ``\\lim``/``\\int``/``d/dx``."""
    if expr.has(*SIN_EVALUAR):
        return Failure("la solución deja límites, derivadas o integrales sin resolver")
    return Success(None)


# ── Oráculo con timeout ────────────────────────────────────────────────


async def _comparar(o: Oraculo, a: SymPyExpr, b: SymPyExpr, que: str) -> Result[None, str]:
    r = await o.iguales(a, b)
    if isinstance(r, Failure):
        return Failure(r.failure())
    if not r.unwrap():
        return Failure(f"{que}: {sp.sstr(a)} no equivale a {sp.sstr(b)}")
    return Success(None)


# ── calculo_limite ─────────────────────────────────────────────────────


async def _paso_limite(
    o: Oraculo, latex: str, var: SymPyExpr, punto: SymPyExpr, d: Direccion, valor: SymPyExpr
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    paso = r.unwrap()
    permitido = _variables_permitidas(paso, {var.name})
    if isinstance(permitido, Failure):
        return permitido
    v = await (o.limit(paso, var, punto, d) if var in paso.free_symbols else o.simplify(paso))
    if isinstance(v, Failure):
        return Failure(v.failure())
    return await _comparar(o, v.unwrap(), valor, "el paso no tiene el mismo límite")


async def _solucion_limite(o: Oraculo, latex: str, valor: SymPyExpr) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    s = r.unwrap()
    cerrado = _resultado_cerrado(s)
    if isinstance(cerrado, Failure):
        return cerrado
    sin_vars = _variables_permitidas(s, set())
    if isinstance(sin_vars, Failure):
        return sin_vars
    return await _comparar(o, s, valor, "la solución no es el límite")


async def _verificar_limite(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return mal_planteado(r.failure())
    obj = r.unwrap()
    if not isinstance(obj, sp.Limit):
        return mal_planteado("el objetivo debe ser \\lim_{x \\to a} f(x)")
    f, var, punto, d = obj.args[0], obj.args[1], obj.args[2], str(obj.args[3])
    direccion: Direccion = "+" if d == "+" else "-" if d == "-" else "+-"
    if f.free_symbols != {var} or f.has(*SIN_EVALUAR):
        return mal_planteado(f"f(x) debe depender solo de {var} y no anidar límites/integrales")
    if punto.free_symbols or not (es_numero_finito(punto) or punto in (sp.oo, -sp.oo)):
        return mal_planteado(f"punto del límite no válido: {sp.sstr(punto)}")

    valor_r = await o.limit(f, var, punto, direccion)
    if isinstance(valor_r, Failure):
        return mal_planteado(f"el límite no se puede calcular: {valor_r.failure()}")
    valor = valor_r.unwrap()
    if not _valor_de_limite_valido(valor):
        return mal_planteado(f"el límite no existe (SymPy da {sp.sstr(valor)})")

    sustituido = f.xreplace({var: punto})
    if es_numero_finito(sustituido):
        return mal_planteado(
            f"sustitución directa da {sp.sstr(sustituido)}: no hay indeterminación que resolver"
        )

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await _solucion_limite(o, ej.solucion_latex, valor)))
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check("paso", await _paso_limite(o, paso.latex, var, punto, direccion, valor), i)
        )
    return checks


# ── derivar_funcion ────────────────────────────────────────────────────


async def _equivale_a(
    o: Oraculo,
    latex: str,
    objetivo: SymPyExpr,
    var: SymPyExpr,
    que: str,
    *,
    es_solucion: bool,
) -> Result[None, str]:
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    expr = r.unwrap()
    if es_solucion:
        cerrado = _resultado_cerrado(expr)
        if isinstance(cerrado, Failure):
            return cerrado
    permitido = _variables_permitidas(expr, {var.name})
    if isinstance(permitido, Failure):
        return permitido
    return await _comparar(o, expr, objetivo, que)


async def _verificar_derivada(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex)
    if isinstance(r, Failure):
        return mal_planteado(r.failure())
    f = r.unwrap()
    if f.has(*SIN_EVALUAR) or f.atoms(sp.core.function.AppliedUndef):
        return mal_planteado("el objetivo debe ser la función a derivar, sin d/dx ni f(x) =")
    if len(f.free_symbols) != 1:
        return mal_planteado("la función debe tener exactamente una variable")
    (var,) = f.free_symbols
    no_derivables = _funciones(f) & _NO_DERIVABLES
    if no_derivables:
        return mal_planteado(
            f"función con puntos no derivables: {', '.join(sorted(no_derivables))}"
        )
    d = await o.diff(f, var)
    if isinstance(d, Failure):
        return mal_planteado(d.failure())
    derivada = d.unwrap()
    if derivada.has(sp.Derivative):
        return mal_planteado("SymPy no puede derivar la función")

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(
        _check(
            "solucion",
            await _equivale_a(
                o, ej.solucion_latex, derivada, var, "la solución no es f'", es_solucion=True
            ),
        )
    )
    for i, paso in enumerate(ej.pasos):
        checks.append(
            _check(
                "paso",
                await _equivale_a(
                    o, paso.latex, derivada, var, "el paso no equivale a f'", es_solucion=False
                ),
                i,
            )
        )
    return checks


# ── calcular_integral / integral_definida ──────────────────────────────


@dataclass(frozen=True)
class _Integrando:
    """Integrando y su dominio, para comprobar primitivas candidatas (interno)."""

    real: SymPyExpr  # con raíces impares reales: el que se deriva y compara
    principal: SymPyExpr  # tal cual (``continuous_domain`` ya trata las raíces impares)
    var: SymPyExpr
    limites: tuple[SymPyExpr, SymPyExpr] | None = None  # None = toda la recta


async def _es_primitiva(o: Oraculo, crudo: SymPyExpr, g: _Integrando) -> Result[None, str]:
    """``d/dx F ≡ integrando`` (salvo constante ``C``) y ``F`` sin saltos.

    ``crudo`` es la candidata sin transformar raíces impares. Siempre se exige que sea
    continua donde lo es el integrando: ``x^2 + |x|/x``, ``-\\arctan(1/x)`` o
    ``x^2 + \\frac{x^2-1}{x-1} - x`` tienen la derivada correcta fuera de un punto, pero
    no son primitivas; ``\\ln|x|`` sí lo es de ``1/x``, que tampoco es continua en 0.
    """
    expr = raices_impares_reales(crudo)
    permitido = _variables_permitidas(expr, {g.var.name, "C"})
    if isinstance(permitido, Failure):
        return permitido
    limites = (sp.srepr(g.limites[0]), sp.srepr(g.limites[1])) if g.limites else (None, None)
    cubre = await o.local(
        "continuous_domain",
        sympy_ops.continuidad_cubre,
        sp.srepr(crudo),
        sp.srepr(g.principal),
        g.var.name,
        *limites,
    )
    if isinstance(cubre, Failure):
        return Failure(f"no se puede decidir si la primitiva es continua ({cubre.failure()})")
    if not cubre.unwrap():
        return Failure("la primitiva tiene saltos o huecos donde el integrando es continuo")
    d = await o.diff(_log_abs_a_log(expr), g.var)
    if isinstance(d, Failure):
        return Failure(d.failure())
    return await _comparar(o, d.unwrap(), g.real, "su derivada no es el integrando")


def _primitiva_elemental(primitiva: SymPyExpr) -> Result[None, str]:
    if primitiva.has(sp.Integral):
        return Failure("SymPy no encuentra primitiva")
    raras = _funciones(primitiva) & _NO_ELEMENTALES
    if raras:
        return Failure(f"primitiva no elemental ({', '.join(sorted(raras))})")
    return Success(None)


def _integral(obj: SymPyExpr, definida: bool) -> Result[tuple[SymPyExpr, SymPyExpr], str]:
    forma = "\\int_{a}^{b} g(x)\\,dx" if definida else "\\int g(x)\\,dx"
    if not isinstance(obj, sp.Integral) or len(obj.limits) != 1:
        return Failure(f"el objetivo debe ser {forma}")
    limite = obj.limits[0]
    if (len(limite) == 3) != definida:
        return Failure(f"el objetivo debe ser {forma}")
    g, var = obj.function, limite[0]
    if not g.free_symbols <= {var} or g.has(*SIN_EVALUAR):
        return Failure(f"el integrando debe depender solo de {var}")
    return Success((g, var))


async def _verificar_integral(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    r = await o.parse(ej.objetivo_latex, raices_reales=False)
    if isinstance(r, Failure):
        return mal_planteado(r.failure())
    partes = _integral(r.unwrap(), definida=False)
    if isinstance(partes, Failure):
        return mal_planteado(partes.failure())
    g_principal, var = partes.unwrap()
    g = _Integrando(real=raices_impares_reales(g_principal), principal=g_principal, var=var)
    primitiva = await o.integrate(g.real, var)
    if isinstance(primitiva, Failure):
        return mal_planteado(primitiva.failure())
    elemental = _primitiva_elemental(primitiva.unwrap())
    if isinstance(elemental, Failure):
        return mal_planteado(elemental.failure())

    async def primitiva_de(latex: str, *, es_solucion: bool) -> Result[None, str]:
        p = await o.parse(latex, raices_reales=False)
        if isinstance(p, Failure):
            return Failure(p.failure())
        crudo = p.unwrap()
        if es_solucion:
            cerrado = _resultado_cerrado(crudo)
            if isinstance(cerrado, Failure):
                return cerrado
        return await _es_primitiva(o, crudo, g)

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await primitiva_de(ej.solucion_latex, es_solucion=True)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await primitiva_de(paso.latex, es_solucion=False), i))
    return checks


async def _bien_planteada_definida(
    ej: EjercicioGenerado, o: Oraculo
) -> Result[tuple[_Integrando, SymPyExpr], str]:
    """Devuelve (integrando, valor exacto) si la integral está bien planteada."""
    # Sin transformar las raíces impares: ``continuous_domain`` ya las trata como reales
    # y no sabe con ``sign``/``|x|``, que es como quedan tras ``real_root``.
    r = await o.parse(ej.objetivo_latex, raices_reales=False)
    if isinstance(r, Failure):
        return Failure(r.failure())
    obj = r.unwrap()
    partes = _integral(obj, definida=True)
    if isinstance(partes, Failure):
        return Failure(partes.failure())
    g_principal, var = partes.unwrap()
    a, b = obj.limits[0][1], obj.limits[0][2]
    if not (es_numero_finito(a) and es_numero_finito(b)) or a == b:
        return Failure("los límites de integración deben ser números reales finitos distintos")

    continua = await o.local(
        "continuous_domain",
        sympy_ops.continuo_en_intervalo,
        sp.srepr(g_principal),
        var.name,
        sp.srepr(a),
        sp.srepr(b),
    )
    if isinstance(continua, Failure):
        return Failure(continua.failure())
    if not continua.unwrap():
        return Failure(f"el integrando no es continuo en [{sp.sstr(a)}, {sp.sstr(b)}]")

    g = raices_impares_reales(g_principal)
    primitiva = await o.integrate(g, var)
    if isinstance(primitiva, Failure):
        return Failure(primitiva.failure())
    F = primitiva.unwrap()
    elemental = _primitiva_elemental(F)
    if isinstance(elemental, Failure):
        return Failure(elemental.failure())

    valor_r = await o.integrate(g, var, (a, b))
    if isinstance(valor_r, Failure):
        return Failure(valor_r.failure())
    valor = valor_r.unwrap()
    if not es_numero_finito(valor):
        return Failure(f"la integral no tiene un valor real finito (SymPy da {sp.sstr(valor)})")

    barrow = F.xreplace({var: b}) - F.xreplace({var: a})
    coherente = await _comparar(o, barrow, valor, "Barrow no coincide con la integral")
    if isinstance(coherente, Failure):
        return Failure(coherente.failure())
    return Success((_Integrando(real=g, principal=g_principal, var=var, limites=(a, b)), valor))


async def _verificar_integral_definida(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    planteada = await _bien_planteada_definida(ej, o)
    if isinstance(planteada, Failure):
        return mal_planteado(planteada.failure())
    g, valor = planteada.unwrap()

    async def es_valor(expr: SymPyExpr) -> Result[None, str]:
        sin_vars = _variables_permitidas(expr, set())
        if isinstance(sin_vars, Failure):
            return sin_vars
        return await _comparar(o, expr, valor, "no es el valor de la integral")

    async def solucion(latex: str) -> Result[None, str]:
        p = await o.parse(latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        cerrado = _resultado_cerrado(p.unwrap())
        if isinstance(cerrado, Failure):
            return cerrado
        return await es_valor(p.unwrap())

    async def paso_de(latex: str) -> Result[None, str]:
        p = await o.parse(latex, raices_reales=False)
        if isinstance(p, Failure):
            return Failure(p.failure())
        crudo = p.unwrap()
        if g.var in crudo.free_symbols:
            return await _es_primitiva(o, crudo, g)
        return await es_valor(raices_impares_reales(crudo))

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await solucion(ej.solucion_latex)))
    for i, paso in enumerate(ej.pasos):
        checks.append(_check("paso", await paso_de(paso.latex), i))
    return checks


_OBJETIVO_OPT = re.compile(r"^\\?(max|min)$")


# ── Comprobaciones comunes de optimización y estudio ───────────────────


async def _funcion_de_una_variable(o: Oraculo, latex: str) -> Result[SymPyExpr, str]:
    """``f(x)`` a secas, derivable, con exactamente una variable."""
    if "=" in latex:
        return Failure("la función va sin 'f(x) =': solo la expresión")
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return r
    f = r.unwrap()
    if f.has(*SIN_EVALUAR) or f.atoms(sp.core.function.AppliedUndef):
        return Failure("la función no puede llevar límites, derivadas ni integrales")
    if len(f.free_symbols) != 1:
        return Failure("la función debe tener una variable")
    no_derivables = _funciones(f) & _NO_DERIVABLES
    if no_derivables:
        return Failure(f"función con puntos no derivables: {', '.join(sorted(no_derivables))}")
    return Success(f)


async def _alguna_equivalente(
    o: Oraculo, expr: SymPyExpr, candidatas: list[SymPyExpr]
) -> Result[bool, str]:
    for c in candidatas:
        r = await o.iguales(expr, c)
        if isinstance(r, Failure):
            return r
        if r.unwrap():
            return Success(True)
    return Success(False)


async def _paso_de_analisis(
    o: Oraculo,
    latex: str,
    var: SymPyExpr,
    funciones: list[SymPyExpr],
    de_limite: list[SymPyExpr],
    numeros: list[str],
) -> Result[None, str]:
    """Paso de optimización o estudio: ``≡ f, f', f''``, un límite o un número notable."""
    if "=" in latex:
        return Failure("un paso es una sola expresión, sin '='")
    r = await o.parse(latex)
    if isinstance(r, Failure):
        return Failure(r.failure())
    expr = r.unwrap()
    if isinstance(expr, sp.Limit):
        g = expr.args[0]
        if expr.args[1].name != var.name or isinstance(
            _variables_permitidas(g, {var.name}), Failure
        ):
            return Failure("límite en una variable no esperada")
        hay = await _alguna_equivalente(o, g, de_limite)
        if isinstance(hay, Failure):
            return Failure(hay.failure())
        return Success(None) if hay.unwrap() else Failure("el límite no es de la función")
    if expr.has(*SIN_EVALUAR):
        return Failure("el paso deja límites, derivadas o integrales sin resolver")
    permitido = _variables_permitidas(expr, {var.name})
    if isinstance(permitido, Failure):
        return permitido
    if expr.free_symbols:
        hay = await _alguna_equivalente(o, expr, funciones)
        if isinstance(hay, Failure):
            return Failure(hay.failure())
        return Success(None) if hay.unwrap() else Failure("el paso no equivale a f, f' ni f''")
    i = await o.local("indice_igual", sympy_ops.indice_igual, sp.srepr(expr), numeros)
    if isinstance(i, Failure):
        return Failure(i.failure())
    if i.unwrap() is None:
        return Failure(f"el número {sp.sstr(expr)} no sale en el cálculo")
    return Success(None)


# ── optimizacion ───────────────────────────────────────────────────────


async def _dominio_optimizacion(
    o: Oraculo, restricciones: list[str], var: SymPyExpr
) -> Result[Conjunto, str]:
    """Intersección de las restricciones (``extremo_absoluto`` exige que sea un intervalo)."""
    piezas: list[Conjunto] = [("reales",)]
    for latex in restricciones:
        r = await leer_restriccion(o, latex, var)
        if isinstance(r, Failure):
            return r
        piezas.append(r.unwrap())
    return Success(("interseccion", tuple(piezas)))


async def _verificar_optimizacion(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    objetivo = _OBJETIVO_OPT.match(ej.objetivo_latex.strip())
    if not objetivo:
        return mal_planteado("el objetivo debe ser \\max o \\min")
    if not ej.planteamiento_latex:
        return mal_planteado(
            "falta el planteamiento: función objetivo en una variable y restricciones"
        )
    fr = await _funcion_de_una_variable(o, ej.planteamiento_latex[0])
    if isinstance(fr, Failure):
        return mal_planteado(f"función objetivo: {fr.failure()}")
    f = fr.unwrap()
    (var,) = f.free_symbols
    dominio = await _dominio_optimizacion(o, ej.planteamiento_latex[1:], var)
    if isinstance(dominio, Failure):
        return mal_planteado(dominio.failure())
    extremo = await o.local(
        "extremo_absoluto",
        sympy_ops.extremo_absoluto,
        sp.srepr(f),
        var.name,
        dominio.unwrap(),
        objetivo.group(1),
    )
    if isinstance(extremo, Failure):
        return mal_planteado(extremo.failure())
    x_s, v_s, funciones_s, numeros = extremo.unwrap()
    x_opt, v_opt = sp.sympify(x_s), sp.sympify(v_s)
    funciones = [sp.sympify(s) for s in funciones_s]

    async def solucion() -> Result[None, str]:
        p = await leer_punto(o, ej.solucion_latex)
        if isinstance(p, Failure):
            return Failure(p.failure())
        x, v = p.unwrap()
        en_x = await _comparar(o, x, x_opt, "el extremo no está en ese punto")
        if isinstance(en_x, Failure):
            return en_x
        return await _comparar(o, v, v_opt, "el valor del extremo no es ese")

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    checks.append(_check("solucion", await solucion()))
    for i, paso in enumerate(ej.pasos):
        r = await _paso_de_analisis(o, paso.latex, var, funciones, funciones[:1], numeros)
        checks.append(_check("paso", r, i))
    return checks


# ── estudio_funcion ────────────────────────────────────────────────────

_TIPOS_CONJUNTO = frozenset({"dominio", "crecimiento", "decrecimiento", "concavidad", "convexidad"})
_TIPOS_PUNTO = frozenset({"corte_eje_x", "corte_eje_y", "maximo", "minimo", "punto_inflexion"})


async def _afirmado(
    o: Oraculo, tipo: str, latexs: list[str], var: SymPyExpr
) -> Result[Conjunto | str, str]:
    """Une las afirmaciones de un tipo: un ``Conjunto`` (intervalos) o el ``srepr`` de
    una tupla (puntos, asíntotas)."""
    if tipo in _TIPOS_CONJUNTO:
        conjuntos: list[Conjunto] = []
        for latex in latexs:
            c = await leer_conjunto(o, latex)
            if isinstance(c, Failure):
                return Failure(c.failure())
            conjuntos.append(c.unwrap())
        return Success(("union", tuple(conjuntos)))
    elementos = []
    for latex in latexs:
        if es_vacio(latex):
            continue
        e = await (
            leer_punto(o, latex) if tipo in _TIPOS_PUNTO else leer_asintota(o, tipo, latex, var)
        )
        if isinstance(e, Failure):
            return Failure(e.failure())
        elementos.append(e.unwrap())
    return Success(str(sp.srepr(sp.Tuple(*elementos))))


async def _comprobar_tipo(
    o: Oraculo, analisis: dict[str, str], tipo: str, latexs: list[str], var: SymPyExpr
) -> Result[None, str]:
    afirmado = await _afirmado(o, tipo, latexs, var)
    if isinstance(afirmado, Failure):
        return Failure(f"{tipo}: {afirmado.failure()}")
    r = await o.local(
        "comprobar_afirmacion",
        sympy_ops.comprobar_afirmacion,
        analisis,
        tipo,
        afirmado.unwrap(),
    )
    if isinstance(r, Failure):
        return Failure(f"{tipo}: no se puede comprobar ({r.failure()})")
    if not r.unwrap():
        return Failure(f"{tipo}: la afirmación es falsa o incompleta")
    return Success(None)


async def _verificar_estudio(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    fr = await _funcion_de_una_variable(o, ej.objetivo_latex)
    if isinstance(fr, Failure):
        return mal_planteado(fr.failure())
    f = fr.unwrap()
    (var,) = f.free_symbols
    if not ej.afirmaciones:
        return mal_planteado("estudio sin afirmaciones que comprobar")
    analisis_r = await o.local(
        "analizar_funcion", sympy_ops.analizar_funcion, sp.srepr(f), var.name
    )
    if isinstance(analisis_r, Failure):
        return mal_planteado(f"estudio no calculable: {analisis_r.failure()}")
    analisis = analisis_r.unwrap()
    funciones = [sp.sympify(analisis[k]) for k in ("f", "f1", "f2")]
    numeros = [sp.srepr(n) for n in sp.sympify(analisis["numeros"])]

    por_tipo: dict[str, list[str]] = {}
    for a in ej.afirmaciones:
        por_tipo.setdefault(a.tipo, []).append(a.latex)

    async def paso(latex: str) -> Result[None, str]:
        return await _paso_de_analisis(
            o, latex, var, funciones, [funciones[0], funciones[0] / var], numeros
        )

    checks = [CheckResult(nombre="bien_planteado", ok=True)]
    for tipo, latexs in por_tipo.items():
        checks.append(_check("solucion", await _comprobar_tipo(o, analisis, tipo, latexs, var)))
    if ej.solucion_latex.strip():
        checks.append(_check("solucion", await paso(ej.solucion_latex)))
    for i, p in enumerate(ej.pasos):
        checks.append(_check("paso", await paso(p.latex), i))
    return checks


# ── Errores típicos de los apuntes ─────────────────────────────────────


async def _no_es_primitiva(o: Oraculo, crudo: SymPyExpr, g: _Integrando) -> Result[None, str]:
    """Prueba positiva de que ``crudo`` no es primitiva: derivada distinta o salto/hueco."""
    d = await o.diff(raices_impares_reales(crudo), g.var)
    if isinstance(d, Failure):
        return Failure(d.failure())
    testigo = await o.local(
        "testigo", sympy_ops.testigo_distintas, sp.srepr(d.unwrap()), sp.srepr(g.real)
    )
    if isinstance(testigo, Success) and testigo.unwrap():
        return Success(None)
    cubre = await o.local(
        "continuous_domain",
        sympy_ops.continuidad_cubre,
        sp.srepr(crudo),
        sp.srepr(g.principal),
        g.var.name,
        None,
        None,
    )
    if isinstance(cubre, Success) and not cubre.unwrap():
        return Success(None)
    return Failure("no se demuestra que el ejemplo sea incorrecto")


async def _verificar_error_tipico(e: ErrorTipico, o: Oraculo) -> list[CheckResult]:
    error, correccion = igualdad(e.ejemplo_error_latex), igualdad(e.correccion_latex)
    if error is None or correccion is None:
        return mal_planteado("el ejemplo y la corrección deben ser 'A = B' (A: lo que se calcula)")
    lados = []
    for latex in (error[0], correccion[0], error[1], correccion[1]):
        r = await o.parse(latex, raices_reales=False)
        if isinstance(r, Failure):
            return mal_planteado(r.failure())
        lados.append(r.unwrap())
    a, a_corr, b_error, b_corr = lados
    if sp.srepr(a) != sp.srepr(a_corr):
        return mal_planteado("el ejemplo y la corrección no tratan la misma expresión")
    for b in (b_error, b_corr):
        cerrado = _resultado_cerrado(b)
        if isinstance(cerrado, Failure):
            return mal_planteado(cerrado.failure())

    indefinida = isinstance(a, sp.Integral) and len(a.limits) == 1 and len(a.limits[0]) == 1
    permitidas = {s.name for s in a.free_symbols} | ({"C"} if indefinida else set())
    for b in (b_error, b_corr):
        permitido = _variables_permitidas(b, permitidas)
        if isinstance(permitido, Failure):
            return mal_planteado(permitido.failure())

    if indefinida:
        g_principal, var = a.function, a.limits[0][0]
        g = _Integrando(real=raices_impares_reales(g_principal), principal=g_principal, var=var)
        incorrecto = await _no_es_primitiva(o, b_error, g)
        correcto = await _es_primitiva(o, b_corr, g)
    else:
        v = await o.local("evaluar", sympy_ops.evaluar, sp.srepr(raices_impares_reales(a)))
        if isinstance(v, Failure):
            return mal_planteado(f"no se puede calcular {sp.sstr(a)}: {v.failure()}")
        valor = sp.sympify(v.unwrap())
        testigo = await o.local(
            "testigo",
            sympy_ops.testigo_distintas,
            sp.srepr(raices_impares_reales(b_error)),
            sp.srepr(valor),
        )
        incorrecto = (
            Success(None)
            if isinstance(testigo, Success) and testigo.unwrap()
            else Failure("no se demuestra que el ejemplo sea incorrecto")
        )
        correcto = await _comparar(
            o, raices_impares_reales(b_corr), valor, "la corrección no es correcta"
        )
    return [_check("bien_planteado", incorrecto), _check("solucion", correcto)]


# ── Punto de entrada ───────────────────────────────────────────────────


async def _verificar_por_tipo(ej: EjercicioGenerado, o: Oraculo) -> list[CheckResult]:
    if ej.tipo == "calculo_limite":
        return await _verificar_limite(ej, o)
    if ej.tipo == "derivar_funcion":
        return await _verificar_derivada(ej, o)
    if ej.tipo == "calcular_integral":
        return await _verificar_integral(ej, o)
    if ej.tipo == "integral_definida":
        return await _verificar_integral_definida(ej, o)
    if ej.tipo == "optimizacion":
        return await _verificar_optimizacion(ej, o)
    if ej.tipo == "estudio_funcion":
        return await _verificar_estudio(ej, o)
    return mal_planteado(f"tipo no soportado: {ej.tipo}")


async def verificar_ejercicio(
    ej: EjercicioGenerado,
    sympy: SymPyToolProtocol,
    referencias: list[Ejercicio],
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> VerificacionEjercicio:
    """Verifica un ejercicio generado según la tabla de spec 03 §A4 y la anti-copia (A9).

    Args:
        ej: Ejercicio propuesto por el LLM.
        sympy: Oráculo SymPy.
        referencias: Ejercicios de referencia: un check ``anticopia`` por cada una (uno
            ``ok`` con "sin referencias" si no hay ninguna).
        timeout_s: Límite por llamada a SymPy (``sympy_timeout_seconds``).
        runner: Proceso de SymPy para las operaciones fuera del protocolo. Por defecto,
            el de ``sympy`` si es un ``Latex2SymPyTool``; si no, uno propio.

    Returns:
        ``verificado`` es ``True`` solo si hay checks y todos son ``ok``. Nunca lanza:
        un error inesperado es un ``bien_planteado`` fallido.
    """

    async def comprobar(o: Oraculo) -> list[CheckResult]:
        checks = await _verificar_por_tipo(ej, o)
        if not referencias:
            return [*checks, CheckResult(nombre="anticopia", ok=True, detalle="sin referencias")]
        for ref in referencias:
            checks.append(await comprobar_copia(o, ej, ref))
        return checks

    checks = await con_oraculo(sympy, timeout_s, runner, comprobar, ej.tipo)
    verificado = bool(checks) and all(c.ok for c in checks)
    if not verificado:
        logger.info(
            "ejercicio_no_verificado",
            tipo=ej.tipo,
            fallos=[c.detalle for c in checks if not c.ok],
        )
    return VerificacionEjercicio(verificado=verificado, checks=checks)


async def verificar_error_tipico(
    e: ErrorTipico,
    sympy: SymPyToolProtocol,
    *,
    timeout_s: float = 10.0,
    runner: SymPyProcessRunner | None = None,
) -> list[CheckResult]:
    """Comprueba un error típico de unos apuntes (spec 03 §A4).

    Convención: ``ejemplo_error_latex`` y ``correccion_latex`` son ``A = B`` con la misma
    ``A`` (lo que se calcula: ``\\frac{d}{dx}…``, ``\\lim…``, ``\\int…`` o una expresión
    algebraica). Lo correcto es el valor de ``A`` según SymPy.

    Returns:
        ``bien_planteado``: el ejemplo es de verdad incorrecto (hay prueba positiva: un
        punto donde difieren, o, en una integral indefinida, un salto o hueco).
        ``solucion``: la corrección es correcta. Nunca lanza.
    """
    return await con_oraculo(
        sympy,
        timeout_s,
        runner,
        lambda o: _verificar_error_tipico(e, o),
        "error_tipico",
    )
