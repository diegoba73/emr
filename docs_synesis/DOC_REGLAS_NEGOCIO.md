# DOC_REGLAS_NEGOCIO — Reglas funcionales reales

**Fecha de generación:** 30 de abril de 2026  
**Actualización (hardening mínimo LIMS):** 2 de mayo de 2026  
**Actualización (Fase A — máquina de estados `SolicitudExamen`):** 3 de mayo de 2026  
**Actualización (Fase B3.1 — Microbiología base):** 13 de mayo de 2026  
**Actualización (Fase B3.2 — Microorganismos / aislados / identificación):** 13 de mayo de 2026  
**Actualización (Fase B3.3 — Antibiograma microbiológico):** 13 de mayo de 2026  
**Actualización (Fase B3.4 — Informes microbiológicos):** 14 de mayo de 2026  
**Actualización (DOC-01 — política LIMS externo solicitudes genéricas):** 24 de junio de 2026  
**Actualización (alineación FSM/permisos orden LIMS vs código):** 12 de septiembre de 2026

**Jerarquía:** `REGLAS_INDICE.md`. Este archivo son **reglas generales**. Si hay conflicto, gana el código y después `reglas/` del dominio.

**Estados de orden LIMS [VIGENTE]:** `PENDIENTE` → `EN_PROCESO` → (`INFORMADO_PARCIAL` opcional) → `LISTO_PARA_VALIDAR` → `FINALIZADO`. Fuente: `laboratorio/solicitud_estado.py`, `DOC_ESTADOS_TRANSICIONES.md`. `[HISTÓRICO / Fase A]` en la **orden**: `TOMA_MUESTRA`, `VALIDADO`, `ENTREGADO`, `CANCELADO` (remapeados: `TOMA_MUESTRA`→`EN_PROCESO`; los otros tres→`FINALIZADO`). Esos nombres pueden seguir vigentes en **otras** entidades (muestra, micro, estudios complementarios).

**Fuentes revisadas:** `api/permissions.py`, `pacientes/views.py`, `turnos/views.py`, `turnos/services.py`, `turnos/models.py`, `historias_clinicas/*`, `laboratorio/*` (incl. `laboratorio/solicitud_estado.py`), `solicitudes/*`, `archivos_medicos/views.py`, `usuarios/models.py`.

---

## Resumen general del sistema

Backend clínico con agenda (turnos/recursos), encuentros asistenciales (`Atencion` + registros), historia clínica por paciente (`Consulta` y derivados), catálogos (CIE-10, fármacos, centros, etc.), archivos médicos, internación (dos enfoques en datos), y módulo de laboratorio con órdenes (`SolicitudExamen`), resultados y validación por API. Existe además capa de **solicitudes genéricas** (`solicitudes.Solicitud`) — módulo EMR/legacy distinto del LIMS nativo — con envío a LIMS HTTP externo **solo** por acciones explícitas admin/superuser (PERM-01 / DOC-01).

---

## Módulos existentes

Ver `INSTALLED_APPS` en `synesis/settings.py` y `DOC_BACKEND.md`. Incluye: `core`, `usuarios`, `pacientes`, `medicos`, `emr`, `turnos`, `historias_clinicas`, `catalogos`, `api`, `archivos_medicos`, `integracion_lims`, `solicitudes`, `internacion`, `laboratorio`, `auditoria`.

---

## Roles de usuario detectados

En `usuarios.User.rol`: **paciente**, **medico**, **secretaria**, **enfermeria**, **laboratorio**, **bioquimico**, **admin**.

- **`laboratorio`:** operador del LIMS nativo (`ROLES_LIMS_WRITE` con `admin` y `bioquimico`): órdenes, toma/etiquetas, carga de resultados. **No** valida ni finaliza órdenes (`is_staff` no alcanza). La validación es `ROLES_LIMS_VALIDAR`: **admin** / **bioquimico** / **superuser**. **No** es rol “técnico” legacy ni sustituye enfermería clínica EMR.
- **`bioquimico`:** misma operación que laboratorio **más** validar/liberar (`LISTO_PARA_VALIDAR` → `FINALIZADO`).

Además: **superuser**, **staff** Django, y **grupos** nombrados en permisos (`Secretarias`, `Médicos`, `Pacientes`).

**EMR (mayo 2026):** el string **`tecnico`** (inexistente en `ROL_CHOICES`) fue eliminado de `IsEMRClinician` y de filtros en `api/views.py`. El rol operativo de laboratorio sigue siendo **`laboratorio`** (LIMS), sin formar parte del conjunto “clínico EMR general” de esa clase.

---

## Permisos

- Clases en `api/permissions.py` (secretaría, médico, paciente, gestión turnos, EMR clinician, **LIMS**: `LimsCatalogReadPermission`, `LimsSolicitudExamenPermission`, etc.).
- Muchas reglas están en **`get_queryset`** de ViewSets en lugar de permisos por objeto.
- **LIMS nativo (`laboratorio/views.py`):** ya **no** usa `AllowAny` en ViewSets sensibles; anónimos bloqueados; permisos por rol vía clases anteriores + `get_queryset` para médicos (solo solicitudes con `medico_interno.user` = usuario).

---

## Flujos principales

