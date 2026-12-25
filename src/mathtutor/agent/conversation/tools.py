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
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Annotated, Any, Protocol

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.json_schema import SkipJsonSchema
from returns.result import Failure, Result, Success

from mathtutor.agent.services.proposals import (
    ProponerEstadoCurricularInput,
    ProponerObservacionInput,
    ProponerPatronInput,
    ProposalService,
    ServiceError,
)
from mathtutor.documents.generation import (
    Bloques,
    Encargo,
    GenerationError,
    Progreso,
    ResultadoGeneracion,
)
from mathtutor.documents.models import TipoDocumento
from mathtutor.domain.memory import (
    ALUMNA_ID,
    MAX_EJERCICIOS,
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
    """Error de herramienta con código estable (``tex_id`` solo en ``COMPILE``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    tex_id: str | None = None
    log: str = ""  # solo para la tarjeta de la UI; nunca llega al modelo


EmitFn = Callable[[str, dict[str, Any]], None]


class ToolContext(BaseModel):
    """Contexto fijado por el servidor para cada llamada.

    ``emitir`` publica un evento del stream del turno (``tool.progress``, ``document.created``);
    es ``None`` fuera de un turno (tests, CLI sin bus).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    conversacion_id: str
    texto_origen: str
    tool_call_id: str = ""
    emitir: SkipJsonSchema[EmitFn | None] = Field(default=None, exclude=True)


class ToolOutcome(BaseModel):
    """Resultado serializable devuelto al modelo."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    ok: bool
    data: dict[str, Any]
    propuesta_id: str | None = None
    log: str = ""  # diagnóstico para la tarjeta (UI); no forma parte de ``data``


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


class GenerarDocumentoInput(_Frozen):
    """Encargo de un documento PDF (spec 03 §A8)."""

    tipo: TipoDocumento
    encargo: Annotated[str, Field(min_length=1)]
    conceptos: Annotated[list[str], Field(min_length=1)]
    patrones: list[str] = Field(default_factory=list)
    n_ejercicios: Annotated[int, Field(ge=1, le=MAX_EJERCICIOS)] | None = None
    bloques: Annotated[
        Bloques,
        Field(
            description="Solo si el tutor pide varios grupos de ejercicios en un mensaje: uno por "
            "grupo, en su orden. Salen en un único documento."
        ),
    ] = Field(default_factory=list)


class DocumentoCreadoOutput(_Frozen):
    """Lo que ve el modelo: sin rutas ni logs; la tarjeta la lleva el evento."""

    documento_id: str
    resumen: str
    verificados: int
    descartados: list[str]


class DocumentGenerator(Protocol):
    """Subflujo de generación (``DocumentGeneration``)."""

    async def run(
        self, encargo: Encargo, conversacion_id: str, on_progress: Progreso
    ) -> Result[ResultadoGeneracion, GenerationError]: ...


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


_ETIQUETA_DOCUMENTO = "Generando documento…"
_MAX_DESCARTADOS = 10
_MAX_MOTIVO = 200
_MAX_LOG_TARJETA = 4000

_MENSAJES_DOCUMENTO: dict[str, str] = {
    "NO_FOLDER": (
        "No hay una carpeta de documentos válida. Dile al tutor que elija una carpeta de "
        "documentos en Ajustes y vuelva a pedirlo."
    ),
    "LLM": "El modelo no pudo producir el documento; el tutor puede reintentarlo.",
    "STORE": "No se pudieron guardar los archivos del documento; no se ha creado nada.",
    "GRAPH": "No se pudo registrar el documento en la memoria; no se ha creado nada.",
}


def _limpiar_log(log: str) -> str:
    """Cola del log sin rutas absolutas del equipo (carpeta temporal y del usuario)."""
    texto = log[-_MAX_LOG_TARJETA:]
    for ruta, marca in ((tempfile.gettempdir(), "<tmp>"), (str(Path.home()), "<home>")):
        for variante in {ruta, ruta.replace("\\", "/")}:
            if variante and variante not in ("/", "."):
                texto = texto.replace(variante, marca)
    return texto


def _fallo_documento(e: GenerationError) -> ToolFailure:
    """Mensaje corto y sin rutas ni logs; el log completo queda en ``GenerationError.log``."""
    if e.code == "COMPILE":
        if "NOT_INSTALLED" in e.message:
            msg = "Tectonic no está instalado o no se encuentra; no se pudo generar el PDF."
        elif "TIMEOUT" in e.message:
            msg = "Tectonic tardó demasiado compilando el PDF y se canceló."
        else:
            msg = e.message
        if e.tex_id:
            msg += " El .tex quedó guardado para revisarlo."
        return ToolFailure(code="COMPILE", message=msg, tex_id=e.tex_id, log=_limpiar_log(e.log))
    if e.code in ("ALL_DISCARDED", "INVALID"):  # INVALID nombra los códigos que corregir
        return ToolFailure(code=e.code, message=e.message[:400])
    return ToolFailure(code=e.code, message=_MENSAJES_DOCUMENTO[e.code])


def _resumen_documento(r: ResultadoGeneracion) -> str:
    v = r.documento.verificacion
    texto = (
        f"Documento «{r.documento.titulo}» creado: {r.verificados}/{v.total} ejercicios "
        "verificados por SymPy."
    )
    if r.descartados:
        texto += f" Descartados: {len(r.descartados)}."
    return texto


def _payload_documento(r: ResultadoGeneracion) -> dict[str, Any]:
    d = r.documento
    return {
        "documento_id": d.id,
        "titulo": d.titulo,
        "tipo": d.tipo,
        "archivos": [{"variante": a.variante, "paginas": a.paginas} for a in d.archivos],
        "verificados": r.verificados,
        "total": d.verificacion.total,
        "descartados": _descartados(r),
        "por_que": r.por_que,
    }


def _descartados(r: ResultadoGeneracion) -> list[str]:
    return [m[:_MAX_MOTIVO] for m in r.descartados[:_MAX_DESCARTADOS]]


def _emitir(ctx: ToolContext, tipo: str, data: dict[str, Any]) -> None:
    """Emite sin que un fallo del canal rompa la herramienta."""
    if ctx.emitir is None:
        return
    try:
        ctx.emitir(tipo, data)
    except Exception:
        logger.exception("tool_event_failed", event_type=tipo)


NOMBRE_GENERAR_DOCUMENTO = "generar_documento"
ETIQUETA_GENERAR_DOCUMENTO = _ETIQUETA_DOCUMENTO


async def generar_documento_con_eventos(
    documents: DocumentGenerator, encargo: Encargo, ctx: ToolContext
) -> Result[DocumentoCreadoOutput, ToolFailure]:
    """Ejecuta el subflujo emitiendo ``tool.progress`` y ``document.created`` por ``ctx``.

    Lo comparten la herramienta ``generar_documento`` y la regeneración desde el Archivo
    (``ConversationService.regenerar_documento``), para que ambas emitan los mismos eventos.
    """

    async def progreso(texto: str) -> None:
        _emitir(
            ctx,
            "tool.progress",
            {
                "nombre": NOMBRE_GENERAR_DOCUMENTO,
                "etiqueta": _ETIQUETA_DOCUMENTO,
                "tool_call_id": ctx.tool_call_id,
                "texto": texto,
            },
        )

    res = await documents.run(encargo, ctx.conversacion_id, progreso)
    if isinstance(res, Failure):
        return Failure(_fallo_documento(res.failure()))
    r = res.unwrap()
    _emitir(ctx, "document.created", _payload_documento(r))
    return Success(
        DocumentoCreadoOutput(
            documento_id=r.documento.id,
            resumen=_resumen_documento(r),
            verificados=r.verificados,
            descartados=_descartados(r),
        )
    )


def error_de_herramienta(f: ToolFailure) -> dict[str, Any]:
    """``error`` de ``tool.finished`` para la tarjeta: ``{codigo, mensaje[, tex_id][, log]}``."""
    info: dict[str, Any] = {"codigo": f.code, "mensaje": f.message}
    if f.tex_id:
        info["tex_id"] = f.tex_id
    if f.log:
        info["log"] = f.log
    return info


def build_tools(
    memory: MemoryRepository,
    proposals: ProposalService,
    alumna_id: str = ALUMNA_ID,
    *,
    documents: DocumentGenerator | None = None,
) -> list[ToolDefinition]:
    """Construye las herramientas en el orden de spec 03 §A8.

    ``generar_documento`` solo se ofrece si se inyecta el subflujo ``documents``.
    """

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

    async def generar_documento(
        inp: GenerarDocumentoInput, ctx: ToolContext
    ) -> Result[BaseModel, ToolFailure]:
        assert documents is not None  # solo se registra con ``documents``
        encargo = Encargo(
            tipo=inp.tipo,
            encargo=inp.encargo,
            conceptos=inp.conceptos,
            patrones=inp.patrones,
            n_ejercicios=inp.n_ejercicios,
            bloques=inp.bloques,
        )
        res = await generar_documento_con_eventos(documents, encargo, ctx)
        if isinstance(res, Failure):
            return Failure(res.failure())
        return Success(res.unwrap())

    lectura = "Consultando memoria…"
    creacion = "Creando propuesta…"
    herramientas = [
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
    if documents is not None:
        herramientas.append(
            ToolDefinition(
                NOMBRE_GENERAR_DOCUMENTO,
                "Genera un PDF (serie de ejercicios, apuntes o ejemplo resuelto) verificado "
                "por SymPy y lo guarda en la carpeta de documentos. Tarda minutos. Devuelve el "
                "resumen; la tarjeta con los PDFs se muestra sola al tutor.",
                _ETIQUETA_DOCUMENTO,
                GenerarDocumentoInput,
                generar_documento,
            )
        )
    return herramientas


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


def _es_nulo(value: Any, schema: dict[str, Any], defs: dict[str, Any]) -> bool:
    """``null`` o, en un campo que no es de texto, su versión escrita (``"None"``; R39)."""
    if value is None:
        return True
    if not isinstance(value, str) or _resolve(schema, defs).get("type") == "string":
        return False
    return value.strip().lower() in ("", "none", "null")


def _drop_nulls(value: Any, schema: dict[str, Any], defs: dict[str, Any]) -> Any:
    """Quita ``null`` en propiedades no obligatorias (el modelo las envía por ser estricto)."""
    sch = _resolve(schema, defs)
    if isinstance(value, dict):
        props = sch.get("properties", {})
        requeridas = set(sch.get("required", []))
        out: dict[str, Any] = {}
        for k, v in value.items():
            if k in props and k not in requeridas and _es_nulo(v, props[k], defs):
                continue
            out[k] = _drop_nulls(v, props[k], defs) if k in props else v
        return out
    if isinstance(value, list):
        items = sch.get("items")
        if isinstance(items, dict):
            return [_drop_nulls(v, items, defs) for v in value]
    return value


def _fail(code: str, message: str, tex_id: str | None = None, log: str = "") -> ToolOutcome:
    data = {"code": code, "message": message}
    if tex_id:
        data["tex_id"] = tex_id
    return ToolOutcome(ok=False, data=data, log=log)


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
        return _fail(f.code, f.message, f.tex_id, f.log)
    out = res.unwrap()
    data = out.model_dump(mode="json")
    pid = data.get("propuesta_id") if isinstance(data.get("propuesta_id"), str) else None
    return ToolOutcome(ok=True, data=data, propuesta_id=pid)
