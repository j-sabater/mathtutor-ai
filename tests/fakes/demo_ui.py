"""Servidor de demostración de la UI de documentos, sin Neo4j ni LLM real (Fase 4, Task 11).

Arranca la app web sobre los dobles de ``tests.fakes.api_v2`` (memoria en proceso, LLM
guionizado) con el subflujo ``DocumentGeneration`` real: SymPy verifica de verdad y el almacén
escribe los PDFs en una carpeta temporal. Sirve para probar a mano la tarjeta, el Archivo y el
visor. Al arrancar ya hay una serie en el Archivo; cada mensaje del chat genera un documento
(serie con un ejercicio descartado → apuntes → ejemplo resuelto → …).

Uso (en WSL, desde la raíz del repo, con el ``.venv`` activado)::

    PYTHONPATH=src:. python -m tests.fakes.demo_ui [--port 8000] [--tectonic]
        [--sin-carpeta] [--fallo-compilacion]

- por defecto, un compilador falso que escribe PDFs pequeños con texto (para buscar);
- ``--tectonic``: Tectonic real (caché en ``~/.cache/mathtutor-tectonic``);
- ``--sin-carpeta``: sin carpeta de documentos (error ``NO_FOLDER`` en la tarjeta);
- ``--fallo-compilacion``: la compilación falla siempre (tarjeta de error con el log).

Solo para desarrollo: nunca toca la carpeta de datos real ni llama a un LLM.
"""

from __future__ import annotations

import argparse
import re
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
from returns.result import Failure, Result, Success

from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.documents.compiler import CompiledPdf, CompileError, TectonicCompiler
from mathtutor.documents.generation import DocumentGeneration, Encargo
from mathtutor.documents.models import (
    Apuntes,
    EjemploResuelto,
    EjercicioGenerado,
    ErrorTipico,
    PasoSolucion,
    SerieEjercicios,
)
from mathtutor.documents.store import FileDocumentStore
from mathtutor.domain.memory import Conversacion
from mathtutor.llm.protocol import ConversationStreamEvent, LLMError, LLMUsage, ToolCall
from tests.fakes.api_v2 import V2Env, build_v2_env
from tests.fakes.llm import FakeAgentLLM

CONVERSACION_DEMO = "demo-documentos"
AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)

#: (dificultad, función, derivada): reparto 1 fácil, 1 medio, 3 difíciles (spec 03 §A3.1).
_DERIVADAS = [
    (1, "x^{2}+x", "2x+1"),
    (3, "x^{3}-2x", "3x^{2}-2"),
    (4, "x^{4}+3x^{2}", "4x^{3}+6x"),
    (4, r"\sin(x^{2})", r"2x\cos(x^{2})"),
    (5, "e^{2x}", "2e^{2x}"),
]

# Paso intermedio (sin simplificar) de cada derivada, para que las soluciones muestren el camino.
_INTERMEDIOS = {
    "x^{2}+x": ("2x^{1}+1", "Derivamos cada sumando con la regla de la potencia."),
    "x^{3}-2x": ("3x^{2}-2 \\cdot 1", "Derivamos cada sumando por separado."),
    "x^{4}+3x^{2}": ("4x^{3}+3 \\cdot 2x", "Potencias: bajamos el exponente y restamos uno."),
    r"\sin(x^{2})": (r"\cos(x^{2}) \cdot 2x", "Regla de la cadena: exterior seno, interior x²."),
    "e^{2x}": (r"e^{2x} \cdot 2", "Regla de la cadena: la derivada de 2x es 2."),
}

_ENCARGOS: list[dict[str, Any]] = [
    {"tipo": "serie_ejercicios", "encargo": "5 ejercicios de regla de la cadena"},
    {"tipo": "apuntes", "encargo": "Apuntes de la regla de la cadena"},
    {"tipo": "ejemplo_resuelto", "encargo": "Un ejemplo resuelto de regla de la cadena"},
]


def _ej(dificultad: int, funcion: str, derivada: str) -> EjercicioGenerado:
    intermedio, porque = _INTERMEDIOS[funcion]
    pasos = [PasoSolucion(latex=derivada, explicacion="Simplificamos.")]
    if derivada == "7x":  # el ejercicio estropeado a propósito: SymPy lo rechaza
        pasos = [PasoSolucion(latex=derivada, explicacion="Derivamos término a término.")]
    else:
        pasos.insert(0, PasoSolucion(latex=intermedio, explicacion=porque))
    return EjercicioGenerado(
        tipo="derivar_funcion",
        dificultad=dificultad,
        enunciado=f"Calcula la derivada de $f(x) = {funcion}$.",
        objetivo_latex=funcion,
        solucion_latex=derivada,
        pasos=pasos,
        conceptos=["DER-02"],
    )


