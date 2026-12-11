-- PREPARADO, NO EJECUTADO. Requiere decisión explícita antes de aplicarse en producción.
-- Procedimiento completo: scripts/internacion/PROCEDIMIENTO_SQL_INTERNACION.md
--
-- Refuerza en base de datos los invariantes que hoy protege el código
-- (select_for_update en admisión/alta/traslado):
--   * una cama no puede tener dos internaciones activas;
--   * un paciente no puede tener dos internaciones activas.
--
-- Condiciones (todas obligatorias):
--   1. El backend desplegado ya incluye el intercambio de camas que nunca deja dos
--      internaciones activas en la misma cama (internacion/views.py, mover_cama).
--      Con el código anterior, TODO intercambio de camas fallaría con error 500.
--   2. Backup previo (docs_synesis/reglas/produccion-servidor.md).
--   3. auditoria_readonly_internacion.sql (secciones 3a, 3b y 3c) sin filas.
--      Si hay filas: resolver cada caso clínicamente (no borrar ni desactivar
--      episodios automáticamente) y volver a verificar.
--   4. Ejecutar fuera de una transacción (CONCURRENTLY no bloquea escrituras):
--      psql -X -v ON_ERROR_STOP=1 -f apply_unicidad_internacion.sql
--      Nunca con -1 / --single-transaction.
--   5. Verificar con verify_unicidad_internacion.sql (ambos índices valido = t).
--   6. Si un CREATE falla, queda un índice INVALID: ejecutar
--      rollback_unicidad_internacion.sql y repetir tras corregir los datos.
--
-- Sin IF NOT EXISTS a propósito: un índice previo (incluso INVALID) hace fallar
-- el script en lugar de darlo por creado en silencio.
--
-- Efecto en la app: una carrera que escape a los bloqueos produce IntegrityError
-- (500) en lugar de una doble ocupación silenciosa.
-- Los índices no están declarados en los modelos de Django: makemigrations no los
-- genera ni los borra, y una base nueva creada con migrate no los tendrá.

SET lock_timeout = '30s';

CREATE UNIQUE INDEX CONCURRENTLY uniq_internacion_cama_activa
    ON internacion_internacion (cama_id) WHERE activo;

CREATE UNIQUE INDEX CONCURRENTLY uniq_internacion_paciente_activa
    ON internacion_internacion (paciente_id) WHERE activo;
