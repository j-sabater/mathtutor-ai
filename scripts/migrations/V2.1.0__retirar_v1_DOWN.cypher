// ============================================================================
// ROLLBACK MIGRACIÓN V2.1.0: recrea las constraints e índices v1 retirados.
// ============================================================================

CREATE CONSTRAINT intento_id_unique    IF NOT EXISTS FOR (i:Intento)       REQUIRE i.id IS UNIQUE;
CREATE CONSTRAINT sesion_id_unique     IF NOT EXISTS FOR (s:SesionEstudio) REQUIRE s.id IS UNIQUE;
CREATE INDEX intento_alumna_estado_idx IF NOT EXISTS FOR (i:Intento)       ON (i.alumna_id, i.estado);
CREATE INDEX intento_ejercicio_idx     IF NOT EXISTS FOR (i:Intento)       ON (i.ejercicio_id);
CREATE INDEX recommends_prioridad_idx  IF NOT EXISTS FOR ()-[r:RECOMMENDS]-() ON (r.prioridad);
MATCH (m:_Migration {version: "2.1.0"}) DELETE m;
