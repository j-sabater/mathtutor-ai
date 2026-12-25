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
    BloqueEncargo,
    Conversacion,
    Documento,
    DocumentoDetalle,
    EncargoDocumento,
    Valoracion,
    VarianteArchivo,
    VerificacionDocumento,
)
from mathtutor.graph.repositories import GraphError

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
    assert set(todos.json()[0]) == {
        "id",
        "titulo",
        "tipo",
        "version",
        "fecha",
        "conceptos",
        "archivos",
        "valoraciones",
        "verificacion",
    }
    assert [d["id"] for d in apuntes.json()] == ["doc-apuntes"]
    assert [d["id"] for d in cadena.json()] == ["doc-serie"]
    assert malo.status_code == 422


def test_lista_por_conversacion_de_origen_con_verificacion(tmp_path: Path) -> None:
    """R27 / spec 05 §8.2: al reabrir una conversación la UI redibuja sus tarjetas."""
    env, raiz = _env(tmp_path)
    env.repo.conversaciones["conv-2"] = Conversacion(
        id="conv-2", titulo="Otro", estado="activa", created_at=AHORA, updated_at=AHORA
    )
    otro = env.repo.detalles["doc-apuntes"].model_copy(
        update={"id": "doc-otro", "conversacion_id": "conv-2"}
    )
    env.repo.detalles["doc-otro"] = otro
    with TestClient(env.app) as client:
        conv1 = client.get("/api/v2/documents", params={"conversation_id": "conv-1"})
        conv2 = client.get("/api/v2/documents", params={"conversation_id": "conv-2"})
        ninguna = client.get("/api/v2/documents", params={"conversation_id": "no-existe"})
        con_tipo = client.get(
            "/api/v2/documents", params={"conversation_id": "conv-1", "tipo": "apuntes"}
        )
    assert conv1.status_code == 200, conv1.text
    assert [d["id"] for d in conv1.json()] == ["doc-apuntes", "doc-serie"]
    assert [d["id"] for d in conv2.json()] == ["doc-otro"]
    assert ninguna.json() == []
    assert [d["id"] for d in con_tipo.json()] == ["doc-apuntes"]
    serie = conv1.json()[1]
    assert serie["verificacion"] == {"total": 6, "verificados": 5, "descartados": []}
    assert str(raiz) not in conv1.text


def test_lista_lleva_conceptos_y_archivos_y_busca_por_concepto(tmp_path: Path) -> None:
    env, raiz = _env(tmp_path)
    with TestClient(env.app) as client:
        lista = client.get("/api/v2/documents")
        por_codigo = client.get("/api/v2/documents", params={"q": "der-02"})
        por_nombre = client.get("/api/v2/documents", params={"q": "DERIVADA en"})
        literal = client.get("/api/v2/documents", params={"q": ".*"})
    serie = next(d for d in lista.json() if d["id"] == "doc-serie")
    assert serie["version"] == 1
    assert serie["conceptos"] == [{"codigo": "DER-02", "nombre": "Regla de la cadena"}]
    assert serie["archivos"] == [
        {"variante": "enunciados", "paginas": 1},
        {"variante": "soluciones", "paginas": 1},
    ]
    assert str(raiz) not in lista.text and "sha256" not in lista.text
    assert [d["id"] for d in por_codigo.json()] == ["doc-serie"]
    assert [d["id"] for d in por_nombre.json()] == ["doc-apuntes"]
    assert literal.json() == []


def test_motivo_desconocido_en_el_grafo_no_rompe_la_lista(tmp_path: Path) -> None:
    env, _ = _env(tmp_path)
    d = env.repo.detalles["doc-serie"]
    raro = Valoracion.model_construct(
        id="v-raro", positiva=False, motivo="antiguo", comentario=None, created_at=AHORA
    )
    env.repo.detalles["doc-serie"] = d.model_copy(update={"valoraciones": [raro]})
    with TestClient(env.app) as client:
        resp = client.get("/api/v2/documents")
    assert resp.status_code == 200, resp.text
    serie = next(x for x in resp.json() if x["id"] == "doc-serie")
    assert serie["valoraciones"] == [{"positiva": False, "motivo": None}]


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


