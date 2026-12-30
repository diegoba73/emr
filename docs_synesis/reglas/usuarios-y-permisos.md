# Reglas — Usuarios y permisos (Fase C0)

**Versión:** C5.9.2 + LIMS operativo sep 2026  
**SoT operativo:** `DOC_PERMISOS_AUDITORIA.md`, `api/permissions.py`, `usuarios/models.py`, `usuarios/roles.py`.

---

## Propósito

Separar **identidad de acceso** (quién entra al sistema) de **autoridad clínica/analítica** (qué puede hacer sobre PHI y estados).

---

## Roles existentes **[IMPLEMENTADO]**

`usuarios.User.rol`:

| Rol | Alcance principal |
|-----|-------------------|
| `admin` | Administración, validación LIMS (`validar`), override IQC de cierre |
| `medico` | Listado global de pacientes para agendar, EMR clínico y lectura global de órdenes LIMS; puede **agregar** ensayos (no quitar) |
| `secretaria` | Secretaría **institucional** (EMR). Menú: Inicio, Pacientes, Médicos, Profesionales, Calendario, Agenda clínica (consultas/estudios/procedimientos/cirugías), Horarios de atención, Recepción, Guardia, Internación, Laboratorio clínico (informes liberados), Archivos. **Sin** menú LIMS ni Estadísticas. |
| `secretaria_lab` | Secretaría **laboratorio**. Menú: Inicio, Pacientes, Médicos, Profesionales, **Guardia**, **Internación**, **Estadísticas LIMS**, menú LIMS completo (como `laboratorio`). Permisos: capacidades EMR de secretaría (`ROLES_SECRETARIA_EMR`) **más** escritura LIMS (`ROLES_LIMS_WRITE`, sin `validar`). **Sin** agenda/recepción/estudios/archivos/portal clínico. |

### Sedes CEHTA / ICPL **[IMPLEMENTADO]**

No hay roles `secretaria_cehta` / `secretaria_icpl`. El aislamiento es por **`User.sedes`** (y `Medico.sedes`):

| Campo | Comportamiento |
|-------|----------------|
| `User.sedes` vacío | Sin filtro (ve ambas) — retrocompat |
| `['CEHTA']` | Solo datos CEHTA; **sin** Guardia; **Internación solo lectura** (seguimiento / rehabilitación post-alta) |
| `['ICPL']` | Solo datos ICPL; con Guardia e Internación (lectura y escritura) |
| Ambas | Unión de datos y capacidades |
| Admin / superuser | Sin filtro de sede |

Capacidades de sede (`usuarios/sedes.py`): `internacion` (menú/API lectura) vs `internacion_escritura` (ingreso/alta/infra/HC; solo ICPL). **Alta de gestión** de internación (administrativa, obra social): registran `secretaria`, `secretaria_lab` y admin con `internacion_escritura`; corrige o anula solo admin; el resto de los roles de Internación la ve. Filtra: recursos, turnos (vía `recurso.ubicacion`), médicos (solape de `sedes`), puestos/llegadas de recepción. **No** filtra pacientes, ni órdenes/estudios LIMS (compartidos entre sedes; p. ej. informes validados).
| `enfermeria` | Pacientes globales; lectura de estudios, archivos y resultados LIMS |
| `laboratorio` | LIMS nativo: toma, carga, QC, agregar/quitar ensayos; **no** `validar`; **sin alta de pacientes**; edición limitada de la ficha (ver «Edición demográfica de pacientes»); **alta de médicos** (ficha básica, sin agenda/staff); **editar cabecera y ensayos** de orden mientras `estado != FINALIZADO`; **Internación solo lectura** (camas/internados; sede con capacidad `internacion`); cola extracciones (`/recepcion`). **Sin** menú Filtros avanzados |
| `bioquimico` | Todo lo de `laboratorio` **más** `validar` (`LISTO_PARA_VALIDAR` → `FINALIZADO`); misma lectura de Internación; **sí** Filtros avanzados. **Sin** menú: Horarios de atención, Recepción/cola extracciones, Atenciones clínicas, Archivos |
| `paciente` | Portal propio |

