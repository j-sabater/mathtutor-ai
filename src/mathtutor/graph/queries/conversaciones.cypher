// Conversaciones del tutor (spec 01 §2.1.7). Columnas de salida comunes:
// id, titulo, estado, created_at, updated_at  (mapean a domain.memory.Conversacion).

-- name: create_conversacion
CREATE (c:Conversacion {id: $id, titulo: $titulo, estado: "activa",
                        created_at: datetime(), updated_at: datetime()})
RETURN c.id AS id, c.titulo AS titulo, c.estado AS estado,
       c.created_at AS created_at, c.updated_at AS updated_at

-- name: get_conversacion
MATCH (c:Conversacion {id: $id})
RETURN c.id AS id, c.titulo AS titulo, c.estado AS estado,
       c.created_at AS created_at, c.updated_at AS updated_at

-- name: list_conversaciones
MATCH (c:Conversacion)
WHERE $incluir_archivadas OR c.estado = "activa"
RETURN c.id AS id, c.titulo AS titulo, c.estado AS estado,
       c.created_at AS created_at, c.updated_at AS updated_at
ORDER BY c.updated_at DESC, c.id DESC

// $titulo y $estado pueden ser null: se conserva el valor actual.
-- name: update_conversacion
MATCH (c:Conversacion {id: $id})
SET c.titulo = coalesce($titulo, c.titulo),
    c.estado = coalesce($estado, c.estado),
    c.updated_at = datetime()
RETURN c.id AS id, c.titulo AS titulo, c.estado AS estado,
       c.created_at AS created_at, c.updated_at AS updated_at

-- name: touch_conversacion
MATCH (c:Conversacion {id: $id})
SET c.updated_at = datetime()
RETURN c.id AS id
