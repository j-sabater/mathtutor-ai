# specs/04-testing-evals-and-infra.md — Testing, Evals Anti-Alucinación, Docker y CI/CD

> **Single Source of Truth** para estrategia de testing, evaluación de calidad del agente, infraestructura containerizada y pipeline CI/CD.
> **Estado**: **aprobada por el arquitecto** (2026-12-18).
> **Versión**: 2.1.0 — Copiloto del tutor. La antigua Parte B (testing, evals y Docker del flujo v1
> foto → OCR → corrección) se retiró en la 2.1.0 junto con ese código.

> **Estado a 2026-12-23**: unit y contract (1045 tests) e integración con Neo4j y Tectonic reales, en
> verde. Sin implementar: E2E (§A6), evals (§A5), tests de escritorio (§A7) y CI (§A8). Detalle en §A9.

---

# Parte A — Testing, evals e infraestructura v2 (copiloto del tutor)

> Cubre lo nuevo de specs 01–03 (Parte A / v2) y spec 05. **[Decisión del arquitecto]** marca lo
> decidido por el usuario; **[Propuesta]** lo propuesto por el agente y aprobado con la spec.

## A1. Principios
1. **Ningún test de `make test`, `make test-int` ni `make test-e2e` llama a un LLM real.** Usan
   `FakeAgentLLM` (A2.2). Las llamadas reales solo ocurren en los evals manuales (A5).
2. SymPy, Neo4j (testcontainer) y Tectonic son reales en integración: son el oráculo y el producto.
3. Determinismo: semillas fijas, relojes inyectados (`Clock` Protocol), carpetas temporales por test.
4. Cobertura: unit + contract ≥ 90 %, integration ≥ 70 % (AGENTS.md §8).
5. Pirámide: `tests/unit/` (lógica pura, < 30 s), `tests/contract/` (esquemas Pydantic, HTTP/WS,
   parámetros Cypher, conformidad con Protocols), `tests/integration/` (Neo4j en testcontainer,
   SymPy y Tectonic reales), `tests/e2e/` (UI con Playwright). Dobles compartidos en `tests/fakes/`.

## A2. Dobles de prueba y fixtures

### A2.1 Fixtures

> **Estado actual**: `tests/fixtures/v2.py` no existe. `tests/integration/conftest.py` da `neo4j_url`,
> `neo4j_driver` y `migrated_driver` (y la función `seed`); los dobles se importan de `tests/fakes/` y
> `FixedClock` de `core/clock.py`; el estado de ejemplo es `tests/fixtures/alumna_grande.json`. Sin
> Docker o sin Tectonic, los tests de integración **se saltan** (`MATHTUTOR_ALLOW_NO_TECTONIC` no
> existe todavía). La tabla es el objetivo.

| Fixture | Ámbito | Qué da |
|---|---|---|
| `neo4j_container` | session | Neo4j 5.26 testcontainer con migraciones v1 + `V2.0.0__copiloto.cypher` aplicadas |
| `graph` | function | repositorios v2 sobre el contenedor; borra todos los nodos al terminar (aislamiento P6) |
| `seeded_graph` | function | `graph` + seed curricular + una alumna con estado de ejemplo (`tests/fixtures/alumna_ejemplo.json`) |
| `documents_root` | function | `tmp_path / "Documentos"` configurado como carpeta de documentos |
| `fake_llm` | function | `FakeAgentLLM` con guion vacío |
| `clock` | function | `FixedClock(2026-12-18T10:00:00+01:00)` |
| `tectonic` | session | `TectonicCompiler` real; si el binario no está, el test **falla** (no se salta) en CI y se marca `skip` solo con `MATHTUTOR_ALLOW_NO_TECTONIC=1` en local |
| `evau_pdf` | session | ruta a un PDF real de `reference/evau-madrid/` (2024-ordinaria) |