Además: **superuser**, **staff**, grupos Django (`Secretarias`, `Médicos`, `Pacientes`).

**[DEUDA]** El rol inexistente `tecnico` fue eliminado de filtros EMR (mayo 2026).

---

## Mínimo privilegio **[RECTOR]**

- Lectura, operación y **validación** son capacidades distintas (ej. `laboratorio` opera pero no valida).
- Anónimos bloqueados en LIMS tras hardening.
- Por defecto DRF: `IsAuthenticated`.

---

## Separación de capacidades

| Capacidad | Roles típicos |
|-----------|----------------|
| Leer catálogo LIMS | admin, laboratorio, bioquímico, medico, **secretaria_lab**, enfermeria (`ROLES_LIMS_CATALOG_READ`) |
| Crear pedidos LIMS / micro / estudios (p. ej. desde Guardia) | admin, laboratorio, bioquímico, medico, **secretaria_lab** |
| Crear/cargar resultados / QC / quitar ensayos | admin, laboratorio, bioquímico, **secretaria_lab** (`ROLES_LIMS_WRITE`) |
| Agregar ensayos a orden | `ROLES_LIMS_WRITE` + médico |
| Editar cabecera de orden LIMS (`PATCH` médico/origen/fechas/obs.; `paciente_id` solo si no cambia) | `ROLES_LIMS_WRITE`; **bloqueado** si `FINALIZADO` |
| Cambiar paciente de orden LIMS (`POST …/cambiar-paciente/`: orden + tubos + micro, limpia `consulta_hc`, auditado) | `ROLES_LIMS_WRITE`; **bloqueado** si `FINALIZADO`/`INFORMADO_PARCIAL`/`CANCELADO`, informe enviado, resultado validado, micro validado/informado o informe micro emitido, o choque O6 en el paciente nuevo |
| Etiqueta ZPL 40×23 (preview `etiqueta-zpl` / `imprimir-etiqueta` / `confirmar`) | `ROLES_LIMS_WRITE` + superuser; **no** médico |
| Etiqueta ZPL micro (mismos actions bajo `microbiologia/estudios`) | Igual que lab clínico (`ROLES_LIMS_WRITE`); **no** médico |
| Listado sidebar Microbiología (`/laboratorio/microbiologia/estudios`) | admin, laboratorio, bioquímico, secretaria_lab (todos los estados). **Médico sin menú/listado operativo**: ve micro junto con lab clínico en **Laboratorio** (`/solicitudes`), todos los estados, y puede **pedir** desde portal clínico / ficha; sin catálogos ni ops técnicas |
| Operación técnica Microbiología (iniciar, cancelar, siembras, lecturas, aislados, antibiograma, etiquetas) | `ROLES_LIMS_WRITE` (admin, laboratorio, bioquímico, **secretaria_lab**); `desvalidar` solo `ROLES_LIMS_VALIDAR`. `LimsMicrobiologiaPermission` |
| Lectura de estudios Microbiología (API `microbiologia/estudios` list/retrieve/historial) | `ROLES_LIMS_WRITE`, médico, enfermería y **secretaría institucional** (todos los estados). Médico: también el detalle (siembras, lecturas, aislados, antibiograma, informes) de **cualquier** estudio **ya informado** (PRELIMINAR emitido o FINAL validado), sin exigir ser solicitante ni vínculo con el paciente (`laboratorio.access.filtrar_lectura_micro_medico`). Ver «Resultados fuera del laboratorio». Secretaría institucional: **solo** lectura + PDF/envío con informe FINAL VALIDADO; sin siembras/lecturas/aislados/antibiograma ni operación |
| Últimos resultados del paciente (`lab/pacientes/{id}/ultimos-resultados/`) | `ROLES_LIMS_WRITE`, médico, enfermería, **ambas secretarías** (`ROLES_SECRETARIA_ENTREGA_INFORME`); paciente solo los propios |
| Validar orden LIMS | admin, bioquímico (`ROLES_LIMS_VALIDAR`) |
| Override IQC al cerrar | admin / superuser + motivo |
| Alta de pacientes | admin, secretaría, secretaría lab, médico (`_ROLES_ALTA_PACIENTE`); laboratorio/bioquímico/enfermería sin alta |
| Edición demográfica de pacientes (Pacientes, ficha 360 y nueva orden LIMS) | los de alta + **laboratorio** y **bioquímico** (`_ROLES_EDICION_PACIENTE`). Estos dos (salvo superuser) no modifican antecedentes, observaciones ni la cuenta vinculada, ni el **DNI** o el **email** de una persona **sin cuenta** del portal, porque el autovínculo (`ensure_paciente_linked_to_user`) usa esos datos (403 aunque venga con otros cambios; reenviar el mismo valor u omitirlo es válido). Con cuenta vinculada, o en sitios de control ambiental, sí los editan. Enfermería sin PATCH |
| Eliminar pacientes (API) | solo admin/superuser; bloqueado si hay historia clínica asociada (`pacientes.eliminacion`) |
| Alta / edición básica de médicos | admin/staff, secretaría, laboratorio, bioquímico (`CanWriteMedico`); **sin** DELETE; sin gestión de agenda |
| Alta / edición de **profesionales** (directorio CEHTA no médicos) | Mismos roles/permisos que médicos (`CanWriteProfesional`, UI `/profesionales`) |
| Gestionar turnos (crear/modificar/confirmar/cancelar/reprogramar) | secretaría institucional / admin/staff (UI); API `ROLES_SECRETARIA_EMR` incluye ambas secretarías; paciente solo reserva **consultas** en portal/app (`RESERVADO`); **estudios** solo secretaría (presencial/teléfono); médico solo inicia atención; enfermería solo lectura (C5.8.1). **Sobreturno** (`es_sobreturno`): solo `secretaria` institucional |
| Módulo Estudios / Agenda clínica | secretaría **institucional**, médico, admin, enfermería (lectura), profesionales de estudio — **no** `secretaria_lab` ni **paciente** (paciente ve entregados en portal/documentos) |
| Cerrar atención | medico, enfermeria, admin |
| Catálogo quirúrgico jerárquico (`cirugia-especialidades` / `-procedimientos` / `-abordajes`) | Lectura: médico, admin, enfermería, profesionales de estudio y **ambas secretarías** (`ROLES_SECRETARIA_EMR`). **Escritura solo admin/superuser** (`CirugiaCatalogoPermission`). UI admin: `/catalogos/cirugias`. No LIMS. |
| Catálogo procedimientos plano (`procedimientos-catalogo`) | Lectura: médico, admin, enfermería, profesionales de estudio y **ambas secretarías** (`ROLES_SECRETARIA_EMR`) vía `ProcedimientoCatalogoPermission`. Escritura: médico/admin. Necesario para alta de PROCEDIMIENTO. |
| Alta estudios/procedimientos/cirugías | `medico_solicitante` obligatorio (profesional o cirujano). CIRUGIA también exige `anestesista_previsto`. |

