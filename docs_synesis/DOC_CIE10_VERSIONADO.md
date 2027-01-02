# Versionado del catálogo CIE-10-ES

Cómo pasa el catálogo de diagnósticos de la edición 2024 a la 2026 sin alterar el historial clínico, y cómo volver atrás.

## Fuentes

| | Edición 2024 (base) | Edición 2026 |
|---|---|---|
| Origen | Ministerio de Sanidad de España | [Tabla de referencia de diagnósticos 2026](https://www.sanidad.gob.es/estadEstudios/estadisticas/normalizacion/CIE10/2026/Diagnosticos_Tabla_Referencia_CIE10ES_2026.xlsx) |
| Documento | `data/cie10_es2024_diagnosticos.xlsx` | v1.0, 22 de mayo de 2025 |
| Hoja | `ES2024 Completa + Marcadores` | `ES2026 Completa + Marcadores` |
| Códigos finales | 73.639 | 74.260 |
| SHA-256 | `0ee804a4dee98c5dbd41eb3b96af2b4758d7363332b5dfa0f539aedde2b07587` | `3695159d8f9a5a77e7ecdcee29657debbee4ed74b470a6d6143e99c80a5782fc` |

El XLSX 2026 no se guarda en el repositorio. Conservar una copia junto al respaldo: hace falta para aplicar, revertir y verificar.

Balance exigido: 689 altas, 68 códigos que salen, 292 con otra descripción y 1.047 con cambios solo de metadatos. Resultan 2.028 filas nuevas y 1.407 fichas desactivadas.

## Modelo

- `DiagnosticoCIE10.version`: edición que incorporó la ficha. Vacío = catálogo anterior al versionado.
- `codigo` ya no es único por sí solo. Son únicos `codigo + version` y `codigo` entre las fichas activas.
- Las fichas anteriores conservan PK y contenido; solo cambia `activo`. Cada alta o cambio, aunque sea solo de metadatos, es una fila nueva.
- `EdicionCIE10` guarda fuente, fecha, hoja, hashes, huella de ambos catálogos, balance, estado e historial. Cada operación genera además un `AuditEvent`.

Ningún paso borra fichas ni modifica tablas clínicas.

## Reglas

1. **Selección.** Una ficha inactiva no se puede elegir en problemas, diagnósticos de consulta, internaciones ni en la corrección del diagnóstico de una orden, por API o por admin. El registro que ya la tenía puede conservarla al editarse.
2. **Lectura.** Los registros anteriores siguen mostrando el código y el texto con que se cargaron.
3. **Copias literales.** El diagnóstico que una orden nueva toma del problema principal, y el que el alta de internación pasa a la lista de problemas, se copian tal cual aunque la ficha esté inactiva. No se reemplazan por la ficha 2026.
4. **Protección.** Desde la primera aplicación, y también después de revertir, el catálogo es de solo lectura para API (409), ambos admin, ORM e importadores anteriores. `poblar_todos_catalogos` omite CIE-10 con un aviso. Antes de aplicar, todo funciona como siempre.

Quedan fuera de la protección el SQL directo, `loaddata` y `_base_manager`. El comando detecta esas alteraciones y aborta.

## Procedimiento

Requiere autorización de Diego, ventana acordada y respaldo verificado (`reglas/produccion-servidor.md`).

1. Desplegar el backend y aplicar la migración `catalogos.0012`, que solo cambia el esquema del catálogo. Toma un bloqueo exclusivo breve de esa tabla.
2. Simular. No escribe nada:

   ```bash
   python manage.py actualizar_cie10_es2026 --archivo /ruta/Diagnosticos_Tabla_Referencia_CIE10ES_2026.xlsx
   ```

   Debe informar `Estado comprobado del catálogo: BASE` y el balance de arriba.
3. Repetir con `--aplicar`.
4. Simular otra vez: debe informar `APLICADA`.

`--base` permite indicar otra ruta para el XLSX 2024, siempre con el mismo hash.

El comando compara la tabla completa, fila por fila, antes y después de escribir. Si difiere un hash, el balance, una ficha o el registro de la edición, aborta y deshace la transacción. Una ficha agregada a mano también es un desvío, aunque esté inactiva. Repetir `--aplicar` o `--revertir` no cambia nada.

En PostgreSQL bloquea las escrituras del catálogo mientras trabaja. Las lecturas y los registros clínicos continúan.

## Rollback

```bash
python manage.py actualizar_cie10_es2026 --archivo /ruta/Diagnosticos_Tabla_Referencia_CIE10ES_2026.xlsx --revertir
```

- Reactiva la edición 2024 y desactiva las fichas 2026 sin borrarlas. Los registros que ya las usan conservan su FK.
- `--aplicar` posterior reactiva las mismas filas, con las mismas PK.
- La migración `0012` no se deshace una vez registrada una edición: la reversa aborta.
- Si hay que volver al backend anterior, revertir primero la edición. Ese código no protege el catálogo y no puede crear fichas CIE-10 con el esquema nuevo.

## Una edición futura

El comando admite una sola edición registrada. Otra requiere ampliar `catalogos/cie10_versionado.py` para encadenar bases.

## Código y pruebas

- `catalogos/cie10_versionado.py`: especificación, comparación, aplicación y reversión.
- `catalogos/cie10_seleccion.py`: regla de selección para serializers y admin.
- `catalogos/models.py`: restricciones y protección.
- `catalogos/tests/test_cie10_versionado.py`: pruebas con dos ediciones sintéticas.

Los bloqueos y el SQL de la migración en PostgreSQL necesitan validación en ese motor; SQLite no los ejercita.
