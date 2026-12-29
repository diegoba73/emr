# DOC_FLUJOS_LIMS — Flujos laboratoriales

**Fecha de generación:** 30 de abril de 2026  
**Actualización (hardening mínimo LIMS, resultados pendientes):** 2 de mayo de 2026  
**Actualización (Fase A — máquina de estados `SolicitudExamen`):** 3 de mayo de 2026  
**Actualización (Fase B2 — `ResultadoExamen.muestra`):** 5 de mayo de 2026  
**Actualización (Fase B2.1 — TOCTOU `validar` + transición auto `RECIBIDA→EN_PROCESO`):** 13 de mayo de 2026  
**Actualización (Fase B3.1 — Microbiología base: estudio, siembra, lectura):** 13 de mayo de 2026  
**Actualización (Fase B3.2 — Microorganismos, aislados, identificación):** 13 de mayo de 2026  
**Actualización (Fase B3.3 — Antibiograma microbiológico):** 13 de mayo de 2026  
**Actualización (Fase B3.4 — Informes microbiológicos):** 14 de mayo de 2026  
**Actualización (E2E-1-A — cierre micro FINAL/VALIDADO/INFORMADO):** 6 de junio de 2026  
**Actualización (E2E-1 — validación flujo crítico API):** 4 de junio de 2026  
**Actualización (Frontend UI-2 — consola microbiología):** 17 de mayo de 2026  
**Actualización (B3-frontend-validación-A [VALIDADO] + UX parcial):** junio de 2026 — Alta estudio micro: picker solicitud/muestra LIMS (`RECIBIDA`/`CONSERVADA`/`EN_PROCESO`). Detalle micro: listados globales + filtro cliente [GAP filtros API].  
**Actualización (DOC-01 — política LIMS externo solicitudes genéricas):** 24 de junio de 2026  
**Actualización (interfaz analizadores CM260 / Sysmex XP-300):** 9 de septiembre de 2026  
**Actualización (alineación FSM/permisos orden LIMS vs código):** 12 de septiembre de 2026  
**Actualización (remediación pedido multi-material / anti-dup / atómico):** 11 de octubre de 2026

> **[VIGENTE — sep 2026]** máquina de `SolicitudExamen`: `PENDIENTE` → `EN_PROCESO` → (`INFORMADO_PARCIAL` opcional) → `LISTO_PARA_VALIDAR` → `FINALIZADO`. Reapertura: `LISTO_PARA_VALIDAR` → `EN_PROCESO` al vaciar un resultado completo. Fuente: `laboratorio/solicitud_estado.py`. IQC: `docs_synesis/reglas/control-calidad.md`.
>
> **[HISTÓRICO / Fase A]** las tablas que citan `TOMA_MUESTRA`, `VALIDADO`, `ENTREGADO` o `CANCELADO` **en la orden**, y las actions `cancelar` / `marcar-entregado` de orden, no describen el comportamiento actual. Esos nombres pueden seguir vigentes en **otras** entidades (muestra, estudio/informe micro, estudios complementarios).

**Alcance:** Flujo LIMS **nativo** (`laboratorio` app) y vínculos con `solicitudes` / `integracion_lims`.

**Fuentes revisadas:** `laboratorio/models.py`, `laboratorio/models_catalog.py`, `laboratorio/serializers.py`, `laboratorio/views.py`, `laboratorio/solicitud_estado.py`, `laboratorio/resultado_muestra_validacion.py`, `solicitudes/models.py`, `integracion_lims/lims_service.py`.

---

## Pedido multi-material (O6) — confirmación médica atómica [VIGENTE — oct 2026]

1. **Único camino médico/secretaría:** `POST /api/lab/pedidos-completos/` (transacción atómica: N clínicas + M micros). Header opcional `Idempotency-Key`.
2. **Anti-duplicado clínica:** paciente + material(es) + `fecha_programada_toma` (activa ∉ `{FINALIZADO, CANCELADO}`). Legacy / unificado `material_pedido` vacío: se **infieren** materiales desde exámenes/paneles **sin mutar** la fila (salvo al unificar vía agregar, que vacía el campo).
3. **Anti-duplicado micro:** paciente + `material_pedido` + fecha (estudios ∉ `{CANCELADO, VALIDADO, INFORMADO}`). Clínica y micro del mismo material **pueden coexistir**.
4. **Paneles multi-material:** se reparte por material; cada orden vincula el panel pero solo crea componentes de ese material (sin expansión total). **Excepción ambulatorio:** ver § Ambulatorio unificado.
5. **Médico/secretaría:** no `POST /lab/solicitudes/`, no `agregar-examenes`, no micro create/batch. Lab/bio/admin: create granular con anti-dup; **agregar/quitar** en cualquier estado no terminal (`PENDIENTE`…`LISTO_PARA_VALIDAR`).
6. **Calculados multi-material (p. ej. clearance):** en la orden de orina/clearance se incluyen insumos de suero necesarios (`CREATI`) para cargar a mano, calcular e **informar** juntos.
7. **Activación:** desplegar BE + FE juntos; no hay flush secuencial médico como fallback.
8. **Estados generales UI:** Pendiente | En proceso (`EN_PROCESO`+`LISTO_PARA_VALIDAR`) | Informe parcial | Finalizado. Micro: FINAL prevalece sobre preliminar. **Listados (Órdenes LIMS / Solicitudes):** chip, filtro y contadores de micro usan `estadoLabEquivalenteMicro` (`limsPendientesUnificados.ts`): `RECIBIDO`…`ANTIBIOGRAMA` = En proceso, o Informe parcial si hay preliminar emitido sin final; `LISTO_PARA_VALIDAR` se muestra como tal y el filtro «En proceso» también lo incluye, pero «Listo para validar» no trae los que siguen en proceso.

### Ambulatorio unificado (SANGRE + ORINA + MATERIA_FECAL) [VIGENTE]

- **Orígenes:** `AMBULATORIO_CEHTA`, `AMBULATORIO_ICPL`, `EXTERNO_CEHTA`, `EXTERNO_ICPL` (legacy `EMR` / `EXTERNO_PAPEL`).
- **Creación:** cualquier combinación ≥2 de `{SANGRE, ORINA, MATERIA_FECAL}` → **una** `SolicitudExamen` con `material_pedido=""`. Otros materiales (LCR, etc.) siguen en órdenes aparte. Guardia / internación **sin cambio** (N órdenes por material).
- **Agregar a órdenes existentes:** en ambulatorio, lab/bio puede agregar orina/MF (o sangre) del bucket a una orden del bucket; al mezclar se vacía `material_pedido`. Si ya hay otra orden activa del mismo material el mismo día → 400 (no batch-merge de órdenes ya partidas).
- **Informe:** dentro de la orden unificada, orden por defecto sangre → materia fecal (p. ej. SOH) → orina (`PAN_ORI` última).