1. **Paciente** buscado/creado → **Turno** asignado a recurso/médico → **Atención** iniciada (POST con turno) → registros clínicos / documentos.
2. **Consulta** en historia clínica (posible vínculo a turno) → diagnósticos, tratamientos, prescripciones.
3. **Orden de laboratorio [VIGENTE]:** creada en `PENDIENTE` → filas `ResultadoExamen` vacías → toma/etiquetas (`tomar-muestra`; con tubos la orden puede seguir `PENDIENTE` hasta escanear `TOMADA`) → `EN_PROCESO` → carga (`INFORMADO_PARCIAL` si incompleto; `LISTO_PARA_VALIDAR` si completo) → `POST …/validar/` o `…/finalizar/` (`FINALIZADO`; admin / bioquímico / superuser). No hay `cancelar` ni `marcar-entregado` de orden. Detalle: `DOC_FLUJOS_LIMS.md`.
4. **Solicitud genérica EMR** (`solicitudes.Solicitud`): creación/lectura según `SolicitudPermission` (PERM-01). **No** hay auto-envío a LIMS externo en `save()` ni en `perform_create`. El envío/sincronización externa ocurre **solo** vía `POST …/enviar_lims/` o `POST …/sincronizar_lims/` (**admin/superuser**), auditado sin PHI en metadata. La variable de entorno histórica `LIMS_AUTO_SEND` quedó **sin efecto** (legacy/deshabilitada desde `85636c2`).

---

## Reglas de solicitudes genéricas (`solicitudes.Solicitud`)

**[IMPLEMENTADO — PERM-01 / DOC-01 — jun 2026]**

- **No auto-envío LIMS:** `Solicitud.save()` no llama a `lims_service` ni a `_enviar_a_lims()`. `LIMS_AUTO_SEND=true` **no** dispara envío externo al crear.
- **Envío externo explícito:** solo `enviar_lims` y `sincronizar_lims` en `SolicitudViewSet`; permiso **admin/superuser**; auditoría con metadata técnica (`destino=lims_externo`, `success`, `paneles_count`, `tipos_count`, `lims_id_presente`) — **sin** payload externo completo, nombre/DNI/descripción/observaciones.
- **Roles sin envío LIMS externo:** médico, secretaría, paciente, laboratorio, enfermería, sin rol, anónimo → 403 en acciones LIMS.
- **Separación de LIMS nativo:** `laboratorio.SolicitudExamen` no fue modificado por PERM-01; operación lab sigue en `/api/lab/solicitudes/`.
- **Frontend:** guards/rutas pueden quedar desalineados (fase posterior **FE-PERM-01**); backend es fuente de verdad (403).

---

## Reglas de pacientes

- DNI **único** en modelo.
- `PacienteViewSet`: admin/secretaría/enfermería ven todos; médico acotado a relación turno/consulta (`?all=true` no escala); paciente solo su ficha; **laboratorio** (incluso con `is_staff=True` en operadores LIMS) **sin** listado/detalle/búsqueda EMR global — queryset vacío / 404 en detalle (**[IMPLEMENTADO]** jun 2026, fix PHI QA-SMOKE).
- `buscar`: numérico → DNI icontains; texto → nombre/apellido; orden por prioridad de coincidencia.
- Actualización demográfica: permiso `CanUpdatePacienteDemographics` (médico puede PATCH cualquier paciente según clase).

---

## Reglas de turnos

- Estados: DISPONIBLE, RESERVADO, CONFIRMADO, CANCELADO, REALIZADO.
- Validación: `fecha_hora_fin` > inicio si ambas presentes.
- **Lectura** (`GET`): admin/staff/superuser/secretaría/enfermería agenda global; médico solo propios; paciente solo propios; laboratorio/otros vacío (**[IMPLEMENTADO]** C5.7.1; reforzado jun 2026: `is_staff` no eleva `rol=laboratorio`).
- **Creación** (`POST`): admin/staff/secretaría global; médico solo con su `Medico` forzado; paciente solo con su ficha forzada; enfermería/laboratorio/rol desconocido → 403 (**[IMPLEMENTADO]** C5.8.1).
- **Modificación** (`PATCH`/`PUT`): misma matriz; médico/paciente no reasignan `medico_id`/`paciente_id` ajenos; enfermería/laboratorio → 403 (**[IMPLEMENTADO]** C5.8.1).
- Paciente: ficha vía `ensure_paciente_linked_to_user`; sin ficha → 403 en mutaciones.
- `?all=true` no escala lectura de médico (C5.7.1).
- DELETE físico: 405; transiciones por acciones `POST` dedicadas (**[IMPLEMENTADO]** C5.9.1 / C5.9.2 / **C5.10.1**): `confirmar`, `cancelar`, `reprogramar`, `marcar-realizado`, `marcar-no-asistio`, **`iniciar-atencion`** (flujo clínico).
- **Reprogramación por secretaría/admin (consulta y estudio):** el turno nuevo nace `RESERVADO` con `requiere_aceptacion_paciente`; se notifica al paciente (push + WhatsApp) para que acepte (`confirmar`) o rechace (`cancelar`) el nuevo horario (app/portal).
- **App móvil — políticas sin cobro [IMPLEMENTADO]:**
  - El paciente **no cancela** turnos normales desde la app; solo puede **rechazar** un horario con `requiere_aceptacion_paciente` (reprogramación de secretaría).
  - El paciente puede **reprogramar 1 vez** un turno de **consulta** si faltan **≥ 48 h** (`Turno.reprogramaciones_paciente`); no aplica a estudios. Self-reprogram no pide aceptación.
  - **Avisos de asistencia** (`movil/recordatorios.py`, turno `CONFIRMADO` sin asistencia confirmada): push ~48 h antes (si cae sábado o domingo, se adelanta al viernes) y otro el **día anterior**, entre las 10 y las 21 h, incluso en fin de semana; no se manda el segundo si el de 48 h salió ese mismo día. Además, el día anterior la app pregunta al abrirse; responder que sí a un turno de consulta `RESERVADO` también lo confirma. No responder no cancela el turno.
  - Al reservar / registrarse: si obra social ≠ `PARTICULAR`, exigir **número de afiliado** y **plan** (`Paciente.plan_obra_social` / `PacienteAfiliacion.plan`).
  - **Pago/garantía preparado, apagado:** `MOBILE_PAGO_RESERVA_ENABLED=False` (default); modelo `movil.PagoReservaTurno` + helper `movil.pago_reserva.assert_reserva_pago_ok` (no-op con flag off; con flag on bloquea hasta integración MP/transferencia).
