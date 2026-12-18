"""Herramientas que el modelo conversacional puede invocar (spec 03 §A8, spec 02 A3).

Lectura de memoria aprobada y creación de propuestas. ``texto_origen`` y ``conversacion_id``
los rellena el servidor (``ToolContext``); el modelo nunca los escribe.

Esquemas estrictos: ``to_tool_specs`` fuerza ``additionalProperties: false`` en todo objeto
(incluidos ``$defs``; un objeto sin propiedades recibe ``properties: {}``) y lista **todas** las
propiedades en ``required``; las que tienen valor por defecto pasan a admitir ``null``.
``run_tool`` descarta esos ``null`` antes de validar con el modelo Pydantic original.
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.agent.services.proposals import (
    ProponerEstadoCurricularInput,
    ProponerObservacionInput,
    ProponerPatronInput,
    ProposalService,
    ServiceError,
)
from mathtutor.domain.memory import (
    ALUMNA_ID,
    ConceptoCoincidencia,
    ObservacionResumen,
    PatronResumen,
    Propuesta,
)
from mathtutor.graph.repositories import GraphError, MemoryRepository
from mathtutor.llm.protocol import ToolCall, ToolSpec

logger = structlog.get_logger(__name__)

_MAX_CONCEPTOS = 5
_MAX_OBS_ESTADO = 10
_MAX_OBS_VECINDARIO = 5
_MAX_DOCS_VECINDARIO = 3
_MAX_PATRONES = 20


class ToolFailure(BaseModel):
    """Error de herramienta con código estable."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str


class ToolContext(BaseModel):
    """Contexto fijado por el servidor para cada llamada."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    conversacion_id: str
    texto_origen: str


class ToolOutcome(BaseModel):
    """Resultado serializable devuelto al modelo."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    ok: bool
    data: dict[str, Any]
    propuesta_id: str | None = None


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SinEntrada(_Frozen):
    """Herramienta sin argumentos."""


class BuscarConceptoInput(_Frozen):
    """Texto libre para localizar conceptos del currículo."""

    texto: str


class VecindarioInput(_Frozen):
    """Código del concepto cuyo vecindario se consulta."""

    codigo: str


class HistorialInput(_Frozen):
    """Filtros del historial de observaciones aprobadas."""

    codigo: str | None = None
    desde: date | None = None
    limite: int = 20


class BuscarPatronesInput(_Frozen):
    """Filtros de búsqueda de patrones de error."""

    texto: str | None = None
    concepto: str | None = None


class ConceptosOutput(_Frozen):
    resultados: list[ConceptoCoincidencia]


class ObservacionesOutput(_Frozen):
    resultados: list[ObservacionResumen]


class PatronesOutput(_Frozen):
    resultados: list[PatronResumen]


class PropuestaCreadaOutput(_Frozen):
    propuesta_id: str


Handler = Callable[[Any, ToolContext], Awaitable[Result[BaseModel, ToolFailure]]]


@dataclass(frozen=True)
class ToolDefinition:
    """Herramienta expuesta al modelo."""

    name: str
    description: str
    etiqueta: str
    input_model: type[BaseModel]
    handler: Handler


def _graph_failure(e: GraphError) -> ToolFailure:
    return ToolFailure(code=e.code, message=e.message)


def _service_failure(e: ServiceError) -> ToolFailure:
    return ToolFailure(code=e.code, message=e.message)


def _propuesta_ok(res: Result[Propuesta, ServiceError]) -> Result[BaseModel, ToolFailure]:
    if isinstance(res, Failure):
        return Failure(_service_failure(res.failure()))
    return Success(PropuestaCreadaOutput(propuesta_id=res.unwrap().id))


