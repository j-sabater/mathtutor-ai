"""Subflujo ``DocumentGeneration`` (spec 02 §A5, spec 05 §9.5).

``plan`` (LLM: documento JSON con briefing + referencias) → por elemento: normalizar, ``verify``
(SymPy, con la anti-copia de spec 03 §A9) y comprobar que se puede imprimir → si falla,
regenerar ese elemento (como máximo ``MAX_REGENERACIONES`` veces) o descartarlo → ``render``
→ ``compile`` (si falla, ``corregir_latex`` con el log, máximo ``MAX_CORRECCIONES_LATEX``) →
``store`` (PDFs + ``.tex`` + nodo ``Documento``; si el grafo falla, se borran los archivos).

Todo lo que escribe el LLM se trata como no fiable: antes de verificar, cada campo se normaliza
(saltos de línea, espacios) y se rechaza si lleva caracteres de control, sustitutos, no asignados
o de uso privado, o si es demasiado largo (las expresiones regulares del proceso principal no
deben ver entradas enormes). Este módulo no usa SymPy (R12): el ``Ejercicio`` del grafo, cuyo
``LatexString`` se valida con ``latex2sympy2``, se construye en el proceso de SymPy.

Presupuesto de intentos (ruling R24, spec 02 §A5 "regenerar … máx. 3"): cada elemento tiene
``MAX_INTENTOS`` = la generación inicial + ``MAX_REGENERACIONES``. El plan es el primer intento de
cada elemento. Si el reparto (o un campo del documento) no es válido, se pide una corrección y
cuenta como un intento más de todos. Cada regeneración de un elemento suma uno a ese elemento.

Reglas de contenido (spec 03 §A3.1): el plan se valida antes de verificar. Un ejercicio que lo
sustituye (regenerado o cambiado por ``corregir_latex``) debe conservar el tipo y la dificultad
pedidos, de modo que el orden y el reparto se mantienen; si no, es un intento fallido (o, en la
corrección, se revierte). El documento final se vuelve a validar antes de compilar.

``run`` nunca lanza salvo ``CancelledError``: antes de guardar no hay archivos; el guardado
(PDFs, ``.tex`` y grafo, con su compensación) no se interrumpe a medias: si cancelan durante
él, se espera a que termine y después se relanza la cancelación.
"""

from __future__ import annotations

import asyncio
import json
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, TypeVar

import structlog
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.documents.compiler import CompiledPdf, CompileError
from mathtutor.documents.latex_safe import caracteres_invalidos
from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    ErrorTipico,
    SerieEjercicios,
    TipoDocumento,
    ordenar_serie,
    reparto_dificultad,
    secuencia_dificultad,
    validar_orden,
    validar_reparto,
)
from mathtutor.documents.oracle import Oraculo
from mathtutor.documents.render import PLANTILLA_VERSION, render_documento
from mathtutor.documents.solver import resolver_ejercicio
from mathtutor.documents.verification import (
    VerificacionEjercicio,
    verificar_ejercicio,
    verificar_error_tipico,
)
from mathtutor.domain.entities import Ejercicio, FuenteEjercicio, TipoEjercicio, generate_id
from mathtutor.domain.memory import (
    ArchivoDocumento,
    DescartadoDocumento,
    Documento,
    EjercicioDocumento,
    VerificacionDocumento,
)
from mathtutor.llm.protocol import LLMContentBlock

if TYPE_CHECKING:
    from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
    from mathtutor.agent.tools.protocols import SymPyToolProtocol
    from mathtutor.core.clock import Clock
    from mathtutor.documents.compiler import LatexCompilerProtocol
    from mathtutor.documents.store import DocumentStoreSaga, StoredFile
    from mathtutor.graph.repositories import MemoryRepository
    from mathtutor.llm.agent_factory import AgentLLMFactory

logger = structlog.get_logger(__name__)

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

#: Regeneraciones por elemento (spec 02 §A5, spec 05 §9.5: "máx. 3"; ruling R24).
MAX_REGENERACIONES: Final = 3
#: Intentos por elemento: la generación inicial + las regeneraciones; después se descarta.
MAX_INTENTOS: Final = 1 + MAX_REGENERACIONES
#: Reintentos de compilación con el log del error (spec 05 §9.5).
MAX_CORRECCIONES_LATEX: Final = 2
#: Longitud máxima de un campo LaTeX y de un campo de prosa del LLM (tras normalizar).
MAX_CARACTERES_LATEX: Final = 2000
MAX_CARACTERES_TEXTO: Final = 4000
#: Ejercicios de una serie si el encargo no dice otra cosa (spec 03 §A3.1).
N_SERIE_POR_DEFECTO: Final = 5
#: Máximo de ejercicios de una serie, también sumando sus bloques (spec 03 §A8).
MAX_EJERCICIOS: Final = 20
#: Mínimo de ejercicios de práctica de unos apuntes (spec 03 §A3.1).
MIN_PRACTICA: Final = 3
#: Referencias por concepto (anti-copia) y en el prompt (spec 02 §A5: 1–3).
N_REFERENCIAS: Final = 3
#: Cola del log de compilación que se pasa al LLM.
MAX_LOG_PROMPT: Final = 3000
MAX_MOTIVO: Final = 500

MENSAJE_SIN_CARPETA: Final = "Elige una carpeta de documentos en Ajustes"

#: Minutos estimados por dificultad (``Ejercicio.tiempo_estimado``).
_TIEMPO_POR_DIFICULTAD: Final = {1: 5, 2: 8, 3: 12, 4: 15, 5: 20}

_PLANTILLA: Final[dict[TipoDocumento, str]] = {
    "serie_ejercicios": "serie",
    "apuntes": "apuntes",
    "ejemplo_resuelto": "ejemplo",
}
_ESQUEMA: Final[dict[TipoDocumento, type[SerieEjercicios | Apuntes | EjemploResuelto]]] = {
    "serie_ejercicios": SerieEjercicios,
    "apuntes": Apuntes,
    "ejemplo_resuelto": EjemploResuelto,
}
_CATEGORIAS_PROHIBIDAS: Final = frozenset({"Cs", "Cn", "Co"})

DocumentoLLM = SerieEjercicios | Apuntes | EjemploResuelto
Progreso = Callable[[str], Awaitable[None]]


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Bloque(_Modelo):
    """Parte de una serie que se pide al LLM por separado (R43)."""

    descripcion: Annotated[
        str, Field(min_length=1, description="Qué ejercicios lleva el bloque, sin decir cuántos")
    ]
    n: Annotated[int, Field(ge=1, le=MAX_EJERCICIOS, description="Cuántos ejercicios")]


