# specs/03-tools-and-data-contracts.md — Contratos de Datos, Herramientas y Capa Agnóstica LLM

> **Single Source of Truth** para todos los contratos de entrada/salida (Pydantic v2), firmas de herramientas deterministas, interfaces de proveedores y parsers.
> **Estado**: **aprobada por el arquitecto** (2026-12-18).
> **Versión**: 2.1.0 — Contratos del copiloto del tutor (Parte A) y del oráculo SymPy (Parte B).
> Los contratos v1 (API de ingesta/corrección, OCR, adaptadores Anthropic/Ollama, `GraphRepository`,
> `ErrorClassifierEngine`) se retiraron en la 2.1.0 junto con el pipeline foto → OCR → corrección.

---

# Parte A — Contratos v2 (copiloto del tutor)

> Gobierna lo nuevo de spec 05 y de spec 02 Parte A. Todo modelo es Pydantic v2 con
> `ConfigDict(extra="forbid", frozen=True)` salvo que se indique. Los esquemas de API van en
> `src/mathtutor/api/schemas/v2/`. **[Decisión del arquitecto]** marca lo decidido por el usuario.

## A1. Proveedor LLM **[Decisión del arquitecto: NVIDIA API (gratuita) + LM Studio local como respaldo]**

Coste cero para el arquitecto: no se usa ningún proveedor de pago en v1. Los dos proveedores hablan
el protocolo OpenAI (`/v1/chat/completions`), así que **un único adaptador** (`OpenAICompatibleLLM`,
SDK oficial `openai` con `base_url`) sirve para ambos. Anthropic queda fuera de v1; el protocolo
sigue agnóstico (P3) para añadirlo después.

### A1.1 Proveedores
| Proveedor | `base_url` por defecto | Credencial | Papel |
|---|---|---|---|
| `nvidia` | `https://integrate.api.nvidia.com/v1` (editable) | API key de build.nvidia.com en `keyring` (servicio `MathTutor`, usuario `nvidia_api_key`) | **Principal** |
| `lmstudio` | `http://localhost:1234/v1` (editable) | ninguna | **Respaldo sin conexión** |

- **Modelos elegidos y cambiables en Ajustes en cualquier momento** **[Decisión del arquitecto]**: uno
  para conversación/generación (`modelo_chat`) y uno con visión para la importación (`modelo_vision`),
  por proveedor. La lista sale de `GET /v1/models` del proveedor. El cambio aplica al siguiente turno;
  cada mensaje y documento guarda qué proveedor/modelo lo produjo.
- Sin modelo por defecto fijo: el inicial lo decide la comparación de modelos de spec 04 y queda en
  `config.json` como valor sugerido.
- **Respaldo** **[Propuesta]**: si NVIDIA falla por red o por 429 persistente (tras los reintentos),
  la UI muestra un aviso con "Cambiar a LM Studio"; nunca se cambia de modelo en silencio.
- Términos: el acceso gratuito de NVIDIA es "para prototipado", con límite ~40 peticiones/min y sin
  garantía de disponibilidad ni de catálogo; por eso existe el respaldo local y el chequeo de capacidades.

### A1.2 Chequeo de capacidades **[Propuesta]**
Con el botón "Probar" de Ajustes (o `mathtutor llm probe`) se ejecutan 3 sondas baratas. **Estado
actual**: el resultado se muestra, pero no se guarda en `config.json` ni se repite al arrancar.

| Capacidad | Sonda | Si falla |
|---|---|---|
| `tools` | petición con una herramienta trivial y `tool_choice:"auto"`; ¿devuelve `tool_calls` con JSON válido? | El modelo no puede usarse para la conversación (sí para generación) |
| `json_schema` | `response_format={"type":"json_schema",…}` con un esquema pequeño | Modo de respaldo: esquema en el prompt + validación Pydantic + reintentos |
| `vision` | imagen pequeña con un número escrito | No puede ser `modelo_vision` |

### A1.3 Comportamiento del adaptador
| Aspecto | Regla |
|---|---|
| Streaming | siempre en la conversación (`stream=True`); los `tool_calls` se acumulan por índice |
| Herramientas | `tools` + `tool_choice:"auto"`; los argumentos se validan con el modelo Pydantic de la herramienta antes de ejecutar; argumentos inválidos → resultado de herramienta con error y el modelo reintenta (máx. 2 por llamada). En un campo opcional que no es de texto, `"None"`, `"null"` y `""` cuentan como `null` (R39) |
| Salida estructurada | `response_format` json_schema si `json_schema`; si no, respaldo de A1.2. Antes de validar se arreglan los fallos de escritura (R40, `llm/json_repair.py`): barras de LaTeX sin escapar, campos que no están en el esquema y una lista en lugar de un objeto (vale el primero). Siempre validación Pydantic; máx. 2 reintentos con el error de validación en el mensaje. En NVIDIA se pide sin razonamiento (`chat_template_kwargs.enable_thinking=false`, R37): SymPy comprueba el resultado y razonando el modelo no terminaba; si el modelo rechaza el interruptor (400), se repite sin él y no se vuelve a enviar. Espera máxima de 300 s |
| Parámetros | `temperature` 0.3 en conversación, 0.7 al generar ejercicios (variedad), 0.0 en importación; `max_tokens` por operación en config |
| Límite de ritmo | limitador cliente (token bucket) a `llm_rpm` (40 por defecto para NVIDIA, sin límite para LM Studio); 429 → backoff exponencial con `Retry-After`, máx. 3 reintentos |
| Contexto | `llm_context_tokens` por modelo (de la sonda o editable); si briefing + historial lo superan, se recortan los mensajes más antiguos de la conversación (nunca el briefing ni el system prompt) |
| Errores | sin conexión → `LLMError(code="UNAVAILABLE", recoverable=True)`; respuesta que agota el tiempo → `UNAVAILABLE` sin reintentar (R37); `finish_reason="length"` → `TRUNCATED`; filtro de contenido → `REFUSED` |

El bucle del agente lo ejecuta la app (LangGraph, spec 02 A2): herramientas locales y aprobación humana.

