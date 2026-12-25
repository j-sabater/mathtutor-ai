# specs/01-domain-and-graph-schema.md — Ontología, Reglas de Negocio y Esquema del Grafo

> **Single Source of Truth** para el modelo de datos del Knowledge Graph.
> Gobierna: entidades de dominio, nodos/relaciones Neo4j, constraints, índices, queries canónicas y reglas de negocio invariantes.
> **Estado**: **aprobada por el arquitecto** (2026-12-18).
> **Versión**: 2.1.0 — Copiloto del tutor (ver `specs/05-desktop-app-and-chat-ui.md`).
> El flujo v1 foto → OCR → corrección de intentos se retiró en la 2.1.0 (decisión del arquitecto,
> 2026-12-18): `Intento`, `SesionEstudio` y sus relaciones ya no forman parte del modelo. Las
> secciones retiradas conservan su número para no romper referencias.

---

## 1. Contexto del Dominio y Casos de Uso

### 1.1 Actores
| Actor | Descripción |
|-------|-------------|
| **Tutor (único usuario)** | Conversa con la app: describe lo ocurrido en clase, aprueba o descarta propuestas sobre la memoria de la alumna, pide material (ejercicios, apuntes, ejemplos) e importa material de referencia. |
| **Alumna** | Sujeto de la memoria. **No usa la app.** Ve el material que el tutor proyecta o copia. |
| **Sistema (Agente conversacional)** | Interpreta los mensajes del tutor, consulta el grafo vía herramientas, crea propuestas, genera y verifica documentos. |

### 1.2 Casos de Uso v2 (producto)
| ID | Caso de Uso | Descripción |
|----|-------------|-------------|
| **UC-07** | **Observación del tutor** | Mensaje libre → `Propuesta` (conceptos, cambio de dominio, patrones) → el tutor aprueba/edita/descarta → solo al aprobar se crea la `Observacion` y se aplica el cambio. |
| **UC-08** | **Cambio de estado curricular** | "Ha empezado integrales" → `Propuesta` de tipo `estado_curricular` (bloque actual, conceptos introducidos) → mismo ciclo. |
| **UC-09** | **Serie de ejercicios** | `Documento` con variantes `enunciados` + `soluciones`; cada `Ejercicio` generado, verificado. |
| **UC-10** | **Apuntes** | `Documento` de apuntes centrado en conceptos/patrones. |
| **UC-11** | **Ejemplo resuelto** | `Documento` con un ejercicio desarrollado paso a paso y verificado. |
| **UC-12** | **Consulta de estado** | Lectura del grafo: dominio por concepto, observaciones, documentos, frecuencia EvAU. |
| **UC-13** | **Importar referencia** | PDF → `Importacion` → `Ejercicio`s de referencia revisados por el tutor. |
| **UC-14** | **Valorar material** | `Valoracion` sobre un `Documento`; entra en el briefing de generaciones futuras. |
| **UC-15** | **Consultar exámenes reales** | Lectura de `Ejercicio`s con `fuente="evau_madrid"` por concepto. |

### 1.3 Reglas de Negocio Invariantes (Siempre Verdaderas)
| Regla | Descripción |
|-------|-------------|
| **RN-01** | Todo `Ejercicio` **debe** estar vinculado a ≥1 `Concepto` via `:TESTS`, salvo los importados con `fuera_de_alcance_v1 = true` (solo llevan `area`). |
| **RN-02** | *Retirada en 2.1.0 (intentos de la alumna).* |
| **RN-03** | `PatronDeError` es un **catálogo**. Un patrón se asocia a la alumna solo mediante una `Observacion` aprobada (`:EVIDENCIA_DE`). |
| **RN-04** | La relación `:PREREQUISITE_OF` entre `Concepto`s forma un **DAG** (sin ciclos). |
| **RN-05** | `:MASTERY_LEVEL` cambia **solo** al aplicar una `Propuesta` aprobada. Cada cambio queda registrado como `CambioDominio` (auditoría y reversión). |
| **RN-06** | `SymPyTool` es **oráculo único** de verificación matemática; el LLM nunca sobrescribe su veredicto. |
| **RN-07** | *Retirada en 2.1.0 (OCR).* |
| **RN-08** | Ciclo de vida de `Propuesta`: `pendiente → aprobada | descartada`; `aprobada → revertida`. `descartada` y `revertida` son finales. Una propuesta se resuelve una sola vez. |
| **RN-09** | La generación de material lee **solo memoria aprobada**. Las propuestas pendientes son contexto únicamente dentro de su propia `Conversacion`. |
| **RN-10** | Ningún resultado matemático entra en un `Documento` sin verificación SymPy (ver spec 05 §9.5). Todo `Ejercicio` con `fuente="generado"` tiene `verificado = true`. |
| **RN-11** | Un `Ejercicio` generado con `:INSPIRADO_EN` hacia una referencia debe superar la comprobación anti-copia (spec 03 §A9). |
| **RN-12** | Los `Ejercicio` con `fuera_de_alcance_v1 = true` no se usan como modelo de generación ni se verifican en v1. |
| **RN-13** | Las rutas de archivos de un `Documento` se guardan **relativas** a la carpeta de documentos elegida, con su hash SHA-256. |

---

## 2. Ontología del Grafo (Neo4j)

### 2.1 Nodos (Labels y Propiedades)

