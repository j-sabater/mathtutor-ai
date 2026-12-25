# specs/05-desktop-app-and-chat-ui.md — App de Escritorio y UI Conversacional (Copiloto del Tutor)

> **Estado**: 1.0 — **aprobada por el arquitecto** (2026-12-18).
> **Fecha**: 2026-12-18
> **Alcance**: Interfaz de usuario (app de escritorio Windows), contratos HTTP/WS que la UI consume y
> la lista de cambios que este giro de producto exige en `specs/01`–`04`. **No** sustituye a esas specs:
> §15 enumera qué hay que cambiar en cada una antes de implementar.
>
> **Estado de la implementación**: §18. La app se usa hoy en el navegador; lo que describe la app de
> escritorio (§5.2, §6, §17) es la fase 7. Donde lo construido difiere del diseño, se anota en su sección.
>
> Convención: lo marcado **[Decisión del arquitecto]** lo ha decidido el usuario; lo marcado
> **[Propuesta]** es una decisión de diseño razonada que el arquitecto puede corregir.

---

## 1. Intención: de "alumna sube foto" a "copiloto del tutor"

Las specs 01–04 describen un sistema en el que **la alumna** sube fotos de sus ejercicios, se hace OCR y
se corrigen paso a paso. **No es el producto que se quiere.**

El usuario real es **el tutor** (una sola persona, que prepara a **una sola alumna** para la EvAU de
Matemáticas II en Madrid). El tutor conversa con la app en lenguaje natural:

- *"Mi alumna ha tenido problemas con la regla de la cadena…"* → la app propone registrar una
  observación en la memoria de la alumna.
- *"La alumna ha comenzado el bloque de integrales…"* → la app propone actualizar su estado.
- *"Crea una serie de 6 ejercicios de derivadas tal que…"*, *"crea unos apuntes de…"*,
  *"crea un ejemplo detallado paso a paso de…"* → la app genera **PDFs verificados** y los guarda en
  el archivo.

El tutor usa los PDFs **proyectados en pantalla durante la clase** o como referencia para copiarlos a
mano en su cuaderno. **[Decisión del arquitecto]**

### 1.1 El grafo como contexto del agente (objetivo de investigación)

El origen del proyecto es **comprobar si un grafo de conocimiento es un buen contexto para un agente
LLM**. El grafo (Neo4j) es la **memoria compartida** entre conversaciones:

- Currículo: `Concepto` y `:PREREQUISITE_OF` (prerrequisito → dependiente, decidido 2026-12-17).
- Estado de la alumna: `:MASTERY_LEVEL`, patrones de error, **observaciones aprobadas** del tutor.
- Producción: documentos generados, valoraciones del tutor, ejercicios de referencia (EvAU reales).

Para cada petición, el agente **no** recibe el grafo entero: recibe un **briefing** construido a partir
del subgrafo relevante (concepto, prerrequisitos y su dominio, observaciones y errores recientes,
material ya generado, valoraciones). El LLM **nunca** escribe Cypher: llama a herramientas fijas y
testeadas (P2).

**El valor del grafo se mide, no se supone** (§16.3): mismo encargo con *briefing del grafo* vs *log
plano de observaciones*, comparando calidad del material.

---

## 2. Usuario y casos de uso

Un único usuario (el tutor), sin login. Una única alumna (`alumna_principal`). Idioma: **español**
(UI, respuestas del tutor IA y PDFs). **[Propuesta]**

| ID | Caso de uso | Resultado |
|----|-------------|-----------|
| **UC-07** | Observación del tutor | Mensaje libre → **tarjeta de propuesta** (concepto, cambio de dominio, patrón de error) → el tutor aprueba/edita/descarta → solo si aprueba se escribe en el grafo. |
| **UC-08** | Cambio de estado curricular | "Ha empezado integrales" → propuesta (bloque actual, conceptos introducidos) → mismo ciclo de revisión. |
| **UC-09** | Generar serie de ejercicios | PDF *enunciados* + PDF *soluciones*, verificados con SymPy, adaptados al briefing. |
| **UC-10** | Generar apuntes | PDF de apuntes centrados en los errores/conceptos pedidos. |
| **UC-11** | Generar ejemplo resuelto paso a paso | PDF con un ejemplo detallado, cada paso verificado. |
| **UC-12** | Consultar estado de la alumna | Respuesta en el chat + **panel del grafo** (§10). |
| **UC-13** | Importar material de referencia | PDFs propios o exámenes EvAU → ejercicios extraídos → revisión → grafo (§12). |
| **UC-14** | Valorar material | 👍/👎 + motivo en cada documento; alimenta generaciones futuras. |
| **UC-15** | Consultar exámenes reales | "Dame los ejercicios de EvAU sobre la regla de la cadena" → originales etiquetados (año, convocatoria). |

UC-01..UC-06 (foto → OCR → corrección del intento) se **retiraron** en la versión 2.1.0 de las
specs 01–04 (2026-12-18): el código ya no está en el repositorio (queda en el historial de git). El OCR tampoco se usa para importar referencias (spec 03 §A10).

---

## 3. Objetivos, no-objetivos y anti-objetivos

### 3.1 Objetivos
1. Conversación natural con el tutor IA, en conversaciones separadas que comparten memoria (el grafo).
2. Ninguna observación modifica la memoria sin aprobación explícita del tutor. **[Decisión del arquitecto]**
3. Todo material generado es un **PDF** guardado en una **carpeta elegida por el usuario**. **[Decisión del arquitecto]**
4. Archivo navegable y **visor de PDF integrado**, con pantalla completa para proyectar en clase.
5. **Fórmulas LaTeX bien renderizadas** en todo lugar (chat, tarjetas, panel, PDFs).
6. Panel del grafo con el dominio por concepto, coloreado, con hover y navegación por arrastre. **[Decisión del arquitecto]**
7. App de **escritorio para Windows**, autocontenida (Neo4j incluido). **[Decisión del arquitecto]**

