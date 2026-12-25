"""Un turno guionizado que llama a ``generar_documento`` emite ``tool.progress`` y
``document.created`` por el WebSocket (spec 05 §14.2, Fase 4 Task 9)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from returns.result import Failure, Result, Success
from tests.fakes.api_v2 import build_v2_env

from mathtutor.documents.generation import (
    Encargo,
    GenerationError,
    Progreso,
    ResultadoGeneracion,
)
from mathtutor.domain.memory import ArchivoDocumento, Documento, VerificacionDocumento
from mathtutor.llm.fake import ScriptedTurn
from mathtutor.llm.protocol import ToolCall

pytestmark = pytest.mark.contract

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
ARGS: dict[str, Any] = {
    "tipo": "serie_ejercicios",
    "encargo": "5 ejercicios de regla de la cadena",
    "conceptos": ["DER-02"],
    "patrones": [],
    "n_ejercicios": None,
}


class _Generador:
    def __init__(self, fallo: GenerationError | None = None) -> None:
        self.fallo = fallo

    async def run(
        self, encargo: Encargo, conversacion_id: str, on_progress: Progreso
    ) -> Result[ResultadoGeneracion, GenerationError]:
        await on_progress("Verificando ejercicio 1/5…")
        await on_progress("Guardando el documento…")
        if self.fallo is not None:
            return Failure(self.fallo)
        doc = Documento(
            id="doc-1",
            tipo="serie_ejercicios",
            titulo="Regla de la cadena",
            archivos=[
                ArchivoDocumento(
                    variante="enunciados", ruta_relativa="a.pdf", sha256="a" * 64, paginas=1
                ),
                ArchivoDocumento(
                    variante="soluciones", ruta_relativa="b.pdf", sha256="b" * 64, paginas=2
                ),
            ],
            raiz_documentos="/docs",
            plantilla_version="v1",
            prompt_version="v1",
            verificacion=VerificacionDocumento(total=5, verificados=5),
            created_at=AHORA,
        )
        return Success(
            ResultadoGeneracion(documento=doc, verificados=5, descartados=[], por_que="Por qué.")
        )


def _turno(gen: _Generador) -> list[dict[str, Any]]:
    env = build_v2_env(documents=gen)
    env.llm.script_turns(
        ScriptedTurn(tool_calls=[ToolCall(id="t1", name="generar_documento", input=ARGS)]),
        ScriptedTurn(text="Listo, aquí tienes la serie."),
    )
    vistos: list[dict[str, Any]] = []
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with client.websocket_connect(f"/ws/v2/conversations/{cid}") as ws:
            client.post(f"/api/v2/conversations/{cid}/messages", json={"texto": "hazme una serie"})
            while True:
                ev = ws.receive_json()
                vistos.append(ev)
                if ev["type"] in ("turn.finished", "turn.failed"):
                    return vistos


def test_turn_emits_progress_and_document_created() -> None:
    eventos = _turno(_Generador())
    tipos = [e["type"] for e in eventos]
    assert tipos[0] == "turn.started" and tipos[-1] == "turn.finished"
    assert tipos.index("tool.started") < tipos.index("tool.progress")
    assert tipos.index("document.created") < tipos.index("tool.finished")
    progreso = [e["data"] for e in eventos if e["type"] == "tool.progress"]
    assert [p["texto"] for p in progreso] == [
        "Verificando ejercicio 1/5…",
        "Guardando el documento…",
    ]
    assert progreso[0]["tool_call_id"] == "t1"
    (creado,) = [e for e in eventos if e["type"] == "document.created"]
    assert creado["data"] == {
        "documento_id": "doc-1",
        "titulo": "Regla de la cadena",
        "tipo": "serie_ejercicios",
        "archivos": [
            {"variante": "enunciados", "paginas": 1},
            {"variante": "soluciones", "paginas": 2},
        ],
        "verificados": 5,
        "total": 5,
        "descartados": [],
        "por_que": "Por qué.",
    }
    (fin,) = [e["data"] for e in eventos if e["type"] == "tool.finished"]
    assert fin["ok"] is True


def test_generation_error_is_visible_and_turn_finishes() -> None:
    fallo = GenerationError(code="NO_FOLDER", message="Elige una carpeta de documentos en Ajustes")
    eventos = _turno(_Generador(fallo))
    tipos = [e["type"] for e in eventos]
    assert "document.created" not in tipos
    assert tipos[-1] == "turn.finished"
    (fin,) = [e["data"] for e in eventos if e["type"] == "tool.finished"]
    assert fin["ok"] is False
    assert fin["error"]["codigo"] == "NO_FOLDER"
    assert "Ajustes" in fin["error"]["mensaje"]


def test_compile_error_card_gets_log_but_llm_message_does_not() -> None:
    fallo = GenerationError(
        code="COMPILE",
        message="El LaTeX no compila.",
        log="! Undefined control sequence.",
        tex_id="tex-1",
    )
    env = build_v2_env(documents=_Generador(fallo))
    env.llm.script_turns(
        ScriptedTurn(tool_calls=[ToolCall(id="t1", name="generar_documento", input=ARGS)]),
        ScriptedTurn(text="No compiló."),
    )
    with TestClient(env.app) as client:
        cid = client.post("/api/v2/conversations", json={}).json()["id"]
        with client.websocket_connect(f"/ws/v2/conversations/{cid}") as ws:
            client.post(f"/api/v2/conversations/{cid}/messages", json={"texto": "una serie"})
            while (ev := ws.receive_json())["type"] != "tool.finished":
                pass
            while ws.receive_json()["type"] != "turn.finished":
                pass
        msgs = client.get(f"/api/v2/conversations/{cid}/messages").text
    error = ev["data"]["error"]
    assert error["log"] == "! Undefined control sequence."
    assert error["tex_id"] == "tex-1"
    assert "Undefined control" not in msgs
    assert "Undefined control" not in str(env.llm.calls[-1].messages)