### A2.2 `FakeAgentLLM`
```python
# src/mathtutor/llm/fake.py (tests/fakes/llm.py lo reexporta)
class ScriptedTurn(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = []

class FakeAgentLLM:   # implementa AgentLLM (spec 03 §A1.5)
    def __init__(self, capabilities: ModelCapabilities | None = None) -> None: ...
    def script_turns(self, *turns: ScriptedTurn) -> None: ...          # respuestas de stream_turn en orden
    def script_structured(self, *outputs: BaseModel | LLMError) -> None: ...
    def fail_with(self, error: LLMError, times: int = 1) -> None: ...
    calls: list[RecordedCall]                                           # para aserciones
```
- **Nivel**: el fake sustituye al **protocolo** `AgentLLM` (por encima de los reintentos), para
  probar agente, generación e importación. La lógica interna del adaptador (reintentos, JSON inválido,
  429, acumulación de `tool_calls`) se prueba con el `OpenAICompatibleLLM` real contra un servidor
  HTTP simulado (`respx` sobre el cliente `openai`) que devuelve respuestas crudas.
- Se emite en trozos (`text_delta` de 5 caracteres) para probar el streaming.
- La app se arranca con el fake en E2E vía `MATHTUTOR_LLM=fake:<ruta_guion.json>` (solo si
  `APP_ENV=test`; en otro entorno el arranque falla).

## A3. Tests unitarios y de contrato (casos obligatorios)
Cada fila es al menos un test; los valores exactos vienen de la spec citada.

| Área | Casos | Spec |
|---|---|---|
| RV-07 dominio | ±0.05/0.15/0.25 por intensidad; recorte a [0,1]; valor exacto en edición | 01 RV-07 |
| RV-08 propuestas | transiciones válidas; `aprobada→pendiente` y `descartada→aprobada` rechazadas; tipo `patron` no crea Observacion | 01 RV-08, §4.8 |
| RV-09 nombres | caracteres prohibidos de Windows, nombres reservados (`CON`, `NUL`…), longitud, colisiones (`-2`) | 01 RV-09 |
| RV-10 estimación inicial | concepto sin datos usa la estimación propuesta; sin estimación → `None` (gris) | 01 RV-10 |
| Notación | tabla A2 completa ida y vuelta; coma decimal vs separador (`(1, 5)` intervalo, `(1{,}5)` número); `\{1, 5\}` → `FiniteSet` | 03 §A2 |
| Reglas de contenido | serie de 5 = 1/1/3 ordenada; N=8 y N=3 con la fórmula; N=13 por bloques ordenada dentro de cada bloque y ±1 por nivel (R38); apuntes con 1 ejemplo → error; práctica < 3 → error | 03 §A3.1 |
| Verificación | por tipo, un caso correcto y uno incorrecto; paso inválido marcado con su índice; `erf` en primitiva → mal planteado; timeout de SymPy → check fallido, no cuelgue; error típico que resulta correcto → regenerar | 03 §A4 |
| Anti-copia | equivalente simbólico; misma estructura con otras constantes; enunciado con similitud 0.81 vs 0.79; referencia sin `expresion_principal_latex` | 03 §A9 |
| Plantillas | enunciados sin dificultad ni "por qué"; soluciones con todo; A4 vertical en el preámbulo; escape de `%`, `&`, `_` en texto del LLM | 03 §A5 |
| Adaptador (con `respx`) | `tool_calls` acumulados por índice en streaming; argumentos inválidos → error de herramienta y reintento (máx. 2); respaldo JSON sin `json_schema`; 429 con `Retry-After`; limitador a 40 rpm (reloj falso); `finish_reason=length` → `TRUNCATED` | 03 §A1.3 |
| Chequeo de capacidades | cada sonda en éxito/fallo y su efecto en qué roles admite el modelo | 03 §A1.2 |
| Importación | fusión de fragmentos por `numero_pregunta`+`apartado` con `continua_en_siguiente`; solución oficial asociada; sin visión → todas las fórmulas a revisión | 03 §A10 |
| Briefing | ≤ 1 500 tokens (`tiktoken` `o200k_base`) con el estado de ejemplo grande; variante `log_plano` con el mismo presupuesto | 05 §11 |
| Contrato API v2 | cada endpoint de spec 05 §14.1: códigos, esquema, `extra="forbid"`; token de sesión obligatorio | 05 §14 |
| Contrato WS | orden `turn.started → message.delta* → … → turn.finished`; `turn.failed` y `llm.unavailable` | 05 §14.2, 03 §A11 |
| Cypher v2 | todas las queries nuevas parametrizadas (extiende B §4.2) | 01 §4.7–4.10 |

