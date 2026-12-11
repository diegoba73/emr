# Procedimiento: scripts SQL de internación

Estado al 9 de diciembre de 2026: **preparados, no ejecutados en producción**.

| Script | Tipo | Qué hace |
|--------|------|----------|
| `auditoria_readonly_internacion.sql` | Solo lectura | Duplicados, inconsistencias cama/episodio, atenciones, legacy y pacientes posiblemente duplicados. Solo conteos e ids. |
| `precheck_unicidad_internacion.sql` | Solo lectura | Conteos rápidos; subconjunto de la auditoría. |
| `apply_unicidad_internacion.sql` | Escritura (DDL) | Crea dos índices únicos parciales: una internación activa por cama y una por paciente. |
| `verify_unicidad_internacion.sql` | Solo lectura | Muestra si los índices existen y son válidos. |
| `rollback_unicidad_internacion.sql` | Escritura (DDL) | Quita los dos índices. No toca datos. |

Ningún script modifica filas clínicas. `.gitignore` ignora `*.sql`: para versionar cambios usar `git add -f`.

Los scripts se validan en la suite PostgreSQL (`internacion/tests/test_concurrencia_pg.py`, clase `IndicesUnicidadInternacionPGTest`): aplicar, verificar, revertir, re-aplicar y un intercambio de camas con los índices puestos.

## Conexión a la base de producción

Siempre en el host de producción (ver `docs_synesis/reglas/produccion-servidor.md`), nunca contra el Docker local:

```bash
ssh -p 2223 server@emr.sytes.net
cd /srv/emr/app
docker compose -f docker-compose.server.yml ps        # confirmar el nombre del servicio de base (esperado: db)
```

Función de ayuda para los pasos siguientes. Las comillas simples hacen que `$POSTGRES_USER` y `$POSTGRES_DB` se lean dentro del contenedor; no se escribe ninguna contraseña:

```bash
psql_prod() {
  docker compose -f docker-compose.server.yml exec -T db \
    sh -c 'psql -X -v ON_ERROR_STOP=1 -P pager=off -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}
```

Si el contenedor usa otros nombres de variable, reemplazarlos tras revisar `docker compose -f docker-compose.server.yml config` (sin copiar secretos al chat).

Los `.sql` se pasan por entrada estándar desde la copia del repositorio (`scripts/internacion/`).

## A. Auditoría de solo lectura (se puede correr en cualquier momento)

Impacto: consultas de lectura con `statement_timeout` de 60 s dentro de `BEGIN READ ONLY ... ROLLBACK`. No bloquea escrituras. Tarda segundos.

```bash
mkdir -p ~/auditorias && chmod 700 ~/auditorias
psql_prod < scripts/internacion/auditoria_readonly_internacion.sql > ~/auditorias/internacion_$(date +%F_%H%M).txt 2>&1
```

El archivo contiene ids internos: guardarlo fuera del repositorio y no compartirlo por canales públicos.

Cómo leer el resultado:

| Sección | Si hay filas o conteos > 0 |
|---------|-----------------------------|
| 1b. Última escritura legacy | Fecha reciente = alguien sigue usando `/api/internaciones/`. No retirar legacy. |
| 2a–2b. Dependencias de base | Toda FK o vista que no sea la propia cadena legacy (área → cama → internación) bloquea el retiro. |
| 2c. Pacientes solo en legacy | Historia que hoy no aparece en la vista operativa: migrar antes de retirar. |
| 2d–2e. Activas en ambos sistemas / números repetidos | Doble fuente del mismo episodio: decisión clínica caso por caso. |
| 3a–3b. Duplicados de activas | **Bloquea** el paso C. Resolver clínicamente (no borrar episodios). |
| 3c. Índices presentes | Si ya existen: ver paso C6. |
| 4–6. Inconsistencias | Revisión clínico-administrativa. Ninguna se corrige automáticamente. |
| 7. Pacientes posiblemente duplicados | Candidatos, no certezas. Verificar con secretaría antes de fusionar. |

## B. Precondiciones para aplicar los índices

Todas obligatorias:

1. **El backend de producción ya tiene el nuevo intercambio de camas** (`internacion/views.py`, `mover_cama`). Con el código anterior, cada intercambio de camas daría error 500 con los índices puestos (reproducido en test).
   Comprobación sin tocar nada: `docker compose -f docker-compose.server.yml exec -T backend grep -c "update(activo=False)" internacion/views.py` debe devolver `1` o más.
2. Auditoría (paso A) con 3a y 3b vacías.
3. Backup reciente de PostgreSQL según `deploy/backup/backup_postgres.example.sh` / `docs_synesis/DOC_BACKUP_RESTAURACION.md`, verificado (archivo no vacío y `.sha256`).
4. Ventana de baja actividad acordada. `CREATE INDEX CONCURRENTLY` no bloquea lecturas ni escrituras, pero espera a que terminen las transacciones abiertas. Tiempo esperado: segundos (tabla chica).
5. Decisión explícita del responsable (este paso no es reversible "en caliente" sin el paso D).

## C. Aplicación

```bash
# C1. Estado previo (debe no devolver filas)
psql_prod < scripts/internacion/verify_unicidad_internacion.sql

# C2. Aplicar. Nunca con -1 / --single-transaction: CONCURRENTLY no puede ir dentro de una transacción.
psql_prod < scripts/internacion/apply_unicidad_internacion.sql

# C3. Verificar: dos filas, valido = t y listo = t
psql_prod < scripts/internacion/verify_unicidad_internacion.sql
```

C4. Prueba funcional mínima en la app: intercambio de dos pacientes entre camas y traslado a cama libre (ver `docs/PRUEBAS_MANUALES_AUDITORIA_2026-12-09.md`, sección Internación).

C5. Revisar logs del backend por `IntegrityError` en las primeras horas:
`docker compose -f docker-compose.server.yml logs --since 2h backend | grep -i "uniq_internacion"`.

C6. Si el script falla:

- `already exists`: el índice ya estaba. Ejecutar C3. Si `valido = f`, ir a D y repetir C.
- `could not create unique index` / `duplicate key`: hay datos duplicados creados entre la auditoría y la aplicación. Queda un índice INVALID: ir a D, repetir A y resolver los casos.
- `canceling statement due to lock timeout`: había transacciones largas. Ir a D y reintentar en otro momento.

## D. Reversión

Quita los índices; no altera filas. Usar también para limpiar un índice INVALID.

```bash
psql_prod < scripts/internacion/rollback_unicidad_internacion.sql
psql_prod < scripts/internacion/verify_unicidad_internacion.sql   # sin filas
```

Revertir el código del intercambio de camas no requiere revertir los índices al revés: el código nuevo funciona con y sin índices. Lo que nunca debe quedar es **índices + código viejo**.

## E. Después de aplicar

- Los índices no están declarados en los modelos Django: una base nueva creada con `migrate` no los tendrá (dev, demo, restauraciones a otra base). Si se quiere que formen parte del esquema, agregar más adelante una migración con `SeparateDatabaseAndState` (estado: `UniqueConstraint(condition=Q(activo=True))`; base: no-op porque ya existen).
- Una restauración desde un backup previo a C no los incluye: repetir C tras restaurar.