Detalle: `LimsSolicitudExamenPermission`, `DOC_FLUJOS_LIMS.md`.

---

## Pedidos de laboratorio (médicos)

Los médicos con ficha vinculada ven **Pedir laboratorio** en el inicio (app móvil) y, en la web, el botón **Nuevo pedido** en el listado **Laboratorio** (`/solicitudes`), sin necesidad de turno ni consulta. Usa `NuevaOrdenLimsDialog` con el médico fijado y confirma por `POST /api/lab/pedidos-completos/`. La opción **Repetición / control** no se ofrece al médico (requiere create granular, solo `ROLES_LIMS_WRITE`).

**Médico solicitante = usuario logueado.** Cuando el actor es `rol=medico`, el backend fija el solicitante a su propia ficha (`laboratorio.access.medico_solicitante_para_actor`): rechaza (400) un `medico_id` de otro médico y cualquier `medico_externo_nombre`. Aplica a `POST /api/lab/pedidos-completos/` (web, consulta de turno) y, como segunda barrera, a create/batch de microbiología. La app móvil ya usaba la ficha del usuario. Médico sin ficha vinculada: puede pedir sin solicitante interno, nunca a nombre de otro. La UI no ofrece al médico los orígenes «Ambulatorio externo». Laboratorio / bioquímico / admin / secretaría lab siguen eligiendo médico interno o externo.