def build_tools(
    memory: MemoryRepository, proposals: ProposalService, alumna_id: str = ALUMNA_ID
) -> list[ToolDefinition]:
    """Construye las herramientas en el orden de spec 03 §A8."""

    async def estado_alumna(_: Any, __: ToolContext) -> Result[BaseModel, ToolFailure]:
        res = await memory.get_estado_alumna(alumna_id, _MAX_OBS_ESTADO)
        if isinstance(res, Failure):
            return Failure(_graph_failure(res.failure()))
        return Success(res.unwrap())

    async def buscar_concepto(
        inp: BuscarConceptoInput, _: ToolContext
    ) -> Result[BaseModel, ToolFailure]:
        res = await memory.buscar_conceptos(inp.texto, _MAX_CONCEPTOS)
        if isinstance(res, Failure):
            return Failure(_graph_failure(res.failure()))
        return Success(ConceptosOutput(resultados=res.unwrap()[:_MAX_CONCEPTOS]))

    async def vecindario(inp: VecindarioInput, _: ToolContext) -> Result[BaseModel, ToolFailure]:
        res = await memory.get_vecindario(
            inp.codigo, alumna_id, _MAX_OBS_VECINDARIO, _MAX_DOCS_VECINDARIO
        )
        if isinstance(res, Failure):
            return Failure(_graph_failure(res.failure()))
        return Success(res.unwrap())

    async def historial(inp: HistorialInput, _: ToolContext) -> Result[BaseModel, ToolFailure]:
        desde = datetime.combine(inp.desde, time.min, tzinfo=UTC) if inp.desde else None
        res = await memory.get_historial(inp.codigo, desde, max(1, min(inp.limite, 100)))
        if isinstance(res, Failure):
            return Failure(_graph_failure(res.failure()))
        return Success(ObservacionesOutput(resultados=res.unwrap()))

    async def patrones(inp: BuscarPatronesInput, _: ToolContext) -> Result[BaseModel, ToolFailure]:
        res = await memory.buscar_patrones(inp.texto, inp.concepto, _MAX_PATRONES)
        if isinstance(res, Failure):
            return Failure(_graph_failure(res.failure()))
        return Success(PatronesOutput(resultados=res.unwrap()))

    async def proponer_observacion(
        inp: ProponerObservacionInput, ctx: ToolContext
    ) -> Result[BaseModel, ToolFailure]:
        return _propuesta_ok(
            await proposals.proponer_observacion(ctx.conversacion_id, ctx.texto_origen, inp)
        )

    async def proponer_estado(
        inp: ProponerEstadoCurricularInput, ctx: ToolContext
    ) -> Result[BaseModel, ToolFailure]:
        return _propuesta_ok(
            await proposals.proponer_estado_curricular(ctx.conversacion_id, ctx.texto_origen, inp)
        )

    async def proponer_patron(
        inp: ProponerPatronInput, ctx: ToolContext
    ) -> Result[BaseModel, ToolFailure]:
        return _propuesta_ok(
            await proposals.proponer_patron(ctx.conversacion_id, ctx.texto_origen, inp)
        )

    lectura = "Consultando memoria…"
    creacion = "Creando propuesta…"
    return [
        ToolDefinition(
            "estado_alumna",
            "Estado actual de la alumna: bloque, niveles por concepto, propuestas pendientes "
            "y últimas observaciones aprobadas.",
            lectura,
            SinEntrada,
            estado_alumna,
        ),
        ToolDefinition(
            "buscar_concepto",
            "Busca conceptos del currículo por texto libre (máximo 5 resultados).",
            lectura,
            BuscarConceptoInput,
            buscar_concepto,
        ),
        ToolDefinition(
            "vecindario_concepto",
            "Nivel, prerrequisitos, observaciones y documentos de un concepto.",
            lectura,
            VecindarioInput,
            vecindario,
        ),
        ToolDefinition(
            "historial_observaciones",
            "Historial de observaciones aprobadas, filtrable por concepto y fecha.",
            lectura,
            HistorialInput,
            historial,
        ),
        ToolDefinition(
            "buscar_patrones",
            "Busca patrones de error conocidos por texto y/o concepto.",
            lectura,
            BuscarPatronesInput,
            patrones,
        ),
        ToolDefinition(
            "proponer_observacion",
            "Propone una observación sobre la alumna. El tutor debe aprobarla; el servidor "
            "calcula los niveles. Exige estimación inicial para conceptos sin nivel.",
            creacion,
            ProponerObservacionInput,
            proponer_observacion,
        ),
        ToolDefinition(
            "proponer_estado_curricular",
            "Propone el estado curricular (bloque actual y conceptos ya introducidos).",
            creacion,
            ProponerEstadoCurricularInput,
            proponer_estado,
        ),
        ToolDefinition(
            "proponer_patron",
            "Propone un patrón de error nuevo para el catálogo.",
            creacion,
            ProponerPatronInput,
            proponer_patron,
        ),
    ]


