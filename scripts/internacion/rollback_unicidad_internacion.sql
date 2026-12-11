-- Reversión de apply_unicidad_internacion.sql. No altera datos: solo quita índices.
-- También limpia índices INVALID que deja un CREATE INDEX CONCURRENTLY fallido.
-- Ejecutar fuera de una transacción (nunca con -1 / --single-transaction):
--   psql -X -v ON_ERROR_STOP=1 -f rollback_unicidad_internacion.sql
-- Después, verify_unicidad_internacion.sql no debe devolver filas.

SET lock_timeout = '30s';

DROP INDEX CONCURRENTLY IF EXISTS uniq_internacion_cama_activa;
DROP INDEX CONCURRENTLY IF EXISTS uniq_internacion_paciente_activa;
