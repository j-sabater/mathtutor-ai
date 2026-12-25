// Documentos generados y valoraciones (spec 01 §2.1.11-12, §2.2). Todo va con $params: el LLM
// influye en títulos y contenidos, nunca se interpola texto en el Cypher.
// Las escrituras de create_documento se ejecutan en UNA transacción desde el repositorio.

// Columnas de lectura de un documento (get_documento): id, tipo, titulo, version, archivos_json,
// raiz_documentos, plantilla_version, prompt_version, verificacion_json, encargo_json (null en los
// documentos anteriores a guardarlo), created_at,
// conversacion_id, version_de, conceptos, patrones, ejercicios_ids,
// valoraciones [{id, positiva, motivo, comentario, created_at}] (más antigua primero).
-- name: get_documento
MATCH (d:Documento {id: $id})
OPTIONAL MATCH (conv:Conversacion)-[:GENERO]->(d)
OPTIONAL MATCH (d)-[:VERSION_DE]->(prev:Documento)
CALL (d) {
    OPTIONAL MATCH (d)-[:TRABAJA]->(c:Concepto)
    WITH c ORDER BY c.codigo
    RETURN collect(c.codigo) AS conceptos
}
CALL (d) {
    OPTIONAL MATCH (d)-[:ABORDA]->(p:PatronDeError)
    WITH p ORDER BY p.codigo
    RETURN collect(p.codigo) AS patrones
}
CALL (d) {
    OPTIONAL MATCH (d)-[r:CONTIENE]->(e:Ejercicio)
    WITH r, e ORDER BY r.orden
    RETURN collect(e.id) AS ejercicios_ids
}
CALL (d) {
    OPTIONAL MATCH (v:Valoracion)-[:DE]->(d)
    WITH v ORDER BY v.created_at, v.id
    RETURN collect(CASE WHEN v IS NULL THEN null
                        ELSE {id: v.id, positiva: v.positiva, motivo: v.motivo,
                              comentario: v.comentario, created_at: v.created_at} END) AS valoraciones
}
RETURN d.id AS id, d.tipo AS tipo, d.titulo AS titulo, d.version AS version,
       d.archivos_json AS archivos_json, d.raiz_documentos AS raiz_documentos,
       d.plantilla_version AS plantilla_version, d.prompt_version AS prompt_version,
       d.verificacion_json AS verificacion_json, d.encargo_json AS encargo_json,
       d.created_at AS created_at, conv.id AS conversacion_id, prev.id AS version_de,
       conceptos, patrones, ejercicios_ids, valoraciones

// $tipo, $texto y $conversacion_id pueden ser null (sin filtro). $conversacion_id deja solo los
// documentos que generó esa conversación (:GENERO), para restaurar sus tarjetas (spec 05 §8.2).
// $tipo y $texto pueden ser null (sin filtro). $texto se busca con CONTAINS, en minúsculas, sobre
// el título y sobre el código y el nombre de los conceptos (:TRABAJA): nunca como regex ni como
// consulta de texto completo. Columnas: id, titulo, tipo, version, fecha, archivos_json,
// conceptos [{codigo, nombre}] (por código), valoraciones [{positiva, motivo}]; más recientes
// primero, hasta $limite.
-- name: list_documentos
MATCH (d:Documento)
WHERE ($tipo IS NULL OR d.tipo = $tipo)
  AND ($conversacion_id IS NULL
       OR EXISTS { MATCH (:Conversacion {id: $conversacion_id})-[:GENERO]->(d) })
  AND ($texto IS NULL
       OR toLower(d.titulo) CONTAINS toLower($texto)
       OR EXISTS {
           MATCH (d)-[:TRABAJA]->(c:Concepto)
           WHERE toLower(c.codigo) CONTAINS toLower($texto)
              OR toLower(coalesce(c.nombre, "")) CONTAINS toLower($texto)
       })
WITH d ORDER BY d.created_at DESC, d.id DESC LIMIT $limite
CALL (d) {
    OPTIONAL MATCH (d)-[:TRABAJA]->(c:Concepto)
    WITH c ORDER BY c.codigo
    RETURN collect(CASE WHEN c IS NULL THEN null
                        ELSE {codigo: c.codigo, nombre: coalesce(c.nombre, c.codigo)} END) AS conceptos
}
CALL (d) {
    OPTIONAL MATCH (v:Valoracion)-[:DE]->(d)
    WITH v ORDER BY v.created_at, v.id
    RETURN collect(CASE WHEN v IS NULL THEN null
                        ELSE {positiva: v.positiva, motivo: v.motivo} END) AS valoraciones
}
RETURN d.id AS id, d.titulo AS titulo, d.tipo AS tipo, d.version AS version,
       d.created_at AS fecha, d.archivos_json AS archivos_json,
       d.verificacion_json AS verificacion_json, conceptos, valoraciones
