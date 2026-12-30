# Reglas — Pacientes (Fase C0 / C2 / C3 / C4 / C5 / C5.2–C5.6)

**Versión:** C5.7.1 — 20 de mayo de 2026  
**Estado:** C5 trazabilidad en CRUD + paciente liviano en atenciones, internaciones legacy y turnos; agenda global de turnos acotada por rol.

**SoT operativo:** `DOC_REGLAS_NEGOCIO.md` (sección pacientes), `DOC_MODELOS_DB.md`, `pacientes/views.py`.

---

## Propósito

Garantizar **identidad única y trazable** del sujeto de atención en EMR y LIMS, con acceso proporcional por rol y sin pérdida de historia clínica.

---

## Invariantes (resumen)

Ver `DOC_INVARIANTES.md` (P1–P5). **[RECTOR]**

---

## Reglas

| Regla | Etiqueta |
|-------|----------|
| DNI único en base de datos. | **[IMPLEMENTADO]** |
| **Creación de personas por API** exige `dni`, `nombre`, `apellido`, `fecha_nacimiento`, `obra_social` (`PacienteSerializer.validate`). | **[IMPLEMENTADO]** C2 (+ OS) |
| Un sitio ambiental se crea con `es_control_ambiental=true`. En la web solo se muestran nombre del lugar, detalle, código interno y observaciones. Solo el nombre es obligatorio. La API asigna un código `AMB-` correlativo si falta y usa PARTICULAR del catálogo al omitir cobertura. | **[IMPLEMENTADO]** |
| `es_control_ambiental` es NOT NULL e indexado. Tiene `default=False` en Python y `DEFAULT false` en la BD desde la migración `0017` (`db_default`). Si un backend anterior que no conoce el campo hace un INSERT sin esa columna (mientras se compila la web o tras volver a una imagen previa), la ficha queda como persona (`false`). Los sitios siempre se crean con `true` explícito. Si `0016` y `0017` están pendientes, entre ambas hay un intervalo breve sin default en la BD. Conviene aplicarlas juntas antes de exponer el backend anterior. | **[IMPLEMENTADO]** |
| En Pacientes y en la ficha 360, solo el rol `admin` activo puede confirmar la conversión de una ficha sin cuenta vinculada. Se conservan identidad, cobertura, datos anteriores y órdenes. Se registra el cambio de tipo en auditoría. La edición común no permite invertirlo. | **[IMPLEMENTADO]** |
| Un sitio no se vincula automáticamente por DNI ni correo. La fusión entre una persona y un sitio queda bloqueada. | **[IMPLEMENTADO]** |
| BD aún permite `NULL` en nombre/apellido/fecha (pacientes legacy). | **[DEUDA]** migración NOT NULL / limpieza futura |
| PATCH parcial no exige completar identidad legacy vacía. | **[IMPLEMENTADO]** C2 |
| Búsqueda: numérico → DNI; texto → nombre/apellido con prioridad. | **[IMPLEMENTADO]** `buscar` |
| Admin/médico/secretaría/enfermería: listado y búsqueda global, sin exigir vínculos clínicos ni `?all=true`. | **[IMPLEMENTADO]** `pacientes.views` |
| Laboratorio y bioquímico: listado/búsqueda global; **sin** alta. Ambos editan datos personales, de contacto y cobertura, no antecedentes, observaciones ni la cuenta vinculada (403). En personas **sin cuenta** del portal tampoco cambian DNI ni email (403, aunque llegue con otros cambios): el autovínculo usa esos datos. Pueden reenviarlos iguales (mayúsculas/espacios del email o DNI no cuentan como cambio; no se reescriben) u omitirlos; la UI (diálogo, ficha 360, vista integrada y nueva orden) los muestra en solo lectura y, si la ficha no trae `user`, la trata como sin cuenta. Sitios de control ambiental y superuser sin este límite. | **[IMPLEMENTADO]** alta solo admin/médico/`ROLES_SECRETARIA_EMR` |
| Nueva orden LIMS: al elegir el paciente se muestra su ficha y quien puede editarla lo hace sin salir de la carga (`PacienteOrdenResumen` + `PacienteFormDialog`). Desde que se abre la edición hasta que la orden recibe la ficha releída no se puede emitir ni confirmar (también si la relectura falla: «Reintentar» relee y actualiza la orden). Si cambia la cobertura, se recarga la obra social del pedido y se releen las restricciones de frecuencia, aun con el mismo paciente; sin cambio de cobertura se conserva la elección manual. Mientras relee no se puede reabrir el editor. Si la ficha leída al abrir difiere de la del listado, se corrige la cobertura inicial del pedido (salvo elección manual). Un envío en curso se descarta si, mientras se consulta la orden abierta del paciente, cambian paciente, ficha, cobertura o se cierra el diálogo (también si la consulta falla): hay que revisar y volver a enviar. | **[IMPLEMENTADO]** |
| Edición de ficha con afiliaciones (`PacienteFormDialog` + `PacienteAfiliacionesEditor`): mientras se agrega/quita/marca una afiliación y se relee la lista no se puede guardar ni cerrar (X, Escape, Cancelar). Respuestas de otra ficha se descartan. Si la relectura tras el cambio falla, guardar la ficha no reenvía `obra_social`, `numero_afiliado` ni `plan_obra_social` (avisa en pantalla). | **[IMPLEMENTADO]** |
| Paciente solo ve su ficha vía queryset activo. | **[IMPLEMENTADO]** |
| Alta vinculada a `User` cuando aplica (`ensure_paciente_linked_to_user`). | **[IMPLEMENTADO]** |
| DELETE físico API: solo `admin`/superuser; 409 si hay historia clínica (órdenes, turnos, atenciones, etc.); afiliaciones sí se borran con la ficha. | **[IMPLEMENTADO]** |
| DELETE físico Django Admin bloqueado (`has_delete_permission=False`, sin `delete_selected`); usar API/UI admin. | **[IMPLEMENTADO]** C3 |
| Auditoría CREATE/UPDATE en POST/PATCH/PUT (`log_create` / `log_update`). | **[IMPLEMENTADO]** — tests en `pacientes/tests/test_audit.py` |
| Auditoría fail-closed (fallo de log revierte operación). | **[OBJETIVO]** — no C4 |
| `creado_por` / `modificado_por` en modelo (API activa los setea; read-only en serializer). | **[IMPLEMENTADO]** C5 |
| `Paciente.user` = cuenta portal del paciente; `creado_por` / `modificado_por` = operadores staff. | **[IMPLEMENTADO]** C5 |
| Legacy / admin / shell / commands pueden dejar `creado_por` y `modificado_por` en NULL. | **[IMPLEMENTADO]** C5 |
| Fechas de trazabilidad: `fecha_registro` (creación) y `ultima_actualizacion` (última modificación). | **[IMPLEMENTADO]** — no duplicar campos de fecha |
| Serializers anidados no exponen ficha completa de paciente. | **[IMPLEMENTADO]** C5.2 |
| `/api/atenciones/` embebe paciente con `PacienteLightSerializer` (sin antecedentes ni `user` / provenance). | **[IMPLEMENTADO]** C5.2 |
| `/api/atenciones/` — `turno.paciente` vía `TurnoAtencionNestedSerializer` + `PacienteLightSerializer`. | **[IMPLEMENTADO]** C5.3 |
| `/api/internaciones/` embebe paciente con `PacienteLightSerializer`. | **[IMPLEMENTADO]** C5.4 |
| `/api/turnos/` embebe paciente con `PacienteLightSerializer` (calendario/listado). | **[IMPLEMENTADO]** C5.6 |
| Médico con `?all=true` en `/api/turnos/` no escala a agenda global; médico sin ficha `Medico` ve lista vacía. | **[IMPLEMENTADO]** C5.7.1 `turnos.views` |
| Permiso explícito de agenda institucional para coordinación médica. | **[OBJETIVO]** |
| `api.serializers.PacienteSerializer` con `fields='__all__'` en otros legacy (p. ej. `api.TurnoSerializer`). | **[DEUDA]** |
| Deprecar / eliminar serializer duplicado en `api/serializers.py`. | **[DEUDA]** |
| Backfill opcional de `creado_por` / `modificado_por` en datos históricos. | **[DEUDA]** |
| Auditoría fail-closed (fallo de log revierte operación). | **[OBJETIVO]** — no C4 |
| Prevención al alta: mensaje claro DNI duplicado + `GET /api/pacientes/candidatos-duplicado/` (DNI exacto bloquea; identidad nombre+apellido+fecha avisa). UI alta principal y LIMS. | **[IMPLEMENTADO]** |
| Agenda (calendario): si la búsqueda por DNI no encuentra ficha, ofrecer alta inline (`PacienteAgendaSelect` + `PacienteFormDialog`) y seguir con el turno. Campos: DNI/nombre/apellido/fecha/OS (+ demografía del form). | **[IMPLEMENTADO]** |
| Alta/edición API: nombre/apellido solo letras+espacios, cada palabra ≥2 letras (ej. `DIEGO ARMANDO` / `BAULDE`); rechaza puntos, símbolos, abreviaturas (`d.d.`) y letras sueltas. DNI dudoso (muy corto, dígitos iguales, placeholders `11111`/`12345`). No reescribe legacy hasta editar ese campo. | **[IMPLEMENTADO]** |
| Fusión de duplicados (`pacientes/fusion.py`, pantalla `/pacientes/fusionar`): solo **admin** y **secretaría de laboratorio** (`ROLES_FUSION_PACIENTES`, + superuser). Se elige ficha que queda y duplicada; todas las relaciones con `Paciente` (recorridas desde `_meta`) pasan a la conservada en una transacción vía `UPDATE paciente_id` (sin tocar estados de órdenes/resultados); las consultas de HC se unen en la HC conservada; la duplicada se **borra** ya sin relaciones. Bloquea: dos cuentas de usuario, otra relación 1:1 en ambas, órdenes LIMS abiertas el mismo día+material (O6). Opcional: completar datos vacíos y adoptar el DNI de la duplicada. Confirmación con DNI de la duplicada. Auditoría `module=pacientes.fusion` con IDs movidos (sin PHI). API: `GET fusion/sospechosos/`, `GET fusion/previsualizar/`, `POST fusion/ejecutar/` bajo `/api/pacientes/`. | **[IMPLEMENTADO]** |
| Soft delete / desactivación (`activo=False`). | **[OBJETIVO]** |
| Estado activo/inactivo formal. | **[OBJETIVO]** |
| Multi-afiliación OS (`PacienteAfiliacion`) + snapshot en órdenes nuevas (`obra_social_orden`). Órdenes viejas: fallback a ficha. | **[IMPLEMENTADO]** |
| Catálogo formal `ObraSocial` (FK en ficha/afiliación; seed PARTICULAR/OSDE/PAMI/SEROS/…; legacy desde texto libre). API `GET /api/obras-sociales/`. Registro web/móvil con select. Snapshot LIMS sigue string. | **[IMPLEMENTADO]** |
| Reserva/registro app: si OS ≠ PARTICULAR exigir afiliado + plan (`plan_obra_social` / `PacienteAfiliacion.plan`). Particular sin plan. Validación dura al reservar/registrar; fichas viejas no se migran. | **[IMPLEMENTADO]** |

