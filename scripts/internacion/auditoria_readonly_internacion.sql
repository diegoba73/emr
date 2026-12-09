-- Auditoría de SOLO LECTURA para PostgreSQL de producción.
-- Detecta duplicados, inconsistencias de cama/episodio y dependencias del
-- sistema legacy de internaciones (historias_clinicas_internacion +
-- catalogos_camainternacion / catalogos_areainternacion).
--
-- No escribe nada:
--   * la sesión se fuerza a solo lectura y todo corre en BEGIN READ ONLY ... ROLLBACK;
--   * cualquier INSERT/UPDATE/DELETE/DDL fallaría con "read-only transaction".
-- Salida: conteos e ids internos. No imprime nombres, DNI ni texto clínico.
--
-- Uso (desde el host de producción, ver PROCEDIMIENTO_SQL_INTERNACION.md):
--   psql -X -v ON_ERROR_STOP=1 -P pager=off -f auditoria_readonly_internacion.sql > auditoria_$(date +%F).txt
--
-- Interpretación: toda fila con conteo > 0 en las secciones 3 a 8 es un caso a
-- revisar clínicamente. No corregir datos automáticamente.

SET default_transaction_read_only = on;
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';

\echo '=== 0. Contexto ==='
SELECT now() AS ejecutado_en, current_database() AS base, current_user AS usuario,
       current_setting('transaction_read_only') AS solo_lectura;

\echo '=== 1. Inventario: legacy vs operativo ==='
SELECT 'legacy_hc_internacion' AS tabla, estado AS clave, count(*) AS cantidad
  FROM historias_clinicas_internacion GROUP BY estado
UNION ALL
SELECT 'legacy_catalogos_cama', estado || CASE WHEN activa THEN '' ELSE ' (inactiva)' END, count(*)
  FROM catalogos_camainternacion GROUP BY estado, activa
UNION ALL
SELECT 'legacy_catalogos_area', CASE WHEN activo THEN 'activa' ELSE 'inactiva' END, count(*)
  FROM catalogos_areainternacion GROUP BY activo
UNION ALL
SELECT 'operativa_internacion', CASE WHEN activo THEN 'activa' ELSE 'alta' END, count(*)
  FROM internacion_internacion GROUP BY activo
UNION ALL
SELECT 'operativa_cama', estado || CASE WHEN activo THEN '' ELSE ' (retirada)' END, count(*)
  FROM internacion_cama GROUP BY estado, activo
ORDER BY 1, 2;

\echo '--- 1b. Última escritura en legacy (si es reciente, alguien sigue usando /api/internaciones/) ---'
SELECT min(fecha_registro) AS primer_registro, max(fecha_registro) AS ultimo_registro,
       max(ultima_actualizacion) AS ultima_actualizacion, count(*) AS total
  FROM historias_clinicas_internacion;

\echo '=== 2. Dependencias de base sobre tablas legacy ==='
\echo '--- 2a. Claves foráneas que apuntan a tablas legacy ---'
SELECT con.conrelid::regclass AS tabla_origen, con.conname AS restriccion,
       con.confrelid::regclass AS tabla_legacy
  FROM pg_constraint con
 WHERE con.contype = 'f'
   AND con.confrelid IN ('historias_clinicas_internacion'::regclass,
                         'catalogos_camainternacion'::regclass,
                         'catalogos_areainternacion'::regclass)
 ORDER BY 3, 1;

\echo '--- 2b. Vistas, funciones o triggers que mencionan tablas legacy ---'
SELECT 'vista' AS tipo, schemaname || '.' || viewname AS objeto
  FROM pg_views
 WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
   AND definition ~* '(historias_clinicas_internacion|catalogos_camainternacion|catalogos_areainternacion)'
UNION ALL
SELECT 'funcion', n.nspname || '.' || p.proname
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND p.prosrc ~* '(historias_clinicas_internacion|catalogos_camainternacion|catalogos_areainternacion)'
UNION ALL
SELECT 'trigger', tgrelid::regclass || '.' || tgname
  FROM pg_trigger
 WHERE NOT tgisinternal
   AND tgrelid IN ('historias_clinicas_internacion'::regclass,
                   'catalogos_camainternacion'::regclass,
                   'catalogos_areainternacion'::regclass);

\echo '--- 2c. Pacientes con datos solo en legacy (se perderían de la vista operativa al retirar legacy) ---'
SELECT count(DISTINCT h.paciente_id) AS pacientes_solo_legacy
  FROM historias_clinicas_internacion h
 WHERE NOT EXISTS (SELECT 1 FROM internacion_internacion i WHERE i.paciente_id = h.paciente_id);