def _suma_maxima(bloques: list[Bloque]) -> list[Bloque]:
    total = sum(b.n for b in bloques)
    if total > MAX_EJERCICIOS:
        raise ValueError(f"los bloques suman {total} ejercicios y el máximo es {MAX_EJERCICIOS}")
    return bloques


Bloques = Annotated[list[Bloque], AfterValidator(_suma_maxima)]


class Encargo(_Modelo):
    """Lo que pide la herramienta ``generar_documento`` (spec 03 §A8)."""

    tipo: TipoDocumento
    encargo: Annotated[str, Field(min_length=1)]
    conceptos: Annotated[list[str], Field(min_length=1)]
    patrones: list[str] = Field(default_factory=list)
    n_ejercicios: Annotated[int, Field(ge=1, le=MAX_EJERCICIOS)] | None = None
    #: Solo en series; si hay bloques, su suma sustituye a ``n_ejercicios`` (R43).
    bloques: Bloques = Field(default_factory=list)
    version_de: str | None = None


class ResultadoGeneracion(_Modelo):
    """Documento guardado y resumen de la verificación para la tarjeta."""

    documento: Documento
    verificados: int
    descartados: list[str]
    por_que: str = ""


class GenerationError(_Modelo):
    """Fallo del subflujo. ``log`` y ``tex_id`` solo en ``COMPILE`` (spec 05 §13)."""

    code: Literal["NO_FOLDER", "INVALID", "LLM", "ALL_DISCARDED", "COMPILE", "STORE", "GRAPH"]
    message: str
    log: str = ""
    tex_id: str | None = None


# ── Normalización de la salida del LLM ─────────────────────────────────


def _es_campo_latex(clave: str) -> bool:
    return clave == "latex" or clave.endswith("_latex")


def normalizar_texto(valor: str, *, latex: bool) -> Result[str, str]:
    """Normaliza un campo de texto del LLM o dice por qué se rechaza.

    ``\\r\\n``/``\\r`` → ``\\n``; rechaza caracteres de control (salvo ``\\n``/``\\t``), de
    formato, sustitutos, no asignados y de uso privado; colapsa los espacios (en LaTeX, todo
    espacio en blanco; en prosa, dentro de cada línea y las líneas en blanco repetidas) y
    limita la longitud.
    """
    texto = valor.replace("\r\n", "\n").replace("\r", "\n")
    for c in texto:
        if unicodedata.category(c) in _CATEGORIAS_PROHIBIDAS:
            return Failure(f"carácter no permitido: U+{ord(c):04X}")
    motivo = caracteres_invalidos(texto)
    if motivo is not None:
        return Failure(motivo)
    if latex:
        texto = " ".join(texto.split())
        maximo = MAX_CARACTERES_LATEX
    else:
        lineas = [" ".join(linea.split()) for linea in texto.split("\n")]
        parrafos: list[str] = []
        for linea in lineas:
            if linea or (parrafos and parrafos[-1]):
                parrafos.append(linea)
        texto = "\n".join(parrafos).strip()
        maximo = MAX_CARACTERES_TEXTO
    if len(texto) > maximo:
        return Failure(f"campo demasiado largo ({len(texto)} > {maximo} caracteres)")
    return Success(texto)


def _normalizar_valor(valor: Any, clave: str, ruta: str) -> Result[Any, str]:
    if isinstance(valor, str):
        r = normalizar_texto(valor, latex=_es_campo_latex(clave))
        return r.alt(lambda m: f"{ruta}: {m}")
    if isinstance(valor, dict):
        salida: dict[str, Any] = {}
        for k, v in valor.items():
            r = _normalizar_valor(v, k, f"{ruta}.{k}" if ruta else k)
            if isinstance(r, Failure):
                return r
            salida[k] = r.unwrap()
        return Success(salida)
    if isinstance(valor, list):
        elementos: list[Any] = []
        for i, v in enumerate(valor):
            r = _normalizar_valor(v, clave, f"{ruta}[{i}]")
            if isinstance(r, Failure):
                return r
            elementos.append(r.unwrap())
        return Success(elementos)
    return Success(valor)


def normalizar_salida(modelo: M) -> Result[M, str]:
    """Aplica ``normalizar_texto`` a todos los campos de texto de ``modelo``."""
    r = _normalizar_valor(modelo.model_dump(), "", "")
    if isinstance(r, Failure):
        return Failure(r.failure())
    try:
        normalizado = type(modelo).model_validate(r.unwrap())
    except ValidationError as exc:
        return Failure(f"salida no válida tras normalizar: {exc.error_count()} errores")
    if isinstance(normalizado, EjercicioGenerado) and not normalizado.enunciado:
        return Failure("enunciado vacío")
    return Success(normalizado)


def _normalizar_cabecera(doc: DocumentoLLM) -> Result[None, str]:
    """Campos del documento que no son elementos verificables (título, por qué…)."""
    campos: dict[str, Any] = {"titulo": doc.titulo, "por_que": doc.por_que}
    if isinstance(doc, Apuntes):
        campos["idea_clave"] = doc.idea_clave
        campos["procedimiento"] = [p.model_dump() for p in doc.procedimiento]
    r = _normalizar_valor(campos, "", "")
    if isinstance(r, Failure):
        return Failure(r.failure())
    if not r.unwrap()["titulo"]:
        return Failure("el título está vacío")
    return Success(None)


def _cabecera_normalizada(doc: DocumentoLLM) -> DocumentoLLM:
    """``doc`` con la cabecera normalizada (ya validada con ``_normalizar_cabecera``)."""
    cambios: dict[str, Any] = {
        "titulo": normalizar_texto(doc.titulo, latex=False).unwrap(),
        "por_que": normalizar_texto(doc.por_que, latex=False).unwrap(),
    }
    if isinstance(doc, Apuntes):
        cambios["idea_clave"] = normalizar_texto(doc.idea_clave, latex=False).unwrap()
        cambios["procedimiento"] = [normalizar_salida(p).unwrap() for p in doc.procedimiento]
    return doc.model_copy(update=cambios)


# ── Ejercicio del grafo (en el proceso de SymPy) ───────────────────────


def ejercicio_para_grafo(datos: dict[str, Any]) -> Ejercicio:
    """Construye el ``Ejercicio`` del grafo. Se ejecuta en el proceso de SymPy (R12).

    ``enunciado_latex`` es un ``LatexString`` (se valida con ``latex2sympy2``); la solución
    se guarda solo si también se puede leer.
    """
    base = {k: v for k, v in datos.items() if k != "solucion_canonica_latex"}
    ejercicio = Ejercicio.model_validate(base)
    solucion = datos.get("solucion_canonica_latex")
    if solucion:
        try:
            ejercicio = Ejercicio.model_validate({**base, "solucion_canonica_latex": solucion})
        except ValidationError:
            pass
    return ejercicio