class DemoLLM(FakeAgentLLM):
    """LLM guionizado sin fin: cada mensaje del tutor pide un documento y luego lo comenta.

    ``stream_turn`` alterna llamada a ``generar_documento`` / texto final; las salidas
    estructuradas se eligen por esquema. Las series del chat traen un ejercicio con la solución
    mal (SymPy lo rechaza y, tras los reintentos, se descarta).
    """

    def __init__(self) -> None:
        super().__init__()
        self._turno = 0
        self._series = 0

    async def stream_turn(self, **_: Any) -> AsyncIterator[ConversationStreamEvent]:
        n = self._turno
        self._turno += 1
        if n % 2 == 0:
            args = {**_ENCARGOS[(n // 2) % len(_ENCARGOS)], "conceptos": ["DER-02"]}
            call = ToolCall(id=f"demo-{n}", name="generar_documento", input=args)
            yield ConversationStreamEvent(type="tool_call", tool_call=call)
        else:
            texto = "Listo: aquí tienes el documento. Cada resultado está **verificado** con SymPy."
            yield ConversationStreamEvent(type="text_delta", text=texto)
        yield ConversationStreamEvent(type="message_end", usage=LLMUsage())

    async def generate_structured(
        self, *, schema: type[BaseModel], **_: Any
    ) -> Result[BaseModel, LLMError]:
        salida: BaseModel
        if schema is SerieEjercicios:
            self._series += 1
            derivadas = list(_DERIVADAS)
            if self._series > 1:  # la del arranque, sin descartes
                dif, f, _d = derivadas[2]
                derivadas[2] = (dif, f, "7x")
            salida = SerieEjercicios(
                titulo="Regla de la cadena: ¿x→0?",
                ejercicios=[_ej(*d) for d in derivadas],
                por_que="Ataca ERR-CADENA (olvida la derivada interior) · nivel 0.45.",
            )
        elif schema is Apuntes:
            salida = Apuntes(
                titulo="Regla de la cadena",
                idea_clave="Se deriva la función exterior y se multiplica por la interior.",
                procedimiento=[PasoSolucion(latex="", explicacion="Identifica la interior.")],
                errores_tipicos=[
                    ErrorTipico(
                        patron_codigo="ERR-CADENA",
                        descripcion="Olvidar la derivada interior.",
                        ejemplo_error_latex=r"\frac{d}{dx} \sin(x^{2}) = \cos(x^{2})",
                        correccion_latex=r"\frac{d}{dx} \sin(x^{2}) = 2x\cos(x^{2})",
                    )
                ],
                ejemplos_resueltos=[_ej(*_DERIVADAS[0]), _ej(*_DERIVADAS[1])],
                practica=[_ej(*d) for d in _DERIVADAS[2:]],
                por_que="",
            )
        elif schema is EjemploResuelto:
            salida = EjemploResuelto(
                titulo="Derivada de sin(x²)", ejercicio=_ej(*_DERIVADAS[3]), por_que="Repaso."
            )
        elif schema is EjercicioGenerado:  # regeneración de un ejercicio que no verificó
            dif, f, _d = _DERIVADAS[2]
            salida = _ej(dif, f, "7x")
        else:
            return Failure(
                LLMError(
                    code="INVALID_OUTPUT",
                    message=f"DemoLLM: esquema no previsto {schema.__name__}",
                    provider="fake",
                    recoverable=False,
                )
            )
        return Success(salida)


# ── Compilador falso con texto (para probar la búsqueda del visor) ──────────────────────
def _texto_pdf(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_con_texto(paginas: list[list[str]]) -> bytes:
    """PDF A4 válido con una página por elemento y sus líneas en Helvetica (WinAnsi)."""
    objetos: list[bytes] = []
    n_pag = len(paginas)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n_pag))
    objetos.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objetos.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pag} >>".encode())
    objetos.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    for i, lineas in enumerate(paginas):
        contenido = ["BT /F1 12 Tf 72 770 Td 16 TL"]
        contenido += [f"({_texto_pdf(linea)}) '" for linea in lineas]
        contenido.append("ET")
        stream = "\n".join(contenido).encode("cp1252", "replace")
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode()
        )
        objetos.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, obj in enumerate(objetos, start=1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n".encode()
    out += f"startxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


_COMANDO = re.compile(r"\\[A-Za-z]+\*?|[{}$\\]")


class TextPdfCompiler:
    """Compilador falso: 2 páginas (3 si hay soluciones) con texto sacado del ``.tex``."""

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]:
        lineas = [
            " ".join(_COMANDO.sub(" ", linea).split())
            for linea in tex.splitlines()
            if "Calcula" in linea or "Soluci" in linea
        ]
        lineas = [linea for linea in lineas if linea][:30] or ["Documento de demostración"]
        n = 3 if "Soluci" in tex else 2
        paginas = [
            [f"MathTutor (demo) - pagina {i + 1} de {n}", "", *lineas[i::n]] for i in range(n)
        ]
        return Success(CompiledPdf(pdf=pdf_con_texto(paginas), paginas=n))