_AJUSTES = {
    "llm_provider": "nvidia",
    "nvidia_base_url": "https://integrate.api.nvidia.com/v1",
    "lmstudio_base_url": "http://localhost:1234/v1",
}


ENUNCIADOS = "Ejercicios/2026-12-21 Regla de la cadena - enunciados.pdf"
APUNTES = "Apuntes/2026-12-21 Integración por partes.pdf"
OTRO_B = "Apuntes/2026-12-20 Otro.pdf"


def _ajenos_y_doc_en_b(env: V2Env, raiz_a: Path, raiz_b: Path) -> None:
    """Un PDF del tutor en A, otro en B y un documento de la app ya con raíz B (R26)."""
    (raiz_a / "Ejercicios" / "mio.pdf").write_bytes(b"del tutor en A")
    (raiz_b / "Ejercicios").mkdir(parents=True)
    (raiz_b / "Ejercicios" / "suyo.pdf").write_bytes(b"del tutor en B")
    base = env.repo.detalles["doc-apuntes"]
    env.repo.detalles["doc-b"] = base.model_copy(
        update={
            "id": "doc-b",
            "titulo": "Otro",
            "archivos": [_archivo(raiz_b, "unico", OTRO_B, b"%PDF-1.7 otro")],
            "raiz_documentos": str(raiz_b),
        }
    )


def _intactos_ajenos(env: V2Env, raiz_a: Path, raiz_b: Path) -> None:
    assert (raiz_a / "Ejercicios" / "mio.pdf").read_bytes() == b"del tutor en A"
    assert (raiz_b / "Ejercicios" / "suyo.pdf").read_bytes() == b"del tutor en B"
    assert not (raiz_a / "Ejercicios" / "suyo.pdf").exists()
    assert not (raiz_b / "Ejercicios" / "mio.pdf").exists()
    assert (raiz_b / OTRO_B).read_bytes() == b"%PDF-1.7 otro"
    assert not (raiz_a / OTRO_B).exists()
    assert env.repo.detalles["doc-b"].raiz_documentos == str(raiz_b)


def test_mover_y_luego_dejar_sigue_encontrando_los_documentos(tmp_path: Path) -> None:
    """A → B moviendo y B → C dejándolos (spec 05 §9.6, R25): los PDFs siguen en B."""
    env, raiz_a = _env(tmp_path)
    raiz_b, raiz_c = tmp_path / "b", tmp_path / "c"
    raiz_c.mkdir()
    _ajenos_y_doc_en_b(env, raiz_a, raiz_b)
    with TestClient(env.app) as client:
        mover = client.put(
            "/api/v2/settings",
            json={**_AJUSTES, "documents_root": str(raiz_b), "mover_documentos": True},
        )
        dejar = client.put(
            "/api/v2/settings",
            json={**_AJUSTES, "documents_root": str(raiz_c), "mover_documentos": False},
        )
        detalle = client.get("/api/v2/documents/doc-serie").json()
        pdf = client.get("/api/v2/documents/doc-serie/files/enunciados")
    assert mover.status_code == 200, mover.text
    assert dejar.status_code == 200, dejar.text
    assert env.store.root() == raiz_c
    assert env.repo.detalles["doc-serie"].raiz_documentos == str(raiz_b)
    assert env.repo.detalles["doc-apuntes"].raiz_documentos == str(raiz_b)
    assert (raiz_b / ENUNCIADOS).is_file() and (raiz_b / APUNTES).is_file()
    assert not (raiz_a / ENUNCIADOS).exists()
    assert [a["estado"] for a in detalle["archivos"]] == ["ok", "ok"]
    assert pdf.status_code == 200 and pdf.content == PDF_ENUNCIADOS
    # Solo se movieron los PDFs de la app que estaban en A.
    _intactos_ajenos(env, raiz_a, raiz_b)
    assert list(raiz_c.iterdir()) == []


