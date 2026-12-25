"""Documentos, valoraciones y versiones sobre Neo4j real (spec 01 §2.1.11-12, §2.2)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from neo4j import AsyncDriver
from returns.result import Failure, Success

from mathtutor.domain.entities import Ejercicio, FuenteEjercicio, TipoEjercicio
from mathtutor.domain.memory import (
    ALUMNA_ID,
    ArchivoDocumento,
    BloqueEncargo,
    Conversacion,
    Documento,
    EjercicioDocumento,
    EncargoDocumento,
    TipoDocumentoGrafo,
    Valoracion,
    VerificacionDocumento,
)
from mathtutor.domain.value_objects import LatexString
from mathtutor.graph.memory_repository import Neo4jMemoryRepository

pytestmark = pytest.mark.integration

AHORA = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def _repo(driver: AsyncDriver) -> Neo4jMemoryRepository:
    return Neo4jMemoryRepository(driver, "neo4j")


async def _q(driver: AsyncDriver, query: str, **params: Any) -> list[dict[str, Any]]:
    records, _, _ = await driver.execute_query(query, params)
    return [r.data() for r in records]


def _ej(id: str, fuente: FuenteEjercicio = FuenteEjercicio.GENERADO) -> Ejercicio:
    return Ejercicio(
        id=id,
        enunciado_latex=LatexString(r"x^2 \sin(x)"),
        enunciado_texto="Deriva f(x) = x^2 sen(x)",
        tipo=TipoEjercicio.DERIVAR_FUNCION,
        dificultad=3,
        tiempo_estimado=8,
        fuente=fuente,
        solucion_canonica_latex=LatexString(r"2x\sin(x) + x^2\cos(x)"),
        pasos_solucion=[r"2x\sin(x) + x^2\cos(x)"],
    )


def _doc(
    id: str = "d1",
    titulo: str = "Serie de regla de la cadena",
    tipo: TipoDocumentoGrafo = "serie_ejercicios",
    version: int = 1,
    ejercicios: list[EjercicioDocumento] | None = None,
) -> Documento:
    return Documento(
        id=id,
        tipo=tipo,
        titulo=titulo,
        version=version,
        archivos=[
            ArchivoDocumento(
                variante="enunciados",
                ruta_relativa="2026-12-21 Serie.pdf",
                sha256="a" * 64,
                paginas=2,
            ),
            ArchivoDocumento(
                variante="soluciones",
                ruta_relativa="2026-12-21 Serie - soluciones.pdf",
                sha256="b" * 64,
                paginas=3,
            ),
        ],
        raiz_documentos="C:/Docs",
        plantilla_version="v1",
        prompt_version="doc-1",
        verificacion=VerificacionDocumento(total=5, verificados=5),
        ejercicios=ejercicios or [],
        created_at=AHORA,
    )


async def _setup(driver: AsyncDriver) -> Neo4jMemoryRepository:
    repo = _repo(driver)
    conv = Conversacion(id="c1", titulo="S", estado="activa", created_at=AHORA, updated_at=AHORA)
    assert isinstance(await repo.create_conversacion(conv), Success)
    await _q(
        driver,
        "MERGE (p:PatronDeError {codigo: 'ERR-CHAIN-RULE'}) SET p.id = 'ERR-CHAIN-RULE', "
        "p.nombre = 'Cadena', p.descripcion = 'x', p.concepto_codigo = 'DER-03', "
        "p.severidad = 2, p.frecuencia_global = 0",
    )
    return repo


@pytest.mark.asyncio
async def test_create_and_get_documento_with_relations(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    items = [
        EjercicioDocumento(
            ejercicio=_ej(f"g{i}"),
            conceptos=["DER-03", "DER-02"],
            expresion_principal_latex=r"x^2 \sin(x)",
        )
        for i in (1, 2)
    ]
    creado = await repo.create_documento(
        _doc(ejercicios=items), "c1", ["DER-03", "DER-02"], ["ERR-CHAIN-RULE"], None
    )
    assert isinstance(creado, Success), creado
    assert creado.unwrap().created_at.year >= 2026

    d = (await repo.get_documento("d1")).unwrap()
    assert d.titulo == "Serie de regla de la cadena"
    assert d.conversacion_id == "c1"
    assert d.conceptos == ["DER-02", "DER-03"]
    assert d.patrones == ["ERR-CHAIN-RULE"]
    assert d.ejercicios_ids == ["g1", "g2"]
    assert d.version_de is None
    assert [a.variante for a in d.archivos] == ["enunciados", "soluciones"]
    assert d.archivos[0].ruta_relativa == "2026-12-21 Serie.pdf"
    assert d.archivos[0].sha256 == "a" * 64
    assert d.verificacion.total == 5
    assert d.valoraciones == []

    filas = await _q(
        migrated_driver,
        "MATCH (:Documento {id: 'd1'})-[r:CONTIENE]->(e:Ejercicio) "
        "RETURN r.orden AS orden, e.id AS id, e.fuente AS fuente, e.verificado AS verificado, "
        "e.expresion_principal_latex AS expr, e.area AS area ORDER BY r.orden",
    )
    assert [(f["orden"], f["id"], f["fuente"], f["verificado"]) for f in filas] == [
        (1, "g1", "generado", True),
        (2, "g2", "generado", True),
    ]
    assert filas[0]["expr"] == r"x^2 \sin(x)"
    tests = await _q(
        migrated_driver,
        "MATCH (:Ejercicio {id: 'g1'})-[t:TESTS]->(c:Concepto) "
        "RETURN c.codigo AS c, t.peso AS peso, t.es_principal AS p ORDER BY c.codigo",
    )
    assert tests == [
        {"c": "DER-02", "peso": 0.5, "p": False},
        {"c": "DER-03", "peso": 0.5, "p": True},
    ]


@pytest.mark.asyncio
async def test_encargo_se_guarda_y_es_opcional(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    encargo = EncargoDocumento(
        texto="Áreas y volúmenes",
        n_ejercicios=8,
        bloques=[BloqueEncargo(descripcion="áreas", n=5), BloqueEncargo(descripcion="$V$", n=3)],
    )
    con = _doc().model_copy(update={"encargo": encargo})
    assert isinstance(await repo.create_documento(con, "c1", ["DER-02"], [], None), Success)
    sin = _doc(id="d2")  # documentos anteriores a guardar el encargo
    assert isinstance(await repo.create_documento(sin, "c1", ["DER-02"], [], None), Success)

    assert (await repo.get_documento("d1")).unwrap().encargo == encargo
    assert (await repo.get_documento("d2")).unwrap().encargo is None


@pytest.mark.asyncio
async def test_get_documento_not_found(migrated_driver: AsyncDriver) -> None:
    result = await _repo(migrated_driver).get_documento("nope")
    assert isinstance(result, Failure)
    assert result.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_create_documento_is_atomic_on_missing_concept(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    result = await repo.create_documento(_doc(), "c1", ["DER-03", "NOPE-99"], [], None)
    assert isinstance(result, Failure)
    assert result.failure().code == "NOT_FOUND"
    assert result.failure().context["codigos"] == ["NOPE-99"]
    assert await _q(migrated_driver, "MATCH (d:Documento) RETURN d.id AS id") == []


@pytest.mark.asyncio
async def test_create_documento_unknown_conversation_pattern_or_previous(
    migrated_driver: AsyncDriver,
) -> None:
    repo = await _setup(migrated_driver)
    sin_conv = await repo.create_documento(_doc(), "nope", ["DER-03"], [], None)
    assert isinstance(sin_conv, Failure) and sin_conv.failure().code == "NOT_FOUND"
    sin_patron = await repo.create_documento(_doc(), "c1", ["DER-03"], ["ERR-NOPE"], None)
    assert isinstance(sin_patron, Failure) and sin_patron.failure().code == "NOT_FOUND"
    sin_previa = await repo.create_documento(_doc(), "c1", ["DER-03"], [], "no-existe")
    assert isinstance(sin_previa, Failure) and sin_previa.failure().code == "NOT_FOUND"
    assert await _q(migrated_driver, "MATCH (d:Documento) RETURN d.id AS id") == []


@pytest.mark.asyncio
async def test_create_documento_rejects_non_generated_exercise(
    migrated_driver: AsyncDriver,
) -> None:
    repo = await _setup(migrated_driver)
    item = EjercicioDocumento(
        ejercicio=_ej("r1", FuenteEjercicio.EVAU_MADRID), conceptos=["DER-03"]
    )
    result = await repo.create_documento(_doc(ejercicios=[item]), "c1", ["DER-03"], [], None)
    assert isinstance(result, Failure) and result.failure().code == "INVALID"


@pytest.mark.asyncio
async def test_list_by_type_and_text_most_recent_first(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    for id, titulo, tipo in (
        ("d1", "Límites: ¿x→0?", "serie_ejercicios"),
        ("d2", "Apuntes de la Regla de la Cadena", "apuntes"),
        ("d3", "Otra serie de cadena", "serie_ejercicios"),
    ):
        r = await repo.create_documento(_doc(id, titulo, tipo), "c1", ["DER-03"], [], None)
        assert isinstance(r, Success)
        await asyncio.sleep(0.01)

    todos = (await repo.list_documentos(None, None, 10)).unwrap()
    assert [d.id for d in todos] == ["d3", "d2", "d1"]
    series = (await repo.list_documentos("serie_ejercicios", None, 10)).unwrap()
    assert [d.id for d in series] == ["d3", "d1"]
    otra = (await repo.list_documentos(None, "OTRA serie", 10)).unwrap()
    assert [d.id for d in otra] == ["d3"]
    # "cadena" está en dos títulos y en el nombre de DER-03, que trabajan los tres (spec 05 §8.3).
    cadena = (await repo.list_documentos(None, "CADENA", 10)).unwrap()
    assert [d.id for d in cadena] == ["d3", "d2", "d1"]
    combinado = (await repo.list_documentos("apuntes", "cadena", 10)).unwrap()
    assert [d.id for d in combinado] == ["d2"]
    assert [d.id for d in (await repo.list_documentos(None, None, 1)).unwrap()] == ["d3"]
    assert (await repo.list_documentos(None, None, 0)).unwrap() != []  # límite acotado a >= 1


@pytest.mark.asyncio
async def test_list_by_source_conversation(migrated_driver: AsyncDriver) -> None:
    """R27 / spec 05 §8.2: solo los documentos que generó la conversación (``:GENERO``)."""
    repo = await _setup(migrated_driver)
    otra = Conversacion(id="c2", titulo="T", estado="activa", created_at=AHORA, updated_at=AHORA)
    assert isinstance(await repo.create_conversacion(otra), Success)
    await repo.create_documento(_doc("d1", "Serie A"), "c1", ["DER-03"], [], None)
    await asyncio.sleep(0.01)
    await repo.create_documento(_doc("d2", "Serie B"), "c2", ["DER-03"], [], None)
    await asyncio.sleep(0.01)
    await repo.create_documento(_doc("d3", "Serie C", "apuntes"), "c1", ["DER-03"], [], None)

    c1 = (await repo.list_documentos(None, None, 10, "c1")).unwrap()
    assert [d.id for d in c1] == ["d3", "d1"]
    assert c1[0].verificacion == _doc().verificacion
    assert [d.id for d in (await repo.list_documentos(None, None, 10, "c2")).unwrap()] == ["d2"]
    assert (await repo.list_documentos(None, None, 10, "nope")).unwrap() == []
    solo = (await repo.list_documentos("serie_ejercicios", "serie", 10, "c1")).unwrap()
    assert [d.id for d in solo] == ["d1"]
    assert len((await repo.list_documentos(None, None, 10)).unwrap()) == 3


@pytest.mark.asyncio
async def test_list_searches_concepts_and_returns_concepts_and_files(
    migrated_driver: AsyncDriver,
) -> None:
    repo = await _setup(migrated_driver)
    await _q(
        migrated_driver,
        "MERGE (c:Concepto {codigo: 'DER-03'}) SET c.nombre = 'Regla de la cadena'",
    )
    await repo.create_documento(_doc("d1", "Serie A"), "c1", ["DER-03"], [], None)
    await repo.create_documento(_doc("d2", "Serie B"), "c1", [], [], None)

    (d1,) = (await repo.list_documentos(None, "der-03", 10)).unwrap()
    assert d1.id == "d1"
    assert [d.id for d in (await repo.list_documentos(None, "REGLA de", 10)).unwrap()] == ["d1"]
    serie = (await repo.list_documentos(None, "serie", 10)).unwrap()
    assert sorted(d.id for d in serie) == ["d1", "d2"]
    assert (await repo.list_documentos(None, ".*", 10)).unwrap() == []
    assert d1.version == 1
    assert [(c.codigo, c.nombre) for c in d1.conceptos] == [("DER-03", "Regla de la cadena")]
    assert [(a.variante, a.paginas) for a in d1.archivos] == [
        ("enunciados", 2),
        ("soluciones", 3),
    ]
    sin_conceptos = next(
        d for d in (await repo.list_documentos(None, None, 10)).unwrap() if d.id == "d2"
    )
    assert sin_conceptos.conceptos == []


@pytest.mark.asyncio
async def test_documents_in_root_and_update_root_by_id(migrated_driver: AsyncDriver) -> None:
    """R26: se leen los documentos de una raíz y se actualiza la raíz solo por id."""
    repo = await _setup(migrated_driver)
    for id in ("d1", "d2", "d3"):
        await repo.create_documento(_doc(id), "c1", ["DER-03"], [], None)
    await _q(migrated_driver, "MATCH (d:Documento {id: 'd3'}) SET d.raiz_documentos = 'D:/Otra'")

    en_raiz = (await repo.list_documentos_en_raiz("C:/Docs")).unwrap()
    assert [d.id for d in en_raiz] == ["d1", "d2"]
    assert [a.ruta_relativa for a in en_raiz[0].archivos] == [
        "2026-12-21 Serie.pdf",
        "2026-12-21 Serie - soluciones.pdf",
    ]
    assert (await repo.list_documentos_en_raiz("Z:/Nada")).unwrap() == []

    assert (await repo.update_raiz_documentos(["d1", "no-existe"], "E:/Nueva")).unwrap() == 1
    assert (await repo.get_documento("d1")).unwrap().raiz_documentos == "E:/Nueva"
    assert (await repo.get_documento("d2")).unwrap().raiz_documentos == "C:/Docs"
    assert (await repo.get_documento("d3")).unwrap().raiz_documentos == "D:/Otra"
    assert (await repo.update_raiz_documentos([], "E:/Nueva")).unwrap() == 0


@pytest.mark.asyncio
async def test_list_text_is_literal_not_regex(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    await repo.create_documento(_doc("d1", "Serie (a+b)*"), "c1", ["DER-03"], [], None)
    await repo.create_documento(_doc("d2", "Otra serie"), "c1", ["DER-03"], [], None)
    for patron, esperado in (
        (".*", []),
        ("(a+b)*", ["d1"]),
        ("'; MATCH (n) DETACH DELETE n //", []),
        ("serie OR titulo:*", []),
    ):
        encontrados = (await repo.list_documentos(None, patron, 10)).unwrap()
        assert [d.id for d in encontrados] == esperado, patron
    assert len((await repo.list_documentos(None, None, 10)).unwrap()) == 2


@pytest.mark.asyncio
async def test_rate_document_and_read_back(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    await repo.create_documento(_doc(), "c1", ["DER-03"], [], None)
    v = Valoracion(
        id="v1", positiva=False, motivo="muy_dificil", comentario="Demasiado", created_at=AHORA
    )
    guardada = await repo.create_valoracion(v, "d1")
    assert isinstance(guardada, Success)
    assert guardada.unwrap().motivo == "muy_dificil"
    await repo.create_valoracion(Valoracion(id="v2", positiva=True, created_at=AHORA), "d1")

    d = (await repo.get_documento("d1")).unwrap()
    assert [(x.id, x.positiva, x.motivo) for x in d.valoraciones] == [
        ("v1", False, "muy_dificil"),
        ("v2", True, None),
    ]
    assert d.valoraciones[0].comentario == "Demasiado"
    resumen = (await repo.list_documentos(None, None, 5)).unwrap()[0]
    assert resumen.valoraciones == [
        {"positiva": False, "motivo": "muy_dificil"},
        {"positiva": True, "motivo": None},
    ]
    sin_doc = await repo.create_valoracion(v.model_copy(update={"id": "v3"}), "nope")
    assert isinstance(sin_doc, Failure) and sin_doc.failure().code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_new_version_links_to_previous(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    await repo.create_documento(_doc("d1"), "c1", ["DER-03"], [], None)
    v2 = await repo.create_documento(_doc("d2", version=2), "c1", ["DER-03"], [], "d1")
    assert isinstance(v2, Success)
    d2 = (await repo.get_documento("d2")).unwrap()
    assert (d2.version, d2.version_de) == (2, "d1")
    assert (await repo.get_documento("d1")).unwrap().version_de is None


@pytest.mark.asyncio
async def test_document_visible_in_concept_neighbourhood(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    await repo.create_documento(_doc("d1"), "c1", ["DER-03"], [], None)
    await repo.create_valoracion(
        Valoracion(id="v1", positiva=True, motivo="otro", created_at=AHORA), "d1"
    )
    vec = (await repo.get_vecindario("DER-03", ALUMNA_ID, 5, 5)).unwrap()
    assert [(d.id, d.titulo, d.tipo) for d in vec.documentos] == [
        ("d1", "Serie de regla de la cadena", "serie_ejercicios")
    ]
    assert vec.documentos[0].valoraciones == [{"positiva": True, "motivo": "otro"}]
    otro = (await repo.get_vecindario("DER-01", ALUMNA_ID, 5, 5)).unwrap()
    assert otro.documentos == []


@pytest.mark.asyncio
async def test_get_referencias_excludes_generated(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    refs = (await repo.get_referencias("DER-02", 50)).unwrap()
    assert refs, "el seed trae ejercicios del banco para DER-02"
    assert all(r.fuente != FuenteEjercicio.GENERADO for r in refs)
    assert len((await repo.get_referencias("DER-02", 1)).unwrap()) == 1

    item = EjercicioDocumento(ejercicio=_ej("g1"), conceptos=["DER-02"])
    await repo.create_documento(_doc(ejercicios=[item]), "c1", ["DER-02"], [], None)
    despues = (await repo.get_referencias("DER-02", 50)).unwrap()
    assert "g1" not in {r.id for r in despues}
    assert {r.id for r in despues} == {r.id for r in refs}
    assert (await repo.get_referencias("NOPE-99", 5)).unwrap() == []


@pytest.mark.asyncio
async def test_existing_conceptos_returns_only_known_codes(migrated_driver: AsyncDriver) -> None:
    repo = await _setup(migrated_driver)
    r = await repo.existing_conceptos(["DER-03", "NOPE-99", "derivadas"])
    assert r.unwrap() == {"DER-03"}
    assert (await repo.existing_conceptos([])).unwrap() == set()