- PATCH/PUT directo de `estado`: bloqueado para **todos** los roles (400). Creación: no permitir `REALIZADO` ni `CANCELADO` en POST genérico.
- No asistencia: `marcar-no-asistio` → `CANCELADO` con metadata `marcar_no_asistio` (sin estado `NO_ASISTIO`) **[DEUDA]** campos estructurales.
- Validación serializer: solapamiento, bloqueo de cambios en turno REALIZADO/consulta cargada.
- **Separación entre turnos del mismo paciente** (`turnos/separacion_paciente.py`): al reservar/reprogramar (portal, móvil, staff, estudios) el hueco entre el fin de un turno activo y el inicio del otro debe ser ≥ **30 min** (consulta–consulta) o ≥ **60 min** (consulta–estudio o estudio–estudio). Tipo por recurso (`CONSULTORIO` → consulta; sala procedimiento/hemodinamia → estudio).
- **Origen de la reserva** (`Turno.origen`): `SISTEMA` (default / portal online), `TELEFONO` o `PRESENCIAL`. Secretaría lo setea al agendar; `reservar-horario` del paciente siempre `SISTEMA`; reprogramar conserva el origen. Visible en agenda/modal staff.
- **Sobreturno** (`Turno.es_sobreturno`): solo **secretaría institucional** (`rol=secretaria`) puede crear un turno extra sobre un slot ya ocupado del médico (`es_sobreturno=true` omite el rechazo por solape). Admin, staff, secretaría lab, médico y portal no crean sobreturnos. UI: franja punteada del calendario / checkbox en el alta.
- **Feriados institucionales** (`medicos.Feriado`, CRUD `/api/feriados/`, permiso `CanManageAgendaMedica`): fecha + nombre; activo cierra agenda de turnos ese día (slots, reservas, reprogramaciones y sobreturnos). No cancela turnos previos; secretaría debe reprogramar/cancelar los `RESERVADO`/`CONFIRMADO` del día (`turnos_afectados` / `GET …/turnos-pendientes/`). Alcance v1: solo turnos.
- **Licencias de profesional** (`medicos.LicenciaMedico`, CRUD `/api/licencias-medico/`): médico + rango de fechas + motivo; activa cierra **solo la agenda de ese profesional** en el rango (sin slots ni reservas nuevas, igual que feriado pero por médico). No cancela turnos previos; lista pendientes (`turnos_afectados` / `GET …/turnos-pendientes/`). UI: Horarios de atención.
- **Turnos de estudio (solo secretaría):** el paciente **no** reserva, confirma ni reprograma turnos de estudio desde el portal web ni la app móvil. Solo puede sacar **turnos de consulta**. Los turnos de estudio los crea **secretaría** de forma presencial o por teléfono con el pedido médico; tipifica y agenda con catálogo `MedicoTipoEstudio` / `TipoEstudioSala` (alta directa → `CONFIRMADO`). Pedidos legacy `PedidoEstudioPaciente` (foto desde app/portal) quedan de solo lectura / tipificación en bandeja; **no** se aceptan altas nuevas por paciente.
- Filtros de calendario: query params `start`, `end`.

---

## Reglas de atenciones