---

## Flujo de órdenes (`SolicitudExamen`)

1. **Creación lab:** `POST` `lab/solicitudes` (solo `ROLES_LIMS_WRITE`). Confirmación médica: `POST lab/pedidos-completos/`.
2. **Día de extracción (`fecha_programada_toma`) [VIGENTE]:** obligatorio al crear. Anti-dup por **material** (no una sola orden por día): sangre hoy + orina hoy OK en guardia/internación (2 órdenes); en **ambulatorio** sangre+orina(+MF) → **1 orden** unificada; sangre hoy + sangre hoy → 400 si la previa está `PENDIENTE`/`EN_PROCESO`/`LISTO_PARA_VALIDAR`; sangre hoy + sangre mañana OK; tras `FINALIZADO` o `INFORMADO_PARCIAL` se puede repetir el material el mismo día. Cambio de fecha solo en `PENDIENTE` (revalida anti-dup).
3. **Serializer lectura:** `SolicitudExamenSerializer` expone `medico_display` (propiedad del modelo) como `CharField(read_only=True)` **sin** `source` redundante (compatible con DRF reciente).
4. **Serializer escritura:** `SolicitudExamenCreateSerializer` recibe `paciente_id`, `medico_id` opcional, `medico_externo_nombre`, `origen_solicitud`, `examenes_ids`, `paneles_ids`, `material_pedido`, `fecha_programada_toma`, fechas/observaciones.
5. **Número de protocolo:** generado en `save()` si vacío: `LAB-YYYY-XXXXX` secuencial compartido (lab clínico + microbiología) vía `LabProtocoloCounter` + `select_for_update`. Se valida la entidad **antes** de consumir el correlativo y ambos quedan en la misma transacción (no quemar números por `full_clean` fallido). Listados LIMS ordenan por `numero` **ascendente** (primero → último).
6. **Origen:** `EMR`, `GUARDIA`, `EXTERNO_PAPEL`, internación, etc.
7. **Médico híbrido:** `medico_interno` (FK) o texto `medico_externo_nombre`.
8. **Orden de presentación (talón / carga de resultados / informe) [VIGENTE]:**
   `ORDEN_PRESENTACION_PEDIDO` en `laboratorio/catalogo_solicitud_papel.py` (mirror FE
   `limsOrdenInforme.ts`). Secuencia: Hemograma → química CM260 suelta (GLU, UREA,
   CREATI, AU primero) → Hepatograma → Perfil lipídico → Ionograma → CPK / CK-MB /
   troponinas / mioglobina → resto → **orinas al final** (orina completa última).
   Los paneles se listan como un ítem (no se duplican sus componentes). En el pedido en
   papel, el talón y el listado diario se detallan por separado el cloro y el calcio
   iónico del ionograma (`PAN_IONO`), el R.I.N. del coagulograma (`PAN_COAG`) y el cloro,
   el calcio iónico y el ácido láctico (`LACT`) del EAB (`PAN_EAB_*`). Con un EAB cada uno
   se muestra una sola vez por orden y únicamente si figura en `tipos_examen`, incluso en
   las reimpresiones. Si la orden con EAB tiene además sodio, potasio y cloro se imprime
   una vez la línea Ionograma plasmático sin crear un panel ni listar aparte el sodio y el
   potasio, salvo que `PAN_IONO` ya esté pedido. El layout del
   formulario papel (`ORDEN_FORMULARIO_PAPEL` / `SOLICITUD_ANALISIS_PAPEL_ROWS`) es
   independiente. Si la orden tiene `orden_grupos_informe` custom, prevalece ese orden.

---

## Flujo de muestras

- **Catálogo:** `TipoMuestra` (código, nombre, color tubo).
- **Fase B1:** entidad transaccional **`Muestra`** (`EventoMuestra`, catálogos `AreaLaboratorio` / `SeccionLaboratorio` / `TipoContenedor`). Estados y acciones REST documentadas en `DOC_API_ENDPOINTS.md` y tests `test_muestras_*`.
- **Toma de muestra [VIGENTE]:** `POST .../tomar-muestra/` genera tubos (`Muestra` en `PENDIENTE_TOMA`). Con tubos reales la **orden** puede permanecer `PENDIENTE` hasta que el tubo se registre/escanee como `TOMADA` (`PENDIENTE` → `EN_PROCESO`). El flujo legacy **sin** tubos puede avanzar en el mismo POST. Independiente de la toma física por **`Muestra`** (`aplicar_tomar` en `muestra_estado.py`). **[HISTÓRICO]** el marcador de orden `TOMA_MUESTRA` ya no existe.
- **Etiqueta ZPL:** acción `GET .../etiqueta/` devuelve JSON con fragmento ZPL simulado.
- **Fase B2 [IMPLEMENTADO]:** `cargar-resultados` acepta **`muestra_id`** opcional por ítem (misma solicitud/paciente; estados **`RECIBIDA`**, **`CONSERVADA`**, **`EN_PROCESO`**). Sin muestra = legacy. Al primer vínculo desde RECIBIDA/CONSERVADA → **`EN_PROCESO`** vía `aplicar_iniciar_proceso` + `EventoMuestra.PROCESAMIENTO` + audit `muestra_procesamiento` (idempotente si ya `EN_PROCESO`). Asociación de muestra audita `resultado_muestra_asociar` sin `codigo_barra` ni valor clínico en metadata (`valor_presente` solo). No rechazar muestra con resultados; no cambiar muestra en resultado validado.
- **Fase B2-B [IMPLEMENTADO]:** `TipoExamen.requiere_muestra` (default `False`; admin/DB). Tipos configurados exigen muestra en carga. **B2-B-A:** si se asocia muestra, siempre se valida `tipo_muestra_requerida` (también con `requiere_muestra=False`). Fallos sin persistir ni auditar éxito. SPA LIMS debe adaptarse para enviar `muestra_id` en tipos obligatorios.
- **Fase B2-C [IMPLEMENTADO — frontend]:** `OrdenLimsDetalle` / `CargaResultadosLims` cargan muestras de la orden, permiten elegir `muestra_id` por resultado y envían payload extendido; validación UX alineada con backend; tipos sin muestra obligatoria siguen en modo legacy.

---

## Flujo de determinaciones