def _datos_ejercicio(ej: EjercicioGenerado) -> dict[str, Any]:
    principal = ej.objetivo_latex
    if ej.tipo == "optimizacion" and ej.planteamiento_latex:
        principal = ej.planteamiento_latex[0]
    return {
        "id": generate_id(),
        "enunciado_latex": principal,
        "enunciado_texto": ej.enunciado,
        "tipo": TipoEjercicio(ej.tipo).value,
        "dificultad": ej.dificultad,
        "tiempo_estimado": _TIEMPO_POR_DIFICULTAD[ej.dificultad],
        "fuente": FuenteEjercicio.GENERADO.value,
        "metadata_json": json.dumps(
            {"patrones_objetivo": ej.patrones_objetivo, "referencia_id": ej.referencia_id},
            ensure_ascii=False,
        ),
        "solucion_canonica_latex": ej.solucion_latex or None,
        "pasos_solucion": [p.latex for p in ej.pasos],
    }


# ── Estado interno ─────────────────────────────────────────────────────


@dataclass
class _Elemento:
    """Un ejercicio o error típico del documento, con su estado de verificación."""

    etiqueta: str
    valor: EjercicioGenerado | ErrorTipico
    intentos: int
    verificacion: VerificacionEjercicio | None = None
    ejercicio_grafo: Ejercicio | None = None
    descartado: str | None = None
    #: Tipo y dificultad que pidió el plan (A3.1); un sustituto debe conservarlos.
    pedido: tuple[str, int] | None = None
    #: Posición de su bloque en la serie (R43); 0 si no hay bloques.
    bloque: int = 0

    def __post_init__(self) -> None:
        if self.pedido is None and isinstance(self.valor, EjercicioGenerado):
            self.pedido = (self.valor.tipo, self.valor.dificultad)

    @property
    def es_error(self) -> bool:
        return isinstance(self.valor, ErrorTipico)


@dataclass
class _Contexto:
    encargo: Encargo
    fecha: date
    raiz: Path
    version: int
    briefing: str
    referencias: list[Ejercicio]
    runner: SymPyProcessRunner
    progreso: Progreso
    elementos: list[_Elemento] = field(default_factory=list)


def _resumen(ej: EjercicioGenerado) -> str:
    """Lo que distingue un ejercicio de otro: sus curvas o su objetivo."""
    return " ; ".join(ej.planteamiento_latex) or ej.objetivo_latex


def _clave(ej: EjercicioGenerado) -> tuple[str, frozenset[str]]:
    datos = ej.planteamiento_latex or [ej.objetivo_latex]
    return ej.tipo, frozenset("".join(d.split()) for d in datos)


def _repetido(ctx: _Contexto, e: _Elemento) -> _Elemento | None:
    """Elemento ya verificado del documento con el mismo ejercicio que ``e``."""
    if not isinstance(e.valor, EjercicioGenerado):
        return None
    clave = _clave(e.valor)
    for otro in ctx.elementos:
        if otro is e or otro.verificacion is None or not isinstance(otro.valor, EjercicioGenerado):
            continue
        if _clave(otro.valor) == clave and otro.etiqueta != e.etiqueta:
            return otro
    return None


def _motivo(v: VerificacionEjercicio) -> str:
    fallos = [f"{c.nombre}: {c.detalle}" if c.detalle else c.nombre for c in v.checks if not c.ok]
    return ("; ".join(fallos) or "sin comprobaciones")[:MAX_MOTIVO]


def _reglas_serie_entregada(serie: SerieEjercicios, total: int) -> Result[None, str]:
    """A3.1 sobre la serie que se va a entregar: de fácil a difícil y, si no se descartó nada,
    el reparto completo. Con descartes el reparto ya no puede cumplirse (spec 05 §13: se
    descarta y la tarjeta lo dice), pero el orden sí."""
    if len(serie.ejercicios) == total:
        return validar_reparto(serie, total)
    return validar_orden(serie)


def _reglas_por_bloque(serie: SerieEjercicios, elementos: list[_Elemento]) -> Result[None, str]:
    """A3.1 en cada bloque del encargo (R43); sin bloques, en la serie entera."""
    for _, grupo in groupby(elementos, key=lambda e: e.bloque):
        tramo = list(grupo)
        quedan = [
            e.valor
            for e in tramo
            if e.descartado is None and isinstance(e.valor, EjercicioGenerado)
        ]
        if not quedan:
            continue
        reglas = _reglas_serie_entregada(
            serie.model_copy(update={"ejercicios": quedan}), total=len(tramo)
        )
        if isinstance(reglas, Failure):
            return reglas
    return Success(None)


def _unir(series: list[SerieEjercicios]) -> SerieEjercicios:
    """Una sola serie con los bloques en su orden (R43)."""
    if len(series) == 1:
        return series[0]
    return SerieEjercicios(
        titulo=", ".join(dict.fromkeys(s.titulo for s in series)),
        ejercicios=[e for s in series for e in s.ejercicios],
        por_que=" ".join(s.por_que for s in series),
    )


def _verificaciones(ctx: _Contexto) -> list[VerificacionEjercicio]:
    return [
        e.verificacion for e in ctx.elementos if e.descartado is None and e.verificacion is not None
    ]


def _json(modelo: BaseModel) -> str:
    return modelo.model_dump_json(indent=1)


def _elementos_de(doc: DocumentoLLM) -> list[tuple[str, EjercicioGenerado | ErrorTipico]]:
    """Elementos verificables en el orden de ``render_documento``."""
    if isinstance(doc, SerieEjercicios):
        n = len(doc.ejercicios)
        return [(f"ejercicio {i + 1}/{n}", e) for i, e in enumerate(doc.ejercicios)]
    if isinstance(doc, EjemploResuelto):
        return [("ejercicio 1/1", doc.ejercicio)]
    ejercicios = [*doc.ejemplos_resueltos, *doc.practica]
    n = len(ejercicios)
    m = len(doc.errores_tipicos)
    return [(f"ejercicio {i + 1}/{n}", e) for i, e in enumerate(ejercicios)] + [
        (f"error típico {i + 1}/{m}", e) for i, e in enumerate(doc.errores_tipicos)
    ]