- **C5.10.1 `iniciar-atencion`:** estados permitidos `RESERVADO`/`CONFIRMADO`; rechaza `CANCELADO`/`DISPONIBLE`; idempotente si ya existe `Atencion` (200, sin duplicar auditoría de alta); si atención existe y turno sigue `CONFIRMADO`, sincroniza a `REALIZADO` y audita turno. Permisos: médico propio; admin/staff/superuser; no secretaría/paciente/enfermería/laboratorio.
- **C5.10.2 `POST /api/atenciones/`:** compat/deprecated (headers HTTP); no altera `Turno.estado`; puede dejar turno `CONFIRMADO` con atención abierta — no usar como inicio clínico en UI. Integraciones externas pueden seguir consumiendo el JSON; migrar a `iniciar-atencion`.
- `marcar-realizado`: no sustituye `iniciar-atencion` (no crea atención).
- Permisos: `AtencionPermission` (QA-ROLE-01); queryset médico = propias (`medico_principal`) **más todas las de contexto GUARDIA** (tablero compartido; médicos con ámbito solo ambulatorio quedan en solo propias); en **GUARDIA** cualquier médico del tablero puede **mutar** (editar/cerrar/derivar) aunque no sea el `medico_principal`; ambulatoria ajena sigue sin acceso; paciente = su paciente; enfermería = lectura global sin mutación; **secretaría** = lectura/escritura global (Guardia: iniciar con `medico_id`, pedidos, cerrar); **laboratorio** bloqueado (403), **incluso si `is_staff=True`** — el flag staff no eleva operadores LIMS a acceso EMR clínico (**[IMPLEMENTADO]** jun 2026; secretaría en Guardia sep/oct 2026; guardia compartida lectura oct 2026; mutación compartida en guardia nov 2026).
- **UI atenciones:** enfermería y paciente ven detalle en solo lectura (`canOperateAtenciones`); no editar, cerrar, registrar ni subir documentos. Secretaría opera en **Guardia** (menú propio), no en `/atenciones`.
- **POST `/api/atenciones/` (compat):** actor autorizado (médico propio, admin/staff/superuser) con payload inválido (turno inexistente, turno sin médico) → **400** con mensaje genérico del servicio; turno ajeno o actor sin permiso de creación → **403**; no filtrar existencia de turnos a roles no autorizados.
- Acción **cerrar** para finalizar (detalle en implementación).

---

## Reglas de profesionales (médicos)

- Médico con matrícula única; especialidad opcional.
- Disponibilidad semanal y excepciones con unicidad compuesta.
- Varios filtros de visibilidad: turnos propios, consultas propias, archivos de pacientes atendidos.

---

## Reglas de especialidades

- Catálogo `Especialidad`; FK desde `Medico` y procedimientos `catalogos.Procedimiento`.

---

## Reglas de órdenes (laboratorio)

- `SolicitudExamen`: origen EMR/guardia/externo papel; médico interno o nombre externo; generación de número LAB-YYYY-…
- **`estado`:** no se modifica por `PATCH`/`PUT` del CRUD (`SolicitudExamenSerializer`: `estado` read-only). Cambios vía acciones `POST` dedicadas (`tomar-muestra`, `cargar-resultados`, `validar` / alias `finalizar`) y servicios de muestra que coordinan `PENDIENTE`→`EN_PROCESO`. **[HISTÓRICO]** `cancelar` y `marcar-entregado` de orden: 404.
- No cargar ni mutar resultados de una orden **`FINALIZADO`** sin desvalidar antes. Estados cargables: `EN_PROCESO`, `INFORMADO_PARCIAL`, `LISTO_PARA_VALIDAR`. Reapertura: `POST …/desvalidar/` (bioquímico/admin, motivo) → `LISTO_PARA_VALIDAR`.
- **[HISTÓRICO]** no hay action pública de cancelar la **orden**; `CANCELADO` no es estado de `SolicitudExamen`. Cancelar **muestra** o **estudio micro** son entidades distintas.
- Al crear: M2M a tipos y paneles; se generan `ResultadoExamen` por tipo (panel expande sin duplicar tipo).
- **Una orden activa por paciente y día de extracción [VIGENTE]:** `fecha_programada_toma` obligatorio. No puede haber dos `SolicitudExamen` bloqueantes el mismo día/material (`PENDIENTE` / `EN_PROCESO` / `LISTO_PARA_VALIDAR`). `INFORMADO_PARCIAL` y `FINALIZADO` liberan el cupo anti-dup. PENDIENTE sin etiquetas del mismo día → merge. Hoy y mañana son días distintos. Tras `FINALIZADO` o `INFORMADO_PARCIAL` se puede otra el mismo día.
- **Orden de presentación talón / resultados [VIGENTE]:** `ORDEN_PRESENTACION_PEDIDO` (Hemograma → química CM260 suelta con GLU/UREA/CREATI/AU primero → Hepatograma → Lipídico → Ionograma → cardíacos → resto → orinas, orina completa última). Paneles sin expandir componentes. Distinto del layout del formulario papel. Detalle: `DOC_FLUJOS_LIMS.md`.

---

## Reglas de muestras

- Catálogo `TipoMuestra`; cada `TipoExamen` exige un tipo de muestra.
- **Fase B1:** entidad **`Muestra`** vinculada a `SolicitudExamen` y `Paciente` (redundante validada en `Muestra.clean`); eventos y transiciones en `laboratorio/muestra_estado.py`.
- **`tomar-muestra` [VIGENTE]:** genera tubos (`Muestra` en `PENDIENTE_TOMA`). Con tubos reales la **orden** puede permanecer `PENDIENTE` hasta que un tubo se registre/escanee como `TOMADA` (`PENDIENTE`→`EN_PROCESO`). Sin tubos (legacy) puede avanzar en el mismo `POST`. La toma física es `muestra_estado.py` (`PENDIENTE_TOMA` → `TOMADA` → …). **UI:** si la orden ya está `EN_PROCESO` y quedan tubos `PENDIENTE_TOMA`, el chip muestra «En proceso/Pendiente» (colores actuales de cada estado). **[HISTÓRICO]** el marcador de orden `TOMA_MUESTRA` ya no existe.