### 3.1.1 Alcance curricular **[Decisión del arquitecto]**
- El **modelo de datos y el diseño** cubren toda Matemáticas II (Análisis, Álgebra, Geometría,
  Probabilidad y Estadística).
- **v1 implementa solo Análisis (Cálculo)**: currículo semilla, generación y verificaciones SymPy.
- Al importar exámenes, los ejercicios de otros bloques se **guardan** con su bloque y marcados
  `fuera_de_alcance_v1`, sin generación ni verificación, para no tener que reimportar más adelante.

### 3.2 No-objetivos (esta versión)
- Varios alumnos, varios usuarios, login, sincronización en la nube, móvil.
- Que la alumna use la app.
- Subir fotos de intentos de la alumna para corregirlos (UC-01..06 retirados).
- macOS/Linux como plataforma de distribución (el desarrollo sigue en WSL).

### 3.3 Anti-objetivos (fracaso aunque "funcione")
Según el arquitecto: *si los ejercicios generados son incorrectos o demasiado genéricos, habría que
calibrar toda la app, se perdería el interés y se volvería a usar un LLM normal.* Por tanto:

| Anti-objetivo | Guardia obligatoria |
|---|---|
| **Matemática incorrecta** | Toda solución y todo paso verificado con SymPy; el enunciado también (el límite existe, la integral es resoluble con métodos de Bachillerato, hay respuesta). Lo que no verifica se regenera o se descarta **con aviso**; nunca llega sin verificar al PDF. |
| **Material genérico** | Cada encargo parte del briefing del grafo; los ejercicios atacan a propósito los errores registrados; la dificultad sigue el dominio. El PDF de soluciones abre con la línea "por qué" (§9.5). |
| **Copiar ejercicios reales** | Los ejercicios EvAU son **modelo** de estilo/patrón/dificultad, no plantilla. Comprobación anti-copia (§12.4). **[Decisión del arquitecto]** |
| **Calibración manual** | Calibración por uso: valoraciones en cada documento (UC-14), sin pantallas de ajustes de "estilo". |

---

## 4. Restricciones

- **Stack existente**: Python 3.11+, FastAPI, Pydantic v2, Neo4j 5.26, SymPy/latex2sympy2, LangGraph,
  capa LLM agnóstica (`AgentLLM`), prompts Jinja2 versionados (P7). Reglas de `AGENTS.md` intactas.
- **Windows 11** como destino. WebView2 (Edge) está incluido en Windows 11.
- **Desarrollo en WSL**; el **empaquetado se hace en Windows** (PyInstaller no compila de forma cruzada).
- **Sin conexión salvo el LLM**: todo lo demás (Neo4j, LaTeX, SymPy, KaTeX, PDF.js)
  funciona offline; las librerías JS se empaquetan, **sin CDN**. **[Propuesta]**
- **LLM sin coste** **[Decisión del arquitecto]**: principal la API gratuita de NVIDIA (build.nvidia.com),
  respaldo sin conexión LM Studio local; ambos con el mismo adaptador (spec 03 §A1). La API key de
  NVIDIA se guarda en el **Administrador de credenciales de Windows** vía `keyring`, nunca en texto plano.
  Con LM Studio la app funciona totalmente offline.

---

## 5. Enfoques considerados

### 5.1 Tecnología de interfaz
| Enfoque | Ventajas | Inconvenientes |
|---|---|---|
| **A. HTML del servidor (HTMX + Alpine.js) + KaTeX, PDF.js, Cytoscape.js** | Es el stack fijado en `AGENTS.md`; sin build de frontend; todo Python + algo de JS. | Las piezas ricas requieren JS a mano (aisladas tras librerías maduras). |
| B. SPA (React/Svelte) | Componentes listos; interacciones ricas más fáciles. | Segundo lenguaje y toolchain, pipeline de build, cambio de reglas; excesivo para 1 usuario. |
| **C. App de escritorio que envuelve A o B** | Diálogo nativo de carpetas; app instalada. | Más empaquetado. |

**Elegido: C envolviendo A.** **[Decisión del arquitecto: C]** **[Propuesta: A dentro de C]**

**Construido**: HTML del servidor (Jinja2) con JS propio sin build. No se usan HTMX, Alpine.js ni
Cytoscape.js; las únicas librerías de navegador son KaTeX y PDF.js, versionadas en `ui/static/vendor/`.

### 5.2 Envoltorio de escritorio
| Opción | Notas |
|---|---|
| **pywebview** (WebView2) | Todo Python; FastAPI en el mismo proceso; diálogo nativo de carpeta; se empaqueta con PyInstaller. |
| Tauri | Requiere Rust y un sidecar Python. |
| Electron | Requiere Node y empaqueta Chromium (~150 MB extra). |

**Elegido: pywebview.** **[Propuesta]**

### 5.3 Neo4j en escritorio
| Opción | Notas |
|---|---|
| **a. Neo4j Community + JRE incluidos**, gestionados por la app | Instalador ~400–500 MB; arranque de unos segundos; sin dependencias externas; el código de grafo no cambia. |
| b. Exigir Docker Desktop | Instalador pequeño; el usuario no usa Docker Desktop (su Docker vive en WSL). |
| c. BD de grafos embebida | Reescribir toda la capa de grafo ya testeada. |

**Elegido: a.** **[Decisión del arquitecto]** En desarrollo se sigue usando `docker compose` en WSL.

---

## 6. Arquitectura de la app de escritorio

```
MathTutor.exe (PyInstaller, un proceso Python)
 ├─ Supervisor (arranque/parada ordenados)
 │   ├─ Neo4j Community 5.26 (proceso hijo, JRE incluido, solo 127.0.0.1)
 │   ├─ Uvicorn + FastAPI (hilo, 127.0.0.1:<puerto libre>)
 │   └─ Ventana pywebview → http://127.0.0.1:<puerto>/
 ├─ Tectonic (binario incluido) para compilar LaTeX → PDF
 └─ Datos de la app en %LOCALAPPDATA%\MathTutor\
      ├─ neo4j\data, neo4j\logs
      ├─ checkpoints.sqlite   (estado de conversaciones/LangGraph)
      ├─ tex\                  (fuentes .tex de cada documento, para regenerar)
      ├─ config.json           (carpeta de documentos, proveedor LLM, preferencias)
      └─ logs\
 Documentos del usuario → carpeta elegida (§9.6)
```

