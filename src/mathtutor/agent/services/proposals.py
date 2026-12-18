"""Servicio de aplicación del ciclo de vida de propuestas (spec 01 RN-05, RN-08, §4.8-4.9)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Failure, Result, Success

from mathtutor.core.clock import Clock
from mathtutor.domain.entities import BloqueConcepto
from mathtutor.domain.events import (
    PropuestaAprobada,
    PropuestaCreada,
    PropuestaDescartada,
    PropuestaRevertida,
)
from mathtutor.domain.memory import (
    ALUMNA_ID,
    CambioAAplicar,
    CambioPropuesto,
    Direccion,
    EdicionPropuesta,
    EstadoPropuesta,
    Intensidad,
    NivelEditado,
    PatronNuevo,
    Propuesta,
    TipoPropuesta,
)
from mathtutor.domain.proposals import (
    ProposalError,
    apply_edits,
    build_cambios_estado_curricular,
    build_cambios_observacion,
    compute_reversion,
)
from mathtutor.domain.rules import validate_proposal_transition
from mathtutor.graph.repositories import GraphError, MemoryRepository


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ServiceError(_Frozen):
    """Error de servicio con código estable para herramientas y HTTP."""

    code: Literal["NOT_FOUND", "CONFLICT", "INVALID", "GRAPH"]
    message: str
    codigos: list[str] = Field(default_factory=list)


class ProponerObservacionInput(_Frozen):
    """Entrada de la herramienta ``proponer_observacion`` (spec 03 §A8)."""

    resumen: str
    direccion: Direccion
    intensidad: Intensidad
    conceptos: Annotated[list[str], Field(min_length=1)]
    estimaciones_iniciales: list[NivelEditado] = Field(default_factory=list)
    patrones: list[str] = Field(default_factory=list)
    patrones_nuevos: list[PatronNuevo] = Field(default_factory=list)


class ProponerEstadoCurricularInput(_Frozen):
    """Entrada de la herramienta ``proponer_estado_curricular`` (spec 03 §A8)."""

    resumen: str
    bloque_actual: BloqueConcepto
    conceptos_introducidos: list[str]
    estimaciones_iniciales: list[NivelEditado] = Field(default_factory=list)


class ProponerPatronInput(_Frozen):
    """Entrada de la herramienta ``proponer_patron`` (spec 03 §A8)."""

    patron: PatronNuevo
    motivo: str


def _graph_error(e: GraphError) -> ServiceError:
    codigos = e.context.get("codigos")
    lista = [str(c) for c in codigos] if isinstance(codigos, list) else []
    code: Literal["NOT_FOUND", "CONFLICT", "GRAPH"]
    if e.code == "NOT_FOUND":
        code = "NOT_FOUND"
    elif e.code == "CONFLICT":
        code = "CONFLICT"
    else:
        code = "GRAPH"
    return ServiceError(code=code, message=e.message, codigos=lista)


def _invalid(message: str, codigos: list[str] | None = None) -> ServiceError:
    return ServiceError(code="INVALID", message=message, codigos=codigos or [])


def _proposal_error(e: ProposalError) -> ServiceError:
    return _invalid(e.message + (": " + ", ".join(e.codigos) if e.codigos else ""), e.codigos)


def _new_id() -> str:
    return uuid.uuid4().hex


def _cambio_dict(c: CambioPropuesto) -> dict[str, Any]:
    return c.model_dump(mode="json")


def evento_propuesta_creada(p: Propuesta, timestamp: datetime) -> PropuestaCreada:
    """Evento v2 ``PropuestaCreada`` (spec 01 §7) para ``p``."""
    return PropuestaCreada(
        trace_id=p.id,
        timestamp=timestamp,
        payload={
            "propuesta_id": p.id,
            "conversacion_id": p.conversacion_id,
            "tipo": p.tipo.value,
            "cambios": [_cambio_dict(c) for c in p.cambios],
            "patrones": list(p.patrones),
        },
    )


class ProposalService:
    """Crea, aprueba, descarta y revierte propuestas de memoria."""

    def __init__(self, repo: MemoryRepository, clock: Clock, alumna_id: str = ALUMNA_ID) -> None:
        self._repo = repo
        self._clock = clock
        self._alumna_id = alumna_id

    # ── Creación ────────────────────────────────────────────────────────────
    async def proponer_observacion(
        self, conversacion_id: str, texto_origen: str, entrada: ProponerObservacionInput
    ) -> Result[Propuesta, ServiceError]:
        """Crea una propuesta de observación con niveles RV-07."""
        valid = await self._validar_patrones(entrada.patrones, entrada.patrones_nuevos)
        if isinstance(valid, Failure):
            return valid
        niveles = await self._niveles(entrada.conceptos)
        if isinstance(niveles, Failure):
            return niveles
        built = build_cambios_observacion(
            entrada.conceptos,
            niveles.unwrap(),
            {e.concepto_codigo: e.nivel for e in entrada.estimaciones_iniciales},
            entrada.direccion,
            entrada.intensidad,
        )
        if isinstance(built, Failure):
            return Failure(_proposal_error(built.failure()))
        return await self._crear(
            conversacion_id,
            texto_origen,
            TipoPropuesta.OBSERVACION,
            entrada.resumen,
            cambios=built.unwrap(),
            direccion=entrada.direccion,
            intensidad=entrada.intensidad,
            patrones=entrada.patrones,
            patrones_nuevos=entrada.patrones_nuevos,
        )

    async def proponer_estado_curricular(
        self, conversacion_id: str, texto_origen: str, entrada: ProponerEstadoCurricularInput
    ) -> Result[Propuesta, ServiceError]:
        """Crea una propuesta de estado curricular (solo fija conceptos sin dominio)."""
        niveles = await self._niveles(entrada.conceptos_introducidos)
        if isinstance(niveles, Failure):
            return niveles
        built = build_cambios_estado_curricular(
            entrada.conceptos_introducidos,
            niveles.unwrap(),
            {e.concepto_codigo: e.nivel for e in entrada.estimaciones_iniciales},
        )
        if isinstance(built, Failure):
            return Failure(_proposal_error(built.failure()))
        return await self._crear(
            conversacion_id,
            texto_origen,
            TipoPropuesta.ESTADO_CURRICULAR,
            entrada.resumen,
            cambios=built.unwrap(),
            bloque_actual=entrada.bloque_actual.value,
        )

    async def proponer_patron(
        self, conversacion_id: str, texto_origen: str, entrada: ProponerPatronInput
    ) -> Result[Propuesta, ServiceError]:
        """Crea una propuesta de patrón de error nuevo."""
        valid = await self._validar_patrones([], [entrada.patron])
        if isinstance(valid, Failure):
            return valid
        niveles = await self._niveles([entrada.patron.concepto_codigo])
        if isinstance(niveles, Failure):
            return niveles
        return await self._crear(
            conversacion_id,
            texto_origen,
            TipoPropuesta.PATRON,
            entrada.motivo,
            patrones_nuevos=[entrada.patron],
        )

    # ── Resolución ──────────────────────────────────────────────────────────
    async def aprobar(
        self, propuesta_id: str, edicion: EdicionPropuesta | None
    ) -> Result[PropuestaAprobada, ServiceError]:
        """Aprueba (con edición opcional) una propuesta pendiente."""
        cargada = await self._cargar(propuesta_id, EstadoPropuesta.APROBADA)
        if isinstance(cargada, Failure):
            return cargada
        p = cargada.unwrap()
        editados: set[str] = set()
        if edicion is not None:
            editada = apply_edits(p, edicion)
            if isinstance(editada, Failure):
                return Failure(_proposal_error(editada.failure()))
            p = editada.unwrap()
            editados = {n.concepto_codigo for n in edicion.niveles}
        # Los niveles no editados llevan su paso RV-07: el repositorio lo reaplica sobre el
        # nivel real si otra aprobación lo cambió desde que se creó la propuesta (§4.8).
        recalculable = p.tipo == TipoPropuesta.OBSERVACION
        cambios: list[CambioAAplicar] = []
        for c in p.cambios:
            paso = recalculable and c.concepto_codigo not in editados
            cambios.append(
                CambioAAplicar(
                    cambio_id=_new_id(),
                    concepto_codigo=c.concepto_codigo,
                    nivel_nuevo=c.nivel_propuesto,
                    nivel_previsto=c.nivel_anterior,
                    direccion=p.direccion if paso else None,
                    intensidad=p.intensidad if paso else None,
                )
            )
        observacion_id = None if p.tipo == TipoPropuesta.PATRON else _new_id()
        res = await self._repo.approve_propuesta(
            p, self._alumna_id, observacion_id, cambios, self._clock.now()
        )
        if isinstance(res, Failure):
            return Failure(_graph_error(res.failure()))
        aplicados = res.unwrap()
        return Success(
            PropuestaAprobada(
                trace_id=p.id,
                timestamp=self._clock.now(),
                payload={
                    "propuesta_id": p.id,
                    "observacion_id": observacion_id,
                    "cambios": [
                        {
                            "cambio_id": c.cambio_id,
                            "concepto_codigo": c.concepto_codigo,
                            "nivel_anterior": c.nivel_anterior,
                            "nivel_nuevo": c.nivel_nuevo,
                        }
                        for c in aplicados
                    ],
                    "editada": p.editada,
                },
            )
        )

    async def descartar(self, propuesta_id: str) -> Result[PropuestaDescartada, ServiceError]:
        """Descarta una propuesta pendiente."""
        cargada = await self._cargar(propuesta_id, EstadoPropuesta.DESCARTADA)
        if isinstance(cargada, Failure):
            return cargada
        res = await self._repo.discard_propuesta(propuesta_id, self._clock.now())
        if isinstance(res, Failure):
            return Failure(_graph_error(res.failure()))
        return Success(
            PropuestaDescartada(
                trace_id=propuesta_id,
                timestamp=self._clock.now(),
                payload={"propuesta_id": propuesta_id},
            )
        )

    async def revertir(self, propuesta_id: str) -> Result[PropuestaRevertida, ServiceError]:
        """Revierte una propuesta aprobada; el repositorio calcula los niveles a restaurar."""
        cargada = await self._cargar(propuesta_id, EstadoPropuesta.REVERTIDA)
        if isinstance(cargada, Failure):
            return cargada
        # Vista previa (informativa) de los niveles que restaurará el repositorio.
        ctx = await self._repo.get_reversion_context(propuesta_id, self._alumna_id)
        if isinstance(ctx, Failure):
            return Failure(_graph_error(ctx.failure()))
        inversos = [
            {
                "concepto_codigo": c.concepto_codigo,
                "nivel_anterior": c.nivel_actual,
                "nivel_nuevo": compute_reversion(c),
            }
            for c in ctx.unwrap()
        ]
        res = await self._repo.revert_propuesta(propuesta_id, self._alumna_id, self._clock.now())
        if isinstance(res, Failure):
            return Failure(_graph_error(res.failure()))
        return Success(
            PropuestaRevertida(
                trace_id=propuesta_id,
                timestamp=self._clock.now(),
                payload={"propuesta_id": propuesta_id, "cambios_inversos": inversos},
            )
        )

    # ── Internos ────────────────────────────────────────────────────────────
    async def _cargar(
        self, propuesta_id: str, destino: EstadoPropuesta
    ) -> Result[Propuesta, ServiceError]:
        got = await self._repo.get_propuesta(propuesta_id)
        if isinstance(got, Failure):
            return Failure(_graph_error(got.failure()))
        p = got.unwrap()
        transicion = validate_proposal_transition(p.estado, destino)
        if isinstance(transicion, Failure):
            return Failure(
                ServiceError(
                    code="CONFLICT",
                    message=f"Propuesta {propuesta_id} en estado {p.estado.value}: "
                    f"no puede pasar a {destino.value}",
                )
            )
        return Success(p)

    async def _niveles(self, conceptos: list[str]) -> Result[dict[str, float | None], ServiceError]:
        res = await self._repo.get_niveles(self._alumna_id, list(dict.fromkeys(conceptos)))
        if isinstance(res, Failure):
            e = res.failure()
            if e.code == "NOT_FOUND":
                s = _graph_error(e)
                return Failure(
                    _invalid("Conceptos inexistentes: " + ", ".join(s.codigos), s.codigos)
                )
            return Failure(_graph_error(e))
        return Success(res.unwrap())

    async def _validar_patrones(
        self, referidos: list[str], nuevos: list[PatronNuevo]
    ) -> Result[None, ServiceError]:
        codigos_nuevos = [n.codigo for n in nuevos]
        todos = [*referidos, *codigos_nuevos]
        duplicados = sorted({c for c in todos if todos.count(c) > 1})
        if duplicados:
            return Failure(_invalid("Patrones duplicados: " + ", ".join(duplicados), duplicados))
        if not todos:
            return Success(None)
        res = await self._repo.existing_patrones(todos)
        if isinstance(res, Failure):
            return Failure(_graph_error(res.failure()))
        existentes = res.unwrap()
        faltan = [c for c in referidos if c not in existentes]
        if faltan:
            return Failure(_invalid("Patrones inexistentes: " + ", ".join(faltan), faltan))
        repetidos = [c for c in codigos_nuevos if c in existentes]
        if repetidos:
            return Failure(_invalid("Patrones ya existentes: " + ", ".join(repetidos), repetidos))
        conceptos = list(dict.fromkeys(n.concepto_codigo for n in nuevos))
        if conceptos:
            niveles = await self._niveles(conceptos)
            if isinstance(niveles, Failure):
                return Failure(niveles.failure())
        return Success(None)

    async def _crear(
        self,
        conversacion_id: str,
        texto_origen: str,
        tipo: TipoPropuesta,
        resumen: str,
        *,
        cambios: list[CambioPropuesto] | None = None,
        direccion: Direccion | None = None,
        intensidad: Intensidad | None = None,
        patrones: list[str] | None = None,
        patrones_nuevos: list[PatronNuevo] | None = None,
        bloque_actual: str | None = None,
    ) -> Result[Propuesta, ServiceError]:
        p = Propuesta(
            id=_new_id(),
            conversacion_id=conversacion_id,
            tipo=tipo,
            estado=EstadoPropuesta.PENDIENTE,
            texto_origen=texto_origen,
            resumen=resumen,
            direccion=direccion,
            intensidad=intensidad,
            cambios=cambios or [],
            patrones=patrones or [],
            patrones_nuevos=patrones_nuevos or [],
            bloque_actual=bloque_actual,
            created_at=self._clock.now(),
        )
        res = await self._repo.create_propuesta(p)
        if isinstance(res, Failure):
            return Failure(_graph_error(res.failure()))
        return Success(res.unwrap())
