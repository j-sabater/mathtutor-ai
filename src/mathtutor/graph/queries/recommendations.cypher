-- ============================================================================
-- RECOMMENDATIONS: Generación y consulta de ejercicios recomendados
-- ============================================================================

-- name: link_recommendation
MATCH (c:Concepto {codigo: $concepto_codigo}), (e:Ejercicio {id: $ejercicio_id})
MERGE (c)-[r:RECOMMENDS]->(e)
SET r.razon = $razon,
    r.prioridad = $prioridad,
    r.created_at = datetime()
RETURN r

-- name: get_recommendations_for_alumna
// Ejercicios del banco que la alumna aún no ha intentado, priorizando los que evalúan
// como concepto principal sus conceptos débiles y, después, menor mastery y dificultad.
MATCH (u:User {id: $alumna_id})
MATCH (e:Ejercicio)-[:TESTS {es_principal: true}]->(c:Concepto)
WHERE NOT (u)<-[:MADE_BY]-(:Intento)<-[:HAS_ATTEMPT]-(e)
OPTIONAL MATCH (u)-[m:MASTERY_LEVEL]->(c)
WITH e, c, coalesce(m.nivel, 0.0) AS mastery
RETURN e, c.codigo AS concepto_origen, mastery
ORDER BY CASE WHEN c.codigo IN $weak_conceptos THEN 0 ELSE 1 END, mastery ASC,
         e.dificultad ASC, e.id ASC
LIMIT $limit

-- name: get_recommendations_for_concepto
MATCH (c:Concepto {codigo: $concepto_codigo})-[r:RECOMMENDS]->(e:Ejercicio)
RETURN e, r.razon AS razon, r.prioridad AS prioridad
ORDER BY r.prioridad ASC
LIMIT $limit

-- name: get_student_profile
// Perfil para recomendación: mastery por concepto, errores de los últimos 30 días y
// racha = intentos con puntuación >= 7.0 en los últimos 7 días.
MATCH (u:User {id: $alumna_id})
CALL (u) {
    OPTIONAL MATCH (u)-[m:MASTERY_LEVEL]->(c:Concepto)
    RETURN collect(CASE WHEN c IS NULL THEN null
                        ELSE {codigo: c.codigo, nivel: m.nivel} END) AS mastery_data
}
CALL (u) {
    OPTIONAL MATCH (u)<-[:MADE_BY]-(i:Intento)-[he:HAS_ERROR]->(p:PatronDeError)
    WHERE i.created_at >= datetime() - duration({days: 30})
    RETURN collect(CASE WHEN p IS NULL THEN null
                        ELSE {codigo: p.codigo, nombre: p.nombre, severidad: p.severidad,
                              paso: he.paso, confianza: he.confianza} END) AS errores_recientes
}
RETURN u.id AS alumna_id,
       mastery_data,
       errores_recientes,
       COUNT {
           (u)<-[:MADE_BY]-(i2:Intento)
           WHERE i2.puntuacion >= 7.0 AND i2.created_at >= datetime() - duration({days: 7})
       } AS racha_aciertos

-- name: delete_recommendation
MATCH (c:Concepto {codigo: $concepto_codigo})-[r:RECOMMENDS]->(e:Ejercicio {id: $ejercicio_id})
DELETE r