---

## Reglas de determinaciones

- Una fila `ResultadoExamen` por par (solicitud, tipo_examen) — `unique_together`.
- **Restricciones de frecuencia / cobertura obra social [IMPLEMENTADO]** (`laboratorio/restricciones_frecuencia.py`): **no bloquean al pedir**. Se evalúan **solo si el actor es médico** (u otro rol no-LIMS). Operadores LIMS (`admin` / `laboratorio` / `bioquimico` / `secretaria_lab`, vía `puede_escribir_lims`) al abrir orden o agregar determinaciones **no** reciben avisos ni límites. El médico al **enviar** ve aviso soft (`GET …/restricciones-ensayos/` → `bloqueado: false`, `aviso` + `mensaje`). No hay flag en `SolicitudExamen` “creada por lab vs médico”: la distinción es el usuario actor. **Guardia:** el catálogo pedible por el médico lo fija `restricciones_guardia_catalogo` (modal); otros ensayos no aparecen ahí — consultar laboratorio/OS.
  - **PROBNP** y **DDIM** (Dímero D): alerta si ya hay pedido del mismo código en la **internación activa** del paciente (ventana `[fecha_ingreso, fecha_alta|ahora]`). Nueva internación → se permite. Sin internación activa → no aplica.
  - **HBA1C** (hemoglobina glicosilada): alerta si hay pedido en los últimos **90 días** / 3 meses. (En guardia no está en el allowlist del modal.)
  - **PSA**, **VITD**, **PCR_US** (PCR ultrasensible) y **LPA** (Lipoproteína A / Lp(a)): alerta si ya hubo **1** pedido en el **año calendario**.
  - **TSH / T3 / T4 / T4L** (por analito): alerta si ≥ **2** en el año calendario o **< 60 días** desde el último de ese código.
  - **T4 + SEROS:** alerta si `paciente.obra_social` es SEROS (case-insensitive).
  - **Ionograma + SEROS:** alerta si OS es SEROS y ya hubo ionograma plasmático (`PAN_IONO` / Na-K-Cl) en el **año calendario**. No aplica a ionogramas urinarios.

---

## Reglas de resultados

- Valor en texto (`valor_obtenido`); bandera `es_patologico`.
- **B4.1 — clínico general estructurado:** `valor_numerico` opcional; `unidad` (payload o `TipoExamen.unidad_default`); snapshots de rango/críticos al cargar; `es_critico` si valor numérico fuera de umbrales críticos del catálogo (`<= crit_min` o `>= crit_max`); `es_patologico` si fuera de `rango_min`/`rango_max` cuando hay rango estructurado. Sin rango suficiente no se recalcula patológico salvo payload explícito. Reglas **no** incluyen edad/sexo, Westgard ni conversión de unidades.
- **Fase B2 — muestra opcional:** FK nullable `ResultadoExamen.muestra` (`PROTECT`); misma solicitud/paciente; no terminales inválidas (`clean`). **Carga** con `muestra_id`: estados **`RECIBIDA`**, **`CONSERVADA`** o **`EN_PROCESO`**; primer vínculo desde RECIBIDA/CONSERVADA → **`EN_PROCESO`** + `EventoMuestra.PROCESAMIENTO`. No rechazar muestra con resultados asociados. No cambiar `muestra` en resultado **validado**. Legacy sin muestra sigue válido.
- **Fase B2-B — obligatoriedad progresiva:** `TipoExamen.requiere_muestra` (default `False`; activación por admin/DB en esta fase). Si `requiere_muestra=True`, `POST …/cargar-resultados/` exige `muestra_id` efectivo (payload o FK previa); sin muestra → **400** (`"Este tipo de examen requiere una muestra asociada."`). **B2-B-A:** si hay muestra asociada (aunque `requiere_muestra=False`), `muestra.tipo_muestra` debe coincidir con `tipo_muestra_requerida` del catálogo; no se permite asociar tipo físico incorrecto “porque no exige muestra”. Sin `muestra_id` y `requiere_muestra=False` → carga legacy OK. Fallos no crean resultado/auditoría de éxito ni `EventoMuestra.PROCESAMIENTO`.
- **Fase B2-C — UI LIMS:** el frontend refleja `requiere_muestra` (badge + bloqueo de submit) pero **no sustituye** al backend; catálogo `TipoExamen` vía API read-only; activación de `requiere_muestra` sigue en admin/DB.
- **Fase B2-A — auditoría:** `AuditEvent` de resultados y muestras (B1/B2) **no** incluye `codigo_barra` en metadata; `safe_model_snapshot(ResultadoExamen)` redacta valores clínicos (`valor_obtenido`, `valor_numerico`, `unidad`, rangos snapshot, `observaciones`). La API de lectura autorizada sigue exponiendo valores clínicos.
- **Fase B3-audit [IMPLEMENTADO] — auditoría microbiología:** metadata micro usa solo IDs técnicos y flags booleanos (`*_presente`); **sin** `codigo_barra`, CIM, diámetro, interpretación S/I/R ni textos/observaciones completas. `safe_model_snapshot` redacta campos sensibles de modelos microbiológicos. La API autorizada sigue exponiendo resultados micro completos. Auditoría legal/especializada con old/new clínicos queda como fase futura.
- **Pendiente de carga:** `valor_obtenido` puede estar **vacío** en modelo (`blank=True`, `default=''`) al crear filas `ResultadoExamen`; eso **no** autoriza validar la orden incompleta: la acción `validar` sigue rechazando si queda algún resultado con valor vacío. Con muestra vinculada, `validar` además rechaza si la muestra quedó en estados incompatibles (listado en `DOC_FLUJOS_LIMS.md`).
- Carga masiva vía `cargar-resultados` (transacción + bloqueo); no modificar si la orden está **`FINALIZADO`**. Completar todos los valores → `LISTO_PARA_VALIDAR`; `informar_parcial` incompleto → `INFORMADO_PARCIAL`; vaciar un valor desde `LISTO_PARA_VALIDAR` → `EN_PROCESO`.
- Validación de orden: solo desde **`LISTO_PARA_VALIDAR`** (`POST …/validar/` o `…/finalizar/`). Exige valores no vacíos, IQC y obra social; `confirmar_criticos` si hay alertas. Asigna `validado_por` y `fecha_validacion`. **admin** / **bioquimico** (`ROLES_LIMS_VALIDAR`) / **superuser**. **`laboratorio` no valida.** `is_staff` no alcanza.
- **Rectificación:** `POST …/desvalidar/` (mismos roles que validar) con `motivo` (≥5 caracteres) pasa `FINALIZADO` → `LISTO_PARA_VALIDAR`, limpia sellos de validación y deja auditar la reapertura. Después se puede `cargar-resultados` y volver a `validar`.
- **Cierre:** `FINALIZADO` cierra el flujo normal; la única salida es `desvalidar`. **[HISTÓRICO]** no hay `marcar-entregado` ni estado `ENTREGADO` en `SolicitudExamen`. El PDF (`informe-pdf`) no cambia estado.
- **PDF-1 (jun 2026):** `GET informe-pdf` es vista derivada de solo lectura; no valida ni entrega la orden; no persiste archivo. Incluye resultados según API autorizada; laboratorio/admin ven estados técnicos; médico solo solicitudes propias; paciente sin acceso LIMS. Metadata de auditoría sin `codigo_barra`, DNI ni valores clínicos.