Flujo: buscar paciente → contexto (guardia / ambulatorio / internado) → favoritos, paquetes del contexto y búsqueda libre de exámenes/paneles → confirmar.

### Ámbito de atención (`Medico.ambito_atencion`)

| Valor | Menús web | Contextos lab (web + móvil) |
|-------|-----------|------------------------------|
| `COMPLETO` (default) | Guardia + Internación visibles | Guardia, Ambulatorio, Internado |
| `AMBULATORIO` | Sin Guardia ni Internación | Solo Ambulatorio (salta chips de contexto en la app) |

Se configura en **Médicos** (web) o Admin Django. No es un rol Django distinto: sigue siendo `rol=medico`.

El backend rechaza contextos/orígenes de guardia e internación y el acceso a APIs de internación / `iniciar-guardia` cuando el médico es solo ambulatorio.

**Frecuencia / cobertura ensayos:** **no bloquean al pedir**. Avisos soft **solo al médico** (actor no-LIMS). Operadores LIMS abren/agregan sin límites de frecuencia. Reglas: PROBNP/DDIM (1 por internación activa), HBA1C (90 días / 3 meses), PSA/VITD/PCR_US/LPA (1/año calendario), TSH/T3/T4/T4L (2/año calendario + ≥2 meses por analito), T4 si obra social SEROS, ionograma plasmático + SEROS (1/año calendario). Distinción por usuario actor (`puede_escribir_lims`), no por flag en la orden. **Guardia:** el médico solo ve/pide el allowlist de `restricciones_guardia_catalogo` (modal); otros ensayos → consultar laboratorio/OS. Detalle: `laboratorio/restricciones_frecuencia.py`.

Los **paquetes por contexto** se configuran en el EMR web:
**Laboratorio → Catálogos → Paquetes app móvil** (`/laboratorio/catalogos/paquetes-movil`).
Roles de escritura: admin / laboratorio / bioquímico (mismo criterio que paneles LIMS).

API móvil:

- `GET /api/movil/lab/pacientes/?q=`
- `GET /api/movil/lab/pacientes/<id>/contexto/` (incluye `restricciones_ensayos`)
- `GET /api/movil/lab/pacientes/<id>/restricciones-ensayos/`
- `GET /api/movil/lab/catalogo/?contexto=&q=`
- `GET|PUT /api/movil/lab/favoritos/`
- `GET|POST /api/movil/lab/ordenes/`

---

## Agenda global de turnos **[IMPLEMENTADO]** (C5.7.1)

| Rol / condición | `GET /api/turnos/` |
|-----------------|-------------------|
| superuser, staff, `admin`, `secretaria`, `enfermeria` | Todos los turnos (agenda institucional) |
| `medico` con ficha `Medico` vinculada | Solo turnos donde `medico` = su ficha |
| `medico` sin ficha `Medico` | Lista vacía |
| `paciente` vinculado | Solo sus turnos |
| `laboratorio` y otros roles no contemplados | Lista vacía |

- El query param `?all=true` **no** amplía el alcance de un médico (la agenda médica sigue siendo propia aunque el listado de pacientes sea global).
- El frontend no envía `all=true` en la carga global de turnos (`DataContext.loadTurnos`).
- **[OBJETIVO]** Permiso explícito (p. ej. coordinación médica / `turnos.ver_agenda_global`) para excepciones auditables sin reabrir bypass por query param.

Implementación: `turnos.views.TurnoViewSet.get_queryset`, tests en `turnos/tests/test_api.py`.

---

## Mutaciones de turnos **[IMPLEMENTADO]** (C5.8.1)

`POST` / `PATCH` / `PUT` en `/api/turnos/` — `TurnoViewSet.perform_create` / `perform_update` (no usa `CanManageTurnos` del router activo).

