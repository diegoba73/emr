# DOC_FRONTEND — Frontend real del repositorio

**Fecha de generación:** 30 de abril de 2026  
**Última actualización:** junio 2026 (cierre filtro `estudio_id` micro + corrección secciones legacy)

> **Nota de actualización:** Las secciones marcadas **[OBSOLETO — escaneo C0]** describían un estado previo **sin** SPA en el árbol principal. El frontend real vive en **`frontend/`**, carpeta normal del monorepo `emr` (desde jun 2026; antes era gitlink/repo anidado sin `.gitmodules`). Último SHA del repo histórico `emr-frontend`: `417e9a2`. Stack: React + TypeScript + MUI. Pantallas LIMS/micro confirmadas en código (`App.tsx`, `pages/laboratorio/*`, `services/limsMicroApi.ts`).

**Alcance:** Descripción del frontend en `frontend/` (monorepo) y contratos API consumidos.

**Fuentes revisadas:** `frontend/package.json`, `frontend/src`, `synesis/settings.py` (CORS/CSRF).

---

## Stack frontend (`frontend/` — monorepo)

**Estado actual:** aplicación SPA en `frontend/` versionada directamente en el repo padre `emr` (un solo commit/push/PR). El remoto histórico `https://github.com/diegoba73/emr-frontend.git` queda como respaldo; ya no es dependencia operativa.

El backend está preparado para `http://localhost:3000` (CORS, cookies de sesión). El cliente de producción es `frontend/`.

---

## Estructura de carpetas (histórico + actual)

- **`frontend/` (monorepo):** aplicación React (`src/pages`, `src/modules`, `src/services`).
- **`backup_documentacion/`:** scripts Node de prueba API — no son la SPA de producción.

---

## Rutas / páginas / componentes (resumen)

Ver secciones **Frontend EMR+LIMS (`frontend/`)** y **Estudios complementarios (C6.4.2)** más abajo.

---

## [OBSOLETO — escaneo C0] Secciones históricas (no usar como fuente de verdad)

> **Advertencia:** El bloque siguiente refleja un escaneo de abril 2026 cuando no se indexaba `frontend/`. **No refleja el estado actual.** Ver secciones posteriores «Frontend EMR+LIMS» y «UI-2 Microbiología».

## Layout, módulos EMR/LIMS, formularios, tablas, modales, hooks

**[OBSOLETO]** ~~No detectado.~~ — **Confirmado jun 2026:** módulos en `frontend/src/pages`, `components`, `services`.

## Servicios API y estado

**[OBSOLETO]** Los únicos consumos referenciados en el repo (fuera de tests Django) aparecen en scripts bajo `backup_documentacion/`, por ejemplo:

- `POST /api/auth/login/` (sesión/cookies)
- `GET /api/auth/current-user/`
- `PUT /api/turnos/{id}/`

**[OBSOLETO]** ~~Pendiente de confirmar: si el frontend real vive en otro repositorio o rama.~~ — **Confirmado:** `frontend/` en monorepo con SPA React; consumo real vía `limsApi.ts`, `limsMicroApi.ts`, `estudiosComplementariosApi.ts`, etc.

## Validaciones frontend, errores, permisos/guards

**[OBSOLETO]** ~~No hay código de aplicación que auditar.~~ — **Confirmado:** matriz central en `utils/permissions.ts` (FE-PERM-01, jun 2026), LIMS en `utils/limsAccess.ts`, estudios en `modules/estudios/permissions.ts`, guards en `App.tsx` (`ProtectedRoute` + `canAccess`), sidebar alineado en `Sidebar.tsx`.

### FE-PERM-01 — guards y acciones UI (jun 2026)

**Helper central:** `frontend/src/utils/permissions.ts` — reexporta LIMS desde `limsAccess.ts` y cubre pacientes, solicitudes genéricas, archivos médicos y auditoría.

**PERM-FE-LAB-01 (jun 2026):** `isEmrStaffOrAdmin` / `isLaboratorioRole` — el bypass por `is_staff` en permisos EMR **excluye** `rol=laboratorio` (espejo de backend `emr_staff_or_admin_global`). Operadores LIMS con `is_staff=true` (p. ej. `laboratorio1`) no ven menú ni pasan guards de Pacientes, Atenciones ni Auditoría; conservan LIMS vía `limsAccess.ts`. Turnos: `turnoPermissions.ts` usa el mismo criterio; pantalla `/turnos` además bloquea por `isLaboratorioRole`.

| Función | Roles permitidos (UI; backend valida) |
|---------|----------------------------------------|
| `canAccessPacientes` | admin/staff **no laboratorio**, secretaría, enfermería, médico, paciente |
| `canCreatePaciente` | admin, secretaría, secretaría lab, médico |
| `canAccessPaciente360` | igual que pacientes |
| `canAccessSolicitudes` | admin, secretaría, médico, paciente — **no** enfermería/laboratorio |
| `canAccessArchivosMedicos` | admin, médico, paciente |
| `canWriteArchivoMedico` | admin, médico, paciente |
| `canDownloadArchivoMedico` | admin, médico, paciente |
| `canAccessAuditoria` | superuser, staff **no laboratorio**, rol admin (`IsAuditAdmin`) |
| `canAccessLims` / `canAccessMicrobiologia` | admin, laboratorio, médico (lectura) |
| `canOperateLims` / `canOperateMicrobiologia` | admin, laboratorio |
| `canValidateLims` / `canValidateMicrobiologia` | admin/superuser |

**Rutas con guard (`App.tsx`):** `/pacientes`, `/paciente/:id`, `/solicitudes`, `/archivos-medicos`, `/estudios-complementarios*`, `/laboratorio/ordenes*`, `/laboratorio/microbiologia*`, `/auditoria`.

**Acciones ocultas por rol:** «Nuevo Paciente» (`Pacientes.tsx`), «Nuevo/Editar archivo» y descarga condicional (`ArchivosMedicos.tsx`). Solicitudes EMR: solo lectura; mutaciones legacy en `apiService.ts` documentadas como admin-only / no usadas en UI.

**Errores seguros:** `utils/apiError.ts` — mensajes genéricos 401/403/404 sin PHI; `getSafeClinicalActionMessage` + `CLINICAL_ACTION_ERRORS` para feedback visible por acción.

**Errores visibles (QA-FE-ERR-01):** `TurnoModal.tsx` e `internacion/*` no muestran `error.response.data`, `detail`, `message` ni `error.message` de Axios en `alert`, toast ni `setError`. El usuario recibe mensajes genéricos y accionables sin PHI/PII. Guardrail: `no-raw-clinical-errors-guard.test.ts`.

**Errores visibles (QA-FE-ERR-02):** `Solicitudes.tsx` no muestra ID de solicitud, paciente, descripción clínica, estado sensible ni respuestas backend crudas en `alert` informativos. Los callers de `MotivoDialog` (turnos + LIMS micro) propagan mensajes saneados vía `getSafeClinicalActionMessage` / `CLINICAL_ACTION_ERRORS`. Guardrail: `no-phi-clinical-ui-alerts-guard.test.ts`.