---

## Reglas de validación técnica

- No separadas explícitamente del resto: el paso `validar` aglutina control de completitud y cierre de orden.

---

## Reglas de validación profesional / bioquímica

- **[VIGENTE]** la liberación clínica de la **orden** es el paso `validar`/`finalizar` (`LISTO_PARA_VALIDAR` → `FINALIZADO`), ejecutado por bioquímico / admin / superuser. No hay estado de orden llamado `VALIDADO`. El informe microbiológico (`InformeMicrobiologia.VALIDADO`) es **otra entidad**.

---

## Reglas de informes

- **PDF-1 [IMPLEMENTADO — jun 2026]:** informe LIMS básico descargable vía `SolicitudExamenViewSet.informe_pdf` (`laboratorio/services_informes_pdf.py`); generación en memoria con `reportlab`; nombre seguro `informe-lims-solicitud-{id}.pdf`. No reemplaza informes microbiológicos estructurados (`InformeMicrobiologia`) ni resultados en BD.
- Etiqueta ZPL como JSON (`etiqueta`) y datos en API serializer siguen disponibles.
- **Pendiente:** PDF profesional avanzado, plantillas institucionales, firma digital.

---

## Reglas de estados (laboratorio)

**[VIGENTE] `SolicitudExamen.estado`:** `PENDIENTE`, `EN_PROCESO`, `INFORMADO_PARCIAL`, `LISTO_PARA_VALIDAR`, `FINALIZADO` (terminal). Transiciones: `laboratorio/solicitud_estado.py` y `DOC_FLUJOS_LIMS.md`. Reapertura: `LISTO_PARA_VALIDAR` → `EN_PROCESO` al vaciar un resultado. **[HISTÓRICO Fase A]** `TOMA_MUESTRA`, `VALIDADO`, `ENTREGADO`, `CANCELADO` no son choices de la orden.

**No implementado (sigue pendiente):** validación técnica vs profesional como **estados de orden** distintos; informe PDF profesional avanzado (PDF-1 cubre vista básica); vinculación obligatoria `ResultadoExamen`↔`Muestra` para órdenes nuevas.

**Implementado (Fase B1):** entidad **`Muestra`** (material físico) vinculada a `SolicitudExamen` y `TipoMuestra`; **`EventoMuestra`**; catálogos **`AreaLaboratorio`**, **`SeccionLaboratorio`**, **`TipoContenedor`**. Cambios de estado de muestra **solo** por acciones POST dedicadas; `PATCH` no altera `estado`. Recepción solo desde **`TOMADA`** (sin recepción directa desde `PENDIENTE_TOMA` en esta fase). Rechazo exige **motivo**. Auditoría y eventos por acción.

**Implementado (Fase B2):** FK opcional **`ResultadoExamen.muestra`** (`PROTECT`); reglas de carga y validación coordinadas con estados de muestra; migración **`0004_lims_b2_resultado_muestra`**.