#### 2.1.1 `Concepto` — Nodo curricular atómico
```cypher
(:Concepto {
    id:              String,        // UUID v7, PK natural
    codigo:          String,        // Ej: "LIM-01", "DER-03", "INT-05" (único, legible)
    nombre:          String,        // "Límite en un punto", "Derivada de función compuesta"
    area:            String,        // "analisis" | "algebra" | "geometria" | "probabilidad" (v1 solo siembra "analisis")
    bloque:          String,        // Análisis: "Límites" | "Derivadas" | "Integrales" | "Optimización" | "Continuidad"
    nivel:           Integer,       // 1..3 (básico, intermedio, avanzado EvAU)
    descripcion:     String,        // Definición matemática canónica
    latex_definicion: String,       // LaTeX de la definición formal (ej. épsilon-delta)
    prerequisitos_codigos: [String],// Códigos de conceptos prerequisito (para seed/validación)
    created_at:      DateTime,
    updated_at:      DateTime
})
```
**Constraints**:
- `CONSTRAINT ON (c:Concepto) ASSERT c.id IS UNIQUE`
- `CONSTRAINT ON (c:Concepto) ASSERT c.codigo IS UNIQUE`
- `INDEX FOR (c:Concepto) ON (c.bloque, c.nivel)`

#### 2.1.2 `Ejercicio` — Instancia de problema asignable
```cypher
(:Ejercicio {
    id:              String,        // UUID v7
    enunciado_latex: String,        // Enunciado completo en LaTeX
    enunciado_texto: String,        // Versión legible (Markdown/texto plano)
    tipo:            String,        // "calculo_limite" | "derivar_funcion" | "calcular_integral" | "integral_definida" | "optimizacion" | "estudio_funcion" | "area_recinto" | "volumen_revolucion" (R36)
    dificultad:      Integer,       // 1..5 (EvAU: 1-2 básico, 3-4 medio, 5 difícil)
    tiempo_estimado: Integer,       // Minutos esperados
    fuente:          String,        // "banco_ejercicios" (seed) | "generado" | "evau_madrid" | "material_propio" | legado: "manual" | "generado_ia"
    metadata_json:   String,        // JSON string: { "parametros": {...}, "tags": [...] }
    // ── v2 ──
    area:            String,        // ver Concepto.area
    solucion_canonica_latex: String?,
    expresion_principal_latex: String?, // expresión que define el ejercicio (límite, función, integrando…); base de la anti-copia (spec 03 §A9)
    pasos_solucion:  [String],      // lista nativa de LaTeX (no JSON)
    verificado:      Boolean,       // true si SymPy verificó enunciado + solución + pasos (RN-10)
    anio:            Integer?,      // referencias EvAU: año del examen
    convocatoria:    String?,       // "modelo" | "ordinaria" | "extraordinaria" | "ordinaria-coincidencias" | "extraordinaria-coincidencias"
    numero_pregunta: String?,       // p. ej. "3", "A.2"
    puntuacion:      Float?,        // puntos en el examen original
    solucion_oficial_latex: String?,// transcripción de los criterios oficiales
    fuera_de_alcance_v1: Boolean,   // ejercicios importados de áreas no implementadas
    created_at:      DateTime,
    updated_at:      DateTime
})
```
> **Nota (R22, R36)**: `tipo` incluye `integral_definida`, `area_recinto` y `volumen_revolucion`; el
> enum `TipoEjercicio` del dominio tiene `INTEGRAL_DEFINIDA`, `AREA_RECINTO` y `VOLUMEN_REVOLUCION`
> (los documentos generados los mapean 1:1 desde `TipoEjercicioDoc`). El currículo no tiene un concepto
> propio de volúmenes: esos ejercicios se etiquetan con `INT-04`.
>
> **Nota (R23)**: `MemoryRepository.get_referencias(conceptos)` devuelve los `Ejercicio` de referencia
> para la anti-copia (spec 03 §A9): todos los de los conceptos dados salvo los `generado`
> (`fuente <> "generado"`). Hoy son los `banco_ejercicios` del seed; los `evau_madrid` y
> `material_propio` que importe la fase 6 entrarán sin cambiar la consulta.

**Constraints**:
- `CONSTRAINT ON (e:Ejercicio) ASSERT e.id IS UNIQUE`
- `INDEX FOR (e:Ejercicio) ON (e.tipo, e.dificultad)`

#### 2.1.3 `Intento` — *retirado en 2.1.0*

#### 2.1.4 `PatronDeError` — Error matemático tipificado y recurrente
```cypher
(:PatronDeError {
    id:                 String,        // UUID v7
    codigo:             String,        // Ej: "ERR-CHAIN-RULE", "ERR-LIM-INDET", "ERR-SIGN-INTEGRAL"
    nombre:             String,        // "Olvido de regla de la cadena", "Indeterminación 0/0 sin resolver"
    descripcion:        String,        // Explicación pedagógica del error
    concepto_codigo:    String,        // Concepto al que pertenece (FK lógica a Concepto.codigo)
    severidad:          Integer,       // 1..3 (leve, medio, crítico para EvAU)
    frecuencia_global:  Integer,       // Contador global (actualizado por trigger)
    ejemplo_latex:      String,        // LaTeX de ejemplo canónico del error
    correccion_latex:   String,        // LaTeX de la corrección paso a paso
    creado_por_propuesta: String?,     // v2: id de la Propuesta tipo "patron" que lo creó (null en el seed)
    created_at:         DateTime,
    updated_at:         DateTime
})
```
**Constraints**:
- `CONSTRAINT ON (p:PatronDeError) ASSERT p.id IS UNIQUE`
- `CONSTRAINT ON (p:PatronDeError) ASSERT p.codigo IS UNIQUE`
- `INDEX FOR (p:PatronDeError) ON (p.concepto_codigo)`

