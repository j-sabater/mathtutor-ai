"""Rutas de documentos (spec 05 §8.3, §9.6, §14.1): Archivo, visor, valorar, regenerar y
mostrar en el explorador de Windows.

Seguridad (los títulos los influye el LLM y la app es local):

- Un archivo se identifica por su ``variante`` (``Literal``: cualquier otro valor es 422) y la
  ruta se obtiene siempre del almacén (``check``/``resolve``), nunca uniendo texto del usuario.
  Solo se sirve un PDF cuyo SHA-256 coincide con el guardado (``check`` ``ok``).
- ``reveal`` nunca usa una shell: ``asyncio.create_subprocess_exec`` con lista de argumentos y
  la ruta que devuelve ``store.resolve``.

La raíz de cada documento es la del grafo (``raiz_documentos``): si el tutor mueve los PDFs a
otra carpeta en Ajustes, el grafo se actualiza con ellos (R25); si los deja donde están, se
siguen buscando en la carpeta anterior (spec 05 §9.6).
"""

from __future__ import annotations

import asyncio
import os
import platform
import sys
import uuid
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Final, Literal, get_args

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from returns.result import Failure, Result, Success

from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.services.proposals import ServiceError
from mathtutor.api.dependencies import (
    get_clock,
    get_conversation_service,
    get_document_store,
    get_event_bus,
    get_memory_repository,
)
from mathtutor.api.routes.v2.errors import ApiError
from mathtutor.api.schemas.v2.documents import (
    ArchivoOut,
    DocumentoListaOut,
    DocumentoOut,
    EstadoArchivo,
    ValoracionResumenOut,
    ValorarIn,
)
from mathtutor.api.schemas.v2.messages import TurnoAceptadoOut
from mathtutor.core.clock import Clock
from mathtutor.core.logging import get_logger
from mathtutor.documents.store import DocumentStoreSaga, StoredFile
from mathtutor.domain.memory import (
    ArchivoDocumento,
    DocumentoDetalle,
    MotivoValoracion,
    TipoDocumentoGrafo,
    Valoracion,
    VarianteArchivo,
)
from mathtutor.graph.repositories import GraphError, MemoryRepository

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v2/documents", tags=["v2-documents"])

Repo = Annotated[MemoryRepository, Depends(get_memory_repository)]
Almacen = Annotated[DocumentStoreSaga, Depends(get_document_store)]
Conversaciones = Annotated[ConversationService, Depends(get_conversation_service)]
Bus = Annotated[EventBus, Depends(get_event_bus)]
Reloj = Annotated[Clock, Depends(get_clock)]

Plataforma = Literal["wsl", "windows", "otro"]

LIMITE_POR_DEFECTO: Final = 100
TIMEOUT_EXPLORADOR_S: Final = 10.0
_NO_ENCONTRADO = "El archivo no está en la carpeta de documentos o se modificó fuera de la app."
_MOTIVOS: Final = frozenset(get_args(MotivoValoracion))
_SIN_EXPLORADOR = "Mostrar en la carpeta solo está disponible en Windows."


def _graph_to_api(e: GraphError) -> ApiError:
    code: Literal["NOT_FOUND", "CONFLICT", "GRAPH"]
    if e.code == "NOT_FOUND":
        code = "NOT_FOUND"
    elif e.code == "CONFLICT":
        code = "CONFLICT"
    else:
        code = "GRAPH"
    return ApiError(ServiceError(code=code, message=e.message))


async def _detalle(repo: MemoryRepository, documento_id: str) -> DocumentoDetalle:
    res = await repo.get_documento(documento_id)
    if isinstance(res, Failure):
        raise _graph_to_api(res.failure())
    return res.unwrap()


def _stored(a: ArchivoDocumento) -> StoredFile:
    return StoredFile(
        variante=a.variante, ruta_relativa=a.ruta_relativa, sha256=a.sha256, paginas=a.paginas
    )


