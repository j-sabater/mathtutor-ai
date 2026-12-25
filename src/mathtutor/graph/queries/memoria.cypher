// Memoria de la alumna (spec 01 §4.7, §4.10). $alumna_id es siempre "alumna_principal".

// Spec 01 §4.7 tal cual, con dos campos añadidos al mapa de observaciones (id e intensidad)
// que domain.memory.ObservacionResumen exige y la spec no proyectaba.
// Columnas: c (nodo Concepto), nivel, prerrequisitos [{codigo, nombre, nivel}],
// observaciones [{id, fecha, resumen, direccion, intensidad, patrones}],
// documentos [{id, titulo, tipo, fecha, valoraciones}], frecuencia_evau.
-- name: vecindario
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
                        ELSE {id: o.id, fecha: o.fecha, resumen: o.resumen, direccion: o.direccion,
                              intensidad: o.intensidad, patrones: patrones} END) AS observaciones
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

// Una fila por código pedido: codigo, nombre (null si no existe), nivel (null si sin dominio
// o inexistente), existe.
-- name: niveles
UNWIND $codigos AS codigo
OPTIONAL MATCH (c:Concepto {codigo: codigo})
OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
RETURN codigo, c.nombre AS nombre, m.nivel AS nivel, c IS NOT NULL AS existe

// Una fila. Columnas: conceptos [{codigo, nombre, nivel}] (solo con dominio registrado),
// ultimas_observaciones [{id, fecha, resumen, direccion, intensidad, conceptos, patrones}]
// (no revertidas, más recientes primero, hasta $max_observaciones), pendientes, bloque_actual.
// Mapea a EstadoAlumna.
-- name: estado_alumna
CALL () {
    OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c:Concepto)
    WITH c, m ORDER BY c.bloque, c.codigo
    RETURN collect(CASE WHEN c IS NULL THEN null
                        ELSE {codigo: c.codigo, nombre: c.nombre, nivel: m.nivel} END) AS conceptos
}
CALL () {
    OPTIONAL MATCH (o:Observacion {revertida: false})
    WITH o ORDER BY o.fecha DESC LIMIT $max_observaciones
    OPTIONAL MATCH (o)-[:SOBRE]->(c:Concepto)
    WITH o, collect(c.codigo) AS conceptos
    OPTIONAL MATCH (o)-[:EVIDENCIA_DE]->(p:PatronDeError)
    WITH o, conceptos, collect(p.codigo) AS patrones
    RETURN collect(CASE WHEN o IS NULL THEN null
                        ELSE {id: o.id, fecha: o.fecha, resumen: o.resumen, direccion: o.direccion,
                              intensidad: o.intensidad, conceptos: conceptos,
                              patrones: patrones} END) AS ultimas_observaciones
}
CALL () {
    OPTIONAL MATCH (p:Propuesta {estado: "pendiente"})
    RETURN count(p) AS pendientes
}
CALL () {
    OPTIONAL MATCH (e:Propuesta {tipo: "estado_curricular", estado: "aprobada"})
    WHERE e.bloque_actual IS NOT NULL
    WITH e ORDER BY e.resuelta_at DESC LIMIT 1
    RETURN e.bloque_actual AS bloque_actual
}
RETURN conceptos, ultimas_observaciones, pendientes, bloque_actual

// Una fila con bloque_actual de la última propuesta estado_curricular aprobada; 0 filas si
// nunca se fijó un bloque.
-- name: bloque_actual
MATCH (p:Propuesta {tipo: "estado_curricular", estado: "aprobada"})
WHERE p.bloque_actual IS NOT NULL
RETURN p.bloque_actual AS bloque_actual
ORDER BY p.resuelta_at DESC
LIMIT 1

// $concepto_codigo puede ser null (todas). Columnas: id, fecha, resumen, direccion,
// intensidad, revertida, conceptos [codigo], patrones [codigo]; más recientes primero.
-- name: historial_observaciones
MATCH (o:Observacion)
WHERE ($incluir_revertidas OR o.revertida = false)
  AND ($concepto_codigo IS NULL OR EXISTS { (o)-[:SOBRE]->(:Concepto {codigo: $concepto_codigo}) })
CALL (o) {
    OPTIONAL MATCH (o)-[:SOBRE]->(c:Concepto)
    RETURN collect(c.codigo) AS conceptos
}
CALL (o) {
    OPTIONAL MATCH (o)-[:EVIDENCIA_DE]->(p:PatronDeError)
    RETURN collect(p.codigo) AS patrones
}
RETURN o.id AS id, o.fecha AS fecha, o.resumen AS resumen, o.direccion AS direccion,
       o.intensidad AS intensidad, o.revertida AS revertida, conceptos, patrones
