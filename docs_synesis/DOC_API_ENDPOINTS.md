# DOC_API_ENDPOINTS — APIs reales

**Fecha de generación:** 30 de abril de 2026  
**Actualización (permisos LIMS):** 2 de mayo de 2026  
**Actualización (Fase A LIMS — acciones de estado):** 3 de mayo de 2026  
**Actualización (Fase B3.1 — Microbiología base):** 13 de mayo de 2026  
**Actualización (query `estudio_id` en listados micro):** 20 de junio de 2026 — **[IMPLEMENTADO]**  
**Actualización (Fase B3.2 — Microorganismos / aislados / identificación):** 13 de mayo de 2026  
**Actualización (acciones vigentes de orden LIMS):** 12 de septiembre de 2026  

**Alcance:** Endpoints definidos por URLconf y routers bajo el prefijo del proyecto; métodos estándar DRF para `ModelViewSet` salvo donde se indica.

**Fuentes revisadas:** `synesis/urls.py`, `api/urls.py`, `usuarios/urls.py`, `archivos_medicos/urls.py`, `internacion/urls.py`, `auditoria/urls.py`, `catalogos/urls.py` (app no montada en raíz directamente), `laboratorio/views.py`, `laboratorio/serializers.py`, `laboratorio/solicitud_estado.py`, viewsets citados.

**Prefijos globales**

- API principal: **`/api/`** (incluye router grande + rutas auth).
- Usuarios/JWT: **`/api/usuarios/`**.
- Admin Django: **`/admin/`**.

---

## Routers y urls

| Archivo | Montaje | Notas |
|---------|---------|-------|
| `api/urls.py` | `path('api/', include('api.urls'))` | Router `DefaultRouter` + `catalogos_router` + includes |
| `usuarios/urls.py` | `path('api/usuarios/', include('usuarios.urls'))` | Router usuarios + JWT |
| `archivos_medicos/urls.py` | `path('api/archivos-medicos/', ...)` | Router archivos |
| `internacion/urls.py` | `path('api/internacion/', ...)` | Router internación |
| `auditoria/urls.py` | `path('api/auditoria/', ...)` | Solo eventos |
| `catalogos/urls.py` | **No incluido** en `synesis/urls.py` | Catálogo accesible vía `api/urls` duplicando ViewSets |
| `integracion_lims/urls.py` | **No incluido** en `synesis/urls.py` | Webhooks **no expuestos** |
| `solicitudes/urls.py` | **No incluido** en `synesis/urls.py` | `SolicitudViewSet` expuesto solo vía **`api/urls` router** |

---

## Endpoints sin router (api/urls.py)

| Método | Ruta | Vista | Permisos |
|--------|------|-------|----------|
| GET | `/api/health/` | `HealthCheckView` | AllowAny |
| GET | `/api/auth/csrf-token/` | `csrf_token_view` | AllowAny |
| POST | `/api/auth/login/` | `login_view` | AllowAny |
| POST | `/api/auth/logout/` | `logout_view` | IsAuthenticated |
| GET | `/api/auth/current-user/` | `current_user` | IsAuthenticated |
| GET | `/api/auth/users/` | `list_users` | (revisar en archivo; típicamente staff) |
| GET | `/api/auth/groups/` | `list_groups` | (idem) |
| POST | `/api/auth/register/` | `PacienteRegisterView` | público/registro |
| POST | `/api/auth/register/patient/` | `register_patient` | AllowAny típico |
| POST | `/api/auth/register/doctor/` | `register_doctor` | — |
| POST | `/api/auth/register/secretary/` | `register_secretary` | — |

**Nota:** `login_view` devuelve `rol` en **MAYÚSCULAS** en el payload (`user.rol.upper()`), distinto del almacenamiento en modelo.

---

## Router principal (`api/urls` → prefijo `/api/`)

Registros `router.register` (recurso → ViewSet). Convención DRF:  
`GET/POST /api/{recurso}/`, `GET/PUT/PATCH/DELETE /api/{recurso}/{id}/`.

| Recurso registrado | ViewSet (origen import) | Serializer principal (típico) | Permisos (típico) |
|--------------------|-------------------------|---------------------------------|-------------------|
| `pacientes` | `pacientes.views.PacienteViewSet` | Paciente / Light | IsAuthenticated + queryset |
| `medicos` | `medicos.views.MedicoViewSet` | (serializers medicos) | IsAuthenticated |
| `especialidades` | `medicos.views.EspecialidadViewSet` | — | — |
| `centros-fisicos` | `catalogos.views.CentroFisicoViewSet` | — | — |
| `tipos-atencion` | `catalogos.views.TipoAtencionViewSet` | — | — |
| `recursos` | `turnos.views.RecursoViewSet` | RecursoSerializer | IsAuthenticated; escritura IsAdminUser |
| `turnos` | `turnos.views.TurnoViewSet` | TurnoSerializer | IsAuthenticated + queryset |
| `atenciones` | `turnos.views.AtencionViewSet` | AtencionSerializer (api) | `AtencionPermission` (QA-ROLE-01) |
| `historias-clinicas` | `historias_clinicas.views.HistoriaClinicaViewSet` | HistoriaClinicaSerializer | IsAuthenticated + queryset |
| `consultas` | `historias_clinicas.views.ConsultaViewSet` | Consulta / Create | IsMedicoOrEnfermeriaOrAdmin |
| `solicitudes` | `solicitudes.views.SolicitudViewSet` | Solicitud* | **`SolicitudPermission`** (PERM-01) + `get_queryset` por rol |
| `lab/solicitudes` | `laboratorio.views.SolicitudExamenViewSet` | SolicitudExamen* | **`LimsSolicitudExamenPermission`** (+ `get_queryset` por rol) |
| `lab/examenes` | `laboratorio.views.TipoExamenViewSet` | TipoExamenSerializer | **`LimsCatalogReadPermission`** |
| `lab/muestras` | `laboratorio.views.TipoMuestraViewSet` | TipoMuestraSerializer | **`LimsCatalogReadPermission`** |
| `lab/paneles` | `laboratorio.views.PanelExamenViewSet` | PanelExamenSerializer | **`LimsCatalogReadPermission`** |
| `laboratorio/tipos-examen` | `TipoExamenViewSet` | (alias duplicado) | Igual que `lab/examenes` (**misma clase**, misma protección) |
| `laboratorio/solicitudes` | `SolicitudExamenViewSet` | (alias duplicado) | Igual que `lab/solicitudes` (**misma clase**, misma protección) |
| `disponibilidades` | `api.views.DisponibilidadMedicoViewSet` | — | — |
| `excepciones` | `api.views.ExcepcionMedicoViewSet` | — | — |
| `feriados` | `api.views.FeriadoViewSet` | CRUD feriados institucionales; `GET …/turnos-pendientes/` | `CanManageAgendaMedica` |
| `diagnosticos` | `api.views.DiagnosticoViewSet` | — | — |
| `diagnosticos-cie10` | `api.views.DiagnosticoCIE10ViewSet` | Incluye `version` (solo lectura). `buscar/` devuelve solo activos; el listado, todos. Con el catálogo versionado, POST/PUT/PATCH/DELETE → 409 (`DOC_CIE10_VERSIONADO.md`) | — |
| `prescripciones` | `api.views.PrescripcionViewSet` | — | — |
| `medicamentos` | `api.views.MedicamentoViewSet` | — | — |
| `internaciones` | `api.views.InternacionViewSet` | (modelo historias_clinicas.Internacion típico) | — |
| `dashboard` | `api.views.DashboardViewSet` | ViewSet custom | — |
| `consultas-ambulatorias` | `api.views.ConsultaAmbulatoriaViewSet` | — | — |
| `registros-procedimientos` | `api.views.RegistroProcedimientoViewSet` | PROD-4-A **CERRADO**: `adjunto_resultado` write-only; `adjunto_resultado_download_url`; `GET {id}/download-adjunto-resultado/` | — |
| `registros-quirurgicos` | `api.views.RegistroQuirurgicoViewSet` | PROD-4-A **CERRADO**: `consentimiento_informado` write-only; `consentimiento_informado_download_url`; `GET {id}/download-consentimiento-informado/` | — |
| `estudios-diagnosticos` | `api.views.EstudioDiagnosticoViewSet` | — | — |
| `procedimientos-catalogo` | `api.views.ProcedimientoCatalogoViewSet` | — | — |
| `cirugia-especialidades` | `api.views.CirugiaEspecialidadViewSet` | Catálogo CIRUGIA; `?activo=`; write solo admin (`CirugiaCatalogoPermission`) | — |
| `cirugia-procedimientos` | `api.views.CirugiaProcedimientoViewSet` | `?especialidad=&activo=`; write solo admin | — |
| `cirugia-abordajes` | `api.views.CirugiaAbordajeViewSet` | `?procedimiento=&activo=`; write solo admin | — |
| `documentos` | `api.views.DocumentoViewSet` | Documentos EMR (C6.2: sin URL `/media/`; `GET {id}/download/`) | — |

**ViewSets definidos en `api/views.py` pero no registrados en `api/urls.py`:** p. ej. `SignosVitalesViewSet` — **sin ruta** en el router actual (no aparece `register` para signos).

**ViewSets duplicados en `api/views.py`:** existen `PacienteViewSet`, `TurnoViewSet`, etc. dentro de `api/views.py`; el **router importa** los de `pacientes.views` y `turnos.views`, **no** los del archivo api largo.

---

## Prefijo `catalogos/` bajo `/api/catalogos/`

Mismo `TipoAtencionViewSet`, `CentroFisicoViewSet`, más `ProcedimientoViewSet` como `catalogos-procedimientos`.

---

## Archivos médicos (`/api/archivos-medicos/`) — C6.2 [IMPLEMENTADO]

| Recurso | Notas |
|---------|-------|
| `archivos` | List/detail/create/update; **DELETE → 405**; serializer sin URL `/media/`; `download_url` + `GET archivos/{id}/download/` |
| `archivos/tipos_disponibles/` | Catálogo de tipos (autenticado) |
| `tipos/` | `tipos_archivo_publicos` AllowAny (metadatos de formulario) |

Ver `docs_synesis/reglas/documentos-e-imagenes.md`.

## Estudios complementarios (`/api/estudios-complementarios/`) — C6.4 + Etapa A [IMPLEMENTADO]

UI: «Estudios y procedimientos». SoT: `DOC_DISENO_ESTUDIOS_PROCEDIMIENTOS.md`, cierres `CIERRE_ETAPA_A0_A1`…`A6`. **No LIMS.**