### A1.4 Consumo **[Propuesta]** *(sin implementar: el adaptador devuelve `LLMUsage`, pero no se guarda)*
Cada llamada registrará proveedor, modelo, operación (`conversacion` | `generacion` | `importacion` |
`eval`), tokens de entrada/salida (si el proveedor los da), latencia y reintentos en SQLite
(`%LOCALAPPDATA%\MathTutor\usage.sqlite`). Sin costes ni tope (proveedores gratuitos); sirve para el
experimento de spec 04 y para ver cuántas peticiones gasta cada documento.

### A1.5 Protocolo
```python
# src/mathtutor/llm/protocol.py
class LLMContentBlock(BaseModel):  # texto | imagen
    type: Literal["text", "image"]
    text: str | None = None
    media_type: str | None = None
    data_base64: str | None = None

class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]          # JSON Schema con additionalProperties: false

class ModelCapabilities(BaseModel):
    tools: bool
    json_schema: bool
    vision: bool
    context_tokens: int

class ConversationStreamEvent(BaseModel):
    type: Literal["text_delta", "tool_call", "message_end", "error"]
    text: str | None = None
    tool_call: ToolCall | None = None     # id, name, input (validado)
    usage: LLMUsage | None = None

class AgentLLM(Protocol):
    @property
    def capabilities(self) -> ModelCapabilities: ...
    def stream_turn(self, *, system: str, messages: list[LLMMessage], tools: list[ToolSpec],
                    temperature: float) -> AsyncIterator[ConversationStreamEvent]: ...
    async def generate_structured(self, *, system: str, content: list[LLMContentBlock],
                                  schema: type[BaseModel], temperature: float
                                  ) -> Result[BaseModel, LLMError]: ...

class AgentLLMFactory(Protocol):
    def for_role(self, role: Literal["chat", "vision"]) -> AgentLLM: ...   # lee proveedor/modelo actuales de config
    def with_models(self, *, chat: ModelRef | None = None,
                    vision: ModelRef | None = None) -> "AgentLLMFactory": ...   # copia con modelos fijados (evals)

class ModelRef(BaseModel):
    provider: Literal["nvidia", "lmstudio"]
    model: str
```
Los adapters v1 (`LLMProtocol`: Anthropic, OpenAI, Ollama) se retiraron en la 2.1.0.

## A2. Notación española **[Decisión del arquitecto: como en los exámenes EvAU]**

Tabla confirmada por el arquitecto y contrastada con los 45 PDFs de `reference/evau-madrid/`
(2026-12-18: `sen` 54 apariciones, `tg`/`arctg`/`ln` en uso, intervalos abiertos siempre con paréntesis, nunca `]a,b[`):

| Concepto | En PDFs y chat | SymPy / interno |
|---|---|---|
| Seno, tangente | `\operatorname{sen}`, `\operatorname{tg}` | `sin`, `tan` |
| Cotangente, secante, cosecante | `\operatorname{cotg}`, `\sec`, `\operatorname{cosec}` | `cot`, `sec`, `csc` |
| Inversas | `\operatorname{arcsen}`, `\operatorname{arccos}`, `\operatorname{arctg}` | `asin`, `acos`, `atan` |
| Logaritmo neperiano | `\ln` | `log` |
| Decimales | coma: `2{,}5` | punto: `2.5` |
| Intervalo abierto (extremo excluido) | `(a, b)`, `(-\infty, 3)` | `Interval.open` |
| Intervalo cerrado (extremo incluido) | `[a, b]`; mixtos `[a, b)`, `(a, b]` | `Interval`, `Interval.Lopen/Ropen` |
| Conjunto finito de valores | `\{1, 5\}` = solo 1 y 5 (nunca un intervalo) | `FiniteSet` |
| Unión | `(-\infty, 1) \cup (3, +\infty)` | `Union` |
| Derivada | `f'(x)` | `diff` |
| Convexidad / concavidad | convexa: `f''(x) > 0` (∪); cóncava: `f''(x) < 0` (∩) | `Afirmacion` `convexidad` / `concavidad` |

**Convención de convexidad [Decisión del arquitecto, R8]**: *convexa* significa `f''>0` (forma ∪) y
*cóncava* `f''<0` (forma ∩), como en los libros de LOMLOE y los exámenes EvAU de Madrid. Si el tutor
usara la contraria, el único punto de cambio es `_INTERVALOS` en `agent/tools/sympy_ops.py` (una línea).

**Implementación (R16)**: no hay funciones `to_spanish_latex` / `from_spanish_latex`. El LLM y SymPy
escriben LaTeX estándar (`\sin`, punto decimal) y la notación española se pone al final, en el PDF:
`documents/latex_safe.py` cambia los nombres de las funciones y el punto decimal (§A5).
`documents/notation.py` lee intervalos, conjuntos, puntos y restricciones para la verificación. La
importación de la fase 6 necesitará la conversión inversa (LaTeX español → LaTeX de latex2sympy2).

Reglas de lectura y escritura:
- La coma decimal solo se convierte entre dígitos (`2{,}5`, `2,5`); una coma entre expresiones
  (`f(x, y)`, intervalos, conjuntos) no se toca. Ambigüedad: dentro de `( )`, `[ ]` o `\{ \}` con dos
  números, la coma es separador si va seguida de espacio (`(1, 5)`) y decimal si no (`(1{,}5)`); la
  plantilla siempre escribe `{,}` para decimales y `, ` para separar, así que la salida nunca es ambigua.
- Pendiente (fase 6): test de ida y vuelta de la notación sobre el corpus del seed y de las
  referencias importadas.

## A3. Contrato del documento intermedio (salida estructurada del LLM)