def test_fallo_del_grafo_al_mover_devuelve_los_archivos(tmp_path: Path) -> None:
    env, raiz_a = _env(tmp_path)
    raiz_b = tmp_path / "b"
    _ajenos_y_doc_en_b(env, raiz_a, raiz_b)
    env.repo.fail_update_raiz = GraphError(
        code="DB_ERROR", message="caído", operation="update_raiz_documentos"
    )
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={**_AJUSTES, "documents_root": str(raiz_b), "mover_documentos": True},
        )
        detalle = client.get("/api/v2/documents/doc-serie").json()
    assert resp.status_code == 503, resp.text
    assert "anterior" in resp.json()["detail"]
    assert env.store.root() == raiz_a
    assert env.repo.detalles["doc-serie"].raiz_documentos == str(raiz_a)
    # Vuelven exactamente los archivos movidos; lo demás de A y de B, intacto.
    assert (raiz_a / ENUNCIADOS).is_file() and (raiz_a / APUNTES).is_file()
    assert not (raiz_b / ENUNCIADOS).exists() and not (raiz_b / APUNTES).exists()
    assert [a["estado"] for a in detalle["archivos"]] == ["ok", "ok"]
    _intactos_ajenos(env, raiz_a, raiz_b)


def test_mover_sin_documentos_de_la_app_solo_cambia_la_carpeta(tmp_path: Path) -> None:
    env, raiz_a = _env(tmp_path)
    env.repo.detalles.clear()
    raiz_b = tmp_path / "b"
    raiz_b.mkdir()
    with TestClient(env.app) as client:
        resp = client.put(
            "/api/v2/settings",
            json={**_AJUSTES, "documents_root": str(raiz_b), "mover_documentos": True},
        )
    assert resp.status_code == 200, resp.text
    assert env.store.root() == raiz_b
    assert (raiz_a / ENUNCIADOS).is_file()  # sin registrar en el grafo: es del tutor
    assert list(raiz_b.iterdir()) == []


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


def test_regenerar_repite_el_encargo_guardado_con_sus_bloques(tmp_path: Path) -> None:
    gen = _Generador()
    env, _ = _env(tmp_path, documents=gen)
    guardado = EncargoDocumento(
        texto="Vamos con áreas y volúmenes",
        bloques=[
            BloqueEncargo(descripcion="integrales definidas", n=5),
            BloqueEncargo(descripcion="volúmenes", n=3),
        ],
    )
    env.repo.detalles["doc-serie"] = env.repo.detalles["doc-serie"].model_copy(
        update={"encargo": guardado}
    )
    status, _eventos = _regenerar(env)
    assert status == 202
    ((encargo, _conversacion),) = gen.encargos
    assert encargo.encargo == "Vamos con áreas y volúmenes"
    assert encargo.bloques == guardado.bloques
    assert encargo.n_ejercicios is None
    assert encargo.version_de == "doc-serie"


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
    # La burbuja es para el tutor, no el texto dirigido al modelo ("Dile al tutor…").
    texto = eventos[-1]["data"]["texto"]
    assert "Dile al tutor" not in texto and "Ajustes" in texto
    assert not any(e["type"] == "document.created" for e in eventos)


def test_regenerar_con_otro_fallo_da_un_texto_corto_al_tutor(tmp_path: Path) -> None:
    fallo = GenerationError(code="GRAPH", message="boom")
    env, _ = _env(tmp_path, documents=_Generador(fallo=fallo))
    _, eventos = _regenerar(env)
    texto = eventos[-1]["data"]["texto"]
    assert texto == "No se pudo regenerar el documento (GRAPH)."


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
