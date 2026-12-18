// ============================================================================
// MIGRACIÓN V2.1.0: Retirada del flujo v1 foto → OCR → corrección (spec 01 §9)
// Elimina las constraints e índices de Intento, SesionEstudio y :RECOMMENDS.
// No borra datos: los nodos v1 que existan quedan huérfanos e inocuos.
// Rollback: V2.1.0__retirar_v1_DOWN.cypher
// ============================================================================

DROP CONSTRAINT intento_id_unique      IF EXISTS;
DROP CONSTRAINT sesion_id_unique       IF EXISTS;
DROP INDEX intento_alumna_estado_idx   IF EXISTS;
DROP INDEX intento_ejercicio_idx       IF EXISTS;
DROP INDEX recommends_prioridad_idx    IF EXISTS;