- Cada **`TipoExamen`** define un análisis; **`PanelExamen`** agrupa muchos tipos vía M2M.
- Al crear la orden, se generan filas **`ResultadoExamen`** por cada tipo (directo o expandido desde paneles), con **`valor_obtenido` vacío** (`''`) inicialmente — el campo en modelo admite blanco (`blank=True`, `default=''`) **solo** para representar “pendiente de carga”. La acción **`validar`** rechaza si queda algún resultado **exigible** vacío. Los vacíos cuyo tubo fue `CANCELADA`/`RECHAZADA`/`DESCARTADA` (o cuyo contenedor solo tiene esos tubos) no son exigibles: se puede pasar a `LISTO_PARA_VALIDAR` y validar el resto sin `quitar-examenes` manual.

---

## Flujo de carga de resultados

- **Endpoint:** `POST /api/lab/solicitudes/{id}/cargar-resultados/` (y alias bajo `/api/laboratorio/solicitudes/{id}/cargar-resultados/`).
- **B4.1:** cada ítem puede incluir además `valor_numerico`, `unidad`, `es_critico`; se fijan snapshots de rango/unidad del `TipoExamen` al momento de la carga; cálculo básico de `es_patologico`/`es_critico` si hay rangos estructurados. Payload histórico (`valor` + `es_patologico`) sigue válido.
- **Payload (retrocompatible):** `{ "resultados": [ { "id": <ResultadoExamen.id>, "valor": "...", "es_patologico": bool, "observaciones": "...", "muestra_id": <opcional int|null> } ] }`. Si **`muestra_id`** no viene en el ítem, no se modifica la asociación previa. Si viene **`null`**, se limpia la muestra del resultado (misma política de bloqueo que la carga: orden no `FINALIZADO`).
- **Reglas [VIGENTE]:** rechaza si la orden está `FINALIZADO` (u otro estado no cargable). Transacción + bloqueo de fila (`select_for_update`) sobre la solicitud y cada resultado (`of=("self",)` en PostgreSQL para FK muestra nullable). Tras aplicar cambios: completar todos los valores **exigibles** (sin tubos `PENDIENTE_TOMA`/`TOMADA`) → `LISTO_PARA_VALIDAR`; incompleto + `informar_parcial` → `INFORMADO_PARCIAL` (etiqueta UI «Informe parcial»; médico ve valores en pantalla y puede descargar/enviar PDF parcial); vaciar un valor exigible desde `LISTO_PARA_VALIDAR` → `EN_PROCESO` (reabrir carga); vaciar el último valor de un `INFORMADO_PARCIAL` → `EN_PROCESO`. Un ítem con `valor` / `valor_obtenido` explícitamente vacío **borra** el resultado (queda no informado); omitir el ítem no lo toca. Tubo cancelado no impide informar parcial ni el cierre si el resto está completo. **[HISTÓRICO Fase A]** se documentaba rechazo en `CANCELADO`/`VALIDADO`/`ENTREGADO` y auto-paso `PENDIENTE`/`TOMA_MUESTRA` → `EN_PROCESO` por carga.
- **Auditoría (B2 / B2-A / B3-audit):** `log_update` por resultado con metadata: `resultado_id`, `solicitud_id`, `numero_solicitud`, `muestra_id`, `valor_presente`, `muestra_anterior_id` / `muestra_nueva_id` si cambió la asociación; **sin `codigo_barra`** ni valores clínicos en metadata. Microbiología (B3-audit): metadata con IDs técnicos (`estudio_id`, `muestra_id`, `siembra_id`, etc.) y flags `*_presente`; **sin** resultados micro crudos ni `codigo_barra`. `before_state` / `after_state` redactan vía `safe_model_snapshot`. El `codigo_barra` de la muestra sigue disponible en API operativa, no en `AuditEvent` genérico.

### Corrección de LDL calculado (21 de septiembre de 2026)

En una orden editable, al corregir los triglicéridos y superar el límite admitido por el cálculo existente (TG ≥ 400), el LDL anterior se reemplaza por **«No calculable con estos datos»**, con `valor_numerico = null`. El colesterol residual recibe el mismo aviso porque depende del LDL. Al volver a ingresar datos calculables, ambos se recalculan automáticamente.

El aviso se conserva al guardar, reabrir y generar el PDF; no se presenta como cero, «En rango» ni acompañado de una unidad numérica en la lista de resultados o el informe. El recálculo queda auditado y no modifica resultados ya validados ni órdenes finalizadas. Esto no constituye una corrección retroactiva de informes históricos.

Al editar un campo estándar, la pantalla descarta su número anterior y construye el valor numérico desde el texto actualizado. Al finalizar la carga del catálogo conserva juntos el texto y el número del borrador, incluido el número vacío; no restaura el valor anterior de la orden. Los clientes que envían solamente `valor` también invalidan el número estructurado anterior cuando cambia el texto; los cálculos derivados usan el nuevo dato.

Fuentes: `laboratorio/calculos_derivados.py`, `laboratorio/resultado_carga.py`, `laboratorio/resultados_clinicos.py`, `frontend/src/utils/calculosDerivados.ts`, `frontend/src/utils/limsCargaMuestra.ts`. Regresión: `laboratorio/tests/test_ldl_no_calculable_api.py`, `frontend/src/components/lims/CargaResultadosLims.ldl.test.tsx` y `frontend/src/utils/ldlNoCalculable.test.ts`.

---

## Flujo de validación técnica / profesional

- Un único paso **`validar`** (`POST .../validar/`, alias `POST .../finalizar/`):
  - Solo acepta orden en **`LISTO_PARA_VALIDAR`**. `FINALIZADO` es terminal.
  - Exige que no haya resultados con `valor_obtenido` vacío (más IQC del día y obra social; `confirmar_criticos` si hay alertas).
  - Si un resultado tiene **`muestra`** vinculada, la muestra **no** debe estar en `RECHAZADA`, `DESCARTADA`, `CANCELADA`, `PENDIENTE_TOMA` ni `TOMADA` (resultados **sin** muestra siguen validándose si los valores están completos — compatibilidad histórica). **Fase B2.1:** antes de leer el estado de cada muestra referenciada, la acción aplica `Muestra.objects.select_for_update().filter(pk__in=…)` **dentro de la transacción** de validación, mitigando la ventana TOCTOU que existía en B2 (otro proceso ya no puede mutar la fila entre lectura y commit).
  - Transiciona `LISTO_PARA_VALIDAR` → `FINALIZADO` mediante la capa de transiciones auditadas.
  - Asigna `validado_por` y `fecha_validacion` a **todos** los `ResultadoExamen` vía `queryset.update` (mismo usuario/fecha para todos).