**Errores visibles (QA-FE-ERR-03):** módulos LIMS/micro (`components/lims/*`, `pages/laboratorio/*`) no muestran `formatDrfError` ni `response.data` en toast/snackbar/setError. Los errores visibles usan `getSafeClinicalActionMessage` con acciones LIMS en `CLINICAL_ACTION_ERRORS`. Guardrail: `no-raw-lims-ui-errors-guard.test.ts`.

**Errores visibles (QA-FE-ERR-03A):** descarga PDF LIMS (`formatLimsPdfDownloadError` en `utils/limsDownload.ts`, usado por `OrdenLimsDetalle.tsx`) devuelve mensajes seguros por status HTTP sin parsear `detail`/`error`/`message` backend ni `ax.message`.

**Consola (QA-ROLE-01 / QA-FE-LOGS-02 / QA-FE-LOGS-03):** sin `console.*` con PHI/PII en `modules/atenciones/`, `PatientIntegratedView.tsx`, `Turnos.tsx`, `apiService.ts`, `components/internacion/*`, `TurnoModal.tsx`, `Solicitudes.tsx`, `Pacientes.tsx` ni `csrf.ts`. Guardrails: `no-console-guard.test.ts`, `no-console-clinical-views-guard.test.ts`, `no-console-focused-modules-guard.test.ts`.

### QA-ROLE-01 — Atenciones clínicas (jun 2026)

**Backend:** `api/permissions.py` — `AtencionPermission` + `filter_atencion_queryset_for_user` en `turnos.views.AtencionViewSet` (ruta activa `/api/atenciones/`).

| Rol | list/retrieve | create/update/cerrar |
|-----|---------------|----------------------|
| admin/staff/superuser | Sí (global) | Sí |
| médico | Propias + **todas las GUARDIA** (tablero compartido; no aplica si ámbito solo ambulatorio) | Propias + **mutación en GUARDIA** (editar/cerrar/derivar aunque sea ajena); ambulatoria ajena sin acceso |
| secretaría | Sí (global) | Sí (p. ej. Guardia + `iniciar-guardia` con `medico_id`) |
| enfermería | Sí (global, solo lectura) | No |
| paciente | Propias | No |
| laboratorio, sin rol | No | No |

**Frontend:** `canAccessAtenciones`, `canAccessGuardia`, `canOperateAtenciones` en `permissions.ts`; guard en `/atenciones` y `/guardia`; sidebar «Guardia» visible para secretaría (sin «Atenciones Clínicas»); botón editar oculto sin `canOperateAtenciones`; `AtencionDetailDrawer` usa `canOperate` / `canOperateAtenciones` (no `rol !== PACIENTE`).

## Pantallas críticas y flujos de usuario

**[OBSOLETO]** ~~Inferidos solo desde documentación de backup…~~ — **Confirmado en código:** órdenes LIMS, detalle micro por tabs, estudios complementarios.

## Endpoints consumidos (inferido desde scripts de backup)

| Uso aproximado | Endpoint |
|----------------|----------|
| Auth | `/api/auth/login/`, `/api/auth/current-user/` |
| Turnos | `/api/turnos/` |

Lista completa de API en `DOC_API_ENDPOINTS.md`.

---

## Inconsistencias con backend

**[OBSOLETO parcial]**
- ~~No se puede afirmar qué endpoints usa una SPA inexistente en el repo.~~ — La SPA existe; ver servicios en `frontend/src/services/`.
- El backend documenta compatibilidad con prefijos `catalogos/` y `archivos-medicos/`; el frontend consume alias `lab/` (equivalente a `laboratorio/`).

## Deuda técnica visual o funcional

- **[OBSOLETO]** ~~Ausencia total de UI versionada~~ — UI versionada en `frontend/` (monorepo).
- Riesgo de **drift** entre frontend y alias `lab/` vs `laboratorio/` (mitigado: backend usa mismas clases ViewSet).
- **`window.prompt` en acciones con motivo** — **resuelto (jun 2026):** reemplazado por `MotivoDialog` MUI (`frontend/src/components/common/MotivoDialog.tsx`) en microbiología (`MicrobiologiaEstudioDetalle`, `AntibiogramaPanel`, `AisladosIdentificacionPanel`, `InformesMicrobiologiaPanel`) y en agenda EMR (`TurnoModal.tsx`: cancelar, no asistió, reprogramar).

---

## Riesgos o inconsistencias

- CORS en `DEBUG=True` permite todos los orígenes (`CORS_ALLOW_ALL_ORIGINS`) — impacto solo backend, pero el cliente “típico” asumido en settings no está acá.

---

## Pendiente de confirmar

- Ubicación y stack del cliente EMR+LIMS real (React, otro).
- Si Storybook o assets estáticos existen fuera del repo.

---

## Frontend EMR+LIMS (`frontend/`) — actualización UI-2

> Las secciones anteriores de este documento reflejan un escaneo previo sin SPA. La aplicación React vive en **`frontend/`** (carpeta normal del monorepo; antes gitlink `417e9a2` en repo histórico `emr-frontend`).

**Stack:** React + TypeScript + MUI + React Router; cliente HTTP con sesión/cookies; tests CRA/Jest.

### Menú superior, listados y formularios

La navegación web comparte las rutas y reglas de visibilidad de `components/layout/navConfig.tsx`. Desde 1024 px, `TopNav` agrupa los accesos en una barra horizontal. Por debajo de ese ancho, el botón de menú abre las mismas secciones desde arriba con `SidebarContent`. La página usa todo el ancho disponible.