class FailingCompiler:
    """Falla siempre con un log de LaTeX (tarjeta de error, spec 05 §13)."""

    async def compile(
        self, tex: str, *, timeout_s: float = 60.0
    ) -> Result[CompiledPdf, CompileError]:
        log = "! Undefined control sequence.\nl.42 \\fraq{1}{x}\n(demo: fallo forzado)"
        return Failure(CompileError(code="LATEX", log=log))


class _Diferido:
    """``DocumentGenerator`` que se conecta después de construir el entorno."""

    gen: DocumentGeneration | None = None

    async def run(self, encargo: Encargo, conversacion_id: str, on_progress: Any) -> Any:
        assert self.gen is not None
        return await self.gen.run(encargo, conversacion_id, on_progress)


def build_demo(
    *, tectonic: bool = False, sin_carpeta: bool = False, fallo_compilacion: bool = False
) -> tuple[V2Env, Path | None]:
    """Entorno de la demo y su carpeta de documentos (``None`` con ``sin_carpeta``)."""
    base = Path(tempfile.mkdtemp(prefix="mathtutor-demo-"))
    raiz: Path | None = None if sin_carpeta else base / "Documentos"
    if raiz is not None:
        raiz.mkdir()
    store = FileDocumentStore(raiz, base / "tex")
    diferido = _Diferido()
    env = build_v2_env(llm=DemoLLM(), documents=diferido, store=store)
    # La carpeta de datos de la demo es la que guarda los ``.tex`` (la tarjeta de error la cita).
    env.settings = env.settings.model_copy(update={"app_data_dir": base})
    env.app.state.settings = env.settings
    env.repo.add_patron("ERR-CADENA", "DER-02")
    env.repo.conversaciones[CONVERSACION_DEMO] = Conversacion(
        id=CONVERSACION_DEMO,
        titulo="Demo: documentos",
        estado="activa",
        created_at=AHORA,
        updated_at=AHORA,
    )
    compiler: Any
    if fallo_compilacion:
        compiler = FailingCompiler()
    elif tectonic:
        compiler = TectonicCompiler(None, Path.home() / ".cache" / "mathtutor-tectonic")
    else:
        compiler = TextPdfCompiler()
    diferido.gen = DocumentGeneration(
        env.app.state.llm_factory,
        Latex2SymPyTool(timeout_seconds=10.0),
        compiler,
        store,
        env.repo,
        env.clock,
        PromptTemplatesV2(),
    )
    _con_documento_inicial(env, diferido)
    return env, raiz


def _con_documento_inicial(env: V2Env, gen: _Diferido) -> None:
    """Al arrancar genera una serie en la conversación de demo (el Archivo no empieza vacío)."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async def nada(_: str) -> None:
            return None

        encargo = Encargo(
            tipo="serie_ejercicios", encargo="Serie inicial de la demo", conceptos=["DER-02"]
        )
        r = await gen.run(encargo, CONVERSACION_DEMO, nada)
        estado = "lista" if not isinstance(r, Failure) else f"falló ({r.failure().code})"
        print(f"[demo] serie inicial {estado}")
        yield

    env.app.router.lifespan_context = lifespan


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--tectonic", action="store_true", help="compilar con Tectonic real")
    p.add_argument("--sin-carpeta", action="store_true", help="sin carpeta de documentos")
    p.add_argument("--fallo-compilacion", action="store_true", help="la compilación falla")
    a = p.parse_args()
    env, raiz = build_demo(
        tectonic=a.tectonic, sin_carpeta=a.sin_carpeta, fallo_compilacion=a.fallo_compilacion
    )
    print(f"[demo] carpeta de documentos: {raiz}")
    uvicorn.run(env.app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