\echo '--- 2d. Pacientes con internación ACTIVA en ambos sistemas a la vez ---'
SELECT h.paciente_id, h.id AS legacy_id, i.id AS operativa_id
  FROM historias_clinicas_internacion h
  JOIN internacion_internacion i ON i.paciente_id = h.paciente_id AND i.activo
 WHERE h.estado = 'ACTIVA'
 ORDER BY 1;

\echo '--- 2e. Números de internación repetidos entre ambos sistemas ---'
SELECT h.numero_internacion, h.id AS legacy_id, i.id AS operativa_id
  FROM historias_clinicas_internacion h
  JOIN internacion_internacion i ON i.numero_internacion = h.numero_internacion
 ORDER BY 1;

\echo '=== 3. Duplicados en el sistema operativo (bloquean los índices únicos) ==='
\echo '--- 3a. Camas con 2+ internaciones activas ---'
SELECT cama_id, count(*) AS activas, array_agg(id ORDER BY id) AS internacion_ids
  FROM internacion_internacion WHERE activo
 GROUP BY cama_id HAVING count(*) > 1 ORDER BY cama_id;

\echo '--- 3b. Pacientes con 2+ internaciones activas ---'
SELECT paciente_id, count(*) AS activas, array_agg(id ORDER BY id) AS internacion_ids
  FROM internacion_internacion WHERE activo
 GROUP BY paciente_id HAVING count(*) > 1 ORDER BY paciente_id;

\echo '--- 3c. Índices únicos parciales ya presentes (y si son válidos) ---'
SELECT c.relname AS indice, x.indisvalid AS valido, x.indisready AS listo
  FROM pg_class c JOIN pg_index x ON x.indexrelid = c.oid
 WHERE c.relname IN ('uniq_internacion_cama_activa', 'uniq_internacion_paciente_activa');

\echo '=== 4. Inconsistencias cama/episodio (operativo) ==='
SELECT 'cama_ocupada_sin_internacion_activa' AS chequeo, count(*) AS casos,
       (array_agg(c.id ORDER BY c.id))[1:50] AS ids_muestra
  FROM internacion_cama c
 WHERE c.estado = 'OCUPADA'
   AND NOT EXISTS (SELECT 1 FROM internacion_internacion i WHERE i.cama_id = c.id AND i.activo)
UNION ALL
SELECT 'internacion_activa_en_cama_no_ocupada', count(*), (array_agg(i.id ORDER BY i.id))[1:50]
  FROM internacion_internacion i JOIN internacion_cama c ON c.id = i.cama_id
 WHERE i.activo AND c.estado <> 'OCUPADA'
UNION ALL
SELECT 'internacion_activa_en_cama_o_sector_retirado', count(*), (array_agg(i.id ORDER BY i.id))[1:50]
  FROM internacion_internacion i
  JOIN internacion_cama c ON c.id = i.cama_id
  JOIN internacion_sector s ON s.id = c.sector_id
 WHERE i.activo AND (NOT c.activo OR NOT s.activo)
UNION ALL
SELECT 'activa_con_fecha_alta', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion WHERE activo AND fecha_alta IS NOT NULL
UNION ALL
SELECT 'alta_sin_fecha_alta', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion WHERE NOT activo AND fecha_alta IS NULL
UNION ALL
SELECT 'fecha_alta_anterior_a_ingreso', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion WHERE fecha_alta < fecha_ingreso
UNION ALL
SELECT 'sin_numero_internacion', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion WHERE numero_internacion IS NULL OR numero_internacion = ''
UNION ALL
SELECT 'alta_sin_diagnostico_egreso', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion
 WHERE NOT activo AND coalesce(btrim(diagnostico_egreso), '') = ''
UNION ALL
SELECT 'dieta_fk_y_texto_a_la_vez', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM internacion_internacion
 WHERE tipo_dieta_id IS NOT NULL AND coalesce(btrim(dieta_texto), '') <> '';

\echo '=== 5. Atenciones vinculadas a internación ==='
SELECT 'contexto_internacion_sin_internacion' AS chequeo, count(*) AS casos,
       (array_agg(id ORDER BY id))[1:50] AS ids_muestra
  FROM turnos_atencion WHERE contexto_atencion = 'INTERNACION' AND internacion_id IS NULL
UNION ALL
SELECT 'internacion_con_contexto_distinto', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM turnos_atencion WHERE internacion_id IS NOT NULL AND contexto_atencion <> 'INTERNACION'
UNION ALL
SELECT 'paciente_distinto_al_de_la_internacion', count(*), (array_agg(a.id ORDER BY a.id))[1:50]
  FROM turnos_atencion a JOIN internacion_internacion i ON i.id = a.internacion_id
 WHERE a.paciente_id <> i.paciente_id