| Método | Ruta | Notas |
|--------|------|-------|
| GET/POST | `/` | List/create. Filtros: `paciente`/`paciente_id`, `estado`, `practica`, `search`, **`bandeja`** (A5; filtra **antes** de paginar). Alta: solo `ESTUDIO`; rechaza proc/cirugía/`permite_multi_sesion` |
| GET | `/bandejas-resumen/` | A5: conteos por bandeja; mismos permisos + `search`/`practica`/`paciente`; **no** aplica `bandeja` |
| GET/PATCH | `/{id}/` | **PATCH no modifica `estado`** ni campos A2 protegidos; DELETE → **405** |
| POST | `/agendar-turno/` | Crea estudio mono o asigna a `estudio_id` (SOLICITADO sin turno); body opcional `sesion_id` (A4) |
| POST | `/{id}/asignar-turno/` | Sala estudio; `sesion_id` opcional (mono = PK sesión `#1`); multi (fixture) lo exige |
| POST | `/{id}/marcar-realizado/` | Circuito mono; multi → 400 sin escrituras |
| POST | `/{id}/anular/` | body `motivo_anulacion`; multi → 400 sin escrituras |
| POST | `/{id}/entregar/` | Requiere informe validado vigente; estudio `VALIDADO` |
| POST | `/{id}/corregir-clasificacion-snapshot/` | A2b admin; motivo + snapshot compatible |
| POST | `/{id}/agregar-archivo/` | body `archivo_medico_id` (mismo paciente) |
| GET | `/{id}/archivos/` | Sin URL `/media/`; `download_url` protegido |
| GET | `/{id}/archivos/{archivo_id}/download/` | Descarga vía `ArchivoMedico` |
| GET/POST | `/{id}/informes/` | Informes versionados |
| POST | `/{id}/informes/{informe_id}/emitir/` | Borrador → emitido; estudio → INFORMADO |
| POST | `/{id}/informes/{informe_id}/validar/` | Realizador o admin (módulo estudios) |
| POST | `/{id}/informes/{informe_id}/rectificar/` | Nueva versión; motivo obligatorio |
| GET | `/{id}/informes/{informe_id}/download-pdf/` | PDF; sin `/media/` |

**Bandejas (`bandeja=`):** `pendiente_programar` \| `programados` \| `documentacion_pendiente` \| `pendiente_entrega` \| `finalizados` \| `anulados` \| `todos`. Criterios en `CIERRE_ETAPA_A5.md` / `estudios/bandejas.py`.

**Deshabilitado aún:** altas proc/cirugía/multi; reprogramar/cancelar reserva de estudio (Etapa B); realización/informes por sesión.

### TURNOS-M08a — ventanilla: origen de la reserva y cobertura (solo servidor) [IMPLEMENTADO]

Contrato privado para el escritorio interno (agenda/estudios). Portal paciente, app y check-in sin cambios. Sin migraciones (campos existentes `Turno.origen` y `Turno.modalidad_cobertura`).

**Valores reales:** `origen` / `origen_turno` ∈ `SISTEMA` \| `TELEFONO` \| `PRESENCIAL`; `modalidad_cobertura` ∈ `PARTICULAR` \| `OBRA_SOCIAL` (`''` = no informado, históricos). `origen_turno` es el **canal logístico del Turno**; no confundir con `origen` del estudio (`INTERNO`/`EXTERNO`, dato clínico).

**Consulta — `POST /api/turnos/`** (secretaría/admin; sede del recurso validada también después de resolver la franja publicada):

```json
{"paciente_id": 1, "medico_id": 2, "recurso_id": 3,
 "fecha_hora_inicio": "2027-01-13T09:00:00-03:00", "fecha_hora_fin": "2027-01-13T09:20:00-03:00",
 "origen": "PRESENCIAL", "modalidad_cobertura": "PARTICULAR"}
```

Respuesta 201 = `TurnoSerializer` (`id`, `estado`, `origen`, `modalidad_cobertura`, …). `origen=PRESENCIAL` explícito → `estado=RESERVADO` (el paciente confirma en el aviso de la víspera, M07; exige `paciente_id`). Sin `origen` o con `SISTEMA`/`TELEFONO` → `CONFIRMADO` (como antes). El `estado` enviado por el cliente se ignora. El escritorio debe preseleccionar `PRESENCIAL` en el alta nueva de ventanilla y enviarlo siempre de forma explícita; el servidor **no** lo infiere. Confirmar en persona: `POST /api/turnos/{id}/confirmar/`.

**PATCH/PUT `/api/turnos/{id}/`:** `origen` distinto del actual → 400 (`{"origen": [...]}`), mismo valor = idempotente. `modalidad_cobertura` editable salvo turno (o su cadena de reprogramaciones) con `PagoReservaTurno` `PAGADO` → 400. Campos de pago (`pagado`, `pago_estado`, …) no existen en el contrato y se ignoran: no hay forma de simular un pago. Cambio de `recurso_id` a otra sede → 400.

**`POST /api/turnos/{id}/reprogramar/`:** el turno nuevo conserva `origen` y `modalidad_cobertura`; enviarlos con otro valor → 400. `recurso_id` de otra sede → 400.

**Estudios — `POST /api/estudios-complementarios/{id}/asignar-turno/`** y **`POST /agendar-turno/`** (campos nuevos opcionales):

```json
{"recurso_id": 5, "medico_id": 2, "sesion_id": 9,
 "fecha_hora_inicio": "2027-01-13T10:00:00-03:00", "fecha_hora_fin": "2027-01-13T10:20:00-03:00",
 "origen_turno": "PRESENCIAL", "modalidad_cobertura": "OBRA_SOCIAL"}
```

`agendar-turno` además: `paciente_id`, `tipo_estudio`, `origen` (clínico, default `EXTERNO`), `descripcion_clinica`, `estudio_id?`. `PRESENCIAL` → turno `RESERVADO`; el estudio pasa a `CONFIRMADO` (estado de la orden ≠ estado logístico del turno). Sin enviar → `SISTEMA`, cobertura `''`, `CONFIRMADO` (como antes). Pedidos por app/portal (`estudios.pedido_paciente`) sin cambios.

**Reasignación tras «No asistiré» (M07a):** mismo `asignar-turno` con el `sesion_id` de la sesión (mono: opcional). Conserva `origen`/`modalidad_cobertura` del turno liberado y nace `RESERVADO` (segundo aviso). Enviar otros valores → 400 `{"origen_turno"|"modalidad_cobertura": [...]}`. Una sola reasignación por vínculo.

**`POST /{id}/reprogramar-turno/`:** conserva origen y cobertura (valores distintos → 400). Sede del recurso nuevo **y** del turno vigente.

**Sede:** asignar/agendar/reprogramar estudio con recurso fuera de `sedes_efectivas(user)` → 400 `{"recurso_id": [...]}` sin escrituras. Admin o usuario sin sedes = sin filtro.

**Respuesta (detalle del estudio, aditivo, solo lectura):** además de `turno_id`/`turno_estado` (espejo; en multisesión con >1 vigente es `null`):

```json
{"turno_origen": "PRESENCIAL", "turno_modalidad_cobertura": "OBRA_SOCIAL",
 "sesiones_turno": [
   {"sesion_id": 9, "numero_sesion": 1, "estado_sesion": "PENDIENTE",
    "turno_id": 41, "turno_estado": "CANCELADO", "turno_fecha_hora_inicio": "2027-01-13T13:00:00+00:00",
    "turno_origen": "PRESENCIAL", "turno_modalidad_cobertura": "OBRA_SOCIAL",
    "reasignable_tras_no_asistencia": true}]}
```

El escritorio identifica el turno real de cada sesión con `sesiones_turno[].turno_id` y ofrece «Reasignar» cuando `reasignable_tras_no_asistencia=true` (sesión PENDIENTE + turno CANCELADO por la respuesta auditada del paciente + sin reasignación previa). La acción revalida bajo cerrojo.

**Visibilidad del contrato privado (revisión Codex):** `turno_origen`, `turno_modalidad_cobertura` y `sesiones_turno` solo se incluyen para quien puede asignar turnos de estudio (`usuario_puede_asignar_turno_estudio`: admin, médico, secretaría). Otros lectores (enfermería, portal del paciente con estudio `ENTREGADO`, serializer sin request) **no** reciben esas claves y el cuerpo preexistente queda igual. Con sedes limitadas: espejo de otra sede → se omiten `turno_origen`/`turno_modalidad_cobertura`; fila de `sesiones_turno` cuyo turno real es de otra sede → solo `{sesion_id, numero_sesion, estado_sesion, reasignable_tras_no_asistencia: false}`.

**Sede bajo cerrojo (revisión Codex):**
- `POST /api/turnos/{id}/reprogramar/` (personal con sedes): la sede se exige sobre el **recurso final** que fija la franja publicada, con o sin `recurso_id`, antes de crear el turno nuevo o cancelar el anterior → 400 `{"recurso_id": [...]}` sin efectos. `GET /slots-reprogramacion/` solo ofrece franjas de consultorios de sus sedes. Pacientes (portal/app) sin esta restricción.
- `PUT/PATCH /api/turnos/{id}/` (secretaría/admin): el turno se bloquea **antes** de leer la instancia y validar el serializer (orden turno → paciente → médico → recurso); se verifican la sede vigente del turno y la del recurso destino. Una respuesta de asistencia ya aplicada (`asistencia_confirmada_en`, `CANCELADO` por «No asistiré») no se pisa.
- Estudios (`asignar-turno`, `agendar-turno` con `estudio_id`, `reprogramar-turno`): con indicación → sesión → turno bloqueados se valida la sede del **turno real previo de la sesión** (no del espejo) → 400 `{"detail": ...}`, y la del recurso destino releída tras su cerrojo → 400 `{"recurso_id": [...]}`.

**Auditoría (sin PHI):** alta de turno → metadata `origen`, `modalidad_cobertura`, `estado_alta`; `estudio_asignar_turno` → `estado_turno`, `origen_turno`, `modalidad_cobertura`; `estudio_reprogramar_turno` → `origen_turno`, `modalidad_cobertura`.

**Reversión:** revertir el diff de `turnos/{views,turno_estado}.py`, `estudios/{services,serializers,views}.py`; no hay migraciones ni datos a revertir (los turnos ya creados conservan sus valores).

**Pruebas:** `movil/tests/test_turnos_m08a_ventanilla.py`, `movil/tests/test_turnos_m08a_revision.py`, `estudios/tests/test_ventanilla_m08a.py`, `estudios/tests/test_ventanilla_m08a_revision.py` (concurrencia PATCH vs. respuesta móvil: intercalación determinística + orden cerrojo → serializer; hilos reales en PostgreSQL a cargo de la regresión de Codex).

### TURNOS-M09a1 — libro inmutable de caja (solo servidor) [IMPLEMENTADO, sin endpoints]

Sin endpoints ni UI nuevos. Migración aditiva `movil 0011` (tabla `MovimientoCaja` + backfill de transferencias ya confirmadas + triggers PostgreSQL de inmutabilidad). Reglas en `DOC_REGLAS_NEGOCIO.md` (TURNOS-M09a1).