| Rol | Leer turnos | Crear turnos | Modificar turnos |
|-----|-------------|--------------|------------------|
| superuser / staff | Global | Global → `CONFIRMADO` | Global |
| `admin` | Global | Global → `CONFIRMADO` | Global |
| `secretaria` | Global | Global → `CONFIRMADO` | Global |
| `enfermeria` | Global | No (403) | No (403) |
| `medico` (con ficha) | Propios | No (403); solo inicia atención | No (403); agenda = secretaría |
| `medico` sin ficha | Vacío | No (403) | No (403) |
| `paciente` vinculado | Propios | Solo `POST .../reservar-horario/` → `RESERVADO`/`CONFIRMADO` (hoy/mañana); exige cobertura completa (OS+afiliado+plan si ≠ PARTICULAR) | Cancelar normal: no (403); rechazo de reprogramación staff: sí; reprogramar consulta 1× si ≥48 h |
| `laboratorio` | No | No (403) | No (403) |
| Rol no reconocido | Vacío | No (403) | No (403) |

- `DELETE` físico sigue **405** (cancelar vía acción de negocio, no borrado).
- Cambio de `estado` por PATCH directo: **bloqueado** (400); usar acciones (`cancelar`, `confirmar`, etc.).
- Tests: `turnos/tests/test_permissions_mutations.py`, `turnos/tests/test_estado_turnos.py`.

---

## UI de turnos (frontend) **[IMPLEMENTADO]** (C5.8.2)

Helpers: `frontend/src/utils/turnoPermissions.ts` (`canCreateTurno`, `canEditTurno`, `canDeleteTurno` → siempre `false`).

| Rol | Pantalla `/turnos` | Crear (botón / slot) | Editar formulario / acciones |
|-----|-------------------|----------------------|------------------------------|
| admin / staff / superuser / secretaria | Agenda global | Sí (queda confirmado) | Sí: confirmar, reprogramar, cancelar, realizado, no asistió |
| enfermería | Agenda global, banner solo lectura | No | No (modal ver turno) |
| médico | Propios | No | Solo iniciar/continuar atención clínica |
| paciente | Propios / portal | Reserva en portal (`RESERVADO`) | No; pedir a secretaría |
| laboratorio | Mensaje sin acceso | No | No |

- **DELETE** no se ofrece en UI (API 405).
- Cambio de **estado** solo por botones de acción en `TurnoModal` (C5.9.2); sin PATCH `estado` en formulario.
- Backend sigue siendo fuente de verdad; la UI evita acciones que devolverían 403.

---

## Acciones de estado de turno **[IMPLEMENTADO]** (C5.9.2)

Endpoints en `turnos.views.TurnoViewSet`:

| Acción | Ruta | Transición / efecto | Roles |
|--------|------|---------------------|-------|
| Confirmar | `POST .../confirmar/` | `RESERVADO` → `CONFIRMADO` | admin/staff, secretaría |
| Cancelar | `POST .../cancelar/` | → `CANCELADO` (motivo obligatorio) | admin/staff, secretaría; paciente dueño **solo** si `requiere_aceptacion_paciente` (rechazo) |
| Reprogramar | `POST .../reprogramar/` (consultas / pedidos) o `POST …/estudios-complementarios/{id}/reprogramar-turno/` / móvil `reprogramar-horario` | turno nuevo; cancela el anterior; historial; notifica paciente (push + WhatsApp). Staff con paciente: nuevo en `RESERVADO` + `requiere_aceptacion_paciente`. Paciente (app): consulta, ≥48 h, máx. 1× (`reprogramaciones_paciente`); sin pedir aceptación | admin/staff, secretaría; paciente dueño (consulta, límites) |
| Marcar realizado | `POST .../marcar-realizado/` | → `REALIZADO` | admin/staff, secretaría |
| Marcar no asistió | `POST .../marcar-no-asistio/` | → `CANCELADO` (`marcar_no_asistio`) | admin/staff, secretaría |
| Iniciar atención **(C5.10.1)** | `POST .../iniciar-atencion/` | `REALIZADO` + atención clínica | médico propio; admin/staff/superuser; **no** secretaría/paciente/enfermería/laboratorio |
| Alta atención compat **(C5.10.2)** | `POST /api/atenciones/` | Crea/obtiene atención; turno sin cambio | Mismos permisos que `AtencionViewSet`; **deprecated** (headers); no usar en UI de agenda |