#### 2.1.5 `User` — Alumna (simplificado MVP: single-user)
```cypher
(:User {
    id:              String,        // "alumna_principal"
    nombre:          String,
    email:           String?,       // Opcional
    rol:             String,        // "student" | "teacher"
    created_at:      DateTime
})
```

#### 2.1.6 `SesionEstudio` — *retirado en 2.1.0*

#### 2.1.7 `Conversacion` — Hilo de chat con el tutor (v2)
```cypher
(:Conversacion {
    id:              String,        // UUID v7 = thread_id del checkpointer LangGraph
    titulo:          String,        // Automático desde el primer mensaje; editable
    estado:          String,        // "activa" | "archivada"
    created_at:      DateTime,
    updated_at:      DateTime
})
```
Los **mensajes no se guardan en el grafo**: viven en el checkpointer (SQLite) de la conversación.
El grafo guarda lo que es memoria (observaciones, cambios, documentos), enlazado a su conversación.

#### 2.1.8 `Propuesta` — Cambio propuesto a la memoria, pendiente de revisión (v2)
```cypher
(:Propuesta {
    id:              String,        // UUID v7
    tipo:            String,        // "observacion" | "estado_curricular" | "patron"
    estado:          String,        // "pendiente" | "aprobada" | "descartada" | "revertida" (RN-08)
    texto_origen:    String,        // Mensaje del tutor que la originó (literal)
    resumen:         String,        // Resumen del tutor IA, en español
    direccion:       String?,       // "dificultad" | "progreso" (tipo observacion)
    intensidad:      String?,       // "leve" | "moderada" | "fuerte"
    cambios_json:    String,        // JSON: [{concepto_codigo, nivel_anterior|null, estimacion_inicial|null, nivel_propuesto}]
    patrones:        [String],      // Códigos de PatronDeError propuestos
    patrones_nuevos_json: String,   // JSON: [PatronNuevo] (spec 03 §A7); se crean solo al aprobar
    bloque_actual:   String?,       // tipo estado_curricular
    editada:         Boolean,       // true si el tutor modificó la propuesta antes de aprobar
    created_at:      DateTime,
    resuelta_at:     DateTime?,
    _lock:           Boolean?       // propiedad técnica: se escribe al inicio de aprobar/revertir para
                                    // bloquear el nodo en la transacción (no forma parte del dominio)
})
```

#### 2.1.9 `Observacion` — Hecho aprobado sobre la alumna (v2)
```cypher
(:Observacion {
    id:              String,        // UUID v7
    texto:           String,        // texto_origen de la propuesta
    resumen:         String,
    direccion:       String,        // "dificultad" | "progreso" | "neutra" (estado curricular)
    intensidad:      String?,
    fecha:           DateTime,      // momento de aprobación
    revertida:       Boolean
})
```

#### 2.1.10 `CambioDominio` — Registro de auditoría de cada cambio de dominio (v2)
```cypher
(:CambioDominio {
    id:              String,
    concepto_codigo: String,
    nivel_anterior:  Float?,        // null si el concepto no tenía dominio
    nivel_nuevo:     Float?,        // null si la reversión elimina la relación :MASTERY_LEVEL
    motivo:          String,        // "propuesta" | "reversion"
    created_at:      DateTime
})
```
Revertir una propuesta crea un `CambioDominio` inverso (`motivo="reversion"`); nunca se borra historia.

#### 2.1.11 `Documento` — Material generado (v2)
```cypher
(:Documento {
    id:              String,
    tipo:            String,        // "serie_ejercicios" | "apuntes" | "ejemplo_resuelto"
    titulo:          String,
    version:         Integer,       // 1, 2… (regenerar crea versión nueva)
    archivos_json:   String,        // JSON: [{variante: "enunciados"|"soluciones"|"unico", ruta_relativa, sha256, paginas}]
    raiz_documentos: String,        // Carpeta raíz (absoluta): la del momento de crear; sigue a los movimientos físicos (ver nota)
    plantilla_version: String,      // Versión de la plantilla LaTeX
    prompt_version:  String,
    verificacion_json: String,      // JSON: {total, verificados, descartados: [{motivo}]}
    encargo_json:    String?,       // JSON: {texto, n_ejercicios, bloques: [{descripcion, n}]}; null en los antiguos
    created_at:      DateTime
})
```

> **Nota (R25/R26)**: `raiz_documentos` fija el valor inicial al crear, pero al cambiar la carpeta con
> "Mover los documentos" el grafo se mantiene veraz: solo los documentos cuya raíz era la antigua y
> cuyos archivos se movieron pasan a la nueva (por `id`, no por coincidencia de cadena). Si la
> actualización del grafo falla, se devuelven los archivos a su sitio. Un archivo ausente en disco se
> omite en el movimiento. La app nunca mueve PDFs que no sean suyos.

#### 2.1.12 `Valoracion` — Opinión del tutor sobre un documento (v2)
```cypher
(:Valoracion {
    id:              String,
    positiva:        Boolean,
    motivo:          String?,       // "muy_facil" | "muy_dificil" | "no_es_su_problema" | "error" | "poco_estilo_evau" | "otro"
    comentario:      String?,
    created_at:      DateTime
})
```