ORDER BY fecha DESC, id DESC

// Documentos de la app cuya raíz es $raiz, con sus archivos (mover la carpeta, R26). Columnas:
// id, archivos_json.
-- name: documentos_en_raiz
MATCH (d:Documento {raiz_documentos: $raiz})
RETURN d.id AS id, d.archivos_json AS archivos_json
ORDER BY id

// Sus PDFs se movieron a $nueva: cambia raiz_documentos SOLO en los documentos $ids (R25, R26).
// Una única sentencia: o se actualizan todos o ninguno. Devuelve cuántos se actualizaron.
-- name: actualizar_raiz_documentos
UNWIND $ids AS id
MATCH (d:Documento {id: id})
SET d.raiz_documentos = $nueva
RETURN count(d) AS n

// Crea el nodo y :GENERO; devuelve id y created_at (fijado por la BD). Sin filas: la conversación no existe.
-- name: crear_documento
MATCH (conv:Conversacion {id: $conversacion_id})
CREATE (d:Documento {id: $id, tipo: $tipo, titulo: $titulo, version: $version,
                     archivos_json: $archivos_json, raiz_documentos: $raiz_documentos,
                     plantilla_version: $plantilla_version, prompt_version: $prompt_version,
                     verificacion_json: $verificacion_json, encargo_json: $encargo_json,
                     created_at: datetime()})
CREATE (conv)-[:GENERO]->(d)
RETURN d.id AS id, d.created_at AS created_at

// Sin filas: la versión anterior no existe.
-- name: enlazar_version
MATCH (d:Documento {id: $id})
MATCH (prev:Documento {id: $version_de})
CREATE (d)-[:VERSION_DE]->(prev)
RETURN prev.id AS id

// Devuelve los códigos que existen; el repositorio compara con los pedidos.
-- name: enlazar_conceptos
MATCH (d:Documento {id: $id})
UNWIND $codigos AS codigo
MATCH (c:Concepto {codigo: codigo})
MERGE (d)-[:TRABAJA]->(c)
RETURN c.codigo AS codigo

-- name: enlazar_patrones
MATCH (d:Documento {id: $id})
UNWIND $codigos AS codigo
MATCH (p:PatronDeError {codigo: codigo})
MERGE (d)-[:ABORDA]->(p)
RETURN p.codigo AS codigo

// Ejercicio generado y verificado (RN-10): fuente y verificado son constantes, no parámetros.
// Los enlaces :TESTS se crean con ejercicios.link_concepto.
-- name: crear_ejercicio
MATCH (d:Documento {id: $id})
CREATE (e:Ejercicio {id: $ejercicio_id, enunciado_latex: $enunciado_latex,
                     enunciado_texto: $enunciado_texto, tipo: $tipo, dificultad: $dificultad,
                     tiempo_estimado: $tiempo_estimado, fuente: "generado",
                     metadata_json: $metadata_json, area: "analisis", verificado: true,
                     solucion_canonica_latex: $solucion_canonica_latex,
                     expresion_principal_latex: $expresion_principal_latex,
                     pasos_solucion: $pasos_solucion, fuera_de_alcance_v1: false,
                     created_at: datetime(), updated_at: datetime()})
CREATE (d)-[:CONTIENE {orden: $orden}]->(e)
RETURN e.id AS id

-- name: crear_valoracion
MATCH (d:Documento {id: $documento_id})
CREATE (v:Valoracion {id: $id, positiva: $positiva, motivo: $motivo,
                      comentario: $comentario, created_at: datetime()})
CREATE (v)-[:DE]->(d)
RETURN v.id AS id, v.positiva AS positiva, v.motivo AS motivo,
       v.comentario AS comentario, v.created_at AS created_at

// Referencias de un concepto: ejercicios que no son generados (spec 03 §A9). Columnas de un
// Ejercicio: id, enunciado_latex, enunciado_texto, tipo, dificultad, tiempo_estimado, fuente,
// metadata_json, solucion_canonica_latex, pasos_solucion, created_at, updated_at.
-- name: referencias
MATCH (e:Ejercicio)-[:TESTS]->(:Concepto {codigo: $codigo})
WHERE e.fuente <> "generado"
WITH DISTINCT e ORDER BY e.fuente, e.id LIMIT $n
RETURN e.id AS id, e.enunciado_latex AS enunciado_latex, e.enunciado_texto AS enunciado_texto,
       e.tipo AS tipo, e.dificultad AS dificultad, e.tiempo_estimado AS tiempo_estimado,
       e.fuente AS fuente, e.metadata_json AS metadata_json,
       e.solucion_canonica_latex AS solucion_canonica_latex,
       e.pasos_solucion AS pasos_solucion, e.created_at AS created_at,
       e.updated_at AS updated_at