| Endpoint | Cambio |
|---|---|
| `POST /api/movil/reservas-cbu/{id}/confirmar/` | Misma entrada y misma respuesta de éxito. Asienta la transferencia verificada en el libro dentro de la misma transacción (una sola vez; los reintentos idempotentes no asientan de nuevo). Nuevo error posible **409 `registro_caja`** si el libro no puede registrar el cobro: no se crea turno ni pago y la reserva sigue `EN_REVISION`; mensaje sin detalles técnicos. |

Servicio interno (`movil/caja.py`, sin API): `registrar_movimiento` (solo cobro en caja/garantía/devolución/pérdida, origen `CAJA`), `registrar_cobro_transferencia` (único camino de `COBRO_TRANSFERENCIA`), `registrar_correccion` (solo `AJUSTE_*` contra un asiento persistido), `titular_actual_id`, `saldo_profesional`, `importe_valido`, `fecha_local_ba`. Idempotencia por identidad completa de la operación (ver reglas); un reintento de confirmación por otro verificador autorizado no duplica ni reatribuye el asiento. Pruebas: `movil/tests/test_turnos_m09a1.py` (concurrencia y triggers en PostgreSQL a cargo de la regresión de Codex).

### TURNOS-M08b — recepción y llamados (solo servidor) [IMPLEMENTADO, pendiente escritorio M08c y app M08d]

Sin migraciones. Contratos previos y estados sin cambios; todos los campos nuevos son aditivos. Reglas en `DOC_REGLAS_NEGOCIO.md` (TURNOS-M08b).

**`GET /api/recepcion/llegadas/tablero/`** (escritorio). Solo para recepción administrativa (secretaría/enfermería/admin; nunca laboratorio ni médico) cada ítem de `llegadas[]` y de `turnos_pendientes_checkin[]` suma:

```json
{"pagado_online": true, "distintivo_pago": "PARTICULAR PAGADO ONLINE"}
```

(`false` / `null` si no corresponde). Para los demás roles las claves no existen. `GET /api/recepcion/llegadas/` (serializer general), TV, kiosco y espera QR no las tienen. Pendientes y llegadas aplican los mismos filtros de rol, cobertura, sede del turno y del puesto; `puesto_sugerido_id` sale solo de puestos comunes o de las sedes del usuario, y además comunes o de la sede del turno; si no hay ninguno válido el turno igual se lista para su sede con `puesto_sugerido_id: null`, `puesto_sugerido_label: ""` (el escritorio M08c debe tolerarlo).

**`POST /api/recepcion/llegadas/checkin-turno/`** `{"turno_id": n, "puesto_id"?: n, "pasar_a_medico"?: true}`: 403 (mensaje fijo, sin datos) si el rol, la cobertura del día o la sede no permiten operar el turno, o si devolvería una llegada existente que el usuario no ve; 400 `{"puesto_id": ...}` si el puesto es de otra sede (del usuario o del turno, aunque el usuario tenga ambas) o la sala L (también con llegada existente); 400 `{"puesto": ...}` si no hay puesto automático común o de la sede del turno; 400 `{"turno": ...}` si el turno es de otro día, está `CANCELADO` o (alta nueva) `REALIZADO`. `pasar_a_medico` solo para consulta pagada online (si no, 400 `{"pasar_a_medico": ...}` sin crear la llegada); doble clic/simultáneo = un pase y una auditoría (`metadata.evento=pase_cola_medico`, `canal`, `pagado_online` booleano).

**`POST /api/recepcion/llegadas/{id}/derivar-espera/`**: revalida bajo bloqueo (turno → llegada) rol, cobertura, tipo actual, sede del turno y sede del puesto actual de la llegada (403) y vínculo/estado del turno (400; `CANCELADO`/`REALIZADO` no se reabren). Segundo pase → 400, sin segunda auditoría.

**App — `GET /api/movil/recepcion/hoy/`** (aditivo, booleans y mensajes previos sin cambios):

- Raíz: `servidor_ahora` — hora de referencia del servidor, ISO 8601 con zona (ej. `"2027-03-15T12:00:00-03:00"`), la misma con la que se calcularon `en_ventana`/`puedo_estoy_en_sala`. Una sola vez en la raíz, no por ítem.
- Ítems de `turnos_estoy_en_sala[]`, contrato mínimo siempre presente: `turno_id`, `tipo_actividad`, `en_ventana`, `puedo_estoy_en_sala`, `anunciado`, `en_curso`, `codigo_llamado`.
- Opcionales (el cliente M08d debe tolerar su ausencia): `pagado_online` (bool) y `mensaje_pago` (texto fijo o `''`) — se omiten si una llegada vigente de otra persona bloquea el ítem (sin revelar motivo ni datos ajenos); `ventana_desde` / `ventana_hasta` (ISO con zona, ventana `[desde, hasta)` = 1 h antes del inicio hasta el inicio) — solo en ítems aptos (sin bloqueo, sin anuncio previo y sin consulta en curso). Con `servidor_ahora` el celular calcula la apertura aunque su reloj esté desajustado: `apertura_local = ventana_desde − (servidor_ahora − reloj_del_celular_al_recibir)`.
- `estoy_en_sala` (anuncio vigente del titular) suma `pagado_online` y `mensaje_pago`.

**`POST /api/movil/recepcion/estoy-en-sala/`**: misma pareja `pagado_online`/`mensaje_pago` en la respuesta. Solo el titular; sin importe ni datos bancarios; no es prioridad clínica. Rechazos: `400 {"detail", "code": "turno_no_disponible"}` (turno ajeno, reasignado, cancelado, otro día, cuenta/sesión inválida tras la espera), `"anuncio_no_disponible"` (llegada ajena o sin puesto válido para la sede del turno), `"consulta_en_curso"`; fuera de ventana → 400 con mensaje fijo.

**App — `GET /api/movil/llamado-activo/`**: `{"activo": false}` o `{"activo": true, "llegada_id", "destino", "llamado_en", "numero_orden_dia", "codigo_llamado", "paciente", "tipo": "llamado_medico", "institucion"}`. La app debe guardar `llamado_en` **como texto, sin reformatear** (precisión de microsegundos).

**App — `POST /api/movil/llamado-activo/`** («Ya voy»):

| Cuerpo | Resultado |
|---|---|
| vacío o `{}` (apps anteriores) | modo compatible: confirma el llamado vigente que mostraría el GET; `200 {"ok": true, "activo": false[, "estado_flujo", "codigo_llamado"]}` |
| `{"llegada_id": int, "llamado_en": "ISO con zona", "institucion"?: "CODIGO"}` | confirma solo ese llamado si sigue siendo el vigente del titular: `200` como arriba; si no → `409 {"ok": false, "code": "llamado_no_vigente", "detail"}` |
| cualquier otro (JSON no objeto o roto, claves desconocidas, parcial, id no entero/bool/flotante/fuera de rango, fecha inválida, sin zona o futura, institución distinta) | `400 {"ok": false, "code": "llamado_invalido", "detail"}` sin efectos |

**Push de llamado** (`recepcion/push_llamado.py`, `data`): exactamente `{"tipo": "llamado_medico", "institucion", "llegada_id", "llamado_en", "destino", "numero_orden_dia", "codigo_llamado"}`; sin nombre, DNI, datos clínicos ni de pago. `llamado_en` del push y del GET identifican el mismo instante.

**Próxima conexión:** M08c (escritorio) mostrará el distintivo y el botón «A cola médico» de pendientes con `pasar_a_medico`. M08d (app TS: `mobile/src/lib/notifications.ts`, `llamadoPoll.ts`, `app/_layout.tsx`) confirmará con el GET antes de mostrar, descartará otra institución/sesión y enviará `llegada_id` + `llamado_en` tal cual.

**Pruebas:** `recepcion/tests/test_pago_online_m08b.py`, `movil/tests/test_turnos_m08b_llamados.py` (carreras con dos conexiones solo en PostgreSQL).

**Frontend:** `estudiosComplementariosApi.ts`, listado con chips de bandeja.

Ver `docs_synesis/reglas/documentos-e-imagenes.md`.

## Registros procedimiento / quirúrgico — PROD-4-A + PROD-4-B [CERRADO — jun 2026]

Descarga segura (PROD-4-A) + auditoría en descarga exitosa (PROD-4-B). `log_event` con `action='UPDATE'`, `after=None`, metadata mínima (sin path/filename/contenido).

| Método | Ruta | Notas |
|--------|------|-------|
| GET | `registros-procedimientos/{id}/` | Sin URL `/media/`; `adjunto_resultado_download_url` si hay adjunto |
| GET | `registros-procedimientos/{id}/download-adjunto-resultado/` | Descarga autenticada; auditoría `registro_procedimiento_adjunto_download` (PROD-4-B) |
| GET | `registros-quirurgicos/{id}/` | Sin URL `/media/`; `consentimiento_informado_download_url` si hay archivo |
| GET | `registros-quirurgicos/{id}/download-consentimiento-informado/` | Descarga autenticada; auditoría `registro_quirurgico_consentimiento_download` (PROD-4-B) |

Upload en create/update: campo `adjunto_resultado` / `consentimiento_informado` (multipart). Cliente **no** debe usar `/media/` ni `FileField.url`.

---

## Documentos EMR (`/api/documentos/`) — C6.2

| Método | Ruta | Notas |
|--------|------|-------|
| GET | `documentos/` | Filtrado por rol; sin URL media en JSON |
| POST | `documentos/` | Upload; auditoría `documento_create` |
| GET | `documentos/{id}/download/` | Descarga autenticada; auditoría `documento_download` |
| DELETE | `documentos/{id}/` | **405** — eliminación física no permitida |

---

## Internación (`/api/internacion/`)

| Recurso | ViewSet |
|---------|---------|
| `sectores` | `SectorViewSet` |
| `camas` | `CamaViewSet` |
| `internaciones` | `InternacionViewSet` (app `internacion`) |
| `gestion-altas` | `GestionAltaViewSet` — listado administrativo, sin datos clínicos |

`gestion-altas`:

- `GET ?estado=INTERNADO|EN_TRAMITE|DE_ALTA|ANTERIOR&search=` — paginado, con conteos en `resumen`. Sin `estado` excluye `ANTERIOR`. Agrupado por sector: UCO, UCE, otros. Permiso `IsInternacionStaff`.
- `POST {id}/alta-gestion/` — registra `fecha_alta_gestion` (entre el día en que dejó la cama y hoy) y `observacion` opcional. Permiso `IsInternacionAltaGestion`.
- `PATCH` / `DELETE {id}/alta-gestion/` — corregir / anular; solo admin.

---

## Auditoría (`/api/auditoria/`)

| Recurso | Métodos | Permiso |
|---------|---------|---------|
| `events` | GET list/detail | `IsAuditAdmin` |