def _strictify(node: Any) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" and not isinstance(node.get("properties"), dict):
            # Los proveedores estrictos exigen ``properties`` y ``required`` en todo objeto.
            node["properties"] = {}
        props = node.get("properties")
        if isinstance(props, dict):
            originales = set(node.get("required", []))
            for nombre, sub in props.items():
                if nombre not in originales and isinstance(sub, dict):
                    sub.pop("default", None)
                    ramas = sub.get("anyOf")
                    if not (isinstance(ramas, list) and {"type": "null"} in ramas):
                        resto = {k: v for k, v in sub.items() if k not in ("title", "description")}
                        props[nombre] = {
                            "anyOf": [resto, {"type": "null"}],
                            **{k: v for k, v in sub.items() if k in ("title", "description")},
                        }
            node["required"] = list(props)
        if "properties" in node or node.get("type") == "object":
            node["additionalProperties"] = False
        for v in node.values():
            _strictify(v)
    elif isinstance(node, list):
        for v in node:
            _strictify(v)


def to_tool_specs(defs: list[ToolDefinition]) -> list[ToolSpec]:
    """Esquemas estrictos para el modelo (todo en ``required``; opcionales admiten ``null``)."""
    specs: list[ToolSpec] = []
    for d in defs:
        schema = copy.deepcopy(d.input_model.model_json_schema())
        _strictify(schema)
        specs.append(ToolSpec(name=d.name, description=d.description, input_schema=schema))
    return specs


def _resolve(schema: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if isinstance(ref, str):
        resolved = defs.get(ref.rsplit("/", 1)[-1])
        if isinstance(resolved, dict):
            return resolved
    ramas = schema.get("anyOf")
    if isinstance(ramas, list):
        for r in ramas:
            if isinstance(r, dict) and r.get("type") != "null":
                return _resolve(r, defs)
    return schema


def _drop_nulls(value: Any, schema: dict[str, Any], defs: dict[str, Any]) -> Any:
    """Quita ``null`` en propiedades no obligatorias (el modelo las envía por ser estricto)."""
    sch = _resolve(schema, defs)
    if isinstance(value, dict):
        props = sch.get("properties", {})
        requeridas = set(sch.get("required", []))
        out: dict[str, Any] = {}
        for k, v in value.items():
            if v is None and k in props and k not in requeridas:
                continue
            out[k] = _drop_nulls(v, props[k], defs) if k in props else v
        return out
    if isinstance(value, list):
        items = sch.get("items")
        if isinstance(items, dict):
            return [_drop_nulls(v, items, defs) for v in value]
    return value


def _fail(code: str, message: str) -> ToolOutcome:
    return ToolOutcome(ok=False, data={"code": code, "message": message})


def _describe(e: ValidationError) -> str:
    partes: list[str] = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(raíz)"
        partes.append(f"'{loc}': {err['msg']}")
    return "; ".join(partes)


async def run_tool(
    defs: Mapping[str, ToolDefinition], call: ToolCall, ctx: ToolContext
) -> ToolOutcome:
    """Valida los argumentos y ejecuta la herramienta; nunca lanza por errores del modelo."""
    d = defs.get(call.name)
    if d is None:
        return _fail("UNKNOWN_TOOL", f"Herramienta desconocida: {call.name}.")
    if "__invalid_json__" in call.input:
        return _fail(
            "INVALID_ARGUMENTS",
            f"Los argumentos de {call.name} no son JSON válido; reenvía la llamada.",
        )
    schema = d.input_model.model_json_schema()
    limpio = _drop_nulls(call.input, schema, schema.get("$defs", {}))
    try:
        entrada = d.input_model.model_validate(limpio)
    except ValidationError as e:
        return _fail(
            "INVALID_ARGUMENTS",
            f"Argumentos inválidos para {call.name}. Campos incorrectos: {_describe(e)}.",
        )
    res = await d.handler(entrada, ctx)
    if isinstance(res, Failure):
        f = res.failure()
        logger.info("tool_failed", tool=call.name, code=f.code)
        return _fail(f.code, f.message)
    out = res.unwrap()
    data = out.model_dump(mode="json")
    pid = data.get("propuesta_id") if isinstance(data.get("propuesta_id"), str) else None
    return ToolOutcome(ok=True, data=data, propuesta_id=pid)