#### 2.1.13 `Importacion` — Carga de material de referencia (v2)
```cypher
(:Importacion {
    id:              String,
    archivo_origen:  String,        // Ruta absoluta del PDF importado
    sha256:          String,        // Evita importar dos veces el mismo PDF
    tipo:            String,        // "evau_madrid" | "material_propio"
    anio:            Integer?,
    convocatoria:    String?,
    estado:          String,        // "extrayendo" | "en_revision" | "aprobada" | "descartada" | "error"
    created_at:      DateTime
})
```

---

### 2.2 Relaciones (Tipos y Propiedades)

| Relación | Origen → Destino | Propiedades | Semántica |
|----------|------------------|-------------|-----------|
| `:TESTS` | `Ejercicio` → `Concepto` | `peso: Float (0.0-1.0)`, `es_principal: Boolean` | Ejercicio evalúa concepto. Suma de pesos = 1.0 por ejercicio. |
| `:PREREQUISITE_OF` | `Concepto` → `Concepto` | `tipo: "hard" | "soft"`, `peso: Float` | Prerrequisito curricular. **Dirección: prerrequisito → dependiente** (`(LIM-01)-[:PREREQUISITE_OF]->(LIM-02)` = «LIM-01 es prerrequisito de LIM-02»). `hard` = indispensable; `soft` = recomendado. **DAG obligatorio**. |
| `:MASTERY_LEVEL` | `User` → `Concepto` | `nivel: Float (0.0-1.0)`, `ultima_actualizacion: DateTime`, `intentos_totales: Integer`, `aciertos_consecutivos: Integer` | Nivel de dominio actual. Cambia solo al aplicar una `Propuesta` aprobada (RN-05). |
| `:TIENE_PROPUESTA` | `Conversacion` → `Propuesta` | — | Propuesta surgida en la conversación (v2). |
| `:PRODUJO` | `Propuesta` → `Observacion` | — | Observación creada al aprobar (v2). |
| `:SOBRE` | `Observacion` → `Concepto` | — | Conceptos a los que se refiere (v2). |
| `:EVIDENCIA_DE` | `Observacion` → `PatronDeError` | — | Patrón de error observado por el tutor (v2). |
| `:APLICO` | `Propuesta` → `CambioDominio` | — | Cambios aplicados o revertidos por la propuesta (v2). |
| `:CAMBIO_DE` | `CambioDominio` → `Concepto` | — | Concepto afectado (v2). |
| `:GENERO` | `Conversacion` → `Documento` | — | Conversación de origen (v2). |
| `:TRABAJA` | `Documento` → `Concepto` | — | Conceptos trabajados (v2). |
| `:ABORDA` | `Documento` → `PatronDeError` | — | Patrones atacados a propósito (v2). |
| `:CONTIENE` | `Documento` → `Ejercicio` | `orden: Integer` | Ejercicios generados que contiene (v2). |
| `:INSPIRADO_EN` | `Ejercicio` → `Ejercicio` | — | Generado → referencia usada como modelo (v2, RN-11). |
| `:VERSION_DE` | `Documento` → `Documento` | — | Nueva versión → anterior (v2). |
| `:DE` | `Valoracion` → `Documento` | — | Valoración de un documento (v2). |
| `:EXTRAJO` | `Importacion` → `Ejercicio` | `orden: Integer` | Ejercicios extraídos de un PDF (v2). |

> La alumna (`User {id: "alumna_principal"}`) no se enlaza explícitamente a los nodos v2: con una sola
> alumna, toda `Observacion`, `Propuesta` y `Documento` le pertenece. `:MASTERY_LEVEL` sigue siendo la
> relación `User → Concepto` con el estado **actual**; `CambioDominio` es su historial.

---

## 3. Constraints e Índices Completos (Cypher DDL)