- **Permiso:** **`ROLES_LIMS_VALIDAR`** = **`admin`** + **`bioquimico`**, más bypass **`superuser`**. El rol **`laboratorio`** puede operar (toma, carga, etiquetas) pero **no** validar. `is_staff` no otorga `validar`.
- **No hay** distinción explícita entre validación técnica y profesional como **estados de orden** separados — sigue siendo deuda funcional; la separación es por **roles** (`laboratorio` opera, `bioquimico` libera). **[HISTÓRICO]** no existe estado de orden `VALIDADO`.

---

## Flujo de emisión de informes

### Entrega de la orden de laboratorio general

- Antes de entregar el informe, Synesis comprueba el permiso sobre la orden y que siga en el estado seleccionado. Los permisos efectivos para PDF y envío se definen en `usuario_puede_descargar_informe_lims` y `usuario_puede_enviar_informe_lims`. La descripción de roles de PDF-1 más abajo es histórica.
- **Gases (EAB).** `PAN_EAB_ART`/`PAN_EAB_VEN` incluyen gas + Na/K/Cl + calcio iónico + láctico como componentes; el pedido no agrega nada aparte. Quirófano (`PAN_EAB_Q_*`) suma hematocrito y glucosa y solo figura si se lo pide. Todo sale de la jeringa de heparina del gas: no suma suero ni EDTA salvo que otra determinación lo requiera. Si la orden también tiene `PAN_IONO`, o gas arterial y venoso, los resultados compartidos se muestran una sola vez (ionograma → arterial → venoso).
- **Informe parcial.** El correo adjunta el PDF rotulado sin enlace. Para WhatsApp se descarga el PDF con la sesión del operador. Hay que verificar el destinatario y adjuntarlo en cada chat. Si falla la descarga se puede reintentar sin reenviar el correo. Esta preparación no usa Twilio ni acredita un envío por WhatsApp.
- **Informe definitivo.** Después de validar, usar **Enviar informe**. La validación por sí sola no envía avisos. El enlace de descarga es permanente y se reutiliza al reenviar. La descarga pública requiere que la orden siga finalizada.
- El detalle distingue el último envío registrado de un parcial o definitivo. Si se desconoce el tipo histórico se indica expresamente. Un envío registrado no acredita que el destinatario haya leído o recibido el documento.
- La separación rige para los próximos envíos. Los enlaces históricos se conservan. Un enlace compartido antes con un parcial puede abrir el definitivo cuando se valida la orden. Microbiología conserva su flujo propio.

- **PDF-1 (jun 2026) [IMPLEMENTADO — básico]:** `GET /api/lab/solicitudes/{id}/informe-pdf/` genera PDF en memoria (`reportlab`) con número de solicitud, fecha, paciente, médico, estado, resultados, muestras (sin `codigo_barra`), resumen microbiología si aplica, leyenda SYNESIS. No modifica estado; no usa `/media/`. Auditoría `lims_informe_pdf_download` (metadata: `solicitud_id`, `numero_solicitud`, `view`; sin PHI ni valores clínicos). Permisos: admin/laboratorio (operación interna); médico (solo sus solicitudes). Paciente/secretaría/enfermería: bloqueados. Servicio: `laboratorio/services_informes_pdf.py`.
- **[HISTÓRICO]** la action de orden `marcar-entregado` (`ENTREGADO`) ya no existe. El PDF no cambia el estado de la orden.
- Datos en JSON del serializer y acción `etiqueta` (ZPL simulado).
- **PDF-1-FE (jun 2026) [IMPLEMENTADO — frontend]:** botón en detalle de orden LIMS; descarga blob protegida; roles UI admin/laboratorio/médico; sin `/media/`.
- **GAP post-PDF-1:** PDF profesional avanzado, firma digital, CLSI/EUCAST, portal paciente.

---

## Estados (`SolicitudExamen`) — [VIGENTE]

Únicos choices del modelo: `PENDIENTE`, `EN_PROCESO`, `INFORMADO_PARCIAL`, `LISTO_PARA_VALIDAR`, `FINALIZADO`.

Transiciones **permitidas** (acciones/servicios; `estado` **no** se modifica por `PATCH`/`PUT` estándar — campo `read_only` en `SolicitudExamenSerializer`):

| Desde | Disparador | Hacia |
|-------|------------|--------|
| `PENDIENTE` | Tubo registrado/escaneado como `TOMADA` (flujo con tubos); o `tomar-muestra` / carga en flujo **legacy sin tubos** | `EN_PROCESO` |
| `EN_PROCESO` | `POST .../cargar-resultados/` incompleto | `INFORMADO_PARCIAL` |
| `EN_PROCESO` / `INFORMADO_PARCIAL` | `POST .../cargar-resultados/` completo | `LISTO_PARA_VALIDAR` |
| `LISTO_PARA_VALIDAR` | Vaciar/eliminar un resultado previamente completo | `EN_PROCESO` |
| `LISTO_PARA_VALIDAR` | `POST .../validar/` o `POST .../finalizar/` | `FINALIZADO` |

**Terminal:** `FINALIZADO` (sin vuelta al flujo normal de carga). No hay actions públicas de orden `cancelar` ni `marcar-entregado`.

### [HISTÓRICO / Fase A] — no vigente para la orden

La tabla siguiente describe la máquina **antigua** (`TOMA_MUESTRA`, `VALIDADO`, `ENTREGADO`, `CANCELADO`) y **no** debe usarse como contrato actual:

| Desde | Disparador | Hacia |
|-------|------------|--------|
| `PENDIENTE` | `POST .../tomar-muestra/` | `TOMA_MUESTRA` |
| `PENDIENTE` | `POST .../cargar-resultados/` | `EN_PROCESO` |
| `TOMA_MUESTRA` | `POST .../cargar-resultados/` | `EN_PROCESO` |
| `EN_PROCESO` | `POST .../validar/` | `VALIDADO` |
| `VALIDADO` | `POST .../marcar-entregado/` | `ENTREGADO` |
| `PENDIENTE`, `TOMA_MUESTRA`, `EN_PROCESO` | `POST .../cancelar/` | `CANCELADO` |

Remapeo en datos: `TOMA_MUESTRA` → `EN_PROCESO`; `VALIDADO` / `ENTREGADO` / `CANCELADO` → `FINALIZADO`.

---

## Roles involucrados [VIGENTE]

