// Propuestas de memoria (spec 01 §2.1.8, §4.8, §4.9).
// create/get/list devuelven las columnas: id, conversacion_id, tipo, estado, texto_origen,
// resumen, direccion, intensidad, cambios_json, patrones, patrones_nuevos_json,
// bloque_actual, editada, created_at, resuelta_at.

-- name: create_propuesta
MATCH (conv:Conversacion {id: $conversacion_id})
CREATE (p:Propuesta {id: $id, tipo: $tipo, estado: "pendiente", texto_origen: $texto_origen,
                     resumen: $resumen, direccion: $direccion, intensidad: $intensidad,
                     cambios_json: $cambios_json, patrones: $patrones,
                     patrones_nuevos_json: $patrones_nuevos_json,
                     bloque_actual: $bloque_actual, editada: false, created_at: datetime()})
CREATE (conv)-[:TIENE_PROPUESTA]->(p)
RETURN p.id AS id, conv.id AS conversacion_id, p.tipo AS tipo, p.estado AS estado,
       p.texto_origen AS texto_origen, p.resumen AS resumen, p.direccion AS direccion,
       p.intensidad AS intensidad, p.cambios_json AS cambios_json, p.patrones AS patrones,
       p.patrones_nuevos_json AS patrones_nuevos_json, p.bloque_actual AS bloque_actual,
       p.editada AS editada, p.created_at AS created_at, p.resuelta_at AS resuelta_at

-- name: get_propuesta
MATCH (conv:Conversacion)-[:TIENE_PROPUESTA]->(p:Propuesta {id: $id})
RETURN p.id AS id, conv.id AS conversacion_id, p.tipo AS tipo, p.estado AS estado,
       p.texto_origen AS texto_origen, p.resumen AS resumen, p.direccion AS direccion,
       p.intensidad AS intensidad, p.cambios_json AS cambios_json, p.patrones AS patrones,
       p.patrones_nuevos_json AS patrones_nuevos_json, p.bloque_actual AS bloque_actual,
       p.editada AS editada, p.created_at AS created_at, p.resuelta_at AS resuelta_at

// $estado y $conversacion_id pueden ser null (sin filtro).
-- name: list_propuestas
MATCH (conv:Conversacion)-[:TIENE_PROPUESTA]->(p:Propuesta)
WHERE ($estado IS NULL OR p.estado = $estado)
  AND ($conversacion_id IS NULL OR conv.id = $conversacion_id)
RETURN p.id AS id, conv.id AS conversacion_id, p.tipo AS tipo, p.estado AS estado,
       p.texto_origen AS texto_origen, p.resumen AS resumen, p.direccion AS direccion,
       p.intensidad AS intensidad, p.cambios_json AS cambios_json, p.patrones AS patrones,
       p.patrones_nuevos_json AS patrones_nuevos_json, p.bloque_actual AS bloque_actual,
       p.editada AS editada, p.created_at AS created_at, p.resuelta_at AS resuelta_at
ORDER BY p.created_at DESC, p.id DESC

// ── Aprobar (spec 01 §4.8): sentencias separadas dentro de UNA transacción ──────────────
// Orden: bloquear_propuesta → aprobar_comprobar (0 filas = CONFLICT, antes de crear nada) →
//        [con cambios: bloquear_alumna → memoria.niveles] → aprobar_crear_observacion → aprobar_aplicar_cambio (×N) → aprobar_enlazar_patron (×M)
//        / aprobar_crear_patron (×K) → aprobar_marcar. Todas exigen la propuesta "pendiente"
// (0 filas = CONFLICT); la propuesta solo pasa a "aprobada" en aprobar_marcar, la última.

// PRIMER paso de aprobar, descartar y revertir: toma el bloqueo de escritura de la Propuesta
// con una escritura REAL (contador _lock; un SET no-op lo elide Neo4j y no bloquea). El estado
// NO se comprueba aquí: en la misma sentencia Neo4j puede devolver el
// valor leído antes de esperar el lock. Tras esperar, la SIGUIENTE sentencia sí lee el estado
// confirmado por la transacción que ganó. 0 filas = la propuesta no existe.
-- name: bloquear_propuesta
MATCH (prop:Propuesta {id: $propuesta_id})
SET prop._lock = coalesce(prop._lock, 0) + 1
RETURN prop.id AS id

// Aprobar con cambios de dominio, tras aprobar_comprobar: bloqueo de escritura del User
// (escritura REAL, como bloquear_propuesta) para serializar las aprobaciones de la alumna; la
// lectura de niveles posterior ve el nivel confirmado por otra aprobación concurrente.
-- name: bloquear_alumna
MATCH (u:User {id: $alumna_id})
SET u._lock = coalesce(u._lock, 0) + 1
RETURN u.id AS id

