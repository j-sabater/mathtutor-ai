"""Tests unitarios de ProposalService (spec 01 RN-05/RN-08, §4.8-4.9, §7)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from returns.result import Failure, Success
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.services.proposals import (
    ProponerEstadoCurricularInput,
    ProponerObservacionInput,
    ProponerPatronInput,
    ProposalService,
    ServiceError,
    evento_propuesta_creada,
)
from mathtutor.core.clock import FixedClock
from mathtutor.domain.entities import BloqueConcepto
from mathtutor.domain.events import (
    PropuestaAprobada,
    PropuestaCreada,
    PropuestaDescartada,
    PropuestaRevertida,
)
from mathtutor.domain.memory import (
    Conversacion,
    Direccion,
    EdicionPropuesta,
    EstadoPropuesta,
    Intensidad,
    NivelEditado,
    PatronNuevo,
    Propuesta,
)

pytestmark = pytest.mark.unit

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
CONV = "conv-1"


def _patron(codigo: str = "ERR-NUEVO-1") -> PatronNuevo:
    return PatronNuevo(
        codigo=codigo,
        nombre="Nombre",
        descripcion="Desc",
        concepto_codigo="DER-03",
        severidad=2,
    )


@pytest.fixture
def repo() -> InMemoryMemoryRepository:
    r = InMemoryMemoryRepository()
    r.add_concepto("DER-03", "Regla de la cadena", nivel=0.6)
    r.add_concepto("DER-04", "Derivada del cociente")
    r.add_patron("ERR-EXISTE", "DER-03")
    r.conversaciones[CONV] = Conversacion(
        id=CONV, titulo="t", estado="activa", created_at=AHORA, updated_at=AHORA
    )
    return r


@pytest.fixture
def svc(repo: InMemoryMemoryRepository) -> ProposalService:
    return ProposalService(repo, FixedClock(AHORA))


def _obs(**kw: object) -> ProponerObservacionInput:
    base: dict[str, object] = {
        "resumen": "Falla la cadena",
        "direccion": Direccion.DIFICULTAD,
        "intensidad": Intensidad.MODERADA,
        "conceptos": ["DER-03"],
    }
    base.update(kw)
    return ProponerObservacionInput.model_validate(base)


async def _crear(svc: ProposalService, **kw: object) -> Propuesta:
    r = await svc.proponer_observacion(CONV, "texto", _obs(**kw))
    assert isinstance(r, Success), r
    return r.unwrap()


@pytest.mark.asyncio
async def test_proponer_observacion_pendiente_with_rv07_level(svc: ProposalService) -> None:
    p = await _crear(svc)
    assert p.estado == EstadoPropuesta.PENDIENTE
    assert p.cambios[0].nivel_anterior == 0.6
    assert p.cambios[0].nivel_propuesto == pytest.approx(0.45)
    assert p.created_at == AHORA


@pytest.mark.asyncio
async def test_proponer_observacion_unknown_concept_invalid(svc: ProposalService) -> None:
    r = await svc.proponer_observacion(CONV, "t", _obs(conceptos=["XXX-99"]))
    err = r.failure()
    assert isinstance(err, ServiceError)
    assert err.code == "INVALID"
    assert err.codigos == ["XXX-99"]


@pytest.mark.asyncio
async def test_proponer_observacion_unknown_pattern_invalid(svc: ProposalService) -> None:
    r = await svc.proponer_observacion(CONV, "t", _obs(patrones=["ERR-NOPE"]))
    assert r.failure().code == "INVALID"
    assert r.failure().codigos == ["ERR-NOPE"]


@pytest.mark.asyncio
async def test_proponer_observacion_missing_estimate_names_concept(svc: ProposalService) -> None:
    r = await svc.proponer_observacion(CONV, "t", _obs(conceptos=["DER-04"]))
    assert r.failure().code == "INVALID"
    assert "DER-04" in r.failure().message or r.failure().codigos == ["DER-04"]


@pytest.mark.asyncio
async def test_proponer_observacion_estimate_out_of_bounds(svc: ProposalService) -> None:
    est = [NivelEditado(concepto_codigo="DER-04", nivel=1.5)]
    r = await svc.proponer_observacion(
        CONV, "t", _obs(conceptos=["DER-04"], estimaciones_iniciales=est)
    )
    assert r.failure().code == "INVALID"


@pytest.mark.asyncio
async def test_proponer_observacion_with_estimate_ok(svc: ProposalService) -> None:
    est = [NivelEditado(concepto_codigo="DER-04", nivel=0.5)]
    p = await _crear(svc, conceptos=["DER-04"], estimaciones_iniciales=est)
    assert p.cambios[0].estimacion_inicial == 0.5


@pytest.mark.asyncio
async def test_proponer_observacion_existing_new_pattern_code_invalid(
    svc: ProposalService,
) -> None:
    r = await svc.proponer_observacion(CONV, "t", _obs(patrones_nuevos=[_patron("ERR-EXISTE")]))
    assert r.failure().code == "INVALID"
    assert r.failure().codigos == ["ERR-EXISTE"]


@pytest.mark.asyncio
async def test_proponer_observacion_emits_created_event(svc: ProposalService) -> None:
    p = await _crear(svc, patrones=["ERR-EXISTE"])
    ev = evento_propuesta_creada(p, AHORA)
    assert isinstance(ev, PropuestaCreada)
    assert ev.timestamp == AHORA
    assert set(ev.payload) == {"propuesta_id", "conversacion_id", "tipo", "cambios", "patrones"}
    assert ev.payload["propuesta_id"] == p.id
    assert ev.payload["patrones"] == ["ERR-EXISTE"]


@pytest.mark.asyncio
async def test_proponer_estado_curricular_only_unknown_levels(svc: ProposalService) -> None:
    entrada = ProponerEstadoCurricularInput(
        resumen="Empieza derivadas",
        bloque_actual=BloqueConcepto.DERIVADAS,
        conceptos_introducidos=["DER-03", "DER-04"],
        estimaciones_iniciales=[NivelEditado(concepto_codigo="DER-04", nivel=0.3)],
    )
    r = await svc.proponer_estado_curricular(CONV, "t", entrada)
    p = r.unwrap()
    assert [c.concepto_codigo for c in p.cambios] == ["DER-04"]
    assert p.bloque_actual == BloqueConcepto.DERIVADAS.value


@pytest.mark.asyncio
async def test_proponer_patron(svc: ProposalService) -> None:
    r = await svc.proponer_patron(
        CONV, "t", ProponerPatronInput(patron=_patron(), motivo="se repite")
    )
    p = r.unwrap()
    assert p.patrones_nuevos[0].codigo == "ERR-NUEVO-1"
    assert p.cambios == []


@pytest.mark.asyncio
async def test_proponer_patron_existing_code_invalid(svc: ProposalService) -> None:
    r = await svc.proponer_patron(
        CONV, "t", ProponerPatronInput(patron=_patron("ERR-EXISTE"), motivo="m")
    )
    assert r.failure().code == "INVALID"


@pytest.mark.asyncio
async def test_proponer_unknown_conversation_not_found(svc: ProposalService) -> None:
    r = await svc.proponer_observacion("nope", "t", _obs())
    assert r.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_aprobar_with_edit_applies_level_and_marks_edited(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc)
    ed = EdicionPropuesta(niveles=[NivelEditado(concepto_codigo="DER-03", nivel=0.5)])
    r = await svc.aprobar(p.id, ed)
    ev = r.unwrap()
    assert isinstance(ev, PropuestaAprobada)
    assert repo.niveles["DER-03"] == 0.5
    assert ev.payload["editada"] is True
    assert set(ev.payload) == {"propuesta_id", "observacion_id", "cambios", "editada"}
    assert ev.payload["cambios"][0]["nivel_nuevo"] == 0.5
    assert repo.propuestas[p.id].estado == EstadoPropuesta.APROBADA
    assert ev.payload["observacion_id"] in repo.observaciones


@pytest.mark.asyncio
async def test_aprobar_invalid_edit_is_invalid(svc: ProposalService) -> None:
    p = await _crear(svc)
    ed = EdicionPropuesta(niveles=[NivelEditado(concepto_codigo="DER-99", nivel=0.5)])
    r = await svc.aprobar(p.id, ed)
    assert r.failure().code == "INVALID"


@pytest.mark.asyncio
async def test_aprobar_patron_proposal_has_no_observation(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = (
        await svc.proponer_patron(CONV, "t", ProponerPatronInput(patron=_patron(), motivo="m"))
    ).unwrap()
    ev = (await svc.aprobar(p.id, None)).unwrap()
    assert ev.payload["observacion_id"] is None
    assert "ERR-NUEVO-1" in repo.patrones
    assert repo.observaciones == {}


@pytest.mark.asyncio
async def test_aprobar_non_pending_conflict(svc: ProposalService) -> None:
    p = await _crear(svc)
    assert isinstance(await svc.descartar(p.id), Success)
    r = await svc.aprobar(p.id, None)
    assert r.failure().code == "CONFLICT"


@pytest.mark.asyncio
async def test_aprobar_unknown_not_found(svc: ProposalService) -> None:
    r = await svc.aprobar("nope", None)
    assert r.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_descartar_event_and_state(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc)
    ev = (await svc.descartar(p.id)).unwrap()
    assert isinstance(ev, PropuestaDescartada)
    assert ev.payload == {"propuesta_id": p.id}
    assert repo.propuestas[p.id].estado == EstadoPropuesta.DESCARTADA
    assert (await svc.descartar(p.id)).failure().code == "CONFLICT"


@pytest.mark.asyncio
async def test_revertir_pending_conflict_without_touching_repo(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc)
    r = await svc.revertir(p.id)
    assert r.failure().code == "CONFLICT"
    assert repo.propuestas[p.id].estado == EstadoPropuesta.PENDIENTE


@pytest.mark.asyncio
async def test_revertir_restores_level_end_to_end(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc)
    await svc.aprobar(p.id, None)
    assert repo.niveles["DER-03"] == pytest.approx(0.45)
    ev = (await svc.revertir(p.id)).unwrap()
    assert isinstance(ev, PropuestaRevertida)
    assert repo.niveles["DER-03"] == pytest.approx(0.6)
    assert set(ev.payload) == {"propuesta_id", "cambios_inversos"}
    assert ev.payload["cambios_inversos"][0]["nivel_nuevo"] == pytest.approx(0.6)
    assert repo.propuestas[p.id].estado == EstadoPropuesta.REVERTIDA


@pytest.mark.asyncio
async def test_revertir_removes_level_when_concept_had_none(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    est = [NivelEditado(concepto_codigo="DER-04", nivel=0.5)]
    p = await _crear(svc, conceptos=["DER-04"], estimaciones_iniciales=est)
    await svc.aprobar(p.id, None)
    assert "DER-04" in repo.niveles
    await svc.revertir(p.id)
    assert "DER-04" not in repo.niveles


@pytest.mark.asyncio
async def test_revertir_pattern_in_use_conflict(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    pp = (
        await svc.proponer_patron(CONV, "t", ProponerPatronInput(patron=_patron(), motivo="m"))
    ).unwrap()
    await svc.aprobar(pp.id, None)
    po = await _crear(svc, patrones=["ERR-NUEVO-1"])
    await svc.aprobar(po.id, None)
    assert (await svc.revertir(pp.id)).failure().code == "CONFLICT"
    assert "ERR-NUEVO-1" in repo.patrones


@pytest.mark.asyncio
async def test_revertir_pattern_unused_deletes_it(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    pp = (
        await svc.proponer_patron(CONV, "t", ProponerPatronInput(patron=_patron(), motivo="m"))
    ).unwrap()
    await svc.aprobar(pp.id, None)
    assert isinstance(await svc.revertir(pp.id), Success)
    assert "ERR-NUEVO-1" not in repo.patrones


@pytest.mark.asyncio
async def test_graph_db_error_maps_to_graph(
    svc: ProposalService, repo: InMemoryMemoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mathtutor.graph.repositories import GraphError

    async def boom(*_a: object, **_k: object) -> Failure[GraphError]:
        return Failure(GraphError(code="DB_ERROR", message="x", operation="o"))

    monkeypatch.setattr(repo, "get_propuesta", boom)
    r = await svc.aprobar("x", None)
    assert r.failure().code == "GRAPH"


@pytest.mark.asyncio
async def test_proponer_observacion_new_pattern_unknown_concept_invalid(
    svc: ProposalService,
) -> None:
    mal = _patron().model_copy(update={"concepto_codigo": "XXX-99"})
    r = await svc.proponer_observacion(CONV, "t", _obs(patrones_nuevos=[mal]))
    assert r.failure().code == "INVALID"
    assert r.failure().codigos == ["XXX-99"]


@pytest.mark.asyncio
async def test_proponer_duplicate_pattern_codes_invalid(svc: ProposalService) -> None:
    r = await svc.proponer_observacion(CONV, "t", _obs(patrones_nuevos=[_patron(), _patron()]))
    assert r.failure().code == "INVALID"
    assert r.failure().codigos == ["ERR-NUEVO-1"]
    r2 = await svc.proponer_observacion(CONV, "t", _obs(patrones=["ERR-EXISTE", "ERR-EXISTE"]))
    assert r2.failure().code == "INVALID"
    r3 = await svc.proponer_observacion(
        CONV, "t", _obs(patrones=["ERR-NUEVO-1"], patrones_nuevos=[_patron()])
    )
    assert r3.failure().code == "INVALID"


@pytest.mark.asyncio
async def test_fake_approve_is_all_or_nothing(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc, patrones_nuevos=[_patron()])
    repo.propuestas[p.id] = p.model_copy(update={"patrones": ["ERR-NOPE"]})
    r = await svc.aprobar(p.id, None)
    assert r.failure().code == "NOT_FOUND"
    assert "ERR-NUEVO-1" not in repo.patrones
    assert repo.propuestas[p.id].estado == EstadoPropuesta.PENDIENTE


@pytest.mark.asyncio
async def test_fake_revert_observation_keeps_new_patterns(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p = await _crear(svc, patrones_nuevos=[_patron()])
    await svc.aprobar(p.id, None)
    assert isinstance(await svc.revertir(p.id), Success)
    assert "ERR-NUEVO-1" in repo.patrones


@pytest.mark.asyncio
async def test_aprobar_two_pending_on_same_concept_applies_both_steps(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p1 = await _crear(svc)
    p2 = await _crear(svc)
    assert p1.cambios[0].nivel_propuesto == p2.cambios[0].nivel_propuesto == pytest.approx(0.45)

    await svc.aprobar(p1.id, None)
    ev = (await svc.aprobar(p2.id, None)).unwrap()

    assert repo.niveles["DER-03"] == pytest.approx(0.30)
    cambio = ev.payload["cambios"][0]
    assert cambio["nivel_anterior"] == pytest.approx(0.45)
    assert cambio["nivel_nuevo"] == pytest.approx(0.30)
    guardada = repo.propuestas[p2.id].cambios[0]
    assert guardada.nivel_anterior == pytest.approx(0.45)
    assert guardada.nivel_propuesto == pytest.approx(0.30)
    # La reversión de la primera sigue siendo por delta.
    assert isinstance(await svc.revertir(p1.id), Success)
    assert repo.niveles["DER-03"] == pytest.approx(0.45)


@pytest.mark.asyncio
async def test_aprobar_edited_level_is_kept_after_other_approval(
    svc: ProposalService, repo: InMemoryMemoryRepository
) -> None:
    p1 = await _crear(svc)
    p2 = await _crear(svc)
    await svc.aprobar(p1.id, None)
    ed = EdicionPropuesta(niveles=[NivelEditado(concepto_codigo="DER-03", nivel=0.5)])

    ev = (await svc.aprobar(p2.id, ed)).unwrap()

    assert repo.niveles["DER-03"] == 0.5
    assert ev.payload["cambios"][0]["nivel_anterior"] == pytest.approx(0.45)
    assert ev.payload["cambios"][0]["nivel_nuevo"] == 0.5