async def _ubicar(
    store: DocumentStoreSaga, d: DocumentoDetalle, a: ArchivoDocumento
) -> tuple[str, EstadoArchivo]:
    """Raíz del archivo (la del grafo, que sigue a los PDFs movidos, R25) y su estado."""
    return d.raiz_documentos, await store.check(_stored(a), d.raiz_documentos)


def _archivo(d: DocumentoDetalle, variante: VarianteArchivo | None) -> ArchivoDocumento:
    for a in d.archivos:
        if variante is None or a.variante == variante:
            return a
    raise ApiError(ServiceError(code="NOT_FOUND", message="El documento no tiene ese archivo."))


async def _ruta(store: DocumentStoreSaga, d: DocumentoDetalle, a: ArchivoDocumento) -> Path:
    """Ruta absoluta de un archivo íntegro; 404 si falta, cambió o sale de la raíz."""
    raiz, estado = await _ubicar(store, d, a)
    if estado != "ok":
        raise ApiError(ServiceError(code="NOT_FOUND", message=_NO_ENCONTRADO))
    try:
        return store.resolve(_stored(a), raiz)
    except ValueError as exc:
        raise ApiError(ServiceError(code="NOT_FOUND", message=_NO_ENCONTRADO)) from exc


# ── Archivo y visor ──────────────────────────────────────────────────────────
@router.get("")
async def listar_documentos(
    repo: Repo,
    tipo: TipoDocumentoGrafo | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = LIMITE_POR_DEFECTO,
    conversation_id: Annotated[str | None, Query(max_length=200)] = None,
) -> list[DocumentoListaOut]:
    """Documentos más recientes primero, filtrados por tipo, por texto del título o de un
    concepto, y por conversación de origen (para restaurar sus tarjetas, spec 05 §8.2)."""
    res = await repo.list_documentos(tipo, q, limite, conversation_id)
    if isinstance(res, Failure):
        raise _graph_to_api(res.failure())
    return [
        DocumentoListaOut(
            id=d.id,
            titulo=d.titulo,
            tipo=d.tipo,
            version=d.version,
            fecha=d.fecha,
            conceptos=d.conceptos,
            archivos=d.archivos,
            valoraciones=[_valoracion_resumen(v) for v in d.valoraciones],
            verificacion=d.verificacion,
        )
        for d in res.unwrap()
    ]


def _valoracion_resumen(v: dict[str, Any]) -> ValoracionResumenOut:
    """Un ``motivo`` desconocido guardado en el grafo no rompe la lista: se omite."""
    motivo = v.get("motivo")
    return ValoracionResumenOut(
        positiva=bool(v.get("positiva")),
        motivo=motivo if motivo in _MOTIVOS else None,
    )


@router.get("/{documento_id}")
async def detalle_documento(documento_id: str, repo: Repo, store: Almacen) -> DocumentoOut:
    """Detalle con el estado de cada archivo en disco (``ok|no_encontrado|modificado``)."""
    d = await _detalle(repo, documento_id)
    archivos = []
    for a in d.archivos:
        _, estado = await _ubicar(store, d, a)
        archivos.append(
            ArchivoOut(
                variante=a.variante,
                nombre=PurePosixPath(a.ruta_relativa).name,
                paginas=a.paginas,
                estado=estado,
            )
        )
    return DocumentoOut(
        id=d.id,
        tipo=d.tipo,
        titulo=d.titulo,
        version=d.version,
        created_at=d.created_at,
        conversacion_id=d.conversacion_id,
        version_de=d.version_de,
        conceptos=d.conceptos,
        patrones=d.patrones,
        verificacion=d.verificacion,
        archivos=archivos,
        valoraciones=d.valoraciones,
    )


@router.get("/{documento_id}/files/{variante}", response_class=FileResponse)
async def servir_pdf(
    documento_id: str, variante: VarianteArchivo, repo: Repo, store: Almacen
) -> FileResponse:
    """El PDF, para el visor; solo si está en disco y su SHA-256 coincide (404 si no)."""
    d = await _detalle(repo, documento_id)
    a = _archivo(d, variante)
    ruta = await _ruta(store, d, a)
    return FileResponse(
        ruta,
        media_type="application/pdf",
        filename=PurePosixPath(a.ruta_relativa).name,
        content_disposition_type="inline",
    )