UNION ALL
SELECT 'atencion_abierta_de_internacion_dada_de_alta', count(*), (array_agg(a.id ORDER BY a.id))[1:50]
  FROM turnos_atencion a JOIN internacion_internacion i ON i.id = a.internacion_id
 WHERE NOT i.activo AND a.estado_clinico = 'ABIERTA'
UNION ALL
SELECT 'internacion_con_turno', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM turnos_atencion WHERE contexto_atencion = 'INTERNACION' AND turno_id IS NOT NULL;

\echo '=== 6. Inconsistencias del sistema legacy ==='
SELECT 'legacy_activa_con_fecha_alta' AS chequeo, count(*) AS casos,
       (array_agg(id ORDER BY id))[1:50] AS ids_muestra
  FROM historias_clinicas_internacion WHERE estado = 'ACTIVA' AND fecha_alta IS NOT NULL
UNION ALL
SELECT 'legacy_cerrada_sin_fecha_alta', count(*), (array_agg(id ORDER BY id))[1:50]
  FROM historias_clinicas_internacion WHERE estado <> 'ACTIVA' AND fecha_alta IS NULL
UNION ALL
SELECT 'legacy_cama_con_2+_activas', count(*), (array_agg(cama_id ORDER BY cama_id))[1:50]
  FROM (SELECT cama_id FROM historias_clinicas_internacion WHERE estado = 'ACTIVA'
         GROUP BY cama_id HAVING count(*) > 1) d
UNION ALL
SELECT 'legacy_paciente_con_2+_activas', count(*), (array_agg(paciente_id ORDER BY paciente_id))[1:50]
  FROM (SELECT paciente_id FROM historias_clinicas_internacion WHERE estado = 'ACTIVA'
         GROUP BY paciente_id HAVING count(*) > 1) d
UNION ALL
SELECT 'legacy_cama_ocupada_sin_activa', count(*), (array_agg(c.id ORDER BY c.id))[1:50]
  FROM catalogos_camainternacion c
 WHERE c.estado = 'OCUPADA'
   AND NOT EXISTS (SELECT 1 FROM historias_clinicas_internacion h
                    WHERE h.cama_id = c.id AND h.estado = 'ACTIVA')
UNION ALL
SELECT 'legacy_activa_en_cama_no_ocupada', count(*), (array_agg(h.id ORDER BY h.id))[1:50]
  FROM historias_clinicas_internacion h JOIN catalogos_camainternacion c ON c.id = h.cama_id
 WHERE h.estado = 'ACTIVA' AND c.estado <> 'OCUPADA';

\echo '=== 7. Pacientes posiblemente duplicados (solo ids) ==='
\echo '--- 7a. DNI iguales al normalizar (sin puntos/espacios/guiones, mayúsculas, sin ceros a la izquierda) ---'
SELECT count(*) AS grupos, coalesce(sum(n), 0) AS pacientes,
       (array_agg(ids ORDER BY ids))[1:30] AS grupos_muestra
  FROM (SELECT count(*) AS n, array_agg(id ORDER BY id)::text AS ids
          FROM pacientes_paciente
         WHERE regexp_replace(upper(dni), '[^0-9A-Z]', '', 'g') <> ''
         GROUP BY ltrim(regexp_replace(upper(dni), '[^0-9A-Z]', '', 'g'), '0')
        HAVING count(*) > 1) g;

\echo '--- 7b. Mismo apellido + nombre + fecha de nacimiento ---'
SELECT count(*) AS grupos, coalesce(sum(n), 0) AS pacientes,
       (array_agg(ids ORDER BY ids))[1:30] AS grupos_muestra
  FROM (SELECT count(*) AS n, array_agg(id ORDER BY id)::text AS ids
          FROM pacientes_paciente
         WHERE fecha_nacimiento IS NOT NULL
         GROUP BY upper(btrim(apellido)), upper(btrim(nombre)), fecha_nacimiento
        HAVING count(*) > 1) g;

\echo '=== 8. Proyección HC de consultas ==='
SELECT 'consulta_hc_repetida_por_turno' AS chequeo, count(*) AS casos,
       (array_agg(turno_id ORDER BY turno_id))[1:50] AS turno_ids_muestra
  FROM (SELECT turno_id FROM historias_clinicas_consulta
         WHERE turno_id IS NOT NULL GROUP BY turno_id HAVING count(*) > 1) d;

ROLLBACK;