// Segundo paso de aprobar (sentencia nueva, tras bloquear_propuesta): 0 filas = no está
// pendiente (CONFLICT), sin haber creado nada todavía.
-- name: aprobar_comprobar
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
RETURN prop.id AS id

// Devuelve observacion_id. No se usa para propuestas de tipo "patron".
-- name: aprobar_crear_observacion
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
CREATE (o:Observacion {id: $observacion_id, texto: prop.texto_origen, resumen: $resumen,
                       direccion: $direccion, intensidad: $intensidad, fecha: datetime(),
                       revertida: false})
CREATE (prop)-[:PRODUJO]->(o)
RETURN o.id AS observacion_id

// Una llamada por cambio. 0 filas = propuesta no pendiente o concepto/alumna inexistente.
// Devuelve cambio_id, concepto_codigo, nivel_anterior (null si no había dominio), nivel_nuevo.
-- name: aprobar_aplicar_cambio
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
MATCH (o:Observacion {id: $observacion_id})
MATCH (u:User {id: $alumna_id})
MATCH (c:Concepto {codigo: $concepto_codigo})
MERGE (u)-[m:MASTERY_LEVEL]->(c)
  ON CREATE SET m.intentos_totales = 0, m.aciertos_consecutivos = 0
WITH prop, o, c, m, m.nivel AS anterior
SET m.nivel = $nivel_nuevo, m.ultima_actualizacion = datetime()
CREATE (o)-[:SOBRE]->(c)
CREATE (cd:CambioDominio {id: $cambio_id, concepto_codigo: c.codigo, nivel_anterior: anterior,
                          nivel_nuevo: $nivel_nuevo, motivo: "propuesta", created_at: datetime()})
CREATE (prop)-[:APLICO]->(cd)
CREATE (cd)-[:CAMBIO_DE]->(c)
RETURN cd.id AS cambio_id, c.codigo AS concepto_codigo, anterior AS nivel_anterior,
       $nivel_nuevo AS nivel_nuevo

// 0 filas = propuesta no pendiente o patrón inexistente.
-- name: aprobar_enlazar_patron
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
MATCH (o:Observacion {id: $observacion_id})
MATCH (p:PatronDeError {codigo: $codigo})
MERGE (o)-[:EVIDENCIA_DE]->(p)
RETURN p.codigo AS codigo

// Crea un patrón nuevo (de patrones_nuevos_json). Si el código ya existe NO se modifica:
// creado = false. El patrón creado queda marcado con creado_por_propuesta para poder
// revertirlo (spec 01 §4.8). 0 filas = propuesta no pendiente.
-- name: aprobar_crear_patron
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
MERGE (p:PatronDeError {codigo: $codigo})
  ON CREATE SET p.id = $id, p.nombre = $nombre, p.descripcion = $descripcion,
                p.concepto_codigo = $concepto_codigo, p.severidad = $severidad,
                p.frecuencia_global = 0, p.ejemplo_latex = $ejemplo_latex,
                p.correccion_latex = $correccion_latex, p.creado_por_propuesta = prop.id,
                p.created_at = datetime(), p.updated_at = datetime()
RETURN p.codigo AS codigo, coalesce(p.creado_por_propuesta = prop.id, false) AS creado

// Última sentencia de la aprobación: fija el estado y los valores finales (tras edición).
// 0 filas = la propuesta no está pendiente (CONFLICT).
-- name: aprobar_marcar
MATCH (prop:Propuesta {id: $propuesta_id, estado: "pendiente"})
SET prop.estado = "aprobada", prop.resuelta_at = datetime(), prop.editada = $editada,
    prop.resumen = $resumen, prop.cambios_json = $cambios_json, prop.patrones = $patrones,
    prop.patrones_nuevos_json = $patrones_nuevos_json
RETURN prop.id AS id

// Usar tras bloquear_propuesta. 0 filas = la propuesta no está pendiente (CONFLICT).
-- name: descartar
MATCH (prop:Propuesta {id: $id, estado: "pendiente"})
SET prop.estado = "descartada", prop.resuelta_at = datetime()
RETURN prop.id AS id

// ── Revertir (spec 01 §4.9) ──────────────────────────────────────────────────────────
// Orden: bloquear_propuesta → revertir_marcar (0 filas = CONFLICT si no está aprobada) →
//   reversion_contexto → por cada cambio revertir_cambio / revertir_borrar_mastery →
//   para tipo "patron": revertir_patron_referencias → (si 0 referencias) revertir_borrar_patron.