```python
# src/mathtutor/documents/models.py
class PasoSolucion(BaseModel):
    latex: str                        # expresión verificable (sin "=" encadenados)
    explicacion: str = ""             # prosa (no verificada)

class EjercicioGenerado(BaseModel):
    tipo: TipoEjercicio               # calculo_limite | derivar_funcion | calcular_integral |
                                      # integral_definida | optimizacion | estudio_funcion |
                                      # area_recinto | volumen_revolucion (R36)
    dificultad: Annotated[int, Field(ge=1, le=5)]
    enunciado: str                    # texto con LaTeX inline en $…$
    objetivo_latex: str               # lo que SymPy verifica (límite, función a derivar, integral…)
    planteamiento_latex: list[str] = []  # optimización: función objetivo y restricciones;
                                         # área/volumen: [f, g] o [f, g, "[a, b]"]
    afirmaciones: list[Afirmacion] = []  # estudio_funcion: cada resultado como afirmación verificable
    solucion_latex: str = ""          # vacía en los tipos que resuelve SymPy (R41)
    pasos: list[PasoSolucion] = []
    conceptos: list[str]              # códigos de Concepto
    patrones_objetivo: list[str] = [] # códigos de PatronDeError que ataca a propósito
    referencia_id: str | None = None  # Ejercicio de referencia usado como modelo

class Afirmacion(BaseModel):
    tipo: Literal["dominio", "corte_eje_x", "corte_eje_y", "asintota_vertical",
                  "asintota_horizontal", "asintota_oblicua", "crecimiento", "decrecimiento",
                  "maximo", "minimo", "concavidad", "convexidad", "punto_inflexion"]
    latex: str                        # p. ej. "x = 2", "(-\infty, 1)", "(3, -4)"

class SerieEjercicios(BaseModel):
    titulo: str
    ejercicios: list[EjercicioGenerado]
    por_que: str                      # línea "por qué" (spec 05 §9.5)

class Apuntes(BaseModel):
    titulo: str
    idea_clave: str
    procedimiento: list[PasoSolucion]
    errores_tipicos: list[ErrorTipico]        # ≥ 1; {patron_codigo, descripcion, ejemplo_error_latex, correccion_latex}
    ejemplos_resueltos: Annotated[list[EjercicioGenerado], Field(min_length=2, max_length=2)]
    practica: Annotated[list[EjercicioGenerado], Field(min_length=3)]
    por_que: str

class EjemploResuelto(BaseModel):
    titulo: str
    ejercicio: EjercicioGenerado
    por_que: str
```

### A3.1 Reglas de contenido **[Decisión del arquitecto]**
- **Serie de ejercicios**: 5 ejercicios salvo que el mensaje pida otro número. Orden de fácil a
  difícil con reparto **1 fácil, 1 medio, 3 difíciles** (fácil = dificultad 1–2, medio = 3,
  difícil = 4–5). Para N ≠ 5 **[Propuesta]**: `fácil = max(1, round(0.2·N))`, `medio = max(1, round(0.2·N))`,
  `difícil = N − fácil − medio`; para N ≤ 2, el reparto lo decide el encargo. Con N > 5 cada nivel
  puede desviarse en 1 (R38).
- **Orden de la serie (R38)**: lo pone la app, no el LLM. Si la serie viene por bloques de tipos
  distintos (cada tipo en un solo tramo de 2 o más ejercicios; p. ej. 5 integrales, 5 áreas y 3
  volúmenes), se conserva el orden de los bloques y se ordena de fácil a difícil dentro de cada uno;
  si no, se ordena la serie entera. En una serie por bloques vale también la suma de los repartos de
  cada bloque (5 + 5 + 3 → 1/1/3 + 1/1/3 + 1/1/1).
- **Quién calcula (R41)**: en `integral_definida`, `area_recinto` y `volumen_revolucion` el LLM solo da
  el enunciado y el planteamiento (`solucion_latex` y `pasos` van vacíos y, si los manda, se ignoran).
  `documents/solver.py` calcula con SymPy la solución exacta y los pasos (cortes, integrando,
  primitiva, Barrow, trozos), que pasan después por la verificación de A4.
- **El enunciado y lo resuelto son el mismo problema (R42, `documents/enunciado.py`)**, en esos mismos
  tipos; si no, el ejercicio se rechaza y se pide otro:
  - Intervalo: manda el del enunciado (`$[a, b]$`, `$a \le x \le b$`, «entre `$a$` y `$b$`»
    o las rectas `$x = a$` y `$x = b$`); si no se entiende, se rechaza. Si solo lo da el
    planteamiento, vale únicamente cuando son los cortes de las curvas.
  - Curvas: cada `$y = …$` del enunciado es una curva del planteamiento y al revés (el eje X, `0`, puede
    ir con palabras).
  - Ejes: los volúmenes piden el giro alrededor del eje X y de ningún otro; las áreas no usan el eje Y.
  - Condiciones que el planteamiento no recoge («primer cuadrante», «por encima», «ejes coordenados»;
    en áreas, «sobre el eje»): no se admiten.
  - Integral definida: la integral escrita en el enunciado es la del objetivo; también vale en prosa
    («la integral de `$f$` entre `$a$` y `$b$`»).
- **Sin repetidos**: un ejercicio con las mismas curvas u objetivo que otro ya verificado del documento
  se regenera, y el prompt enseña los que ya están.
- **Series por bloques (R43)**: si el encargo trae `bloques`, se pide al LLM cada bloque por separado
  (3 llamadas para 5 + 5 + 3), cada uno con su número y su reparto; solo se corrige el bloque que falla.
  El resultado es **un** documento con los bloques en su orden. Motivo: en una sola llamada el modelo no
  acierta el total (11 y 9 ejercicios de 13).
- **PDF de enunciados**: solo enunciados; sin dificultad, sin "por qué", sin soluciones. La fórmula
  `objetivo_latex` se muestra en display solo si el texto del enunciado no trae ya una fórmula `$…$`
  (R28a: evita el duplicado; la misma regla vale en el PDF de soluciones, R35).
- **PDF de soluciones**: enunciado + todos los pasos verificados + dificultad (1–5) + línea "por qué".
  La solución dice qué resuelve (R35): en derivadas `(f)' = f'` (o `\frac{d}{dx}… = …` si el objetivo
  ya viene así); en integrales, integrales definidas y límites, `objetivo = solución`; en áreas y volúmenes,
  `A = …` / `V = …` sin repetir las curvas del planteamiento (R36); en optimización y estudio de
  función, solo el resultado.
- **Apuntes**: tantas páginas como hagan falta; idea clave, procedimiento, errores típicos de la alumna
  (cada uno con ejemplo del error y su corrección), 2 ejemplos resueltos, ≥ 3 ejercicios de práctica con
  soluciones al final.
- El generador valida el reparto y los mínimos **antes** de verificar; si no cumple, pide al LLM una
  corrección (cuenta como un reintento).

## A4. Verificación (SymPy como oráculo)