Implementación en `api/permissions.py` (`LimsCatalogReadPermission`, `LimsSolicitudExamenPermission`) y `get_queryset` en `SolicitudExamenViewSet`:

| Rol | Catálogos (`lab/muestras`, `examenes`, `paneles`) | Solicitudes list/detail/create/update | `tomar-muestra` | `cargar-resultados` | `validar` / `finalizar` | `etiqueta` (solicitud, ZPL simulado) |
|-----|---------------------------------------------------|----------------------------------------|-----------------|---------------------|-------------------------|------------|
| **Anónimo** | No | No | No | No | No | No |
| **paciente** | No | No | No | No | No | No |
| **secretaria** | Sí (solo lectura GET) | No | No | No | No | No |
| **enfermeria** | Sí (solo lectura GET) | No | No | No | No | No |
| **medico** | Sí (solo lectura GET) | Crear y ver **solo** órdenes con `medico_interno.user` = request.user; sin listado global | No | No | No | No |
| **laboratorio** | Sí | Listar/ver/crear/editar órdenes (destroy solo admin) | Sí | Sí | **No** | Sí |
| **bioquimico** | Sí | Igual que laboratorio (familia `ROLES_LIMS_WRITE`) | Sí | Sí | **Sí** | Sí |
| **admin** | Sí | Sí (incluye destroy según permiso) | Sí | Sí | **Sí** | Sí |
| **superuser** | Sí | Sí | Sí | Sí | Sí | Sí |

**[HISTÓRICO]** las columnas de orden `cancelar` / `marcar-entregado` se retiraron: esas actions no existen (404).

**Muestra — etiqueta física 40×23 (ZPL):** `GET .../muestras-transaccionales/{id}/etiqueta-zpl/`, `POST .../imprimir-etiqueta/` (prepara ZPL) y `POST .../imprimir-etiqueta/confirmar/` (audit local) → solo `ROLES_LIMS_WRITE` (admin, laboratorio, bioquímico) + superuser. Impresión USB en la PC del operador vía `scripts/label_print_agent.ps1`. Detalle: `docs/labels-lims-3nstar-ldt114.md`, `DOC_PERMISOS_AUDITORIA.md`.

**Microbiología — misma etiqueta 40×23 (ZPL):** `GET .../microbiologia/estudios/{id}/etiqueta-zpl/`, `POST .../imprimir-etiqueta/` (primera vez: asigna barcode + `etiquetas_impresas_at` en cualquier estado ≠ CANCELADO, incluso ya RECIBIDO; **reimpresión** si ya hay etiqueta/código) y `POST .../imprimir-etiqueta/confirmar/` (`micro_etiqueta_print`). UI: pestaña Resumen del estudio → Reimprimir etiquetas / Imprimir talón. Mismo agente USB local. PDF `imprimir-etiquetas` queda como legado.

**Aliases:** `/api/laboratorio/tipos-examen/` y `/api/laboratorio/solicitudes/` — mismos ViewSets y **misma** matriz de permisos que `/api/lab/...`.

---

## Eventos auditables

- `log_create` / `log_update` en crear/actualizar orden (campos permitidos por serializer, sin `estado` por PATCH), `cargar_resultados`, `validar` / `finalizar`, `tomar_muestra`. **[HISTÓRICO]** no hay auditoría de orden `cancelar` / `marcar_entregado` porque las actions no existen.
- **Muestra (B1):** `log_create` al crear muestra; `log_update` tras cada acción de estado (`tomar`, `recibir`, `rechazar`, `conservar`, `descartar`, `cancelar`) y tras PATCH administrativo; siempre fila `EventoMuestra` por acción.
- Transiciones de estado de solicitud: metadata con `accion`, `estado_anterior`, `estado_nuevo`, `solicitud_id`, `numero_solicitud` (además de `before_state`/`after_state` del snapshot).
- En `validar`, por resultado se captura snapshot **antes** del `update()` masivo para `before_state`.
- `log_event` (`DELETE`) en borrado de orden (`perform_destroy`, solo rol admin): incluye `before_state` de la solicitud eliminada.

---

## Controles de calidad

- **No detectados** modelos específicos (QC, lotes, Levey-Jennings) en `laboratorio/models.py`.

---

## Restricciones

- `unique_together` en `ResultadoExamen`: una fila por `(solicitud, tipo_examen)`.
- No crear ni mutar resultados si la orden está **`FINALIZADO`** (`ResultadoExamen.clean()` y rechazo en `cargar_resultados`). **[HISTÓRICO]** no hay cancelación pública de la **orden**.

---

## Integración EMR ↔ LIMS externo

**[DOC-01 — jun 2026]** Política vigente tras PERM-01 / `85636c2`:

1. **`solicitudes.Solicitud` (genérico EMR):** **no** auto-envía en `save()` ni en `perform_create`. La variable histórica `LIMS_AUTO_SEND` quedó **sin efecto** (legacy/deshabilitada). El envío a `lims_service.enviar_solicitud_a_lims` ocurre **solo** por acciones explícitas del ViewSet:
   - `POST /api/solicitudes/{id}/enviar_lims/` — body opcional `paneles`, `tipos_examen`
   - `POST /api/solicitudes/{id}/sincronizar_lims/`
   - Permiso: **admin/superuser** (`SolicitudPermission`). Médico, secretaría, paciente y demás roles → 403.
   - Auditoría: metadata técnica (`accion=solicitud_lims_enviar` / `solicitud_lims_sincronizar`, `destino=lims_externo`, `success`, conteos, `lims_id_presente`) — **sin** payload externo ni PHI.
   - El transporte HTTP puede incluir PHI hacia el sistema externo; eso no se persiste en auditoría genérica.
2. **`laboratorio.SolicitudExamen` (LIMS nativo):** flujo operativo principal en este repositorio (`/api/lab/solicitudes/`). **No modificado** por PERM-01 ni DOC-01.
3. **`lims_service`:** POST a `http://localhost:8001/api/laboratorio/solicitudes/ingesta/` — **URL fija**; invocado solo desde acciones explícitas autorizadas (no desde `save()`).
4. **`integracion_lims` modelos** `SolicitudExamenLims` / `ResultadoExamenLims` para espejo de datos externos.
5. **URLs** `integracion_lims/urls.py` (webhook, análisis por paciente) **no incluidas** en `synesis/urls.py` — endpoints **no expuestos** por el proyecto raíz tal como está.

---

## Riesgos de trazabilidad o integridad