- `filterByRole` y `getNavSections` determinan qué entradas muestra el menú. `App.tsx` conserva los controles de acceso a las rutas. El servidor sigue autorizando cada operación y delimitando los datos disponibles para el usuario.
- `theme/buildAppTheme.ts` reúne los temas claro y oscuro, las tablas, el foco visible y los controles de acceso y registro. La paginación usa español por defecto y respeta las opciones de cada pantalla.
- `components/common/PageHeader.tsx` presenta título, contexto y acciones. `components/common/pageLayoutSx.ts` comparte estilos de filtros, tablas y formularios. `emptyStateMessageSx` mantiene a la vista el mensaje de una tabla vacía en el teléfono.
- En Órdenes LIMS y Pendientes, `components/lims/ListadoLimsRetornoProvider.tsx` conserva en memoria los filtros elegidos al abrir el detalle y volver. Descarta esa selección al salir del recorrido, cambiar de usuario o perfil efectivo, cerrar sesión o recargar. No guarda filas de la API ni escribe la búsqueda en la URL, el almacenamiento del navegador o los registros.
- La orden se abre en una pantalla propia. La carga mantiene visibles los datos de identificación disponibles. Enter conserva el avance entre campos y el guardado de los valores editados. «Guardar avance», «Guardar e informar parcialmente» y «Validar y liberar» conservan sus condiciones según el perfil y el estado de la orden. La liberación requiere una acción explícita. Una franja fija reúne paciente, orden, fechas, avisos cortos (el detalle se abre al tocarlos) y las acciones, incluidas las de guardar y validar. Junto a cada campo se ve el valor del análisis inmediatamente anterior. La conclusión u observaciones sin guardar no se pierden con el guardado por Enter, y «Guardar avance» las guarda aunque no haya valores nuevos.
- En Resultados, «Guardar avance» guarda las filas con tubo recibido y avisa cuáles quedan pendientes. Tanto «Guardar avance» como Enter excluyen los cálculos que dependen de un valor pendiente sin tubo recibido.
- Al salir de Resultados se conserva el borrador en memoria por usuario y orden (`utils/limsCargaBorrador.ts`). Al volver, si el servidor muestra un valor, una observación o una conclusión distinta de la original, se conserva la versión del servidor y se avisa. Recargar o cerrar descarta los borradores. La confirmación de salida se solicita mientras el formulario está abierto con cambios pendientes.
- En la carga de resultados, `agruparBloquesCarga` une en una sola tabla los exámenes individuales consecutivos. Es solo presentación: respeta el orden del informe y el recorrido con Enter. Los paneles, el hemograma y la entrada por ticket conservan su tabla.
- Las confirmaciones usan `confirmar` y los avisos que deben leerse usan `avisar`, ambos de `components/common/ConfirmDialog.tsx`. `ConfirmDialogHost` se monta una vez en `App.tsx`. El clic fuera del diálogo no responde y las acciones destructivas inician el foco en «Cancelar». No usar `alert`, `confirm` ni `prompt` del navegador.
- `DataContext` inicia con la sesión en carga. `ProtectedRoute` espera esa consulta antes de redirigir al login.
- `components/ResumenDelDia.tsx` muestra en el inicio los próximos turnos y el total de pendientes de laboratorio, según el acceso del rol.
- La fuente Inter se sirve desde `src/assets/fonts`, sin pedidos a terceros.
- En Paciente 360, las tarjetas de la columna lateral toman la altura de su contenido y la línea de tiempo conserva su desplazamiento.

### Rutas LIMS — UI-2 Microbiología

| Ruta | Componente |
|------|----------------|
| `/laboratorio/microbiologia` | `MicrobiologiaHub` (redirige a estudios) |
| `/laboratorio/microbiologia/estudios` | `MicrobiologiaEstudios` |
| `/laboratorio/microbiologia/estudios/:id` | `MicrobiologiaEstudioDetalle` (tabs) |
| `/laboratorio/microbiologia/catalogos` | `MicrobiologiaCatalogos` |

**UI-1 (sin cambios):** `/laboratorio/ordenes`, `/laboratorio/ordenes/:id`. No se modifica `/solicitudes` EMR.

### LIMS B2-C — Carga de resultados con muestra

- **Pantalla:** `OrdenLimsDetalle` → tab **Resultados** → `CargaResultadosLims`.
- **API:** `GET /lab/muestras-transaccionales/?solicitud=<id>`; `POST …/cargar-resultados/` con `muestra_id` opcional por ítem.
- **UX:** selector de muestra por determinación; badge **Requiere muestra** y **Tipo requerido** según catálogo `TipoExamen` (`requiere_muestra`, `tipo_muestra_requerida`); solo muestras **RECIBIDA / CONSERVADA / EN_PROCESO**; opciones filtradas al tipo requerido.
- **Validación frontend (B2-C):** bloquea submit si `requiere_muestra` sin muestra o si la muestra no coincide con `tipo_muestra_requerida`; el backend sigue siendo fuente de verdad.
- **Payload:** `muestra_id` solo si hay selección (no se envía `null` ni string vacío).
- **Errores:** `formatLimsHttpError` — 403/404/500 con mensajes genéricos; 400 muestra mensaje DRF (`error`/`detail`) sin loguear respuesta completa.
- **Privacidad:** etiquetas de muestra por id + tipo + estado (no `console.log` de payload/orden/muestra).
- **Roles:** carga editable solo con `canOperateLims` (admin/laboratorio), igual que UI-1.
- **Tests:** `frontend/src/utils/limsCargaMuestra.test.ts` (validación y payload).

### Componentes principales (UI-2)

- **Páginas:** `MicrobiologiaEstudios`, `MicrobiologiaEstudioDetalle`, `MicrobiologiaCatalogos`, `MicrobiologiaHub`.
- **Panels (tabs detalle):** `EstudioMicroResumenTab`, `SiembrasLecturasPanel`, `AisladosIdentificacionPanel`, `AntibiogramaPanel`, `InformesMicrobiologiaPanel`.
- **Badges:** `MicroBadges.tsx` (`EstudioMicrobiologiaEstadoBadge`, `AisladoEstadoBadge`, `AntibiogramaEstadoBadge`, `InformeMicrobiologiaEstadoBadge`, `InterpretacionAntibioticoBadge`).

### Servicios API (cliente)

- **`frontend/src/services/limsMicroApi.ts`:** prefijo canónico `/lab/microbiologia/...` (medios, estudios, siembras, lecturas, microorganismos, aislados, identificaciones, antibióticos, antibiogramas, resultados, informes + acciones `iniciar`, `cancelar`, `marcar_informado`, `descartar`, `completar`, `emitir`, `validar`, `anular`). Listados relacionados con estudio aceptan **`?estudio_id=<entero positivo>`** server-side; valores inválidos → **HTTP 400** (jun 2026).
- Re-export desde `limsApi.ts`; errores visibles LIMS/micro vía `getSafeClinicalActionMessage` (toasts) o mensajes seguros por status (PDF).

### Permisos visuales (`frontend/src/utils/limsAccess.ts`)

| Función | Quién |
|---------|--------|
| `canAccessMicrobiologia` | ADMIN, LABORATORIO, MEDICO (lectura) |
| `canOperateMicrobiologia` | ADMIN, LABORATORIO |
| `canValidarInformeMicro` | ADMIN |
| `canEditMicroCatalogos` | ADMIN |

Médico: sin acciones operativas. Backend sigue siendo fuente de verdad en 403.

### Validaciones ejecutadas (UI-2, mayo 2026)

```bash
cd frontend && npx tsc --noEmit && npm run build
CI=true npm test -- --watchAll=false --runInBand
```

Resultado: TypeScript OK, build OK, **11 suites / 25 tests** OK.

### LIMS B3-frontend-validación [IMPLEMENTADO — jun 2026]

Relevamiento y validación del SPA microbiología existente (UI-2) contra backend B3.x.

**Rutas confirmadas:** `/laboratorio/microbiologia`, `/laboratorio/microbiologia/estudios`, `/laboratorio/microbiologia/estudios/:id` (5 tabs), `/laboratorio/microbiologia/catalogos`.

**Pantallas cubiertas (confirmado por código):**

| Dominio | UI |
|---------|-----|
| Estudios | listado + detalle + acciones `iniciar` / `cancelar` / `marcar-informado` |
| Siembras / lecturas | tab «Siembras y lecturas» |
| Aislados / identificaciones | tab «Aislados» |
| Antibiogramas / resultados | tab «Antibiograma» |
| Informes | tab «Informes» (`emitir`, `validar` admin, `anular`) |
| Catálogos | medios, microorganismos, antibióticos (escritura admin) |

**Contrato API:** `limsMicroApi.ts` alinea prefijo `/lab/microbiologia/...` con todos los endpoints backend B3.1–B3.4. Re-export vía `limsApi.ts`.