### 6.1 Ciclo de vida **[Propuesta]**
1. Al abrir: pantalla de carga en la ventana → arrancar Neo4j (puerto libre, contraseña aleatoria
   generada en el primer arranque y guardada con `keyring`) → esperar `bolt` sano → migraciones/
   constraints → **seed curricular idempotente** (`seed_curriculum`) → arrancar FastAPI → cargar UI.
2. Objetivo de arranque en frío: **< 15 s** (mismo objetivo que `AGENTS.md` §8).
3. Al cerrar la ventana: cerrar conversaciones activas (checkpoint), parar FastAPI, parar Neo4j
   limpiamente (timeout 20 s, luego kill).
4. **Instancia única**: si ya hay una abierta, la segunda enfoca la existente y sale.
5. Si Neo4j no arranca: pantalla de error con el log y botón "Reintentar"; nunca un fallo silencioso.

### 6.2 Seguridad local **[Propuesta]**
- FastAPI y Neo4j escuchan solo en `127.0.0.1`. La API exige un token aleatorio por sesión que la
  ventana pywebview inyecta (evita que otras webs locales llamen a la API).
- **Sin CORS y con comprobación de `Origin` [R31, hecho en la fase 4]**: la interfaz se sirve desde el
  mismo origen que la API, así que no hay `CORSMiddleware` (ni comodín ni credenciales). El
  middleware `api/origin_guard.py` rechaza con 403 (`FORBIDDEN_ORIGIN`) toda petición HTTP que no sea
  `GET`/`HEAD`/`OPTIONS` y todo WebSocket cuyo `Origin` exista y no sea el de la propia petición
  (esquema + `Host`, con el puerto por defecto normalizado); `Origin: null` también se rechaza. Las
  peticiones sin `Origin` (CLI, scripts, tests) pasan. El token de sesión de arriba sigue pendiente
  (fase 7).
- **Host de loopback [R33]**: como el "origen propio" sale de `Host`, un ataque de DNS rebinding
  (`evil.example` resuelto a `127.0.0.1`) haría coincidir `Origin` y `Host`. Por eso el mismo
  middleware exige antes, en **toda** petición HTTP (también `GET`) y en todo WebSocket, que el nombre
  de `Host` sea `localhost`, `127.0.0.1` o `::1` (cualquier puerto) o esté en `ALLOWED_HOSTS` (comas,
  vacío por defecto); si no, 400 `INVALID_HOST` (WebSocket: cierre 1008). Los tests añaden
  `testserver` desde la factoría de la app de test, nunca por defecto.
- `APP_HOST` sigue en `0.0.0.0` (R34: el navegador de Windows llega a la API de WSL por ahí); con R33
  un cliente de la red local se rechaza salvo que esté en `ALLOWED_HOSTS`. Revisar en la fase 7.
- Sin telemetría.

---

## 7. Diseño visual

### 7.1 Paleta: rojo para marca, nunca para datos **[Decisión del arquitecto]**
- **Rojo**: marca, botones primarios, enlaces, foco, acentos. Nunca codifica datos ni "error de la alumna".
- **Escala de dominio (datos)**: **gris** (sin datos) → **ámbar** (bajo/medio) → **teal** (dominado).
- **Errores de la app** (fallo de compilación, de red): un tono distinto del rojo de marca + icono +
  texto, para que no se confunda con marca. **[Propuesta]**

Tokens iniciales **[Propuesta; ajustar en implementación respetando contraste WCAG AA]**:

| Token | Valor | Uso |
|---|---|---|
| `--brand-700` | `#9F1239` | Cabecera, botón primario (hover) |
| `--brand-600` | `#BE123C` | Botón primario, enlaces |
| `--brand-100` | `#FFE4E6` | Fondos de acento, selección |
| `--ink-900` | `#1F1A1C` | Texto |
| `--surface` | `#FFFFFF` / `#FAF7F7` | Fondos |
| `--mastery-none` | `#9CA3AF` | Sin datos |
| `--mastery-low` | `#F59E0B` | Dominio 0.0 |
| `--mastery-high` | `#0D9488` | Dominio 1.0 |
| `--app-error` | `#7C3AED` + icono | Errores de la app |

El color de un nodo con dominio `m ∈ [0,1]` se interpola en espacio OKLCH entre `--mastery-low` y
`--mastery-high`; sin registro → `--mastery-none`. El hover siempre muestra el número exacto.

### 7.2 Tipografía y LaTeX
- Texto: fuente del sistema (Segoe UI en Windows).
- Fórmulas: **KaTeX** (fuentes incluidas en el paquete).

### 7.3 Tema
Solo tema claro en v1 (proyección en clase). Tema oscuro: no-objetivo. **[Propuesta]**

---

## 8. Pantallas y layout

### 8.1 Layout principal
```
┌ MathTutor ───────────────────────────────────────────────────────────────── ⚙ ┐
│ [Conversaciones | Archivo] │ Chat                         │ Visor PDF          │
│ + Nueva conversación       │ ┌ Estado: última sesión 15/12 · 1 propuesta  ┐   │
│ ● Integrales: inicio 18/12 │ │ pendiente · DER-03 en 0.45                 │   │
│ ○ Repaso cadena     15/12  │ └────────────────────────────────────────────┘   │
│ ○ Límites laterales 12/12  │ Tú: crea 5 ejercicios de la regla de la cadena…   │
│                            │ Tutor: … ✓ verificado con SymPy                   │
│                            │ [📄 Cadena · enunciados] [📄 Cadena · soluciones] │
│                            │ ┌──────────────────────────────────────┐ [Enviar]│
│                            │ │ Escribe…                              │         │
│                            │ └──────────────────────────────────────┘   [ ⬡ ] │
└────────────────────────────┴──────────────────────────────┴───────────────────┘
```
- Tres columnas redimensionables. El visor se colapsa cuando no hay documento abierto.
- Botón **⬡** (icono de grafo) fijo abajo a la derecha → panel del grafo (§10). **[Decisión del arquitecto]**
- ⚙ → Ajustes (§8.4).
- Ancho mínimo de ventana: 1100 px **[Propuesta]**.