- ~~Permisos abiertos (`AllowAny`) en LIMS nativo~~ — **cerrado** en hardening mínimo (autenticación obligatoria + roles).
- ~~Validación masiva sin `before_state` por resultado~~ — mitigado: snapshots previos al `update()` y relevo desde BD antes de `log_update` por fila.
- Dos vías de “solicitud” (`solicitudes` vs `laboratorio.SolicitudExamen`) pueden confundir operación si no están gobernadas por proceso.

---

## Riesgos o inconsistencias

- Validación técnica / profesional no separada en estados distintos (deuda).
- ~~Sin entidad transaccional muestra/tubo~~ — **Fase B1:** modelo `Muestra` + `EventoMuestra` y acciones REST; sigue sin vinculación obligatoria `ResultadoExamen`→`Muestra` (fase posterior). **[VIGENTE]** al **tomar** una muestra en `PENDIENTE_TOMA`, si la solicitud está `PENDIENTE`, el servicio intenta `PENDIENTE`→`EN_PROCESO` de forma segura (idempotente si ya avanzó). **[HISTÓRICO]** se documentaba `PENDIENTE`→`TOMA_MUESTRA`.

---

## Pendiente de confirmar

- Endpoints `ingesta/` y webhook en despliegue real.
- **[HISTÓRICO]** “evolución post–Fase A: cancelación desde `VALIDADO`” — no aplica a la máquina vigente (`FINALIZADO` es terminal). Pendiente real: informes PDF avanzados, tubes con trazabilidad completa.

---

## Microbiología base — Fase B3.1

Cadena operativa (sin microorganismos / aislados / antibiograma / informes en esta fase):

```
SolicitudExamen → Muestra (RECIBIDA | CONSERVADA | EN_PROCESO)
                       └── EstudioMicrobiologia (B3.1)
                               └── SiembraMicrobiologia (B3.1)
                                       └── LecturaCultivo (B3.1)
```

**Reglas clave:**

- Microbiología **nunca** se serializa en `ResultadoExamen.valor_obtenido`.
- Sólo se inicia un estudio sobre una muestra **`RECIBIDA`**, **`CONSERVADA`** o **`EN_PROCESO`**. Estados de muestra `PENDIENTE_TOMA`, `TOMADA`, `RECHAZADA`, `DESCARTADA`, `CANCELADA` bloquean alta de estudio (modelo `clean` + servicio). **B3.1-gap:** `CONSERVADA` alineada con B2 (carga de resultados).
- La solicitud no puede estar **`FINALIZADO`** al crear estudio (`microbiologia_estado.crear_*`). **[HISTÓRICO Fase A]** el texto citaba `CANCELADO` / `VALIDADO` / `ENTREGADO` como estados de la **orden**.
- Una solicitud puede tener varios estudios microbiológicos (uno por muestra; varios estudios por muestra están permitidos si se justifica).
- Una siembra pertenece a un estudio y reutiliza la misma muestra del estudio (validación `clean`).
- Una lectura pertenece a una siembra; `siembra.estudio_id` debe coincidir con `estudio_id`.
- `fecha_lectura >= fecha_siembra` (validación de modelo).
- B3.1 **no** crea aislados, microorganismos, antibiogramas ni informes.
- B3.1 **no** cierra ni valida microbiología (queda para B3.4).

### Máquina de estados del estudio (sólo estados cableados con acciones)

| Desde | Disparador | Hacia |
|-------|------------|-------|
| `PENDIENTE` | `POST .../estudios/{id}/iniciar/` | `RECIBIDO` (idempotente; setea `fecha_inicio` y `responsable` si está vacío) |
| `PENDIENTE` o `RECIBIDO` | Creación de primera siembra válida | `SEMBRADO` (transición automática + auditoría `accion=auto_sembrado`) |
| `SEMBRADO` | Creación de lectura con `es_preliminar=True` | `LECTURA_PRELIMINAR` (auto + auditoría `accion=auto_lectura_preliminar`) |
| `PENDIENTE`, `RECIBIDO`, `SEMBRADO`, `LECTURA_PRELIMINAR` | `POST .../estudios/{id}/cancelar/` con `motivo` | `CANCELADO` (terminal; bloquea siembras y lecturas posteriores) |

**Estado decorativo no cableado en B3.1** (sigue sin transición operativa): `INCUBANDO`. Los demás choices extendidos (`IDENTIFICACION`, `ANTIBIOGRAMA`, `LISTO_PARA_VALIDAR`, `VALIDADO`, `INFORMADO`) se cablean en **B3.2 / B3.3 / B3.4** (ver secciones siguientes).

### Restricciones operativas adicionales (B3.1)

- `estado` de `EstudioMicrobiologia`, `SiembraMicrobiologia` y `LecturaCultivo` es **read-only** en serializers: PATCH/PUT no lo modifican.
- Cancelar exige `motivo` no vacío.
- No se permite sembrar ni leer sobre estudio cancelado; no se permite leer sobre siembra cancelada.
- `MedioCultivo` se desactiva (`activo=False`); no se borra. No se puede sembrar con medio inactivo.

### Aliases de URL

Todas las rutas microbiológicas viven bajo `/api/lab/microbiologia/...` con alias `/api/laboratorio/microbiologia/...` (mismas clases ViewSet).

---

## Microbiología — Fase B3.2 (microorganismos / aislados / identificación)

Extensión de la cadena B3.1:

```
… → LecturaCultivo
        └── AisladoMicrobiologico (B3.2)
                └── IdentificacionMicroorganismo (B3.2)
```

**Reglas clave (delta sobre B3.1):**

- Microbiología sigue **fuera** de `ResultadoExamen.valor_obtenido`. Aislados e identificaciones se serializan exclusivamente en sus modelos dedicados.
- Un aislado se crea **desde una `LecturaCultivo` válida** del mismo estudio. No se permite crear aislados desde lecturas de otro estudio ni desde lecturas cuya siembra está `CANCELADA`. Tampoco se permite si el estudio está `CANCELADO`.
- `AisladoMicrobiologico.microorganismo` es opcional al crear (`SOSPECHADO`); cuando se asigna directamente debe estar `activo=True`. Un aislado en estado `IDENTIFICADO` siempre tiene microorganismo (validación de modelo).
- `requiere_antibiograma` queda registrado pero **no dispara** creación de antibiograma en B3.2 (se procesará en B3.3).
- `IdentificacionMicroorganismo` es **append-only** (sin PATCH/DELETE): para corregir, se crea otra identificación o se descarta el aislado.

### Máquina de estados del aislado (B3.2)

