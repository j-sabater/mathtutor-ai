# specs/02-agent-architecture-and-workflows.md — Arquitectura Agéntica, Máquinas de Estado y Flujos

> **Single Source of Truth** para la orquestación del sistema agéntico.
> Gobierna: StateGraph LangGraph, nodos, transiciones, compensaciones, human-in-the-loop, prompt management.
> **Estado**: **aprobada por el arquitecto** (2026-12-18).
> **Versión**: 2.1.0 — Agente conversacional del copiloto (ver `specs/05-desktop-app-and-chat-ui.md`).
> El pipeline v1 foto → OCR → corrección se retiró en la 2.1.0 (decisión del arquitecto,
> 2026-12-18): el producto ya no recibe resoluciones de la alumna. Queda en el historial de git.

---

# Parte A — Agente conversacional (v2)

## A1. Principios
| Principio | Regla |
|---|---|
| **Una conversación = un hilo** | `Conversacion.id` es el `thread_id` del checkpointer (`AsyncSqliteSaver`). Los mensajes viven en el checkpoint. |
| **LLM decide, herramientas actúan** | El LLM elige herramientas; toda lectura/escritura del grafo, todo cálculo y toda compilación son herramientas deterministas y testeadas (P1, P2). |
| **Memoria solo por aprobación** | Ninguna herramienta escribe dominio/observaciones directamente: crean `Propuesta`s (RN-05, RN-09 de spec 01). |
| **Generación verificada** | Los documentos se producen en un subflujo determinista (A5) con SymPy como oráculo. |
| **Streaming** | Cada paso emite eventos tipados (spec 05 §14.2). |

## A2. Grafo LangGraph `ConversationGraph`
```mermaid
flowchart TD
    S[Mensaje del tutor] --> B[build_context: briefing base + propuestas pendientes de esta conversación]
    B --> R[reason: LLM con herramientas]
    R -- llamada a herramienta --> T[tools: ejecuta y devuelve resultado]
    T --> R
    R -- respuesta final --> E[END: turno terminado]
```
- `reason` usa `AgentLLM` (spec 03 §A1.4) con el prompt `conversation/system.j2` (P7), en español.
- Límite por turno: 8 llamadas a herramientas; al superarlo, el agente responde con lo que tiene.
- La generación (A5) es un **subgrafo** invocado como herramienta; devuelve un resumen y la referencia
  al `Documento` creado. La importación (A6) es un grafo aparte que lanza la UI.
- Aprobar/descartar/revertir propuestas **no pasa por el LLM**: son endpoints que llaman al servicio de
  dominio (spec 05 §14.1); después se emite `memory.updated`.

### A2.1 Estado
```python
class ConversationState(TypedDict):
    conversacion_id: str
    messages: Annotated[list[AnyMessage], add_messages]   # historial
    briefing: str | None                                  # construido en build_context
    propuestas_pendientes: list[str]                      # ids de esta conversación
    tool_calls_turno: int
    error: str | None                                     # mensaje legible si el turno falla
    error_code: str | None                                # código estable (UNAVAILABLE, RATE_LIMITED, ...)
    turn_id: str                                          # id del turno en curso (eventos del bus)
```

## A3. Herramientas del agente
| Herramienta | Tipo | Efecto |
|---|---|---|
| `estado_alumna()` | lectura | Resumen: dominio por concepto, bloque actual, pendientes, últimas observaciones. |
| `vecindario_concepto(codigo)` | lectura | Query spec 01 §4.7. |
| `historial_observaciones(codigo?, desde?)` | lectura | Observaciones aprobadas. |
| `buscar_concepto(texto)` | lectura | Resuelve "regla de la cadena" → `DER-03` (coincidencia por nombre/sinónimos). |
| `buscar_referencias(codigo, n)` | lectura | Ejercicios `evau_madrid`/`material_propio` del concepto (UC-15). **Pendiente (fase 6).** |
| `proponer_observacion(...)` | acción | Crea `Propuesta` tipo `observacion` (dirección, intensidad, conceptos, patrones, estimación inicial si falta dominio). |
| `proponer_estado_curricular(...)` | acción | Crea `Propuesta` tipo `estado_curricular`. |
| `proponer_patron(...)` | acción | Crea `Propuesta` tipo `patron` (patrón nuevo pedido por el tutor). |
| `buscar_patrones(texto?, concepto?)` | lectura | Catálogo de patrones, para reutilizar antes de crear. |
| `generar_documento(encargo)` | acción | Ejecuta A5. |
Contratos Pydantic de cada herramienta: spec 03 §A8.

