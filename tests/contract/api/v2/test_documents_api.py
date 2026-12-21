"""Contrato HTTP de documentos (spec 05 §14.1, Fase 4 Task 10): archivo, visor, valorar,
regenerar y mostrar en el explorador."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from returns.result import Failure, Result, Success
from tests.fakes.api_v2 import V2Env, build_v2_env, portal

from mathtutor.api.routes.v2 import documents as documents_routes
from mathtutor.documents.generation import (
    Encargo,
    GenerationError,
    Progreso,
    ResultadoGeneracion,
)
from mathtutor.documents.store import FileDocumentStore
from mathtutor.domain.memory import (
    ArchivoDocumento,
    Conversacion,
    Documento,
    DocumentoDetalle,
    VarianteArchivo,
    VerificacionDocumento,
)

pytestmark = pytest.mark.contract

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
PDF_ENUNCIADOS = b"%PDF-1.7 enunciados"
PDF_SOLUCIONES = b"%PDF-1.7 soluciones"
PDF_APUNTES = b"%PDF-1.7 apuntes"


def _archivo(raiz: Path, variante: VarianteArchivo, ruta: str, datos: bytes) -> ArchivoDocumento:
    destino = raiz / ruta
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    return ArchivoDocumento(
        variante=variante,
        ruta_relativa=ruta,
        sha256=hashlib.sha256(datos).hexdigest(),
        paginas=1,
    )


def _sembrar(env: V2Env, raiz: Path) -> None:
    """Dos documentos (serie + apuntes) en ``raiz``, con conversación de origen."""
    env.repo.conversaciones["conv-1"] = Conversacion(
        id="conv-1", titulo="Chat", estado="activa", created_at=AHORA, updated_at=AHORA
    )
    env.repo.detalles["doc-serie"] = DocumentoDetalle(
        id="doc-serie",
        tipo="serie_ejercicios",
        titulo="Regla de la cadena",
        version=1,
        archivos=[
            _archivo(
                raiz,
                "enunciados",
                "Ejercicios/2026-12-21 Regla de la cadena - enunciados.pdf",
                PDF_ENUNCIADOS,
            ),
            _archivo(
                raiz,
                "soluciones",
                "Ejercicios/2026-12-21 Regla de la cadena - soluciones.pdf",
                PDF_SOLUCIONES,
            ),
        ],
        raiz_documentos=str(raiz),
        plantilla_version="v1",
        prompt_version="v1",
        verificacion=VerificacionDocumento(total=6, verificados=5),
        created_at=AHORA - timedelta(hours=1),
        conversacion_id="conv-1",
        conceptos=["DER-02"],
        patrones=["ERR-CHAIN-RULE"],
    )
    env.repo.detalles["doc-apuntes"] = DocumentoDetalle(
        id="doc-apuntes",
        tipo="apuntes",
        titulo="Integración por partes",
        version=1,
        archivos=[
            _archivo(raiz, "unico", "Apuntes/2026-12-21 Integración por partes.pdf", PDF_APUNTES)
        ],
        raiz_documentos=str(raiz),
        plantilla_version="v1",
        prompt_version="v1",
        verificacion=VerificacionDocumento(total=5, verificados=5),
        created_at=AHORA,
        conversacion_id="conv-1",
        conceptos=["DER-01"],
    )


def _env(tmp_path: Path, **kwargs: Any) -> tuple[V2Env, Path]:
    raiz = tmp_path / "docs"
    raiz.mkdir()
    store = FileDocumentStore(raiz, tmp_path / "tex")
    env = build_v2_env(store=store, **kwargs)
    _sembrar(env, raiz)
    return env, raiz


# ── Listar y detalle ─────────────────────────────────────────────────────────
def test_lista_y_filtra(tmp_path: Path) -> None:
    env, _ = _env(tmp_path)
    with TestClient(env.app) as client:
        todos = client.get("/api/v2/documents")
        apuntes = client.get("/api/v2/documents", params={"tipo": "apuntes"})
        cadena = client.get("/api/v2/documents", params={"q": "CADENA"})
        malo = client.get("/api/v2/documents", params={"tipo": "novela"})
    assert todos.status_code == 200, todos.text
    assert [d["id"] for d in todos.json()] == ["doc-apuntes", "doc-serie"]
    assert set(todos.json()[0]) == {"id", "titulo", "tipo", "fecha", "valoraciones"}
    assert [d["id"] for d in apuntes.json()] == ["doc-apuntes"]
    assert [d["id"] for d in cadena.json()] == ["doc-serie"]
    assert malo.status_code == 422


def test_detalle_con_estado_de_cada_archivo(tmp_path: Path) -> None:
    env, raiz = _env(tmp_path)
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/documents/doc-serie")
        no_existe = client.get("/api/v2/documents/nada")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["titulo"] == "Regla de la cadena"
    assert body["conversacion_id"] == "conv-1"
    assert body["verificacion"]["total"] == 6
    assert [(a["variante"], a["estado"]) for a in body["archivos"]] == [
        ("enunciados", "ok"),
        ("soluciones", "ok"),
    ]
    assert body["archivos"][0]["nombre"] == "2026-12-21 Regla de la cadena - enunciados.pdf"
    # Sin rutas absolutas del equipo en la respuesta.
    assert str(raiz) not in resp.text
    assert no_existe.status_code == 404


def test_sirve_el_pdf(tmp_path: Path) -> None:
    env, _ = _env(tmp_path)
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/documents/doc-serie/files/soluciones")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("inline")
    assert resp.content == PDF_SOLUCIONES


def test_archivo_borrado_no_encontrado_y_404(tmp_path: Path) -> None:
    env, raiz = _env(tmp_path)
    (raiz / "Ejercicios/2026-12-21 Regla de la cadena - enunciados.pdf").unlink()
    (raiz / "Ejercicios/2026-12-21 Regla de la cadena - soluciones.pdf").write_bytes(b"otro")
    with TestClient(env.app) as client:
        detalle = client.get("/api/v2/documents/doc-serie").json()
        borrado = client.get("/api/v2/documents/doc-serie/files/enunciados")
        modificado = client.get("/api/v2/documents/doc-serie/files/soluciones")
    assert [a["estado"] for a in detalle["archivos"]] == ["no_encontrado", "modificado"]
    assert borrado.status_code == 404
    assert modificado.status_code == 404


def test_variante_desconocida_o_traversal_es_422(tmp_path: Path) -> None:
    env, _ = _env(tmp_path)
    with TestClient(env.app) as client:
        for variante in ("secreto", "..%5C..%5Cconfig.json", "enunciados.pdf", "%00", "Unico"):
            resp = client.get(f"/api/v2/documents/doc-serie/files/{variante}")
            assert resp.status_code == 422, (variante, resp.status_code)
        # ``..`` y ``%2e%2e`` los normaliza el cliente/servidor antes de enrutar: nunca son un
        # archivo, solo otra ruta de la API.
        for variante in ("..", "%2e%2e", "..%2F..%2Fconfig.json"):
            resp = client.get(f"/api/v2/documents/doc-serie/files/{variante}")
            assert resp.headers.get("content-type") != "application/pdf", variante
        # Variante válida pero que el documento no tiene.
        assert client.get("/api/v2/documents/doc-serie/files/unico").status_code == 404


def test_ruta_relativa_que_escapa_no_se_sirve(tmp_path: Path) -> None:
    env, raiz = _env(tmp_path)
    (tmp_path / "fuera.pdf").write_bytes(PDF_ENUNCIADOS)
    d = env.repo.detalles["doc-apuntes"]
    malo = d.archivos[0].model_copy(
        update={
            "ruta_relativa": "../fuera.pdf",
            "sha256": hashlib.sha256(PDF_ENUNCIADOS).hexdigest(),
        }
    )
    env.repo.detalles["doc-apuntes"] = d.model_copy(update={"archivos": [malo]})
    with TestClient(env.app) as client:
        assert client.get("/api/v2/documents/doc-apuntes/files/unico").status_code == 404
        detalle = client.get("/api/v2/documents/doc-apuntes").json()
    assert detalle["archivos"][0]["estado"] == "no_encontrado"


def test_documentos_movidos_se_encuentran_en_la_raiz_actual(tmp_path: Path) -> None:
    """Tras mover la carpeta en Ajustes, el grafo conserva la raíz antigua."""
    env, raiz = _env(tmp_path)
    nueva = tmp_path / "nueva"
    nueva.mkdir()
    with TestClient(env.app) as client:
        assert portal(client).call(env.store.move_root, nueva, True).unwrap() == 3
        detalle = client.get("/api/v2/documents/doc-serie").json()
        resp = client.get("/api/v2/documents/doc-serie/files/enunciados")
    assert [a["estado"] for a in detalle["archivos"]] == ["ok", "ok"]
    assert resp.content == PDF_ENUNCIADOS


# ── Valorar ──────────────────────────────────────────────────────────────────
def test_valorar_y_aparece_en_el_detalle(tmp_path: Path) -> None:
    env, _ = _env(tmp_path)
    with TestClient(env.app) as client:
        resp = client.post(
            "/api/v2/documents/doc-serie/rating",
            json={"positiva": False, "motivo": "muy_dificil", "comentario": "Demasiado largo"},
        )
        detalle = client.get("/api/v2/documents/doc-serie").json()
        lista = client.get("/api/v2/documents").json()
        sin_motivo = client.post("/api/v2/documents/doc-serie/rating", json={"positiva": True})
        motivo_malo = client.post(
            "/api/v2/documents/doc-serie/rating", json={"positiva": False, "motivo": "feo"}
        )
        extra = client.post(
            "/api/v2/documents/doc-serie/rating", json={"positiva": True, "nota": 10}
        )
        no_existe = client.post("/api/v2/documents/nada/rating", json={"positiva": True})
    assert resp.status_code == 201, resp.text
    assert resp.json()["motivo"] == "muy_dificil"
    (v, *_) = detalle["valoraciones"]
    assert (v["positiva"], v["motivo"], v["comentario"]) == (
        False,
        "muy_dificil",
        "Demasiado largo",
    )
    serie = next(d for d in lista if d["id"] == "doc-serie")
    assert serie["valoraciones"][0] == {"positiva": False, "motivo": "muy_dificil"}
    assert sin_motivo.status_code == 201
    assert motivo_malo.status_code == 422
    assert extra.status_code == 422
    assert no_existe.status_code == 404


# ── Regenerar ────────────────────────────────────────────────────────────────
@dataclass
class _Generador:
    fallo: GenerationError | None = None
    encargos: list[tuple[Encargo, str]] = field(default_factory=list)

    async def run(
        self, encargo: Encargo, conversacion_id: str, on_progress: Progreso
    ) -> Result[ResultadoGeneracion, GenerationError]:
        self.encargos.append((encargo, conversacion_id))
        await on_progress("Verificando ejercicio 1/6…")
        if self.fallo is not None:
            return Failure(self.fallo)
        doc = Documento(
            id="doc-serie-v2",
            tipo="serie_ejercicios",
            titulo="Regla de la cadena",
            version=2,
            archivos=[
                ArchivoDocumento(
                    variante="enunciados", ruta_relativa="a.pdf", sha256="a" * 64, paginas=1
                )
            ],
            raiz_documentos="/docs",
            plantilla_version="v1",
            prompt_version="v1",
            verificacion=VerificacionDocumento(total=6, verificados=6),
            created_at=AHORA,
        )
        return Success(
            ResultadoGeneracion(documento=doc, verificados=6, descartados=[], por_que="")
        )


def _regenerar(env: V2Env) -> tuple[int, list[dict[str, Any]]]:
    eventos: list[dict[str, Any]] = []
    with (
        TestClient(env.app) as client,
        client.websocket_connect("/ws/v2/conversations/conv-1") as ws,
    ):
        resp = client.post("/api/v2/documents/doc-serie/regenerate")
        if resp.status_code != 202:
            return resp.status_code, eventos
        turn_id = resp.json()["turn_id"]
        while True:
            ev = ws.receive_json()
            assert ev["turn_id"] == turn_id
            eventos.append(ev)
            if ev["type"] in ("turn.finished", "turn.failed"):
                return resp.status_code, eventos


def test_regenerar_lanza_turno_con_version_de(tmp_path: Path) -> None:
    gen = _Generador()
    env, _ = _env(tmp_path, documents=gen)
    status, eventos = _regenerar(env)
    assert status == 202
    ((encargo, conversacion),) = gen.encargos
    assert conversacion == "conv-1"
    assert encargo.version_de == "doc-serie"
    assert encargo.tipo == "serie_ejercicios"
    assert encargo.conceptos == ["DER-02"]
    assert encargo.patrones == ["ERR-CHAIN-RULE"]
    assert encargo.n_ejercicios == 6
    tipos = [e["type"] for e in eventos]
    assert tipos == [
        "turn.started",
        "tool.started",
        "tool.progress",
        "document.created",
        "tool.finished",
        "turn.finished",
    ]
    creado = next(e["data"] for e in eventos if e["type"] == "document.created")
    assert creado["documento_id"] == "doc-serie-v2"
    fin = next(e["data"] for e in eventos if e["type"] == "tool.finished")
    assert fin["ok"] is True and fin["nombre"] == "generar_documento"
    progreso = next(e["data"] for e in eventos if e["type"] == "tool.progress")
    assert progreso["tool_call_id"] == fin["tool_call_id"]


def test_regenerar_con_fallo_lo_muestra_en_tool_finished(tmp_path: Path) -> None:
    fallo = GenerationError(code="NO_FOLDER", message="sin carpeta")
    env, _ = _env(tmp_path, documents=_Generador(fallo=fallo))
    status, eventos = _regenerar(env)
    assert status == 202
    fin = next(e["data"] for e in eventos if e["type"] == "tool.finished")
    assert fin["ok"] is False
    assert fin["error"]["codigo"] == "NO_FOLDER"
    assert "Ajustes" in fin["error"]["mensaje"]
    assert eventos[-1]["type"] == "turn.finished"
    assert not any(e["type"] == "document.created" for e in eventos)


def test_regenerar_no_corre_a_la_vez_que_otro_turno(tmp_path: Path) -> None:
    env, _ = _env(tmp_path, documents=_Generador())

    async def ocupar() -> None:
        import asyncio

        env.service._turnos["conv-1"] = asyncio.create_task(asyncio.sleep(3600))  # noqa: SLF001

    with TestClient(env.app) as client:
        portal(client).call(ocupar)
        try:
            resp = client.post("/api/v2/documents/doc-serie/regenerate")
        finally:
            portal(client).call(env.service.aclose)
    assert resp.status_code == 409


def test_regenerar_documento_inexistente_404(tmp_path: Path) -> None:
    env, _ = _env(tmp_path, documents=_Generador())
    with TestClient(env.app) as client:
        assert client.post("/api/v2/documents/nada/regenerate").status_code == 404


# ── Mostrar en el explorador ─────────────────────────────────────────────────
class _Proc:
    def __init__(self, returncode: int, stdout: bytes = b"") -> None:
        self.returncode = returncode
        self._stdout = stdout

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, b""

    async def wait(self) -> int:
        return self.returncode

    def kill(self) -> None:
        pass


def _grabar_exec(monkeypatch: pytest.MonkeyPatch, plataforma: str) -> list[tuple[Any, ...]]:
    llamadas: list[tuple[Any, ...]] = []

    async def exec_falso(*argv: Any, **kwargs: Any) -> _Proc:
        assert "shell" not in kwargs
        llamadas.append(argv)
        if argv[0] == "wslpath":
            return _Proc(0, b"C:\\Users\\tutor\\Docs\\Ejercicios\\x y.pdf\n")
        return _Proc(1)  # explorer.exe devuelve 1 aunque funcione

    monkeypatch.setattr(documents_routes.asyncio, "create_subprocess_exec", exec_falso)
    monkeypatch.setattr(documents_routes, "plataforma_actual", lambda: plataforma)
    return llamadas


def test_reveal_en_wsl_usa_wslpath_y_explorer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, raiz = _env(tmp_path)
    llamadas = _grabar_exec(monkeypatch, "wsl")
    with TestClient(env.app) as client:
        resp = client.post("/api/v2/documents/doc-serie/reveal", params={"variante": "soluciones"})
    assert resp.status_code == 204, resp.text
    ruta = raiz / "Ejercicios/2026-12-21 Regla de la cadena - soluciones.pdf"
    assert llamadas == [
        ("wslpath", "-w", str(ruta)),
        ("explorer.exe", "/select,C:\\Users\\tutor\\Docs\\Ejercicios\\x y.pdf"),
    ]


def test_reveal_en_windows_usa_explorer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env, raiz = _env(tmp_path)
    llamadas = _grabar_exec(monkeypatch, "windows")
    with TestClient(env.app) as client:
        resp = client.post("/api/v2/documents/doc-serie/reveal")
    assert resp.status_code == 204, resp.text
    ruta = raiz / "Ejercicios/2026-12-21 Regla de la cadena - enunciados.pdf"
    assert llamadas == [("explorer", f"/select,{ruta}")]


def test_reveal_en_otro_sistema_es_501(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env, _ = _env(tmp_path)
    llamadas = _grabar_exec(monkeypatch, "otro")
    with TestClient(env.app) as client:
        resp = client.post("/api/v2/documents/doc-serie/reveal")
    assert resp.status_code == 501
    assert llamadas == []


def test_reveal_archivo_borrado_o_variante_mala(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, raiz = _env(tmp_path)
    llamadas = _grabar_exec(monkeypatch, "wsl")
    (raiz / "Apuntes/2026-12-21 Integración por partes.pdf").unlink()
    with TestClient(env.app) as client:
        borrado = client.post("/api/v2/documents/doc-apuntes/reveal")
        mala = client.post("/api/v2/documents/doc-serie/reveal", params={"variante": "../x"})
        no_existe = client.post("/api/v2/documents/nada/reveal")
    assert borrado.status_code == 404
    assert mala.status_code == 422
    assert no_existe.status_code == 404
    assert llamadas == []