```python
# src/mathtutor/documents/verification.py
class CheckResult(BaseModel):
    nombre: Literal["bien_planteado", "solucion", "paso", "metodo_bachillerato", "anticopia"]
    ok: bool
    detalle: str = ""
    paso_indice: int | None = None

class VerificacionEjercicio(BaseModel):
    verificado: bool                  # todos los checks ok
    checks: list[CheckResult]

async def verificar_ejercicio(ej: EjercicioGenerado, sympy: SymPyToolProtocol,
                              referencias: list[Ejercicio], *, timeout_s: float = 10.0,
                              runner: SymPyProcessRunner | None = None) -> VerificacionEjercicio: ...
```
| Tipo | Bien planteado | Solución | Pasos |
|---|---|---|---|
| `calculo_limite` | el límite existe (finito o ±∞) y no es trivialmente sustituible si se pide resolver indeterminación | `limit(objetivo) == solucion` | cada paso tiene el mismo límite que el anterior, o es igual a él como expresión |
| `derivar_funcion` | función diferenciable en su dominio | `diff(objetivo) ≡ solucion` | cada paso ≡ derivada |
| `calcular_integral` | primitiva elemental (sin `erf`, `Si`, `Li`… en el resultado) | `diff(solucion) ≡ integrando` | cada paso ≡ primitiva salvo constante |
| `integral_definida` | integrando continuo en el intervalo (o impropia convergente si se pide) | valor exacto igual | primitiva verificada como en `calcular_integral`; evaluación de Barrow `F(b) − F(a)` ≡ valor |
| `optimizacion` | `planteamiento_latex` resoluble: puntos críticos reales en el dominio | extremo y valor coinciden con `solve(diff=0)` + criterio de 2.ª derivada o de extremos | cada paso algebraico ≡ |
| `estudio_funcion` | dominio, asíntotas, monotonía calculables | cada `Afirmacion` comprobada con SymPy (dominio continuo, límites para asíntotas, signo de f′ y f″ en intervalos, extremos) | los pasos de cálculo (derivadas, límites) ≡ como en su tipo |
| `area_recinto` (R36) | `objetivo_latex` = `A`; `planteamiento_latex` = `[f, g]` (el eje X es `0`) o `[f, g, [a, b]]`; sin intervalo, las curvas se cortan al menos dos veces y el recinto va del primer al último corte; curvas continuas en `[a, b]`, primitiva elemental | valor exacto igual a la suma de los valores absolutos de `∫(f − g)` en los trozos entre ceros de `f − g` | `±(f − g)`, una primitiva suya, una integral definida sin variables que vale un trozo o el total, o un número del cálculo (extremos, cortes, trozos, total) |
| `volumen_revolucion` (R36) | como `area_recinto` con `objetivo_latex` = `V`, giro alrededor del eje X; el recinto no cruza el eje (`f·g ≥ 0`) | valor exacto igual a `π` por la suma de los valores absolutos de `∫(f² − g²)` en sus trozos | `±(f² − g²)`, `±π(f² − g²)`, una primitiva suya, una integral definida o un número del cálculo (con o sin `π`) |
- `≡` = `simplify(a − b) == 0` o `equals` de la herramienta, con timeout `sympy_timeout_seconds`
  aplicado de verdad (`asyncio.wait_for` + ejecución en proceso aparte).
- **Errores típicos de los apuntes**: SymPy comprueba que `ejemplo_error_latex` es realmente
  **incorrecto** (no equivalente a lo correcto) y que `correccion_latex` es correcta. Si el "error" resulta
  ser correcto, se regenera. En el PDF el ejemplo erróneo va marcado como tal (tachado o con ✗).
- Prosa (`explicacion`, `idea_clave`, texto de `errores_tipicos`) no se verifica y se marca en el PDF
  (spec 05 §9.5). El **`procedimiento`** de los apuntes (fórmulas generales `latex` y su
  `explicacion`) tampoco se verifica: son reglas generales que SymPy no puede confirmar como un
  ejercicio concreto. La sección "Procedimiento" lleva siempre la nota "Fórmulas generales y texto
  no verificados por SymPy", aunque las explicaciones estén vacías (R32; RN-10 se cumple porque
  ningún resultado sin verificar aparece sin marcar). **Todo fragmento matemático**, en cualquier campo, pasa por un tokenizador con
  **lista blanca** de secuencias de control y entornos (R15; sustituye a "RV-04 sobre `$…$`" y a
  cualquier lista de prohibidos, que en TeX no se puede hacer segura):
  - permitidos: operadores y funciones matemáticas, letras griegas, relaciones, flechas, `\frac`,
    `\sqrt`, `\left`/`\right`, `\cdot`, `\operatorname{…}` con nombres de la lista, `\text{}` (su
    contenido se escapa como prosa), espaciado; entornos `pmatrix`, `cases`, `array`, `aligned`,
    `matrix`; `\begin`/`\end` solo con nombre permitido;
  - `\\` y pares como `\%` son un solo token; cualquier otro `%` se rechaza; tope de 2000 caracteres y
    anidamiento de llaves 50; sin caracteres de control ni letras/dígitos no ASCII en matemáticas;
  - en el render no se llama a latex2sympy (los pasos verificados ya se parsearon en el proceso
    aparte); el render es solo manipulación de cadenas. Una notación fuera de la lista hace fallar el
    render y se regenera.
- **Límites de la verificación**: las integrales impropias se rechazan siempre; las comprobaciones de
  continuidad pueden rechazar por prudencia respuestas correctas poco habituales (nunca aceptan una
  incorrecta); el timeout se aplica en un proceso aparte que se mata al vencer.

## A5. Plantillas LaTeX y compilación

```python
# src/mathtutor/documents/compiler.py
class CompiledPdf(BaseModel):
    pdf: bytes
    paginas: int
    log: str

class LatexCompilerProtocol(Protocol):
    async def compile(self, tex: str, *, timeout_s: float = 60.0) -> Result[CompiledPdf, CompileError]: ...

class TectonicCompiler:  # binario tectonic incluido; caché de paquetes offline
    def __init__(self, binary: Path | None, cache_dir: Path, *,     # None = buscar en PATH
                 allowed_preambles: frozenset[str] | None = None,
                 first_run_timeout_s: float | None = None) -> None: ...
```
- Plantillas Jinja2 con delimitadores compatibles con LaTeX (`\VAR{}`, `\BLOCK{}`) en
  `src/mathtutor/documents/templates/v1/`: `serie_enunciados.tex.j2`, `serie_soluciones.tex.j2`,
  `apuntes.tex.j2`, `ejemplo.tex.j2`, `_base.tex.j2`. Versionadas como los prompts (P7).
