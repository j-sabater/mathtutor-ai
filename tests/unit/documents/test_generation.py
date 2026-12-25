"""Subflujo DocumentGeneration (spec 02 §A5, spec 05 §9.5, Fase 4 Task 8).

LLM falso (``FakeAgentLLM.script_structured``), compilador falso, ``FileDocumentStore`` en
``tmp_path`` y repositorio en memoria. SymPy es el real (es el oráculo que se prueba): los
ejercicios son derivadas sencillas para que verificar sea rápido.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from returns.result import Failure, Result, Success
from tests.fakes.compiler import FakeLatexCompiler
from tests.fakes.document_store import FakeDocumentStore
from tests.fakes.llm import FakeAgentLLM
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.tools.sympy_runner import SymPyProcessRunner
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.documents.compiler import CompiledPdf, CompileError
from mathtutor.documents.generation import (
    MAX_CARACTERES_LATEX,
    MAX_INTENTOS,
    MAX_REGENERACIONES,
    MENSAJE_SIN_CARPETA,
    DocumentGeneration,
    Encargo,
    GenerationError,
    ResultadoGeneracion,
    normalizar_salida,
    normalizar_texto,
)
from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    ErrorTipico,
    PasoSolucion,
    SerieEjercicios,
)
from mathtutor.documents.store import DocumentStoreSaga, FileDocumentStore, StoreError
from mathtutor.domain.entities import Ejercicio, FuenteEjercicio, TipoEjercicio
from mathtutor.domain.memory import (
    BloqueEncargo,
    Conversacion,
    Documento,
    EncargoDocumento,
)
from mathtutor.graph.repositories import GraphError
from mathtutor.llm.agent_factory import AgentLLMFactory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
CONV = "conv-1"
OVERRIDE = "fake:test"

#: Un solo proceso de SymPy para todo el módulo (arrancarlo cuesta).
_RUNNER = SymPyProcessRunner()
_TOOL = Latex2SymPyTool(timeout_seconds=10.0, runner=_RUNNER)

#: (dificultad, función, derivada): reparto 1 fácil, 1 medio, 3 difíciles.
_DERIVADAS = [
    (1, "x^{2}+x", "2x+1"),
    (3, "x^{3}-2x", "3x^{2}-2"),
    (4, "x^{4}+3x^{2}", "4x^{3}+6x"),
    (4, r"\sin(x^{2})", r"2x\cos(x^{2})"),
    (5, "e^{2x}", "2e^{2x}"),
]


def _ej(dificultad: int, funcion: str, derivada: str) -> EjercicioGenerado:
    return EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=dificultad,
        enunciado=f"Calcula la derivada de $f(x) = {funcion}$.",
        objetivo_latex=funcion,
        solucion_latex=derivada,
        pasos=[PasoSolucion(latex=derivada, explicacion="Derivamos término a término.")],
        conceptos=["DER-02"],
    )


def _serie(
    derivadas: list[tuple[int, str, str]] | None = None, titulo: str = "Regla de la cadena"
) -> SerieEjercicios:
    return SerieEjercicios(
        titulo=titulo,
        ejercicios=[_ej(*d) for d in (derivadas or _DERIVADAS)],
        por_que="Ataca ERR-CADENA, frecuente en sus últimas sesiones.",
    )


def _con_fallo(i: int) -> list[tuple[int, str, str]]:
    """``_DERIVADAS`` con la solución del ejercicio ``i`` (desde 0) equivocada."""
    d = list(_DERIVADAS)
    dif, f, _ = d[i]
    d[i] = (dif, f, "7x")
    return d


ENCARGO = Encargo(
    tipo="serie_ejercicios",
    encargo="Hazme 5 ejercicios de regla de la cadena",
    conceptos=["DER-02"],
    patrones=["ERR-CADENA"],
)


class _Env:
    def __init__(
        self,
        tmp_path: Path,
        *,
        raiz: Path | None | bool = True,
        compiler: FakeLatexCompiler | None = None,
        repo: InMemoryMemoryRepository | None = None,
        store: DocumentStoreSaga | None = None,
    ) -> None:
        self.llm = FakeAgentLLM()
        settings = Settings(_env_file=None).model_copy(
            update={"app_env": "test", "llm_override": OVERRIDE}
        )
        self.factory = AgentLLMFactory(settings, _fake={OVERRIDE: self.llm})
        self.repo = repo or InMemoryMemoryRepository()
        self.repo.add_concepto("DER-02", "Regla de la cadena", 0.4)
        self.repo.add_patron("ERR-CADENA", "DER-02")
        self.repo.conversaciones[CONV] = Conversacion(
            id=CONV, titulo="Sesión", estado="activa", created_at=AHORA, updated_at=AHORA
        )
        self.docs = tmp_path / "docs"
        self.docs.mkdir()
        self.tex = tmp_path / "tex"
        root: Path | None
        if raiz is True:
            root = self.docs
        elif raiz is False or raiz is None:
            root = None
        else:
            root = raiz
        self.store: DocumentStoreSaga = store or FileDocumentStore(root, self.tex)
        self.compiler = compiler or FakeLatexCompiler()
        self.progreso: list[str] = []
        self.gen = DocumentGeneration(
            self.factory,
            _TOOL,
            self.compiler,
            self.store,
            self.repo,
            FixedClock(AHORA),
            PromptTemplatesV2(),
        )

    async def avisar(self, texto: str) -> None:
        self.progreso.append(texto)

    async def run(self, encargo: Encargo = ENCARGO) -> Result[ResultadoGeneracion, GenerationError]:
        return await self.gen.run(encargo, CONV, self.avisar)

    def pdfs(self) -> list[Path]:
        return sorted(p for p in self.docs.rglob("*") if p.is_file())

    def tex_files(self) -> list[Path]:
        return sorted(p for p in self.tex.rglob("*") if p.is_file()) if self.tex.exists() else []

    def systems(self) -> list[str]:
        return [c.system for c in self.llm.calls]


# ── Camino feliz ───────────────────────────────────────────────────────


async def test_serie_feliz_dos_pdfs_y_nodo(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Success), r
    res = r.unwrap()
    assert res.verificados == 5 and res.descartados == []
    assert len(env.llm.calls) == 1
    pdfs = env.pdfs()
    assert [p.name for p in pdfs] == [
        "2026-12-21 Regla de la cadena - enunciados.pdf",
        "2026-12-21 Regla de la cadena - soluciones.pdf",
    ]
    assert {p.name for p in env.tex_files()} == {"enunciados.tex", "soluciones.tex"}
    detalle = env.repo.detalles[res.documento.id]
    assert detalle.verificacion.total == 5
    assert detalle.verificacion.verificados == 5
    assert detalle.version == 1 and detalle.version_de is None
    assert detalle.conceptos == ["DER-02"] and detalle.patrones == ["ERR-CADENA"]
    assert detalle.raiz_documentos == str(env.docs)
    assert {a.ruta_relativa for a in detalle.archivos} == {f"Ejercicios/{p.name}" for p in pdfs}
    assert detalle.plantilla_version == "v1"
    assert detalle.prompt_version == "v2/documentos/serie"
    assert len(detalle.ejercicios_ids) == 5
    ejercicios = res.documento.ejercicios
    assert [e.ejercicio.enunciado_latex for e in ejercicios] == [d[1] for d in _DERIVADAS]
    assert all(e.ejercicio.fuente == FuenteEjercicio.GENERADO for e in ejercicios)
    assert all(e.ejercicio.tipo == TipoEjercicio.DERIVAR_FUNCION for e in ejercicios)
    # La plantilla del plan lleva el contexto: reparto, conceptos, patrones y convenio.
    system = env.systems()[0]
    assert "1 fácil(es)" in system and "3 difícil(es)" in system
    assert "ERR-CADENA" in system and "DER-02" in system
    assert "CONVEXA (∪) donde `f''(x) > 0`" in system
    # Los enunciados no llevan soluciones (spec 03 §A3.1).
    enunciados = env.compiler.llamadas[0]
    assert "Soluci" not in enunciados


async def test_ejemplo_resuelto_un_pdf(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(
        EjemploResuelto(titulo="Cadena", ejercicio=_ej(*_DERIVADAS[3]), por_que="Repaso.")
    )

    r = await env.run(
        Encargo(tipo="ejemplo_resuelto", encargo="Un ejemplo resuelto", conceptos=["DER-02"])
    )

    assert isinstance(r, Success), r
    assert [p.name for p in env.pdfs()] == ["2026-12-21 Cadena.pdf"]
    assert r.unwrap().documento.tipo == "ejemplo_resuelto"


async def test_apuntes_un_pdf_con_error_tipico_verificado(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    error = ErrorTipico(
        patron_codigo="ERR-CADENA",
        descripcion="Olvidar la derivada interior.",
        ejemplo_error_latex=r"\frac{d}{dx} \sin(x^{2}) = \cos(x^{2})",
        correccion_latex=r"\frac{d}{dx} \sin(x^{2}) = 2x\cos(x^{2})",
    )
    env.llm.script_structured(
        Apuntes(
            titulo="Regla de la cadena",
            idea_clave="Se deriva la función exterior y se multiplica por la interior.",
            procedimiento=[PasoSolucion(latex="", explicacion="Identifica la función interior.")],
            errores_tipicos=[error],
            ejemplos_resueltos=[_ej(*_DERIVADAS[0]), _ej(*_DERIVADAS[1])],
            practica=[_ej(*d) for d in _DERIVADAS[2:]],
            por_que="Ataca ERR-CADENA.",
        )
    )

    r = await env.run(
        Encargo(tipo="apuntes", encargo="Apuntes de la regla de la cadena", conceptos=["DER-02"])
    )

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 6  # 5 ejercicios + 1 error típico
    assert [p.name for p in env.pdfs()] == ["2026-12-21 Regla de la cadena.pdf"]
    assert "Verificando error típico 1/1…" in env.progreso
    assert len(r.unwrap().documento.ejercicios) == 5


# ── Sin carpeta (Review Focus 2) ───────────────────────────────────────


@pytest.mark.parametrize("raiz", ["sin_raiz", "no_existe"])
async def test_sin_carpeta_falla_antes_del_llm(tmp_path: Path, raiz: str) -> None:
    env = _Env(tmp_path, raiz=None if raiz == "sin_raiz" else tmp_path / "no-existe")
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "NO_FOLDER"
    assert r.failure().message == MENSAJE_SIN_CARPETA
    assert env.llm.calls == []
    assert env.compiler.llamadas == []


async def test_carpeta_no_escribible_falla_antes_del_llm(tmp_path: Path) -> None:
    store = FakeDocumentStore(fail_writable=StoreError(code="NOT_WRITABLE", message="ACL"))
    env = _Env(tmp_path, store=store)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "NO_FOLDER" and r.failure().message == MENSAJE_SIN_CARPETA
    assert env.llm.calls == []


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod sin efecto",
)
async def test_carpeta_sin_permiso_de_escritura_real(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.docs.chmod(0o500)
    try:
        env.llm.script_structured(_serie())
        r = await env.run()
    finally:
        env.docs.chmod(0o700)

    assert isinstance(r, Failure) and r.failure().code == "NO_FOLDER"
    assert env.llm.calls == []


async def test_fake_store_por_defecto_sirve_sin_sistema_de_archivos(tmp_path: Path) -> None:
    store = FakeDocumentStore()
    env = _Env(tmp_path, store=store)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Success), r
    assert len(store.pdfs) == 2


async def test_save_no_escribible_despues_es_no_folder(tmp_path: Path) -> None:
    store = FakeDocumentStore(fail_save=StoreError(code="NOT_WRITABLE", message="ACL"))
    env = _Env(tmp_path, store=store)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "NO_FOLDER"
    assert r.failure().message.startswith(MENSAJE_SIN_CARPETA)


# ── Reintentos de verificación ─────────────────────────────────────────


async def test_ejercicio_falla_3_veces_se_descarta_y_se_informa(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    malo = _ej(3, "x^{3}-2x", "7x")
    env.llm.script_structured(_serie(_con_fallo(1)), malo, malo, malo)

    r = await env.run()

    assert isinstance(r, Success), r
    res = r.unwrap()
    # R24: plan + 3 regeneraciones (spec 02 §A5 "máx. 3"); después se descarta.
    assert len(env.llm.calls) == 1 + MAX_REGENERACIONES == 4
    assert [c.schema for c in env.llm.calls[1:]] == [EjercicioGenerado] * 3
    assert "Motivo: solucion" in env.systems()[1]
    assert "UN solo objeto JSON, no una lista" in env.systems()[1]
    assert res.verificados == 4
    assert len(res.descartados) == 1
    assert res.descartados[0].startswith("Ejercicio 2/5: ")
    assert "solucion" in res.descartados[0]
    detalle = env.repo.detalles[res.documento.id]
    assert detalle.verificacion.total == 5 and detalle.verificacion.verificados == 4
    assert [d.motivo for d in detalle.verificacion.descartados] == res.descartados
    assert len(detalle.ejercicios_ids) == 4
    # El PDF solo lleva lo verificado (RN-10).
    assert all("x^{3}-2x" not in tex and "7x" not in tex for tex in env.compiler.llamadas)
    assert any("x^{4}+3x^{2}" in tex for tex in env.compiler.llamadas)


async def test_area_con_las_cuentas_mal_se_resuelve_sin_regenerar(tmp_path: Path) -> None:
    """R41: el planteamiento es del LLM; la solución y los pasos los escribe SymPy."""
    env = _Env(tmp_path)
    area = EjercicioGenerado(
        tipo="area_recinto",
        dificultad=3,
        enunciado="Se quiere calcular el área comprendida entre $y = 3$ e $y = x^{2} - 2x$.",
        objetivo_latex="A",
        planteamiento_latex=["3", "x^{2} - 2x"],
        solucion_latex=r"\frac{25}{3}",
        pasos=[PasoSolucion(latex="x = 7")],
        conceptos=["DER-02"],
    )
    env.llm.script_structured(EjemploResuelto(titulo="Área", ejercicio=area, por_que="."))

    r = await env.run(Encargo(tipo="ejemplo_resuelto", encargo="Un área", conceptos=["DER-02"]))

    assert isinstance(r, Success), r
    assert len(env.llm.calls) == 1
    assert r.unwrap().verificados == 1
    assert any(r"\frac{32}{3}" in tex for tex in env.compiler.llamadas)
    assert all("25" not in tex for tex in env.compiler.llamadas)


_BLOQUE_1 = [_DERIVADAS[0], _DERIVADAS[1], _DERIVADAS[2]]
_BLOQUE_2 = [(2, "x^{5}", "5x^{4}"), (3, "x^{6}+x", "6x^{5}+1"), (5, "e^{3x}", "3e^{3x}")]
_ENCARGO_BLOQUES = Encargo(
    tipo="serie_ejercicios",
    encargo="3 de polinomios y 3 variados",
    conceptos=["DER-02"],
    bloques=[
        BloqueEncargo(descripcion="polinomios", n=3),
        BloqueEncargo(descripcion="variados", n=3),
    ],
)


async def test_cada_bloque_se_pide_por_separado_y_sale_una_sola_serie(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie(_BLOQUE_1, "Polinomios"), _serie(_BLOQUE_2, "Variados"))

    r = await env.run(_ENCARGO_BLOQUES)

    assert isinstance(r, Success), r
    assert [c.content[0].text for c in env.llm.calls] == ["polinomios", "variados"]
    assert all("una SERIE de 3 ejercicios" in s for s in env.systems())
    doc = r.unwrap().documento
    assert [e.ejercicio.enunciado_latex for e in doc.ejercicios] == [
        d[1] for d in [*_BLOQUE_1, *_BLOQUE_2]
    ]
    assert doc.titulo == "Polinomios, Variados"
    # El encargo se guarda con el documento para poder regenerarlo igual.
    assert doc.encargo == EncargoDocumento(
        texto="3 de polinomios y 3 variados", bloques=_ENCARGO_BLOQUES.bloques
    )
    assert len(env.pdfs()) == 2


async def test_un_bloque_incompleto_se_corrige_sin_repetir_los_demas(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(
        _serie(_BLOQUE_1), _serie(_BLOQUE_2[:2]), _serie(_BLOQUE_2, "Variados")
    )

    r = await env.run(_ENCARGO_BLOQUES)

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 6
    assert len(env.llm.calls) == 3
    assert "La serie debe tener 3 ejercicios y tiene 2" in env.systems()[2]


async def test_ejercicio_repetido_en_la_serie_se_sustituye(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    repetida = [*_DERIVADAS[:3], (4, "x^{4} + 3x^{2}", "4x^{3}+6x"), _DERIVADAS[4]]
    env.llm.script_structured(_serie(repetida), _ej(*_DERIVADAS[3]))

    r = await env.run()

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 5
    assert len(env.llm.calls) == 2
    system = env.systems()[1]
    assert "repetido: es igual que el ejercicio 3/5" in system
    assert "Ya están en la serie (no los repitas)" in system
    assert "- `x^{3}-2x`" in system


async def test_ejercicio_regenerado_que_verifica_entra(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie(_con_fallo(1)), _ej(3, "x^{3}-5x", "3x^{2}-5"))

    r = await env.run()

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 5 and r.unwrap().descartados == []
    assert [e.ejercicio.enunciado_latex for e in r.unwrap().documento.ejercicios][1] == "x^{3}-5x"


async def test_reparto_incorrecto_pide_correccion_y_cuenta_reintento(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    todos_medios = [(3, f, d) for _, f, d in _DERIVADAS]
    malo = _ej(3, "x^{3}-2x", "7x")
    env.llm.script_structured(_serie(todos_medios), _serie(_con_fallo(1)), malo, malo)

    r = await env.run()

    assert isinstance(r, Success), r
    systems = env.systems()
    assert "Corrección pedida" not in systems[0]
    assert "Corrección pedida" in systems[1]
    assert "Reparto (fácil, medio, difícil) esperado (1, 1, 3)" in systems[1]
    # La corrección del reparto gastó un intento: el ejercicio 2 solo se regenera 2 veces.
    assert len(env.llm.calls) == 4
    assert r.unwrap().verificados == 4
    assert r.unwrap().descartados[0].startswith("Ejercicio 2/5")


async def test_serie_desordenada_se_ordena_sin_pedir_correccion(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie(list(reversed(_DERIVADAS))))

    r = await env.run()

    assert isinstance(r, Success), r
    assert len(env.llm.calls) == 1
    assert [e.ejercicio.dificultad for e in r.unwrap().documento.ejercicios] == [1, 3, 4, 4, 5]


async def test_prompt_de_serie_pide_respetar_los_bloques(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())

    await env.run()

    system = env.systems()[0]
    assert "bloques" in system
    assert "bloque de 3: 2, 3, 4;" in system
    assert "en este orden: 2, 3, 4, 4, 5" in system


async def test_reparto_incorrecto_siempre_falla_con_llm(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    todos_medios = _serie([(3, f, d) for _, f, d in _DERIVADAS])
    env.llm.script_structured(*[todos_medios] * MAX_INTENTOS)

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "LLM"
    assert len(env.llm.calls) == MAX_INTENTOS == 4
    assert env.pdfs() == []


async def test_todos_descartados(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(
        EjemploResuelto(titulo="Cadena", ejercicio=_ej(3, "x^{3}", "7x"), por_que="."),
        *[_ej(3, "x^{3}", "7x")] * MAX_REGENERACIONES,
    )

    r = await env.run(Encargo(tipo="ejemplo_resuelto", encargo="Un ejemplo", conceptos=["DER-02"]))

    assert isinstance(r, Failure)
    assert r.failure().code == "ALL_DISCARDED"
    assert env.compiler.llamadas == [] and env.pdfs() == []


async def test_fallo_del_llm_en_el_plan(tmp_path: Path) -> None:
    env = _Env(tmp_path)  # guion vacío: el fake devuelve un error

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "LLM"
    assert env.pdfs() == []


async def test_anticopia_contra_referencias_del_concepto(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.repo.add_referencia(
        "DER-02",
        Ejercicio(
            id="evau-1",
            enunciado_latex=r"\sin(x^{2})",
            enunciado_texto="Deriva la función seno de x cuadrado.",
            tipo=TipoEjercicio.DERIVAR_FUNCION,
            dificultad=3,
            tiempo_estimado=10,
            fuente=FuenteEjercicio.EVAU_MADRID,
        ),
    )
    copia = _ej(4, r"\sin(x^{2})", r"2x\cos(x^{2})")
    env.llm.script_structured(_serie(), copia, copia, copia)

    r = await env.run()

    assert isinstance(r, Success), r
    assert "evau-1" in env.systems()[0]  # referencia de estilo en el prompt
    assert r.unwrap().verificados == 4
    assert "copia de evau-1" in r.unwrap().descartados[0]


async def test_regenerado_que_cambia_la_dificultad_se_rechaza(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    mas_dificil = _ej(5, "x^{3}-5x", "3x^{2}-5")  # correcto, pero rompe el reparto 1/1/3
    bueno = _ej(3, "x^{3}-4x", "3x^{2}-4")
    env.llm.script_structured(_serie(_con_fallo(1)), mas_dificil, bueno)

    r = await env.run()

    assert isinstance(r, Success), r
    assert len(env.llm.calls) == 3
    assert "reglas de contenido (A3.1)" in env.systems()[2]
    assert "dificultad 3" in env.systems()[2]
    ejercicios = r.unwrap().documento.ejercicios
    assert [e.ejercicio.dificultad for e in ejercicios] == [1, 3, 4, 4, 5]
    assert ejercicios[1].ejercicio.enunciado_latex == "x^{3}-4x"


async def test_regenerado_que_cambia_el_tipo_se_rechaza(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    limite = EjercicioGenerado(
        tipo="calculo_limite",
        dificultad=3,
        enunciado="Calcula el límite.",
        objetivo_latex=r"\lim_{x \to 2} \frac{x^2-4}{x-2}",
        solucion_latex="4",
        pasos=[PasoSolucion(latex="4")],
        conceptos=["DER-02"],
    )
    env.llm.script_structured(_serie(_con_fallo(1)), limite, _ej(3, "x^{3}-4x", "3x^{2}-4"))

    r = await env.run()

    assert isinstance(r, Success), r
    assert "tipo derivar_funcion" in env.systems()[2]
    assert all(
        e.ejercicio.tipo == TipoEjercicio.DERIVAR_FUNCION for e in r.unwrap().documento.ejercicios
    )


# ── Compilación ────────────────────────────────────────────────────────


async def test_compile_falla_reintenta_con_log_max_2(tmp_path: Path) -> None:
    errores = [
        CompileError(code="LATEX", log=f"! Undefined control sequence {i}") for i in range(3)
    ]
    env = _Env(tmp_path, compiler=FakeLatexCompiler(errores=errores))
    env.llm.script_structured(_serie(), _serie(), _serie())

    r = await env.run()

    assert isinstance(r, Failure)
    err = r.failure()
    assert err.code == "COMPILE"
    assert "sequence 2" in err.log
    assert err.tex_id is not None  # el último .tex queda accesible (spec 05 §13)
    systems = env.systems()
    assert len(systems) == 3  # plan + 2 correcciones
    assert "sequence 0" in systems[1] and "sequence 1" in systems[2]
    assert "\\documentclass" not in systems[1]  # el LLM nunca ve ni escribe el .tex
    assert env.llm.calls[1].schema is SerieEjercicios
    assert len(env.compiler.llamadas) == 3
    assert env.pdfs() == []
    assert env.repo.detalles == {}
    # El log queda junto a los .tex para poder consultarlo (spec 05 §13).
    log_guardado = env.tex / err.tex_id / "compile.log"
    assert "sequence 2" in log_guardado.read_text(encoding="utf-8")


async def test_compile_corregido_a_la_segunda(tmp_path: Path) -> None:
    errores = [CompileError(code="LATEX", log="! Missing $ inserted.")]
    env = _Env(tmp_path, compiler=FakeLatexCompiler(errores=errores))
    corregida = _serie(titulo="Regla de la cadena (corregida)")
    env.llm.script_structured(_serie(), corregida)

    r = await env.run()

    assert isinstance(r, Success), r
    assert r.unwrap().documento.titulo == "Regla de la cadena (corregida)"
    assert len(env.compiler.llamadas) == 3  # enunciados (falla) + enunciados + soluciones


async def test_compile_sin_tectonic_no_reintenta(tmp_path: Path) -> None:
    errores = [CompileError(code="NOT_INSTALLED", log="tectonic no encontrado")]
    env = _Env(tmp_path, compiler=FakeLatexCompiler(errores=errores))
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "COMPILE" and "tectonic" in r.failure().log
    assert len(env.llm.calls) == 1


async def test_correccion_latex_que_rompe_un_ejercicio_se_revierte(tmp_path: Path) -> None:
    errores = [CompileError(code="LATEX", log="! error")]
    env = _Env(tmp_path, compiler=FakeLatexCompiler(errores=errores))
    env.llm.script_structured(_serie(), _serie(_con_fallo(2)))

    r = await env.run()

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 5
    soluciones = env.compiler.llamadas[-1]
    assert "7x" not in soluciones and "4x^{3}+6x" in soluciones


async def test_correccion_latex_que_cambia_la_dificultad_se_revierte(tmp_path: Path) -> None:
    errores = [CompileError(code="LATEX", log="! error")]
    env = _Env(tmp_path, compiler=FakeLatexCompiler(errores=errores))
    cambiada = list(_DERIVADAS)
    cambiada[2] = (5, cambiada[2][1], cambiada[2][2])  # 4 → 5: misma matemática
    env.llm.script_structured(_serie(), _serie(cambiada))

    r = await env.run()

    assert isinstance(r, Success), r
    dificultades = [e.ejercicio.dificultad for e in r.unwrap().documento.ejercicios]
    assert dificultades == [1, 3, 4, 4, 5]


# ── Guardado (saga) ────────────────────────────────────────────────────


class _RepoQueFalla(InMemoryMemoryRepository):
    async def create_documento(
        self,
        d: Documento,
        conversacion_id: str,
        conceptos: list[str],
        patrones: list[str],
        version_de: str | None,
    ) -> Result[Documento, GraphError]:
        return Failure(GraphError(code="DB_ERROR", message="Neo4j caído", operation="x"))


async def test_store_ok_grafo_falla_borra_archivos(tmp_path: Path) -> None:
    env = _Env(tmp_path, repo=_RepoQueFalla())
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure)
    assert r.failure().code == "GRAPH"
    assert "Neo4j caído" in r.failure().message
    assert len(env.compiler.llamadas) == 2
    assert env.pdfs() == []
    assert env.tex_files() == []


async def test_conversacion_inexistente_falla_grafo_sin_archivos(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())

    r = await env.gen.run(ENCARGO, "otra", env.avisar)

    assert isinstance(r, Failure) and r.failure().code == "GRAPH"
    assert env.pdfs() == [] and env.tex_files() == []


class _RepoLento(InMemoryMemoryRepository):
    def __init__(self) -> None:
        super().__init__()
        self.entrado = asyncio.Event()
        self.seguir = asyncio.Event()

    async def create_documento(
        self,
        d: Documento,
        conversacion_id: str,
        conceptos: list[str],
        patrones: list[str],
        version_de: str | None,
    ) -> Result[Documento, GraphError]:
        self.entrado.set()
        await self.seguir.wait()
        return Failure(GraphError(code="DB_ERROR", message="fallo", operation="x"))


async def test_cancelar_durante_el_guardado_no_deja_archivos(tmp_path: Path) -> None:
    repo = _RepoLento()
    env = _Env(tmp_path, repo=repo)
    env.llm.script_structured(_serie())

    tarea = asyncio.create_task(env.run())
    await asyncio.wait_for(repo.entrado.wait(), 60)
    assert len(env.pdfs()) == 2
    tarea.cancel()
    await asyncio.sleep(0)
    repo.seguir.set()

    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert env.pdfs() == [] and env.tex_files() == []


async def test_cancelar_durante_el_llm_se_propaga(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    bloqueo = asyncio.Event()
    original = env.llm.generate_structured

    async def lento(**kwargs: object) -> object:
        await bloqueo.wait()
        return await original(**kwargs)  # type: ignore[arg-type]  # test: reenvía los kwargs

    env.llm.generate_structured = lento  # type: ignore[method-assign]  # test: LLM colgado
    tarea = asyncio.create_task(env.run())
    await asyncio.sleep(0.1)
    tarea.cancel()

    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert env.pdfs() == []


# ── Progreso y versiones ───────────────────────────────────────────────


async def test_progreso_emitido(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Success), r
    for i in range(1, 6):
        assert f"Verificando ejercicio {i}/5…" in env.progreso
    assert "Compilando PDF…" in env.progreso
    assert env.progreso.index("Verificando ejercicio 5/5…") < env.progreso.index("Compilando PDF…")


async def test_progreso_que_falla_no_rompe_la_generacion(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())

    async def roto(texto: str) -> None:
        raise RuntimeError("websocket cerrado")

    r = await env.gen.run(ENCARGO, CONV, roto)

    assert isinstance(r, Success), r


async def test_regenerar_crea_version_2(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie(), _serie())

    primero = await env.run()
    assert isinstance(primero, Success), primero
    id1 = primero.unwrap().documento.id
    segundo = await env.run(ENCARGO.model_copy(update={"version_de": id1}))

    assert isinstance(segundo, Success), segundo
    d2 = env.repo.detalles[segundo.unwrap().documento.id]
    assert d2.version == 2 and d2.version_de == id1
    assert len(env.pdfs()) == 4  # la versión 1 sigue; la 2 lleva " (2)"
    assert any(p.name.endswith("enunciados (2).pdf") for p in env.pdfs())


async def test_regenerar_documento_inexistente_falla_antes_del_llm(tmp_path: Path) -> None:
    env = _Env(tmp_path)

    r = await env.run(ENCARGO.model_copy(update={"version_de": "no-existe"}))

    assert isinstance(r, Failure) and r.failure().code == "GRAPH"
    assert env.llm.calls == []


# ── Normalización de la salida del LLM ─────────────────────────────────


async def test_normaliza_saltos_y_espacios() -> None:
    assert normalizar_texto("a\r\nb\rc", latex=False).unwrap() == "a\nb\nc"
    assert normalizar_texto("x^{2}  +\n\t x", latex=True).unwrap() == "x^{2} + x"
    assert normalizar_texto("uno   dos\n\n\n\ntres", latex=False).unwrap() == "uno dos\n\ntres"


@pytest.mark.parametrize("c", ["\x0b", "\x00", "\ud800", "\ue000", "\u0378", "\u202e"])
async def test_rechaza_caracteres_peligrosos(c: str) -> None:
    assert isinstance(normalizar_texto(f"x{c}+1", latex=True), Failure)
    assert isinstance(normalizar_texto(f"texto {c}", latex=False), Failure)


async def test_rechaza_latex_demasiado_largo_y_colapsa_espacios_enormes() -> None:
    assert isinstance(normalizar_texto("x" * (MAX_CARACTERES_LATEX + 1), latex=True), Failure)
    inicio = time.monotonic()
    r = normalizar_texto("x^" + " " * 50_000 + "{2}", latex=True)
    assert time.monotonic() - inicio < 0.5
    assert r.unwrap() == "x^ {2}"


async def test_normalizar_salida_recorre_todos_los_campos() -> None:
    ej = _ej(1, "x^{2}  +x", "2x+1").model_copy(
        update={"pasos": [PasoSolucion(latex="2x\r\n+1", explicacion="a  b")]}
    )
    r = normalizar_salida(ej)
    assert r.unwrap().objetivo_latex == "x^{2} +x"
    assert r.unwrap().pasos[0].latex == "2x +1"
    malo = ej.model_copy(update={"pasos": [PasoSolucion(latex="2x", explicacion="a\x0bb")]})
    fallo = normalizar_salida(malo)
    assert isinstance(fallo, Failure) and "pasos[0].explicacion" in fallo.failure()


async def test_ejercicio_con_caracter_de_control_se_regenera(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    derivadas = list(_DERIVADAS)
    derivadas[0] = (1, "x^{2}+x", "2x+1\x0b")
    env.llm.script_structured(_serie(derivadas), _ej(1, "x^{2}+3x", "2x+3"))

    r = await env.run()

    assert isinstance(r, Success), r
    assert r.unwrap().verificados == 5
    assert "texto no válido" in env.systems()[1]


# ── Códigos de conceptos y patrones (validación temprana, I-2) ─────────


@pytest.mark.parametrize(
    ("conceptos", "patrones", "faltan"),
    [
        (["derivadas"], ["ERR-CADENA"], "derivadas"),
        (["DER-02"], ["ERR-INVENTADO"], "ERR-INVENTADO"),
    ],
)
async def test_codigos_inexistentes_fallan_antes_del_llm(
    tmp_path: Path, conceptos: list[str], patrones: list[str], faltan: str
) -> None:
    env = _Env(tmp_path)
    encargo = ENCARGO.model_copy(update={"conceptos": conceptos, "patrones": patrones})

    r = await env.run(encargo)

    assert isinstance(r, Failure)
    assert r.failure().code == "INVALID"
    assert faltan in r.failure().message
    assert "buscar_concepto" in r.failure().message or "buscar_patrones" in r.failure().message
    assert env.llm.calls == []
    assert env.compiler.llamadas == []
    assert env.pdfs() == [] and env.tex_files() == []


async def test_codigos_existentes_no_cambian_el_camino_feliz(tmp_path: Path) -> None:
    env = _Env(tmp_path)
    env.llm.script_structured(_serie())
    assert isinstance(await env.run(), Success)


# ── Cambio de carpeta durante la generación (I-3) ──────────────────────


class _CompiladorQueCambiaLaCarpeta(FakeLatexCompiler):
    """Cambia la raíz del almacén (como Ajustes → "Dejarlos") en la primera compilación."""

    def __init__(self, store: FileDocumentStore, nueva: Path) -> None:
        super().__init__()
        self.store = store
        self.nueva = nueva

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]:
        if not self.llamadas:
            assert isinstance(await self.store.move_root(self.nueva, []), Success)
        return await super().compile(tex, timeout_s=timeout_s)


async def test_cambio_de_carpeta_al_compilar_guarda_en_la_raiz_registrada(
    tmp_path: Path,
) -> None:
    nueva = tmp_path / "nueva"
    store = FileDocumentStore(tmp_path / "docs", tmp_path / "tex")
    compiler = _CompiladorQueCambiaLaCarpeta(store, nueva)
    env = _Env(tmp_path, store=store, compiler=compiler)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Success), r
    doc = r.unwrap().documento
    assert store.root() == nueva  # el cambio se aplicó
    # Los PDFs están donde dice el grafo: la raíz con la que empezó la generación.
    assert doc.raiz_documentos == str(env.docs)
    for f in doc.archivos:
        assert (env.docs / f.ruta_relativa).is_file()
        assert not (nueva / f.ruta_relativa).exists()


class _RepoQueCambiaLaCarpetaYFalla(InMemoryMemoryRepository):
    """Cambia la raíz justo antes de escribir el nodo y después falla (compensación)."""

    def __init__(self) -> None:
        super().__init__()
        self.store: FileDocumentStore | None = None
        self.nueva: Path | None = None

    async def create_documento(
        self,
        d: Documento,
        conversacion_id: str,
        conceptos: list[str],
        patrones: list[str],
        version_de: str | None,
    ) -> Result[Documento, GraphError]:
        assert self.store is not None and self.nueva is not None
        assert isinstance(await self.store.move_root(self.nueva, []), Success)
        return Failure(GraphError(code="DB_ERROR", message="Neo4j caído", operation="x"))


async def test_cambio_de_carpeta_antes_del_grafo_no_borra_en_la_nueva_raiz(
    tmp_path: Path,
) -> None:
    nueva = tmp_path / "nueva"
    (nueva / "Ejercicios").mkdir(parents=True)
    ajenos = [
        nueva / "Ejercicios" / "2026-12-21 Regla de la cadena - enunciados.pdf",
        nueva / "Ejercicios" / "2026-12-21 Regla de la cadena - soluciones.pdf",
    ]
    for p in ajenos:  # documentos anteriores que se quedaron en la nueva carpeta
        p.write_bytes(b"anterior")
    repo = _RepoQueCambiaLaCarpetaYFalla()
    store = FileDocumentStore(tmp_path / "docs", tmp_path / "tex")
    repo.store, repo.nueva = store, nueva
    env = _Env(tmp_path, repo=repo, store=store)
    env.llm.script_structured(_serie())

    r = await env.run()

    assert isinstance(r, Failure) and r.failure().code == "GRAPH"
    assert store.root() == nueva
    assert [p.read_bytes() for p in ajenos] == [b"anterior", b"anterior"]  # intactos
    assert env.pdfs() == []  # la compensación borró en la raíz donde se guardó
    assert env.tex_files() == []