### 8.2 Conversaciones
- Conversaciones separadas que comparten la memoria del grafo. **[Decisión del arquitecto]**
- Título automático a partir del primer mensaje; renombrable; se pueden archivar (no borrar en v1).
- Al abrir una conversación nueva, el tutor IA muestra una **línea de estado** desde el grafo
  (última sesión, propuestas pendientes, conceptos débiles). **[Propuesta]**
- Historial completo persistido; reabrir una conversación restaura mensajes y tarjetas, **incluidas
  las de documento** (R27): la UI pide `GET /api/v2/documents?conversation_id=` y redibuja cada
  tarjeta en su sitio con los datos de la lista (la línea "por qué" no se guarda en el grafo, así
  que una tarjeta restaurada no la muestra).

### 8.3 Archivo
- Pestaña **Archivo** en la columna izquierda: árbol por tipo (`Ejercicios`, `Apuntes`, `Ejemplos`,
  `Referencias`) y fecha; búsqueda por título y concepto.
- Una serie de ejercicios aparece como **un elemento con dos PDFs** (enunciados / soluciones).
- Clic → abre en el visor. Acciones: abrir en el explorador de Windows, valorar, ver conversación de
  origen, regenerar (crea una versión nueva con el mismo encargo, bloques incluidos; no sobrescribe).
- Si un archivo se movió/borró fuera de la app: el elemento se marca "no encontrado" con opción
  "Volver a buscar" o "Quitar del archivo". **[Propuesta]**
  **Estado actual (deuda)**: "Quitar del archivo" solo oculta el documento en la interfaz
  (`localStorage` del navegador); el nodo `Documento` y los PDFs siguen en el grafo y en disco. Quitarlo
  de verdad (nodo + archivos) exige una decisión sobre borrado que queda para más adelante.

### 8.4 Ajustes
- **Carpeta de documentos** (diálogo nativo de Windows). **[Decisión del arquitecto]**
- Proveedor LLM (NVIDIA / LM Studio), API key de NVIDIA (guardada con `keyring`), y **modelo de
  conversación y modelo de visión, elegibles y cambiables en cualquier momento** desde la lista del
  proveedor **[Decisión del arquitecto]**.
- Botón "Probar" por modelo: comprueba conexión y capacidades (herramientas, JSON, visión) y muestra
  qué funciones quedan disponibles con ese modelo (spec 03 §A1.2).
- Información: versión, ruta de datos, abrir logs.
- **Persistencia (implementado 2026-12-19)** **[Decisión del arquitecto]**: los valores no secretos van
  a `config.json` en la carpeta de datos; la API key, a `keyring`. Prioridad: `.env` < `config.json` <
  secreto guardado. Guardar aplica los cambios en caliente (el siguiente turno usa el modelo nuevo).
  **Excepción de desarrollo:** si `keyring` no tiene un backend real (WSL, Linux sin Secret Service),
  la key se guarda en `secrets.json` con permisos 600 dentro de la carpeta de datos; nunca en el repo.
  En la app de Windows se usa siempre el Administrador de credenciales.

### 8.5 Primer arranque
1. Bienvenida → **elegir carpeta de documentos** (obligatorio; no se genera nada sin carpeta).
2. Configurar proveedor LLM: API key de NVIDIA y/o dirección de LM Studio, y elegir modelos (se puede
   omitir: la app funciona en modo limitado sin generación).
3. Seed curricular automático (silencioso, idempotente).

---

## 9. Chat y documentos