```cypher
// ── Unique Constraints ────────────────────────────────────────────────
CREATE CONSTRAINT concepto_id_unique    IF NOT EXISTS FOR (c:Concepto)      ASSERT c.id IS UNIQUE;
CREATE CONSTRAINT concepto_codigo_unique IF NOT EXISTS FOR (c:Concepto)      ASSERT c.codigo IS UNIQUE;
CREATE CONSTRAINT ejercicio_id_unique   IF NOT EXISTS FOR (e:Ejercicio)     ASSERT e.id IS UNIQUE;
CREATE CONSTRAINT patron_id_unique      IF NOT EXISTS FOR (p:PatronDeError) ASSERT p.id IS UNIQUE;
CREATE CONSTRAINT patron_codigo_unique  IF NOT EXISTS FOR (p:PatronDeError) ASSERT p.codigo IS UNIQUE;
CREATE CONSTRAINT user_id_unique        IF NOT EXISTS FOR (u:User)          ASSERT u.id IS UNIQUE;
// v2
CREATE CONSTRAINT conversacion_id_unique IF NOT EXISTS FOR (c:Conversacion)  REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT propuesta_id_unique   IF NOT EXISTS FOR (p:Propuesta)     REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT observacion_id_unique IF NOT EXISTS FOR (o:Observacion)   REQUIRE o.id IS UNIQUE;
CREATE CONSTRAINT cambio_id_unique      IF NOT EXISTS FOR (c:CambioDominio) REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT documento_id_unique   IF NOT EXISTS FOR (d:Documento)     REQUIRE d.id IS UNIQUE;
CREATE CONSTRAINT valoracion_id_unique  IF NOT EXISTS FOR (v:Valoracion)    REQUIRE v.id IS UNIQUE;
CREATE CONSTRAINT importacion_id_unique IF NOT EXISTS FOR (i:Importacion)   REQUIRE i.id IS UNIQUE;
CREATE CONSTRAINT importacion_sha_unique IF NOT EXISTS FOR (i:Importacion)  REQUIRE i.sha256 IS UNIQUE;

// ── Indexes para Queries Frecuentes ────────────────────────────────────
CREATE INDEX concepto_bloque_nivel_idx    IF NOT EXISTS FOR (c:Concepto)      ON (c.bloque, c.nivel);
CREATE INDEX ejercicio_tipo_dificultad_idx IF NOT EXISTS FOR (e:Ejercicio)     ON (e.tipo, e.dificultad);
CREATE INDEX patron_concepto_idx          IF NOT EXISTS FOR (p:PatronDeError) ON (p.concepto_codigo);
CREATE INDEX mastery_user_concepto_idx    IF NOT EXISTS FOR ()-[r:MASTERY_LEVEL]-() ON (r.nivel);
// v2
CREATE INDEX propuesta_estado_idx         IF NOT EXISTS FOR (p:Propuesta)     ON (p.estado);
CREATE INDEX observacion_fecha_idx        IF NOT EXISTS FOR (o:Observacion)   ON (o.fecha);
CREATE INDEX documento_tipo_fecha_idx     IF NOT EXISTS FOR (d:Documento)     ON (d.tipo, d.created_at);
CREATE INDEX ejercicio_fuente_idx         IF NOT EXISTS FOR (e:Ejercicio)     ON (e.fuente, e.anio);
CREATE INDEX conversacion_estado_idx      IF NOT EXISTS FOR (c:Conversacion)  ON (c.estado, c.updated_at);

// Las constraints/índices de `Intento`, `SesionEstudio` y `:RECOMMENDS` los elimina V2.1.0.

// ── Vector Index (Opcional, para RAG futuro sobre enunciados) ──────────
// CREATE VECTOR INDEX ejercicio_embedding_idx IF NOT EXISTS
// FOR (e:Ejercicio) ON (e.embedding) OPTIONS {indexConfig: {`vector.dimensions`: 1536, `vector.similarity_function`: 'cosine'}};
```

---

## 4. Queries Canónicas (Read/Write Patrones)

> **Regla**: Estas queries son **referencia**. La implementación real vive en `src/mathtutor/graph/queries/*.cypher` y se invoca desde los repositorios de `graph/`.

### 4.1–4.5 *Retiradas en 2.1.0*
Corrección de intentos, perfil para generación adaptada v1, patrones por intentos, mastery EWMA y
registro de errores detectados. Las lecturas v2 equivalentes son §4.7 (vecindario) y §4.10 (panel).

### 4.6 Seed Inicial: Conceptos Matemáticas II (Cálculo)
```cypher
// Ejemplo de seed para bloque "Límites"
UNWIND [
  {codigo: "LIM-01", nombre: "Límite en un punto (definición épsilon-delta)", bloque: "Límites", nivel: 1,
   descripcion: "Definición formal de límite finito en un punto", latex_definicion: "\\forall \\epsilon > 0, \\exists \\delta > 0 ...",
   prerequisitos_codigos: []},
  {codigo: "LIM-02", nombre: "Límites laterales", bloque: "Límites", nivel: 1,
   descripcion: "Límite por la derecha e izquierda", latex_definicion: "\\lim_{x \\to a^+} f(x)", prerequisitos_codigos: ["LIM-01"]},
  {codigo: "LIM-03", nombre: "Indeterminaciones 0/0 e ∞/∞ (Regla de L'Hôpital)", bloque: "Límites", nivel: 2,
   descripcion: "Resolución de indeterminaciones aplicando derivada", latex_definicion: "\\lim \\frac{f}{g} = \\lim \\frac{f'}{g'}",
   prerequisitos_codigos: ["LIM-01", "DER-01"]},
  {codigo: "LIM-04", nombre: "Límites en el infinito y asíntotas", bloque: "Límites", nivel: 2,
   descripcion: "Comportamiento asintótico", latex_definicion: "\\lim_{x \\to \\pm\\infty} f(x)", prerequisitos_codigos: ["LIM-01"]}
] AS row
MERGE (c:Concepto {codigo: row.codigo})
SET c += row, c.id = apoc.create.uuid(), c.created_at = datetime(), c.updated_at = datetime()

// Crear PREREQUISITE_OF: (prerrequisito)-[:PREREQUISITE_OF]->(dependiente)
UNWIND [
  {from: "LIM-01", to: "LIM-02", tipo: "hard", peso: 1.0},
  {from: "LIM-01", to: "LIM-03", tipo: "hard", peso: 0.7},
  {from: "DER-01", to: "LIM-03", tipo: "hard", peso: 0.9},
  {from: "LIM-01", to: "LIM-04", tipo: "soft", peso: 0.5}
] AS rel
MATCH (a:Concepto {codigo: rel.from}), (b:Concepto {codigo: rel.to})
MERGE (a)-[r:PREREQUISITE_OF]->(b)
SET r.tipo = rel.tipo, r.peso = rel.peso
```