---

## Usuarios (`/api/usuarios/`)

| Recurso | ViewSet |
|---------|---------|
| `users` | `UserViewSet` |
| `profiles` | `UserProfileViewSet` |
| `auth` | `AuthViewSet` |
| `token/` | `CustomTokenObtainPairView` |
| `token/refresh/` | `TokenRefreshView` |
| `register/` | `PacienteRegisterView` |

---

## Acciones custom detectadas (no exhaustivo)

| Ruta aproximada | Método | Descripción |
|-----------------|--------|-------------|
| `/api/pacientes/buscar/` | GET | Búsqueda `q` |
| `/api/pacientes/{id}/convertir-control-ambiental/` | POST | Solo rol `admin` activo. Cuerpo único `{"confirmar": true}`. Devuelve la ficha con `es_control_ambiental=true` y audita el cambio. Rechaza datos adicionales (400), cuentas vinculadas y sitios ya convertidos (409). |
| `/api/pacientes/fusion/sospechosos/` | GET | Grupos con mismo apellido+nombre (admin, secretaría lab) |
| `/api/pacientes/fusion/previsualizar/` | GET | `conservar_id`, `duplicado_id` → registros, bloqueos, campos completables (no escribe) |
| `/api/pacientes/fusion/ejecutar/` | POST | Fusiona y borra la duplicada; `confirmar_dni_duplicado`, `completar_datos`, `usar_dni_duplicado`; 409 con `bloqueos` |
| `/api/historias-clinicas/{id}/resumen/` | GET | Resumen HC |
| `/api/lab/pedidos-completos/` | POST | **Confirmación atómica** multi-material (N clínicas + M micros). Roles: médico, secretaría, LIMS write. Body: `paciente_id`, `fecha_programada_toma`, `solicitudes_lab[]` (`material_pedido`, `examenes_ids`, `paneles_ids`), `estudios_micro[]` (`material_pedido`, `tipo_cultivo_id`, `tipo_muestra_micro_id`). Header `Idempotency-Key` opcional (mismo payload → mismos IDs; payload distinto → 409). |
| `/api/lab/solicitudes/{id}/tomar-muestra/` | POST | Genera tubos (`Muestra` en `PENDIENTE_TOMA`). **No** afirma `PENDIENTE` → `EN_PROCESO` en todos los casos: con tubos la orden puede seguir `PENDIENTE` hasta escanear `TOMADA`; sin tubos (legacy) puede avanzar en el mismo POST. |
| `/api/lab/solicitudes/{id}/cargar-resultados/` | POST | Carga valores resultado; body `resultados[]` con `id`, `valor` (obligatorio para considerar cargado), `es_patologico`, `observaciones`, **`muestra_id`** opcional salvo que `TipoExamen.requiere_muestra=True` (B2-B: entonces obligatorio en payload o FK previa). **B4.1 (retrocompatible):** por ítem también `valor_numerico`, `unidad`, `es_critico`; si no viene `unidad` y el `TipoExamen` tiene `unidad_default`, se copia; si hay rango/críticos estructurados en catálogo, se calculan `es_patologico`/`es_critico` y snapshots de referencia. Respuesta de lectura incluye campos estructurados en `resultados[]`. Estados cargables de **orden:** `EN_PROCESO`, `INFORMADO_PARCIAL`, `LISTO_PARA_VALIDAR` (no `FINALIZADO`). |
| `/api/lab/solicitudes/{id}/validar/` | POST | Libera la orden (`LISTO_PARA_VALIDAR` → `FINALIZADO`). **admin** / **bioquimico** / **superuser** (`ROLES_LIMS_VALIDAR` + bypass). **`laboratorio` no valida.** `is_staff` no alcanza. |
| `/api/lab/solicitudes/{id}/finalizar/` | POST | Alias de `validar` (misma transición y permisos). |
| `/api/lab/solicitudes/{id}/informe-pdf/` | GET | **PDF-1:** informe LIMS básico en PDF (generado en memoria; `Content-Type: application/pdf`; nombre `informe-lims-solicitud-{id}.pdf`; sin `/media/`; auditoría `lims_informe_pdf_download`; no modifica estado). **Estados:** `FINALIZADO` o `INFORMADO_PARCIAL` (banner «INFORME PARCIAL»; roles parcial: admin/lab/bio/médico/secretaría). **Frontend:** `limsApi.downloadInformeLimsPdf` en detalle de orden, Paciente 360, guardia, internación y consulta HC. |
| `/api/lab/solicitudes/{id}/etiqueta/` | GET | JSON ZPL |
| `/api/atenciones/` | POST | **Compat/deprecated (C5.10.2):** alta idempotente de `Atencion` desde `turno`; no mueve estado del turno; headers `Deprecation`, `X-Synesis-Deprecated-Endpoint`, `X-Synesis-Replacement-Endpoint`, `Warning`. **Errores:** payload inválido con actor autorizado → **400** (turno inexistente, sin médico, etc.); turno ajeno o sin permiso de creación → **403** |
| `/api/atenciones/{id}/cerrar/` | POST | Cerrar atención |
| `/api/turnos/{id}/iniciar-atencion/` | POST | **Flujo clínico activo (C5.10.1):** crea/obtiene atención, turno → `REALIZADO`, registro hijo; sin headers deprecated |
| `/api/turnos/` + query | GET | `start`, `end`, `all` |
| `/api/turnos/revision/` | GET | Stamp liviano `{ revision: "<iso>\|<count>" }` sobre el queryset visible al usuario (mismo alcance que list). Fase híbrida multi-cliente: el front hace poll ~1s y solo refetch completo si cambia. Sin WebSocket/SSE. Espejo móvil: `GET /api/movil/turnos/revision/` |
| `/api/movil/turnos/revision/` | GET | **[TURNOS-M02, dic 2026]** Sin turnos visibles: `0\|0` (contrato previo, sin más consultas). Con turnos: `{digest}\|{cantidad_de_turnos}`; el digest es **opaco** (no expone conteos ni estados clínicos) y cambia con turnos, llegadas del mismo turno/paciente (sin laboratorio) y atención clínica del mismo paciente (pase, llamado, apertura y cierre). La web (`/api/turnos/revision/`) no cambia. |
| `/api/movil/turnos/` y detalle | GET | **[TURNOS-M01/M02]** Campos extra: `reprogramar_hasta` (ISO, límite 14:00:00 del día hábil anterior en consultas pagadas por app; `null` si no aplica), `medico_especialidad_id`, `estado_presentacion` (solo paciente: `EN_ATENCION` desde el pase de secretaría o atención abierta/en revisión; `REALIZADO` solo con atención FINALIZADA; anunciado/llamado a ventanilla → `CONFIRMADO`; otros perfiles = `estado`). Sin cambios de estado en BD. |
| `/api/movil/turnos/reservar-horario/` | POST | **[TURNOS-M01]** Tope por paciente y **especialidad** (un turno de consulta futuro activo por especialidad, cualquier origen; estudios, cancelados, realizados y pasados no cuentan). Bloquea la fila del paciente antes de validar. 400 `code: tope_especialidad`. El portal web conserva el tope global. **[TURNOS-M03]** Solo franjas `CONSULTA` en recurso `CONSULTORIO` (estudios, recurso de sala o sin recurso → 400 `code: solo_consulta`). Cobro **exclusivo de la app** vía hook `_validar_canal_reserva_paciente` (dentro del atomic, antes de cobertura y tope); `MOBILE_PAGO_RESERVA_ENABLED=False` (default) = reserva actual sin cobro (OS u omisión válidas). Con el flag ON: omisión u `OBRA_SOCIAL` → 400 `modalidad_no_admitida`; `PARTICULAR` sin cobro integrado → 400 `pago_no_disponible`; ninguna alta ni pago; mensajes sin nombres de ajustes. El cliente nunca envía montos, ids ni estados de pago (campos extra → 400). |
| `/api/turnos/reservar-horario/` (portal web) | POST | **[TURNOS-M03]** Nunca depende del cobro móvil: con el flag ON u OFF conserva cobertura, mensajes y tope global. |
| `/api/movil/me/` y `/api/movil/login/` (`user`) | GET/POST | **[TURNOS-M03]** Campo aditivo `reserva_consulta` (paciente con turnos; resto `null`): `{modo: "SIN_COBRO", disponible: true}` con el flag OFF; `{modo: "PARTICULAR_PAGO_TOTAL", disponible: false, mensaje}` con el flag ON y sin integración. Solo gobierna el alta de turnos nuevos en la app; `puede_turnos`, lectura, detalle, estudios y reprogramación (sin nuevo cobro) no cambian. |
| `/api/movil/medicos/{id}/slots/` | GET | **[TURNOS-M03]** Paciente: solo `tipo=CONSULTA` (default); `tipo=ESTUDIO` o `tipo_estudio` → 400 `code: solo_consulta`. Los turnos de estudio ya otorgados siguen visibles en `/api/movil/turnos/`. Médico sin cambios. |
| `/api/movil/turnos/{id}/reprogramar-horario/` y `/reprogramar/` | POST | **[TURNOS-M01 + correcciones]** Paciente: consulta particular pagada por app → una vez, mismo médico, hasta 14:00:00 del día hábil anterior; presencial → no; resto → política previa (48 h). Mismo instante del turno (comparado normalizado, p. ej. `10:00-03:00` = `13:00Z`) → **400** `code: mismo_horario` sin mutar, sin historial, sin consumir el cambio ni avisar. Con el turno bloqueado se bloquea la fila del paciente **antes** de disponibilidad/separación y de los cerrojos de médico/consultorio (orden turno → paciente → médico → recurso; serializa reprogramación+reprogramación y reserva+reprogramación). Solo la respuesta de `/reprogramar/` (genérica) agrega `aviso_reprogramacion: "programado"` = intento post-commit, no entrega; `/reprogramar-horario/` sigue devolviendo el turno serializado. Aviso: un único lote a Expo (≤100 mensajes, tokens válidos sin repetir, sin reintentos, `timeout=(3, 5)` de conexión y lectura — no es un plazo total garantizado), sin WhatsApp; secretaría sin cambios. |
| `/api/movil/turnos/{id}/confirmar/`, `/asistencia/`, `/cancelar/` | POST | **[TURNOS-M02]** Paciente: si la consulta ya está en atención o realizada (presentación) → **403** sin mutar. Staff/web sin cambios. **[TURNOS-M07a]** Paciente con turno PRESENCIAL o consulta pagada por app: `/asistencia/` y `/confirmar/` → **403** `code: canal_no_admitido` (salvo `/confirmar/` para aceptar una propuesta de secretaría pendiente); `/cancelar/` sigue siendo solo el rechazo de esa propuesta. Legacy sin cambios. |
| `/api/movil/turnos/` y detalle — `aviso_asistencia` | GET | **[TURNOS-M07a]** Objeto aditivo (solo paciente titular, turno RESERVADO/CONFIRMADO; `null` en legacy y otros roles): `{tipo: PRESENCIAL\|PAGADO_APP, apertura, cierre, hora_referencia, elegible, acciones[], respondido, reagendar_hasta}` (ISO, Buenos Aires). PRESENCIAL: `apertura` 12:00 del día calendario anterior, `cierre` = inicio del turno, `acciones` `ASISTIRE`/`NO_ASISTIRE` si no respondió, sin propuesta de staff pendiente ni llegada/atención; `reagendar_hasta: null`. PAGADO_APP: recordatorio de la víspera, `cierre` = 00:00 del día del turno (no se muestra como «mañana» ese día), `acciones` `REAGENDAR` solo si M01-M03 aún lo permiten; `reagendar_hasta` = límite 14:00:00 del hábil anterior (distinto del cierre). No reemplaza `puede_reprogramar`/`reprogramar_hasta`. |
| `/api/movil/turnos/{id}/respuesta-asistencia/` | POST | **[TURNOS-M07a]** Solo paciente titular y turno PRESENCIAL. Body `{respuesta: ASISTIRE\|NO_ASISTIRE, inicio: ISO visto por la app, confirmar_liberacion: bool}` (`NO_ASISTIRE` exige `confirmar_liberacion=true`, si no **400** `confirmar_liberacion`). Transaccional e idempotente (`applied=false` si ya estaba aplicada); bajo cerrojo revalida titularidad en BD, horario vigente (`inicio` y sin reemplazo), estado, inicio no alcanzado, sin llegada/atención, sin propuesta pendiente y apertura 12:00. `ASISTIRE`: RESERVADO→CONFIRMADO + asistencia en una operación. `NO_ASISTIRE`: consulta → `turno_estado.cancelar_turno` (motivo fijo); estudio → `estudios.services.registrar_no_asistencia_turno_estudio` (cerrojos estudio→sesión→turno; no anula la indicación, sesión PENDIENTE). Un CANCELADO solo es reintento válido con evidencia de auditoría de ese paciente/turno/horario. Respuesta `{respuesta, applied, estado, turno}`. Errores `{detail, code}`: 404 ajeno/inexistente, 403 `rol`/`no_aplica`, 409 `horario_cambiado`, `no_vigente`, `turno_pasado`, `en_curso`, `propuesta_pendiente`, `antes_de_hora`, `ya_respondio` (sin textos técnicos). |
| `/api/movil/recepcion/estoy-en-sala/` | POST | **[TURNOS-M02]** Si la consulta ya pasó con el médico o terminó → **400** `code: consulta_en_curso`, sin reenviar a ventanilla (también por acceso directo). `GET /api/movil/recepcion/hoy/` agrega `en_curso` por turno y no informa `estoy_en_sala` de un turno ya en atención (presentación con `select_related`/prefetch, sin consultas por turno). El POST relee el turno bajo lock y revalida dueño, fecha, estado y ventana → 400 `code: turno_no_disponible` (o mensaje de ventana) sin exponer otra llegada. |
| `/api/movil/configuracion-consultas/` | GET/PUT | **[TURNOS-M04, dic 2026]** Solo rol `medico` con ficha `Medico` vinculada (nunca por `is_staff`; resto → **403**); auth móvil exclusiva (sesión web no sirve). El médico sale de la sesión: claves no admitidas (p. ej. `medico_id`) → **400** sin guardar. GET devuelve `piloto_global_activo` (flag `MOBILE_PAGO_RESERVA_ENABLED`), `version` (0 sin configuración), `habilitada` (default `false`), `todos_los_dias`, `dias_semana` (0=lunes…6=domingo), `importe_particular` (string ARS o `null`), **[M06c]** `anticipacion_minima_dias_habiles` (default y piso **2**, máximo técnico 3650; PUT acepta solo un entero JSON: rechaza 0, 1, negativos, fracciones —también `2.0`—, booleanos, textos y desbordes con 400 en español) y `anticipacion_minima_dias_habiles_minimo` (2); `anticipacion_minima_horas` queda como **legado** (GET = días × 24; si una app anterior manda solo horas se traduce a `max(2, ceil(h/24))` días y **nunca baja** el plazo vigente; con ambos campos manda días), `cbu`, `cbu_titular` (solo al dueño), `reglas[]` `{id, obra_social_id, obra_social_nombre, plan, no_atiende, precio_especial}` y `secretarias[]` `{id, usuario_id, nombre, puede_ver_totales, puede_hacer_cierres, vigente}`. PUT reemplaza todo con control de versión (versión vieja o carrera → **409** «Recargá antes de guardar», sin pisar datos de otra sesión); revalida la ficha bajo `atomic` + `select_for_update` filtrando por el `user_id` autenticado (ficha reasignada entre medio → 403 sin guardar). CBU: se quitan espacio/guion/punto y se exigen 22 dígitos ASCII, ambos verificadores y ningún bloque completo en cero (8 o 14); errores controlados, nunca excepción. Reglas: `no_atiende` y `precio_especial` son **excluyentes** (precio ≤ importe); errores de reglas/secretarías como textos `«Regla N: …»` / `«Secretaría N: …»`. Respuestas (también errores) con `Cache-Control: no-store`. Auditoría `CONSULTA_ONLINE_CONFIG` sin CBU ni titular (solo `cuenta_cargada`, `cuenta_modificada`, `titular_modificado`, ids y nombres de campos; **[M06c]** `anticipacion_minima_dias_habiles` en antes/después y en `campos_modificados`). No cobra ni reserva. |
| `/api/movil/configuracion-consultas/opciones/` | GET | **[TURNOS-M04]** Mismo permiso. `{obras_sociales: [{id, nombre}], secretarias: [{id, nombre}]}`: obras activas sin `PARTICULAR`; secretarías institucionales activas con sede compatible (nunca `secretaria_lab`). `no-store`. |
| `/api/movil/me/` (`reserva_consulta`) | GET | **[TURNOS-M05]** Con el flag ON agrega la clave aditiva `circuito: "TRANSFERENCIA_CBU"` (la app nueva usa `/reservas-cbu/`); `disponible` sigue `false` para el POST directo y se conserva `mensaje` para apps anteriores. Flag OFF sin cambios. |
| `/api/movil/reservas-cbu/` | GET | **[TURNOS-M05]** Paciente (Bearer móvil). Sus reservas: `{fecha_servidor, reservas: [{id, estado (PENDIENTE_COMPROBANTE·VENCIDA·EN_REVISION·CORRECCION·CONFIRMADA·DESCARTADA), medico, fecha_hora_inicio/fin, importe, moneda, vence_en (solo pendiente vigente), fecha_servidor, motivo (corrección/descarte), turno_id (confirmada), puede_cargar_comprobante, transferencia}]}`. `transferencia {cbu, titular, importe}` solo en pendiente vigente (nunca vencida ni corrección). `no-store`. |
| `/api/movil/reservas-cbu/medicos/` | GET | **[TURNOS-M05, M06c]** Paciente. Médicos habilitados con precio aplicable (`importe`, `origen_precio`, `cobertura_no_atendida`, `dias_semana`) y, por médico, `anticipacion_minima_dias_habiles` (≥ 2) y `fecha_minima_reserva` (`YYYY-MM-DD`, hora de Buenos Aires; `null` solo si no hay fecha calculable); `fecha_servidor` = reloj único usado para todas las fechas. `anticipacion_minima_horas` queda solo por compatibilidad con apps anteriores (= días × 24, informativo: NO es la regla). Sin CBU. Flag OFF → `{disponible: false, medicos: []}`. |
| `/api/movil/reservas-cbu/medicos/{id}/slots/?fecha=AAAA-MM-DD` | GET | **[TURNOS-M05, M06c]** Paciente, flag ON. Solo CONSULTA en CONSULTORIO y día online habilitado; excluye turnos y retenciones vigentes (médico O recurso). Respuesta `{fecha, fecha_servidor, anticipacion_minima_dias_habiles, fecha_minima_reserva, anticipacion_minima_horas (legado), slots}` con UNA lectura de configuración y UN reloj. Fecha anterior a `fecha_minima_reserva` → `slots: []` (no consulta la agenda). |
| `/api/movil/reservas-cbu/cotizar/` | POST | **[TURNOS-M05]** Paciente, flag ON. `{horario_id, inicio}` → `{cotizacion (token firmado 15 min), importe, moneda, modalidad: PARTICULAR, medio_pago: TRANSFERENCIA_CBU, pago_total: true, factura_obra_social: false, aviso_obra_social, plazo_comprobante_horas: 2, condiciones {version, hash, titulo, clausulas[{numero, texto}], aviso_piloto, aviso_obra_social}}`. Sin CBU. Errores 400/409 con `code` (`anticipacion_minima`, `dia_no_habilitado`, `horario_no_disponible`, `tope_especialidad`, `separacion`, `solo_consulta`). **[M06c]** `anticipacion_minima` (400) agrega `anticipacion_minima_dias_habiles`, `fecha_minima_reserva` y un `detail` con la primera fecha permitida (`DD/MM/AAAA`); ya no existe el rechazo por «2 horas». |
| `/api/movil/reservas-cbu/retener/` | POST | **[TURNOS-M05, M06c]** Paciente, flag ON. `{cotizacion, acepta_condiciones: true, condiciones_version}`; ignora montos/estados/ids del cliente. 201 retención (con `transferencia`); repetir la misma cotización → 200 misma retención (aunque el plazo haya cambiado después). 409 `recotizar` si cambió precio/destino/condiciones o venció. **[M06c]** Revalida la anticipación en días hábiles DENTRO de la transacción, con configuración y reloj leídos después de los cerrojos (cubre medianoche y plazo ampliado) → 400 `anticipacion_minima`. Comprobante, corrección y confirmación de una retención existente NO vuelven a aplicarla. |
| `/api/movil/reservas-cbu/{id}/comprobante/` | POST | **[TURNOS-M05]** Paciente dueño, multipart `archivo` JPG/PNG (≤ 8 MB). Pendiente dentro de las 2 h (inclusive) o `CORRECCION` sin plazo → `EN_REVISION` (201; mismo archivo repetido → 200). 400 `comprobante_invalido`, 409 `vencida`/`en_revision`/`no_admite`. Funciona con el flag OFF. |
| `/api/movil/reservas-cbu/{id}/comprobante/?version=n` | GET | **[TURNOS-M05]** Verificador (médico dueño o secretaría asignada de la sede). Imagen reencodeada, `no-store`, `nosniff`, CSP `default-src 'none'`; registra la descarga. |
| `/api/movil/reservas-cbu/verificacion/?estado=` | GET | **[TURNOS-M05]** Verificador. Reservas de sus médicos: `{id, estado, medico_id, paciente, fecha_hora_inicio, importe, sede, comprobantes, ultima_version, motivo, turno_id, creado_en, actualizado_en}`; sin CBU ni imagen. Otros roles 403; sin vínculo/sede → lista vacía. |
| `/api/movil/reservas-cbu/{id}/corregir/` · `/descartar/` | POST | **[TURNOS-M05]** Verificador. `{motivo}` obligatorio (5–500). Corregir: solo `EN_REVISION` → `CORRECCION` (retiene). Descartar: libera, solo `EN_REVISION`/`CORRECCION` con comprobante (nunca `PENDIENTE_COMPROBANTE`, vigente o vencida, ni confirmadas → 409 `estado_invalido`). La bandeja `verificacion/` solo lista/filtra `EN_REVISION` y `CORRECCION` (otro `estado` → 400). Ajenas → 404; vínculo perdido al escribir → 403. |
| `/api/movil/reservas-cbu/{id}/confirmar/` | POST | **[TURNOS-M05]** Verificador. `{referencia}` bancaria (4–40, letras/números/guion; única por cuenta destino). Solo `EN_REVISION` con comprobante → Turno `CONFIRMADO`/`PARTICULAR`/`SISTEMA` + `PagoReservaTurno` `CONSULTA`/`PAGADO`/`TRANSFERENCIA` (200 `aplicada`; repetir igual → `aplicada: false`). Conflicto de agenda → 409 `conflicto_agenda`, sigue en revisión. **[M05c]** Unicidad por `(CBU, clave canónica [A-Z0-9])`: `COMP-777` y `comp 777` son la misma referencia (409 `referencia_usada`, también entre profesionales/titulares de la misma cuenta); se guarda la presentación con guiones. Solo separadores o clave < 4 → 400 `referencia_invalida`. Reintento con la misma clave → `aplicada: false`; otra referencia sobre confirmada → 409 `estado_invalido`. Conflictos (`conflicto_agenda`, `conflicto_especialidad`, `horario_pasado`) → 409 mínimo `{id, estado, code, detail}` sin datos del paciente ni bancarios. Requiere `movil 0007`/`0008` aplicadas. |
| `/api/movil/me/` y `/api/movil/login/` (`user`) | GET/POST | **[TURNOS-M06]** Clave aditiva `puede_verificar_transferencias` (bool, independiente del flag): `true` para médico con ficha vinculada o secretaría institucional activa (no `secretaria_lab`) con asignación activa a un médico de sede compatible (sede del consultorio en sus `sedes`, o sin sedes). Solo decide si la app muestra la bandeja; `verificacion/` y las acciones revalidan titularidad, asignación y sede en cada petición. No modifica `puede_turnos`. |
| `/api/movil/reservas-cbu/` | GET | **[TURNOS-M06]** Clave aditiva `turno_vigente_id` por reserva: en `CONFIRMADA`, turno vigente siguiendo `HistorialReprogramacionTurno` desde `turno_id` (que sigue siendo el turno ORIGINAL del recibo); solo eslabones del mismo paciente y profesional, sin ciclos (tope 20 saltos); `null` si el último turno está cancelado o la reserva no está confirmada. |
| `/api/movil/reservas-cbu/verificacion/` y respuestas de `corregir`/`descartar`/`confirmar` | GET/POST | **[TURNOS-M06]** Clave aditiva `medico_nombre` (nombre y apellido del médico de la reserva) para secretarías con varios médicos. Sin CBU ni titular. Sin migraciones. |
| `/api/movil/reservas-cbu/{id}/confirmar/` · `/corregir/` · `/descartar/` | POST | **[TURNOS-M06b]** Campo `version_comprobante` (entero 1–32767) = `ultima_version` de la fila que el verificador revisó. Se verifica **bajo el cerrojo de la retención** (el mismo de la carga de comprobantes) y antes de cualquier efecto, incluida la repetición idempotente: si no es la última versión cargada → **409 `version_obsoleta`** sin turno, pago, cambio de estado ni historial. **Omitido equivale EXCLUSIVAMENTE a 1** (compatibilidad); con v2+ cargada, omitir → 409. Inválido (no entero ASCII, bool, fuera de rango) → 400 `datos_invalidos`. La versión queda en `AccionRetencion.comprobante_version` y en `metadata.version` de la auditoría (sin PHI ni datos bancarios). La app móvil siempre la envía. Sin migraciones. |
| `/api/movil/reservas-cbu/{id}/comprobante/?version=n` | GET | **[TURNOS-M06b]** Negociación DRF previa al GET: el cliente debe aceptar JSON. La app envía `Accept: application/json, image/png, image/jpeg` (con solo `image/png, image/jpeg` DRF responde 406). Éxito: bytes de imagen; rechazos (403/404/400) en JSON seguro. La app valida la firma PNG/JPEG de los bytes. |
| Push (Expo) de avisos de pago — no es un endpoint | — | **[TURNOS-M07b]** `data` exacto de TODO aviso de pago: `{"institucion": "<MOBILE_INSTITUTION_CODE>", "tipo": "<tipo>", "reserva_id": <id de retención (mismo id de /api/movil/reservas-cbu/)>}`. Tipos paciente: `reserva_cbu_confirmada`, `reserva_cbu_correccion`, `reserva_cbu_descartada` (abrir el detalle de su reserva). Tipos verificador: `reserva_cbu_nuevo_comprobante` (al cargar) y `reserva_cbu_revision_pendiente` (insistencia cada 4 h, 08–20 hora argentina) → abrir la bandeja `verificacion/`; la app debe releer el estado ahí (el push puede llegar con la reserva ya resuelta). La app descarta pushes cuya `institucion` no coincide con la sesión. Título/cuerpo sin paciente, CBU, monto ni motivo; nunca se incluyen otros campos. Insistencia: título `SYNESIS · comprobante pendiente`, cuerpo `Hay un comprobante de transferencia esperando revisión en la app.`. Requiere `movil 0010`. |