ORDER BY o.fecha DESC
LIMIT $limite

// Catálogo completo para la búsqueda difusa en Python: codigo, nombre, descripcion, bloque, area.
-- name: todos_conceptos_texto
MATCH (c:Concepto)
RETURN c.codigo AS codigo, c.nombre AS nombre, c.descripcion AS descripcion,
       c.bloque AS bloque, c.area AS area
ORDER BY c.codigo

// $texto: subcadena (sin distinguir mayúsculas) en codigo, nombre o descripcion;
// $concepto_codigo puede ser null. Columnas de PatronResumen: codigo, nombre, descripcion,
// concepto_codigo, severidad.
-- name: buscar_patrones
MATCH (p:PatronDeError)
WHERE ($concepto_codigo IS NULL OR p.concepto_codigo = $concepto_codigo)
  AND (toLower(p.codigo) CONTAINS toLower($texto)
       OR toLower(p.nombre) CONTAINS toLower($texto)
       OR toLower(p.descripcion) CONTAINS toLower($texto))
RETURN p.codigo AS codigo, p.nombre AS nombre, p.descripcion AS descripcion,
       p.concepto_codigo AS concepto_codigo, p.severidad AS severidad
ORDER BY p.severidad DESC, p.codigo
LIMIT $limite

// Solo los códigos que existen: codigo.
-- name: patrones_existentes
MATCH (p:PatronDeError)
WHERE p.codigo IN $codigos
RETURN p.codigo AS codigo

// Solo los códigos de concepto que existen: codigo.
-- name: conceptos_existentes
MATCH (c:Concepto)
WHERE c.codigo IN $codigos
RETURN c.codigo AS codigo

-- name: contar_pendientes
MATCH (p:Propuesta {estado: "pendiente"})
RETURN count(p) AS pendientes

// Una fila: bloque_actual, pendientes, ultima_observacion (fecha de la última no revertida),
// ultimo_codigo / ultimo_nombre / ultimo_nivel (concepto del CambioDominio más reciente y
// su MASTERY_LEVEL actual; null si no hay cambios). Mapea a EstadoLinea.
-- name: estado_linea
CALL () {
    OPTIONAL MATCH (e:Propuesta {tipo: "estado_curricular", estado: "aprobada"})
    WHERE e.bloque_actual IS NOT NULL
    WITH e ORDER BY e.resuelta_at DESC LIMIT 1
    RETURN e.bloque_actual AS bloque_actual
}
CALL () {
    OPTIONAL MATCH (p:Propuesta {estado: "pendiente"})
    RETURN count(p) AS pendientes
}
CALL () {
    OPTIONAL MATCH (o:Observacion {revertida: false})
    RETURN max(o.fecha) AS ultima_observacion
}
CALL () {
    OPTIONAL MATCH (cd:CambioDominio)-[:CAMBIO_DE]->(c:Concepto)
    WITH c, cd ORDER BY cd.created_at DESC, cd.id DESC LIMIT 1
    OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
    RETURN c.codigo AS ultimo_codigo, c.nombre AS ultimo_nombre, m.nivel AS ultimo_nivel
}
RETURN bloque_actual, pendientes, ultima_observacion, ultimo_codigo, ultimo_nombre, ultimo_nivel


// Spec 01 §4.10 sin APOC: el indicador ``pendiente`` se calcula en Python con las propuestas
// pendientes (la nota de la spec lo permite). Una fila por concepto. Columnas: codigo, nombre,
// area, bloque, nivel, observaciones, ultima_observacion, dependientes.
-- name: grafo_panel
MATCH (c:Concepto)
OPTIONAL MATCH (:User {id: $alumna_id})-[m:MASTERY_LEVEL]->(c)
CALL (c) {
    OPTIONAL MATCH (o:Observacion {revertida: false})-[:SOBRE]->(c)
    RETURN count(o) AS observaciones, max(o.fecha) AS ultima_observacion
}
CALL (c) {
    OPTIONAL MATCH (c)-[:PREREQUISITE_OF]->(dep:Concepto)
    RETURN collect(dep.codigo) AS dependientes
}
RETURN c.codigo AS codigo, c.nombre AS nombre, c.area AS area, c.bloque AS bloque,
       m.nivel AS nivel, observaciones, ultima_observacion, dependientes
ORDER BY bloque, codigo