### 4.7 Lectura: Vecindario de un concepto para el briefing (UC-09..11)
```cypher
// Concepto objetivo, prerrequisitos directos y su dominio, observaciones y documentos recientes
MATCH (c:Concepto {codigo: $codigo})
OPTIONAL MATCH (u:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
CALL (c) {
    OPTIONAL MATCH (pre:Concepto)-[:PREREQUISITE_OF]->(c)
    OPTIONAL MATCH (:User {id: $alumna_id})-[mp:MASTERY_LEVEL]->(pre)
    RETURN collect(CASE WHEN pre IS NULL THEN null
                        ELSE {codigo: pre.codigo, nombre: pre.nombre, nivel: mp.nivel} END) AS prerrequisitos
}
CALL (c) {
    OPTIONAL MATCH (o:Observacion {revertida: false})-[:SOBRE]->(c)
    WITH o ORDER BY o.fecha DESC LIMIT $max_observaciones
    OPTIONAL MATCH (o)-[:EVIDENCIA_DE]->(p:PatronDeError)
    WITH o, collect(p.codigo) AS patrones
    RETURN collect(CASE WHEN o IS NULL THEN null
                        ELSE {fecha: o.fecha, resumen: o.resumen, direccion: o.direccion,
                              patrones: patrones} END) AS observaciones
}
CALL (c) {
    OPTIONAL MATCH (d:Documento)-[:TRABAJA]->(c)
    OPTIONAL MATCH (v:Valoracion)-[:DE]->(d)
    WITH d, collect(v {.positiva, .motivo}) AS valoraciones ORDER BY d.created_at DESC LIMIT $max_documentos
    RETURN collect(CASE WHEN d IS NULL THEN null
                        ELSE {id: d.id, titulo: d.titulo, tipo: d.tipo, fecha: d.created_at,
                              valoraciones: valoraciones} END) AS documentos
}
CALL (c) {
    OPTIONAL MATCH (ref:Ejercicio {fuente: "evau_madrid", fuera_de_alcance_v1: false})-[:TESTS]->(c)
    RETURN count(ref) AS frecuencia_evau
}
RETURN c, m.nivel AS nivel, prerrequisitos, observaciones, documentos, frecuencia_evau
```

### 4.8 Escritura: Aprobar propuesta de observación (UC-07)
Se ejecuta en **una transacción** desde el repositorio. Orden de las sentencias: **bloquear** la
propuesta (`SET prop._lock = true`) → **comprobar `estado = "pendiente"`** (si no, `CONFLICT`) →
crear patrones nuevos y `Observacion` → aplicar cambios de dominio → enlazar patrones → **marcar
`aprobada` en último lugar**. Por cada elemento de `$cambios`:
```cypher
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
MATCH (u:User {id: $alumna_id})
CREATE (o:Observacion {id: $observacion_id, texto: prop.texto_origen, resumen: $resumen,
                       direccion: $direccion, intensidad: $intensidad, fecha: datetime(), revertida: false})
CREATE (prop)-[:PRODUJO]->(o)
WITH prop, u, o
UNWIND $cambios AS cambio
MATCH (c:Concepto {codigo: cambio.concepto_codigo})
MERGE (u)-[m:MASTERY_LEVEL]->(c)
  ON CREATE SET m.intentos_totales = 0, m.aciertos_consecutivos = 0
WITH prop, o, c, m, cambio, m.nivel AS anterior
SET m.nivel = cambio.nivel_nuevo, m.ultima_actualizacion = datetime()
CREATE (o)-[:SOBRE]->(c)
CREATE (cd:CambioDominio {id: cambio.cambio_id, concepto_codigo: c.codigo, nivel_anterior: anterior,
                          nivel_nuevo: cambio.nivel_nuevo, motivo: "propuesta", created_at: datetime()})
CREATE (prop)-[:APLICO]->(cd)-[:CAMBIO_DE]->(c)
WITH DISTINCT prop, o
SET prop.estado = "aprobada", prop.resuelta_at = datetime()
WITH o
UNWIND $patrones AS codigo
MATCH (p:PatronDeError {codigo: codigo})
CREATE (o)-[:EVIDENCIA_DE]->(p)
```
Propuestas de tipo `patron` (spec 03 §A7, herramienta `proponer_patron`): al aprobar solo se crean
los `PatronDeError` de `patrones_nuevos_json`; no hay `Observacion` ni cambios de dominio. Revertirla
elimina los patrones creados si ninguna `Observacion` ni `Documento` los referencia; si no, la
reversión se rechaza con `CONFLICT`.

`nivel_nuevo` se calcula en el dominio (RV-07) antes de llamar al repositorio, nunca en Cypher.
Al aprobar, el repositorio bloquea también el `User` (`bloquear_alumna`) y lee el nivel real de cada
concepto: si difiere del `nivel_anterior` con el que se creó la propuesta (otra aprobación lo cambió),
el dominio (`nivel_a_aplicar`) reaplica el paso RV-07 sobre el nivel real; los niveles editados por el
tutor se aplican tal cual. El `CambioDominio`, la propuesta aprobada y el evento llevan los niveles reales.
Como `UNWIND` de una lista vacía elimina las filas, el repositorio divide la operación en sentencias
dentro de la misma transacción (crear observación y marcar `aprobada` → aplicar cambios → enlazar
patrones), para que una propuesta sin cambios de dominio (p. ej. `estado_curricular`) también se apruebe.
Si la propuesta no está `pendiente`, el `MATCH` no devuelve filas y el repositorio responde
`Failure(GraphError(code="CONFLICT"))`.