## A4. Integración (Neo4j real + SymPy + Tectonic, LLM falso)
1. Aprobar propuesta de observación → `Observacion`, `CambioDominio`, nivel nuevo; revertir → nivel anterior.
2. Aprobar propuesta `patron` → `PatronDeError` creado; revertirla con una Observacion que lo usa → `CONFLICT`.
3. Generar serie (guion del fake con 5 ejercicios válidos + 1 inválido) → el inválido se regenera;
   2 PDFs en `Ejercicios\`, nodo `Documento` con SHA-256 correcto, `:CONTIENE` a 5 `Ejercicio`.
4. Compilación fallida (LaTeX roto a propósito) → compensación: sin archivos huérfanos ni nodo.
5. Importar `evau_pdf` con el fake de visión → interrupt de revisión → aprobar → `Ejercicio` con
   `fuente="evau_madrid"`, año y convocatoria del nombre de archivo; reimportar → deduplicado por SHA-256.
6. `move_root` con archivos existentes → rutas relativas siguen resolviendo; archivo borrado a mano → `no_encontrado`.
7. Conversación de 2 turnos con el fake: el segundo turno recibe un briefing que incluye la propuesta aprobada en el primero.

## A5. Evals con modelos reales (manuales) **[Propuesta]**

> **Estado: sin implementar.** No existen el dataset, los runners ni los comandos `make eval-v2` y
> `make eval-review`.

Se ejecutan a mano (`make eval-v2 …`), nunca en CI: dependen de la red, de la cuota gratuita de
NVIDIA (~40 peticiones/min) y de que LM Studio esté abierto. Resultados en `evals/results/<fecha>-<runner>/`
(JSON + informe Markdown), versionados.

### A5.1 Dataset (`evals/dataset/v2/`)
- `escenarios/*.json`: **12 escenarios** = estado de la alumna (observaciones, dominio, patrones) + un
  encargo del tutor en lenguaje natural + `generar_documento_input` (la llamada a la herramienta que
  un agente correcto haría, escrita a mano). Reparto: 6 series de ejercicios, 3 apuntes, 3 ejemplos;
  cubren límites, derivadas, integrales y optimización; 4 con patrones de error marcados.
- `transcripcion/*.json`: **15 preguntas** de exámenes reales con su `expresion_principal_latex` y
  enunciado transcritos a mano (verdad de referencia), elegidas entre formatos 2017–2024 y 2025+.
  El agente las prepara y el tutor las revisa antes del primer eval de visión.

### A5.2 Runners (`evals/runners/v2/`)
Dos modos por escenario: **agente** (el encargo entra en la conversación completa; mide también si el
agente llama a `generar_documento` con parámetros razonables) y **directo** (se ejecuta el subflujo de
generación con `generar_documento_input`). "Verificado a la primera" se mide siempre en el subflujo de
generación. Los modelos sin `tools` solo corren en modo directo. Los modelos se fijan con
`AgentLLMFactory.with_models` (spec 03 §A1.5), sin tocar `config.json`. El juez se pasa con
`--judge proveedor:modelo` y debe ser distinto de los evaluados; sin `--judge` no hay nota de juez.

| Runner | Qué hace | Métricas |
|---|---|---|
| `generation_quality` | ejecuta los 12 escenarios con el modelo configurado | % ejercicios verificados a la primera; reintentos por documento; % documentos completos; cumplimiento de reglas de contenido (debe ser 100 % en lo entregado); peticiones y segundos por documento |
| `model_comparison` | `generation_quality` para cada modelo de `--models` (proveedor:modelo, lista) | las mismas, en una tabla por modelo; candidatos sin `tools` se excluyen de la conversación |
| `vision_transcription` | importa las 15 preguntas con cada modelo de visión | % `expresion_principal_latex` equivalente con SymPy a la referencia; % enunciados con similitud > 0.9; fórmulas marcadas para revisión |
| `briefing_experiment` | los 12 escenarios con `briefing_variant=grafo` y `=log_plano` (mismo modelo, mismo presupuesto de tokens) | % ejercicios que atacan los patrones registrados; desviación entre dificultad y dominio; repetición de material ya dado; preferencia a ciegas del tutor; juez LLM |

### A5.3 Revisión a ciegas del tutor
Cuánto revisa el tutor: en `briefing_experiment`, 12 pares (grafo vs log plano). En
`model_comparison`, las métricas automáticas ordenan los modelos y el tutor revisa solo los **2 mejores**
(12 pares); el resto queda descartado por métricas.
`make eval-review RUN=<carpeta>` abre una página local que muestra, por escenario, dos documentos
(A y B en orden aleatorio, sin indicar condición ni modelo) y guarda la preferencia (A / B / igual) y
un comentario. El desciframiento se hace al cerrar. Sirve para `briefing_experiment` y `model_comparison`.

### A5.4 Juez LLM
Rúbrica en `evals/prompts/judge.j2` (P7): adecuación al encargo, a los patrones y al nivel; estilo
EvAU; variedad. Escala 1–5 por criterio. **El juez es un modelo distinto del que genera**; su nota
es secundaria: si contradice al tutor, manda el tutor.

### A5.5 Umbrales
| Métrica | Umbral | Bloquea |
|---|---|---|
| Alucinación matemática en material entregado | **0 %** | release |
| Reglas de contenido en material entregado | **100 %** | release |
| Compilación a PDF (a la primera o tras reintento) | ≥ 99 % | release |
| Ejercicios verificados a la primera (modelo elegido) | ≥ 70 % | elección de modelo |
| Transcripción: `expresion_principal_latex` equivalente | ≥ 90 % | elección de modelo de visión |
| Serie de 5 ejercicios | < 90 s orientativo | no bloquea |

El experimento del grafo **no tiene umbral**: su resultado (a favor, en contra o sin diferencia) es
el hallazgo del proyecto y se documenta en `evals/results/` y en `MEMORY.md`.

## A6. E2E (Playwright, UI servida en navegador)

> **Estado (2026-12-23): pendiente.** La UI existe (spec 05 fases 3, 4 y 5) pero Playwright aún no
> está instalado; la UI se ha probado a mano con un servidor de demo (alumna de
> `tests/fixtures/alumna_grande.json` + LLM guionizado: `python -m tests.fakes.demo_ui`).
- La UI se prueba en Chromium servida por `uvicorn` (`APP_ENV=test`, `MATHTUTOR_LLM=fake:…`), no
  dentro de pywebview: mismo HTML/JS que la app de escritorio.
- Ganchos de test (solo existen con `APP_ENV=test`; con otro valor no se registran):
  - token de sesión fijo leído de `MATHTUTOR_SESSION_TOKEN`; el servidor lo inyecta en la página como
    lo haría pywebview (spec 05 §6.2);
  - `POST /api/v2/_test/documents-root {path}` sustituye al diálogo nativo de carpeta;
  - `MATHTUTOR_LLM=fake:<guion.json>` → `Settings.llm_override` (spec 03 §A12).
- Escenarios: (1) primer arranque: elegir carpeta (vía el gancho de test) →
  configurar LM Studio → seed; (2) conversación con tarjeta de propuesta → aprobar → el panel del
  grafo cambia el color del concepto; (3) pedir serie → tarjeta de documento → abrir en el visor PDF.js
  → pantalla completa; (4) panel del grafo: hover muestra el valor exacto con 2 decimales; arrastre
  mueve la vista; (5) Ajustes: cambiar de modelo y "Probar"; (6) aviso `llm.unavailable` →
  "Cambiar a LM Studio"; (7) KaTeX renderiza el corpus de fórmulas EvAU sin errores.
- Capturas de pantalla de referencia por escenario (comparación visual con tolerancia) **[Propuesta]**.

## A7. App de escritorio y empaquetado *(fase 7, sin implementar)*
- `tests/desktop/` (solo Windows, marcador `windows`, deseleccionado por defecto en `pyproject.toml`;
  no en CI v1). Se ejecutan con el Python de Windows del venv `.venv-win` que crea `build_windows.ps1`
  (el `.venv` de desarrollo vive en WSL) y **no cuentan** para los umbrales de cobertura:
  - supervisor de Neo4j: arranca, healthcheck `bolt`, se para al cerrar; puerto ocupado → otro puerto;
  - instancia única: segundo arranque enfoca la ventana existente;
  - token de sesión: petición sin token → 401.
- `scripts/build_windows.ps1` **[Decisión del arquitecto: build manual]**:
  1. crea venv limpio, instala `.[desktop]`;
  2. descarga y verifica por SHA-256 Neo4j Community 5.26, JRE Temurin y Tectonic (versiones fijadas
     en `scripts/desktop-deps.lock.json`);
  3. precalienta la caché de paquetes de Tectonic compilando las plantillas de spec 03 §A5;
  4. PyInstaller (modo carpeta) + Inno Setup;
  5. **smoke test** del instalado: arranque en frío < 15 s hasta la ventana lista, `GET /health` = ok,
     `MathTutor.exe smoke --out <tmp>` (comando CLI `mathtutor smoke`): verifica con SymPy y compila con
     Tectonic una serie de ejercicios fija incluida en el paquete (`documents/fixtures/smoke_serie.json`),
     sin red y sin LLM, y comprueba que salen los 2 PDFs;
     cerrar y comprobar que no queda ningún proceso `java`.
- Tamaño del instalador registrado en cada build (objetivo orientativo 400–550 MB).

## A8. Infraestructura de desarrollo y CI
- Docker sigue siendo solo para desarrollo (Neo4j de `make up`). La app de escritorio no usa Docker.
- CI (GitHub Actions, `ubuntu-latest`) **[Propuesta]**, sin montar aunque el repo ya está en GitHub (hoy se ejecuta `verify.sh` a mano): lint, mypy, unit,
  contract, integración (testcontainers + Tectonic instalado), E2E con Playwright. Sin LLM real ni
  evals.
- Comandos previstos (aún no están en el Makefile, salvo `test-e2e`, que apunta a una carpeta vacía):
```bash
make test-e2e          # Playwright contra la UI en navegador con LLM falso
make eval-v2 RUNNER=generation_quality|model_comparison|vision_transcription|briefing_experiment [MODELS=...]
make eval-review RUN=evals/results/<carpeta>
make build-windows     # powershell -File scripts/build_windows.ps1 (desde Windows)
```

## A9. Checklist v2
- [x] `FakeAgentLLM` y dobles de `tests/fakes/`.
- [ ] Fixtures A2.1 tal como están en la tabla.
- [x] Casos A3 y A4 de las fases 2–5 en verde.
- [ ] Casos A3 y A4 de la importación (fase 6) y del token de sesión (fase 7).
- [ ] E2E A6 en verde.
- [ ] Dataset A5.1 (12 escenarios + 15 transcripciones revisadas por el tutor).
- [ ] Runners A5.2, revisión a ciegas A5.3, juez A5.4.
- [ ] `build_windows.ps1` + smoke test A7.
- [ ] Primer `model_comparison` y `vision_transcription` ejecutados → modelos sugeridos en `config.json`.
- [ ] `briefing_experiment` ejecutado y documentado.
