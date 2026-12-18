-- ============================================================================
-- USUARIOS: alta idempotente (MVP single-user)
-- ============================================================================

-- name: upsert
MERGE (u:User {id: $id})
ON CREATE SET u.created_at = datetime()
SET u.nombre = $nombre,
    u.email = $email,
    u.rol = $rol
RETURN u