### 4.9 Escritura: Revertir propuesta aprobada
Por cada `CambioDominio` de la propuesta, restaurar `nivel_anterior` (si era `null`, eliminar la
relación `:MASTERY_LEVEL`), crear un `CambioDominio` con `motivo="reversion"`, marcar la
`Observacion` como `revertida = true` y la `Propuesta` como `revertida`. Si después de la propuesta
hubo otros cambios sobre el mismo concepto, la reversión **aplica el delta inverso** en lugar de
restaurar el valor absoluto (acotado a [0, 1]). El delta inverso se calcula **dentro de la
transacción bloqueada** (`_lock`, tras marcar la propuesta `revertida`), no antes, para no perder
cambios concurrentes. Si la reversión elimina la relación `:MASTERY_LEVEL`, el `CambioDominio` de
reversión lleva `nivel_nuevo = null`.

Revertir una propuesta de tipo `patron` elimina los patrones que creó solo si nada los referencia.
Las referencias incluyen las `Observacion` con `revertida = true` (conservan su `:EVIDENCIA_DE` como
historia): en ese caso la reversión del patrón devuelve `CONFLICT` y el `PatronDeError` permanece.

### 4.9b Lectura: documentos de una conversación (R27)
Query `list_documentos` (`graph/queries/documentos.cypher`) con el filtro opcional `$conversacion_id`:
los `Documento` con `(:Conversacion {id})-[:GENERO]->(d)`, más recientes primero (la UI los redibuja en
orden cronológico); los usa
`GET /api/v2/documents?conversation_id=` para restaurar las tarjetas al reabrir (spec 05 §8.2).

### 4.10 Lectura: Grafo para el panel (UC-12)
```cypher
MATCH (c:Concepto)
OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
CALL (c) {
    OPTIONAL MATCH (o:Observacion {revertida: false})-[:SOBRE]->(c)
    RETURN count(o) AS observaciones, max(o.fecha) AS ultima_observacion
}
CALL (c) {
    OPTIONAL MATCH (p:Propuesta {estado: "pendiente"})
    WHERE any(x IN apoc.convert.fromJsonList(p.cambios_json) WHERE x.concepto_codigo = c.codigo)
    RETURN count(p) > 0 AS pendiente
}
OPTIONAL MATCH (c)-[r:PREREQUISITE_OF]->(dep:Concepto)
RETURN c.codigo, c.nombre, c.area, c.bloque, m.nivel AS nivel, observaciones, ultima_observacion,
       pendiente, collect(dep.codigo) AS dependientes
```
> La implementación no usa APOC: `pendiente` se calcula en Python a partir de las propuestas pendientes.

---

## 5. Reglas de Validación de Dominio (Invariantes de Código)

> Implementadas en `src/mathtutor/domain/rules.py` como funciones puras (sin I/O).

| Regla | Función | Descripción |
|-------|---------|-------------|
| **RV-01** | `validate_prerequisite_dag(conceptos: list[Concepto]) -> Result[None, CycleError]` | Verifica que `:PREREQUISITE_OF` no introduce ciclos (Tarjan/Kahn). |
| **RV-02** | `validate_test_weights_sum(ejercicio: Ejercicio) -> Result[None, WeightError]` | Suma de `peso` en `:TESTS` salientes = 1.0 ± 0.001. |
| **RV-03** | `validate_mastery_bounds(nivel: float) -> Result[None, BoundError]` | `0.0 <= nivel <= 1.0`. |
| **RV-04** | `validate_latex_parseable(latex: str) -> Result[Expr, ParseError]` | `latex2sympy2` parsea el LaTeX sin excepción (verificación de documentos, spec 03 §A4). |
| **RV-05** | *Retirada en 2.1.0 (OCR).* | |
| **RV-06** | *Retirada en 2.1.0 (pasos de intentos).* | |
| **RV-07** | `apply_mastery_step(nivel_actual: float, direccion: Direccion, intensidad: Intensidad) -> float` | Pasos: dificultad −0.05/−0.15/−0.25; progreso +0.05/+0.15/+0.25 (leve/moderada/fuerte). Resultado acotado a [0, 1]. Si `nivel_actual` es `None` se usa la estimación inicial confirmada. |
| **RV-08** | `validate_proposal_transition(actual: EstadoPropuesta, nuevo: EstadoPropuesta) -> Result[None, TransitionError]` | Aplica RN-08. |
| **RV-09** | `safe_document_filename(fecha: date, titulo: str, variante: str | None) -> str` | Nombre válido en Windows (`AAAA-MM-DD Título[ - variante].pdf`): sin `<>:"/\|?*`, sin nombres reservados (`CON`, `PRN`…), ≤ 120 caracteres, sin espacios/puntos finales. Las colisiones se resuelven en el repositorio de archivos con ` (2)`, ` (3)`… |
| **RV-10** | `validate_estimacion_inicial(valor: float) -> Result[None, BoundError]` | Igual que RV-03; obligatoria cuando el concepto no tiene dominio. |

---

## 6. Value Objects de Dominio (Pydantic v2, `frozen=True`)

> Definidos en `src/mathtutor/domain/value_objects.py`.