| Desde | Disparador | Hacia |
|-------|------------|-------|
| `SOSPECHADO` | Creación de la primera `IdentificacionMicroorganismo` válida | `IDENTIFICADO` (auto + auditoría `accion=auto_identificado`) |
| `SOSPECHADO` o `IDENTIFICADO` | `POST .../aislados/{id}/descartar/` con `motivo` no vacío | `DESCARTADO` (terminal del aislado; bloquea identificaciones posteriores) |

### Transición del estudio cableada en B3.2

| Desde | Disparador | Hacia |
|-------|------------|-------|
| `SEMBRADO` o `LECTURA_PRELIMINAR` | Creación de identificación válida | `IDENTIFICACION` (auto + auditoría `accion=auto_identificacion`) |

`IDENTIFICACION` es estado nuevo de `EstudioMicrobiologia.ESTADO_CHOICES` añadido en B3.2 (cableado). Sigue **fuera** de B3.2 cualquier transición a `ANTIBIOGRAMA`, `LISTO_PARA_VALIDAR`, `VALIDADO` o `INFORMADO`.

### Restricciones operativas adicionales (B3.2)

- `Microorganismo` se desactiva con `activo=False`; no se borra. Catálogo administrativo (escritura solo admin).
- PATCH sobre aislado **no toca** `estado` ni `microorganismo` (read-only del serializer).
- Descarte de aislado exige `motivo` no vacío (igual patrón que cancelar estudio).
- B3.2 **no** crea antibiogramas, ni informes, ni cierre/validación profesional.

## Microbiología — Fase B3.3 (antibiograma)

Extensión de la cadena B3.2:

```
… → AisladoMicrobiologico (IDENTIFICADO)
        └── IdentificacionMicroorganismo
        └── Antibiograma (B3.3)
                └── ResultadoAntibiotico (B3.3)
```

**Reglas clave (delta sobre B3.2):**

- Microbiología sigue **fuera** de `ResultadoExamen.valor_obtenido`. Antibiogramas y resultados se serializan exclusivamente en sus modelos dedicados.
- Un `Antibiograma` se crea **solo sobre un aislado `IDENTIFICADO`** con microorganismo asignado y estudio no cancelado. No se admite sobre aislados `SOSPECHADO` ni `DESCARTADO`.
- `Antibiotico` es catálogo administrativo (escritura solo admin); se desactiva con `activo=False`, no se borra.
- `ResultadoAntibiotico` requiere antibiótico activo y un antibiograma editable (`PENDIENTE`/`EN_PROCESO`). El par `(antibiograma, antibiotico)` es **único** (UniqueConstraint).
- `requiere_antibiograma` del aislado (B3.2) **no** dispara antibiograma automático; sigue siendo una marca informativa.

### Máquina de estados del antibiograma (B3.3)

| Desde | Disparador | Hacia |
|-------|------------|-------|
| `PENDIENTE` | Creación del primer `ResultadoAntibiotico` válido | `EN_PROCESO` (auto + auditoría `accion=auto_en_proceso`) |
| `PENDIENTE` o `EN_PROCESO` | `POST .../antibiogramas/{id}/completar/` con resultados existentes | `COMPLETO` (setea `fecha_resultado`; bloquea cargas/PATCH) |
| `PENDIENTE` o `EN_PROCESO` | `POST .../antibiogramas/{id}/cancelar/` con `motivo` no vacío | `CANCELADO` (terminal; bloquea cargas/PATCH) |

### Transición del estudio cableada en B3.3

| Desde | Disparador | Hacia |
|-------|------------|-------|
| `IDENTIFICACION` (típico), `LECTURA_PRELIMINAR` o `SEMBRADO` | Creación de antibiograma o primer resultado | `ANTIBIOGRAMA` (auto + auditoría `accion=auto_antibiograma`) |

`ANTIBIOGRAMA` es estado nuevo de `EstudioMicrobiologia.ESTADO_CHOICES` añadido en B3.3 (cableado). Las transiciones a `LISTO_PARA_VALIDAR`, `VALIDADO` e `INFORMADO` se cablean en **B3.4** (informe final + validación + `marcar-informado`).

### Restricciones operativas adicionales (B3.3)

- PATCH sobre antibiograma **solo** edita `metodo` y `observaciones`; estado/fechas/motivo **solo** vía servicio.
- PATCH sobre `ResultadoAntibiotico` solo cambia `halo_mm`, `mic`, `interpretacion`, `observaciones`. No cambia `antibiograma` ni `antibiotico`. Bloqueado si antibiograma `COMPLETO`/`CANCELADO`.
- `completar` falla con 400 si el antibiograma no tiene resultados.
- `cancelar` exige `motivo` no vacío.
- B3.3 **no** emite informe preliminar/final, **no** valida profesionalmente, **no** cierra el estudio. Eso queda para B3.4.

## Microbiología — Fase B3.4 (informes, validación, informado)

Extensión de la cadena B3.3:

```
… → Antibiograma / ResultadoAntibiotico (cuando aplica)
        └── InformeMicrobiologia (PRELIMINAR opcional, FINAL obligatorio para cierre)
```

**Reglas clave:**

- Varios informes **PRELIMINAR** en cualquier estado (`BORRADOR` / `EMITIDO` / `ANULADO`). La emisión preliminar **no** cambia el estado del estudio.
- Un solo informe **FINAL** vigente por estudio (`UniqueConstraint` con `tipo=FINAL` y `estado≠ANULADO`).
- **Emitir** informe (cualquier tipo) exige texto no vacío. **Emitir FINAL** además exige completitud microbiológica (`verificar_completitud_para_informe_final`) y pasa el estudio a `LISTO_PARA_VALIDAR` (si no estaba ya en terminal avanzada).
- **Completitud FINAL:** al menos una lectura **definitiva** (`crecimiento ≠ PENDIENTE`). `SIN_DESARROLLO` cuenta: **camino corto negativo** — informe final válido **sin** aislados ni antibiograma. Aislados `SOSPECHADO` (salvo `CONTAMINANTE`/`FLORA_HABITUAL`) o `IDENTIFICADO` con AB pendiente siguen bloqueando.
- **Validar** solo el informe **FINAL** en `EMITIDO`, con estudio en `LISTO_PARA_VALIDAR`. Permiso: **`ROLES_LIMS_VALIDAR`** (`admin` / `bioquimico`) + bypass **superuser**. **No** “solo admin”. `InformeMicrobiologia` es **otra entidad** que `SolicitudExamen` (el `VALIDADO` de este párrafo es del **informe/estudio micro**, no de la orden). Pasa informe y estudio a `VALIDADO` y setea `fecha_cierre` del estudio si estaba vacía.
- **Anular** con motivo obligatorio solo en `BORRADOR` o `EMITIDO` (no se anula un informe `VALIDADO` en B3.4).
- **Marcar informado** (`POST …/estudios/{id}/marcar-informado/`): estudio `VALIDADO` + existencia de informe final `VALIDADO` → estudio `INFORMADO`.