### 9.1 Mensajes
- Entrada: texto libre con LaTeX opcional (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`). Enter envía,
  Shift+Enter nueva línea.
- Respuestas del tutor IA en **streaming** por WebSocket (§14.2), en Markdown + LaTeX.
- Render: Markdown → HTML **seguro en el servidor** (`markdown-it-py` con el HTML crudo desactivado), después KaTeX auto-render en cliente
  con `throwOnError: false`. Una fórmula que KaTeX no puede renderizar se muestra como código fuente
  resaltado, nunca rompe el mensaje. **[Propuesta]**
- Indicadores de actividad de herramientas: "Consultando memoria…", "Generando 6 ejercicios…",
  "Verificando con SymPy (3/6)…", "Compilando PDF…".

### 9.2 Tarjeta de propuesta (UC-07, UC-08) **[Decisión del arquitecto: revisar primero]**
```
┌ Propuesta de actualización ───────────────────────┐
│ Regla de la cadena (DER-03)   dominio 0.62 → 0.45 │
│ Patrón: ERR-CHAIN-RULE (olvida derivar la interna)│
│ Origen: "ha tenido problemas con la cadena…"      │
│ [Aprobar]  [Editar]  [Descartar]                  │
└───────────────────────────────────────────────────┘
```
Estados: `pendiente` → `aprobada` | `editada+aprobada` | `descartada`. **[Propuesta]**

**Origen del cambio de dominio** **[Decisión del arquitecto]**:
- El tutor IA clasifica cada observación por **dirección** (dificultad / progreso) y **intensidad**
  (leve / moderada / fuerte). Pasos: dificultad −0.05 / −0.15 / −0.25; progreso +0.05 / +0.15 / +0.25;
  el resultado se acota a [0, 1] (RV-03).
- **Concepto sin datos**: la propuesta incluye una **estimación inicial** del dominio propuesta por el
  tutor IA (a partir de la observación y del dominio de sus prerrequisitos), que el tutor confirma; el
  paso de la observación se aplica sobre esa estimación.
- **Editar** permite escribir el valor exacto final (sustituye al paso).
- La EWMA basada en intentos (spec 01) se retiró con UC-01..06.
- **Aprobar** escribe en el grafo (observación + cambios de dominio + patrones), de forma atómica.
- **Editar**: cambiar concepto(s), patrón(es) y magnitud del cambio antes de aprobar.
- **Descartar**: el grafo no cambia; el mensaje queda en la conversación.
- Las pendientes sirven de contexto **solo dentro de su conversación**; el material generado usa
  únicamente memoria **aprobada**.
- Las pendientes se listan en la línea de estado de cualquier conversación y en el panel del grafo.
- Una propuesta aprobada se puede **revertir** desde su tarjeta (registro inverso, no borrado). **[Propuesta]**

### 9.3 Tarjeta de documento
```
┌ 📄 Regla de la cadena · 6 ejercicios ─────────────────────────────┐
│ Enunciados (2 págs) · Soluciones (5 págs)   ✓ 6/6 verificados     │
│ Enfocado en ERR-CHAIN-RULE · nivel 0.45 · estilo EvAU 2022-ord ej.3│
│ [Abrir enunciados] [Abrir soluciones] [Mostrar en carpeta]         │
│ ¿Útil?  👍  👎 ▾ (muy fácil · muy difícil · no es su problema ·     │
│                  error · poco estilo EvAU · otro…)                 │
└────────────────────────────────────────────────────────────────────┘
```

### 9.4 Tipos de documento **[Propuesta]**
| Tipo | PDFs | Contenido |
|---|---|---|
| Serie de ejercicios | `enunciados` + `soluciones` | 5 por defecto (1 fácil, 1 medio, 3 difíciles), de fácil a difícil; soluciones con todos los pasos verificados (spec 03 §A3.1). |
| Apuntes | 1 | Idea clave, procedimiento, errores típicos de la alumna con ejemplo y corrección, 2 ejemplos resueltos, ≥ 3 ejercicios de práctica con soluciones al final (spec 03 §A3.1). |
| Ejemplo resuelto | 1 | Un ejercicio con desarrollo paso a paso, cada paso verificado. |

Plantillas LaTeX en `src/mathtutor/documents/templates/` (Jinja2 con delimitadores compatibles con
LaTeX), versionadas como los prompts (P7). Formato **siempre A4 vertical** **[Decisión del arquitecto]**; notación española como en los exámenes EvAU (spec 03 §A2).

### 9.5 Pipeline de generación (verificado)
```
encargo → briefing del grafo (+ referencias EvAU del mismo concepto + valoraciones previas)
  → LLM genera estructura JSON (ejercicios: enunciado LaTeX, solución, pasos)
  → por ejercicio: SymPy verifica enunciado bien planteado + solución + cada paso
  → anti-copia contra referencias (§12.4)
  → fallos: regenerar ese ejercicio (máx. 3); si sigue fallando, se descarta y se avisa
  → render LaTeX desde plantilla → Tectonic → PDF(s)
  → si no compila: reintento con el error del compilador (máx. 2); si no, error visible
  → guardar PDF(s) + .tex + nodo Documento en el grafo → tarjeta en el chat
```
- El LLM **nunca** calcula (P1): propone; SymPy decide.
- **Frontera de la verificación** **[Decisión del arquitecto]**:
  - Todo lo matemáticamente comprobable (resultados, pasos, límites, derivadas, integrales,
    ecuaciones, extremos) se verifica y se marca ✓.
  - **Prosa explicativa** (teoría de apuntes, comentarios de un ejemplo) se permite, pero el PDF de
    soluciones/apuntes la marca como *texto explicativo no verificado*.
  - **Problemas con enunciado** (p. ej. optimización): solo se generan si el planteamiento se expresa
    como ecuaciones/funciones que SymPy resuelve; los números quedan verificados, el modelado del
    texto no. Si no se puede expresar así, el ejercicio se descarta.
  - La comprobación "resoluble con métodos de Bachillerato" se reduce a reglas verificables (p. ej.
    integral elemental sin funciones especiales en el resultado; límite resoluble con reglas estándar).
- La cabecera del PDF de soluciones incluye la línea **"por qué"**: patrones/observaciones/nivel en
  que se basa y modelos EvAU usados como referencia de estilo.
- El PDF de enunciados no incluye soluciones ni la línea "por qué" (se proyecta ante la alumna).

### 9.6 Carpeta de documentos **[Decisión del arquitecto: el usuario elige la ruta]**
Estructura **[Propuesta]**:
```
<carpeta elegida>\
  Ejercicios\2026-12-18 Regla de la cadena - enunciados.pdf
  Ejercicios\2026-12-18 Regla de la cadena - soluciones.pdf
  Apuntes\2026-12-18 Integración por partes.pdf
  Ejemplos\2026-12-18 Límite con L'Hôpital.pdf
```
- Nombres saneados para Windows; colisiones → sufijo ` (2)`.
- El grafo guarda la ruta **relativa** a la carpeta y un hash SHA-256.
- Cambiar de carpeta en Ajustes: preguntar "Mover los documentos existentes" o "Dejarlos donde
  están" (en ese caso el archivo los sigue mostrando con su ruta absoluta anterior).

### 9.7 Visor PDF
- **PDF.js** incluido; zoom, página siguiente/anterior, buscar texto.
- **Pantalla completa** (F11 / botón ⛶) pensada para proyectar: fondo oscuro, página ajustada a alto,
  flechas/clic para avanzar. **[Propuesta]**

---

## 10. Panel del grafo de conocimiento **[Decisión del arquitecto salvo lo marcado]**

```
┌ Grafo de conocimiento ─────────────────────────── ⤢  ✕ ┐
│   (LIM-01)──▶(LIM-02)                                  │
│       │              ┌──────────────────────┐          │
│       ▼              │ DER-03 Regla cadena  │          │
│   (DER-01)──▶(DER-02)──▶(DER-03) 0.45 · 6 obs.        │
│                      │ última: 15/12        │          │
│                      └──────────────────────┘          │
│ arrastrar: mover · rueda: zoom · ⌂ recentrar           │
└────────────────────────────────────────────────────────┘
```
- Se abre con el botón ⬡ abajo a la derecha; panel flotante sobre el chat, ampliable a ventana completa (⤢).
- Nodos = conceptos; aristas = `:PREREQUISITE_OF` (prerrequisito → dependiente); agrupación por bloque. **[Propuesta]**
- Color = dominio (§7.1). **Hover** = nombre, dominio exacto (2 decimales), nº de observaciones, fecha de la última.
- **Navegación por arrastre** (pan), rueda (zoom), ⌂ recentrar. Se abre ajustado a la ventana. Implementación: SVG propio (`ui/static/js/graph.js`) con layout por capas.
- **Clic** en un nodo: lista de observaciones y documentos de ese concepto; y cuántas veces ha salido en exámenes EvAU importados. **[Propuesta]**
- Solo lectura: el dominio cambia únicamente aprobando propuestas. **[Propuesta]**
- Propuestas pendientes: contorno discontinuo en los nodos afectados. **[Propuesta]**
- Se actualiza en vivo al aprobar una propuesta (evento WS `memory.updated`).

---

## 11. Memoria compartida y briefing **[Propuesta]**

- Fuente: solo datos **aprobados** (y, dentro de una conversación, sus propias pendientes marcadas como tales).
- El briefing es texto estructurado y corto (objetivo ≤ 1 500 tokens, medidos con `tiktoken` `o200k_base` como contador de referencia independiente del modelo) generado por una plantilla Jinja2
  a partir de herramientas de lectura del grafo:
  - concepto(s) objetivo, nivel y bloque; prerrequisitos y su dominio (marcando los < 0.7);
  - observaciones recientes (fecha, texto resumido) y patrones de error con frecuencia;
  - documentos ya generados sobre esos conceptos y su valoración;
  - modelos EvAU disponibles sobre esos conceptos.
- El agente puede ampliar contexto llamando a herramientas (vecindario de un concepto, historial),
  nunca con Cypher libre.

---

## 12. Material de referencia (UC-13, UC-15)

### 12.1 Fuentes
- PDFs propios del tutor (hojas, apuntes).
- Exámenes oficiales EvAU/PAU Matemáticas II de Madrid (común a las universidades públicas
  madrileñas). Ya recopilados en `reference/evau-madrid/`, con `index.md` (PR #7).

Datos de la recopilación (2026-12-18):
- 45 PDFs oficiales 2017 → modelo 2027 (ordinaria, extraordinaria, coincidencias, modelos); huecos en
  `index.md`. 2010–2016 solo existe en webs de terceros: no incluido.
- **Cada PDF contiene examen + soluciones/criterios oficiales en el mismo archivo.**
- Nombres `AAAA-{modelo|ordinaria|extraordinaria}[-coincidencias].pdf` (AAAA = año del examen).
- Dos formatos: EvAU LOMCE 2017–2024 (opciones A/B hasta 2020, luego elegir entre preguntas) y PAU
  LOMLOE 2025+ (estructura distinta). El extractor debe soportar ambos.
- Son PDFs vectoriales: el texto se extrae, pero las fórmulas y algunos acentos salen corruptos →
  las fórmulas se **re-transcriben a LaTeX** con un modelo con visión sobre la página renderizada,
  y la transcripción pasa por la revisión del tutor.
- Los PDFs están versionados en git, en `master`.

### 12.2 Importación **[Propuesta]** *(fase 6, sin implementar)*
1. **Archivo → Importar referencia** → elegir PDF(s) + metadatos (tipo: examen EvAU / material propio;
   año, convocatoria si aplica — prellenados desde el nombre de archivo si sigue la convención del índice).
2. Extracción **[Decisión del arquitecto]**: se extrae el texto del PDF y cada página renderizada se
   envía, junto con su texto, al modelo de visión elegido, que devuelve los ejercicios en LaTeX con
   notación española (spec 03 §A10). Sin modelo de visión: solo texto y todas las fórmulas a revisión.
3. Etiquetado automático de cada ejercicio: bloque, conceptos (`TESTS`), apartado, puntuación y
   solución oficial (separada del enunciado, aunque vengan en el mismo PDF). Los de bloques fuera de
   Análisis se marcan `fuera_de_alcance_v1` (§3.1.1).
4. **Revisión** en una vista tabla (como las propuestas): el tutor corrige/aprueba antes de entrar al grafo.
5. Se guardan como `Ejercicio` con `fuente="evau_madrid" | "material_propio"`, año, convocatoria, ref. al PDF original.

### 12.3 Uso
- **Modelo de estilo y dificultad**, nunca plantilla: el generador recibe 1–3 ejercicios de referencia
  del mismo concepto y debe producir ejercicios **nuevos** con el mismo tipo, patrón de resolución
  (pasos/técnicas) y dificultad, pero con otras funciones, números y contexto. **[Decisión del arquitecto]**
- Los originales solo se muestran cuando se piden explícitamente (UC-15), etiquetados con año y convocatoria.
- Frecuencia por concepto en exámenes → señal de prioridad en el briefing y en el panel.

### 12.4 Anti-copia **[Propuesta]**
Un ejercicio generado se rechaza y regenera si, respecto a cualquiera de sus referencias:
- la expresión principal es simbólicamente equivalente (SymPy), o
- difiere solo en constantes numéricas (comparación de la estructura del árbol de expresión con
  constantes sustituidas por comodines), o
- la prosa del enunciado, sin las fórmulas, tiene similitud normalizada > 0.8 (solo si tiene al menos 8
  palabras; R9, spec 03 §A9).

---

## 13. Errores y estados vacíos **[Propuesta]**
| Situación | Comportamiento |
|---|---|
| Sin LLM configurado | Chat deshabilitado con aviso y botón a Ajustes; archivo, visor y panel funcionan. |
| LLM falla / sin red | Mensaje de error en el chat con "Reintentar"; la conversación no se pierde. |
| SymPy no verifica | El ejercicio se regenera; si no, se descarta y la tarjeta lo dice: una línea corta por descarte para el tutor ("Ejercicio 3/5: SymPy no confirmó la solución") y el detalle de SymPy plegado en "Ver el detalle de SymPy", como texto (R28b). |
| LaTeX no compila | Reintento; si no, tarjeta de error con el log y el `.tex` accesible. |
| Carpeta de documentos no accesible | Bloquea generar; pide elegir otra carpeta. |
| Neo4j no arranca | Pantalla de error con log y "Reintentar" (§6.1). |

---

## 14. Contratos que consume la UI

> Esquemas Pydantic en `src/mathtutor/api/schemas/v2/` (`frozen`, `extra="forbid"`). La página
> se sirve desde `src/mathtutor/ui/` y su JS llama a estos endpoints; el único HTML que pide aparte es
> `POST /ui/render` (Markdown → HTML seguro).

### 14.1 HTTP
| Método y ruta | Propósito |
|---|---|
| `GET /api/v2/conversations` · `POST` · `PATCH /{id}` (título, archivar) | Lista/crea/edita conversaciones |
| `GET /api/v2/conversations/{id}/messages` | Historial (mensajes + tarjetas) |
| `POST /api/v2/conversations/{id}/messages` | Envía mensaje del tutor → devuelve `turn_id`; la respuesta llega por WS |
| `GET /api/v2/proposals?status=pending` | Propuestas pendientes (todas las conversaciones) |
| `POST /api/v2/proposals/{id}/approve` (cuerpo opcional con ediciones) · `/discard` · `/revert` | Ciclo de vida de propuestas |
| `GET /api/v2/documents` (filtros `q`, `tipo`, `conversation_id`; cada elemento lleva `verificacion`) · `GET /{id}` · `GET /{id}/files/{variant}` (stream del PDF) | Archivo y visor |
| `POST /api/v2/documents/{id}/rating` | Valoración 👍/👎 + motivo |
| `POST /api/v2/documents/{id}/regenerate` | Nueva versión |
| `POST /api/v2/documents/{id}/reveal` | Abrir en el explorador de Windows |
| `GET /api/v2/student/status` | Línea de estado |
| `GET /api/v2/graph` | Nodos (concepto, bloque, dominio, nº obs., última obs., pendiente) y aristas |
| `GET /api/v2/graph/concepts/{codigo}` | Detalle de un concepto (observaciones, documentos, frecuencia EvAU) |
| `POST /api/v2/references/import` · `GET /api/v2/references/imports/{id}` · `POST …/approve` | Importación y revisión **(fase 6, sin implementar)** |
| `GET/PUT /api/v2/settings` · `POST /api/v2/settings/choose-folder` (abre diálogo nativo; **fase 7**, hoy la ruta se escribe en Ajustes) · `POST /api/v2/settings/llm/models` (catálogo del proveedor) · `POST /api/v2/settings/llm/test?role=chat\|vision` | Ajustes |

### 14.2 WebSocket `GET /ws/v2/conversations/{id}`
Eventos tipados (`WsEvent`, spec 03 §A11):
`turn.started`, `message.delta` (texto en streaming), `tool.started` / `tool.progress` / `tool.finished`
(con etiqueta legible), `proposal.created`, `document.created`, `turn.finished`, `turn.failed`,
`memory.updated` (para refrescar panel y línea de estado) y `llm.unavailable` (aviso de respaldo).

---

## 15. Cambios requeridos en specs 01–04 (antes de implementar)

> **Hecho** (2026-12-18): las specs 01–04 ya incorporan estos cambios y mandan sobre este resumen, que
> se conserva como historia.

### 15.1 Spec 01 — Dominio y grafo
- Reescribir §1 (casos de uso): UC-07..UC-15; UC-01..06 marcados **congelados**.
- Nuevos nodos: `Conversacion`, `Mensaje` (o solo referencia al checkpoint), `Observacion`,
  `Propuesta` (estado, cambios propuestos, ediciones), `Documento` (tipo, título, rutas relativas,
  hash, versión, plantilla), `Valoracion`, `Importacion`.
- `Ejercicio` amplía `fuente` con `evau_madrid`, `material_propio`, `generado`; añade año/convocatoria.
- Relaciones nuevas, p. ej.: `(Conversacion)-[:PRODUJO]->(Observacion)`, `(Observacion)-[:SOBRE]->(Concepto)`,
  `(Observacion)-[:EVIDENCIA_DE]->(PatronDeError)`, `(Documento)-[:TRABAJA]->(Concepto)`,
  `(Documento)-[:ABORDA]->(PatronDeError)`, `(Documento)-[:INSPIRADO_EN]->(Ejercicio)`,
  `(Valoracion)-[:DE]->(Documento)`.
- Regla: el dominio solo cambia por propuestas aprobadas; registro de cada cambio (auditoría/reversión).
- Documentar la dirección de `:PREREQUISITE_OF` (hecho 2026-12-17).

### 15.2 Spec 02 — Arquitectura del agente
- Sustituir el pipeline fijo `ingest → review_ocr → correct → …` por un **agente conversacional con
  herramientas** (LangGraph: nodo de razonamiento LLM + nodo de herramientas + interrupciones para
  revisión), con checkpointer por conversación.
- Herramientas de lectura (briefing, vecindario de concepto, historial, referencias) y de acción
  (crear propuesta, generar documento, buscar exámenes EvAU).
- Subflujo de generación verificada (§9.5) y de importación (§12.2).
- El pipeline de corrección de intentos queda congelado, no eliminado. *(Superado el 2026-12-18:
  se retiró en la 2.1.0.)*

### 15.3 Spec 03 — Herramientas y contratos
- Contratos de las herramientas del agente (entrada/salida Pydantic).
- Contrato del generador de documentos (estructura JSON intermedia de ejercicios/apuntes/ejemplos),
  plantillas LaTeX y compilador (`LatexCompilerProtocol` con implementación Tectonic).
- Comprobaciones SymPy nuevas: enunciado bien planteado; anti-copia (§12.4).
- Esquemas API v2 (§14).

### 15.4 Spec 04 — Tests, evals e infra
- E2E con Playwright contra la UI servida por FastAPI en navegador (mismo HTML que dentro de pywebview).
- Tests de empaquetado (arranque, parada, instancia única) en Windows.
- Evals nuevas (§16.3).
- Infra: build de Windows (PyInstaller + Neo4j + JRE + Tectonic + instalador).

---

## 16. Pruebas y evaluación

### 16.1 Tests **[Propuesta]**
- Unit: saneado de nombres/rutas, interpolación de color de dominio, ciclo de vida de propuestas,
  anti-copia, render de plantillas LaTeX.
- Contract: endpoints v2 y eventos WS.
- Integración: aprobar propuesta → grafo; generar documento → PDF + nodo; importar referencia → nodos.
- E2E (Playwright): primer arranque, conversación con propuesta aprobada, generación y apertura de
  PDF en el visor, panel del grafo (hover muestra valor exacto; arrastre mueve la vista).
- Render LaTeX: un corpus de fórmulas EvAU debe renderizar con KaTeX sin errores.

### 16.2 Métricas objetivo
- Tasa de alucinación matemática en material entregado: **0 %** (SymPy como oráculo).
- Material generado que compila a PDF a la primera o tras reintento: ≥ 99 %.
- Tiempo de una serie de 5 ejercicios: objetivo < 90 s (orientativo; depende del LLM gratuito). Umbrales completos en spec 04 §A5.5.

### 16.3 Experimento: ¿aporta el grafo? **[Propuesta]**
- Conjunto fijo de escenarios (estado de la alumna + encargo).
- Dos condiciones: **briefing del grafo** vs **log plano** (observaciones en orden cronológico, mismo
  presupuesto de tokens).
- Métricas: % de ejercicios que atacan los patrones registrados; adecuación de dificultad al dominio;
  repetición de material ya dado; evaluación a ciegas del tutor (preferencia A/B) + juez LLM con rúbrica.
- Resultado documentado en `evals/` como respuesta a la pregunta de investigación del proyecto.

### 16.4 Comparación de modelos **[Decisión del arquitecto]**
- Los mismos escenarios y encargos de §16.3 se ejecutan con varios modelos candidatos (NVIDIA y
  LM Studio) para elegir con evidencia el modelo de conversación y el de visión.
- Métricas: % de ejercicios que pasan la verificación SymPy a la primera, reintentos, latencia,
  peticiones por documento, cumplimiento de las reglas de contenido (spec 03 §A3.1), calidad juzgada
  a ciegas por el tutor; para visión, exactitud de la transcripción en exámenes con solución conocida.
- El ganador queda como modelo sugerido en `config.json`; el tutor puede cambiarlo en Ajustes.

---

## 17. Empaquetado y distribución **[Propuesta]**
- PyInstaller (modo carpeta) + instalador (p. ej. Inno Setup) que instala en `%LOCALAPPDATA%\Programs\MathTutor`.
- Incluye: Neo4j Community 5.26, JRE Temurin 17/21, Tectonic (con caché de paquetes LaTeX
  precargada para funcionar offline), assets JS/CSS/fuentes (KaTeX, PDF.js).
- Comprobar WebView2 en el arranque; si falta, mensaje con enlace al instalador de Microsoft.
- Tamaño estimado: 400–550 MB.
- Actualizaciones: manuales (nuevo instalador) en v1; los datos en `%LOCALAPPDATA%\MathTutor` se conservan.
- Licencias: Neo4j Community (GPLv3) y demás componentes compatibles con uso personal; listar en "Acerca de".

---

## 18. Fases de entrega **[Propuesta]**

Estado a 2026-12-23 (detalle en `MEMORY.md`; la fase 4 está en el PR #8, sin fusionar):

1. ✅ **Specs**: aplicar §15 a specs 01–04 y aprobar.
2. ✅ **Núcleo conversacional** (sin UI rica): agente con herramientas, propuestas, briefing — probado por API/CLI.
3. ✅ **UI web** en navegador (dev): chat con KaTeX y streaming, tarjetas de propuesta, ajustes
   (editables, adelantado de la fase 7: `config.json` + `keyring`).
4. ✅ **Documentos**: ocho tipos de ejercicio (con área y volumen, R36), plantillas, Tectonic, verificación, archivo y visor (PDF.js 6.5.438 versionado en `ui/static/vendor/pdfjs`).
5. ✅ **Panel del grafo** (SVG propio en lugar de Cytoscape).
6. ⏳ **Material de referencia**: importación y uso como modelo (la anti-copia ya está hecha y hoy
   compara con el banco del seed).
7. ⏳ **Escritorio**: pywebview, supervisor de Neo4j, empaquetado e instalador (pendiente también el
   token de sesión §6.2 y el diálogo nativo de carpeta).
8. ⏳ **Experimento** grafo vs log plano.

---

## 19. Decisiones de proceso y alcance técnico **[Propuesta]**
- **Quién cambia las specs 01–04**: el agente de código redacta los cambios de §15 y el arquitecto los
  aprueba (AGENTS.md §10). Las **[Propuesta]** de esta spec se consideran aceptadas cuando el
  arquitecto aprueba el documento.
- **Código v1 (UC-01..06, API v1)**: retirado del repositorio el 2026-12-18 (decisión del
  arquitecto). Se conservan las piezas que la v2 reutiliza: `SymPyTool`, el seed del currículo, las
  entidades `Concepto`/`Ejercicio`/`User` y las migraciones.
- **Build de Windows**: en v1, un script de build manual (`scripts/build_windows.ps1`) ejecutado en la
  máquina del arquitecto; CI en `windows-latest` es una mejora posterior.
- **Proveedor LLM**: v1 sin coste: NVIDIA API (principal) + LM Studio (respaldo offline) con un único
  adaptador compatible OpenAI **[Decisión del arquitecto]**; el protocolo queda agnóstico para añadir
  otros (p. ej. Anthropic) después.

## 20. Dejado al constructor
- Estructura del HTML y del JS, CSS concreto (respetando tokens §7).
- Algoritmo de layout del grafo y parámetros de zoom.
- Formato exacto de las plantillas LaTeX (respetando §9.4).