**Alias:** mismas acciones bajo `/api/laboratorio/solicitudes/{id}/...` (mismo `SolicitudExamenViewSet` registrado dos veces en `api/urls.py`).

**CRUD estándar lab:** `PATCH` / `PUT` sobre `/api/lab/solicitudes/{id}/` usan `SolicitudExamenSerializer` con campo **`estado` en solo lectura** — no se debe usar para cambiar el estado de la orden; los cambios van por `POST` `tomar-muestra`, `cargar-resultados`, `validar` / `finalizar` y por coordinación de tubos. **[HISTÓRICO]** `cancelar` y `marcar-entregado` de **orden** ya no existen (404). Cancelar **muestra**, **estudio micro** o **antibiograma** son otras entidades.

### Solicitudes genéricas EMR (`/api/solicitudes/`) — LIMS externo

**[DOC-01 — jun 2026]** Distinto de LIMS nativo (`/api/lab/solicitudes/`). Permiso: **`SolicitudPermission`** (PERM-01).

| Ruta | Método | Regla |
|------|--------|-------|
| `/api/solicitudes/{id}/enviar_lims/` | POST | Envío explícito a LIMS HTTP externo (`integracion_lims.lims_service`). **Solo admin/superuser.** Body opcional: `paneles`, `tipos_examen`. Auditado sin PHI en metadata. **No** se dispara desde `save()` ni `LIMS_AUTO_SEND`. |
| `/api/solicitudes/{id}/sincronizar_lims/` | POST | Sincronización explícita vía `_enviar_a_lims()`. **Solo admin/superuser.** Auditado sin PHI. |