- **PATCH/PUT `estado`:** bloqueado para **todos** (400).
- Auditoría: metadata por acción (`reprogramar` incluye fechas/médico/recurso antes/después).
- Separación entre turnos del mismo paciente: ≥30 min (consulta–consulta) o ≥60 min (consulta–estudio / estudio–estudio); validado en alta/reprogramación (`turnos/separacion_paciente.py`).
- Notificación reprogramación: `turnos/notificar_reprogramacion.py` (Expo push + WhatsApp). Si `requiere_aceptacion_paciente`, el texto pide aceptar/rechazar en app/portal.
- Aceptación paciente: `POST .../confirmar/` (acepta) o `POST .../cancelar/` (rechaza); limpia el flag. En estudios de rutina el paciente no confirma; **sí** puede si `requiere_aceptacion_paciente` (también bypass de la guarda «operar desde Estudios» al rechazar). UI: app móvil y portal.
- Servicio: `turnos/turno_estado.py`. Tests: `turnos/tests/test_estado_turnos.py`.
- **[DEUDA]:** estado `NO_ASISTIO`; campos estructurales; endpoints legacy `api/views.py`.

---

## Acceso a PHI por contexto **[RECTOR]**

- Paciente: solo su registro.
- Médico: pacientes atendidos / turnos / consultas (filtros en views).
- Laboratorio: órdenes y muestras de laboratorio, no expediente HC completo por defecto.
- Admin/staff: amplio; uso solo operativo autorizado.

**[DEUDA]** Reglas duplicadas en `get_queryset` vs clases `api/permissions.py`.

---

## Cambios de permisos auditables **[OBJETIVO]**

- Cambio de `rol`, `is_staff`, grupos → `AuditEvent` con actor administrador.
- Revocación de sesión / rotación JWT en incidentes.

---

## Invariantes

Ver `DOC_INVARIANTES.md` (U1–U5).

---

## Pendientes de validación

- [ ] Matriz rol × endpoint crítica actualizada en `DOC_API_ENDPOINTS.md` tras cada fase LIMS.
- [x] Tests de permiso negativo create/patch turnos (C5.8.1).
- [ ] Matriz completa en `DOC_API_ENDPOINTS.md`.


## Acceso operativo — 17 de septiembre de 2026

Por instrucción del responsable del sistema, médico, secretaría y enfermería
pueden listar y buscar todos los pacientes, aunque no haya turnos previos.
Secretaría y enfermería pueden leer y descargar archivos médicos de cualquier
paciente y consultar estudios complementarios y análisis. Secretaría también
lee los valores LIMS (incl. `INFORMADO_PARCIAL` / «Informe parcial» en pantalla y
PDF/envío parcial o final según rol) y el texto de informes microbiológicos
(preliminar emitido o final validado, con PDF correspondiente).
La gestión de agenda y la **operación completa** del módulo Estudios y procedimientos
por secretaría permanece habilitada (delegación habitual de los profesionales).
El rol admin tiene acceso administrativo y clínico global, sin exigir vínculos;
las validaciones de integridad y los mecanismos de rectificación siguen aplicando.
Enfermería sigue en lectura (estudios/archivos/LIMS) sin escritura del módulo EMR de estudios.
La lectura LIMS no convierte a secretaría/enfermería en validadores de órdenes de laboratorio.

Menú principal: Inicio, Pacientes, Turnos, Guardia, Internación, Laboratorio,
Atenciones Clínicas, Estudios complementarios, Archivos. Cada rol ve sus opciones
habilitadas en ese orden; Indicadores permanece después de Archivos.


## Resultados fuera del laboratorio — 17 de diciembre de 2026

Por instrucción del responsable del sistema, médico, enfermería, secretaría
institucional y paciente ven **valores** de laboratorio solo cuando el laboratorio
ya los informó. Lo guardado sin informar (`EN_PROCESO`, `LISTO_PARA_VALIDAR`) no se expone.