- **Formato: siempre A4 vertical. [Decisión del arquitecto]** Tipografía 12 pt, márgenes 2,5 cm.
- Cabecera **[Propuesta]**: título y fecha; sin nombres de personas.
- Preámbulo: `babel` español, `amsmath`, `amssymb`, `icomma` (coma decimal), macros de A2.
- Todo texto que venga del LLM se escapa para LaTeX salvo los fragmentos matemáticos, que pasan el
  tokenizador de lista blanca de §A4 (R15). Se normalizan `\r\n`/`\r` a `\n` antes del render.
- Notación al renderizar (R16): el LLM y SymPy escriben LaTeX estándar; el render mapea `\sin`→
  `\operatorname{sen}`, `\tan`→`\operatorname{tg}`, `\arcsin/\arccos/\arctan`→`arcsen/arccos/arctg`,
  `\cot`→`cotg` y el punto decimal entre dígitos a `{,}` (solo en contenido matemático).
- **Filtro del compilador (R17–R20)**, defensa en profundidad sobre la lista blanca de contenido.
  `compile` rechaza, antes de lanzar Tectonic, un `.tex` que:
  - contenga primitivas de ficheros o flujos (`\input` salvo el nombre de paquete `inputenc`,
    `\include`, `\InputIfFileExists`, `\openin`, `\openout`, `\read`, `\write`, `\immediate`,
    `\newread`, `\newwrite`, `\closein`, `\closeout`, `\catcode`, `\csname`, `\scantokens`,
    `\includegraphics`, `\verbatiminput`, `\lstinputlisting`, `\directlua`, `\special`);
  - construya nombres de secuencia de control: la secuencia `^^`, cualquier secuencia con `@`,
    `\makeatletter/\makeatother`, `\ExplSyntaxOn/Off`, palabras de control con `file`, `ximage` o
    `pic`, y `\uppercase`, `\lowercase`, `\expandafter`, `\string`, `\let`, `\def`, `\gdef`,
    `\edef`, `\xdef`, `\newcommand`, `\renewcommand`, `\providecommand`,
    `\DeclareRobustCommand`, `\protected`;
  - repita `\usepackage`, `\RequirePackage`, `\documentclass` o `\begin{document}` tras el primero;
  - no tenga `\begin{document}`, o cuyo **preámbulo** (texto anterior, con espacios normalizados) no
    coincida con uno de los **preámbulos permitidos** (R20). El preámbulo de las plantillas es
    constante (sin `\VAR` antes de `\begin{document}`); el v1 se deriva de `templates/v1/_base.tex.j2`
    y los permitidos son un parámetro del constructor: una plantilla nueva (otra versión) añade el suyo.
- Tectonic se busca en `PATH` (o en la ruta configurada), con `-X compile --untrusted`; se mata el
  árbol de procesos al vencer `timeout_s` o al cancelar el turno.
- **Timeout [R30]**: `compile_timeout_seconds` (60 s) normalmente; `compile_timeout_first_run_seconds`
  (300 s) mientras la caché de paquetes (`app_data_dir/tectonic-cache`) falta o está vacía, porque la
  primera compilación descarga el bundle (~90 s). `TectonicCompiler(…, first_run_timeout_s=…)` decide
  en cada `compile` con `compile_timeout(cache_dir, normal_s, first_run_s)`; nunca baja del normal.

## A6. Almacén de documentos
```python
# src/mathtutor/documents/store.py
class StoredFile(BaseModel):
    variante: Literal["enunciados", "soluciones", "unico"]
    ruta_relativa: str
    sha256: str
    paginas: int

class DocumentStore(Protocol):
    def root(self) -> Path | None: ...                                    # None = sin carpeta elegida
    async def save(self, tipo: TipoDocumento, titulo: str, fecha: date,
                   pdfs: dict[str, CompiledPdf], *, raiz: Path | None = None
                   ) -> Result[list[StoredFile], StoreError]: ...           # raiz None = la actual
    def resolve(self, f: StoredFile, raiz: str) -> Path: ...
    async def check(self, f: StoredFile, raiz: str) -> Literal["ok", "no_encontrado", "modificado"]: ...
    async def move_root(self, nueva: Path, archivos: list[str]) -> Result[list[str], StoreError]: ...
```
`save` reclama cada nombre final con `os.open(O_CREAT|O_EXCL|O_WRONLY)` y escribe directamente
(sirve en cualquier sistema de archivos, también sin enlaces duros, p. ej. exFAT o SMB): dos guardados
simultáneos con el mismo nombre no se pisan, la colisión pasa a ` (2)`, ` (3)`… (R21); si la escritura
falla se borra el archivo reclamado. Un corte a mitad de escritura puede dejar un PDF truncado que el
grafo no referencia (y `check` lo marcaría `modificado`). El sufijo ` (n)` respeta el máximo de 120
caracteres.

**Raíz explícita en la saga [I-3]**: la generación captura la raíz al empezar (`ctx.raiz`, tras la
sonda de escritura) y la pasa a `save(…, raiz=)` y a `remove(files, raiz=)` (la extensión de saga
`DocumentStoreSaga`); la misma raíz va a `raiz_documentos`. Si el tutor cambia la carpeta mientras se
genera, el documento queda completo en la carpeta de partida (como con "Dejarlos") y la compensación
nunca borra en la carpeta nueva. No hace falta un cerrojo con el cambio de carpeta: `move_root` solo
mueve documentos que ya están en el grafo, y un documento cuyo nodo falla no llega a estarlo.