**Correcciones aplicadas (bugs mínimos):**

1. **Crecimiento lectura:** el selector usaba `AUSENTE` (inválido en backend); corregido a `SIN_DESARROLLO` + `MIXTO` (`SiembrasLecturasPanel.tsx`, `types/lims.ts`).
2. **Estudio cancelado:** tabs operativas ocultaban formularios solo si `estado === CANCELADO` (corregido en B3-frontend-validación-A).

**B3-frontend-validación-A [IMPLEMENTADO — jun 2026]:** `CANCELADO`, `VALIDADO` e `INFORMADO` bloquean operación técnica en UI. Helpers: `limsAccess.ts` (`isMicroEstudioCerrado`, `canOperateMicroEstudioTecnico`, `canMarcarMicroEstudioInformado`); constante en `types/lims.ts`. Alert en detalle; datos históricos visibles; «Marcar informado» solo desde `VALIDADO`. Backend (`ESTADOS_BLOQUEAN_OPERACION_MICRO` + `assert_estudio_micro_operable`) es fuente de verdad. Test Jest: `limsAccess.test.ts`.

**B3-frontend-validación-A [VALIDADO — jun 2026]:** revalidado con PostgreSQL: `TestEstudioMicroCerradoOperacionAPI` 4/4; `test_microbiologia_*` 165/165; regresión LIMS 315/315. Paquete Codex: `docs_synesis/B3_VALIDACION_A_CODEX_AUDIT.md`.

**B3-frontend-UX [PARCIAL — jun 2026]:**

- **[IMPLEMENTADO]** Picker solicitud/muestra al crear estudio (`MicrobiologiaEstudios.tsx`): `listSolicitudesExamen`, `listMuestrasPorSolicitud`, muestras `RECIBIDA`/`CONSERVADA`/`EN_PROCESO` vía `limsMicroUx.ts`; ingreso manual en acordeón avanzado.
- **[IMPLEMENTADO — jun 2026]** Detalle micro (`MicrobiologiaEstudioDetalle.tsx`) envía `?estudio_id=` en listados filtrados vía `limsMicroApi.ts` (backend: `_apply_estudio_id_query_filter` en `views_microbiologia.py`).
- **[GAP]** E2E browser micro: sin Playwright/Cypress en repo (E2E-1/E2E-1-A jun 2026 validan flujo crítico y cierre micro en backend: `test_lims_flujo_critico.py`).
- Tests Jest: `limsAccess.test.ts`, `limsMicroUx.test.ts` (además de `limsCargaMuestra.test.ts` B2-C).
- **PDF-1-FE (jun 2026) [IMPLEMENTADO]:** botón «Descargar informe PDF» en `OrdenLimsDetalle.tsx`; servicio `downloadInformeLimsPdf` / `getInformeLimsPdfBlob` en `limsApi.ts` (`GET /lab/solicitudes/{id}/informe-pdf/`, `responseType: blob`); helpers `limsDownload.ts` (filename seguro, errores 403/404/500); permiso UI `canDownloadInformeLimsPdf` (admin/laboratorio/médico). Sin `/media/`, sin logs sensibles, URL temporal revocada vía `triggerBlobDownload`. Tests: `limsAccess.test.ts`, `limsDownload.test.ts`.
- Portal paciente / QC / CLSI-EUCAST / PDF profesional: fuera de alcance.

**Seguridad frontend:** sin `console.log`/`console.error` sensibles en componentes LIMS/micro (confirmado por grep). Errores visibles con mensajes seguros por acción (`getSafeClinicalActionMessage`) o por status HTTP (descarga PDF).

**Validaciones ejecutadas (jun 2026):**

```bash
cd frontend && npm exec -- tsc --noEmit          # OK
cd frontend && npm run build                     # OK
CI=true npm test -- --watchAll=false --runInBand src/utils/limsCargaMuestra.test.ts  # 6/6 OK
./emr_env/bin/python manage.py check             # OK
./emr_env/bin/python manage.py makemigrations --check --dry-run  # sin cambios
./emr_env/bin/pytest laboratorio/tests/test_microbiologia_*.py -q --reuse-db  # 161/161 OK
```

### Fuera de alcance UI-2

PDF, firma digital, QC/equipamiento, portal paciente, endpoints legacy `/solicitudes-examen/` y `/resultados-examen/`.

---

### Turnos — permisos UI (C5.8.2, mayo 2026)

Alineado con matriz backend C5.8.1 (`turnos.views.TurnoViewSet`).

| Archivo | Rol |
|---------|-----|
| `frontend/src/utils/turnoPermissions.ts` | Helpers `canCreateTurno`, `canEditTurno`, `canDeleteTurno` (siempre false) |
| `frontend/src/pages/Turnos.tsx` | Oculta “Nuevo Turno”, slots y franjas si no puede crear; laboratorio: mensaje; enfermería: banner solo lectura |
| `frontend/src/components/TurnoModal.tsx` | `forceReadOnly`; médico bloqueado para rol `MEDICO`; paciente bloqueado para `PACIENTE` |

- No hay botón eliminar (DELETE → 405 en API).
- **Estado del turno:** chip de solo lectura en `TurnoModal`; cambios vía acciones POST (`confirmar`, `cancelar`, `reprogramar`, `marcar-realizado`, `marcar-no-asistio`). **C5.10.1:** inicio clínico vía `iniciarAtencionTurno`. **C5.10.2:** `createAtencion` marcado `@deprecated` (compat); agenda no debe usarlo. No PATCH `estado`.

### Turnos — acciones de estado (C5.9.2)

| UI | API |
|----|-----|
| Botones en `TurnoModal`: Confirmar, Cancelar, Marcar realizado, No asistió | `POST .../confirmar/`, `cancelar/`, `marcar-realizado/`, `marcar-no-asistio/` |
| Crear / abrir consulta (médico) | `POST .../iniciar-atencion/` vía `iniciarAtencionTurno` (C5.10.1) |
| Cerrar atención | `POST .../cerrar/` vía `closeAtencion` (C5.10.1-A; antes `/cerrar_atencion/` legacy) |
| `TurnosMedico.tsx` | **No enrutado** en `App.tsx`; migrado a `iniciarAtencionTurno` por si se reactiva |
| Chip de estado (solo lectura) para todos los roles | PATCH/PUT `estado` bloqueado (400) |
| Guardar con cambio de fecha/médico/recurso | `POST .../reprogramar/` (motivo vía `MotivoDialog`); crea turno nuevo + cancela anterior + historial; franja de agenda del médico; consulta queda pendiente de aceptación del paciente (aviso en alert) |
| Portal / app: aceptar o rechazar reprogramación | Si `requiere_aceptacion_paciente` (consulta **o** estudio): botones «Aceptar/Rechazar nuevo horario» (`confirmar` / `cancelar`) |
| Agenda: DNI inexistente | `PacienteAgendaSelect` en `TurnoModal` / `ProgramacionTurnoForm`: alerta + «Crear paciente» → `PacienteFormDialog` (DNI prefilled) → selecciona la ficha y sigue el turno |
| `cancelarTurno(id, motivo)` en `api.ts` | Motivo obligatorio (prompt mínimo) |
| Pedidos de estudio (bandeja) | `/estudios-complementarios/pedidos` — tipificar + agendar desde foto |
| Catálogo agenda estudios | `/estudios-complementarios/catalogo-agenda` — médico↔tipo y tipo↔sala |
| Portal / app: Estudio | **No** reserva/confirmación/reprogramación de estudios; alta de pedido foto deshabilitada (403). Solo consulta con slots |
| Portal Mis turnos | Confirmar `RESERVADO` solo en **consultas**; estudios: mensaje a contactar secretaría |