**Implementado (Fase B3.1 — microbiología base):** modelos `MedioCultivo`, `EstudioMicrobiologia`, `SiembraMicrobiologia`, `LecturaCultivo`; flujo Solicitud → Muestra (`RECIBIDA`/`CONSERVADA`/`EN_PROCESO`) → Estudio → Siembra → Lectura; estados cableados del estudio (`PENDIENTE`/`RECIBIDO`/`SEMBRADO`/`LECTURA_PRELIMINAR`/`CANCELADO`); cambios de estado solo por acciones (`iniciar`, `cancelar`) o transiciones automáticas en creación de siembra/lectura; cancelación con motivo obligatorio; medios se desactivan (no se borran); microbiología **no** se serializa en `ResultadoExamen.valor_obtenido`; migración **`0005_lims_b3_1_microbiologia_base`**. **B3.1-gap [IMPLEMENTADO]:** iniciar estudio/siembra con muestra `CONSERVADA` (constante `MUESTRA_ESTADOS_VALIDOS_INICIAR_MICRO`).

**Implementado (Fase B3.2 — microorganismos, aislados, identificación):** modelos `Microorganismo`, `AisladoMicrobiologico`, `IdentificacionMicroorganismo`; flujo `LecturaCultivo → AisladoMicrobiologico → IdentificacionMicroorganismo`. Aislado: estados cableados `SOSPECHADO` (default) / `IDENTIFICADO` (auto al crear primera identificación válida) / `DESCARTADO` (acción `descartar` con motivo). Estudio: nuevo choice cableado `IDENTIFICACION` (auto desde `SEMBRADO` o `LECTURA_PRELIMINAR` al crear identificación). Identificación es append-only (sin PATCH/DELETE). `requiere_antibiograma` queda registrado pero **no** crea antibiograma en B3.2. Microorganismos: catálogo administrativo (escritura solo admin); se desactiva con `activo=False`; no se permite identificar con microorganismo inactivo. Microbiología sigue fuera de `ResultadoExamen.valor_obtenido`. Migración **`0006_lims_b3_2_microbiologia_aislados`** (aditiva: 3 modelos nuevos + `AlterField` no destructivo sobre `EstudioMicrobiologia.estado`).

**Implementado (Fase B3.3 — antibiograma microbiológico):** modelos `Antibiotico`, `Antibiograma`, `ResultadoAntibiotico`; flujo `AisladoMicrobiologico (IDENTIFICADO) → Antibiograma → ResultadoAntibiotico`. Antibiograma: estados cableados `PENDIENTE` (default) / `EN_PROCESO` (auto al cargar primer resultado válido) / `COMPLETO` (acción `completar`, requiere ≥1 resultado, setea `fecha_resultado`) / `CANCELADO` (acción `cancelar` con motivo obligatorio). Reglas de creación: solo sobre aislado `IDENTIFICADO` con microorganismo asignado y estudio no `CANCELADO`; bloqueado para `SOSPECHADO`/`DESCARTADO`. Resultados: par `(antibiograma, antibiotico)` único por `UniqueConstraint`; antibiótico debe estar `activo`; carga/edición bloqueada si antibiograma `COMPLETO`/`CANCELADO`; interpretaciones permitidas `S`/`I`/`R`/`SDD`/`NO_APLICA`. Estudio: nuevo choice cableado `ANTIBIOGRAMA` (auto desde `IDENTIFICACION`, `LECTURA_PRELIMINAR` o `SEMBRADO` al crear antibiograma o primer resultado). Antibióticos: catálogo administrativo (escritura solo admin); se desactiva con `activo=False`; sin destroy. PATCH limitado: antibiograma solo `metodo`/`observaciones`; resultado solo `halo_mm`/`mic`/`interpretacion`/`observaciones` (sin cambiar `antibiograma`/`antibiotico`). Microbiología sigue fuera de `ResultadoExamen.valor_obtenido`. Migración **`0007_lims_b3_3_microbiologia_antibiograma`** (aditiva: 3 modelos nuevos + `AlterField` no destructivo sobre `EstudioMicrobiologia.estado` + `UniqueConstraint`).

**Implementado (Fase B3.4 — informes microbiológicos):** modelo `InformeMicrobiologia` (`PRELIMINAR`/`FINAL`; estados `BORRADOR`/`EMITIDO`/`VALIDADO`/`ANULADO`); a lo sumo un `FINAL` no `ANULADO` por estudio. Completitud para informe final (`verificar_completitud_para_informe_final`): ≥1 `LecturaCultivo` **definitiva** (`crecimiento ≠ PENDIENTE`); **`SIN_DESARROLLO` basta** (camino negativo sin aislados ni antibiograma); aislados `DESCARTADO` ignorados; `SOSPECHADO` bloquea salvo significancia `CONTAMINANTE` o `FLORA_HABITUAL`; `IDENTIFICADO` con `requiere_antibiograma` exige antibiograma en `COMPLETO`. Servicios: `crear_informe_borrador`, `actualizar_informe_borrador`, `aplicar_emitir_informe` (texto no vacío al emitir; `FINAL` emitido → estudio `LISTO_PARA_VALIDAR`), `aplicar_validar_informe_final` (`ROLES_LIMS_VALIDAR`: **admin** / **bioquimico** / **superuser**; `FINAL` `EMITIDO` + estudio `LISTO_PARA_VALIDAR` → informe y estudio `VALIDADO`; setea `fecha_cierre` del estudio si vacía), `aplicar_anular_informe` (motivo obligatorio; solo `BORRADOR`/`EMITIDO`, no `VALIDADO`), `aplicar_marcar_estudio_informado` (estudio `VALIDADO` + existe `FINAL` `VALIDADO` → `INFORMADO`). Anular un `FINAL` `EMITIDO` deja el estudio en `LISTO_PARA_VALIDAR` hasta un nuevo `FINAL` emitido. PATCH de informe solo en `BORRADOR`. Migración **`0008_lims_b3_4_microbiologia_informes`**. Sigue **fuera** de alcance: PDF, frontend dedicado, integración LIMS externa, QC/equipamiento avanzado.