`move_root` mueve **solo** las rutas relativas indicadas (los PDFs de la app que el grafo tiene en
la raíz actual), nunca recorre la carpeta ni sobrescribe, y devuelve las movidas; con `[]` solo
cambia la raíz. Si falla a medias deshace solo lo que movió. Una ruta del grafo cuyo archivo ya no
existe en disco se **omite** (no es un error: la app no puede mover lo que no está); una ruta que
escapa de la raíz se rechaza. Tras mover, `raiz_documentos` se
actualiza por id solo en los documentos cuyos archivos se movieron; si el grafo falla, se devuelven
exactamente esos archivos (decisiones R25, R26).
Subcarpetas `Ejercicios\`, `Apuntes\`, `Ejemplos\`; nombres con RV-09 (spec 01); el `.tex` se guarda en
`%LOCALAPPDATA%\MathTutor\tex\{documento_id}\`.

## A7. Patrones de error nuevos **[Decisión del arquitecto]**
- El tutor IA puede proponer un **patrón nuevo** cuando detecta en un mensaje un error que no encaja
  en el catálogo, o cuando el tutor lo pide explícitamente ("crea un patrón para…").
- Siempre dentro de una `Propuesta` (spec 01 §2.1.8, campo `patrones_nuevos_json`); se crea el nodo
  `PatronDeError` solo al aprobar.
```python
class PatronNuevo(BaseModel):
    codigo: Annotated[str, Field(pattern=r"^ERR-[A-Z0-9-]{3,40}$")]   # único; se rechaza si existe
    nombre: str
    descripcion: str
    concepto_codigo: str
    severidad: Annotated[int, Field(ge=1, le=3)]
    ejemplo_latex: str = ""
    correccion_latex: str = ""
```
- Antes de proponer uno nuevo, el agente busca similares en el catálogo (nombre/descripción) y, si hay
  uno parecido, propone reutilizarlo y ofrece el nuevo como alternativa en la misma tarjeta.

## A8. Herramientas del agente (contratos)
Cada herramienta: `input` y `output` Pydantic; el JSON Schema del `input` (con
`additionalProperties: false`) se envía con `strict: true`. Errores como `ToolFailure{code, message}`.

| Herramienta | Input | Output |
|---|---|---|
| `estado_alumna` | `{}` | `EstadoAlumna{bloque_actual, conceptos: [{codigo, nombre, nivel|None}], pendientes: int, ultimas_observaciones: [ObservacionResumen]}` |
| `buscar_concepto` | `{texto: str}` | `[{codigo, nombre, puntuacion}]` (máx. 5) |
| `vecindario_concepto` | `{codigo: str}` | `VecindarioConcepto` (spec 01 §4.7) |
| `historial_observaciones` | `{codigo?: str, desde?: date, limite: int = 20}` | `[ObservacionResumen]` |
| `buscar_referencias` *(fase 6)* | `{codigo: str, n: int = 3, fuente?: "evau_madrid"|"material_propio"}` | `[ReferenciaResumen{id, anio, convocatoria, numero_pregunta, enunciado_latex}]` |
| `buscar_patrones` | `{texto?: str, concepto?: str}` | `[PatronResumen]` |
| `proponer_observacion` | `{resumen, direccion, intensidad, conceptos: [str], estimaciones_iniciales: [{codigo, valor}], patrones: [str], patrones_nuevos: [PatronNuevo]}` | `{propuesta_id}` — el servidor calcula `nivel_propuesto` con RV-07 |
| `proponer_estado_curricular` | `{resumen, bloque_actual, conceptos_introducidos: [str], estimaciones_iniciales: [{codigo, valor}]}` | `{propuesta_id}` |
| `proponer_patron` | `{patron: PatronNuevo, motivo}` | `{propuesta_id}` (cuando el tutor lo pide sin observación) |
| `generar_documento` | `{tipo, encargo: str, conceptos: [str], patrones: [str], n_ejercicios?: int (1–20), bloques?: [{descripcion, n}] (suma ≤ 20; sustituye a `n_ejercicios`, R43)}` | `{documento_id, resumen, verificados, descartados}` |
Ningún input usa mapas de claves libres (incompatibles con `strict: true`): se usan listas de objetos.
`generar_documento` comprueba **antes de llamar al LLM** que cada código de `conceptos` y `patrones`
existe en el grafo (`existing_conceptos` / `existing_patrones`, Cypher parametrizado en
`graph/queries/memoria.cypher`). Si falta alguno devuelve `ToolFailure{code: "INVALID"}` con un
mensaje que nombra los códigos y remite a `buscar_concepto` / `buscar_patrones`, sin generar nada.
`proponer_patron` crea una `Propuesta` de tipo `patron` (spec 01 §4.8).
`texto_origen` de las propuestas lo rellena el servidor con el mensaje del tutor (el LLM no lo escribe).

## A9. Anti-copia
```python
# src/mathtutor/documents/anticopy.py
async def es_copia(generado: EjercicioGenerado, referencia: Ejercicio,
                   sympy: SymPyToolProtocol, *, timeout_s: float = 10.0,
                   runner: SymPyProcessRunner | None = None) -> CheckResult: ...
```
Es copia si se cumple **cualquiera**:
1. `objetivo_latex` es simbólicamente equivalente a `expresion_principal_latex` de la referencia
   (campo de spec 01 `Ejercicio`; lo extrae la importación y lo revisa el tutor; para el seed es
   `enunciado_latex`). Si la referencia no lo tiene, se omite esta regla y se aplican 2 y 3.
2. Misma estructura salvo constantes: árbol de expresión con todos los números sustituidos por un
   comodín (`srepr` normalizado) idéntico.
3. Similitud de **prosa** > 0.8 **[Decisión R9]**: ratio de `difflib.SequenceMatcher` sobre el texto
   normalizado del enunciado (minúsculas, espacios colapsados) **tras quitar** los fragmentos `$…$` y
   las fórmulas en texto plano (todo token con dígitos, operadores, `^` o una sola letra). Solo se
   aplica si el enunciado normalizado conserva **≥ 8 palabras**; el umbral 0.8 no cambia. Motivo: los
   enunciados EvAU son formulaicos ("Calcula la derivada de la función…") y la regla tal como estaba
   escrita marcaba como copia casi cualquier ejercicio del mismo tipo; lo que identifica a un ejercicio
   es su expresión (reglas 1 y 2), no la fórmula del enunciado.

Reintentos **[R24]**: "regenerar máx. 3" = generación inicial + hasta 3 regeneraciones
(`MAX_INTENTOS = 4`), coherente con "compilar máx. 2" = 2 reintentos. Un ejercicio que sigue fallando
se descarta y la tarjeta lo dice. Un reemplazo debe mantener la dificultad planificada.

**Referencias del banco [R23]**: `get_referencias` (repositorio de memoria) devuelve los ejercicios
con `fuente <> "generado"` de los conceptos pedidos (hoy, los `banco_ejercicios` del seed; las
importadas `evau_madrid` / `material_propio` de la fase 6 entrarán sin cambiar la consulta). Las lee la
anti-copia desde la fase 4, no solo las importadas en la fase 6. Una fila sin dificultad/tiempo se
trata como dato corrupto del grafo (falla la lectura, no se ignora en silencio).

**Mapeo de tipos [R22, R36]**: `TipoEjercicioDoc` se mapea 1:1 a `TipoEjercicio`; los valores
`INTEGRAL_DEFINIDA`, `AREA_RECINTO` y `VOLUMEN_REVOLUCION` están en el enum del dominio (spec 01 §2.1.2).

## A10. Importación de referencias *(fase 6, sin implementar)*
```python
class EjercicioExtraido(BaseModel):
    numero_pregunta: str
    apartado: str | None
    area: Literal["analisis", "algebra", "geometria", "probabilidad"]
    conceptos: list[str]              # vacío si fuera de Análisis
    tipo: TipoEjercicio | None
    puntuacion: float | None
    enunciado_latex: str              # re-transcrito con notación de A2
    expresion_principal_latex: str | None  # límite / función / integrando que define el ejercicio
    solucion_oficial_latex: str | None
    pagina: int