### Turnos — sync multi-secretaría (fase híbrida)

| Pieza | Rol |
|-------|-----|
| `GET /api/turnos/revision/` | Stamp `max(updated_at)\|count` del alcance del usuario |
| `useLiveRefresh` + `getTurnosRevision` | Poll ~1s del stamp; `refreshTurnos` / slots solo si cambia |
| `notifyTurnosChanged` + BroadcastChannel | Inmediato en la misma PC / otras pestañas |
| Agenda `/turnos`, SlotPicker, portal, estudios | Cableados a `getRevision` |
| Móvil | `GET /api/movil/turnos/revision/` + mismo patrón en home/detalle/reservar |

**No** hay WebSocket/SSE en esta fase (Gunicorn WSGI, sin Redis). WebSocket Channels queda deuda en `DOC_RIESGOS_DEUDA_TECNICA.md`.

- Validación: `cd frontend && npm run build && npm exec -- tsc --noEmit`.

### Móvil — pagos CBU (TURNOS-M06, dic 2026)

Solo app móvil (`mobile/`); el portal web no cambia. Lógica pura en `mobile/src/lib/reservaCbu.ts` (probada en `mobile/tests/client.test.mjs`).

| Pantalla | Quién | Qué hace |
|----------|-------|----------|
| `/reserva-online` | Paciente con `reserva_consulta.circuito = TRANSFERENCIA_CBU` | Profesional (una reserva en trámite por especialidad) → día habilitado → horario; cotiza al elegir; muestra médico, fecha (hora de Argentina), total ARS, precio especial / cobertura no atendida / sin facturar a la OS, aviso de urgencias, condiciones completas del servidor y casilla de aceptación apagada y ligada a la cotización. «Retener horario por 2 horas». Revalida `/me/` antes de retener. Nunca usa el POST directo. |
| `/transferencia?id=` | Paciente dueño | CBU y titular (texto seleccionable) SOLO con retención vigente; contador con la hora del servidor; vencida retira instrucciones y vuelve a la agenda. Comprobante JPG/PNG ≤ 8 MB, lado ≥ 200 px, con `File.pickFileAsync` (expo-file-system), vista previa local y confirmación; multipart `archivo` con nombre genérico. En revisión no pide otro pago; corrección muestra motivo y permite reenviar; confirmada enlaza el turno vigente. |
| `/mis-pagos` | Paciente | Reservas en trámite y anteriores; el recibo muestra el turno original y el enlace va al turno vigente (`turno_vigente_id`). Accesible desde «Mis turnos» aunque se apague la venta nueva. |
| `/pagos-verificar` | `puede_verificar_transferencias` | Bandeja autorizada (sin totales): paciente, médico, fecha, monto, sede. Comprobante a memoria solo al abrirlo (`apiImagen`). Confirmar exige acreditación verificada, referencia válida y confirmación explícita; corregir/descartar exigen motivo y confirmación. |

**[TURNOS-M06c] Anticipación en días hábiles:** `/reserva-online` muestra el plazo del médico (`textoPlazo`: «al menos N días hábiles completos… Podés elegir turnos desde el …») y arma los días con `fechasReserva`, que arranca en `fecha_minima_reserva` del servidor y mantiene la ventana desde allí (aun con plazos > 60 días); nunca ofrece días u horarios previos. «Hoy» sale de la hora del servidor (`fecha_servidor` → desfase), no del reloj ni del huso del teléfono. Refresca al cambiar de médico, al volver a la pantalla, al cambiar la fecha en Argentina (revisión cada 30 s) y ante un plazo desactualizado (respuesta de horarios con otro plazo o error `anticipacion_minima` al cotizar/retener): aplica el plazo del servidor e invalida día, horario, cotización y aceptación. `/configurar-consultas` (médico): campo «Anticipación mínima en días hábiles» (entero ≥ 2, ayuda «Como mínimo tienen que pasar dos días hábiles completos entre la reserva y el turno»), botón «Volver al mínimo»; el PUT envía solo `anticipacion_minima_dias_habiles` (nunca horas). Lógica pura en `reservaCbu.ts` / `turnoConfiguracion.ts`, probada en `client.test.mjs`.

Compatibilidad: sin `circuito` o con `SIN_COBRO` se conserva M03 (`/reservar`); reprogramar un turno pagado sigue en `/reservar` sin nuevo cobro. `api`/`apiUpload`/`apiImagen` validan institución y token al terminar y antes de actuar sobre un 401; HTTPS al origen configurado, sin redirecciones y con timeout. Sincronización con `useLiveRefresh` (15 s, primer plano, sin superposición). El enrutado de push y el opt-in de verificadores quedan para M07.

### Móvil — avisos de asistencia y notificaciones de pago (TURNOS-M07c, dic 2026)

Solo app (sin cambios de servidor). Consume `aviso_asistencia` y `POST /api/movil/turnos/{id}/respuesta-asistencia/` (M07a) y el `data` de push `{institucion, tipo, reserva_id}` (M07b). Lógica pura en `mobile/src/lib/avisoAsistencia.ts` y `avisoDestino.ts`; UI compartida en `components/AvisoTurnoRespuesta.tsx`.

