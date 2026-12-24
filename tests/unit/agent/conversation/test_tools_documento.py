"""Herramienta ``generar_documento`` (spec 03 §A8, spec 05 §13, Fase 4 Task 9)."""

from __future__ import annotations

import asyncio
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from returns.result import Failure, Result, Success
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.tools import (
    ToolContext,
    ToolDefinition,
    build_tools,
    run_tool,
    to_tool_specs,
)
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import FixedClock
from mathtutor.documents.generation import (
    Encargo,
    GenerationError,
    Progreso,
    ResultadoGeneracion,
)
from mathtutor.domain.memory import (
    ArchivoDocumento,
    DescartadoDocumento,
    Documento,
    VerificacionDocumento,
)
from mathtutor.llm.protocol import ToolCall

pytestmark = pytest.mark.unit

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
RUTA_SECRETA = "C:/Users/tutor/Documentos/2026-12-21 Cadena.pdf"

ENTRADA: dict[str, Any] = {
    "tipo": "serie_ejercicios",
    "encargo": "Hazme 5 ejercicios de regla de la cadena",
    "conceptos": ["DER-02"],
    "patrones": ["ERR-CADENA"],
    "n_ejercicios": None,
}


def _documento() -> Documento:
    return Documento(
        id="doc-1",
        tipo="serie_ejercicios",
        titulo="Regla de la cadena",
        archivos=[
            ArchivoDocumento(
                variante="enunciados", ruta_relativa=RUTA_SECRETA, sha256="a" * 64, paginas=1
            ),
            ArchivoDocumento(
                variante="soluciones", ruta_relativa=RUTA_SECRETA, sha256="b" * 64, paginas=2
            ),
        ],
        raiz_documentos="C:/Users/tutor/Documentos",
        plantilla_version="v1",
        prompt_version="v1",
        verificacion=VerificacionDocumento(
            total=5, verificados=4, descartados=[DescartadoDocumento(motivo="no verifica")]
        ),
        created_at=AHORA,
    )


class _Generador:
    """Doble de ``DocumentGeneration``: guarda lo que recibe y devuelve un guion."""

    def __init__(self, resultado: Result[ResultadoGeneracion, GenerationError]) -> None:
        self.resultado = resultado
        self.encargos: list[tuple[Encargo, str]] = []
        self.progreso: list[str] = []
        self.espera: asyncio.Event | None = None
        self.cancelado = False

    async def run(
        self, encargo: Encargo, conversacion_id: str, on_progress: Progreso
    ) -> Result[ResultadoGeneracion, GenerationError]:
        self.encargos.append((encargo, conversacion_id))
        await on_progress("Verificando ejercicio 1/5…")
        await on_progress("Compilando PDF…")
        if self.espera is not None:
            try:
                await self.espera.wait()
            except asyncio.CancelledError:
                self.cancelado = True
                raise
        return self.resultado


def _ok() -> Result[ResultadoGeneracion, GenerationError]:
    return Success(
        ResultadoGeneracion(
            documento=_documento(),
            verificados=4,
            descartados=["no verifica"],
            por_que="Ataca ERR-CADENA.",
        )
    )


def _setup(
    gen: _Generador,
) -> tuple[dict[str, ToolDefinition], list[tuple[str, dict[str, Any]]]]:
    repo = InMemoryMemoryRepository()
    svc = ProposalService(repo, FixedClock(AHORA))
    defs = {d.name: d for d in build_tools(repo, svc, documents=gen)}
    return defs, []


def _ctx(emitidos: list[tuple[str, dict[str, Any]]]) -> ToolContext:
    return ToolContext(
        conversacion_id="c1",
        texto_origen="msg",
        tool_call_id="tc1",
        emitir=lambda tipo, data: emitidos.append((tipo, data)),
    )


def _call(**inp: Any) -> ToolCall:
    return ToolCall(id="tc1", name="generar_documento", input=inp)


def test_tool_is_last_and_absent_without_generator() -> None:
    repo = InMemoryMemoryRepository()
    svc = ProposalService(repo, FixedClock(AHORA))
    assert "generar_documento" not in [d.name for d in build_tools(repo, svc)]
    defs = build_tools(repo, svc, documents=_Generador(_ok()))
    assert defs[-1].name == "generar_documento"
    assert defs[-1].etiqueta == "Generando documento…"


def test_schema_is_strict_and_matches_spec() -> None:
    defs, _ = _setup(_Generador(_ok()))
    (spec,) = to_tool_specs([defs["generar_documento"]])
    sch = spec.input_schema
    assert sch["additionalProperties"] is False
    assert set(sch["required"]) == {
        "tipo",
        "encargo",
        "conceptos",
        "patrones",
        "n_ejercicios",
        "bloques",
    }
    assert set(sch["properties"]["tipo"]["enum"]) == {
        "serie_ejercicios",
        "apuntes",
        "ejemplo_resuelto",
    }
    assert "version_de" not in sch["properties"]