- **Lab clínico:** orden `INFORMADO_PARCIAL` o `FINALIZADO` (`usuario_puede_ver_resultados_lims`).
- **Microbiología:** estudio `VALIDADO`/`INFORMADO`, o con informe PRELIMINAR `EMITIDO`
  o FINAL `VALIDADO` (`usuario_puede_ver_resultados_micro`). Incluye orina y examen en fresco.
- La orden, lo pedido y su estado se siguen viendo; la API marca `resultados_visibles: false`
  y no envía valores ni las observaciones de la orden (conclusión del laboratorio).
- Alcanza detalle, análisis/historial/interpretación, historia clínica, contexto de revista
  y filtros avanzados/Excel.
- La visibilidad sigue el **estado actual**: una orden parcial que pasa a
  `LISTO_PARA_VALIDAR` deja de mostrar valores hasta validarse.
- `ROLES_LIMS_WRITE` (admin, laboratorio, bioquímico, secretaria_lab) ve todo.
- PDF y envío no cambian (parcial o definitivo, según rol).

## Historial importado LIMS — 17 de septiembre de 2026

Laboratorio y bioquímico pueden consultar las órdenes históricas importadas
(p. ej. LabWin / EXTERNO_ICPL), aunque no tengan médico asociado ni muestras
transaccionales. Desde la ficha del paciente, los enlaces de análisis abren la
ruta de detalle LIMS según el rol. La bandeja diaria sigue filtrada por toma de
muestra; el historial completo se consulta en la ficha del paciente.

Durante la carga de resultados se consultan los últimos 10 valores informados
por paciente y tipo de examen, anteriores a la orden actual. Incluye el historial
importado que usa los tipos de examen del catálogo. Cada previo permite abrir
su orden en otra pestaña. La consulta se actualiza al agregar ensayos y permite
reintentar; un fallo de consulta se muestra y no se presenta como ausencia de
antecedentes. La comparación longitudinal sigue disponible al guardar y validar.

## Administración avanzada — 18 de septiembre de 2026

Por instrucción del responsable, el rol `admin` dispone de una consola de
mantenimiento en `/api/administracion/`, accesible desde **Administración avanzada**.
Incluye creación y edición de los registros de los módulos EMR/LIMS, usuarios,
catálogos e infraestructura. No exige `is_staff` ni permisos Django individuales.
También admite superusuarios; `is_staff` por sí solo no da acceso. Conserva las
validaciones de integridad del modelo. La auditoría permanece de solo lectura.
Las altas, modificaciones, retiros, recuperaciones y eliminaciones de esta consola
registran actor y snapshots sanitizados en `AuditEvent`, después del commit.

Política de eliminación elegida explícitamente: **conservar el historial y retirar
de uso**. Los catálogos con `activo`/`activa` ofrecen acciones de retiro y recuperación.
La consola solo permite eliminación física individual de configuración sin referencias
inversas; tampoco vacía relaciones `SET_NULL`. No ofrece borrado masivo ni eliminación
de historias clínicas. Los registros retirados siguen disponibles para su corrección
y recuperación. Los formularios y permisos de mantenimiento están en
`core/maintenance_admin.py`; no se convierten en permisos operativos de otros roles.

En internación, `Sector.activo` y `Cama.activo` separan la vigencia administrativa
del estado de ocupación. `DELETE` de cama/sector por API retira de uso y es exclusivo
del administrador. Retirar un sector retira sus camas; recuperarlo no reactiva
automáticamente camas retiradas, que se recuperan individualmente. Las relaciones
sector→cama e internación→cama usan `PROTECT`.

Una cama retirada con internación activa sigue visible hasta el alta o traslado.
Se bloquean nuevos ingresos y traslados hacia camas o sectores retirados, incluyendo
intercambios que dejarían otro paciente en una cama retirada. El administrador puede
corregir el sector de una cama ocupada y recuperarla con `PATCH activo=true`.
`?incluir_retiradas=true` permite al administrador listar toda la infraestructura.
La consola permite recuperar las camas que ya no aparecen en el tablero.

Requiere `internacion.0008_vigencia_infraestructura` y reconstruir backend/frontend.
Procedimiento: `docs/deploy-administracion-avanzada.md`.