async def _sin_interrumpir(coro: Awaitable[T]) -> T:
    """Espera a ``coro`` aunque cancelen al llamador; después relanza la cancelación."""
    tarea = asyncio.ensure_future(coro)
    cancelado = False
    while not tarea.done():
        try:
            await asyncio.shield(tarea)
        except asyncio.CancelledError:
            if tarea.done() and tarea.cancelled():
                raise
            cancelado = True
    resultado = tarea.result()
    if cancelado:
        raise asyncio.CancelledError
    return resultado


class DocumentGeneration:
    """Genera, verifica, compila y guarda un documento (spec 02 §A5)."""

    def __init__(
        self,
        llm_factory: AgentLLMFactory,
        sympy: SymPyToolProtocol,
        compiler: LatexCompilerProtocol,
        store: DocumentStoreSaga,
        memory: MemoryRepository,
        clock: Clock,
        prompts: PromptTemplatesV2,
        *,
        sympy_timeout_s: float = 10.0,
        compile_timeout_s: float = 60.0,
        temperature: float = 0.7,
        briefing_variant: Literal["grafo", "log_plano"] = "grafo",
        runner: SymPyProcessRunner | None = None,
    ) -> None:
        self._llm_factory = llm_factory
        self._sympy = sympy
        self._compiler = compiler
        self._store = store
        self._memory = memory
        self._clock = clock
        self._prompts = prompts
        self._sympy_timeout = sympy_timeout_s
        self._compile_timeout = compile_timeout_s
        self._temperature = temperature
        self._briefing_variant: Literal["grafo", "log_plano"] = briefing_variant
        self._runner = runner

    # ── API ─────────────────────────────────────────────────────────────
    async def run(
        self, encargo: Encargo, conversacion_id: str, on_progress: Progreso
    ) -> Result[ResultadoGeneracion, GenerationError]:
        """Ejecuta el subflujo; ``Failure`` con ``GenerationError`` si no hay documento.

        Sin carpeta de documentos (o sin permiso de escritura) falla antes de llamar al LLM.
        """
        raiz = await self._raiz_escribible()
        if raiz is None:
            return Failure(GenerationError(code="NO_FOLDER", message=MENSAJE_SIN_CARPETA))
        # A partir de aquí la carpeta existe y admite escritura (sonda real del store).
        runner, propio = self._resolver_runner()
        try:
            return await self._run(encargo, conversacion_id, on_progress, raiz, runner)
        finally:
            if propio:
                runner.close()

    # ── Fases ───────────────────────────────────────────────────────────
    async def _run(
        self,
        encargo: Encargo,
        conversacion_id: str,
        on_progress: Progreso,
        raiz: Path,
        runner: SymPyProcessRunner,
    ) -> Result[ResultadoGeneracion, GenerationError]:
        preparado = await self._preparar(encargo, on_progress, raiz, runner)
        if isinstance(preparado, Failure):
            return Failure(preparado.failure())
        ctx = preparado.unwrap()

        plan = await self._planificar(ctx)
        if isinstance(plan, Failure):
            return Failure(plan.failure())
        doc, ctx.elementos = plan.unwrap()
        for elemento in ctx.elementos:
            await self._verificar_elemento(ctx, elemento)

        ensamblado = self._ensamblar(doc, ctx.elementos)
        if isinstance(ensamblado, Failure):
            return Failure(ensamblado.failure())
        compilado = await self._compilar(ctx, ensamblado.unwrap())
        if isinstance(compilado, Failure):
            return Failure(compilado.failure())
        doc_final, tex, pdfs = compilado.unwrap()

        await self._avisar(ctx, "Guardando el documento…")
        guardado = await _sin_interrumpir(self._guardar(ctx, conversacion_id, doc_final, tex, pdfs))
        if isinstance(guardado, Failure):
            return Failure(guardado.failure())
        verificados = [e for e in ctx.elementos if e.descartado is None]
        return Success(
            ResultadoGeneracion(
                documento=guardado.unwrap(),
                verificados=len(verificados),
                descartados=self._descartados(ctx),
                por_que=doc_final.por_que,
            )
        )

    async def _preparar(
        self,
        encargo: Encargo,
        on_progress: Progreso,
        raiz: Path,
        runner: SymPyProcessRunner,
    ) -> Result[_Contexto, GenerationError]:
        invalido = await self._codigos_inexistentes(encargo)
        if invalido is not None:
            return Failure(invalido)
        version = 1
        if encargo.version_de is not None:
            anterior = await self._memory.get_documento(encargo.version_de)
            if isinstance(anterior, Failure):
                return Failure(
                    GenerationError(
                        code="GRAPH",
                        message=f"No se puede leer el documento anterior: "
                        f"{anterior.failure().message}",
                    )
                )
            version = anterior.unwrap().version + 1

        referencias: list[Ejercicio] = []
        vistos: set[str] = set()
        for codigo in encargo.conceptos:
            refs = await self._memory.get_referencias(codigo, N_REFERENCIAS)
            if isinstance(refs, Failure):
                return Failure(
                    GenerationError(
                        code="GRAPH",
                        message=f"No se pueden leer las referencias: {refs.failure().message}",
                    )
                )
            for r in refs.unwrap():
                if r.id not in vistos:
                    vistos.add(r.id)
                    referencias.append(r)

        return Success(
            _Contexto(
                encargo=encargo,
                fecha=self._clock.now().astimezone().date(),
                raiz=raiz,
                version=version,
                briefing=await self._briefing(),
                referencias=referencias,
                runner=runner,
                progreso=on_progress,
            )
        )

    async def _codigos_inexistentes(self, encargo: Encargo) -> GenerationError | None:
        """``INVALID`` que nombra los códigos que no están en el grafo (antes de llamar al LLM).

        Los códigos los escribe el modelo de chat: uno inventado se detecta aquí y no tras
        minutos de generación, y el mensaje le dice cuál corregir.
        """
        conceptos = await self._memory.existing_conceptos(list(encargo.conceptos))
        patrones = await self._memory.existing_patrones(list(encargo.patrones))
        for r in (conceptos, patrones):
            if isinstance(r, Failure):
                return GenerationError(
                    code="GRAPH",
                    message=f"No se pueden comprobar los códigos: {r.failure().message}",
                )
        faltan_c = [c for c in dict.fromkeys(encargo.conceptos) if c not in conceptos.unwrap()]
        faltan_p = [p for p in dict.fromkeys(encargo.patrones) if p not in patrones.unwrap()]
        partes: list[str] = []
        if faltan_c:
            partes.append(
                f"Conceptos inexistentes: {', '.join(faltan_c)} (resuélvelos con buscar_concepto)"
            )
        if faltan_p:
            partes.append(
                f"Patrones inexistentes: {', '.join(faltan_p)} (búscalos con buscar_patrones)"
            )
        if not partes:
            return None
        return GenerationError(
            code="INVALID", message="; ".join(partes) + ". No se ha generado nada."
        )

    async def _planificar(
        self, ctx: _Contexto
    ) -> Result[tuple[DocumentoLLM, list[_Elemento]], GenerationError]:
        """Plan del documento y sus elementos; una serie por bloques se pide bloque a bloque.

        El LLM no cuenta bien en series largas con varios tipos (R43): cada bloque es una
        llamada con su número de ejercicios y solo se corrige el que falla.
        """
        await self._avisar(ctx, "Generando el documento…")
        bloques = ctx.encargo.bloques if ctx.encargo.tipo == "serie_ejercicios" else []
        if not bloques:
            plan = await self._planificar_parte(ctx, None)
            if isinstance(plan, Failure):
                return Failure(plan.failure())
            doc, intentos = plan.unwrap()
            return Success((doc, [_Elemento(e, v, intentos) for e, v in _elementos_de(doc)]))
        series: list[SerieEjercicios] = []
        origen: list[tuple[int, int]] = []
        for i, bloque in enumerate(bloques):
            await self._avisar(ctx, f"Preparando el bloque {i + 1}/{len(bloques)}…")
            plan = await self._planificar_parte(ctx, bloque)
            if isinstance(plan, Failure):
                return Failure(plan.failure())
            serie, intentos = plan.unwrap()
            assert isinstance(serie, SerieEjercicios)  # los bloques solo existen en series
            series.append(serie)
            origen += [(intentos, i)] * len(serie.ejercicios)
        doc = _unir(series)
        elementos = [
            _Elemento(e, v, intentos, bloque=i)
            for (e, v), (intentos, i) in zip(_elementos_de(doc), origen, strict=True)
        ]
        return Success((doc, elementos))

    async def _planificar_parte(
        self, ctx: _Contexto, bloque: Bloque | None
    ) -> Result[tuple[DocumentoLLM, int], GenerationError]:
        """Plan del LLM; el reparto y la cabecera se validan antes de verificar (A3.1)."""
        tipo = ctx.encargo.tipo
        texto = bloque.descripcion if bloque is not None else ctx.encargo.encargo
        n = bloque.n if bloque is not None else ctx.encargo.n_ejercicios
        correccion: dict[str, str] | None = None
        problema = ""
        for intento in range(1, MAX_INTENTOS + 1):
            system = self._render_prompt(
                _PLANTILLA[tipo], **self._ctx_prompt(ctx, n), correccion=correccion
            )
            if isinstance(system, Failure):
                return Failure(system.failure())
            r = await self._llamar_llm(system.unwrap(), texto, _ESQUEMA[tipo])
            if isinstance(r, Failure):
                return Failure(
                    GenerationError(code="LLM", message=f"El modelo falló: {r.failure()}")
                )
            doc = r.unwrap()
            if isinstance(doc, SerieEjercicios):
                doc = ordenar_serie(doc)
            valido = self._validar_plan(doc, n)
            if isinstance(valido, Success):
                return Success((_cabecera_normalizada(doc), intento))
            problema = valido.failure()
            logger.info("plan_corregido", intento=intento, problema=problema)
            correccion = {"problema": problema, "anterior": _json(doc)}
        return Failure(
            GenerationError(
                code="LLM",
                message=f"El modelo no respetó el formato del documento tras {MAX_INTENTOS} "
                f"intentos: {problema}",
            )
        )

    def _validar_plan(self, doc: DocumentoLLM, n: int | None) -> Result[None, str]:
        if isinstance(doc, SerieEjercicios):
            reparto = validar_reparto(doc, n or N_SERIE_POR_DEFECTO)
            if isinstance(reparto, Failure):
                return reparto
        return _normalizar_cabecera(doc)

    async def _verificar_elemento(self, ctx: _Contexto, e: _Elemento) -> None:
        """Verifica ``e`` y lo regenera hasta agotar sus intentos; si no, lo descarta."""
        while True:
            await self._avisar(ctx, f"Verificando {e.etiqueta}…")
            motivo = await self._comprobar(ctx, e)
            if motivo is None:
                return
            nuevo: EjercicioGenerado | ErrorTipico | None = None
            while nuevo is None and e.intentos < MAX_INTENTOS:
                e.intentos += 1
                await self._avisar(ctx, f"Regenerando {e.etiqueta}…")
                r = await self._regenerar(ctx, e, motivo)
                if isinstance(r, Failure):
                    motivo = r.failure()
                else:
                    nuevo = r.unwrap()
            if nuevo is None:
                e.descartado = motivo
                e.verificacion = None
                e.ejercicio_grafo = None
                logger.info("elemento_descartado", elemento=e.etiqueta, motivo=motivo)
                return
            e.valor = nuevo

    async def _comprobar(self, ctx: _Contexto, e: _Elemento) -> str | None:
        """``None`` si ``e`` queda verificado (y listo para el grafo); si no, el motivo."""
        normal = normalizar_salida(e.valor)
        if isinstance(normal, Failure):
            return f"texto no válido: {normal.failure()}"
        valor = normal.unwrap()
        e.valor = valor
        if isinstance(valor, EjercicioGenerado) and e.pedido is not None:
            tipo, dificultad = e.pedido
            if (valor.tipo, valor.dificultad) != (tipo, dificultad):
                return (
                    f"reglas de contenido (A3.1): se pidió tipo {tipo} y dificultad {dificultad}, "
                    f"y llegó tipo {valor.tipo} y dificultad {valor.dificultad}"
                )
        if isinstance(valor, ErrorTipico):
            checks = await verificar_error_tipico(
                valor, self._sympy, timeout_s=self._sympy_timeout, runner=ctx.runner
            )
            v = VerificacionEjercicio(
                verificado=bool(checks) and all(c.ok for c in checks), checks=checks
            )
            if not v.verificado:
                return _motivo(v)
            e.verificacion = v
            return None
        resuelto = await resolver_ejercicio(
            valor, self._sympy, timeout_s=self._sympy_timeout, runner=ctx.runner
        )
        if isinstance(resuelto, Failure):
            return f"{resuelto.failure()}"[:MAX_MOTIVO]
        valor = resuelto.unwrap()
        e.valor = valor
        repetido = _repetido(ctx, e)
        if repetido is not None:
            return f"repetido: es igual que el {repetido.etiqueta}; escribe uno distinto"
        v = await verificar_ejercicio(
            valor,
            self._sympy,
            ctx.referencias,
            timeout_s=self._sympy_timeout,
            runner=ctx.runner,
        )
        if not v.verificado:
            return _motivo(v)
        imprimible = render_documento(
            EjemploResuelto(titulo="-", ejercicio=valor, por_que=""), [v], ctx.fecha
        )
        if isinstance(imprimible, Failure):
            return f"LaTeX no admitido: {imprimible.failure()}"[:MAX_MOTIVO]
        grafo = await self._ejercicio_grafo(ctx, valor)
        if isinstance(grafo, Failure):
            return f"no se puede guardar en el grafo: {grafo.failure()}"[:MAX_MOTIVO]
        e.verificacion = v
        e.ejercicio_grafo = grafo.unwrap()
        return None

    async def _regenerar(
        self, ctx: _Contexto, e: _Elemento, motivo: str
    ) -> Result[EjercicioGenerado | ErrorTipico, str]:
        es_error = e.es_error
        dificultad = e.valor.dificultad if isinstance(e.valor, EjercicioGenerado) else 0
        system = self._render_prompt(
            "regenerar_ejercicio",
            **self._ctx_prompt(ctx, ctx.encargo.n_ejercicios),
            que="error_tipico" if es_error else "ejercicio",
            dificultad=dificultad,
            motivo=motivo,
            otros=[
                _resumen(x.valor)
                for x in ctx.elementos
                if x is not e and isinstance(x.valor, EjercicioGenerado)
            ],
            anterior=_json(e.valor),
        )
        if isinstance(system, Failure):
            return Failure(system.failure().message)
        esquema: type[EjercicioGenerado | ErrorTipico] = (
            ErrorTipico if es_error else EjercicioGenerado
        )
        bloques = ctx.encargo.bloques
        texto = bloques[e.bloque].descripcion if bloques else ctx.encargo.encargo
        r = await self._llamar_llm(system.unwrap(), texto, esquema)
        if isinstance(r, Failure):
            return Failure(f"el modelo falló al regenerar: {r.failure()}")
        return Success(r.unwrap())

    def _ensamblar(
        self, doc: DocumentoLLM, elementos: list[_Elemento]
    ) -> Result[tuple[DocumentoLLM, list[VerificacionEjercicio]], GenerationError]:
        """Documento solo con los elementos verificados (RN-10) y sus verificaciones."""
        buenos = [e for e in elementos if e.descartado is None]
        verificaciones = [e.verificacion for e in buenos if e.verificacion is not None]
        ejercicios = [e.valor for e in buenos if isinstance(e.valor, EjercicioGenerado)]
        errores = [e.valor for e in buenos if isinstance(e.valor, ErrorTipico)]

        def sin_bastantes(detalle: str) -> Result[Any, GenerationError]:
            return Failure(
                GenerationError(
                    code="ALL_DISCARDED",
                    message=f"No hay bastantes elementos verificados por SymPy: {detalle}.",
                )
            )

        if isinstance(doc, SerieEjercicios):
            if not ejercicios:
                return sin_bastantes("se descartaron todos los ejercicios")
            serie = doc.model_copy(update={"ejercicios": ejercicios})
            reglas = _reglas_por_bloque(serie, elementos)
            if isinstance(reglas, Failure):
                return Failure(
                    GenerationError(
                        code="LLM",
                        message=f"El documento no cumple las reglas de contenido: "
                        f"{reglas.failure()}",
                    )
                )
            return Success((serie, verificaciones))
        if isinstance(doc, EjemploResuelto):
            if not ejercicios:
                return sin_bastantes("se descartó el ejemplo")
            return Success((doc.model_copy(update={"ejercicio": ejercicios[0]}), verificaciones))
        n_ej = len(doc.ejemplos_resueltos)
        indices = {id(e): i for i, e in enumerate(elementos)}
        ejemplos = [e.valor for e in buenos if not e.es_error and indices[id(e)] < n_ej]
        practica = [e.valor for e in buenos if not e.es_error and indices[id(e)] >= n_ej]
        if len(ejemplos) != n_ej or len(practica) < MIN_PRACTICA or not errores:
            return sin_bastantes(
                f"quedan {len(ejemplos)} ejemplos, {len(practica)} de práctica y "
                f"{len(errores)} errores típicos (hacen falta {n_ej}, {MIN_PRACTICA} y 1)"
            )
        actualizado = doc.model_copy(
            update={
                "ejemplos_resueltos": ejemplos,
                "practica": practica,
                "errores_tipicos": errores,
            }
        )
        return Success((actualizado, verificaciones))

    async def _compilar(
        self, ctx: _Contexto, ensamblado: tuple[DocumentoLLM, list[VerificacionEjercicio]]
    ) -> Result[tuple[DocumentoLLM, dict[str, str], dict[str, CompiledPdf]], GenerationError]:
        """Render + compilación; si falla, ``corregir_latex`` con el log (máx. 2 veces)."""
        doc, verificaciones = ensamblado
        log = ""
        tex: dict[str, str] = {}
        for correccion in range(MAX_CORRECCIONES_LATEX + 1):
            if correccion:
                corregido = await self._corregir_latex(ctx, doc, log)
                if isinstance(corregido, Failure):
                    return Failure(
                        await self._error_compilacion(ctx, tex, log, corregido.failure())
                    )
                doc, verificaciones = corregido.unwrap()
            render = render_documento(doc, verificaciones, ctx.fecha)
            if isinstance(render, Failure):
                log = f"Fragmento no admitido: {render.failure()}"
                continue
            tex = render.unwrap()
            await self._avisar(ctx, "Compilando PDF…")
            pdfs: dict[str, CompiledPdf] = {}
            for variante, fuente in tex.items():
                r = await self._compilar_uno(fuente)
                if isinstance(r, Failure):
                    err = r.failure()
                    log = err.log[-MAX_LOG_PROMPT:]
                    if err.code != "LATEX":  # sin Tectonic o colgado: reintentar no sirve
                        return Failure(
                            await self._error_compilacion(
                                ctx, tex, err.log, f"No se pudo compilar el PDF ({err.code})."
                            )
                        )
                    break
                pdfs[variante] = r.unwrap()
            else:
                return Success((doc, tex, pdfs))
        return Failure(
            await self._error_compilacion(
                ctx,
                tex,
                log,
                f"El LaTeX no compila tras {MAX_CORRECCIONES_LATEX} correcciones.",
            )
        )

    async def _corregir_latex(
        self, ctx: _Contexto, doc: DocumentoLLM, log: str
    ) -> Result[tuple[DocumentoLLM, list[VerificacionEjercicio]], str]:
        """Pide al LLM el documento corregido y vuelve a verificar lo que haya cambiado.

        Solo cambian campos de contenido (el ``.tex`` lo escribe siempre la plantilla). Un
        elemento cambiado que deja de verificarse vuelve a su versión verificada.
        """
        await self._avisar(ctx, "Corrigiendo el LaTeX…")
        system = self._render_prompt("corregir_latex", log=log, documento=_json(doc))
        if isinstance(system, Failure):
            return Failure(system.failure().message)
        r = await self._llamar_llm(system.unwrap(), ctx.encargo.encargo, type(doc))
        if isinstance(r, Failure):
            return Failure(f"El modelo no pudo corregir el LaTeX: {r.failure()}")
        nuevo = r.unwrap()
        cabecera = _normalizar_cabecera(nuevo)
        anteriores = [v for _, v in _elementos_de(doc)]
        nuevos = [v for _, v in _elementos_de(nuevo)]
        misma_forma = [type(v) for v in anteriores] == [type(v) for v in nuevos]
        if isinstance(cabecera, Failure) or not misma_forma:
            logger.info("correccion_latex_descartada", motivo="estructura o cabecera")
            return Success((doc, _verificaciones(ctx)))
        nuevo = _cabecera_normalizada(nuevo)
        buenos = [e for e in ctx.elementos if e.descartado is None]
        for elemento, anterior, propuesto in zip(buenos, anteriores, nuevos, strict=True):
            if propuesto == anterior:
                continue
            prueba = _Elemento(elemento.etiqueta, propuesto, MAX_INTENTOS, pedido=elemento.pedido)
            if await self._comprobar(ctx, prueba) is None:
                elemento.valor = prueba.valor
                elemento.verificacion = prueba.verificacion
                elemento.ejercicio_grafo = prueba.ejercicio_grafo
            else:
                logger.info("correccion_latex_revertida", elemento=elemento.etiqueta)
        ensamblado = self._ensamblar(nuevo, ctx.elementos)
        if isinstance(ensamblado, Failure):  # no ocurre: aquí no se descarta nada
            return Success((doc, _verificaciones(ctx)))
        return Success(ensamblado.unwrap())

    async def _guardar(
        self,
        ctx: _Contexto,
        conversacion_id: str,
        doc: DocumentoLLM,
        tex: dict[str, str],
        pdfs: dict[str, CompiledPdf],
    ) -> Result[Documento, GenerationError]:
        """Saga: PDFs → ``.tex`` → nodo; si falla un paso, se borra lo escrito."""
        documento_id = generate_id()
        try:
            # La raíz capturada al empezar (I-3): si el tutor cambia la carpeta durante la
            # generación, PDFs, registro (raiz_documentos) y compensación usan la misma.
            guardado = await self._store.save(
                ctx.encargo.tipo, doc.titulo, ctx.fecha, pdfs, raiz=ctx.raiz
            )
        except Exception as exc:
            logger.exception("store_save_error")
            return Failure(GenerationError(code="STORE", message=f"Error al guardar: {exc}"))
        if isinstance(guardado, Failure):
            err = guardado.failure()
            if err.code in ("NO_ROOT", "NOT_WRITABLE"):
                return Failure(
                    GenerationError(
                        code="NO_FOLDER", message=f"{MENSAJE_SIN_CARPETA} ({err.message})"
                    )
                )
            return Failure(
                GenerationError(
                    code="STORE",
                    message=f"No se pudieron guardar los PDFs ({err.code}): {err.message}",
                )
            )
        archivos = guardado.unwrap()
        problema_tex: str | None = None
        try:
            tex_ok = await self._store.save_tex(documento_id, tex)
            if isinstance(tex_ok, Failure):
                problema_tex = f"{tex_ok.failure().code}: {tex_ok.failure().message}"
        except Exception as exc:
            logger.exception("store_save_tex_error")
            problema_tex = f"{type(exc).__name__}: {exc}"
        if problema_tex is not None:
            await self._compensar(archivos, documento_id, ctx.raiz)
            return Failure(
                GenerationError(
                    code="STORE", message=f"No se pudo guardar el .tex ({problema_tex})"
                )
            )
        documento = self._documento(ctx, documento_id, doc, archivos)
        try:
            creado = await self._memory.create_documento(
                documento,
                conversacion_id,
                ctx.encargo.conceptos,
                ctx.encargo.patrones,
                ctx.encargo.version_de,
            )
        except Exception as exc:
            logger.exception("graph_create_documento_error")
            detalle = f"{type(exc).__name__}: {exc}"
        else:
            if isinstance(creado, Success):
                return Success(creado.unwrap())
            detalle = f"{creado.failure().code}: {creado.failure().message}"
        await self._compensar(archivos, documento_id, ctx.raiz)
        return Failure(
            GenerationError(code="GRAPH", message=f"No se pudo guardar en el grafo ({detalle})")
        )

    async def _compensar(self, archivos: list[StoredFile], documento_id: str, raiz: Path) -> None:
        """Borra los PDFs (de ``raiz``) y el ``.tex``; los fallos se registran, nunca se lanzan."""
        try:
            r = await self._store.remove(archivos, raiz=raiz)
            if isinstance(r, Failure):
                logger.error("saga_remove_failed", error=r.failure().message)
        except Exception:
            logger.exception("saga_remove_error")
        try:
            t = await self._store.remove_tex(documento_id)
            if isinstance(t, Failure):
                logger.error("saga_remove_tex_failed", error=t.failure().message)
        except Exception:
            logger.exception("saga_remove_tex_error")

    # ── Utilidades ──────────────────────────────────────────────────────
    def _documento(
        self, ctx: _Contexto, documento_id: str, doc: DocumentoLLM, archivos: list[StoredFile]
    ) -> Documento:
        conceptos = set(ctx.encargo.conceptos)
        ejercicios: list[EjercicioDocumento] = []
        for e in ctx.elementos:
            if e.descartado is not None or e.ejercicio_grafo is None:
                continue
            if not isinstance(e.valor, EjercicioGenerado):
                continue
            propios = [c for c in e.valor.conceptos if c in conceptos]
            ejercicios.append(
                EjercicioDocumento(
                    ejercicio=e.ejercicio_grafo,
                    conceptos=propios or list(ctx.encargo.conceptos),
                    expresion_principal_latex=e.ejercicio_grafo.enunciado_latex,
                )
            )
        return Documento(
            id=documento_id,
            tipo=ctx.encargo.tipo,
            titulo=doc.titulo,
            version=ctx.version,
            archivos=[ArchivoDocumento(**f.model_dump()) for f in archivos],
            raiz_documentos=str(ctx.raiz),
            plantilla_version=PLANTILLA_VERSION,
            prompt_version=f"v2/documentos/{_PLANTILLA[ctx.encargo.tipo]}",
            verificacion=VerificacionDocumento(
                total=len(ctx.elementos),
                verificados=sum(1 for e in ctx.elementos if e.descartado is None),
                descartados=[DescartadoDocumento(motivo=m) for m in self._descartados(ctx)],
            ),
            ejercicios=ejercicios,
            created_at=self._clock.now(),
        )

    @staticmethod
    def _descartados(ctx: _Contexto) -> list[str]:
        return [
            f"{e.etiqueta.capitalize()}: {e.descartado}"
            for e in ctx.elementos
            if e.descartado is not None
        ]

    async def _error_compilacion(
        self, ctx: _Contexto, tex: dict[str, str], log: str, mensaje: str
    ) -> GenerationError:
        """``COMPILE`` con el log; el último ``.tex`` se guarda para poder abrirlo (§13)."""
        tex_id: str | None = None
        if tex:
            tex_id = generate_id()
            try:
                r = await self._store.save_tex(tex_id, tex)
                if isinstance(r, Failure):
                    tex_id = None
                else:
                    await self._guardar_log(tex_id, log)
            except Exception:
                logger.exception("store_save_tex_error")
                tex_id = None
        logger.warning(
            "document_compile_failed", tex_id=tex_id, mensaje=mensaje, log_chars=len(log)
        )
        return GenerationError(code="COMPILE", message=mensaje, log=log, tex_id=tex_id)

    async def _guardar_log(self, tex_id: str, log: str) -> None:
        """``compile.log`` junto a los ``.tex``; si falla solo se avisa (el log va a la tarjeta)."""
        try:
            r = await self._store.save_log(tex_id, log)
        except Exception:
            logger.exception("store_save_log_error", tex_id=tex_id)
            return
        if isinstance(r, Failure):
            logger.warning("store_save_log_failed", tex_id=tex_id, error=r.failure().message)

    async def _compilar_uno(self, tex: str) -> Result[CompiledPdf, CompileError]:
        try:
            return await self._compiler.compile(tex, timeout_s=self._compile_timeout)
        except Exception as exc:  # contrato: devuelve Result; un fallo inesperado no reintenta
            logger.exception("compile_error")
            return Failure(CompileError(code="NOT_INSTALLED", log=f"{type(exc).__name__}: {exc}"))

    async def _llamar_llm(self, system: str, texto: str, esquema: type[M]) -> Result[M, str]:
        llm = self._llm_factory.for_role("chat")
        try:
            r = await llm.generate_structured(
                system=system,
                content=[LLMContentBlock(type="text", text=texto)],
                schema=esquema,
                temperature=self._temperature,
            )
        except Exception as exc:
            logger.exception("llm_generate_structured_error")
            return Failure(f"{type(exc).__name__}: {exc}")
        if isinstance(r, Failure):
            err = r.failure()
            return Failure(f"{err.code}: {err.message}")
        salida = r.unwrap()
        if not isinstance(salida, esquema):
            return Failure(
                f"salida de tipo {type(salida).__name__}, se esperaba {esquema.__name__}"
            )
        return Success(salida)

    def _ctx_prompt(self, ctx: _Contexto, n: int | None) -> dict[str, Any]:
        n_serie = n or N_SERIE_POR_DEFECTO
        return {
            "fecha": ctx.fecha.isoformat(),
            "briefing": ctx.briefing,
            "conceptos": ctx.encargo.conceptos,
            "patrones": ctx.encargo.patrones,
            "referencias": [
                {
                    "id": r.id,
                    "enunciado_texto": r.enunciado_texto,
                    "enunciado_latex": r.enunciado_latex,
                }
                for r in ctx.referencias[:N_REFERENCIAS]
            ],
            "n": n_serie,
            "reparto": reparto_dificultad(n_serie),
            "secuencia": secuencia_dificultad(n_serie),
            "secuencias_bloque": {k: secuencia_dificultad(k) for k in range(3, n_serie)},
            "n_practica": max(MIN_PRACTICA, n or MIN_PRACTICA),
        }

    def _render_prompt(self, nombre: str, **ctx: Any) -> Result[str, GenerationError]:
        try:
            return Success(self._prompts.render(f"documentos/{nombre}.j2", **ctx))
        except Exception as exc:
            logger.exception("prompt_render_error", plantilla=nombre)
            return Failure(
                GenerationError(code="LLM", message=f"No se pudo preparar el prompt: {exc}")
            )

    async def _briefing(self) -> str:
        # Import local: el proceso de SymPy importa este módulo (``ejercicio_para_grafo``) y
        # no necesita el briefing (tiktoken, plantillas).
        from mathtutor.agent.conversation.briefing import BriefingBuilder

        try:
            r = await BriefingBuilder(self._memory, self._prompts, self._briefing_variant).build([])
        except Exception:
            logger.exception("briefing_error")
            return ""
        if isinstance(r, Failure):
            logger.warning("briefing_unavailable", error=str(r.failure()))
            return ""
        return r.unwrap()

    async def _ejercicio_grafo(
        self, ctx: _Contexto, ej: EjercicioGenerado
    ) -> Result[Ejercicio, str]:
        oraculo = Oraculo(self._sympy, self._sympy_timeout, ctx.runner)
        r = await oraculo.local("ejercicio_grafo", ejercicio_para_grafo, _datos_ejercicio(ej))
        if isinstance(r, Success) and not isinstance(r.unwrap(), Ejercicio):
            return Failure("el proceso de SymPy devolvió algo que no es un Ejercicio")
        return r

    async def _avisar(self, ctx: _Contexto, texto: str) -> None:
        try:
            await ctx.progreso(texto)
        except Exception:
            logger.exception("on_progress_error")

    async def _raiz_escribible(self) -> Path | None:
        """Raíz del store si admite escritura (``check_writable``); si no, ``None``.

        Cualquier fallo de la sonda (``NO_ROOT``, ``NOT_WRITABLE``, ``IO``) deja la carpeta
        inutilizable: el tutor debe elegir otra (``NO_FOLDER``).
        """
        try:
            sonda = await self._store.check_writable()
            raiz = self._store.root()
        except Exception:
            logger.exception("store_check_writable_error")
            return None
        if isinstance(sonda, Failure):
            err = sonda.failure()
            logger.info("carpeta_no_escribible", code=err.code, error=err.message)
            return None
        return raiz

    def _resolver_runner(self) -> tuple[SymPyProcessRunner, bool]:
        if self._runner is not None:
            return self._runner, False
        del_tool = getattr(self._sympy, "runner", None)
        if isinstance(del_tool, SymPyProcessRunner):
            return del_tool, False
        return SymPyProcessRunner(), True