// Una fila por CambioDominio original (motivo "propuesta") de la propuesta:
// cambio_id, concepto_codigo, nivel_anterior, nivel_nuevo, nivel_actual (MASTERY_LEVEL actual
// o null), hubo_cambios_posteriores. NO devuelve estimacion_inicial: sale de cambios_json.
-- name: reversion_contexto
MATCH (prop:Propuesta {id: $propuesta_id})-[:APLICO]->(cd:CambioDominio {motivo: "propuesta"})
MATCH (cd)-[:CAMBIO_DE]->(c:Concepto)
OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
RETURN cd.id AS cambio_id, c.codigo AS concepto_codigo, cd.nivel_anterior AS nivel_anterior,
       cd.nivel_nuevo AS nivel_nuevo, m.nivel AS nivel_actual,
       EXISTS {
           MATCH (otro:CambioDominio {concepto_codigo: c.codigo})
           WHERE otro.id <> cd.id AND otro.created_at > cd.created_at
       } AS hubo_cambios_posteriores
ORDER BY cd.concepto_codigo

// Fija el nivel restaurado y registra el CambioDominio inverso (motivo "reversion").
// Devuelve cambio_id, concepto_codigo, nivel_anterior (el que había justo antes), nivel_nuevo.
-- name: revertir_cambio
MATCH (prop:Propuesta {id: $propuesta_id})
MATCH (u:User {id: $alumna_id})
MATCH (c:Concepto {codigo: $concepto_codigo})
MERGE (u)-[m:MASTERY_LEVEL]->(c)
  ON CREATE SET m.intentos_totales = 0, m.aciertos_consecutivos = 0
WITH prop, c, m, m.nivel AS anterior
SET m.nivel = $nivel_restaurado, m.ultima_actualizacion = datetime()
CREATE (cd:CambioDominio {id: $cambio_id, concepto_codigo: c.codigo, nivel_anterior: anterior,
                          nivel_nuevo: $nivel_restaurado, motivo: "reversion",
                          created_at: datetime()})
CREATE (prop)-[:APLICO]->(cd)
CREATE (cd)-[:CAMBIO_DE]->(c)
RETURN cd.id AS cambio_id, c.codigo AS concepto_codigo, anterior AS nivel_anterior,
       $nivel_restaurado AS nivel_nuevo

// Reversión de un concepto que no tenía dominio antes: borra la arista :MASTERY_LEVEL.
// El CambioDominio inverso no guarda nivel_nuevo (null = sin dominio).
-- name: revertir_borrar_mastery
MATCH (prop:Propuesta {id: $propuesta_id})
MATCH (c:Concepto {codigo: $concepto_codigo})
OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
WITH prop, c, m, m.nivel AS anterior
FOREACH (_ IN CASE WHEN m IS NULL THEN [] ELSE [1] END | DELETE m)
CREATE (cd:CambioDominio {id: $cambio_id, concepto_codigo: c.codigo, nivel_anterior: anterior,
                          motivo: "reversion", created_at: datetime()})
CREATE (prop)-[:APLICO]->(cd)
CREATE (cd)-[:CAMBIO_DE]->(c)
RETURN cd.id AS cambio_id, c.codigo AS concepto_codigo, anterior AS nivel_anterior,
       null AS nivel_nuevo

// 0 filas = la propuesta no está aprobada (CONFLICT). Marca también su Observacion revertida.
-- name: revertir_marcar
MATCH (prop:Propuesta {id: $propuesta_id, estado: "aprobada"})
SET prop.estado = "revertida"
WITH prop
OPTIONAL MATCH (prop)-[:PRODUJO]->(o:Observacion)
SET o.revertida = true
RETURN DISTINCT prop.id AS id

// Una fila por patrón creado por la propuesta: codigo, referencias (Observacion + Documento +
// Intento v1 heredado que lo referencien). Si alguna es > 0 la reversión se rechaza con CONFLICT.
-- name: revertir_patron_referencias
UNWIND $codigos AS codigo
MATCH (p:PatronDeError {codigo: codigo, creado_por_propuesta: $propuesta_id})
RETURN p.codigo AS codigo,
       COUNT { (p)<-[:EVIDENCIA_DE|ABORDA|HAS_ERROR]-() } AS referencias

// Borra los patrones creados por la propuesta. Devuelve borrados (entero).
-- name: revertir_borrar_patron
UNWIND $codigos AS codigo
MATCH (p:PatronDeError {codigo: codigo, creado_por_propuesta: $propuesta_id})
WITH collect(p) AS patrones
FOREACH (x IN patrones | DETACH DELETE x)
RETURN size(patrones) AS borrados