@pytest.mark.asyncio
async def test_success_output_and_events() -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert out.ok
    assert set(out.data) == {"documento_id", "resumen", "verificados", "descartados"}
    assert out.data["documento_id"] == "doc-1"
    assert out.data["verificados"] == 4
    assert out.data["descartados"] == ["no verifica"]
    assert "4/5" in out.data["resumen"]
    encargo, cid = gen.encargos[0]
    assert cid == "c1"
    assert encargo.tipo == "serie_ejercicios"
    assert encargo.conceptos == ["DER-02"]
    assert encargo.n_ejercicios is None

    progreso = [d for t, d in emitidos if t == "tool.progress"]
    assert [p["texto"] for p in progreso] == ["Verificando ejercicio 1/5…", "Compilando PDF…"]
    assert progreso[0]["nombre"] == "generar_documento"
    assert progreso[0]["tool_call_id"] == "tc1"
    creados = [d for t, d in emitidos if t == "document.created"]
    assert creados == [
        {
            "documento_id": "doc-1",
            "titulo": "Regla de la cadena",
            "tipo": "serie_ejercicios",
            "archivos": [
                {"variante": "enunciados", "paginas": 1},
                {"variante": "soluciones", "paginas": 2},
            ],
            "verificados": 4,
            "total": 5,
            "descartados": ["no verifica"],
            "por_que": "Ataca ERR-CADENA.",
        }
    ]


@pytest.mark.asyncio
async def test_empty_por_que_stays_empty() -> None:
    res = _ok().unwrap().model_copy(update={"por_que": ""})
    defs, emitidos = _setup(_Generador(Success(res)))
    await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    (creado,) = [d for t, d in emitidos if t == "document.created"]
    assert creado["por_que"] == ""


@pytest.mark.asyncio
async def test_output_has_no_paths() -> None:
    defs, emitidos = _setup(_Generador(_ok()))
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert "C:/" not in str(out.data) and ".pdf" not in str(out.data)
    assert "sha256" not in str(out.data)


@pytest.mark.asyncio
async def test_no_folder_tells_to_use_settings() -> None:
    gen = _Generador(Failure(GenerationError(code="NO_FOLDER", message=f"Elige ({RUTA_SECRETA})")))
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert not out.ok
    assert out.data["code"] == "NO_FOLDER"
    assert "Ajustes" in out.data["message"]
    assert RUTA_SECRETA not in str(out.data)
    assert not [1 for t, _ in emitidos if t == "document.created"]


@pytest.mark.asyncio
async def test_compile_error_carries_tex_id_not_log() -> None:
    log = "! Undefined control sequence. l.42 " + "x" * 5000 + RUTA_SECRETA
    gen = _Generador(
        Failure(
            GenerationError(
                code="COMPILE",
                message="No se pudo compilar el PDF (NOT_INSTALLED).",
                log=log,
                tex_id="tex-9",
            )
        )
    )
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert not out.ok
    assert out.data["code"] == "COMPILE"
    assert out.data["tex_id"] == "tex-9"
    assert "Tectonic" in out.data["message"]
    assert "Undefined control" not in str(out.data)
    assert len(str(out.data)) < 600


@pytest.mark.parametrize("code", ["LLM", "STORE", "GRAPH"])
@pytest.mark.asyncio
async def test_other_errors_hide_internal_detail(code: str) -> None:
    gen = _Generador(
        Failure(GenerationError(code=code, message=f"boom en {RUTA_SECRETA}"))  # type: ignore[arg-type]
    )
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert not out.ok
    assert out.data["code"] == code
    assert RUTA_SECRETA not in str(out.data)
    assert out.data["message"]


@pytest.mark.asyncio
async def test_all_discarded_keeps_reason() -> None:
    gen = _Generador(
        Failure(GenerationError(code="ALL_DISCARDED", message="No hay bastantes verificados."))
    )
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert out.data["code"] == "ALL_DISCARDED"
    assert "bastantes" in out.data["message"]


@pytest.mark.asyncio
async def test_progress_callback_failure_does_not_break_tool() -> None:
    gen = _Generador(_ok())
    defs, _ = _setup(gen)

    def roto(_: str, __: dict[str, Any]) -> None:
        raise RuntimeError("bus caído")

    ctx = ToolContext(conversacion_id="c1", texto_origen="m", tool_call_id="t", emitir=roto)
    out = await run_tool(defs, _call(**ENTRADA), ctx)
    assert out.ok


