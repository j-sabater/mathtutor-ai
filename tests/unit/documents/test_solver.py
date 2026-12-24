"""SymPy escribe la solución y los pasos de integrales definidas, áreas y volúmenes (R41)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from returns.result import Failure, Success

from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.enunciado import partes_de_lista
from mathtutor.documents.models import EjercicioGenerado, PasoSolucion, TipoEjercicioDoc
from mathtutor.documents.solver import resolver_ejercicio, separar_planteamiento
from mathtutor.documents.verification import verificar_ejercicio


@pytest.fixture(scope="module")
def sympy() -> Iterator[Latex2SymPyTool]:
    tool = Latex2SymPyTool(timeout_seconds=20)
    yield tool
    tool.runner.close()


def _ej(
    tipo: TipoEjercicioDoc, objetivo: str, planteamiento: list[str], solucion: str = ""
) -> EjercicioGenerado:
    curvas = [p for c in planteamiento for p in (partes_de_lista(c) or [c])][:2]
    enunciado = "Recinto entre " + " e ".join(f"$y = {c}$" for c in curvas) + ", eje X"
    if len(planteamiento) == 3:
        enunciado += f", en ${planteamiento[2]}$"
    return EjercicioGenerado(
        tipo=tipo,
        dificultad=3,
        enunciado=enunciado + "." if planteamiento else "Calcula.",
        objetivo_latex=objetivo,
        planteamiento_latex=planteamiento,
        solucion_latex=solucion,
        pasos=[PasoSolucion(latex="x = 7")] if solucion else [],
        conceptos=["INT-04"],
    )


async def _equivale(sympy: Latex2SymPyTool, ej: EjercicioGenerado, esperado: str) -> bool:
    otro = ej.model_copy(update={"solucion_latex": esperado})
    return (await verificar_ejercicio(otro, sympy, [], timeout_s=20)).verificado


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tipo", "objetivo", "planteamiento", "mala", "buena", "minimo_pasos"),
    [
        # Cuentas equivocadas de verdad en la prueba con NVIDIA (2026-12-24).
        ("integral_definida", r"\int_{1}^{3} (2x - 1) dx", [], "8", "6", 2),
        ("area_recinto", "A", ["3", "x^2 - 2x"], r"\frac{25}{3}", r"\frac{32}{3}", 6),
        ("volumen_revolucion", "V", ["x^2", "2x"], r"\frac{16\pi}{15}", r"\frac{64\pi}{15}", 6),
        ("area_recinto", "x + 2", ["x + 2", "x^2"], "", r"\frac{9}{2}", 6),
        ("area_recinto", "A", [r"[x + 2, x^{2}]"], "", r"\frac{9}{2}", 6),
        # Dos trozos, logaritmo de argumento negativo y arcotangente.
        ("area_recinto", "A", [r"\sin x", "0", r"[0, 2\pi]"], "", "4", 7),
        ("integral_definida", r"\int_{0}^{1} \frac{1}{x-3} dx", [], "", r"\ln\frac{2}{3}", 2),
        ("integral_definida", r"\int_{0}^{1} \frac{1}{1+x^{2}} dx", [], "", r"\frac{\pi}{4}", 2),
        ("integral_definida", r"\int_{0}^{1} x e^{x} dx", [], "", "1", 2),
    ],
)
async def test_sympy_escribe_solucion_y_pasos_verificables(
    sympy: Latex2SymPyTool,
    tipo: TipoEjercicioDoc,
    objetivo: str,
    planteamiento: list[str],
    mala: str,
    buena: str,
    minimo_pasos: int,
) -> None:
    r = await resolver_ejercicio(_ej(tipo, objetivo, planteamiento, mala), sympy, timeout_s=20)

    assert isinstance(r, Success), r
    ej = r.unwrap()
    v = await verificar_ejercicio(ej, sympy, [], timeout_s=20)
    assert v.verificado, [c for c in v.checks if not c.ok]
    assert await _equivale(sympy, ej, buena)
    assert len(ej.pasos) >= minimo_pasos
    assert all(p.explicacion for p in ej.pasos)


@pytest.mark.asyncio
async def test_planteamiento_malo_dice_el_motivo(sympy: Latex2SymPyTool) -> None:
    r = await resolver_ejercicio(_ej("area_recinto", "A", ["x^2", "-1"]), sympy, timeout_s=20)
    assert isinstance(r, Failure)
    assert "no encierran un recinto" in r.failure()


@pytest.mark.asyncio
async def test_los_demas_tipos_no_cambian(sympy: Latex2SymPyTool) -> None:
    ej = _ej("derivar_funcion", "x^2", [], "2x")
    assert await resolver_ejercicio(ej, sympy, timeout_s=20) == Success(ej)


@pytest.mark.parametrize(
    ("entrada", "salida"),
    [
        (["x^2", "4"], ["x^2", "4"]),
        (["[x^{2}, 4]"], ["x^{2}", "4"]),
        ([r"[\sin x, 2]", r"[0, \pi]"], [r"\sin x", "2", r"[0, \pi]"]),
        (["[x, 0, [1, 2]]"], ["x", "0", "[1, 2]"]),
        (["[x^{2}]"], ["[x^{2}]"]),
        (["x", "0", "[1, 2]"], ["x", "0", "[1, 2]"]),
        (['"x^{2}"', '"4"', ""], ["x^{2}", "4"]),
        (["y = x^{2}", "f(x) = 2x"], ["x^{2}", "2x"]),
        (["$y = x^2$", "$0$", "$[1, 4]$"], ["x^2", "0", "[1, 4]"]),
    ],
)
def test_separar_planteamiento(entrada: list[str], salida: list[str]) -> None:
    assert separar_planteamiento(entrada) == salida


@pytest.mark.asyncio
async def test_sin_solucion_en_los_demas_tipos_dice_que_falta(sympy: Latex2SymPyTool) -> None:
    v = await verificar_ejercicio(_ej("derivar_funcion", "x^2", []), sympy, [], timeout_s=20)
    assert not v.verificado
    assert v.checks[0].detalle == "falta solucion_latex"


def _con_enunciado(enunciado: str, planteamiento: list[str]) -> EjercicioGenerado:
    ej = _ej("area_recinto", "A", planteamiento)
    return ej.model_copy(update={"enunciado": enunciado})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enunciado",
    [
        r"Área entre $y = x + 2$ e $y = x^2$ en el intervalo $[0, 2]$.",
        r"Área entre $y = x + 2$, $y = x^2$ y las rectas $x = 0$ y $x = 2$.",
        r"Área entre $y = x + 2$ e $y = x^2$ para $x$ comprendido entre $0$ y $2$.",
        r"Área entre $y = x + 2$ e $y = x^2$ desde $0$ hasta $2$.",
        r"El área $A$ entre $y = x + 2$ e $y = x^2$, con $0 \le x \leq 2$.",
    ],
)
async def test_el_intervalo_del_enunciado_completa_el_planteamiento(
    sympy: Latex2SymPyTool, enunciado: str
) -> None:
    """Sin él, SymPy resolvería el recinto entre los cortes (9/2), que no es lo que se pide."""
    r = await resolver_ejercicio(_con_enunciado(enunciado, ["x + 2", "x^2"]), sympy, timeout_s=20)
    assert r.unwrap().planteamiento_latex == ["x + 2", "x^2", "[0, 2]"]
    assert await _equivale(sympy, r.unwrap(), r"\frac{10}{3}")


@pytest.mark.asyncio
async def test_si_el_intervalo_difiere_manda_el_del_enunciado(sympy: Latex2SymPyTool) -> None:
    enunciado = "Área entre $y = x + 2$ e $y = x^2$ en $[0, 2]$."
    ej = _con_enunciado(enunciado, ["x + 2", "x^2", "[0, 1]"])
    r = await resolver_ejercicio(ej, sympy, timeout_s=20)
    assert await _equivale(sympy, r.unwrap(), r"\frac{10}{3}")


@pytest.mark.asyncio
async def test_intervalo_entre_los_cortes_no_hace_falta_en_el_enunciado(
    sympy: Latex2SymPyTool,
) -> None:
    ej = _con_enunciado("Área entre $y = x + 2$ e $y = x^2$.", ["x + 2", "x^2", "[-1, 2]"])
    r = await resolver_ejercicio(ej, sympy, timeout_s=20)
    assert await _equivale(sympy, r.unwrap(), r"\frac{9}{2}")


@pytest.mark.asyncio
async def test_girar_sobre_el_eje_x_es_alrededor_de_el(sympy: Latex2SymPyTool) -> None:
    ej = _ej("volumen_revolucion", "V", ["x", "x^2"]).model_copy(
        update={
            "enunciado": "Volumen al girar sobre el eje X el recinto entre $y = x$ e $y = x^2$."
        }
    )
    r = await resolver_ejercicio(ej, sympy, timeout_s=20)
    assert await _equivale(sympy, r.unwrap(), r"\frac{2\pi}{15}")


#: Casos de NVIDIA (2026-12-24): SymPy resolvía un problema distinto del impreso.
_DISTINTOS: list[tuple[TipoEjercicioDoc, str, list[str], str]] = [
    (
        "volumen_revolucion",
        r"Volumen al girar la región entre $y = \sqrt{x}$ y el eje $x$, desde $x = 1$ hasta "
        "$x = 4$, alrededor del eje $y$.",
        [r"\sqrt{x}", "0", "[1, 4]"],
        "alrededor del eje X",
    ),
    (
        "volumen_revolucion",
        "Volumen al girar el recinto entre $y = x^2$ e $y = x$.",
        ["x^2", "x"],
        "alrededor del eje X",
    ),
    (
        "area_recinto",
        r"Área entre $y = \sin x$ y el eje de las ordinadas en $[0, \pi]$.",
        [r"\sin x", "0", r"[0, \pi]"],
        "eje Y",
    ),
    (
        "area_recinto",
        "Área entre la parábola $y = x^2 - 4$ y la recta $y = 0$, considerando solo la región "
        "situada por encima del eje de las abscisas.",
        ["x^2 - 4", "0"],
        "«por encima»",
    ),
    (
        "area_recinto",
        "Área entre $y = x^2$ y la recta $y = 2x + 3$, acotada por ambas curvas y los ejes "
        "coordenados.",
        ["x^2", "2x + 3"],
        "«ejes coordenados»",
    ),
    (
        "area_recinto",
        "Área entre la recta $y = x + 1$ y la parábola $y = x^2 - 1$ sobre el eje $X$.",
        ["x + 1", "x^2 - 1"],
        "«sobre el eje»",
    ),
    (
        "area_recinto",
        "Área entre $y = x^2$ e $y = x$, a partir de $0$.",
        ["x^2", "x"],
        "escribe el intervalo como $[a, b]$",
    ),
    (
        "area_recinto",
        "Área del primer cuadrante entre $y = x^3$ e $y = x$.",
        ["x^3", "x"],
        "«cuadrante»",
    ),
    (
        "area_recinto",
        "Área entre las curvas $y = x^2$ y $y = x + 3$.",
        ["x^2", "x + 3", "[-1, 3]"],
        "el intervalo [-1, 3] no está en el enunciado",
    ),
    (
        "area_recinto",
        "Área entre $y = x^2$ e $y = x$, desde $x = 0$ hasta su punto de corte.",
        ["x^2", "x"],
        "un solo extremo",
    ),
    (
        "area_recinto",
        "Área entre $y = x^2$ e $y = 4$.",
        ["x^2", "9"],
        "no es ninguna curva del planteamiento",
    ),
    (
        "area_recinto",
        "Área entre $y = x^2$ y la recta y = 4.",
        ["x^2", "4"],
        "no está en el enunciado",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("tipo", "enunciado", "planteamiento", "motivo"), _DISTINTOS)
async def test_enunciado_y_planteamiento_distintos_se_rechazan(
    sympy: Latex2SymPyTool,
    tipo: TipoEjercicioDoc,
    enunciado: str,
    planteamiento: list[str],
    motivo: str,
) -> None:
    ej = _ej(tipo, "A", planteamiento).model_copy(update={"enunciado": enunciado})
    r = await resolver_ejercicio(ej, sympy, timeout_s=20)
    assert isinstance(r, Failure), r
    assert motivo in r.failure()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enunciado", "vale"),
    [
        (r"Calcula $\int_{0}^{1} 2x\,dx$.", True),
        ("Calcula la integral definida.", True),  # sin fórmula: el PDF imprime el objetivo
        (r"Calcula $\int_{0}^{2} 2x\,dx$.", False),
        (r"Calcula $\int_{0}^{1} 3x\,dx$.", False),
        ("Integra $f(x) = 2x$ entre 0 y 1.", False),
        ("Calcula la integral definida de $2x$ entre $0$ y $1$.", True),
        ("Calcula la integral definida de $f(x) = 2x$ entre $x = 0$ y $x = 1$.", True),
        ("Integra $2x$ para $x$ en $[0, 1]$.", True),
        ("Calcula la integral definida de $2x$ entre $0$ y $2$.", False),
        ("Calcula la integral definida de $3x$ entre $0$ y $1$.", False),
    ],
)
async def test_la_integral_del_enunciado_es_la_del_objetivo(
    sympy: Latex2SymPyTool, enunciado: str, vale: bool
) -> None:
    ej = _ej("integral_definida", r"\int_{0}^{1} 2x dx", [])
    ej = ej.model_copy(update={"enunciado": enunciado})
    r = await resolver_ejercicio(ej, sympy, timeout_s=20)
    assert isinstance(r, Success) is vale
