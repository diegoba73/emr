-- SOLO LECTURA. Estado de los índices únicos parciales de internación.
-- Esperado después de apply: dos filas con valido = t y listo = t.
-- Esperado después de rollback (o antes de apply): ninguna fila.
-- Uso: psql -X -v ON_ERROR_STOP=1 -P pager=off -f verify_unicidad_internacion.sql

SET default_transaction_read_only = on;

SELECT c.relname AS indice, x.indisvalid AS valido, x.indisready AS listo,
       pg_get_indexdef(c.oid) AS definicion
  FROM pg_class c JOIN pg_index x ON x.indexrelid = c.oid
 WHERE c.relname IN ('uniq_internacion_cama_activa', 'uniq_internacion_paciente_activa')
 ORDER BY 1;