@pytest.mark.asyncio
async def test_invalid_arguments_are_rejected_without_generating() -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    malo = {**ENTRADA, "tipo": "examen"}
    assert (await run_tool(defs, _call(**malo), _ctx(emitidos))).data["code"] == (
        "INVALID_ARGUMENTS"
    )
    vacio = {**ENTRADA, "conceptos": []}
    assert (await run_tool(defs, _call(**vacio), _ctx(emitidos))).data["code"] == (
        "INVALID_ARGUMENTS"
    )
    assert gen.encargos == []


@pytest.mark.asyncio
async def test_optional_fields_may_be_omitted_or_null() -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    minimo = {"tipo": "apuntes", "encargo": "Apuntes de límites", "conceptos": ["LIM-01"]}
    assert (await run_tool(defs, _call(**minimo), _ctx(emitidos))).ok
    con_n = {**ENTRADA, "n_ejercicios": 7}
    assert (await run_tool(defs, _call(**con_n), _ctx(emitidos))).ok
    assert gen.encargos[0][0].patrones == []
    assert gen.encargos[1][0].n_ejercicios == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("vacio", ["None", "null", ""])
async def test_optional_non_text_field_sent_as_null_text_is_empty(vacio: str) -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    entrada = {**ENTRADA, "patrones": vacio, "n_ejercicios": vacio}
    assert (await run_tool(defs, _call(**entrada), _ctx(emitidos))).ok
    assert gen.encargos[0][0].patrones == []
    assert gen.encargos[0][0].n_ejercicios is None


@pytest.mark.asyncio
async def test_blocks_reach_the_request() -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    bloques = [{"descripcion": "integrales definidas", "n": 5}, {"descripcion": "áreas", "n": 3}]
    entrada = {**ENTRADA, "bloques": bloques, "n_ejercicios": 13}
    assert (await run_tool(defs, _call(**entrada), _ctx(emitidos))).ok
    encargo = gen.encargos[0][0]
    assert [(b.descripcion, b.n) for b in encargo.bloques] == [
        ("integrales definidas", 5),
        ("áreas", 3),
    ]


@pytest.mark.asyncio
async def test_blocks_over_the_maximum_are_rejected() -> None:
    gen = _Generador(_ok())
    defs, emitidos = _setup(gen)
    bloques = [{"descripcion": "a", "n": 15}, {"descripcion": "b", "n": 6}]
    res = await run_tool(defs, _call(**{**ENTRADA, "bloques": bloques}), _ctx(emitidos))
    assert res.data["code"] == "INVALID_ARGUMENTS"
    assert "20" in res.data["message"]


@pytest.mark.asyncio
async def test_cancelling_the_tool_cancels_generation() -> None:
    gen = _Generador(_ok())
    gen.espera = asyncio.Event()
    defs, emitidos = _setup(gen)
    tarea = asyncio.create_task(run_tool(defs, _call(**ENTRADA), _ctx(emitidos)))
    for _ in range(50):
        await asyncio.sleep(0)
        if len(emitidos) >= 2:
            break
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert gen.cancelado


@pytest.mark.asyncio
async def test_tool_without_emitter_still_works() -> None:
    defs, _ = _setup(_Generador(_ok()))
    out = await run_tool(defs, _call(**ENTRADA), ToolContext(conversacion_id="c", texto_origen="m"))
    assert out.ok


@pytest.mark.asyncio
async def test_compile_log_goes_to_card_scrubbed_not_to_llm() -> None:
    tmp = tempfile.gettempdir()
    casa = str(Path.home())
    log = (
        f"relleno {'x' * 5000}\n! Undefined control sequence.\nl.42 en {tmp}/abc/doc.tex y {casa}/p"
    )
    gen = _Generador(
        Failure(
            GenerationError(code="COMPILE", message="El LaTeX no compila.", log=log, tex_id="tex-9")
        )
    )
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert not out.ok
    assert "Undefined control" not in str(out.data)  # nada llega al ToolMessage
    assert "log" not in out.data
    assert out.log.endswith("p") and "Undefined control sequence" in out.log
    assert len(out.log) <= 4000
    assert tmp not in out.log and casa not in out.log
    assert "<tmp>/abc/doc.tex" in out.log and "<home>/p" in out.log


@pytest.mark.asyncio
async def test_invalid_codes_reach_the_model_by_name() -> None:
    mensaje = "Conceptos inexistentes: derivadas. Resuélvelos con buscar_concepto."
    gen = _Generador(Failure(GenerationError(code="INVALID", message=mensaje)))
    defs, emitidos = _setup(gen)
    out = await run_tool(defs, _call(**ENTRADA), _ctx(emitidos))
    assert not out.ok
    assert out.data["code"] == "INVALID"
    assert "derivadas" in out.data["message"]
    assert "buscar_concepto" in out.data["message"]
