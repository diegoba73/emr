-- Verificación previa (SOLO LECTURA, solo conteos, sin datos de pacientes).
-- Inventario de ambos modelos de internación y conflictos que impedirían
-- crear los índices únicos parciales de apply_unicidad_internacion.sql.
-- Uso: psql -At -f scripts/internacion/precheck_unicidad_internacion.sql

SELECT 'legacy_hc_internacion_total', count(*) FROM historias_clinicas_internacion
UNION ALL
SELECT 'legacy_hc_internacion_activas', count(*) FROM historias_clinicas_internacion WHERE estado = 'ACTIVA'
UNION ALL
SELECT 'legacy_catalogos_cama_total', count(*) FROM catalogos_camainternacion
UNION ALL
SELECT 'legacy_catalogos_area_total', count(*) FROM catalogos_areainternacion
UNION ALL
SELECT 'operativa_internacion_total', count(*) FROM internacion_internacion
UNION ALL
SELECT 'operativa_internacion_activas', count(*) FROM internacion_internacion WHERE activo
UNION ALL
SELECT 'operativa_cama_total', count(*) FROM internacion_cama
UNION ALL
-- Debe ser 0 para crear uniq_internacion_cama_activa.
SELECT 'conflicto_camas_con_2+_activas', count(*) FROM (
    SELECT cama_id FROM internacion_internacion WHERE activo GROUP BY cama_id HAVING count(*) > 1
) c
UNION ALL
-- Debe ser 0 para crear uniq_internacion_paciente_activa.
SELECT 'conflicto_pacientes_con_2+_activas', count(*) FROM (
    SELECT paciente_id FROM internacion_internacion WHERE activo GROUP BY paciente_id HAVING count(*) > 1
) p
UNION ALL
-- Informativo: camas OCUPADA sin internación activa o activas en cama no OCUPADA.
SELECT 'inconsistencia_cama_ocupada_sin_activa', count(*) FROM internacion_cama c
    WHERE c.estado = 'OCUPADA'
      AND NOT EXISTS (SELECT 1 FROM internacion_internacion i WHERE i.cama_id = c.id AND i.activo)
UNION ALL
SELECT 'inconsistencia_activa_en_cama_no_ocupada', count(*) FROM internacion_internacion i
    JOIN internacion_cama c ON c.id = i.cama_id
    WHERE i.activo AND c.estado <> 'OCUPADA'
UNION ALL
-- Informativo: números de internación repetidos entre ambas tablas (no comparten secuencia).
SELECT 'numero_internacion_repetido_entre_modelos', count(*) FROM historias_clinicas_internacion h
    JOIN internacion_internacion i ON i.numero_internacion = h.numero_internacion;