- **Presencial** (`tipo=PRESENCIAL`): si el servidor informa `elegible` + `acciones` y la ventana `apertura ≤ ahora < cierre` sigue abierta (hora del servidor), Inicio muestra un emergente «Sí, asistiré» / «No asistiré» y la misma respuesta queda en la tarjeta del próximo turno, en «Mis turnos» y en «Mis estudios» (accesible si se cerró el emergente). «No asistiré» pide confirmación explícita (en estudios aclara que la indicación se conserva). Un único POST `{respuesta, inicio: fecha_hora_inicio original, confirmar_liberacion}` (`true` solo al confirmar); nunca `/confirmar/` + `/asistencia/`. Bloqueo contra doble envío; tras éxito, conflicto o error se relee. Sin propuesta de secretaría pendiente (rige aceptar/rechazar) ni consulta en curso. Para cambiarlo: secretaría, en persona.
- **Pagado por app** (`PAGADO_APP`): solo recordatorio de la víspera (nunca el día del turno, aunque el cierre llegara tarde), sin cancelar ni pedir asistencia. «Cambiar horario» en el emergente solo con `REAGENDAR`, `puede_reprogramar` y hasta `reagendar_hasta` (14:00:00 inclusive). La tarjeta normal conserva «Reprogramar» según M01–M03 aun antes del aviso. Etiquetas: «Reservado» (presencial sin «falta confirmar») y «Confirmado · abonado».
- **Legacy / servidor anterior** (sin objeto): flujo previo intacto (`turnoMananaSinRespuesta` excluye turnos con aviso). Turnos de ventanilla siguen visibles.
- **Coordinación** (reemplaza el `Set` global de Inicio): `crearCoordinadorAvisos` en memoria, clave clínica:usuario:rol + sesión + turno + horario (al segundo) + clase; un emergente a la vez, el turno más cercano primero, sin repetir, encadenando el siguiente al cerrar; cambio de sesión/usuario/clínica descarta lo mostrado y las respuestas en vuelo. No se superpone con un llamado activo (`hayAlertaLlamadoActiva`). Nada se persiste.
- **Reloj**: desfase = `hora_referencia` − reloj del teléfono; fechas/horas en Buenos Aires (UTC−3). `useRefrescoPorInstantes` (en `turnoVivo.ts`) relee al cruzar apertura, cierre, `reagendar_hasta` y `reprogramar_hasta` aunque la revisión no cambie, al volver de segundo plano si se cruzó un instante y al recuperar foco; solo con la pantalla en foco (Inicio, Mis turnos y detalle ya no sondean detrás de otra pantalla). Inicio serializa refrescos (`crearCoalescedor`).
- **Notificaciones**: `destinoNotificacion` decide rutas internas fijas: pagos del paciente (`reserva_cbu_confirmada|correccion|descartada`) → `/mis-pagos`; verificador (`reserva_cbu_nuevo_comprobante|revision_pendiente`, médico/secretaría con `puede_verificar_transferencias`) → `/pagos-verificar`; ambas pantallas releen al enfocar. Exige institución de la sesión, tipo conocido y `reserva_id` positivo; ignora rutas/URL del payload y nunca cae al turno con un tipo de pago. Avisos de turno previos (`asistencia_presencial`, `recordatorio_turno`, laboratorio con `turno_id`) y llamados sin cambios. Arranque en frío y app abierta: una sola navegación por notificación (`crearRegistroAperturas`), recién con la sesión lista.
- **Ajustes**: verificadores (no pacientes) pueden activar «Avisos de transferencias» con confirmación explícita (registra el push; no concede funciones ni activa el seguimiento de llamados). **Inicio** agrega «Mis pagos» si el piloto está activo o hay reservas propias (aun con piloto apagado); sin reservas ni piloto, Inicio no cambia.
- **Detalle del turno** (`app/turno/[id].tsx`, segunda pasada): usa la hora del servidor (desfase de `hora_referencia`) e `instantesRefresco`, así que al cruzar apertura, cierre o el límite de las 14:00:00 la pantalla cambia sin esperar otra revisión; no sondea con la pantalla detrás. Con aviso no ofrece `/confirmar/` (salvo «Aceptar nuevo horario» de una propuesta de secretaría) ni «Voy a asistir». **Presencial**: solo «Sí, asistiré» / «No asistiré» (`AvisoTurnoRespuesta`, mismo POST) dentro de la ventana y sin «Reprogramar» en la app. **Pagado por app**: sin cancelar ni «Rechazar nuevo horario» (que cancela) desde la app; conserva «Reprogramar» antes del aviso (M01–M03) y durante la víspera (`REAGENDAR` hasta `reagendar_hasta`). Pasos y avisos de alta adaptados por tipo. Legacy / servidor anterior: flujo previo intacto.
- **Registro push atado a la sesión**: `enableReminders` (también vía `tryEnablePushSilent`) captura la vigencia de la sesión antes de pedir permisos y token Expo (`capturarVigenciaSesion` en `lib/api.ts`: época que sube con cada login, logout o cambio de institución, sin guardar el token) y la verifica antes y después del `POST /push/` (`lib/avisoRegistroPush.ts`). Si la sesión cambió, aunque se vuelva al mismo usuario o clínica, no registra ni informa éxito.

### Móvil — llamados y «Estoy en sala» (TURNOS-M08d, dic 2026)

Solo app paciente. No cambia el servidor, el portal ni el escritorio. Usa los contratos M08b: `GET/POST /api/movil/llamado-activo/` y `GET /api/movil/recepcion/hoy/`.

- **Llamados** (`lib/llamadoCoordinador.ts`, lógica pura; `lib/llamadoPoll.ts`; aviso `components/AnuncioSalaLlamado.tsx`):
  - Push, toque de notificación, sondeo (4 s), regreso a primer plano y arranque solo piden un GET. Hay un GET a la vez, y un pedido que llega durante otro se repite al terminar. Antes del login, por ejemplo en una apertura en frío, no se ejecuta nada.
  - La alerta sale solo de un GET autorizado de la sesión vigente. El destino lo da el GET, nunca el push ni el `tipo`. Con la app en primer plano, la notificación de llamado no muestra banner, no suena ni queda en la lista.
  - El aviso se dibuja en la raíz con un `Modal` controlado, no con `Alert`. Hay uno solo a la vez y cada uno tiene su ficha, así que el botón de un aviso viejo no confirma nada.
  - Estos casos cierran el aviso y cortan sonido y vibración: un GET inactivo o incompleto, uno de otra institución, un 401/403 o un cambio de sesión, rol o clínica. Un llamado nuevo corta el anterior. Un fallo de red conserva el aviso.
  - «Ya voy» envía `{llegada_id, llamado_en}` con el ISO original del GET, sin pasar por `Date`. Agrega `institucion` solo si el GET confirmó la misma institución configurada: con código vacío del servidor no se envía. Nunca manda un cuerpo vacío.
  - Las claves se comparan por instante al microsegundo, así que `-03:00` y `Z` equivalen. Tras un éxito, o un 409/400, esa clave queda silenciada en la sesión: ventanilla puede seguir en `LLAMADO`, y el silencio se mantiene al volver al foco. Un fallo de red o 5xx permite reintentar.
  - El POST en vuelo lleva un token: el `finally` de una sesión anterior no toca el POST de la nueva.
  - La prueba de Ajustes (Expo Go) es solo local (`probarAlertaLocal`): no consulta ni confirma llamados, y no corre si hay un llamado en pantalla.
