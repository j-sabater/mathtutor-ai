"""Currículo semilla de Matemáticas II y su carga idempotente (Spec 02 §4.3).

``SeedCurriculumWorkflow``: LoadConcepts → CreatePrerequisites → CreateSeedExercises
→ VerifyDAG. La verificación del DAG (RV-01) y de los pesos :TESTS (RV-02) se hace
*antes* de escribir, sobre los datos en memoria, para no dejar la BD a medias.

Los ejercicios tienen ids estables (``EJ-…``) para que la API y la UI puedan
referirse a ellos, y sus ``pasos_solucion`` son expresiones que ``CorrectNode``
compara paso a paso con SymPy. Sus soluciones están verificadas por
``tests/unit/graph/test_seed_curriculum.py`` (oráculo SymPy).
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Failure, Result, Success

from mathtutor.domain.entities import (
    BloqueConcepto,
    Concepto,
    Ejercicio,
    FuenteEjercicio,
    RolUsuario,
    TipoEjercicio,
    TipoPrerequisito,
    User,
)
from mathtutor.domain.rules import validate_prerequisite_dag, validate_test_weights_sum
from mathtutor.domain.value_objects import LatexString
from mathtutor.graph.repositories import GraphError

__all__ = [
    "CONCEPTOS",
    "EJERCICIOS",
    "PRERREQUISITOS",
    "USUARIO_POR_DEFECTO",
    "SeedEjercicio",
    "SeedPrerrequisito",
    "SeedRepository",
    "SeedSummary",
    "SeedTest",
    "seed_curriculum",
]


# ── Modelos de datos semilla ───────────────────────────────────────────


class SeedPrerrequisito(BaseModel):
    """Arista ``(prerequisito)-[:PREREQUISITE_OF]->(dependiente)`` (Spec 01 §3).

    Las queries leen los prerrequisitos de ``c`` con ``(c)<-[:PREREQUISITE_OF*]-(pre)``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    prerequisito: str
    dependiente: str
    tipo: TipoPrerequisito
    peso: float = Field(ge=0.0, le=1.0)


class SeedTest(BaseModel):
    """Arista :TESTS de un ejercicio semilla."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    concepto_codigo: str
    peso: float = Field(ge=0.0, le=1.0)
    es_principal: bool


class SeedEjercicio(BaseModel):
    """Ejercicio semilla con sus conceptos evaluados."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ejercicio: Ejercicio
    tests: list[SeedTest]