Roles médico, secretaría, paciente, laboratorio, enfermería → **403**. Frontend puede no reflejar restricción (fase **FE-PERM-01**).

---

---

### Entrega de informes de laboratorio general

| Operación | Contrato |
|---|---|
| `POST /api/lab/solicitudes/{id}/enviar-informe/` | Canales `email`, `whatsapp`, `email_medico` y `whatsapp_medico`. Requiere al menos uno y permiso sobre la orden. El campo opcional `estado_esperado` admite `INFORMADO_PARCIAL` o `FINALIZADO`. Si la orden autorizada cambió de estado se responde 409 antes de enviar. |
| `GET /api/lab/solicitudes/{id}/informe-pdf/` | La descarga autenticada para adjuntar en el chat admite `estado_esperado` como parámetro de consulta. Si difiere del estado de la orden autorizada se responde 409. |
| `GET /api/lab/solicitudes/informe-entrega/{token}/` | Solo para órdenes en `FINALIZADO`. Se conserva la variante histórica por parámetro `t`. El enlace se reutiliza sin vencimiento por tiempo. |

En parciales, `envio.informe_enlace_descarga` es nulo, el correo adjunta el PDF y `envio.whatsapp_enlaces` permite abrir chats sin URL del informe. No se genera ni se modifica el token de la orden. Preparar el chat deja `envio.whatsapp_enviado` y `envio.whatsapp_pdf_adjunto` en falso.

En detalle, `tipo_ultimo_informe_enviado` es `PARCIAL`, `DEFINITIVO` o nulo si no hay evidencia de tipo para `fecha_informe_enviado`. El evento de envío incluye el tipo y la fecha. La preparación manual por sí sola no modifica esa fecha.

## Serializers usados

Inferidos por ViewSet en cada app; listados detallados en serializers de `pacientes`, `turnos`, `historias_clinicas`, `laboratorio`, `api/serializers.py` (Atencion enriquecido).

---

## Filtros

- `DjangoFilterBackend`, `SearchFilter`, `OrderingFilter` según ViewSet.
- Query params específicos: `numero`, `fecha` (lab), `start`/`end` (turnos), `historia_clinica_id`, `paciente_id`, etc.

---

## Payload / respuesta

- Crear orden lab: cuerpo con `paciente_id`, `examenes_ids`, `paneles_ids`, etc. → respuesta `SolicitudExamenSerializer` (resultados anidados incluyen **`muestra_id`**, **`muestra_estado`**, **`tipo_muestra_nombre`** — Fase B2).
- **`POST …/solicitudes/{id}/cargar-resultados/`** — cada ítem puede incluir opcionalmente **`muestra_id`** (misma orden; muestra en RECIBIDA/CONSERVADA/EN_PROCESO). Sin `muestra_id` = legacy **si** `requiere_muestra=False`. Con `requiere_muestra=True` → 400 sin muestra. **B2-B-A:** si se envía `muestra_id` (o queda muestra asociada), debe cumplir `tipo_muestra_requerida` aunque `requiere_muestra=False`. Catálogo `TipoExamen` vía API es read-only (`requiere_muestra` solo lectura en serializer).
- **B2-C (frontend):** `CargaResultadosLims` envía `resultados[]` con `muestra_id` numérico solo cuando el operador selecciona muestra; lista muestras vía `GET /lab/muestras-transaccionales/?solicitud=<id>`.
- Actualizar orden lab (`PATCH`/`PUT`): campos editables según serializer; **`estado` ignorado/no escribible** desde API estándar.
- Acciones `tomar-muestra`, `validar` / `finalizar`: cuerpo típico `{}` (JSON vacío aceptable; `validar` puede exigir `confirmar_criticos` si hay alertas). **[HISTÓRICO]** no hay `cancelar` ni `marcar-entregado` de orden.
- Crear atención: `{ "turno": <id>, "observaciones_generales": "..." }` → `AtencionSerializer`.