**Implementado (Fase B3-frontend-validación-A — cierre operativo micro):** `ESTADOS_BLOQUEAN_OPERACION_MICRO = {CANCELADO, VALIDADO, INFORMADO}` en servicio (`microbiologia_estado.py`; **no** altera constante del modelo). Helper `assert_estudio_micro_operable` bloquea siembra, lectura, aislado, identificación, antibiograma, resultados, completar/cancelar antibiograma, emitir/anular informe y PATCH técnicos cuando el estudio está cerrado. **Excepción:** `aplicar_marcar_estudio_informado` permitido desde `VALIDADO` → `INFORMADO`. Operaciones bloqueadas no persisten ni auditan éxito. `LISTO_PARA_VALIDAR` **no** se trata como cerrado en esta fase. UI alinea formularios operativos con la misma regla; datos históricos siguen visibles.

---

## Reglas de auditoría

- `AuditEvent` inmutable; requiere `request_id`, `action`, `entity_type`.
- Middleware provee `request_id` por petición.

---

## Restricciones funcionales

- Secretaría / enfermería / laboratorio: **sin** archivos clínicos (`ArchivoMedico`, `Documento`) en C6.2.
- Secretaría: **sin** acceso a listados de archivos médicos (`queryset.none()`).
- Paciente: turnos y datos acotados a su vínculo; archivos propios; documentos de sus atenciones (lectura/descarga).
- **C6.2 [IMPLEMENTADO]:** APIs no exponen URL `/media/`; descarga vía `…/download/`; DELETE → 405; auditoría create/update/download. Detalle: `reglas/documentos-e-imagenes.md`.
- **C6.4.1 [IMPLEMENTADO]:** `estudios.EstudioComplementario` — estados por acciones POST; informes versionados; archivos vía `ArchivoEstudioComplementario` → `ArchivoMedico`; paciente solo ve **ENTREGADO**; sin LIMS.
- **C6.4.1-A:** `paciente_id` inmutable por PATCH; informes alineados a estados (crear/emitir desde REALIZADO+; validar solo INFORMADO); un informe vigente validado por estudio.
- **C6.4.1-B:** rectificación desde ENTREGADO puede emitirse (`ENTREGADO→INFORMADO` solo vía `permitir_reapertura_por_rectificacion` en servicio de emisión de rectificación).
- **C6.4.3:** máximo un informe `es_vigente=True` por estudio (constraint `uniq_informe_vigente_por_estudio`); PDF de informe solo por endpoint protegido; nombre de descarga generado; sin URL `/media/` ni `archivo_pdf.url` en API; paciente descarga PDF solo en ENTREGADO con informe validado vigente.
- Médico — archivos: pacientes vinculados por `Consulta` HC, `Atencion` o `Turno` (no solo HC legacy).
- Resultados: no editar orden validada vía acción de carga.

---

## Casos borde detectados

- Médico sin registro `Medico` asociado: queryset de turnos puede abrirse a todos o none según rama (`ObjectDoesNotExist`). En LIMS, médico sin vínculo `Medico` ve **ninguna** solicitud de examen (filtro vacío).
- Login devuelve `rol` en mayúsculas; otras rutas usan minúsculas en modelo — clientes deben normalizar.

---

## Comportamientos que no deben romperse

- **Idempotencia** `POST /api/atenciones/` con mismo turno ya atendido.
- **Unicidad** DNI paciente y matrícula médico.
- **Append-only** auditoría.
- **PROTECT** en catálogos referenciados por historia (medicamentos, tipos de examen con resultados).

---

## Inconsistencias o reglas implícitas encontradas

- Dos conceptos de consulta: `historias_clinicas.Consulta` vs `ConsultaAmbulatoria` ligada a `Atencion`.
- Dos internaciones y dos camas (ver `DOC_MODELOS_DB.md`).
- ~~`solicitudes.Solicitud.get_queryset`: comparación `rol_upper == 'ADMIN'`~~ — **mitigado (PERM-01):** `get_normalized_role` / `is_admin` en `get_queryset` y `SolicitudPermission`.
- ~~`IsEMRClinician` y string `tecnico`~~ — corregido; ver roles arriba.

---

## Riesgos o inconsistencias

Ver sección anterior y `DOC_RIESGOS_DEUDA_TECNICA.md`.

---

## Pendiente de confirmar

- Reglas exactas de `DashboardViewSet`.
- Si existe workflow de informe legal aparte de la API.