## A4. Briefing
Plantilla `briefing/v1.j2` renderizada desde las lecturas A3 (spec 05 §11): ≤ 1 500 tokens, solo
memoria aprobada; las pendientes de la conversación se añaden en un bloque separado marcado
"pendiente de aprobación". Para el experimento (spec 04) existe la variante `briefing/flat_log.j2`
(observaciones en orden cronológico, mismo presupuesto), seleccionable por configuración.

## A5. Subflujo `DocumentGeneration`
```
plan (LLM: estructura JSON del documento, usando briefing + 1–3 referencias; una serie por bloques,
       una llamada por bloque: spec 03 §A3.1, R43)
 → por ejercicio: verify (SymPy: enunciado bien planteado, solución, pasos)
                  → anticopy (spec 03 §A9) → fallo: regenerar ese ejercicio (máx. 3 regeneraciones, `MAX_INTENTOS = 4`) / descartar
 → render (plantilla LaTeX) → compile (Tectonic; fallo: reintento con el log, máx. 2)
 → store (archivos en la carpeta de documentos + nodo Documento + relaciones)
```
- La frontera de verificación es la de spec 05 §9.5 (prosa marcada como no verificada; problemas con
  enunciado solo si se formulan como ecuaciones).
- Antes del plan se comprueba que la carpeta admite escritura (`NO_FOLDER`) y que los códigos de
  conceptos y patrones del encargo existen (`INVALID`, nombra los que faltan); ninguna de las dos
  comprobaciones llama al LLM.
- Compensación: si `store` falla tras escribir archivos, se borran los archivos escritos (saga local).

## A6. Subflujo `ReferenceImport` *(fase 6, sin implementar)*
Se inicia desde la UI, no es herramienta del agente. `extract` (texto con `pypdfium2` + cada página
renderizada al modelo de visión, salida estructurada por página fusionada en `ExtraccionPdf`, spec 03 §A10; sin OCR)
→ `split` (preguntas/apartados, separar solución oficial) → `tag` (área, conceptos, puntuación;
`fuera_de_alcance_v1` si no es Análisis) → `review` (**interrupt**: el tutor aprueba/edita en la UI)
→ `store`. Soporta los formatos EvAU 2017–2024 y PAU 2025+ (spec 05 §12.1).

## A7. Errores
- LLM caído o sin configurar → `turn.failed` con mensaje legible; el historial no se pierde.
- Herramienta con `Failure` → el resultado de la herramienta lo describe y el LLM lo explica al tutor.
- Ningún error deja el grafo a medias: las escrituras de dominio son transaccionales (spec 01 §4.8).

## A8. Checklist v2
- [x] `ConversationGraph` + checkpointer por conversación.
- [x] Herramientas A3 con contratos (spec 03 §A8) y tests unitarios con repositorios falsos (todas menos `buscar_referencias`, fase 6).
- [x] Briefing (dos variantes) con tests de tamaño y de "solo memoria aprobada".
- [x] Subflujo A5 (`DocumentGeneration`, fase 4) con tests de contrato; integración con Neo4j y Tectonic real (`tests/integration`).
- [ ] Subflujo A6 (`ReferenceImport`, fase 6).

## A9. Seed del currículo (CLI)
`mathtutor seed` (o `make seed`) carga en una única transacción e idempotente los conceptos de
Matemáticas II, sus prerrequisitos (`PREREQUISITE_OF`: prerrequisito → dependiente), los ejercicios
semilla y la alumna por defecto (`graph/seed.py`, `Neo4jCurriculumRepository`). Valida antes el DAG
de prerrequisitos (RV-01) y los pesos de `:TESTS` (RV-02).