# ── Valorar y regenerar ──────────────────────────────────────────────────────
@router.post("/{documento_id}/rating", status_code=201)
async def valorar(
    documento_id: str, body: ValorarIn, repo: Repo, bus: Bus, clock: Reloj
) -> Valoracion:
    """Guarda la valoración 👍/👎 del tutor y notifica ``memory.updated``."""
    comentario = (body.comentario or "").strip() or None
    v = Valoracion(
        id=uuid.uuid4().hex,
        positiva=body.positiva,
        motivo=body.motivo,
        comentario=comentario,
        created_at=clock.now(),
    )
    res = await repo.create_valoracion(v, documento_id)
    if isinstance(res, Failure):
        raise _graph_to_api(res.failure())
    bus.publish_memory_updated(clock)
    return res.unwrap()


@router.post("/{documento_id}/regenerate", status_code=202)
async def regenerar(documento_id: str, service: Conversaciones) -> TurnoAceptadoOut:
    """Versión nueva en un turno de la conversación de origen (eventos por WebSocket)."""
    res = await service.regenerar_documento(documento_id)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    return TurnoAceptadoOut(turn_id=res.unwrap())


# ── Mostrar en el explorador ─────────────────────────────────────────────────
def plataforma_actual() -> Plataforma:
    """``windows`` nativo, ``wsl`` (Linux bajo Windows) u ``otro``."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux") and (
        "microsoft" in platform.release().lower() or os.environ.get("WSL_DISTRO_NAME")
    ):
        return "wsl"
    return "otro"


async def _ruta_windows(ruta: Path) -> Result[str, str]:
    """``wslpath -w``: ruta de WSL → ruta de Windows."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "wslpath",
            "-w",
            str(ruta),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        return Failure(f"wslpath no disponible: {type(exc).__name__}")
    try:
        salida, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT_EXPLORADOR_S)
    except TimeoutError:
        proc.kill()
        return Failure("wslpath no respondió a tiempo")
    windows = salida.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not windows:
        return Failure(f"wslpath falló (código {proc.returncode})")
    return Success(windows)


async def _abrir_explorador(programa: str, ruta_windows: str) -> Result[None, str]:
    """``explorer /select,<ruta>`` como un único argumento.

    ``explorer.exe`` devuelve 1 aunque abra la ventana: el código de salida no se comprueba.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            programa,
            f"/select,{ruta_windows}",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        return Failure(f"No se pudo abrir el explorador: {type(exc).__name__}")
    try:
        await asyncio.wait_for(proc.wait(), TIMEOUT_EXPLORADOR_S)
    except TimeoutError:
        # La ventana ya se pidió; solo se deja de esperar al proceso.
        logger.warning("explorer_timeout")
        proc.kill()
    return Success(None)


@router.post("/{documento_id}/reveal", status_code=204)
async def mostrar_en_carpeta(
    documento_id: str,
    repo: Repo,
    store: Almacen,
    variante: VarianteArchivo | None = None,
) -> Response:
    """Abre el explorador de Windows con el PDF seleccionado (501 fuera de Windows/WSL)."""
    plataforma = plataforma_actual()
    if plataforma == "otro":
        raise HTTPException(501, detail=_SIN_EXPLORADOR)
    d = await _detalle(repo, documento_id)
    ruta = await _ruta(store, d, _archivo(d, variante))
    if plataforma == "wsl":
        convertida = await _ruta_windows(ruta)
        if isinstance(convertida, Failure):
            logger.warning("reveal_failed", error=convertida.failure())
            raise HTTPException(500, detail=convertida.failure())
        abierto = await _abrir_explorador("explorer.exe", convertida.unwrap())
    else:
        abierto = await _abrir_explorador("explorer", str(ruta))
    if isinstance(abierto, Failure):
        logger.warning("reveal_failed", error=abierto.failure())
        raise HTTPException(500, detail=abierto.failure())
    return Response(status_code=204)
