// ============================================================================
// MIGRACIÓN V2.0.0: Copiloto del tutor (spec 01 §2.1.7-2.1.13, §3, §10.1)
// Rollback: V2.0.0__copiloto_DOWN.cypher
// ============================================================================

// ── Unique Constraints v2 ─────────────────────────────────────────────
CREATE CONSTRAINT conversacion_id_unique IF NOT EXISTS FOR (c:Conversacion)  REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT propuesta_id_unique    IF NOT EXISTS FOR (p:Propuesta)     REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT observacion_id_unique  IF NOT EXISTS FOR (o:Observacion)   REQUIRE o.id IS UNIQUE;
CREATE CONSTRAINT cambio_id_unique       IF NOT EXISTS FOR (c:CambioDominio) REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT documento_id_unique    IF NOT EXISTS FOR (d:Documento)     REQUIRE d.id IS UNIQUE;
CREATE CONSTRAINT valoracion_id_unique   IF NOT EXISTS FOR (v:Valoracion)    REQUIRE v.id IS UNIQUE;
CREATE CONSTRAINT importacion_id_unique  IF NOT EXISTS FOR (i:Importacion)   REQUIRE i.id IS UNIQUE;
CREATE CONSTRAINT importacion_sha_unique IF NOT EXISTS FOR (i:Importacion)   REQUIRE i.sha256 IS UNIQUE;

// ── Índices v2 ────────────────────────────────────────────────────────
CREATE INDEX propuesta_estado_idx     IF NOT EXISTS FOR (p:Propuesta)    ON (p.estado);
CREATE INDEX observacion_fecha_idx    IF NOT EXISTS FOR (o:Observacion)  ON (o.fecha);
CREATE INDEX documento_tipo_fecha_idx IF NOT EXISTS FOR (d:Documento)    ON (d.tipo, d.created_at);
CREATE INDEX ejercicio_fuente_idx     IF NOT EXISTS FOR (e:Ejercicio)    ON (e.fuente, e.anio);
CREATE INDEX conversacion_estado_idx  IF NOT EXISTS FOR (c:Conversacion) ON (c.estado, c.updated_at);

// ── Valores por defecto sobre nodos v1 existentes (spec 01 §10.1) ─────
MATCH (c:Concepto) WHERE c.area IS NULL SET c.area = "analisis";
MATCH (e:Ejercicio) WHERE e.area IS NULL SET e.area = "analisis";
MATCH (e:Ejercicio) WHERE e.verificado IS NULL SET e.verificado = true;
MATCH (e:Ejercicio) WHERE e.fuera_de_alcance_v1 IS NULL SET e.fuera_de_alcance_v1 = false;
MATCH (e:Ejercicio) WHERE e.pasos_solucion IS NULL SET e.pasos_solucion = [];