- **Llegada** (`lib/estoyEnSala.ts`):
  - Con `servidor_ahora` y `ventana_desde`/`ventana_hasta` se usa la hora del servidor. La ventana abre en el máximo entre las 00:00 argentinas del día de la cita y `ventana_desde`, y cierra al alcanzar `ventana_hasta`.
  - Inicio, Mis turnos, detalle y Mis estudios releen `/recepcion/hoy/` al abrir o cerrar cada ventana y al cruzar la medianoche argentina, aunque no haya turnos listados ni cambie la revisión.
  - Mis turnos filtra por día con la fecha argentina.
  - Se exige el ítem del turno: si hay lista y falta el ítem, no se ofrece. El respaldo para servidores viejos sin lista solo vale con `turno_hoy_id` exacto. Sin `servidor_ahora` se conserva el flujo previo.
  - El ítem tiene que ser de ESTE horario: en el servidor (`movil/views_recepcion.py`) `ventana_hasta` es el inicio del turno, así que se exige que coincida al milisegundo con `fecha_hora_inicio` (da igual si viene en UTC o en `-03:00`, `itemCoincideConInicio`). Si el mismo id llega con un horario en `/turnos/` y otro en `/recepcion/hoy/` (p. ej. reprogramado entre las dos consultas), no se ofrece.
  - Mis estudios no filtra por el reloj del teléfono al cargar: decide en pantalla con la hora del servidor. Muestra la cita en ventana, anunciada y esperando el llamado aunque haya pasado el horario, o de hoy (fecha argentina) hasta 1 min después del inicio. La ventana no se extiende. El resultado queda ligado a la sesión de la API del pedido.
  - Con A anunciado y B elegible, Inicio ofrece B aparte. El POST siempre lleva `turno_id` explícito: nunca hay POST `{}` y solo puede haber un POST en vuelo.
  - Si la respuesta es de otro turno, no se muestra su código ni su pago. La respuesta de otra sesión se descarta.
  - El resultado queda en la pantalla, sin emergente, para no tapar el aviso de asistencia ni el llamado.
  - El texto es el mismo en las cuatro pantallas (`textoLlegada`). `mensaje_pago` (pagado online) prevalece sobre el mensaje de ventanilla y conserva el código. Los ítems bloqueados no traen pago y no lo muestran.
- **Emergente de llegada en Inicio** (`components/AnuncioSalaLlegada.tsx`, coordinador `crearAvisoLlegada` en `lib/estoyEnSala.ts`):
  - Pregunta «¿Ya llegaste a la clínica?» por una cita a la vez, con la hora argentina y el profesional o estudio (sin importes ni cuentas). Ofrece «Estoy en sala» o «Ahora no». Nunca anuncia solo: el POST sale únicamente del toque.
  - Prioridad: llamado vigente («Ya voy») > aviso de asistencia (M07) > llegada. Ante uno prioritario se retira sin contarse como descartado y vuelve al terminar. Un aviso de asistencia abierto no frena el llamado: el sondeo y la alerta siguen, y el aviso de asistencia se retira (ver abajo).
  - «Ahora no» se recuerda por sesión, cita e inicio. Reprogramar (otro inicio) es otra cita. No insiste en cada sondeo ni foco.
  - Solo usa una carga completa de Inicio: `/turnos/` y `/recepcion/hoy/` se piden juntas (`Promise.allSettled`) y el emergente solo toma datos de una carga en la que respondieron las dos. Si una falla, no se reutilizan datos de cargas anteriores. Las cargas llevan número (`gen`): una respuesta que llega fuera de orden se descarta.
  - Antes del POST: el toque reserva el envío solo si la cita es la visible de esta sesión. Después se pide una carga nueva, y se envía solo si esa carga empezó después del toque, es la última, respondieron las dos consultas, Inicio sigue en foco, la sesión de la API es la original, no hay llamado ni aviso de asistencia y la cita sigue elegible con esos datos (`turnoParaEnvioLlegada`). Si no, el aviso se cierra sin enviar.
- **Sesión efectiva del emergente**: es el contexto (clínica:usuario:rol) más una identidad opaca de la sesión de la API (sale de `capturarVigenciaSesion`; cambia en cada login y logout, aunque la cuenta y la clínica sean las mismas). `sincronizar(ctx, identidad)` da un número de sesión nuevo en cada cambio (A → B → A, logout/login) y olvida la cita visible, los descartes y el envío en vuelo. Nunca se decide solo por el texto del contexto.
  - La clave de cada cita es `ctx#sesión|turno|inicio`. Un botón, un descarte o un token de otra sesión no coincide con la nueva, así que no obtiene envío ni toca nada. Los anunciados, las citas cerradas y el resultado de Inicio llevan esa misma sesión, y los de A no aparecen en B ni al volver a A.
  - El coordinador es global pero en el render solo se lee (`previsualizar`). `sincronizar`, `evaluar` e `iniciarEnvio` corren en efectos o en la acción del usuario, nunca en un `useMemo` del render.
  - El diálogo de asistencia también exige la sesión de la API con la que se abrió.
- **Aviso automático de asistencia en Inicio (M07) con prioridad visual** (`components/AnuncioSalaAsistencia.tsx`, controlador puro `crearPanelAsistencia` y `candidatoVigente` en `lib/avisoAsistencia.ts`):
  - La pregunta automática (presencial, pagado por app y legacy), la segunda confirmación de «No asistiré» (texto `textoConfirmarLiberacion`) y los avisos de resultado de ese recorrido se dibujan con un `Modal` controlado en React, ya no con `Alert` nativo: un `Alert` abierto no se puede quitar y tapaba el llamado. Se mantienen textos, opciones, plazos y reglas de M07: presencial «Sí, asistiré» / «No asistiré» (con doble confirmación) / «Ahora no»; pagado por app solo recordatorio («Entendido» y, si corresponde, «Cambiar horario»), nunca cancela; legacy con `/confirmar/` + `/asistencia/`.
  - Un solo aviso a la vez: el panel cuenta como aviso de asistencia abierto, así que el emergente de llegada no se monta a la vez. Se muestra solo con Inicio en foco y sin llamado.
  - Al llegar un llamado validado (`suscribirLlamado`), la pregunta o la confirmación se retiran sin POST y se olvidan en el coordinador; al terminar el llamado, con Inicio en foco, se recarga y se vuelve a ofrecer con datos actualizados. Un resultado (respuesta ya enviada) no se retira: se oculta durante el llamado y se muestra después. Al perder el foco también se retira la pregunta y se ofrece al volver. Quien la descartó («Ahora no», «Volver», atrás de Android) no la vuelve a ver en la sesión.
  - Cada aparición tiene id propio y el panel se consume al tocar: un botón de un panel anterior (incluida la segunda confirmación) o un doble toque no actúan. Antes de ejecutar se exige el mismo panel, sin llamado, la misma clínica y la sesión de la API con que se abrió, y que el turno siga vigente con los datos más nuevos (mismo horario, ventana abierta por hora del servidor, sin respuesta previa); si no, se retira sin enviar. Cada carga nueva revalida el panel abierto. Un cambio de sesión limpia el controlador y el render solo muestra el panel si sigue siendo el actual.
  - El envío ya hecho no se repite (un POST por aviso, `iniciarRespuesta`) y su resultado se descarta si cambió la sesión. La tarjeta `AvisoTurnoRespuesta` de Inicio y otras pantallas, los avisos de laboratorio y los controladores de llamado y de llegada no cambian.
  - Reversión: volver a los `Alert.alert` de `preguntar`, `responderAviso` y `confirmarAsistenciaLegacy` en `mobile/src/app/index.tsx` y quitar `AnuncioSalaAsistencia.tsx`; sin datos ni servidor involucrados.

### Escritorio — ventanilla, tablero de recepción y reasignación de estudios (TURNOS-M08c, dic 2026)

Solo escritorio (sin cambios de servidor, portal ni app).

