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
| `diagnosticos-cie10` | `api.views.DiagnosticoCIE10ViewSet` | — | — |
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
