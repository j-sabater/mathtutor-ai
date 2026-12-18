"""Tests del currículo semilla (Spec 02 §4.3 SeedCurriculumWorkflow)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import latex2sympy2 as l2s
import pytest
import sympy as sp
from returns.result import Failure, Success

from mathtutor.domain.entities import TipoEjercicio, TipoPrerequisito
from mathtutor.domain.rules import validate_prerequisite_dag, validate_test_weights_sum
from mathtutor.graph.seed import (
    CONCEPTOS,
    EJERCICIOS,
    PRERREQUISITOS,
    SeedSummary,
    seed_curriculum,
)


def _parse(latex: str) -> sp.Expr:
    expr = l2s.latex2sympy(latex)
    assert not isinstance(expr, list), f"latex2sympy no pudo interpretar: {latex}"
    return expr


def _equivalent(a: sp.Expr, b: sp.Expr) -> bool:
    return bool(sp.simplify(sp.sympify(a).doit() - sp.sympify(b).doit()) == 0)


# ── Integridad de datos ────────────────────────────────────────────────


@pytest.mark.unit
def test_conceptos_form_a_dag() -> None:
    """RV-01 sobre el currículo semilla."""
    assert isinstance(validate_prerequisite_dag(CONCEPTOS), Success)


@pytest.mark.unit
def test_prerrequisitos_reference_known_conceptos() -> None:
    codigos = {c.codigo for c in CONCEPTOS}
    for p in PRERREQUISITOS:
        assert p.prerequisito in codigos
        assert p.dependiente in codigos


@pytest.mark.unit
def test_prerrequisito_edges_match_concepto_prerequisitos() -> None:
    """Las aristas :PREREQUISITE_OF son exactamente ``Concepto.prerequisitos_codigos``."""
    desde_conceptos = {(pre, c.codigo) for c in CONCEPTOS for pre in c.prerequisitos_codigos}
    desde_aristas = {(p.prerequisito, p.dependiente) for p in PRERREQUISITOS}

    assert desde_aristas == desde_conceptos


@pytest.mark.unit
@pytest.mark.asyncio
async def test_seed_links_prerequisite_to_dependent() -> None:
    """Spec 01: ``(prerrequisito)-[:PREREQUISITE_OF]->(dependiente)``."""
    repo = _repo_mock()

    await seed_curriculum(repo)

    repo.add_prerequisite.assert_any_await("LIM-01", "LIM-02", TipoPrerequisito.HARD, 1.0)


@pytest.mark.unit
def test_there_are_seed_exercises_with_stable_unique_ids() -> None:
    ids = [s.ejercicio.id for s in EJERCICIOS]
    assert len(ids) >= 5
    assert len(ids) == len(set(ids))
    assert all(i.startswith("EJ-") for i in ids)


@pytest.mark.unit
@pytest.mark.parametrize("seed", EJERCICIOS, ids=lambda s: s.ejercicio.id)
def test_exercise_tests_weights_and_conceptos(seed: object) -> None:
    """RV-02 + cada :TESTS apunta a un concepto existente."""
    from mathtutor.graph.seed import SeedEjercicio

    assert isinstance(seed, SeedEjercicio)
    codigos = {c.codigo for c in CONCEPTOS}
    tests = [(t.concepto_codigo, t.peso, t.es_principal) for t in seed.tests]
    assert isinstance(validate_test_weights_sum(seed.ejercicio.id, tests), Success)
    assert all(t.concepto_codigo in codigos for t in seed.tests)
    assert sum(1 for t in seed.tests if t.es_principal) == 1


@pytest.mark.unit
@pytest.mark.parametrize("seed", EJERCICIOS, ids=lambda s: s.ejercicio.id)
def test_solution_steps_are_consistent(seed: object) -> None:
    """Cada paso canónico parsea y el último equivale a la solución canónica."""
    from mathtutor.graph.seed import SeedEjercicio

    assert isinstance(seed, SeedEjercicio)
    ej = seed.ejercicio
    assert ej.pasos_solucion, "El corrector necesita pasos canónicos"
    assert ej.solucion_canonica_latex is not None

    pasos = [_parse(p) for p in ej.pasos_solucion]
    solucion = _parse(ej.solucion_canonica_latex)
    assert _equivalent(pasos[-1], solucion)

    # Los pasos intermedios deben ser equivalentes entre sí (misma cantidad reescrita),
    # salvo la constante de integración, que solo aparece al final.
    if ej.tipo is not TipoEjercicio.DERIVAR_FUNCION:
        c = sp.Symbol("C")
        for paso in pasos:
            assert _equivalent(paso.subs(c, 0), solucion.subs(c, 0)), f"{ej.id}: paso"


@pytest.mark.unit
@pytest.mark.parametrize(
    "seed",
    [s for s in EJERCICIOS if s.ejercicio.tipo is TipoEjercicio.DERIVAR_FUNCION],
    ids=lambda s: s.ejercicio.id,
)
def test_derivative_solutions_are_correct(seed: object) -> None:
    """Oráculo SymPy: d/dx(enunciado) == cada paso canónico (cero alucinaciones)."""
    from mathtutor.graph.seed import SeedEjercicio

    assert isinstance(seed, SeedEjercicio)
    x = sp.Symbol("x")
    funcion = _parse(seed.ejercicio.enunciado_latex)
    for paso in seed.ejercicio.pasos_solucion:
        assert _equivalent(sp.diff(funcion, x), _parse(paso))


@pytest.mark.unit
@pytest.mark.parametrize(
    "seed",
    [
        s
        for s in EJERCICIOS
        if s.ejercicio.tipo in (TipoEjercicio.CALCULO_LIMITE, TipoEjercicio.CALCULAR_INTEGRAL)
    ],
    ids=lambda s: s.ejercicio.id,
)
def test_limit_and_integral_statements_evaluate_to_solution(seed: object) -> None:
    from mathtutor.graph.seed import SeedEjercicio

    assert isinstance(seed, SeedEjercicio)
    enunciado = _parse(seed.ejercicio.enunciado_latex).doit()
    assert seed.ejercicio.solucion_canonica_latex is not None
    solucion = _parse(seed.ejercicio.solucion_canonica_latex)
    c = sp.Symbol("C")
    # Integrales indefinidas: la solución incluye + C
    assert _equivalent(enunciado, solucion.subs(c, 0))


# ── Orquestación ───────────────────────────────────────────────────────


def _repo_mock() -> AsyncMock:
    repo = AsyncMock()
    repo.upsert_concepto.return_value = Success(None)
    repo.add_prerequisite.return_value = Success(None)
    repo.upsert_ejercicio.return_value = Success(None)
    repo.upsert_user.return_value = Success(None)
    return repo


@pytest.mark.unit
@pytest.mark.asyncio
async def test_seed_curriculum_writes_everything() -> None:
    repo = _repo_mock()

    result = await seed_curriculum(repo)

    assert result == Success(
        SeedSummary(
            conceptos=len(CONCEPTOS),
            prerrequisitos=len(PRERREQUISITOS),
            ejercicios=len(EJERCICIOS),
            usuarios=1,
        )
    )
    assert repo.upsert_concepto.await_count == len(CONCEPTOS)
    assert repo.add_prerequisite.await_count == len(PRERREQUISITOS)
    assert repo.upsert_ejercicio.await_count == len(EJERCICIOS)
    repo.upsert_user.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_seed_curriculum_stops_on_repository_failure() -> None:
    from mathtutor.graph.repositories import GraphError

    repo = _repo_mock()
    repo.upsert_ejercicio.return_value = Failure(
        GraphError(code="X", message="boom", operation="write")
    )

    result = await seed_curriculum(repo)

    assert isinstance(result, Failure)
    repo.upsert_user.assert_not_awaited()
