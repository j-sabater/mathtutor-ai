"""MemoryRepository sobre Neo4j real (spec 01 §4.7-4.9)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from neo4j import AsyncDriver
from returns.result import Failure, Success

from mathtutor.agent.services.proposals import ProponerObservacionInput, ProposalService
from mathtutor.core.clock import FixedClock
from mathtutor.domain.memory import (
    ALUMNA_ID,
    CambioAAplicar,
    CambioPropuesto,
    Conversacion,
    Direccion,
    EstadoPropuesta,
    Intensidad,
    PatronNuevo,
    Propuesta,
    TipoPropuesta,
)
from mathtutor.domain.proposals import compute_reversion
from mathtutor.graph.memory_repository import Neo4jMemoryRepository

pytestmark = pytest.mark.integration

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def _repo(driver: AsyncDriver) -> Neo4jMemoryRepository:
    return Neo4jMemoryRepository(driver, "neo4j")


def _conv(id: str = "c1", titulo: str = "Sesión") -> Conversacion:
    return Conversacion(id=id, titulo=titulo, estado="activa", created_at=AHORA, updated_at=AHORA)


def _prop(
    id: str = "p1",
    tipo: TipoPropuesta = TipoPropuesta.OBSERVACION,
    cambios: list[CambioPropuesto] | None = None,
    patrones: list[str] | None = None,
    patrones_nuevos: list[PatronNuevo] | None = None,
    conv: str = "c1",
    bloque: str | None = None,
) -> Propuesta:
    return Propuesta(
        id=id,
        conversacion_id=conv,
        tipo=tipo,
        estado=EstadoPropuesta.PENDIENTE,
        texto_origen="Se equivoca con la regla de la cadena",
        resumen="Falla la regla de la cadena",
        direccion=Direccion.DIFICULTAD if tipo == TipoPropuesta.OBSERVACION else None,
        intensidad=Intensidad.MODERADA if tipo == TipoPropuesta.OBSERVACION else None,
        cambios=cambios or [],
        patrones=patrones or [],
        patrones_nuevos=patrones_nuevos or [],
        bloque_actual=bloque,
        created_at=AHORA,
    )


def _cambio(
    codigo: str = "DER-03",
    anterior: float | None = 0.6,
    nuevo: float = 0.45,
    estimacion: float | None = None,
) -> CambioPropuesto:
    return CambioPropuesto(
        concepto_codigo=codigo,
        nivel_anterior=anterior,
        estimacion_inicial=estimacion,
        nivel_propuesto=nuevo,
    )


async def _q(driver: AsyncDriver, query: str, **params: Any) -> list[dict[str, Any]]:
    records, _, _ = await driver.execute_query(query, params)
    return [r.data() for r in records]


async def _set_mastery(driver: AsyncDriver, codigo: str, nivel: float) -> None:
    await _q(
        driver,
        "MATCH (u:User {id: $u}), (c:Concepto {codigo: $c}) "
        "MERGE (u)-[m:MASTERY_LEVEL]->(c) SET m.nivel = $n, m.intentos_totales = 0, "
        "m.aciertos_consecutivos = 0",
        u=ALUMNA_ID,
        c=codigo,
        n=nivel,
    )


async def _nivel(driver: AsyncDriver, codigo: str) -> float | None:
    rows = await _q(
        driver,
        "MATCH (:User {id: $u})-[m:MASTERY_LEVEL]->(:Concepto {codigo: $c}) RETURN m.nivel AS n",
        u=ALUMNA_ID,
        c=codigo,
    )
    return rows[0]["n"] if rows else None


async def _crear_patron(driver: AsyncDriver, codigo: str = "ERR-CHAIN-RULE") -> None:
    await _q(
        driver,
        "MERGE (p:PatronDeError {codigo: $codigo}) SET p.id = $codigo, p.nombre = 'Cadena', "
        "p.descripcion = 'Olvida la derivada interna', p.concepto_codigo = 'DER-03', "
        "p.severidad = 2, p.frecuencia_global = 0",
        codigo=codigo,
    )


async def _setup(driver: AsyncDriver, prop: Propuesta | None = None) -> Neo4jMemoryRepository:
    repo = _repo(driver)
    assert isinstance(await repo.create_conversacion(_conv()), Success)
    if prop is not None:
        assert isinstance(await repo.create_propuesta(prop), Success)
    return repo


def _aplicar(p: Propuesta, prefijo: str = "cd") -> list[CambioAAplicar]:
    return [
        CambioAAplicar(
            cambio_id=f"{prefijo}-{p.id}-{i}",
            concepto_codigo=c.concepto_codigo,
            nivel_nuevo=c.nivel_propuesto,
        )
        for i, c in enumerate(p.cambios)
    ]


@pytest.mark.asyncio
async def test_conversation_crud_and_ordering(migrated_driver: AsyncDriver) -> None:
    repo = _repo(migrated_driver)
    assert isinstance(await repo.create_conversacion(_conv("c1", "Primera")), Success)
    assert isinstance(await repo.create_conversacion(_conv("c2", "Segunda")), Success)

    got = (await repo.get_conversacion("c1")).unwrap()
    assert (got.titulo, got.estado) == ("Primera", "activa")
    missing = await repo.get_conversacion("nope")
    assert isinstance(missing, Failure) and missing.failure().code == "NOT_FOUND"

    assert isinstance(await repo.touch_conversacion("c1", AHORA), Success)
    orden = [c.id for c in (await repo.list_conversaciones(False)).unwrap()]
    assert orden == ["c1", "c2"]  # la tocada más recientemente primero

    upd = (await repo.update_conversacion("c2", "Renombrada", "archivada", AHORA)).unwrap()
    assert (upd.titulo, upd.estado) == ("Renombrada", "archivada")
    assert [c.id for c in (await repo.list_conversaciones(False)).unwrap()] == ["c1"]
    assert {c.id for c in (await repo.list_conversaciones(True)).unwrap()} == {"c1", "c2"}
    assert isinstance(await repo.touch_conversacion("nope", AHORA), Failure)


@pytest.mark.asyncio
async def test_create_and_get_propuesta_roundtrip(migrated_driver: AsyncDriver) -> None:
    nuevo = PatronNuevo(
        codigo="ERR-NUEVO-X",
        nombre="Nuevo",
        descripcion="d",
        concepto_codigo="DER-03",
        severidad=2,
        ejemplo_latex="x",
        correccion_latex="y",
    )
    prop = _prop(
        cambios=[_cambio(), _cambio("DER-01", None, 0.35, 0.5)],
        patrones=["ERR-CHAIN-RULE"],
        patrones_nuevos=[nuevo],
        bloque="derivadas",
    )
    repo = await _setup(migrated_driver, prop)

    got = (await repo.get_propuesta("p1")).unwrap()
    assert got.cambios == prop.cambios
    assert got.patrones == ["ERR-CHAIN-RULE"]
    assert got.patrones_nuevos == [nuevo]
    assert got.direccion == Direccion.DIFICULTAD and got.intensidad == Intensidad.MODERADA
    assert got.estado == EstadoPropuesta.PENDIENTE and got.conversacion_id == "c1"
    assert got.bloque_actual == "derivadas" and got.resuelta_at is None and not got.editada
    edges = await _q(
        migrated_driver,
        "MATCH (:Conversacion {id: 'c1'})-[r:TIENE_PROPUESTA]->(:Propuesta {id: 'p1'}) "
        "RETURN count(r) AS n",
    )
    assert edges[0]["n"] == 1

    assert [
        p.id for p in (await repo.list_propuestas(EstadoPropuesta.PENDIENTE, "c1")).unwrap()
    ] == ["p1"]
    assert (await repo.list_propuestas(EstadoPropuesta.APROBADA, None)).unwrap() == []
    huerfana = await repo.create_propuesta(_prop("p9", conv="nope"))
    assert isinstance(huerfana, Failure) and huerfana.failure().code == "NOT_FOUND"
    missing = await repo.get_propuesta("nope")
    assert isinstance(missing, Failure) and missing.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_approve_observacion_applies_levels_and_audit(migrated_driver: AsyncDriver) -> None:
    await _crear_patron(migrated_driver)
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    prop = _prop(cambios=[_cambio()], patrones=["ERR-CHAIN-RULE"])
    repo = await _setup(migrated_driver, prop)

    res = await repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop), AHORA)
    assert isinstance(res, Success), res

    assert await _nivel(migrated_driver, "DER-03") == 0.45
    cds = await _q(
        migrated_driver,
        "MATCH (:Propuesta {id: 'p1'})-[:APLICO]->(cd:CambioDominio)-[:CAMBIO_DE]->(c:Concepto) "
        "RETURN cd.motivo AS motivo, cd.nivel_anterior AS ant, cd.nivel_nuevo AS nuevo, "
        "c.codigo AS codigo",
    )
    assert cds == [{"motivo": "propuesta", "ant": 0.6, "nuevo": 0.45, "codigo": "DER-03"}]
    sobre = await _q(
        migrated_driver,
        "MATCH (o:Observacion {id: 'o1'})-[:SOBRE]->(c:Concepto) RETURN c.codigo AS c",
    )
    assert sobre == [{"c": "DER-03"}]
    ev = await _q(
        migrated_driver,
        "MATCH (:Observacion {id: 'o1'})-[:EVIDENCIA_DE]->(p:PatronDeError) RETURN p.codigo AS c",
    )
    assert ev == [{"c": "ERR-CHAIN-RULE"}]
    final = (await repo.get_propuesta("p1")).unwrap()
    assert final.estado == EstadoPropuesta.APROBADA and final.resuelta_at is not None


@pytest.mark.asyncio
async def test_approve_missing_concept_is_not_found_and_rolls_back(
    migrated_driver: AsyncDriver,
) -> None:
    prop = _prop(cambios=[_cambio("ZZZ-99", None, 0.5, 0.5)])
    repo = await _setup(migrated_driver, prop)

    res = await repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop), AHORA)

    assert isinstance(res, Failure)
    assert res.failure().code == "NOT_FOUND" and res.failure().context["codigos"] == ["ZZZ-99"]
    n = await _q(migrated_driver, "MATCH (o:Observacion) RETURN count(o) AS n")
    assert n[0]["n"] == 0
    assert (await repo.get_propuesta("p1")).unwrap().estado == EstadoPropuesta.PENDIENTE


@pytest.mark.asyncio
async def test_approve_without_changes_still_approves(migrated_driver: AsyncDriver) -> None:
    prop = _prop(tipo=TipoPropuesta.ESTADO_CURRICULAR, bloque="derivadas")
    repo = await _setup(migrated_driver, prop)

    assert isinstance(await repo.approve_propuesta(prop, ALUMNA_ID, "o1", [], AHORA), Success)

    assert (await repo.get_propuesta("p1")).unwrap().estado == EstadoPropuesta.APROBADA
    cds = await _q(migrated_driver, "MATCH (cd:CambioDominio) RETURN count(cd) AS n")
    assert cds[0]["n"] == 0


@pytest.mark.asyncio
async def test_approve_patron_creates_pattern_only(migrated_driver: AsyncDriver) -> None:
    nuevo = PatronNuevo(
        codigo="ERR-NUEVO-X",
        nombre="Nuevo",
        descripcion="Descripción",
        concepto_codigo="DER-03",
        severidad=2,
    )
    prop = _prop(tipo=TipoPropuesta.PATRON, patrones_nuevos=[nuevo])
    repo = await _setup(migrated_driver, prop)

    assert isinstance(await repo.approve_propuesta(prop, ALUMNA_ID, None, [], AHORA), Success)

    rows = await _q(
        migrated_driver, "MATCH (p:PatronDeError {codigo: 'ERR-NUEVO-X'}) RETURN p.nombre AS n"
    )
    assert rows == [{"n": "Nuevo"}]
    obs = await _q(migrated_driver, "MATCH (o:Observacion) RETURN count(o) AS n")
    assert obs[0]["n"] == 0
    assert (await repo.existing_patrones(["ERR-NUEVO-X", "ERR-NOPE"])).unwrap() == {"ERR-NUEVO-X"}


@pytest.mark.asyncio
async def test_approve_twice_concurrently(migrated_driver: AsyncDriver) -> None:
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    prop = _prop(cambios=[_cambio()])
    repo = await _setup(migrated_driver, prop)

    a, b = await asyncio.gather(
        repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop, "a"), AHORA),
        repo.approve_propuesta(prop, ALUMNA_ID, "o2", _aplicar(prop, "b"), AHORA),
    )

    resultados = sorted([type(a).__name__, type(b).__name__])
    assert resultados == ["Failure", "Success"]
    fallo = a if isinstance(a, Failure) else b
    assert isinstance(fallo, Failure) and fallo.failure().code == "CONFLICT"
    cds = await _q(migrated_driver, "MATCH (cd:CambioDominio) RETURN count(cd) AS n")
    assert cds[0]["n"] == 1
    obs = await _q(migrated_driver, "MATCH (o:Observacion) RETURN count(o) AS n")
    assert obs[0]["n"] == 1
    assert await _nivel(migrated_driver, "DER-03") == 0.45


@pytest.mark.asyncio
async def test_discard_then_approve_conflicts(migrated_driver: AsyncDriver) -> None:
    prop = _prop(cambios=[_cambio("DER-03", None, 0.5, 0.5)])
    repo = await _setup(migrated_driver, prop)

    assert isinstance(await repo.discard_propuesta("p1", AHORA), Success)
    assert (await repo.get_propuesta("p1")).unwrap().estado == EstadoPropuesta.DESCARTADA

    res = await repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop), AHORA)
    assert isinstance(res, Failure) and res.failure().code == "CONFLICT"
    assert await _nivel(migrated_driver, "DER-03") is None
    again = await repo.discard_propuesta("p1", AHORA)
    assert isinstance(again, Failure) and again.failure().code == "CONFLICT"
    nope = await repo.discard_propuesta("nope", AHORA)
    assert isinstance(nope, Failure) and nope.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_revert_restores_previous_and_deletes_created_edge(
    migrated_driver: AsyncDriver,
) -> None:
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    prop = _prop(
        cambios=[_cambio(), _cambio("DER-01", None, 0.35, 0.5)],
    )
    repo = await _setup(migrated_driver, prop)
    assert isinstance(
        await repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop), AHORA), Success
    )

    ctxs = (await repo.get_reversion_context("p1", ALUMNA_ID)).unwrap()
    assert {c.concepto_codigo: c.hubo_cambios_posteriores for c in ctxs} == {
        "DER-01": False,
        "DER-03": False,
    }
    por_codigo = {c.concepto_codigo: c for c in ctxs}
    assert por_codigo["DER-01"].estimacion_inicial == 0.5
    assert por_codigo["DER-01"].nivel_anterior is None
    assert por_codigo["DER-03"].nivel_anterior == 0.6 and por_codigo["DER-03"].nivel_actual == 0.45
    assert isinstance(await repo.revert_propuesta("p1", ALUMNA_ID, AHORA), Success)

    assert await _nivel(migrated_driver, "DER-03") == 0.6
    assert await _nivel(migrated_driver, "DER-01") is None
    assert (await repo.get_propuesta("p1")).unwrap().estado == EstadoPropuesta.REVERTIDA
    obs = await _q(migrated_driver, "MATCH (o:Observacion {id: 'o1'}) RETURN o.revertida AS r")
    assert obs == [{"r": True}]
    inversos = await _q(
        migrated_driver,
        "MATCH (cd:CambioDominio {motivo: 'reversion'}) RETURN count(cd) AS n",
    )
    assert inversos[0]["n"] == 2
    again = await repo.revert_propuesta("p1", ALUMNA_ID, AHORA)
    assert isinstance(again, Failure) and again.failure().code == "CONFLICT"


@pytest.mark.asyncio
async def test_revert_applies_inverse_delta_when_later_change(
    migrated_driver: AsyncDriver,
) -> None:
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    p1 = _prop("p1", cambios=[_cambio("DER-03", 0.6, 0.45)])
    repo = await _setup(migrated_driver, p1)
    assert isinstance(
        await repo.approve_propuesta(p1, ALUMNA_ID, "o1", _aplicar(p1), AHORA), Success
    )
    p2 = _prop("p2", cambios=[_cambio("DER-03", 0.45, 0.60)])
    assert isinstance(await repo.create_propuesta(p2), Success)
    assert isinstance(
        await repo.approve_propuesta(p2, ALUMNA_ID, "o2", _aplicar(p2), AHORA), Success
    )

    ctx = (await repo.get_reversion_context("p1", ALUMNA_ID)).unwrap()[0]
    assert ctx.hubo_cambios_posteriores and ctx.nivel_actual == 0.60
    restaurado = compute_reversion(ctx)
    assert restaurado == pytest.approx(0.75)

    assert isinstance(await repo.revert_propuesta("p1", ALUMNA_ID, AHORA), Success)
    nivel = await _nivel(migrated_driver, "DER-03")
    assert nivel == pytest.approx(0.75)


@pytest.mark.asyncio
async def test_revert_patron_conflicts_when_pattern_in_use(migrated_driver: AsyncDriver) -> None:
    nuevo = PatronNuevo(
        codigo="ERR-NUEVO-X", nombre="N", descripcion="d", concepto_codigo="DER-03", severidad=1
    )
    p_patron = _prop("pp", tipo=TipoPropuesta.PATRON, patrones_nuevos=[nuevo])
    repo = await _setup(migrated_driver, p_patron)
    assert isinstance(await repo.approve_propuesta(p_patron, ALUMNA_ID, None, [], AHORA), Success)

    # una observación posterior referencia el patrón
    p_obs = _prop("po", cambios=[_cambio("DER-03", None, 0.35, 0.5)], patrones=["ERR-NUEVO-X"])
    assert isinstance(await repo.create_propuesta(p_obs), Success)
    assert isinstance(
        await repo.approve_propuesta(p_obs, ALUMNA_ID, "o1", _aplicar(p_obs), AHORA), Success
    )

    res = await repo.revert_propuesta("pp", ALUMNA_ID, AHORA)

    assert isinstance(res, Failure) and res.failure().code == "CONFLICT"
    assert (await repo.get_propuesta("pp")).unwrap().estado == EstadoPropuesta.APROBADA
    assert (await repo.existing_patrones(["ERR-NUEVO-X"])).unwrap() == {"ERR-NUEVO-X"}

    # sin referencias, se borra
    await _q(migrated_driver, "MATCH (o:Observacion {id: 'o1'}) DETACH DELETE o")
    assert isinstance(await repo.revert_propuesta("pp", ALUMNA_ID, AHORA), Success)
    assert (await repo.existing_patrones(["ERR-NUEVO-X"])).unwrap() == set()


@pytest.mark.asyncio
async def test_vecindario_matches_spec_shape(migrated_driver: AsyncDriver) -> None:
    await _crear_patron(migrated_driver)
    await _set_mastery(migrated_driver, "DER-01", 0.8)
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    p1 = _prop("p1", cambios=[_cambio("DER-03", 0.6, 0.45)], patrones=["ERR-CHAIN-RULE"])
    repo = await _setup(migrated_driver, p1)
    assert isinstance(
        await repo.approve_propuesta(p1, ALUMNA_ID, "o1", _aplicar(p1), AHORA), Success
    )
    p2 = _prop("p2", cambios=[_cambio("DER-03", 0.45, 0.4)])
    assert isinstance(await repo.create_propuesta(p2), Success)
    assert isinstance(
        await repo.approve_propuesta(p2, ALUMNA_ID, "o2", _aplicar(p2), AHORA), Success
    )
    assert isinstance(await repo.revert_propuesta("p2", ALUMNA_ID, AHORA), Success)

    v = (await repo.get_vecindario("DER-03", ALUMNA_ID, 5, 5)).unwrap()

    assert (v.codigo, v.nombre) == ("DER-03", "Regla de la cadena")
    assert v.bloque and v.nivel == 0.45
    assert {p.codigo: p.nivel for p in v.prerrequisitos} == {"DER-01": 0.8, "DER-02": None}
    assert [o.id for o in v.observaciones] == ["o1"]  # o2 está revertida
    assert v.observaciones[0].patrones == ["ERR-CHAIN-RULE"]
    assert v.documentos == [] and v.frecuencia_evau >= 0
    missing = await repo.get_vecindario("ZZZ-99", ALUMNA_ID, 5, 5)
    assert isinstance(missing, Failure) and missing.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_estado_alumna_and_bloque_actual(migrated_driver: AsyncDriver) -> None:
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    pendiente = _prop("pend", cambios=[_cambio("DER-03", 0.6, 0.5)])
    estado = _prop("pe", tipo=TipoPropuesta.ESTADO_CURRICULAR, bloque="integrales")
    obs = _prop("po", cambios=[_cambio("DER-03", 0.6, 0.45)])
    repo = await _setup(migrated_driver, estado)
    assert isinstance(await repo.create_propuesta(pendiente), Success)
    assert isinstance(await repo.create_propuesta(obs), Success)
    assert isinstance(await repo.approve_propuesta(estado, ALUMNA_ID, "oe", [], AHORA), Success)
    assert isinstance(
        await repo.approve_propuesta(obs, ALUMNA_ID, "oo", _aplicar(obs), AHORA), Success
    )

    e = (await repo.get_estado_alumna(ALUMNA_ID, 5)).unwrap()

    assert e.bloque_actual == "integrales"
    assert e.pendientes == 1
    assert {(c.codigo, c.nivel) for c in e.conceptos} == {("DER-03", 0.45)}
    assert [o.id for o in e.ultimas_observaciones][0] == "oo"
    assert e.ultimas_observaciones[0].conceptos == ["DER-03"]
    limitado = (await repo.get_estado_alumna(ALUMNA_ID, 1)).unwrap()
    assert len(limitado.ultimas_observaciones) == 1


@pytest.mark.asyncio
async def test_get_niveles_reports_unknown_codes(migrated_driver: AsyncDriver) -> None:
    await _set_mastery(migrated_driver, "DER-03", 0.6)
    repo = _repo(migrated_driver)

    ok = await repo.get_niveles(ALUMNA_ID, ["DER-03", "DER-01"])
    assert ok == Success({"DER-03": 0.6, "DER-01": None})

    bad = await repo.get_niveles(ALUMNA_ID, ["DER-03", "ZZZ-1", "ZZZ-2"])
    assert isinstance(bad, Failure)
    assert bad.failure().code == "NOT_FOUND"
    assert sorted(bad.failure().context["codigos"]) == ["ZZZ-1", "ZZZ-2"]


@pytest.mark.asyncio
async def test_buscar_conceptos_finds_regla_de_la_cadena(migrated_driver: AsyncDriver) -> None:
    await _crear_patron(migrated_driver)
    repo = _repo(migrated_driver)

    top = (await repo.buscar_conceptos("regla de la cadena", 3)).unwrap()
    assert top[0].codigo == "DER-03"

    patrones = (await repo.buscar_patrones("cadena", None, 5)).unwrap()
    assert [p.codigo for p in patrones] == ["ERR-CHAIN-RULE"]
    assert (await repo.buscar_patrones(None, "DER-03", 5)).unwrap()[0].severidad == 2
    assert (await repo.buscar_patrones("zzz", None, 5)).unwrap() == []


@pytest.mark.asyncio
async def test_historial_filters_by_concept_and_date(migrated_driver: AsyncDriver) -> None:
    p1 = _prop("p1", cambios=[_cambio("DER-03", None, 0.35, 0.5)])
    repo = await _setup(migrated_driver, p1)
    assert isinstance(
        await repo.approve_propuesta(p1, ALUMNA_ID, "o1", _aplicar(p1), AHORA), Success
    )

    todos = (await repo.get_historial(None, None, 10)).unwrap()
    assert [o.id for o in todos] == ["o1"] and todos[0].conceptos == ["DER-03"]
    assert (await repo.get_historial("DER-01", None, 10)).unwrap() == []
    futuro = datetime(2100, 1, 1, tzinfo=UTC)
    assert (await repo.get_historial(None, futuro, 10)).unwrap() == []


@pytest.mark.asyncio
async def test_estado_linea_reports_last_change(migrated_driver: AsyncDriver) -> None:
    repo = _repo(migrated_driver)
    vacio = (await repo.get_estado_linea(ALUMNA_ID)).unwrap()
    assert vacio.ultimo_cambio is None and vacio.pendientes == 0

    await _set_mastery(migrated_driver, "DER-03", 0.6)
    prop = _prop(cambios=[_cambio()])
    assert isinstance(await repo.create_conversacion(_conv()), Success)
    assert isinstance(await repo.create_propuesta(prop), Success)
    assert (await repo.get_estado_linea(ALUMNA_ID)).unwrap().pendientes == 1
    assert isinstance(
        await repo.approve_propuesta(prop, ALUMNA_ID, "o1", _aplicar(prop), AHORA), Success
    )

    linea = (await repo.get_estado_linea(ALUMNA_ID)).unwrap()
    assert linea.pendientes == 0
    assert linea.ultimo_cambio is not None
    assert (linea.ultimo_cambio.codigo, linea.ultimo_cambio.nivel) == ("DER-03", 0.45)
    assert linea.ultima_observacion is not None


@pytest.mark.asyncio
async def test_sequential_approvals_on_same_concept_apply_both_steps(
    migrated_driver: AsyncDriver,
) -> None:
    """Dos propuestas pendientes calculadas sobre el mismo nivel: ninguna pisa a la otra."""
    await _set_mastery(migrated_driver, "DER-02", 0.40)
    repo = await _setup(migrated_driver)
    svc = ProposalService(repo, FixedClock(AHORA))
    entrada = ProponerObservacionInput(
        resumen="Falla la derivada de la potencia",
        direccion=Direccion.DIFICULTAD,
        intensidad=Intensidad.MODERADA,
        conceptos=["DER-02"],
    )
    p1 = (await svc.proponer_observacion("c1", "t1", entrada)).unwrap()
    p2 = (await svc.proponer_observacion("c1", "t2", entrada)).unwrap()
    assert p1.cambios[0].nivel_propuesto == p2.cambios[0].nivel_propuesto == pytest.approx(0.25)

    assert isinstance(await svc.aprobar(p1.id, None), Success)
    ev = (await svc.aprobar(p2.id, None)).unwrap()

    assert await _nivel(migrated_driver, "DER-02") == pytest.approx(0.10)
    assert ev.payload["cambios"][0]["nivel_anterior"] == pytest.approx(0.25)
    assert ev.payload["cambios"][0]["nivel_nuevo"] == pytest.approx(0.10)
    cd = await _q(
        migrated_driver,
        "MATCH (:Propuesta {id: $p})-[:APLICO]->(cd:CambioDominio) "
        "RETURN cd.nivel_anterior AS ant, cd.nivel_nuevo AS nuevo",
        p=p2.id,
    )
    assert cd == [{"ant": pytest.approx(0.25), "nuevo": pytest.approx(0.10)}]
    guardada = (await repo.get_propuesta(p2.id)).unwrap().cambios[0]
    assert (guardada.nivel_anterior, guardada.nivel_propuesto) == (
        pytest.approx(0.25),
        pytest.approx(0.10),
    )
    # La reversión de la primera (por delta) deja solo el paso de la segunda.
    assert isinstance(await svc.revertir(p1.id), Success)
    assert await _nivel(migrated_driver, "DER-02") == pytest.approx(0.25)


@pytest.mark.asyncio
async def test_get_grafo_panel(migrated_driver: AsyncDriver) -> None:
    """Spec 01 §4.10: nodos con dominio y pendientes, aristas prerrequisito → dependiente."""
    repo = _repo(migrated_driver)
    await _set_mastery(migrated_driver, "DER-01", 0.8)
    assert isinstance(await repo.create_conversacion(_conv()), Success)
    assert isinstance(await repo.create_propuesta(_prop(cambios=[_cambio("DER-03")])), Success)

    res = await repo.get_grafo(ALUMNA_ID)
    assert isinstance(res, Success), res
    nodos = {n.codigo: n for n in res.unwrap().nodos}
    assert len(nodos) == 16
    assert nodos["DER-01"].nivel == 0.8
    assert nodos["DER-03"].pendiente is True
    assert nodos["DER-01"].pendiente is False
    assert nodos["LIM-01"].nivel is None
    assert "DER-01" in nodos["LIM-01"].dependientes
    assert all(n.bloque for n in nodos.values())
