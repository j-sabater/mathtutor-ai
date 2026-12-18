-- ============================================================================
-- EJERCICIOS: escrituras idempotentes del seed
-- ============================================================================

-- name: upsert
MERGE (e:Ejercicio {id: $id})
ON CREATE SET e.created_at = datetime()
SET e.enunciado_latex = $enunciado_latex,
    e.enunciado_texto = $enunciado_texto,
    e.tipo = $tipo,
    e.dificultad = $dificultad,
    e.tiempo_estimado = $tiempo_estimado,
    e.fuente = $fuente,
    e.metadata_json = $metadata_json,
    e.solucion_canonica_latex = $solucion_canonica_latex,
    e.pasos_solucion = $pasos_solucion,
    e.area = coalesce(e.area, "analisis"),
    e.verificado = coalesce(e.verificado, true),
    e.fuera_de_alcance_v1 = coalesce(e.fuera_de_alcance_v1, false),
    e.updated_at = datetime()
WITH e
OPTIONAL MATCH (e)-[old:TESTS]->(:Concepto)
DELETE old
RETURN DISTINCT e

-- name: link_concepto
MATCH (e:Ejercicio {id: $ejercicio_id}), (c:Concepto {codigo: $concepto_codigo})
MERGE (e)-[t:TESTS]->(c)
SET t.peso = $peso, t.es_principal = $es_principal
RETURN t