class ExtraccionPdf(BaseModel):
    formato: Literal["evau_lomce", "pau_lomloe", "material_propio"]
    ejercicios: list[EjercicioExtraido]
```
- **Extracción** **[Decisión del arquitecto: texto del PDF + modelo de visión para las fórmulas]**:
  1. `pypdfium2` extrae el texto de cada página y la renderiza a PNG (200 ppp).
  2. Página a página se llama a `generate_structured(schema=ExtraccionPagina)` con el modelo
     `vision`: la imagen de la página + su texto extraído (el texto da acentos y estructura fiables; la
     imagen, las fórmulas, que en el texto salen corruptas). `ExtraccionPagina` = fragmentos de
     `EjercicioExtraido` de esa página, con `continua_en_siguiente: bool`.
  3. Los fragmentos se fusionan por `numero_pregunta` + `apartado`; la solución oficial (en el mismo
     PDF) se asocia a su pregunta. El resultado es `ExtraccionPdf`.
  4. Sin modelo con visión disponible: solo texto, y **toda** fórmula se marca para revisión.
  - Sin OCR: el pipeline v1 de `ingestion/` se retiró en la 2.1.0.
- La importación **no es una herramienta del agente**: se inicia desde la UI (Archivo → Importar
  referencia). El subflujo (spec 02 §A6) se detiene en un *interrupt* de LangGraph para la revisión
  del tutor y continúa con `POST /api/v2/references/imports/{id}/approve`.
- Cada `enunciado_latex` debe pasar RV-04 tras convertir la notación española (§A2); los que no, se marcan para
  revisión con el error.
- Deduplicación por `sha256` del PDF (spec 01 `Importacion`).

## A11. Esquemas API v2 y eventos WS
Un módulo por recurso en `api/schemas/v2/`: `conversations.py`, `messages.py`, `proposals.py`,
`documents.py`, `graph.py`, `references.py` (fase 6), `settings.py`, `student.py`, con los modelos de
petición/respuesta de spec 05 §14.1. Eventos WS (spec 05 §14.2):
```python
class WsEvent(BaseModel):
    type: Literal["turn.started", "message.delta", "tool.started", "tool.progress", "tool.finished",
                  "proposal.created", "document.created", "turn.finished", "turn.failed",
                  "memory.updated"]
    conversacion_id: str
    turn_id: str
    data: dict[str, Any] = {}
    timestamp: datetime
```
`GET /api/v2/documents` admite `q` (título y concepto), `tipo` y `conversation_id` **[R27]**
(solo los documentos generados en esa conversación, vía `:GENERO`; consulta Cypher parametrizada,
más recientes primero). Cada elemento de la lista incluye `verificacion` (`total`, `verificados`,
`descartados`) y los conceptos, de modo que la UI pinta tarjetas y estado sin pedir cada detalle.

Evento adicional `llm.unavailable` (`{proveedor, motivo, alternativa: "lmstudio" | None}`) para el aviso de respaldo de §A1.1.
`tool.*` llevan `{nombre, etiqueta}` con la etiqueta legible en español ("Verificando con SymPy (3/5)…").

## A12. Configuración
```python
class Settings(BaseSettings):
    # … Neo4j, app, sympy_timeout_seconds …
    llm_provider: Literal["nvidia", "lmstudio"] = "nvidia"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    lmstudio_base_url: str = "http://localhost:1234/v1"
    llm_model_chat: str | None = None             # elegido en Ajustes (config.json); un único valor
    llm_model_vision: str | None = None
    llm_rpm: int = 40
    llm_temperature_chat: float = 0.3
    llm_temperature_generation: float = 0.7
    llm_context_tokens: int = 32000
    allowed_hosts: str = ""                       # R33: Host admitidos además de los de loopback (comas)
    documents_root: Path | None = None            # carpeta elegida (spec 05 §9.6)
    app_data_dir: Path                            # %LOCALAPPDATA%\MathTutor en Windows
    tectonic_binary: Path | None = None
    compile_timeout_seconds: float = 60.0         # R30: compilación con la caché de Tectonic caliente
    compile_timeout_first_run_seconds: float = 300.0  # R30: caché vacía o inexistente (primera vez)
    briefing_variant: Literal["grafo", "log_plano"] = "grafo"   # experimento spec 04
    llm_override: str | None = None               # MATHTUTOR_LLM="fake:<guion.json>"; solo con app_env="test" (spec 04 §A2.2)
