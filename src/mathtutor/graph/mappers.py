"""Mappers entre entidades de dominio y nodos/relaciones Neo4j."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from neo4j import Record
from neo4j.time import DateTime as Neo4jDateTime

from mathtutor.domain.entities import (
    BloqueConcepto,
    Concepto,
    Ejercicio,
    FuenteEjercicio,
    TipoEjercicio,
)
from mathtutor.domain.memory import (
    ArchivoDocumento,
    ArchivoResumen,
    CambioPropuesto,
    ConceptoDocumento,
    Conversacion,
    Direccion,
    DocumentoDetalle,
    DocumentoEnRaiz,
    DocumentoListado,
    DocumentoResumen,
    EncargoDocumento,
    EstadoAlumna,
    EstadoLinea,
    EstadoPropuesta,
    Intensidad,
    NivelConcepto,
    NodoGrafo,
    ObservacionResumen,
    PatronNuevo,
    PrerrequisitoNivel,
    Propuesta,
    TipoPropuesta,
    Valoracion,
    VecindarioConcepto,
    VerificacionDocumento,
)
from mathtutor.domain.value_objects import LatexString

# ── Concepto ──────────────────────────────────────────────────────────


def map_node_to_concepto(record: Record | dict[str, Any]) -> Concepto:
    """Convierte registro Neo4j a entidad Concepto."""
    data = dict(record) if isinstance(record, Record) else record
    props = data.get("c", data)  # Handle both (c) and c.property patterns

    return Concepto(
        id=props["id"],
        codigo=props["codigo"],
        nombre=props["nombre"],
        bloque=BloqueConcepto(props["bloque"]),
        nivel=props["nivel"],
        descripcion=props["descripcion"],
        latex_definicion=props["latex_definicion"],
        prerequisitos_codigos=props.get("prerequisitos_codigos", []),
        created_at=_require_datetime(props["created_at"]),
        updated_at=_require_datetime(props["updated_at"]),
    )


# ── Fechas ─────────────────────────────────────────────────────────────


def _require_datetime(value: str | datetime | Neo4jDateTime | None) -> datetime:
    """Como ``_parse_datetime`` pero para campos obligatorios: falla si falta el valor."""
    parsed = _parse_datetime(value)
    if parsed is None:
        raise ValueError("Campo datetime obligatorio ausente en el nodo Neo4j")
    return parsed


def _parse_datetime(value: str | datetime | Neo4jDateTime | None) -> datetime | None:
    """Convierte a ``datetime`` lo que devuelva el driver o un DTO.

    El driver Neo4j devuelve ``neo4j.time.DateTime`` para propiedades creadas con
    ``datetime()`` en Cypher; se convierte con ``to_native()``.
    """
    if value is None:
        return None
    if isinstance(value, Neo4jDateTime):
        return value.to_native()
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        # Handle both ISO format and Neo4j DateTime format
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            # Neo4j returns datetime as string with 'T' separator
            return datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    return None


# ── Memoria v2 (conversaciones, propuestas, read models) ──────────────────


def _dt(value: Any) -> datetime:
    return _require_datetime(value)


def _opt_dt(value: Any) -> datetime | None:
    return _parse_datetime(value)


def map_record_to_conversacion(row: dict[str, Any]) -> Conversacion:
    return Conversacion(
        id=row["id"],
        titulo=row["titulo"],
        estado=row["estado"],
        created_at=_dt(row["created_at"]),
        updated_at=_dt(row["updated_at"]),
    )


def map_record_to_propuesta(row: dict[str, Any]) -> Propuesta:
    return Propuesta(
        id=row["id"],
        conversacion_id=row["conversacion_id"],
        tipo=TipoPropuesta(row["tipo"]),
        estado=EstadoPropuesta(row["estado"]),
        texto_origen=row["texto_origen"],
        resumen=row["resumen"],
        direccion=Direccion(row["direccion"]) if row.get("direccion") else None,
        intensidad=Intensidad(row["intensidad"]) if row.get("intensidad") else None,
        cambios=[
            CambioPropuesto.model_validate(c) for c in json.loads(row["cambios_json"] or "[]")
        ],
        patrones=list(row.get("patrones") or []),
        patrones_nuevos=[
            PatronNuevo.model_validate(p) for p in json.loads(row["patrones_nuevos_json"] or "[]")
        ],
        bloque_actual=row.get("bloque_actual"),
        editada=bool(row.get("editada")),
        created_at=_dt(row["created_at"]),
        resuelta_at=_opt_dt(row.get("resuelta_at")),
    )


def map_to_observacion_resumen(row: dict[str, Any]) -> ObservacionResumen:
    return ObservacionResumen(
        id=row["id"],
        fecha=_dt(row["fecha"]),
        resumen=row["resumen"],
        direccion=row.get("direccion") or "neutra",
        intensidad=row.get("intensidad"),
        conceptos=list(row.get("conceptos") or []),
        patrones=list(row.get("patrones") or []),
    )


def map_record_to_estado_alumna(row: dict[str, Any]) -> EstadoAlumna:
    return EstadoAlumna(
        bloque_actual=row.get("bloque_actual"),
        conceptos=[NivelConcepto.model_validate(c) for c in row["conceptos"]],
        pendientes=int(row["pendientes"]),
        ultimas_observaciones=[map_to_observacion_resumen(o) for o in row["ultimas_observaciones"]],
    )


def map_record_to_vecindario(row: dict[str, Any]) -> VecindarioConcepto:
    concepto = row["c"]
    return VecindarioConcepto(
        codigo=concepto["codigo"],
        nombre=concepto["nombre"],
        bloque=concepto["bloque"],
        nivel=row.get("nivel"),
        prerrequisitos=[PrerrequisitoNivel.model_validate(p) for p in row["prerrequisitos"]],
        observaciones=[map_to_observacion_resumen(o) for o in row["observaciones"]],
        documentos=[
            DocumentoResumen(
                id=d["id"],
                titulo=d["titulo"],
                tipo=d["tipo"],
                fecha=_dt(d["fecha"]),
                valoraciones=list(d.get("valoraciones") or []),
            )
            for d in row["documentos"]
        ],
        frecuencia_evau=int(row["frecuencia_evau"]),
    )


def map_record_to_estado_linea(row: dict[str, Any]) -> EstadoLinea:
    ultimo = (
        NivelConcepto(
            codigo=row["ultimo_codigo"], nombre=row["ultimo_nombre"], nivel=row["ultimo_nivel"]
        )
        if row.get("ultimo_codigo")
        else None
    )
    return EstadoLinea(
        bloque_actual=row.get("bloque_actual"),
        pendientes=int(row["pendientes"]),
        ultima_observacion=_opt_dt(row.get("ultima_observacion")),
        ultimo_cambio=ultimo,
    )


def map_record_to_nodo_grafo(row: dict[str, Any], pendiente: bool) -> NodoGrafo:
    """Fila de ``grafo_panel`` → ``NodoGrafo`` (``pendiente`` se calcula fuera)."""
    nivel = row.get("nivel")
    return NodoGrafo(
        codigo=row["codigo"],
        nombre=row.get("nombre") or row["codigo"],
        area=row.get("area"),
        bloque=row.get("bloque") or "",
        nivel=None if nivel is None else float(nivel),
        observaciones=int(row.get("observaciones") or 0),
        ultima_observacion=_opt_dt(row.get("ultima_observacion")),
        pendiente=pendiente,
        dependientes=sorted(str(d) for d in row.get("dependientes") or []),
    )


# ── Documentos y valoraciones ──────────────────────────────────────────


def map_record_to_valoracion(row: dict[str, Any]) -> Valoracion:
    return Valoracion(
        id=row["id"],
        positiva=row["positiva"],
        motivo=row.get("motivo"),
        comentario=row.get("comentario"),
        created_at=_dt(row["created_at"]),
    )


def map_record_to_documento_detalle(row: dict[str, Any]) -> DocumentoDetalle:
    return DocumentoDetalle(
        id=row["id"],
        tipo=row["tipo"],
        titulo=row["titulo"],
        version=row["version"],
        archivos=[ArchivoDocumento.model_validate(a) for a in json.loads(row["archivos_json"])],
        raiz_documentos=row["raiz_documentos"],
        plantilla_version=row["plantilla_version"],
        prompt_version=row["prompt_version"],
        verificacion=VerificacionDocumento.model_validate(json.loads(row["verificacion_json"])),
        encargo=(
            EncargoDocumento.model_validate_json(row["encargo_json"])
            if row.get("encargo_json")
            else None
        ),
        created_at=_dt(row["created_at"]),
        conversacion_id=row.get("conversacion_id"),
        version_de=row.get("version_de"),
        conceptos=list(row["conceptos"]),
        patrones=list(row["patrones"]),
        ejercicios_ids=list(row["ejercicios_ids"]),
        valoraciones=[map_record_to_valoracion(v) for v in row["valoraciones"]],
    )


def map_record_to_documento_en_raiz(row: dict[str, Any]) -> DocumentoEnRaiz:
    return DocumentoEnRaiz(
        id=row["id"],
        archivos=[ArchivoDocumento.model_validate(a) for a in json.loads(row["archivos_json"])],
    )


def map_record_to_documento_listado(row: dict[str, Any]) -> DocumentoListado:
    """Fila de ``list_documentos``: variantes de ``archivos_json`` sin rutas ni hashes."""
    return DocumentoListado(
        id=row["id"],
        titulo=row["titulo"],
        tipo=row["tipo"],
        version=row["version"],
        fecha=_dt(row["fecha"]),
        conceptos=[ConceptoDocumento.model_validate(c) for c in row.get("conceptos") or []],
        archivos=[
            ArchivoResumen(variante=a["variante"], paginas=a["paginas"])
            for a in json.loads(row["archivos_json"])
        ],
        valoraciones=list(row.get("valoraciones") or []),
        verificacion=(
            VerificacionDocumento.model_validate(json.loads(row["verificacion_json"]))
            if row.get("verificacion_json")
            else None
        ),
    )


def map_record_to_ejercicio(row: dict[str, Any]) -> Ejercicio:
    """``Ejercicio`` leído del grafo, sin volver a interpretar su LaTeX (R12).

    ``LatexString`` se valida con ``latex2sympy2`` al construir un ``Ejercicio``; los generados
    vienen del LLM y ya se validaron al escribirlos (en el proceso de SymPy), así que leerlos
    no debe ejecutar ``latex2sympy2`` en el proceso principal. Se construye con
    ``model_construct`` convirtiendo cada campo a su tipo; el resto de la entrada (LLM,
    importación) sigue pasando por la validación completa.

    Raises:
        ValueError: si el tipo, la fuente o un número de la fila no son válidos.
    """
    solucion = row.get("solucion_canonica_latex")
    return Ejercicio.model_construct(
        id=str(row["id"]),
        enunciado_latex=LatexString(row["enunciado_latex"]),
        enunciado_texto=str(row["enunciado_texto"]),
        tipo=TipoEjercicio(row["tipo"]),
        dificultad=int(row["dificultad"]),
        tiempo_estimado=int(row["tiempo_estimado"]),
        fuente=FuenteEjercicio(row["fuente"]),
        metadata_json=row.get("metadata_json") or "{}",
        solucion_canonica_latex=LatexString(solucion) if solucion else None,
        pasos_solucion=[str(x) for x in row.get("pasos_solucion") or []],
        created_at=_dt(row["created_at"]),
        updated_at=_dt(row["updated_at"]),
    )


def map_record_to_created_at(row: dict[str, Any]) -> datetime:
    """``created_at`` de la fila devuelta por una creación (instante fijado por la BD)."""
    return _dt(row["created_at"])