### Restricciones adicionales (B3.4)

- PATCH de informe solo en `BORRADOR`. No hay edición silenciosa de informe validado.
- Sin DELETE físico de informes.
- PDF/envío de informe micro: `GET/POST …/microbiologia/estudios/{id}/informe-pdf|enviar-informe/` — FINAL EMITIDO/VALIDADO o PRELIMINAR EMITIDO (banner preliminar). UI: panel Informes + superficies clínicas (360, guardia, internación, consulta).
- Antibiograma en el PDF micro: sale si está `COMPLETO`, o si está sin completar pero tiene antibióticos cargados (rotulado «EN PROCESO»). No salen los `CANCELADO`, los que no tienen resultados ni los sin completar de aislados `DESCARTADO`.

---

## Frontend UI-2 — Consola de microbiología (`frontend/`)

**Commit frontend:** `d46d276`. Flujo operativo en pantalla (paralelo al backend B3.1–B3.4):

```
Orden LIMS (SolicitudExamen) → Muestra → EstudioMicrobiologia
  → Siembra → Lectura → Aislado → Identificación → Antibiograma (+ ResultadoAntibiotico)
  → Informe PRELIMINAR (opcional) / FINAL → emitir → validar (admin) → marcar informado
```

**Rutas:** `/laboratorio/microbiologia`, `/laboratorio/microbiologia/estudios`, `/laboratorio/microbiologia/estudios/:id`, `/laboratorio/microbiologia/catalogos`.

**Detalle del estudio (`:id`):** tabs Resumen | Siembras y lecturas | Aislados e identificación | Antibiograma | Informes. Si hay lectura `SIN_DESARROLLO` y no hay aislados que bloqueen, la pestaña Informes muestra guía + CTA «Crear informe final (sin desarrollo)»; Aislados avisa que no hace falta aislar.

**API cliente:** solo `/lab/microbiologia/...` (`limsMicroApi.ts`). No usa alias `/laboratorio/microbiologia/` en cliente ni rutas EMR `/solicitudes`.

**Permisos UI:** ver `DOC_FRONTEND.md` (sección UI-2). Identificaciones: solo alta (append-only). **B3-frontend-validación-A:** estados cerrados `CANCELADO`/`VALIDADO`/`INFORMADO` bloquean formularios operativos; datos históricos visibles; «Marcar informado» solo desde `VALIDADO`. Backend es fuente de verdad.

**Limitaciones conocidas (MVP):** alta de estudio con IDs numéricos de solicitud/muestra; listas relacionadas cargadas globalmente y filtradas por `estudio` en cliente; motivos de cancelación/descarte/anulación vía `prompt()`.

---

## Validación E2E-1 / E2E-1-A (flujo crítico reproducible)

**Framework browser:** no configurado (sin Playwright/Cypress en `frontend/package.json`).

**E2E-1 (jun 2026):** `laboratorio/tests/test_lims_flujo_critico.py::test_flujo_critico_lims_muestra_resultado_microbiologia` recorre por HTTP:

1. `POST /api/lab/solicitudes/` (rol `laboratorio`)
2. `POST /api/lab/muestras-transaccionales/` → `tomar` → `recibir`
3. `POST /api/lab/solicitudes/{id}/cargar-resultados/` con `muestra_id` (muestra → `EN_PROCESO`, orden → `EN_PROCESO`)
4. `POST /api/lab/microbiologia/estudios/` → `iniciar` → `siembras` → `lecturas` (preliminar)
5. `POST /api/lab/microbiologia/informes/` tipo `PRELIMINAR` (`BORRADOR`)
6. Médico intenta `POST siembras/` → `403` sin side effects (no nueva siembra ni auditoría `crear_siembra`)

**E2E-1-A (jun 2026):** `test_flujo_critico_lims_microbiologia_final_validado_informado` extiende el arranque LIMS con cierre microbiológico completo:

1. Pasos 1–4 anteriores (sin informe preliminar)
2. `POST aislados/` → `POST identificaciones/` → `POST antibiogramas/` → `POST resultados-antibiotico/` → `POST antibiogramas/{id}/completar/`
3. `POST informes/` tipo `FINAL` → `POST emitir/` → estudio `LISTO_PARA_VALIDAR`
4. Admin o bioquímico `POST validar/` (informe micro; `ROLES_LIMS_VALIDAR` + superuser) → informe y estudio `VALIDADO`
5. Lab `POST estudios/{id}/marcar-informado/` → estudio `INFORMADO`
6. Operación técnica adicional (`POST siembras/`) → `400`

Complementa (no reemplaza) la suite B3.4 (`test_microbiologia_api.py`) con un único camino integrado desde solicitud LIMS. No PDF, no CLSI/EUCAST.

**GAP:** E2E navegador sobre rutas `/laboratorio/microbiologia/*` pendiente de framework.

---

## Interfaz de analizadores (CM260 / Sysmex XP-300)

**SoT:** `docs_synesis/reglas/instrumentos-analizadores.md`.

Flujo bidireccional ASTM: query del tubo → worklist de ensayos pendientes del equipo → ingesta como borrador vía `cargar_resultados_solicitud` (IQC, muestra recibida, sin auto-`FINALIZADO`).

APIs: `POST /api/lab/instrumentos/consulta-trabajo/`, `POST /api/lab/instrumentos/ingesta/`, listados `.../interfaces/`, `.../mapeos/`, `.../mensajes/`. UI: `/laboratorio/instrumentos`. Gateway: `manage.py run_instrument_gateway` (TCP; `LIMS_INSTRUMENT_ENABLED=false` por defecto).

---

## Datos demo QA LIMS (`seed_data`, jun 2026)

Comando: `python manage.py seed_data` (idempotente). Solo desarrollo/staging.

| Artefacto | Clave | Estado | Notas |
|-----------|-------|--------|-------|
| Orden LIMS | `LAB-DEMO-QA-00001` | `EN_PROCESO` | paciente Demo Uno; médico medico1 |
| Muestra | `MUE-DEMO-QA-00001` | `TOMADA` | tipo sangre catálogo |
| Resultado Glucosa | fila por orden+examen | valor demo no clínico | **no validado** |

No crea informes finales ni microbiología demo (flujo complejo). Rol `laboratorio1` puede listar la orden en smoke UI.