---

## Endpoints críticos

- Auth: `/api/auth/login/`, `/api/usuarios/token/`
- Turnos/atenciones: `/api/turnos/`, `/api/atenciones/`
- Laboratorio: `/api/lab/solicitudes/` + acciones
- Auditoría: `/api/auditoria/events/`

---

## Endpoints usados por frontend

**No hay frontend en repo.** Scripts en `backup_documentacion/` usan login y turnos — ver `DOC_FRONTEND.md`.

---

## Endpoints no usados aparentemente

- Duplicados `laboratorio/*` vs `lab/*` (misma lógica).
- `dashboard` si no hay cliente.
- Webhooks `integracion_lims` (no montados).

---

## Riesgos de compatibilidad pública

- Múltiples alias de URL para el mismo ViewSet (`/api/lab/...` y `/api/laboratorio/...`): **misma** protección; duplicación sigue siendo deuda operativa (superficie doble).
- Respuesta login con `rol` mayúscula vs API resto con minúsculas.
- Tras hardening LIMS, **no** hay acceso anónimo a catálogos ni solicitudes LIMS; clientes que dependían de llamadas sin autenticación deben usar sesión/JWT.

---

## Inconsistencias entre frontend y backend

**No verificable** sin código SPA. A nivel API: duplicación de rutas y formatos de rol.

---

## Riesgos o inconsistencias

- `SignosVitalesViewSet` en código sin registro en `api/urls.py`.
- `api/views.py` masivo con ViewSets posiblemente legacy vs imports en router.

---

## Pendiente de confirmar

- Lista exacta de acciones en `SolicitudViewSet` y `DashboardViewSet`.
- Permisos finos en `list_users` / `list_groups`.

---

## LIMS Fase B0/B1 (catálogos y muestra transaccional)

Prefijos **`/api/lab/...`** y alias **`/api/laboratorio/...`** (mismos ViewSets).

| Ruta | Métodos | Rol típico |
|------|---------|------------|
| `/api/lab/areas/` | GET, POST | Lectura: lab/médico/secretaría/enfermería/admin. Escritura: **solo admin**. |
| `/api/lab/areas/{id}/` | GET, PATCH | Igual. |
| `/api/lab/secciones/` | GET, POST | Igual. |
| `/api/lab/secciones/{id}/` | GET, PATCH | Igual. |
| `/api/lab/contenedores/` | GET, POST | Igual. |
| `/api/lab/contenedores/{id}/` | GET, PATCH | Igual. |
| `/api/lab/muestras-transaccionales/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (médico: solo órdenes propias). |
| `/api/lab/muestras-transaccionales/{id}/` | GET, PATCH | PATCH solo campos administrativos (`tipo_contenedor`, `ubicacion_actual`, `observaciones`); **`estado` no se modifica por PATCH**. |
| `.../{id}/tomar/` | POST | admin/lab |
| `.../{id}/recibir/` | POST | admin/lab |
| `.../{id}/rechazar/` | POST | admin/lab (`motivo_rechazo` obligatorio) |
| `.../{id}/conservar/` | POST | admin/lab |
| `.../{id}/descartar/` | POST | admin/lab |
| `.../{id}/cambiar-ubicacion/` | POST | admin/lab (`ubicacion` obligatoria; estados `RECIBIDA`/`CONSERVADA`) |
| `.../{id}/cancelar/` | POST | admin/lab |
| `.../{id}/cambiar-paciente/` | POST | `ROLES_LIMS_WRITE`. `paciente_id`, `motivo`. Mueve orden + tubos + micro al paciente correcto; 409 con `bloqueos` si hay algo validado/informado o choque O6. Reimprimir etiquetas. |
| `.../{id}/eventos/` | GET | admin/lab/médico (médico: solo muestras de órdenes propias) |
| `.../{id}/etiqueta/` | GET | PDF Code128 (tubo); admin/lab (+ médico vía permiso de acción; object: operadores) |
| `.../{id}/etiqueta-zpl/` | GET | Vista previa JSON+ZPL 40×23 mm (PHI); **solo** admin/lab/bioquímico/superuser |
| `.../{id}/imprimir-etiqueta/` | POST | Prepara ZPL (snapshot lugar/fecha, sin TOMADA ni EN_PROCESO); el navegador lo envía al agente USB local |
| `.../{id}/imprimir-etiqueta/confirmar/` | POST | Auditoría de impresión local OK (`transport=local_agent`); mismo permiso |

**Etiqueta ZPL 40×23 (3nStar LDT114):** ver `docs/labels-lims-3nstar-ldt114.md`. Identidad = `codigo_barra`; lugar = `lugar_extraccion` (snapshot en `tomar`, no `ubicacion_actual`); fecha = `fecha_toma`. `tomar` acepta `lugar_extraccion` opcional (compat `{}`).

**DELETE** en catálogos y muestras: no soportado / 405 u objeto no expuesto a borrado (desactivar catálogos con `activo=false`).

Contrato de creación de muestra (JSON): `solicitud_id`, `tipo_muestra_id`, `tipo_contenedor_id` (opcional), `codigo_barra` (opcional; auto `MUE-YYYY-NNNNNN` si omitido), `observaciones` (opcional). El paciente se deriva de la solicitud (no se acepta paciente inconsistente).

**B1 [IMPLEMENTADO]:** trazabilidad física vía `Muestra` + `EventoMuestra`; `tomar-muestra` de orden (Fase A) coexiste sin crear tubos automáticamente.

---

## LIMS Fase B3.1 (microbiología base)

Prefijo **`/api/lab/microbiologia/...`** y alias **`/api/laboratorio/microbiologia/...`** (mismas clases ViewSet).

### Query param opcional `?estudio_id=` (jun 2026 — IMPLEMENTADO)

Filtro **opcional** en listados GET. Sin el parámetro se conserva el comportamiento previo (todos los registros visibles al rol). Aplica **después** del `get_queryset()` restringido por permisos.

| Recurso | Lookup interno |
|---------|----------------|
| `estudios/` | `pk` |
| `siembras/`, `lecturas/`, `aislados/`, `informes/` | `estudio_id` |
| `identificaciones/`, `antibiogramas/` | `aislado__estudio_id` |
| `resultados-antibiotico/` | `antibiograma__aislado__estudio_id` |

**No aplica** a catálogos sin relación con estudio: `medios/`, `microorganismos/`, `antibioticos/`.

Validación: el parámetro debe ser un **entero positivo**; valores no enteros, vacíos, cero o negativos devuelven **HTTP 400**. ID inexistente o no visible → lista vacía (200), sin revelar existencia de otros estudios.

Implementación: `_apply_estudio_id_query_filter()` en `laboratorio/views_microbiologia.py`. Frontend: `limsMicroApi.ts` + `MicrobiologiaEstudioDetalle.tsx`.

| Ruta | Métodos | Rol típico |
|------|---------|------------|
| `/api/lab/microbiologia/medios/` | GET, POST | Lectura: lab/médico/secretaría/enfermería/admin. Escritura: **solo admin**. |
| `/api/lab/microbiologia/medios/{id}/` | GET, PATCH | Igual. |
| `/api/lab/microbiologia/estudios/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (médico: solo estudios cuya solicitud tiene `medico_interno.user`=usuario actual). **Query opcional `?estudio_id=`** (filtra por `pk`). |
| `/api/lab/microbiologia/estudios/{id}/` | GET, PATCH | PATCH solo `tipo_estudio` y `observaciones`; **`estado` no se modifica por PATCH**. |
| `/api/lab/microbiologia/estudios/{id}/iniciar/` | POST | admin/lab. Transición `PENDIENTE→RECIBIDO` (idempotente). |
| `/api/lab/microbiologia/estudios/{id}/cancelar/` | POST | admin/lab. Requiere `motivo` no vacío. Transición a `CANCELADO`. |
| `/api/lab/microbiologia/estudios/{id}/etiqueta-zpl/` | GET | Vista previa JSON+ZPL 40×23 (mismo perfil que lab clínico); **no** muta `etiquetas_impresas_at`. Solo `ROLES_LIMS_WRITE`. |
| `/api/lab/microbiologia/estudios/{id}/imprimir-etiqueta/` | POST | Prepara ZPL. Primera vez: asigna `codigo_barra` + `etiquetas_impresas_at` (≠ CANCELADO, también post-recepción). **Reimpresión** si ya hay etiqueta/código. El navegador lo envía al agente USB local. |
| `/api/lab/microbiologia/estudios/{id}/imprimir-etiqueta/confirmar/` | POST | Auditoría `micro_etiqueta_print` (`transport=local_agent`). |
| `/api/lab/microbiologia/estudios/{id}/imprimir-etiquetas/` | POST | **Legacy** PDF Code128; preferir flujo ZPL. |
| `/api/lab/microbiologia/siembras/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (filtrado por sus solicitudes). **Query opcional `?estudio_id=`** [IMPLEMENTADO jun 2026]. |
| `/api/lab/microbiologia/siembras/{id}/` | GET, PATCH | PATCH: `condicion_incubacion`, `temperatura_c`, `atmosfera`, `observaciones`. |
| `/api/lab/microbiologia/lecturas/` | GET, POST | Crear: admin/lab. Si `es_preliminar=True` y el estudio está `SEMBRADO`, lo pasa a `LECTURA_PRELIMINAR`. **Query opcional `?estudio_id=`**. |
| `/api/lab/microbiologia/lecturas/{id}/` | GET, PATCH | PATCH: `horas_incubacion`, `crecimiento`, `descripcion_colonias`, `tincion_gram`, `observaciones`, `es_preliminar`. |

**DELETE** no soportado (405).

Contrato `crear estudio` (JSON): `solicitud_id`, `muestra_id`, `tipo_estudio` (opcional, default `CULTIVO_RUTINA`), `observaciones`.
Contrato `crear siembra` (JSON): `estudio_id`, `medio_id`, `fecha_siembra` opcional, `condicion_incubacion`, `temperatura_c`, `atmosfera`, `observaciones`.
Contrato `crear lectura` (JSON): `siembra_id`, `fecha_lectura` opcional, `horas_incubacion`, `crecimiento` (choices), `descripcion_colonias`, `tincion_gram`, `observaciones`, `es_preliminar`.

**Fuera de alcance B3.1:** microorganismos, aislados, identificación, antibiograma, informes preliminares/finales, PDF, cierre/validación final microbiológico.

---

## LIMS Fase B3.2 (microorganismos / aislados / identificación)

Prefijo **`/api/lab/microbiologia/...`** y alias **`/api/laboratorio/microbiologia/...`** (mismas clases ViewSet).

| Ruta | Métodos | Rol típico |
|------|---------|------------|
| `/api/lab/microbiologia/microorganismos/` | GET, POST | Lectura: lab/médico/secretaría/enfermería/admin. Escritura: **solo admin**. |
| `/api/lab/microbiologia/microorganismos/{id}/` | GET, PATCH | Igual. Sin DELETE (desactivar con `activo=false`). |
| `/api/lab/microbiologia/aislados/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (médico solo sus solicitudes). **Query opcional `?estudio_id=`**. |
| `/api/lab/microbiologia/aislados/{id}/` | GET, PATCH | PATCH solo `descripcion`, `cantidad`, `significancia`, `requiere_antibiograma`, `observaciones`; **`estado` y `microorganismo` no se editan**. |
| `/api/lab/microbiologia/aislados/{id}/descartar/` | POST | admin/lab. Requiere `motivo` no vacío. Aislado → `DESCARTADO`. |
| `/api/lab/microbiologia/identificaciones/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (filtrado). **Query opcional `?estudio_id=`** (lookup `aislado__estudio_id`). |
| `/api/lab/microbiologia/identificaciones/{id}/` | GET | **Append-only**: PATCH/DELETE no soportados (405). |

**DELETE** no soportado en ningún endpoint B3.2 (405).

Contrato `crear aislado` (JSON): `estudio_id`, `lectura_id`, `microorganismo_id` (opcional), `descripcion`, `cantidad`, `significancia` (choices), `requiere_antibiograma` (bool), `observaciones`.
Contrato `crear identificación` (JSON): `aislado_id`, `microorganismo_id`, `metodo`, `resultado`, `confianza` (0-100 opcional), `fecha` (opcional), `observaciones`.
Contrato `descartar aislado` (JSON): `motivo` (obligatorio).

**Fuera de alcance B3.2:** antibiograma, `Antibiotico`, `ResultadoAntibiotico`, `InformeMicrobiologia`, informes preliminares/finales, PDF, frontend dedicado, cierre/validación profesional, integración LIMS externa.

## LIMS Fase B3.3 (antibiograma)

Prefijo **`/api/lab/microbiologia/...`** y alias **`/api/laboratorio/microbiologia/...`** (mismas clases ViewSet).

| Ruta | Métodos | Rol típico |
|------|---------|------------|
| `/api/lab/microbiologia/antibioticos/` | GET, POST | Lectura: lab/médico/secretaría/enfermería/admin. Escritura: **solo admin**. |
| `/api/lab/microbiologia/antibioticos/{id}/` | GET, PATCH | Igual. Sin DELETE (desactivar con `activo=false`). |
| `/api/lab/microbiologia/antibiogramas/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (médico solo sus solicitudes). **Query opcional `?estudio_id=`**. |
| `/api/lab/microbiologia/antibiogramas/{id}/` | GET, PATCH | PATCH solo `metodo`, `observaciones`; bloqueado si `COMPLETO` o `CANCELADO`. **`estado`, fechas y motivo se mueven solo por servicio**. |
| `/api/lab/microbiologia/antibiogramas/{id}/completar/` | POST | admin/lab. Requiere ≥1 `ResultadoAntibiotico`. Antibiograma → `COMPLETO`, setea `fecha_resultado`. |
| `/api/lab/microbiologia/antibiogramas/{id}/cancelar/` | POST | admin/lab. Requiere `motivo` no vacío. Antibiograma → `CANCELADO`. |
| `/api/lab/microbiologia/resultados-antibiotico/` | GET, POST | Crear: admin/lab. Bloqueado si antibiograma `COMPLETO`/`CANCELADO` o antibiótico inactivo; antibiótico no se duplica por antibiograma. **Query opcional `?estudio_id=`**. |
| `/api/lab/microbiologia/resultados-antibiotico/{id}/` | GET, PATCH | PATCH solo `halo_mm`, `mic`, `interpretacion`, `observaciones` (no `antibiograma`/`antibiotico`); bloqueado si antibiograma `COMPLETO`/`CANCELADO`. |