- `LatexString`: `str` que valida al construirse que `latex2sympy2` lo parsea (RV-04). Lo usan
  `Ejercicio.enunciado_latex` y `Ejercicio.solucion_canonica_latex`.
- `SymPyExpr`: alias explícito de `Any` para expresiones SymPy (SymPy no publica tipos).
- Los value objects de memoria v2 (`CambioPropuesto`, `CambioDominio`, `Propuesta`…) viven en
  `src/mathtutor/domain/memory.py` (§2.1.7–2.1.13).

---

## 7. Eventos de Dominio (Para Event Sourcing / Audit Log)

> Emitidos tras comandos exitosos. Definidos en `src/mathtutor/domain/events.py`.

| Evento | Payload Clave | Cuándo se Emite |
|--------|---------------|-----------------|
| `PropuestaCreada` | `propuesta_id`, `conversacion_id`, `tipo`, `cambios`, `patrones` | El agente crea una propuesta (v2) |
| `PropuestaAprobada` | `propuesta_id`, `observacion_id`, `cambios: list[CambioDominio]`, `editada` | El tutor aprueba (v2) |
| `PropuestaDescartada` | `propuesta_id` | El tutor descarta (v2) |
| `PropuestaRevertida` | `propuesta_id`, `cambios_inversos` | El tutor revierte (v2) |
| `DocumentoGenerado` | `documento_id`, `tipo`, `conceptos`, `patrones`, `verificacion` | PDF(s) compilados y guardados (v2) |
| `DocumentoValorado` | `documento_id`, `positiva`, `motivo` | El tutor valora (v2) |
| `ReferenciaImportada` | `importacion_id`, `ejercicios_aprobados`, `fuera_de_alcance` | El tutor aprueba una importación (v2) |

---

## 8. Diccionario de Datos (Referencia Rápida)

| Entidad | Tabla/Label | PK | FKs Principales | Índices Críticos |
|---------|-------------|----|-----------------|------------------|
| Concepto | `:Concepto` | `id` | — | `(bloque, nivel)`, `codigo` |
| Ejercicio | `:Ejercicio` | `id` | — | `(tipo, dificultad)` |
| PatronDeError | `:PatronDeError` | `id` | `concepto_codigo` (lógica) | `concepto_codigo`, `codigo` |
| User | `:User` | `id` | — | — |
| Conversacion | `:Conversacion` | `id` (= thread_id) | — | `(estado, updated_at)` |
| Propuesta | `:Propuesta` | `id` | ← `Conversacion` | `estado` |
| Observacion | `:Observacion` | `id` | ← `Propuesta` | `fecha` |
| CambioDominio | `:CambioDominio` | `id` | ← `Propuesta`, → `Concepto` | — |
| Documento | `:Documento` | `id` | ← `Conversacion` | `(tipo, created_at)` |
| Valoracion | `:Valoracion` | `id` | → `Documento` | — |
| Importacion | `:Importacion` | `id` | — | `sha256` |

---

## 9. Migraciones y Versionado de Esquema

- **Tool**: scripts Cypher versionados en `scripts/migrations/V{version}__{description}.cypher`, aplicados por `graph/migrations.py`.
- **Historial**: `V1.0.0__initial_schema`, `V2.0.0__copiloto`, `V2.1.0__retirar_v1` (elimina las constraints/índices de `Intento`, `SesionEstudio` y `:RECOMMENDS`; no borra datos).
- **Ejecución**: `mathtutor migrate` / `make migrate` (aplica en orden las pendientes).
- **Rollback**: Cada migración tiene `DOWN` correspondiente (compensación manual en Neo4j).

---

## 10. Checklist de Consistencia (Pre-Commit para esta Spec)

- [x] Todos los `codigo` de `Concepto` siguen el patrón `BLOQUE-NN` (ej. `DER-03`); los de `PatronDeError`, `ERR-…`.
- [x] `:PREREQUISITE_OF` no forma ciclos (validado por `RV-01` en tests).
- [x] Pesos `:TESTS` suman 1.0 por ejercicio (validado por `RV-02`).
- [x] Niveles de dominio siempre en `[0.0, 1.0]` (`RV-03`, `RV-07`).
- [x] `LatexString` valida parseo con latex2sympy2 (`RV-04`).
- [x] Queries canónicas usan parámetros (`$param`), nunca interpolación de strings.
- [x] Seed del currículo (`graph/seed.py` + `Neo4jCurriculumRepository`).
- [x] Flujo v1 retirado (2.1.0): sin código de `Intento`/`SesionEstudio`; migración `V2.1.0__retirar_v1`.

### 10.1 Checklist v2
- [x] Nodos v2 (§2.1.7–2.1.13), relaciones y constraints/índices v2.
- [x] `Concepto.area` y campos v2 de `Ejercicio` (migración `V2.0.0__copiloto.cypher`; los existentes
      quedan con `area="analisis"`, `verificado=true` para el seed, `fuera_de_alcance_v1=false`).
- [x] Reglas RV-07 a RV-10 con tests unitarios.
- [x] Queries §4.7–4.10 en `graph/queries/*.cypher` + métodos de repositorio + tests de integración.
- [x] Eventos v2.

---

*Última actualización: 2026-12-23 — Versión 2.1.0 (Copiloto del tutor; flujo v1 retirado; documentos de la fase 4). `Importacion`, `:EXTRAJO` y el evento `ReferenciaImportada` se usarán en la fase 6.*
