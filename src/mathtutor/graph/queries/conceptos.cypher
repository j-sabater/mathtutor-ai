-- ============================================================================
-- CONCEPTOS: escrituras idempotentes del seed
-- ============================================================================

-- name: upsert
MERGE (c:Concepto {codigo: $codigo})
ON CREATE SET c.id = $id, c.created_at = datetime()
SET c.nombre = $nombre,
    c.bloque = $bloque,
    c.nivel = $nivel,
    c.descripcion = $descripcion,
    c.latex_definicion = $latex_definicion,
    c.prerequisitos_codigos = $prerequisitos_codigos,
    c.area = coalesce(c.area, "analisis"),
    c.updated_at = datetime()
RETURN c

-- name: add_prerequisite
MATCH (a:Concepto {codigo: $from_codigo}), (b:Concepto {codigo: $to_codigo})
MERGE (a)-[r:PREREQUISITE_OF]->(b)
SET r.tipo = $tipo, r.peso = $peso
RETURN r