**DELETE** no soportado en ningún endpoint B3.3 (405).

Contrato `crear antibiograma` (JSON): `aislado_id`, `metodo`, `fecha_inicio` (opcional), `observaciones`.
Contrato `crear resultado` (JSON): `antibiograma_id`, `antibiotico_id`, `interpretacion` ∈ {`S`,`I`,`R`,`SDD`,`NO_APLICA`}, `halo_mm` (opcional), `mic`, `observaciones`.
Contrato `cancelar antibiograma` (JSON): `motivo` (obligatorio).
Contrato `completar antibiograma` (JSON): `{}` (sin payload obligatorio); requiere resultados existentes.

**Transiciones cableadas (B3.3):**
- `Antibiograma`: `PENDIENTE → EN_PROCESO` automático al cargar el primer `ResultadoAntibiotico` válido. `COMPLETO`/`CANCELADO` solo por acción explícita.
- `EstudioMicrobiologia`: `IDENTIFICACION | LECTURA_PRELIMINAR | SEMBRADO → ANTIBIOGRAMA` al crear antibiograma o primer resultado (idempotente).

**Fuera de alcance B3.3:** validación profesional final vía informe (pasa a B3.4), cierre `INFORMADO` (B3.4), PDF, frontend dedicado, integración LIMS externa, QC/equipamiento.

## LIMS Fase B3.4 (informes microbiológicos)

Prefijo **`/api/lab/microbiologia/...`** y alias **`/api/laboratorio/microbiologia/...`**.

| Ruta | Métodos | Rol típico |
|------|---------|------------|
| `/api/lab/microbiologia/informes/` | GET, POST | Crear: admin/lab. Listar/ver: admin/lab/médico (médico solo sus solicitudes). **Query opcional `?estudio_id=`**. |
| `/api/lab/microbiologia/informes/{id}/` | GET, PATCH | PATCH solo en `BORRADOR` (`texto`, `observaciones`, `version`). |
| `/api/lab/microbiologia/informes/{id}/emitir/` | POST | admin/lab. Body opcional `texto`; si falta, usa el del borrador. Texto emitido no vacío. |
| `/api/lab/microbiologia/informes/{id}/validar/` | POST | **`ROLES_LIMS_VALIDAR`:** admin / bioquimico + bypass superuser. **No** “solo admin”. Entidad **`InformeMicrobiologia`** (distinta de `SolicitudExamen`). Solo informe `FINAL` en `EMITIDO` y estudio `LISTO_PARA_VALIDAR`. |
| `/api/lab/microbiologia/informes/{id}/anular/` | POST | admin/lab. `motivo` obligatorio. Solo `BORRADOR` o `EMITIDO` (no `VALIDADO`). |
| `/api/lab/microbiologia/estudios/{id}/marcar-informado/` | POST | admin/lab. Requiere estudio `VALIDADO` e informe final `VALIDADO`. |

**DELETE** no soportado en informes (405).

**[HALLAZGO — revisión humana, sin cambio de código]** `LimsMicrobiologiaInformePermission`: `create` / PATCH / `emitir` / `anular` / `validar` exigen `ROLES_LIMS_VALIDAR` (`admin`/`bioquimico`), no el rol `laboratorio`. Las filas “Crear/emitir/anular: admin/lab” son la matriz B3.4 histórica. Solo se alineó aquí **`validar`**.

**Transiciones estudio (B3.4):** `… → LISTO_PARA_VALIDAR` al emitir informe final; `LISTO_PARA_VALIDAR → VALIDADO` al validar informe final; `VALIDADO → INFORMADO` con `marcar-informado`.

**Fuera de alcance B3.4:** PDF, frontend, firma digital avanzada, rectificación/addendum avanzado, QC/equipamiento, integración externa.

### TURNOS-M09b — compensaciones (API móvil) [IMPLEMENTADO, sin pantallas]

Base `/api/movil/compensaciones/`, sesión móvil, respuestas `no-store`.

| Método y ruta | Quién | Uso |
|---|---|---|
| `GET /` | paciente titular | abiertas (todas) y últimas 50 resueltas |
| `GET <id>/horarios/?fecha=AAAA-MM-DD` | paciente titular | horarios libres del mismo profesional |
| `POST <id>/reubicar/` `{horario_id, inicio}` | paciente titular | turno nuevo confirmado |
| `POST <id>/devolucion/` | paciente titular | pide la devolución |
| `GET verificacion/` | médico / secretaría asignada | abiertas que puede atender |
| `POST <id>/confirmar-devolucion/` `{referencia}` | médico / secretaría asignada | asienta la devolución |

Errores: 404 ajena o inexistente, 409 `estado_invalido` / `horario_no_disponible` / `referencia_usada`. Avisos push: `reserva_cbu_turno_cancelado`, `reserva_cbu_devolucion_pedida`, `reserva_cbu_devolucion_confirmada` (la app todavía no los enruta).

### TURNOS-M09c — panel económico (API móvil) [IMPLEMENTADO, sin pantallas]

Base `/api/movil/finanzas/`, médico o secretaría asignada, respuestas `no-store`.

| Método y ruta | Uso |
|---|---|
| `GET medicos/` | profesionales que puede operar y con qué permisos |
| `GET <medico_id>/resumen/?tipo=DIA\|MES&fecha=AAAA-MM-DD` | resumen, versión y cierre; totales solo con permiso |
| `GET <medico_id>/cierres/` | períodos cerrados |
| `POST <medico_id>/cierres/` `{tipo, fecha, version}` | cerrar (201; reintento 200) |

Errores: 404 sin acceso, 403 `sin_permiso` / `sede_no_asignada`, 409 `ya_cerrado` / `resumen_desactualizado`, 400 `periodo_futuro` / `periodo_abierto`.

### TURNOS-M09d — caja presencial [IMPLEMENTADO, sin pantallas, apagada]

Mismas rutas en `/api/movil/caja/` (app) y `/api/caja-presencial/` (web). Médico del turno o secretaría asignada.

| Método y ruta | Uso |
|---|---|
| `GET turnos/<id>/` | cuenta, cobros, saldo y garantía |
| `POST turnos/<id>/valor/` `{importe}` | fijar el valor particular (una vez) |
| `POST turnos/<id>/cobros/` `{importe, clave}` | seña, saldo o total |
| `POST turnos/<id>/garantia/` `{clave}` | cobrar la garantía |
| `POST turnos/<id>/garantia/devolver/` | registrar la devolución entregada |
| `GET\|PUT garantia-config/` | garantía propia del médico |

Errores: 403 `sin_permiso` / `caja_apagada`, 400 datos inválidos, 409 el resto.