```
Los ajustes editables viven en `config.json` (spec 05 §6, §8.4) y la API key en `keyring` (en WSL,
`secrets.json` con permisos 600). Prioridad: `.env` < `config.json` < secreto guardado
(`core/user_config.py`). Se guarda **un** modelo de conversación y **uno** de visión, no uno por
proveedor: al cambiar de proveedor se vuelven a elegir en Ajustes.

## A13. Checklist v2
- [x] `AgentLLM` + `OpenAICompatibleLLM` (NVIDIA y LM Studio): streaming, herramientas, salida estructurada con respaldo, visión, límite de ritmo, chequeo de capacidades.
- [ ] Registro de consumo §A1.4 y capacidades guardadas en `config.json` §A1.2.
- [x] Notación española en los PDFs (R16).
- [ ] Lectura de la notación española y test de ida y vuelta contra el corpus (fase 6).
- [x] Modelos A3 con reglas de contenido y tests.
- [x] Verificación A4 por tipo, con timeout real (incluye área y volumen, R36).
- [x] Plantillas + `TectonicCompiler` + `DocumentStore` (fase 4).
- [x] Herramientas A8 (todas menos `buscar_referencias`), anti-copia A9 (usa el banco del seed) y esquemas A11 (todos menos `references.py`).
- [ ] Fase 6: `buscar_referencias`, importación A10 y `references.py`.

---

# Parte B — Oráculo SymPy

> Contratos de `SymPyTool`, el oráculo que verifica cada ejercicio generado (§A4, RN-06). Código en
> `src/mathtutor/agent/tools/protocols.py` y `sympy_tool.py`. La configuración vigente es §A12.

### B1. `SymPyTool` — Oráculo matemático determinista

```python
# src/mathtutor/agent/tools/protocols.py (modelos de petición/respuesta)
from returns.result import Result, Success, Failure
from pydantic import BaseModel, Field, ConfigDict
from typing import Annotated, Literal
import sympy as sp


# ── Tipos de Error SymPy ──────────────────────────────────────────────
class SymPyError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: Literal[
        "PARSE_ERROR",
        "SIMPLIFY_ERROR",
        "EQUALS_ERROR",
        "DIFF_ERROR",
        "INTEGRATE_ERROR",
        "LIMIT_ERROR",
        "SOLVE_ERROR",
        "NSIMPLIFY_ERROR",
        "TIMEOUT",
    ]
    message: str
    latex_input: str | None = None
    details: dict = {}


# ── Contratos de Operaciones Atómicas ─────────────────────────────────
class ParseLatexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    latex: Annotated[str, Field(min_length=1)]
    variables: dict[str, sp.Symbol] = {}  # Símbolos predefinidos (x, y, t...)


class ParseLatexResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_repr: str  # repr(expr) para logging/debug
    expr_serialized: str  # JSON-serializable (sympy.srepr o custom)
    free_symbols: list[str]


class SimplifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    target_form: Literal["expanded", "factored", "cancelled", "auto"] = "auto"


class EqualsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr1_serialized: str
    expr2_serialized: str
    method: Literal["symbolic", "numeric", "both"] = "symbolic"
    numeric_samples: int = 10  # Para validación numérica


class EqualsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    are_equal: bool
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    method_used: str
    difference_simplified: str | None = None


class DiffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    variable: str
    order: Annotated[int, Field(ge=1, le=3)] = 1


class IntegrateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    variable: str
    limits: tuple[str | float | None, str | float | None] | None = (
        None  # (lower, upper) o None para indefinida
    )


class LimitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    variable: str
    point: str | float  # "0", "oo", "-oo", "pi/2", etc.
    dir: Literal["+", "-", "+-"] = "+-"


class SolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    variable: str
    domain: Literal["real", "complex", "integer"] = "real"


class NsimplifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expr_serialized: str
    tolerance: float = 1e-10
    rational: bool = True
    radicals: bool = True
```

### B2. Protocolo `SymPyTool`

```python
# src/mathtutor/agent/tools/protocols.py
from typing import Protocol
from returns.result import Result
from .protocols import (  # los modelos de B1 están en este mismo módulo
    ParseLatexRequest,
    ParseLatexResponse,
    SymPyError,
    SimplifyRequest,
    EqualsRequest,
    EqualsResponse,
    DiffRequest,
    IntegrateRequest,
    LimitRequest,
    SolveRequest,
    NsimplifyRequest,
)


class SymPyToolProtocol(Protocol):
    """Interfaz del oráculo matemático. Implementación usa latex2sympy2 + SymPy."""

    async def parse_latex(
        self, req: ParseLatexRequest
    ) -> Result[ParseLatexResponse, SymPyError]: ...

    async def simplify(self, req: SimplifyRequest) -> Result[ParseLatexResponse, SymPyError]: ...

    async def equals(self, req: EqualsRequest) -> Result[EqualsResponse, SymPyError]: ...

    async def diff(self, req: DiffRequest) -> Result[ParseLatexResponse, SymPyError]: ...

    async def integrate(self, req: IntegrateRequest) -> Result[ParseLatexResponse, SymPyError]: ...

    async def limit(self, req: LimitRequest) -> Result[ParseLatexResponse, SymPyError]: ...

    async def solve(self, req: SolveRequest) -> Result[list[ParseLatexResponse], SymPyError]: ...

    async def nsimplify(self, req: NsimplifyRequest) -> Result[ParseLatexResponse, SymPyError]: ...
```

### B3. Implementación `Latex2SymPyTool`

| Módulo (`src/mathtutor/agent/tools/`) | Qué hace |
|---|---|
| `sympy_tool.py` | `Latex2SymPyTool(timeout_seconds=10.0, runner=None)`: implementa el protocolo. Cada método delega en `sympy_ops` a través del runner y devuelve `Result` (nunca lanza). |
| `sympy_runner.py` | `SymPyProcessRunner`: ejecuta la operación en un proceso aparte. Si vence el timeout o se cancela la llamada, mata el proceso y el siguiente uso arranca otro. Linux: `forkserver` con SymPy precargado; Windows: `spawn`. |
| `sympy_ops.py` | Los cálculos: `parse_latex` (con `preprocess_latex`, que solo normaliza LaTeX → LaTeX, y `latex2sympy2`), `simplify`, `equals`, `diff`, `integrate`, `limit`, `solve`, `nsimplify`, y los de la verificación de documentos (`continuo_en_intervalo`, `extremo_absoluto`, `analizar_funcion`, `recinto`…). |

- Las expresiones viajan entre procesos como texto (`srepr`). El proceso principal solo maneja datos
  planos y nunca opera con expresiones que vengan del LLM (R12).
- Una operación que no termina devuelve `SymPyError(code="TIMEOUT")`; los exponentes y números
  desmesurados se rechazan antes de calcular.
- Todo script propio que use el runner necesita `if __name__ == "__main__":` (forkserver/spawn).
