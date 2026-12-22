"""Doble en memoria de ``MemoryRepository`` con las mismas reglas de CONFLICT/NOT_FOUND."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from returns.result import Failure, Result, Success

from mathtutor.domain.entities import Ejercicio, FuenteEjercicio
from mathtutor.domain.memory import (
    ArchivoResumen,
    CambioAAplicar,
    CambioAplicado,
    ConceptoCoincidencia,
    ConceptoDocumento,
    ContextoReversion,
    Conversacion,
    Documento,
    DocumentoDetalle,
    DocumentoEnRaiz,
    DocumentoListado,
    DocumentoResumen,
    EstadoAlumna,
    EstadoLinea,
    EstadoPropuesta,
    GrafoConocimiento,
    NivelConcepto,
    NodoGrafo,
    ObservacionResumen,
    PatronResumen,
    PrerrequisitoNivel,
    Propuesta,
    TipoPropuesta,
    Valoracion,
    VecindarioConcepto,
)
from mathtutor.domain.proposals import (
    compute_reversion,
    con_niveles_aplicados,
    conceptos_con_pendientes,
    nivel_a_aplicar,
    rank_conceptos,
)
from mathtutor.graph.repositories import GraphError


def _err(code: str, message: str, operation: str, **context: Any) -> GraphError:
    return GraphError(code=code, message=message, operation=operation, context=context)


@dataclass
class _Cambio:
    seq: int
    propuesta_id: str
    concepto_codigo: str
    nivel_anterior: float | None
    nivel_nuevo: float | None
    motivo: str


@dataclass
class _Observacion:
    propuesta_id: str
    resumen: ObservacionResumen


@dataclass
class InMemoryMemoryRepository:
    """Repositorio dict-backed; ``add_concepto``/``add_patron`` siembran el currículo."""

    nombres: dict[str, str] = field(default_factory=dict)
    niveles: dict[str, float] = field(default_factory=dict)
    patrones: dict[str, PatronResumen] = field(default_factory=dict)
    conversaciones: dict[str, Conversacion] = field(default_factory=dict)
    propuestas: dict[str, Propuesta] = field(default_factory=dict)
    observaciones: dict[str, _Observacion] = field(default_factory=dict)
    cambios: list[_Cambio] = field(default_factory=list)
    bloque_actual: str | None = None
    prerrequisitos: dict[str, list[str]] = field(default_factory=dict)
    documentos: dict[str, list[DocumentoResumen]] = field(default_factory=dict)
    detalles: dict[str, DocumentoDetalle] = field(default_factory=dict)
    referencias: dict[str, list[Ejercicio]] = field(default_factory=dict)
    fail_update_raiz: GraphError | None = None

    # ── Siembra ─────────────────────────────────────────────────────────────
    def add_concepto(self, codigo: str, nombre: str = "", nivel: float | None = None) -> None:
        self.nombres[codigo] = nombre or codigo
        if nivel is not None:
            self.niveles[codigo] = nivel

    def add_patron(self, codigo: str, concepto_codigo: str = "", severidad: int = 1) -> None:
        self.patrones[codigo] = PatronResumen(
            codigo=codigo,
            nombre=codigo,
            descripcion=codigo,
            concepto_codigo=concepto_codigo,
            severidad=severidad,
        )

    def add_prerrequisito(self, codigo: str, prerrequisito: str) -> None:
        """``prerrequisito`` -[:PREREQUISITE_OF]-> ``codigo`` (solo para lecturas de vecindario)."""
        self.prerrequisitos.setdefault(codigo, []).append(prerrequisito)

    def add_documento(self, codigo: str, documento: DocumentoResumen) -> None:
        self.documentos.setdefault(codigo, []).append(documento)

    def add_referencia(self, codigo: str, ejercicio: Ejercicio) -> None:
        """Siembra un ejercicio de referencia (no generado) del concepto."""
        self.referencias.setdefault(codigo, []).append(ejercicio)

    def add_observacion(self, resumen: ObservacionResumen, propuesta_id: str = "") -> None:
        """Siembra una observación aprobada (no revertida) sin pasar por la propuesta."""
        self.observaciones[resumen.id] = _Observacion(propuesta_id, resumen)

    # ── Conversaciones ──────────────────────────────────────────────────────
    async def create_conversacion(self, c: Conversacion) -> Result[Conversacion, GraphError]:
        self.conversaciones[c.id] = c
        return Success(c)

    async def get_conversacion(self, id: str) -> Result[Conversacion, GraphError]:
        c = self.conversaciones.get(id)
        if c is None:
            return Failure(_err("NOT_FOUND", f"Conversación {id} no existe", "get_conversacion"))
        return Success(c)

    async def list_conversaciones(
        self, incluir_archivadas: bool
    ) -> Result[list[Conversacion], GraphError]:
        lista = [
            c for c in self.conversaciones.values() if incluir_archivadas or c.estado == "activa"
        ]
        return Success(sorted(lista, key=lambda c: c.updated_at, reverse=True))

    async def update_conversacion(
        self, id: str, titulo: str | None, estado: str | None, ahora: datetime
    ) -> Result[Conversacion, GraphError]:
        actual = self.conversaciones.get(id)
        if actual is None:
            return Failure(_err("NOT_FOUND", f"Conversación {id} no existe", "update_conversacion"))
        update: dict[str, Any] = {"updated_at": ahora}
        if titulo is not None:
            update["titulo"] = titulo
        if estado is not None:
            update["estado"] = estado
        nueva = actual.model_copy(update=update)
        self.conversaciones[id] = nueva
        return Success(nueva)

    async def touch_conversacion(self, id: str, ahora: datetime) -> Result[None, GraphError]:
        actual = self.conversaciones.get(id)
        if actual is None:
            return Failure(_err("NOT_FOUND", f"Conversación {id} no existe", "touch_conversacion"))
        self.conversaciones[id] = actual.model_copy(update={"updated_at": ahora})
        return Success(None)

    # ── Propuestas ──────────────────────────────────────────────────────────
    async def create_propuesta(self, p: Propuesta) -> Result[Propuesta, GraphError]:
        if p.conversacion_id not in self.conversaciones:
            return Failure(
                _err("NOT_FOUND", f"Conversación {p.conversacion_id} no existe", "create_propuesta")
            )
        self.propuestas[p.id] = p
        return Success(p)

    async def get_propuesta(self, id: str) -> Result[Propuesta, GraphError]:
        p = self.propuestas.get(id)
        if p is None:
            return Failure(_err("NOT_FOUND", f"Propuesta {id} no existe", "get_propuesta"))
        return Success(p)

    async def list_propuestas(
        self, estado: EstadoPropuesta | None, conversacion_id: str | None
    ) -> Result[list[Propuesta], GraphError]:
        lista = [
            p
            for p in self.propuestas.values()
            if (estado is None or p.estado == estado)
            and (conversacion_id is None or p.conversacion_id == conversacion_id)
        ]
        return Success(sorted(lista, key=lambda p: p.created_at, reverse=True))

    async def get_niveles(
        self, alumna_id: str, codigos: list[str]
    ) -> Result[dict[str, float | None], GraphError]:
        desconocidos = [c for c in codigos if c not in self.nombres]
        if desconocidos:
            return Failure(
                _err(
                    "NOT_FOUND",
                    "Conceptos inexistentes: " + ", ".join(desconocidos),
                    "get_niveles",
                    codigos=desconocidos,
                )
            )
        return Success({c: self.niveles.get(c) for c in codigos})

    async def existing_patrones(self, codigos: list[str]) -> Result[set[str], GraphError]:
        return Success({c for c in codigos if c in self.patrones})

    async def existing_conceptos(self, codigos: list[str]) -> Result[set[str], GraphError]:
        return Success({c for c in codigos if c in self.nombres})

    def _registrar(self, propuesta_id: str, codigo: str, nuevo: float | None, motivo: str) -> None:
        self.cambios.append(
            _Cambio(
                len(self.cambios), propuesta_id, codigo, self.niveles.get(codigo), nuevo, motivo
            )
        )
        if nuevo is None:
            self.niveles.pop(codigo, None)
        else:
            self.niveles[codigo] = nuevo

    async def approve_propuesta(
        self,
        p: Propuesta,
        alumna_id: str,
        observacion_id: str | None,
        cambios: list[CambioAAplicar],
        ahora: datetime,
    ) -> Result[list[CambioAplicado], GraphError]:
        op = "approve_propuesta"
        es_patron = p.tipo == TipoPropuesta.PATRON
        if not es_patron and observacion_id is None:
            return Failure(_err("INVALID", "Falta observacion_id", op))
        actual = self.propuestas.get(p.id)
        if actual is None:
            return Failure(_err("NOT_FOUND", f"Propuesta {p.id} no existe", op))
        if actual.estado != EstadoPropuesta.PENDIENTE:
            return Failure(_err("CONFLICT", f"Propuesta {p.id} no está pendiente", op))
        desconocidos = [c.concepto_codigo for c in cambios if c.concepto_codigo not in self.nombres]
        if desconocidos:
            return Failure(_err("NOT_FOUND", "Conceptos inexistentes", op, codigos=desconocidos))
        nuevos = {n.codigo for n in p.patrones_nuevos}
        if not es_patron:
            faltan = [c for c in p.patrones if c not in self.patrones and c not in nuevos]
            if faltan:
                return Failure(_err("NOT_FOUND", "Patrón no existe", op, codigos=faltan))
        for n in p.patrones_nuevos:
            self.add_patron(n.codigo, n.concepto_codigo, n.severidad)
        aplicados: list[CambioAplicado] = []
        if not es_patron and observacion_id is not None:
            for c in cambios:
                anterior = self.niveles.get(c.concepto_codigo)
                nuevo = nivel_a_aplicar(c, anterior)
                self._registrar(p.id, c.concepto_codigo, nuevo, "propuesta")
                aplicados.append(
                    CambioAplicado(
                        cambio_id=c.cambio_id,
                        concepto_codigo=c.concepto_codigo,
                        nivel_anterior=anterior,
                        nivel_nuevo=nuevo,
                    )
                )
            self.observaciones[observacion_id] = _Observacion(
                p.id,
                ObservacionResumen(
                    id=observacion_id,
                    fecha=ahora,
                    resumen=p.resumen,
                    direccion=p.direccion.value if p.direccion else "neutra",
                    intensidad=p.intensidad.value if p.intensidad else None,
                    conceptos=[c.concepto_codigo for c in cambios],
                    patrones=list(p.patrones),
                ),
            )
            if p.bloque_actual is not None:
                self.bloque_actual = p.bloque_actual
        self.propuestas[p.id] = con_niveles_aplicados(p, aplicados).model_copy(
            update={"estado": EstadoPropuesta.APROBADA, "resuelta_at": ahora}
        )
        return Success(aplicados)

    async def discard_propuesta(self, id: str, ahora: datetime) -> Result[None, GraphError]:
        op = "discard_propuesta"
        p = self.propuestas.get(id)
        if p is None:
            return Failure(_err("NOT_FOUND", f"Propuesta {id} no existe", op))
        if p.estado != EstadoPropuesta.PENDIENTE:
            return Failure(_err("CONFLICT", f"Propuesta {id} no está pendiente", op))
        self.propuestas[id] = p.model_copy(
            update={"estado": EstadoPropuesta.DESCARTADA, "resuelta_at": ahora}
        )
        return Success(None)

    def _contexto(self, p: Propuesta) -> list[ContextoReversion]:
        estimaciones = {c.concepto_codigo: c.estimacion_inicial for c in p.cambios}
        contexto: list[ContextoReversion] = []
        for cd in sorted(
            (c for c in self.cambios if c.propuesta_id == p.id and c.motivo == "propuesta"),
            key=lambda c: c.concepto_codigo,
        ):
            assert cd.nivel_nuevo is not None
            posteriores = any(
                o.concepto_codigo == cd.concepto_codigo and o.seq > cd.seq for o in self.cambios
            )
            contexto.append(
                ContextoReversion(
                    concepto_codigo=cd.concepto_codigo,
                    nivel_anterior=cd.nivel_anterior,
                    nivel_nuevo=cd.nivel_nuevo,
                    nivel_actual=self.niveles.get(cd.concepto_codigo),
                    hubo_cambios_posteriores=posteriores,
                    estimacion_inicial=estimaciones.get(cd.concepto_codigo),
                )
            )
        return contexto

    async def get_reversion_context(
        self, propuesta_id: str, alumna_id: str
    ) -> Result[list[ContextoReversion], GraphError]:
        p = self.propuestas.get(propuesta_id)
        if p is None:
            return Failure(_err("NOT_FOUND", f"Propuesta {propuesta_id} no existe", "ctx"))
        return Success(self._contexto(p))

    async def revert_propuesta(
        self, propuesta_id: str, alumna_id: str, ahora: datetime
    ) -> Result[None, GraphError]:
        op = "revert_propuesta"
        p = self.propuestas.get(propuesta_id)
        if p is None:
            return Failure(_err("NOT_FOUND", f"Propuesta {propuesta_id} no existe", op))
        codigos_patron = [n.codigo for n in p.patrones_nuevos]
        if p.tipo == TipoPropuesta.PATRON and codigos_patron:
            en_uso = [
                c
                for c in codigos_patron
                if any(c in o.resumen.patrones for o in self.observaciones.values())
            ]
            if en_uso:
                return Failure(
                    _err("CONFLICT", "Patrones en uso: " + ", ".join(en_uso), op, codigos=en_uso)
                )
        if p.estado != EstadoPropuesta.APROBADA:
            return Failure(_err("CONFLICT", f"Propuesta {propuesta_id} no está aprobada", op))
        for ctx in self._contexto(p):
            self._registrar(p.id, ctx.concepto_codigo, compute_reversion(ctx), "reversion")
        for codigo in codigos_patron if p.tipo == TipoPropuesta.PATRON else []:
            self.patrones.pop(codigo, None)
        # Las lecturas de Neo4j excluyen las observaciones revertidas (``revertida = false``).
        for oid in [o for o, ob in self.observaciones.items() if ob.propuesta_id == p.id]:
            del self.observaciones[oid]
        self.propuestas[propuesta_id] = p.model_copy(
            update={"estado": EstadoPropuesta.REVERTIDA, "resuelta_at": ahora}
        )
        return Success(None)

    # ── Lecturas ────────────────────────────────────────────────────────────
    def _ultimas(self, limite: int, codigo: str | None = None) -> list[ObservacionResumen]:
        obs = [
            o.resumen
            for o in self.observaciones.values()
            if codigo is None or codigo in o.resumen.conceptos
        ]
        return sorted(obs, key=lambda o: o.fecha, reverse=True)[:limite]

    async def get_estado_alumna(
        self, alumna_id: str, max_observaciones: int
    ) -> Result[EstadoAlumna, GraphError]:
        return Success(
            EstadoAlumna(
                bloque_actual=self.bloque_actual,
                conceptos=[
                    NivelConcepto(codigo=c, nombre=self.nombres[c], nivel=n)
                    for c, n in sorted(self.niveles.items())
                ],
                pendientes=sum(
                    1 for p in self.propuestas.values() if p.estado == EstadoPropuesta.PENDIENTE
                ),
                ultimas_observaciones=self._ultimas(max_observaciones),
            )
        )

    async def get_vecindario(
        self, codigo: str, alumna_id: str, max_observaciones: int, max_documentos: int
    ) -> Result[VecindarioConcepto, GraphError]:
        if codigo not in self.nombres:
            return Failure(
                _err(
                    "NOT_FOUND", f"Concepto {codigo} no existe", "get_vecindario", codigos=[codigo]
                )
            )
        return Success(
            VecindarioConcepto(
                codigo=codigo,
                nombre=self.nombres[codigo],
                bloque=codigo.split("-")[0],
                nivel=self.niveles.get(codigo),
                prerrequisitos=[
                    PrerrequisitoNivel(
                        codigo=q, nombre=self.nombres.get(q, q), nivel=self.niveles.get(q)
                    )
                    for q in self.prerrequisitos.get(codigo, [])
                ],
                observaciones=self._ultimas(max_observaciones, codigo),
                documentos=sorted(
                    self.documentos.get(codigo, []), key=lambda d: d.fecha, reverse=True
                )[:max_documentos],
            )
        )

    async def get_historial(
        self, codigo: str | None, desde: datetime | None, limite: int
    ) -> Result[list[ObservacionResumen], GraphError]:
        obs = [
            o
            for o in self._ultimas(len(self.observaciones), codigo)
            if desde is None or o.fecha >= desde
        ]
        return Success(obs[:limite])

    async def buscar_conceptos(
        self, texto: str, limite: int
    ) -> Result[list[ConceptoCoincidencia], GraphError]:
        return Success(rank_conceptos(texto, [(c, n, "") for c, n in self.nombres.items()], limite))

    async def buscar_patrones(
        self, texto: str | None, concepto: str | None, limite: int
    ) -> Result[list[PatronResumen], GraphError]:
        res = [
            p
            for p in self.patrones.values()
            if (concepto is None or p.concepto_codigo == concepto)
            and (not texto or texto.lower() in (p.nombre + " " + p.descripcion).lower())
        ]
        return Success(sorted(res, key=lambda p: p.codigo)[:limite])

    async def get_estado_linea(self, alumna_id: str) -> Result[EstadoLinea, GraphError]:
        ultimas = self._ultimas(1)
        return Success(
            EstadoLinea(
                bloque_actual=self.bloque_actual,
                pendientes=sum(
                    1 for p in self.propuestas.values() if p.estado == EstadoPropuesta.PENDIENTE
                ),
                ultima_observacion=ultimas[0].fecha if ultimas else None,
            )
        )

    async def get_grafo(self, alumna_id: str) -> Result[GrafoConocimiento, GraphError]:
        pendientes = conceptos_con_pendientes(list(self.propuestas.values()))
        dependientes: dict[str, list[str]] = {}
        for codigo, pres in self.prerrequisitos.items():
            for pre in pres:
                dependientes.setdefault(pre, []).append(codigo)
        nodos = []
        for codigo in sorted(self.nombres):
            obs = self._ultimas(len(self.observaciones), codigo)
            nodos.append(
                NodoGrafo(
                    codigo=codigo,
                    nombre=self.nombres[codigo],
                    bloque=codigo.split("-")[0],
                    nivel=self.niveles.get(codigo),
                    observaciones=len(obs),
                    ultima_observacion=obs[0].fecha if obs else None,
                    pendiente=codigo in pendientes,
                    dependientes=sorted(dependientes.get(codigo, [])),
                )
            )
        return Success(GrafoConocimiento(nodos=nodos))

    # ── Documentos y valoraciones ───────────────────────────────────────────
    async def create_documento(
        self,
        d: Documento,
        conversacion_id: str,
        conceptos: list[str],
        patrones: list[str],
        version_de: str | None,
    ) -> Result[Documento, GraphError]:
        op = "create_documento"
        if any(e.ejercicio.fuente != FuenteEjercicio.GENERADO for e in d.ejercicios):
            return Failure(_err("INVALID", "Los ejercicios de un documento son generados", op))
        if conversacion_id not in self.conversaciones:
            return Failure(_err("NOT_FOUND", f"Conversación {conversacion_id} no existe", op))
        if version_de is not None and version_de not in self.detalles:
            return Failure(_err("NOT_FOUND", f"Documento {version_de} no existe", op))
        sin_concepto = sorted(set(conceptos) - set(self.nombres))
        sin_concepto += sorted(
            c for e in d.ejercicios for c in e.conceptos if c not in self.nombres
        )
        if sin_concepto:
            return Failure(
                _err("NOT_FOUND", "Conceptos inexistentes: " + ", ".join(sin_concepto), op)
            )
        sin_patron = sorted(set(patrones) - set(self.patrones))
        if sin_patron:
            return Failure(_err("NOT_FOUND", "Patrones inexistentes: " + ", ".join(sin_patron), op))
        if d.id in self.detalles:
            return Failure(_err("DB_ERROR", f"Documento {d.id} ya existe", op))
        self.detalles[d.id] = DocumentoDetalle(
            **d.model_dump(exclude={"ejercicios"}),
            conversacion_id=conversacion_id,
            version_de=version_de,
            conceptos=sorted(set(conceptos)),
            patrones=sorted(set(patrones)),
            ejercicios_ids=[e.ejercicio.id for e in d.ejercicios],
        )
        for codigo in set(conceptos):
            self.add_documento(
                codigo,
                DocumentoResumen(id=d.id, titulo=d.titulo, tipo=d.tipo, fecha=d.created_at),
            )
        return Success(d)

    async def get_documento(self, id: str) -> Result[DocumentoDetalle, GraphError]:
        detalle = self.detalles.get(id)
        if detalle is None:
            return Failure(_err("NOT_FOUND", f"Documento {id} no existe", "get_documento"))
        return Success(detalle)

    async def list_documentos(
        self,
        tipo: str | None,
        texto: str | None,
        limite: int,
        conversacion_id: str | None = None,
    ) -> Result[list[DocumentoListado], GraphError]:
        aguja = texto.strip().lower() if texto else ""

        def coincide(d: DocumentoDetalle) -> bool:
            if aguja in d.titulo.lower():
                return True
            return any(
                aguja in c.lower() or aguja in self.nombres.get(c, "").lower() for c in d.conceptos
            )

        encontrados = [d for d in self.detalles.values() if (tipo is None or d.tipo == tipo)]
        encontrados = [d for d in encontrados if coincide(d)]
        if conversacion_id is not None:
            encontrados = [d for d in encontrados if d.conversacion_id == conversacion_id]
        encontrados.sort(key=lambda d: (d.created_at, d.id), reverse=True)
        return Success(
            [
                DocumentoListado(
                    id=d.id,
                    titulo=d.titulo,
                    tipo=d.tipo,
                    version=d.version,
                    fecha=d.created_at,
                    conceptos=[
                        ConceptoDocumento(codigo=c, nombre=self.nombres.get(c, c))
                        for c in sorted(d.conceptos)
                    ],
                    archivos=[
                        ArchivoResumen(variante=a.variante, paginas=a.paginas) for a in d.archivos
                    ],
                    valoraciones=[
                        {"positiva": v.positiva, "motivo": v.motivo} for v in d.valoraciones
                    ],
                    verificacion=d.verificacion,
                )
                for d in encontrados[: max(1, min(limite, 200))]
            ]
        )

    async def list_documentos_en_raiz(self, raiz: str) -> Result[list[DocumentoEnRaiz], GraphError]:
        return Success(
            [
                DocumentoEnRaiz(id=d.id, archivos=d.archivos)
                for d in sorted(self.detalles.values(), key=lambda d: d.id)
                if d.raiz_documentos == raiz
            ]
        )

    async def update_raiz_documentos(self, ids: list[str], nueva: str) -> Result[int, GraphError]:
        if self.fail_update_raiz is not None:
            return Failure(self.fail_update_raiz)
        n = 0
        for id in dict.fromkeys(ids):
            d = self.detalles.get(id)
            if d is not None:
                self.detalles[id] = d.model_copy(update={"raiz_documentos": nueva})
                n += 1
        return Success(n)

    async def create_valoracion(
        self, v: Valoracion, documento_id: str
    ) -> Result[Valoracion, GraphError]:
        d = self.detalles.get(documento_id)
        if d is None:
            return Failure(
                _err("NOT_FOUND", f"Documento {documento_id} no existe", "create_valoracion")
            )
        nuevo = d.model_copy(update={"valoraciones": [*d.valoraciones, v]})
        self.detalles[documento_id] = nuevo
        resumen = [{"positiva": x.positiva, "motivo": x.motivo} for x in nuevo.valoraciones]
        for codigo, docs in self.documentos.items():
            self.documentos[codigo] = [
                r.model_copy(update={"valoraciones": resumen}) if r.id == documento_id else r
                for r in docs
            ]
        return Success(v)

    async def get_referencias(self, codigo: str, n: int) -> Result[list[Ejercicio], GraphError]:
        refs = [e for e in self.referencias.get(codigo, []) if e.fuente != FuenteEjercicio.GENERADO]
        return Success(refs[: max(1, min(n, 200))])