---

## Criterios de aceptación (para cambios futuros)

1. Ningún endpoint expone listado global de PHI a rol no autorizado.
2. Crear paciente con DNI existente → error claro (409/400), no segundo registro.
3. PATCH demográfico genera `AuditEvent` con actor y diff sanitizado.
4. Import CSV (si se usa) exige modo dry-run por defecto y no commitear datos reales.

---

## Riesgos

| Riesgo | Etiqueta |
|--------|----------|
| Duplicados por carga manual (mitigado en UI/API al alta; CSV/import sigue aparte). | **[DEUDA]** parcial |
| `get_queryset` manual diverge de clase de permiso documentada. | **[DEUDA]** |
| Borrado vía shell/ORM directo (fuera API/Admin). | **[DEUDA]** solo política operativa |

---

## Auditoría esperada

| Evento | Estado |
|--------|--------|
| CREATE paciente | **[IMPLEMENTADO]** `perform_create` → `log_create` (best-effort) |
| UPDATE demográficos | **[IMPLEMENTADO]** `perform_update` → `log_update` (best-effort) |
| Vinculación User ↔ Paciente | **[DEUDA]** sin evento dedicado |

---

## Pendientes de validación contra código

- [x] Identidad mínima en POST (C2).
- [x] Sin delete físico en Admin (C3).
- [x] Tests de auditoría CREATE/UPDATE en API (C4).
- [x] Trazabilidad estructural `creado_por` / `modificado_por` (C5) — `pacientes/tests/test_provenance.py`.
- [x] Paciente liviano en `/api/atenciones/` directo y `turno.paciente` (C5.2 / C5.3) — `turnos/tests/test_atenciones_paciente_nested.py`.
- [x] Paciente liviano en `/api/internaciones/` (C5.4) — `historias_clinicas/tests/test_internaciones_paciente_nested.py`.
- [x] Paciente liviano en `/api/turnos/` (C5.6) — `turnos/tests/test_turnos_paciente_nested.py`.
- [x] `?all=true` en turnos no escala médico; médico sin ficha Medico vacío (C5.7.1) — `turnos/tests/test_api.py`.
- [ ] Auditoría fail-closed (fase posterior).
- [ ] Revisar comandos `pacientes/management/` (no versionados) antes de cualquier commit.
- [x] Alinear mensajes de error de DNI duplicado con frontend + candidatos al alta.

---

## Próximo paso recomendado

**C6+:** permiso explícito agenda institucional médicos; deprecar `api.PacienteSerializer` (`__all__`); soft-delete; fail-closed; NOT NULL tras limpieza legacy.
