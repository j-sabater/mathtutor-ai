// ============================================================================
// ROLLBACK MIGRACIÓN V2.0.0: Copiloto del tutor
// Elimina constraints e índices v2. Las propiedades añadidas (area, verificado,
// fuera_de_alcance_v1, pasos_solucion) se dejan en su sitio: son inocuas para v1.
// ============================================================================

DROP INDEX propuesta_estado_idx     IF EXISTS;
DROP INDEX observacion_fecha_idx    IF EXISTS;
DROP INDEX documento_tipo_fecha_idx IF EXISTS;
DROP INDEX ejercicio_fuente_idx     IF EXISTS;
DROP INDEX conversacion_estado_idx  IF EXISTS;

DROP CONSTRAINT conversacion_id_unique IF EXISTS;
DROP CONSTRAINT propuesta_id_unique    IF EXISTS;
DROP CONSTRAINT observacion_id_unique  IF EXISTS;
DROP CONSTRAINT cambio_id_unique       IF EXISTS;
DROP CONSTRAINT documento_id_unique    IF EXISTS;
DROP CONSTRAINT valoracion_id_unique   IF EXISTS;
DROP CONSTRAINT importacion_id_unique  IF EXISTS;
DROP CONSTRAINT importacion_sha_unique IF EXISTS;

// Olvida la migración para que apply_migrations la vuelva a aplicar (marcador actual y antiguo).
MATCH (m:_Migration {version: "2.0.0"}) DELETE m;
MATCH (m:Migration {version: "2.0.0"}) DELETE m;