- **Cobertura del turno** (`components/turnos/ModalidadVentanilla.tsx`): la ficha sugiere `OBRA_SOCIAL` solo si hay una obra social real. Los códigos se normalizan (acentos, espacios, mayúsculas). `PARTICULAR` del catálogo (aunque traiga `obra_social_id`) significa sin cobertura, y las afiliaciones con `activo=false` se ignoran. Con datos insuficientes no se sugiere nada. Siempre se puede elegir cualquiera de las dos opciones. La elección manual vale solo para el paciente con el que se hizo (`EleccionModalidad {pacienteId, valor}` + `modalidadEfectiva`): al cambiar de paciente vuelve la sugerencia, tanto en `ProgramacionTurnoForm` como en `TurnoModal`. Para un alta de consulta o estudio presencial hecha por personal, una modalidad vacía bloquea el envío con «Elegí la cobertura del turno (particular u obra social).» y nunca se manda vacía. Ediciones, historial, reservas del paciente, procedimientos y cirugías no cambian.
- **Estudio fijo en `TurnoModal`**: el profesional y la sala se limitan a los habilitados para el tipo de estudio, sin tecleo libre. El alta se bloquea mientras carga la verificación, si falla (aviso sin detalle técnico) o si el recurso o el profesional no son elegibles (incluido el médico logueado).
- **Catálogo de agenda por tipo** (`listElegiblesAgendaEstudio(tipoEstudioId)` en `services/estudiosComplementariosApi.ts`, usado por `TurnoModal` y `ProgramacionTurnoForm`): lee `/estudios-complementarios/medico-tipos/` y `/estudios-complementarios/tipo-salas/` con `tipo_estudio`, `page_size=200` y `page` explícito, por las rutas locales fijas del cliente con la misma sesión. `next` solo indica si hay otra página (nunca se sigue su URL). Devuelve `{tipoEstudio, medicos, salas}` y descarta filas de otro tipo. Rechaza entero (`CatalogoAgendaIncompletoError`, sin lista parcial) si falla una página, la respuesta o una fila no son válidas, una página anuncia `next` sin filas o hay más de 8 páginas. El resultado queda atado a tipo + paciente + cuenta: un cambio cancela la respuesta pendiente, limpia el horario y descarta un profesional no habilitado. Si la lista está vacía o hubo error, no se ofrecen profesionales ni salas de toda la clínica para un estudio tipificado. En el alta directa, el envío también valida profesional y sala contra el catálogo vigente. El estudio sin tipo de catálogo sigue como antes. `pedidosEstudioApi` (`listMedicoTipos`/`listTipoSalas`, primera página) queda solo para sus otros consumidores.
- **Enlace de reasignación** (`useEnlaceAgendarEstudio` en `utils/agendarEstudioNavigation.ts`, usado por `pages/Turnos.tsx`): `/turnos?agendarEstudio=<id>&agendarSesion=<sesion_id>`. Lo cargado queda atado a la cuenta y al enlace: al cambiar cualquiera de los dos deja de exponerse en el mismo render y se descarta la respuesta vieja. La sesión se valida contra la orden recargada (`reasignable_tras_no_asistencia`). Un id inválido, una sesión inválida u obsoleta, un error de carga o la falta de permiso limpian ambos parámetros, con un aviso seguro. Si el enlace cambia con el panel abierto para el estudio, el panel se cierra; no se puede confirmar con otra orden u otra sesión. `asignar-turno` recibe `sesion_id`.
- **Tablero de recepción** (`pages/RecepcionTablero.tsx`): el distintivo «PARTICULAR PAGADO ONLINE» y el pase «A cola médico» se muestran solo con autorización explícita (`puedeVerPagoRecepcion`: cuenta activa con rol secretaría, enfermería o admin, o superusuario) **y** cuando el servidor envía `pagado_online`. No aparecen para médico, laboratorio, secretaría de laboratorio, roles desconocidos, cuentas inactivas ni sin cuenta. Cada sesión (usuario, rol, sedes, activo, autorización) remonta el tablero por `key`, así que no se arrastran cobertura, puesto, tabla ni acciones (tampoco entre dos secretarias). Las respuestas viejas del tablero, la cobertura, los puestos, las acciones, el sondeo de 15 s y el foco se descartan. Un 401/403 deja el tablero vacío y sin acciones. Pendiente pagado: un único `checkin-turno` con `pasar_a_medico:true` y el `puesto_sugerido_id` del servidor (o `null`), nunca el puesto de la cobertura. Llegada existente: solo `derivar-espera`. Hay bloqueo sincrónico de doble clic y la prioridad clínica sigue aparte. Un puesto actual que no figura entre los disponibles se muestra como opción deshabilitada, sin advertencia de MUI.

### Archivos y documentos clínicos (C6.2)

| Archivo | Cambio |
|---------|--------|
| `Sidebar.tsx` | Menú **Archivos** solo `medico`, `admin`, `paciente` |
| `ArchivosMedicos.tsx` | Descarga vía `downloadArchivoMedico`; sin botón eliminar |
| `apiService.ts` | Errores genéricos; `getArchivosPorConsulta` filtra por `consulta` |
| `DocumentosAdjuntos.tsx` | Descarga vía `apiService.downloadDocumento`; sin URL media directa |
| `types/index.ts` | `download_url`, `archivo_nombre`, `archivo_size` |

### Estudios complementarios EMR (C6.4.2) [IMPLEMENTADO]

| Ruta | Componente |
|------|------------|
| `/estudios-complementarios` | `EstudiosComplementarios.tsx` |
| `/estudios-complementarios/:id` | `EstudioComplementarioDetalle.tsx` |

**Servicios:** `frontend/src/services/estudiosComplementariosApi.ts` (re-export opcional desde `apiService.ts`).

**Tipos:** `frontend/src/types/estudios.ts`.

**Permisos UI:** `frontend/src/modules/estudios/permissions.ts`.

| Rol | Módulo sidebar | Acciones visibles |
|-----|----------------|-----------------|
| admin / superuser | Sí | CRUD metadata, estados, informes, validar, rectificar, archivos |
| médico | Sí | Crear, marcar realizado, informar, rectificar; **sin validar** |
| paciente | Sí | Solo estudios **ENTREGADO**; descarga si backend permite |
| secretaría / enfermería / laboratorio | **No** | — |

**Reglas UI:** estado solo lectura (chip); acciones POST; sin `/media/`; descarga blob; rectificación desde ENTREGADO (emitir → INFORMADO).

**Deuda:** visor/PACS; subida directa de archivo desde estudio (solo asociar `ArchivoMedico` existente); tests E2E dedicados.

**Validación (mayo 2026):** `npm exec -- tsc --noEmit` OK; `npm run build` OK.

**C6.4.2-A:** `UpdateEstudioComplementarioPayload` tipado aparte de create (sin `paciente_id` ni `estado` en PATCH). Jest/E2E dedicados: deuda.

### TURNOS-M09d — caja en recepción [IMPLEMENTADO en copia, apagada]

`RecepcionTablero` muestra «Caja» en cada turno y «Garantías pendientes» solo a médico o secretaría y solo si `GET /api/caja-presencial/estado/` informa la caja encendida. Componentes en `components/caja/`, cliente `services/cajaApi.ts`. Un reintento del mismo cobro reutiliza la referencia.