class SeedSummary(BaseModel):
    """Recuento de lo escrito por ``seed_curriculum``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    conceptos: int
    prerrequisitos: int
    ejercicios: int
    usuarios: int


class SeedRepository(Protocol):
    """Operaciones idempotentes que necesita la carga del currículo."""

    async def upsert_concepto(self, concepto: Concepto) -> Result[None, GraphError]: ...

    async def add_prerequisite(
        self, from_codigo: str, to_codigo: str, tipo: TipoPrerequisito, peso: float
    ) -> Result[None, GraphError]: ...

    async def upsert_ejercicio(
        self, ejercicio: Ejercicio, tests: list[tuple[str, float, bool]]
    ) -> Result[None, GraphError]: ...

    async def upsert_user(self, user: User) -> Result[None, GraphError]: ...


# ── Datos: Conceptos ───────────────────────────────────────────────────


def _concepto(
    codigo: str,
    nombre: str,
    bloque: BloqueConcepto,
    nivel: int,
    descripcion: str,
    latex_definicion: str,
    prerequisitos: list[str],
) -> Concepto:
    return Concepto(
        id=f"concepto-{codigo}",
        codigo=codigo,
        nombre=nombre,
        bloque=bloque,
        nivel=nivel,
        descripcion=descripcion,
        latex_definicion=latex_definicion,
        prerequisitos_codigos=prerequisitos,
    )


_L, _D, _I = BloqueConcepto.LIMITES, BloqueConcepto.DERIVADAS, BloqueConcepto.INTEGRALES
_O, _C = BloqueConcepto.OPTIMIZACION, BloqueConcepto.CONTINUIDAD

CONCEPTOS: list[Concepto] = [
    _concepto(
        "LIM-01",
        "Límite en un punto (definición épsilon-delta)",
        _L,
        1,
        "Definición formal de límite finito en un punto",
        r"\forall \epsilon > 0, \exists \delta > 0 : 0 < |x-a| < \delta \implies |f(x)-L| < \epsilon",  # noqa: E501
        [],
    ),
    _concepto(
        "LIM-02",
        "Límites laterales",
        _L,
        1,
        "Límite por la derecha e izquierda",
        r"\lim_{x \to a^+} f(x)",
        ["LIM-01"],
    ),
    _concepto(
        "LIM-03",
        "Indeterminaciones 0/0 e ∞/∞ (Regla de L'Hôpital)",
        _L,
        2,
        "Resolución de indeterminaciones aplicando derivada",
        r"\lim \frac{f}{g} = \lim \frac{f'}{g'}",
        ["LIM-01", "DER-01"],
    ),
    _concepto(
        "LIM-04",
        "Límites en el infinito y asíntotas",
        _L,
        2,
        "Comportamiento asintótico",
        r"\lim_{x \to \pm\infty} f(x)",
        ["LIM-01"],
    ),
    _concepto(
        "DER-01",
        "Definición de derivada",
        _D,
        1,
        "Derivada como límite del cociente incremental",
        r"f'(x) = \lim_{h \to 0} \frac{f(x+h)-f(x)}{h}",
        ["LIM-01"],
    ),
    _concepto(
        "DER-02",
        "Reglas de derivación (suma, producto, cociente)",
        _D,
        1,
        "Reglas algebraicas básicas",
        r"(f \pm g)' = f' \pm g',\quad (fg)' = f'g + fg',\quad (f/g)' = \frac{f'g - fg'}{g^2}",  # noqa: E501
        ["DER-01"],
    ),
    _concepto(
        "DER-03",
        "Regla de la cadena",
        _D,
        2,
        "Derivada de función compuesta",
        r"(f \circ g)'(x) = f'(g(x)) \cdot g'(x)",
        ["DER-01", "DER-02"],
    ),
    _concepto(
        "DER-04",
        "Derivación implícita",
        _D,
        2,
        "Derivada de funciones definidas implícitamente",
        r"\frac{dy}{dx} = -\frac{\partial F/\partial x}{\partial F/\partial y}",
        ["DER-03"],
    ),
    _concepto(
        "INT-01",
        "Integral indefinida y antiderivadas",
        _I,
        1,
        "Concepto de antiderivada y constante de integración",
        r"\int f(x) dx = F(x) + C \text{ donde } F' = f",
        ["DER-01"],
    ),
    _concepto(
        "INT-02",
        "Integración por partes",
        _I,
        2,
        "Método para integrar productos",
        r"\int u dv = uv - \int v du",
        ["INT-01", "DER-02"],
    ),
    _concepto(
        "INT-03",
        "Cambio de variable (sustitución)",
        _I,
        2,
        "Método de sustitución en integrales",
        r"\int f(g(x))g'(x) dx = \int f(u) du",
        ["INT-01", "DER-03"],
    ),
    _concepto(
        "INT-04",
        "Integral definida y Teorema Fundamental",
        _I,
        2,
        "Cálculo de áreas y TFC",
        r"\int_a^b f(x) dx = F(b) - F(a)",
        ["INT-01"],
    ),
    _concepto(
        "OPT-01",
        "Optimización con derivadas (máx/mín absolutos)",
        _O,
        2,
        "Búsqueda de extremos absolutos en intervalo cerrado",
        r"f'(c)=0 \text{ y } f''(c) \neq 0 \text{ para extremos locales}",
        ["DER-02", "DER-03"],
    ),
    _concepto(
        "OPT-02",
        "Problemas de optimización aplicados",
        _O,
        3,
        "Modelado y resolución de problemas reales",
        r"\max/\min f(x) \text{ s.t. } g(x) = 0",
        ["OPT-01"],
    ),
    _concepto(
        "CON-01",
        "Continuidad en un punto",
        _C,
        1,
        "Definición épsilon-delta de continuidad",
        r"\forall \epsilon > 0, \exists \delta > 0 : |x-a| < \delta \implies |f(x)-f(a)| < \epsilon",  # noqa: E501
        ["LIM-01"],
    ),
    _concepto(
        "CON-02",
        "Teorema del valor intermedio",
        _C,
        2,
        "Existencia de raíces en intervalos",
        r"f \in C[a,b],\ f(a)f(b) < 0 \implies \exists c \in (a,b): f(c)=0",
        ["CON-01"],
    ),
]


# ── Datos: Prerrequisitos ──────────────────────────────────────────────
# Dirección idéntica al seed de Spec 01 §4 (``from`` = concepto dependiente).


def _pre(dependiente: str, prerequisito: str, tipo: str, peso: float) -> SeedPrerrequisito:
    """``_pre("LIM-02", "LIM-01", …)`` se lee «LIM-02 requiere LIM-01»."""
    return SeedPrerrequisito(
        prerequisito=prerequisito, dependiente=dependiente, tipo=TipoPrerequisito(tipo), peso=peso
    )


PRERREQUISITOS: list[SeedPrerrequisito] = [
    _pre("LIM-02", "LIM-01", "hard", 1.0),
    _pre("LIM-03", "LIM-01", "hard", 0.7),
    _pre("LIM-03", "DER-01", "hard", 0.9),
    _pre("LIM-04", "LIM-01", "soft", 0.5),
    _pre("DER-01", "LIM-01", "hard", 1.0),
    _pre("DER-02", "DER-01", "hard", 1.0),
    _pre("DER-03", "DER-01", "hard", 0.8),
    _pre("DER-03", "DER-02", "hard", 0.6),
    _pre("DER-04", "DER-03", "hard", 0.9),
    _pre("INT-01", "DER-01", "hard", 1.0),
    _pre("INT-02", "INT-01", "hard", 1.0),
    _pre("INT-02", "DER-02", "hard", 0.8),
    _pre("INT-03", "INT-01", "hard", 1.0),
    _pre("INT-03", "DER-03", "hard", 0.7),
    _pre("INT-04", "INT-01", "hard", 1.0),
    _pre("OPT-01", "DER-02", "hard", 1.0),
    _pre("OPT-01", "DER-03", "hard", 0.9),
    _pre("OPT-02", "OPT-01", "hard", 1.0),
    _pre("CON-01", "LIM-01", "hard", 1.0),
    _pre("CON-02", "CON-01", "hard", 1.0),
]


# ── Datos: Ejercicios ──────────────────────────────────────────────────
# ``enunciado_latex`` es la expresión a derivar / el límite / la integral, de modo
# que el oráculo SymPy puede comprobar la solución. Cada paso canónico es una
# expresión (sin ``=``) equivalente a lo que la alumna escribe en esa línea.


def _ej(
    id: str,
    tipo: TipoEjercicio,
    enunciado_latex: str,
    enunciado_texto: str,
    solucion: str,
    pasos: list[str],
    tests: list[tuple[str, float, bool]],
    dificultad: int = 2,
    tiempo_estimado: int = 10,
) -> SeedEjercicio:
    return SeedEjercicio(
        ejercicio=Ejercicio(
            id=id,
            enunciado_latex=LatexString(enunciado_latex),
            enunciado_texto=enunciado_texto,
            tipo=tipo,
            dificultad=dificultad,
            tiempo_estimado=tiempo_estimado,
            fuente=FuenteEjercicio.BANCO_EJERCICIOS,
            solucion_canonica_latex=LatexString(solucion),
            pasos_solucion=pasos,
        ),
        tests=[SeedTest(concepto_codigo=c, peso=p, es_principal=e) for c, p, e in tests],
    )


_DER, _INT, _LIM = (
    TipoEjercicio.DERIVAR_FUNCION,
    TipoEjercicio.CALCULAR_INTEGRAL,
    TipoEjercicio.CALCULO_LIMITE,
)

EJERCICIOS: list[SeedEjercicio] = [
    _ej(
        "EJ-DER-001",
        _DER,
        r"x^3 - 3x^2 + 2x - 5",
        "Deriva f(x) = x^3 - 3x^2 + 2x - 5",
        r"3x^2 - 6x + 2",
        [r"3x^2 - 6x + 2"],
        [("DER-02", 1.0, True)],
        dificultad=1,
        tiempo_estimado=5,
    ),
    _ej(
        "EJ-DER-002",
        _DER,
        r"x^2 \sin(x)",
        "Deriva f(x) = x^2 sen(x) (regla del producto)",
        r"2x\sin(x) + x^2\cos(x)",
        [r"2x\sin(x) + x^2\cos(x)"],
        [("DER-02", 1.0, True)],
    ),
    _ej(
        "EJ-DER-003",
        _DER,
        r"\sin(x^2)",
        "Deriva f(x) = sen(x^2) (regla de la cadena)",
        r"2x\cos(x^2)",
        [r"\cos(x^2)\cdot 2x"],
        [("DER-03", 0.7, True), ("DER-02", 0.3, False)],
    ),
    _ej(
        "EJ-DER-004",
        _DER,
        r"e^{3x^2+1}",
        "Deriva f(x) = e^(3x^2+1)",
        r"6x e^{3x^2+1}",
        [r"e^{3x^2+1}\cdot 6x"],
        [("DER-03", 1.0, True)],
    ),
    _ej(
        "EJ-DER-005",
        _DER,
        r"\frac{\ln(x)}{x}",
        "Deriva f(x) = ln(x)/x (regla del cociente)",
        r"\frac{1-\ln(x)}{x^2}",
        [r"\frac{\frac{1}{x}\cdot x - \ln(x)}{x^2}", r"\frac{1-\ln(x)}{x^2}"],
        [("DER-02", 0.6, True), ("DER-03", 0.4, False)],
        dificultad=3,
        tiempo_estimado=12,
    ),
    _ej(
        "EJ-INT-001",
        _INT,
        r"\int (3x^2 + 4x - 1) dx",
        "Calcula la integral indefinida de 3x^2 + 4x - 1",
        r"x^3 + 2x^2 - x + C",
        [r"x^3 + 2x^2 - x + C"],
        [("INT-01", 1.0, True)],
        dificultad=1,
        tiempo_estimado=5,
    ),
    _ej(
        "EJ-INT-002",
        _INT,
        r"\int x e^{x} dx",
        "Calcula la integral de x·e^x (integración por partes)",
        r"x e^{x} - e^{x} + C",
        [r"x e^{x} - \int e^{x} dx", r"x e^{x} - e^{x} + C"],
        [("INT-02", 0.8, True), ("INT-01", 0.2, False)],
        dificultad=3,
        tiempo_estimado=15,
    ),
    _ej(
        "EJ-INT-003",
        _INT,
        r"\int_{0}^{2} (x^2+1) dx",
        "Calcula la integral definida de x^2 + 1 entre 0 y 2",
        r"\frac{14}{3}",
        [r"\frac{8}{3} + 2", r"\frac{14}{3}"],
        [("INT-04", 1.0, True)],
    ),
    _ej(
        "EJ-LIM-001",
        _LIM,
        r"\lim_{x \to 0} \frac{\sin(x)}{x}",
        "Calcula el límite de sen(x)/x cuando x tiende a 0 (L'Hôpital)",
        r"1",
        [r"\lim_{x \to 0} \frac{\cos(x)}{1}", r"1"],
        [("LIM-03", 1.0, True)],
    ),
    _ej(
        "EJ-LIM-002",
        _LIM,
        r"\lim_{x \to \infty} \frac{2x^2+1}{x^2-3}",
        "Calcula el límite de (2x^2+1)/(x^2-3) cuando x tiende a infinito",
        r"2",
        [r"\lim_{x \to \infty} \frac{2 + \frac{1}{x^2}}{1 - \frac{3}{x^2}}", r"2"],
        [("LIM-04", 1.0, True)],
    ),
]

USUARIO_POR_DEFECTO = User(id="alumna_principal", nombre="Alumna Principal", rol=RolUsuario.STUDENT)


# ── Carga ──────────────────────────────────────────────────────────────


def _validate() -> Result[None, GraphError]:
    """RV-01 (DAG) y RV-02 (pesos :TESTS) sobre los datos en memoria."""
    dag = validate_prerequisite_dag(CONCEPTOS)
    if isinstance(dag, Failure):
        return Failure(
            GraphError(code="CYCLE", message=str(dag.failure()), operation="seed_validate")
        )
    for seed in EJERCICIOS:
        tests = [(t.concepto_codigo, t.peso, t.es_principal) for t in seed.tests]
        weights = validate_test_weights_sum(seed.ejercicio.id, tests)
        if isinstance(weights, Failure):
            return Failure(
                GraphError(
                    code="WEIGHTS", message=str(weights.failure()), operation="seed_validate"
                )
            )
    return Success(None)


async def seed_curriculum(repo: SeedRepository) -> Result[SeedSummary, GraphError]:
    """Carga idempotente del currículo. Se detiene en el primer fallo del repositorio."""
    validation = _validate()
    if isinstance(validation, Failure):
        return Failure(validation.failure())

    for concepto in CONCEPTOS:
        written = await repo.upsert_concepto(concepto)
        if isinstance(written, Failure):
            return Failure(written.failure())

    for pre in PRERREQUISITOS:
        linked = await repo.add_prerequisite(pre.prerequisito, pre.dependiente, pre.tipo, pre.peso)
        if isinstance(linked, Failure):
            return Failure(linked.failure())

    for seed in EJERCICIOS:
        tests = [(t.concepto_codigo, t.peso, t.es_principal) for t in seed.tests]
        upserted = await repo.upsert_ejercicio(seed.ejercicio, tests)
        if isinstance(upserted, Failure):
            return Failure(upserted.failure())

    user = await repo.upsert_user(USUARIO_POR_DEFECTO)
    if isinstance(user, Failure):
        return Failure(user.failure())

    return Success(
        SeedSummary(
            conceptos=len(CONCEPTOS),
            prerrequisitos=len(PRERREQUISITOS),
            ejercicios=len(EJERCICIOS),
            usuarios=1,
        )
    )
