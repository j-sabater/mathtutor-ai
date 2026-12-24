"""``ConversationService``: servicio de aplicación del chat (spec 02 A1/A2/A7, spec 05 §14).

Crea, lista y edita conversaciones; acepta mensajes del tutor y ejecuta cada turno del
``ConversationGraph`` en una ``asyncio.Task`` propia (un turno a la vez por conversación);
publica los eventos del turno en el ``EventBus`` y reconstruye el historial visible desde el
checkpoint.

Secuencia de eventos de un turno (todos con el ``conversacion_id`` y el ``turn_id`` del turno):

- éxito: ``turn.started`` → (``tool.started`` → [``proposal.created``] → ``tool.finished`` |
  ``message.delta``)* → ``turn.finished`` ``{"mensaje_id", "texto"}``.
- fallo: ``turn.started`` → (eventos ya emitidos)* → ``turn.failed``
  ``{"mensaje", "codigo", "descartar_parcial": True}`` → [``llm.unavailable``
  ``{"proveedor": "nvidia", "motivo", "alternativa": "lmstudio", "mensaje"}`` si el proveedor es
  NVIDIA y el código es ``UNAVAILABLE``/``RATE_LIMITED``]. ``descartar_parcial`` indica al cliente
  que el texto recibido por ``message.delta`` no está en el historial: debe quitar la burbuja
  parcial (el historial persistido es la fuente de verdad). Nunca se cambia de proveedor solo.

Regenerar un documento (``regenerar_documento``) es un turno sin LLM de chat en la conversación
de origen del documento: ``turn.started`` ``{"texto": "", "regenera": id}`` → ``tool.started`` →
``tool.progress``* → [``document.created``] → ``tool.finished`` (``ok``; si falla, ``error``) →
``turn.finished`` ``{"mensaje_id": "", "texto": <resumen o error>}``. Comparte el candado por
conversación con ``enviar``: nunca corre a la vez que otro turno. No se guarda en el checkpoint.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Literal

import structlog
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.agent.conversation.events import EventBus, EventType, WsEvent
from mathtutor.agent.conversation.messages import message_text
from mathtutor.agent.conversation.runtime import ConversationRuntime
from mathtutor.agent.conversation.tools import (
    ETIQUETA_GENERAR_DOCUMENTO,
    NOMBRE_GENERAR_DOCUMENTO,
    DocumentGenerator,
    ToolContext,
    error_de_herramienta,
    generar_documento_con_eventos,
)
from mathtutor.agent.services.proposals import ServiceError
from mathtutor.core.clock import Clock
from mathtutor.documents.generation import MENSAJE_SIN_CARPETA, Encargo
from mathtutor.domain.memory import MAX_EJERCICIOS, Conversacion, DocumentoDetalle, Propuesta
from mathtutor.graph.repositories import GraphError, MemoryRepository

logger = structlog.get_logger(__name__)

TITULO_MAX = 60

# Mensajes para la tutora (no son prompts del modelo).
RESPUESTA_VACIA = "El asistente no ha podido completar la respuesta. Inténtalo de nuevo."
ERROR_INESPERADO = "Error inesperado durante el turno. Inténtalo de nuevo."
NVIDIA_NO_DISPONIBLE = (
    "NVIDIA no está disponible ahora mismo. Puedes cambiar a LM Studio en Ajustes."
)
_TEXTO_VACIO = "El mensaje está vacío."
_TITULO_VACIO = "El título no puede estar vacío."
_TURNO_EN_CURSO = "Ya hay un turno en curso en esta conversación; espera a que termine."
_SIN_GENERACION = "La generación de documentos no está disponible."
_SIN_ORIGEN = "El documento no tiene conversación de origen; no se puede regenerar."
_SIN_CONCEPTOS = "El documento no tiene conceptos; no se puede regenerar."

_PROVEEDOR_CON_ALTERNATIVA = "nvidia"
_ALTERNATIVA = "lmstudio"
_CODIGOS_NO_DISPONIBLE = frozenset({"UNAVAILABLE", "RATE_LIMITED"})


def _texto_regenerar(code: str) -> str:
    """Burbuja del tutor al fallar "Regenerar" (el mensaje de la herramienta es para el modelo)."""
    if code == "NO_FOLDER":
        return f"No se pudo regenerar el documento. {MENSAJE_SIN_CARPETA}."
    return f"No se pudo regenerar el documento ({code})."


class MensajeDTO(BaseModel):
    """Mensaje visible del historial (las llamadas a herramientas no se listan).

    Attributes:
        id: Id del mensaje en el checkpoint.
        rol: ``tutor`` (mensaje humano) o ``asistente``.
        texto: Texto plano del mensaje.
        created_at: Instante de creación, si se registró.
        propuestas: Propuestas creadas por las herramientas del turno (solo en ``asistente``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    rol: Literal["tutor", "asistente"]
    texto: str
    created_at: datetime | None = None
    propuestas: list[Propuesta] = Field(default_factory=list)


def titulo_desde_mensaje(texto: str) -> str:
    """Título por defecto: los primeros 60 caracteres, cortados en frontera de palabra."""
    limpio = " ".join(texto.split())
    if len(limpio) <= TITULO_MAX:
        return limpio
    corte = limpio[: TITULO_MAX + 1].rfind(" ")
    if corte <= 0:
        return limpio[:TITULO_MAX]
    return limpio[:corte].rstrip()


def _service_error(e: GraphError) -> ServiceError:
    code: Literal["NOT_FOUND", "CONFLICT", "GRAPH"]
    if e.code == "NOT_FOUND":
        code = "NOT_FOUND"
    elif e.code == "CONFLICT":
        code = "CONFLICT"
    else:
        code = "GRAPH"
    return ServiceError(code=code, message=e.message)


def _created_at(m: AnyMessage) -> datetime | None:
    valor = m.additional_kwargs.get("created_at")
    if not isinstance(valor, str):
        return None
    try:
        return datetime.fromisoformat(valor)
    except ValueError:
        return None


def _propuesta_id(m: ToolMessage) -> str | None:
    """Id de la propuesta creada por una herramienta ``proponer_*`` (su resultado JSON)."""
    try:
        data: Any = json.loads(message_text(m.content))
    except ValueError:
        return None
    pid = data.get("propuesta_id") if isinstance(data, dict) else None
    return pid if isinstance(pid, str) else None


class ConversationService:
    """Ciclo de vida de conversaciones y ejecución de turnos en segundo plano."""

    def __init__(
        self,
        runtime: ConversationRuntime,
        memory: MemoryRepository,
        bus: EventBus,
        clock: Clock,
        *,
        proveedor: str,
        documents: DocumentGenerator | None = None,
    ) -> None:
        """Inyecta dependencias.

        Args:
            runtime: Grafo conversacional compilado con su checkpointer.
            memory: Repositorio de conversaciones y propuestas.
            bus: Bus de eventos del chat.
            clock: Reloj.
            proveedor: Proveedor LLM configurado (``nvidia``/``lmstudio``).
            documents: Subflujo de generación (el mismo que usa ``generar_documento``); sin él
                no se puede regenerar.
        """
        self._runtime = runtime
        self._memory = memory
        self._bus = bus
        self._clock = clock
        self._proveedor = proveedor
        self._documents = documents
        self._turnos: dict[str, asyncio.Task[None]] = {}

    def set_proveedor(self, proveedor: str) -> None:
        """Actualiza el proveedor tras cambiar los ajustes (aviso ``llm.unavailable``)."""
        self._proveedor = proveedor

    # ── Conversaciones ──────────────────────────────────────────────────────
    async def crear(self, titulo: str | None) -> Result[Conversacion, ServiceError]:
        """Crea una conversación activa (sin título: ``""``, se rellena con el primer mensaje)."""
        ahora = self._clock.now()
        c = Conversacion(
            id=uuid.uuid4().hex,
            titulo=(titulo or "").strip(),
            estado="activa",
            created_at=ahora,
            updated_at=ahora,
        )
        res = await self._memory.create_conversacion(c)
        if isinstance(res, Failure):
            return Failure(_service_error(res.failure()))
        return Success(res.unwrap())

    async def listar(self, incluir_archivadas: bool) -> Result[list[Conversacion], ServiceError]:
        """Lista conversaciones (más recientes primero)."""
        res = await self._memory.list_conversaciones(incluir_archivadas)
        if isinstance(res, Failure):
            return Failure(_service_error(res.failure()))
        return Success(res.unwrap())

    async def editar(
        self, id: str, titulo: str | None, archivada: bool | None
    ) -> Result[Conversacion, ServiceError]:
        """Cambia título y/o archivado; ``None`` deja el campo como está."""
        if titulo is not None and not titulo.strip():
            return Failure(ServiceError(code="INVALID", message=_TITULO_VACIO))
        if titulo is None and archivada is None:
            actual = await self._memory.get_conversacion(id)
            if isinstance(actual, Failure):
                return Failure(_service_error(actual.failure()))
            return Success(actual.unwrap())
        estado = None if archivada is None else ("archivada" if archivada else "activa")
        res = await self._memory.update_conversacion(
            id, titulo.strip() if titulo is not None else None, estado, self._clock.now()
        )
        if isinstance(res, Failure):
            return Failure(_service_error(res.failure()))
        return Success(res.unwrap())

    # ── Turnos ──────────────────────────────────────────────────────────────
    async def enviar(self, conversacion_id: str, texto: str) -> Result[str, ServiceError]:
        """Acepta un mensaje del tutor y lanza el turno en segundo plano.

        Returns:
            ``turn_id``; ``INVALID`` si el texto está vacío, ``NOT_FOUND`` si la conversación no
            existe y ``CONFLICT`` si ya hay un turno en curso en ella.
        """
        if not texto.strip():
            return Failure(ServiceError(code="INVALID", message=_TEXTO_VACIO))
        got = await self._memory.get_conversacion(conversacion_id)
        if isinstance(got, Failure):
            return Failure(_service_error(got.failure()))
        conv = got.unwrap()
        # Comprobación y registro sin ``await`` entre medias: atómico frente a otros ``enviar``.
        if conversacion_id in self._turnos:
            return Failure(ServiceError(code="CONFLICT", message=_TURNO_EN_CURSO))
        turn_id = uuid.uuid4().hex
        self._turnos[conversacion_id] = asyncio.create_task(
            self._turno(conversacion_id, turn_id, texto, poner_titulo=not conv.titulo.strip()),
            name=f"turno-{conversacion_id}-{turn_id}",
        )
        self._publicar(conversacion_id, turn_id, "turn.started", {"texto": texto})
        return Success(turn_id)

    async def regenerar_documento(self, documento_id: str) -> Result[str, ServiceError]:
        """Crea una versión nueva del documento en un turno en segundo plano (sin LLM de chat).

        Repite el encargo guardado con el documento (texto, número de ejercicios y bloques) con
        su tipo, conceptos y patrones. En los documentos que no lo guardaron, el texto es el
        título y, en una serie, el número es ``verificacion.total``.

        Returns:
            ``turn_id``; ``NOT_FOUND`` si el documento o su conversación no existen,
            ``INVALID`` si no se puede reconstruir el encargo y ``CONFLICT`` si ya hay un turno
            en curso en la conversación de origen.
        """
        if self._documents is None:
            return Failure(ServiceError(code="INVALID", message=_SIN_GENERACION))
        got = await self._memory.get_documento(documento_id)
        if isinstance(got, Failure):
            return Failure(_service_error(got.failure()))
        detalle = got.unwrap()
        if detalle.conversacion_id is None:
            return Failure(ServiceError(code="INVALID", message=_SIN_ORIGEN))
        if not detalle.conceptos:
            return Failure(ServiceError(code="INVALID", message=_SIN_CONCEPTOS))
        conversacion_id = detalle.conversacion_id
        conv = await self._memory.get_conversacion(conversacion_id)
        if isinstance(conv, Failure):
            return Failure(_service_error(conv.failure()))
        try:
            encargo = _encargo_de(detalle)
        except ValidationError as exc:
            return Failure(ServiceError(code="INVALID", message=f"Encargo no válido: {exc}"))
        # Mismo candado que ``enviar``: comprobación y registro sin ``await`` entre medias.
        if conversacion_id in self._turnos:
            return Failure(ServiceError(code="CONFLICT", message=_TURNO_EN_CURSO))
        turn_id = uuid.uuid4().hex
        self._turnos[conversacion_id] = asyncio.create_task(
            self._turno_regenerar(conversacion_id, turn_id, encargo),
            name=f"regenerar-{conversacion_id}-{turn_id}",
        )
        self._publicar(
            conversacion_id, turn_id, "turn.started", {"texto": "", "regenera": documento_id}
        )
        return Success(turn_id)

    async def _turno_regenerar(self, conversacion_id: str, turn_id: str, encargo: Encargo) -> None:
        log = logger.bind(conversacion_id=conversacion_id, turn_id=turn_id)
        assert self._documents is not None  # comprobado en ``regenerar_documento``
        info = {
            "nombre": NOMBRE_GENERAR_DOCUMENTO,
            "etiqueta": ETIQUETA_GENERAR_DOCUMENTO,
            "tool_call_id": f"regenerar-{turn_id}",
        }

        def emitir(tipo: str, data: dict[str, Any]) -> None:
            self._reenviar(conversacion_id, turn_id, {"type": tipo, "data": data})

        ctx = ToolContext(
            conversacion_id=conversacion_id,
            texto_origen="",
            tool_call_id=info["tool_call_id"],
            emitir=emitir,
        )
        finales: list[tuple[EventType, dict[str, Any]]]
        try:
            try:
                self._publicar(conversacion_id, turn_id, "tool.started", info)
                res = await generar_documento_con_eventos(self._documents, encargo, ctx)
                if isinstance(res, Failure):
                    fallo = res.failure()
                    finales = [
                        (
                            "tool.finished",
                            {**info, "ok": False, "error": error_de_herramienta(fallo)},
                        ),
                        (
                            "turn.finished",
                            {"mensaje_id": "", "texto": _texto_regenerar(fallo.code)},
                        ),
                    ]
                else:
                    finales = [
                        ("tool.finished", {**info, "ok": True}),
                        ("turn.finished", {"mensaje_id": "", "texto": res.unwrap().resumen}),
                    ]
            except asyncio.CancelledError:
                log.info("regenerate_cancelled")
                raise
            except Exception:
                log.exception("regenerate_crashed")
                error = {"codigo": "INTERNAL_ERROR", "mensaje": ERROR_INESPERADO}
                finales = [
                    ("tool.finished", {**info, "ok": False, "error": error}),
                    ("turn.failed", _fallo(ERROR_INESPERADO, "INTERNAL_ERROR")),
                ]
            await self._tocar(conversacion_id)
        finally:
            if self._turnos.get(conversacion_id) is asyncio.current_task():
                del self._turnos[conversacion_id]
        for tipo, data in finales:
            self._publicar(conversacion_id, turn_id, tipo, data)

    async def esperar(self, conversacion_id: str) -> None:
        """Espera a que termine el turno en curso de la conversación (si lo hay)."""
        task = self._turnos.get(conversacion_id)
        if task is not None:
            await asyncio.wait({task})

    async def aclose(self) -> None:
        """Cancela y espera todos los turnos en curso."""
        tareas = list(self._turnos.values())
        for t in tareas:
            t.cancel()
        if tareas:
            await asyncio.gather(*tareas, return_exceptions=True)
        self._turnos.clear()

    async def _turno(
        self, conversacion_id: str, turn_id: str, texto: str, *, poner_titulo: bool
    ) -> None:
        log = logger.bind(conversacion_id=conversacion_id, turn_id=turn_id)
        finales: list[tuple[EventType, dict[str, Any]]]
        try:
            try:
                if poner_titulo:
                    await self._poner_titulo(conversacion_id, texto)
                finales = await self._ejecutar(conversacion_id, turn_id, texto)
            except asyncio.CancelledError:
                log.info("turn_cancelled")
                raise
            except Exception:
                log.exception("turn_crashed")
                finales = [("turn.failed", _fallo(ERROR_INESPERADO, "INTERNAL_ERROR"))]
            await self._tocar(conversacion_id)
        finally:
            # Liberar antes de publicar el evento final: un cliente que reacciona a
            # ``turn.finished`` puede enviar otro mensaje sin recibir ``CONFLICT``.
            if self._turnos.get(conversacion_id) is asyncio.current_task():
                del self._turnos[conversacion_id]
        for tipo, data in finales:
            self._publicar(conversacion_id, turn_id, tipo, data)

    async def _ejecutar(
        self, conversacion_id: str, turn_id: str, texto: str
    ) -> list[tuple[EventType, dict[str, Any]]]:
        config: Any = {"configurable": {"thread_id": conversacion_id}}
        entrada = {
            "conversacion_id": conversacion_id,
            "turn_id": turn_id,
            "messages": [
                HumanMessage(
                    content=texto, additional_kwargs={"created_at": self._clock.now().isoformat()}
                )
            ],
        }
        estado: dict[str, Any] = {}
        async for modo, chunk in self._runtime.graph.astream(
            entrada, config, stream_mode=["custom", "values"]
        ):
            if modo == "values" and isinstance(chunk, dict):
                estado = chunk
            elif modo == "custom" and isinstance(chunk, dict):
                self._reenviar(conversacion_id, turn_id, chunk)
        return self._resultado(conversacion_id, turn_id, estado)

    def _resultado(
        self, conversacion_id: str, turn_id: str, estado: dict[str, Any]
    ) -> list[tuple[EventType, dict[str, Any]]]:
        error = estado.get("error")
        if error:
            codigo = str(estado.get("error_code") or "UNKNOWN")
            finales: list[tuple[EventType, dict[str, Any]]] = [
                ("turn.failed", _fallo(str(error), codigo))
            ]
            if self._proveedor == _PROVEEDOR_CON_ALTERNATIVA and codigo in _CODIGOS_NO_DISPONIBLE:
                finales.append(
                    (
                        "llm.unavailable",
                        {
                            "proveedor": self._proveedor,
                            "motivo": codigo,
                            "alternativa": _ALTERNATIVA,
                            "mensaje": NVIDIA_NO_DISPONIBLE,
                        },
                    )
                )
            return finales
        mensajes = estado.get("messages") or []
        ultimo = mensajes[-1] if mensajes else None
        respuesta = message_text(ultimo.content) if isinstance(ultimo, AIMessage) else ""
        if not isinstance(ultimo, AIMessage) or not respuesta.strip():
            logger.warning("turn_empty_answer", conversacion_id=conversacion_id, turn_id=turn_id)
            return [("turn.failed", _fallo(RESPUESTA_VACIA, "EMPTY_ANSWER"))]
        return [("turn.finished", {"mensaje_id": ultimo.id or "", "texto": respuesta})]

    def _reenviar(self, conversacion_id: str, turn_id: str, chunk: dict[str, Any]) -> None:
        try:
            evento = WsEvent.model_validate(
                {
                    "type": chunk.get("type"),
                    "conversacion_id": conversacion_id,
                    "turn_id": turn_id,
                    "data": chunk.get("data") or {},
                    "timestamp": self._clock.now(),
                }
            )
        except ValidationError:
            logger.warning(
                "stream_event_dropped",
                conversacion_id=conversacion_id,
                turn_id=turn_id,
                event_type=chunk.get("type"),
            )
            return
        self._bus.publish(evento)

    def _publicar(
        self, conversacion_id: str, turn_id: str, tipo: EventType, data: dict[str, Any]
    ) -> None:
        self._bus.publish(
            WsEvent(
                type=tipo,
                conversacion_id=conversacion_id,
                turn_id=turn_id,
                data=data,
                timestamp=self._clock.now(),
            )
        )

    async def _poner_titulo(self, conversacion_id: str, texto: str) -> None:
        res = await self._memory.update_conversacion(
            conversacion_id, titulo_desde_mensaje(texto), None, self._clock.now()
        )
        if isinstance(res, Failure):
            logger.warning(
                "conversation_title_not_set", conversacion_id=conversacion_id, error=str(res)
            )

    async def _tocar(self, conversacion_id: str) -> None:
        try:
            res = await self._memory.touch_conversacion(conversacion_id, self._clock.now())
        except Exception:
            logger.exception("conversation_touch_crashed", conversacion_id=conversacion_id)
            return
        if isinstance(res, Failure):
            logger.warning(
                "conversation_touch_failed", conversacion_id=conversacion_id, error=str(res)
            )

    # ── Historial ───────────────────────────────────────────────────────────
    async def historial(self, conversacion_id: str) -> Result[list[MensajeDTO], ServiceError]:
        """Mensajes visibles del checkpoint.

        ``HumanMessage`` → ``tutor``; ``AIMessage`` con texto → ``asistente``. Los mensajes de
        herramienta no se listan: las propuestas que crearon (``propuesta_id`` en el resultado
        JSON de ``proponer_*``) se adjuntan al siguiente mensaje del asistente, con su estado
        actual leído del repositorio.
        """
        got = await self._memory.get_conversacion(conversacion_id)
        if isinstance(got, Failure):
            return Failure(_service_error(got.failure()))
        config: Any = {"configurable": {"thread_id": conversacion_id}}
        snapshot = await self._runtime.graph.aget_state(config)
        mensajes: list[AnyMessage] = list(snapshot.values.get("messages") or [])
        ids = [
            pid
            for m in mensajes
            if isinstance(m, ToolMessage) and (pid := _propuesta_id(m)) is not None
        ]
        por_id: dict[str, Propuesta] = {}
        if ids:
            res = await self._memory.list_propuestas(None, conversacion_id)
            if isinstance(res, Failure):
                return Failure(_service_error(res.failure()))
            por_id = {p.id: p for p in res.unwrap()}
        salida: list[MensajeDTO] = []
        pendientes: list[Propuesta] = []
        for i, m in enumerate(mensajes):
            mid = m.id or f"{conversacion_id}-{i}"
            if isinstance(m, HumanMessage):
                salida.append(
                    MensajeDTO(
                        id=mid,
                        rol="tutor",
                        texto=message_text(m.content),
                        created_at=_created_at(m),
                    )
                )
            elif isinstance(m, ToolMessage):
                pid = _propuesta_id(m)
                if pid is not None and pid in por_id:
                    pendientes.append(por_id[pid])
            elif isinstance(m, AIMessage):
                texto = message_text(m.content)
                if texto.strip():
                    salida.append(
                        MensajeDTO(
                            id=mid,
                            rol="asistente",
                            texto=texto,
                            created_at=_created_at(m),
                            propuestas=pendientes,
                        )
                    )
                    pendientes = []
        return Success(salida)


def _encargo_de(d: DocumentoDetalle) -> Encargo:
    """Encargo de una versión nueva a partir del documento guardado (``version_de = d.id``).

    Los documentos anteriores a guardar el encargo se aproximan con el título y el total.
    """
    if d.encargo is not None:
        return Encargo(
            tipo=d.tipo,
            encargo=d.encargo.texto,
            conceptos=d.conceptos,
            patrones=d.patrones,
            n_ejercicios=d.encargo.n_ejercicios,
            bloques=d.encargo.bloques,
            version_de=d.id,
        )
    n: int | None = None
    if d.tipo == "serie_ejercicios" and d.verificacion.total >= 1:
        n = min(d.verificacion.total, MAX_EJERCICIOS)
    return Encargo(
        tipo=d.tipo,
        encargo=d.titulo,
        conceptos=d.conceptos,
        patrones=d.patrones,
        n_ejercicios=n,
        version_de=d.id,
    )


def _fallo(mensaje: str, codigo: str) -> dict[str, Any]:
    return {"mensaje": mensaje, "codigo": codigo, "descartar_parcial": True}
