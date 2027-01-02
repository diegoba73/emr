# DOC_BACKEND — Arquitectura backend

**Fecha de generación:** 30 de abril de 2026  
**Actualización (PROD-4 CERRADO):** 8 de junio de 2026
**Actualización (PROD-3 CERRADO):** 7 de junio de 2026
**Actualización (PROD-3 Nginx reverse proxy):** 7 de junio de 2026
**Actualización (PROD-2-B CERRADO):** 7 de junio de 2026
**Actualización (PROD-2-B runtime ejecutable):** 7 de junio de 2026
**Actualización (PROD-2-A runtime Gunicorn):** 7 de junio de 2026  
**Actualización (PROD-1-A validación SECRET_KEY):** 7 de junio de 2026  
**Actualización (PROD-1 hardening configuración):** 7 de junio de 2026  
**Actualización (LIMS permisos / rol laboratorio):** 2 de mayo de 2026  

**Alcance:** Estructura del proyecto Django `synesis`, responsabilidades de apps y patrones de implementación observados.

**Fuentes revisadas:** `synesis/settings.py`, `synesis/urls.py`, `api/urls.py`, apps en `INSTALLED_APPS`, módulos clave de `turnos`, `laboratorio`, `auditoria`, `integracion_lims`.

---

## Estructura general

```
synesis/          # proyecto Django
  settings.py
  urls.py
api/              # agregación de rutas DRF + vistas legacy voluminosas (views.py)
<domain_apps>/    # pacientes, turnos, laboratorio, ...
```

---

## Apps Django y responsabilidades

| App | Responsabilidad |
|-----|-----------------|
| `core` | `HealthCheckView` en `/api/health/` |
| `usuarios` | Usuario custom, perfiles, JWT auxiliar, ViewSets de usuario |
| `pacientes` | CRUD paciente, búsqueda, filtros por rol |
| `medicos` | Médicos, especialidades |
| `catalogos` | CIE-10, medicamentos, procedimientos, centros físicos, tipos atención, internación catálogo |
| `turnos` | Recursos, turnos, atenciones, consulta ambulatoria embebida, registros |
| `historias_clinicas` | Historia clínica, consultas, diagnósticos, tratamientos, prescripciones, modelo Internacion |
| `emr` | Signos vitales, documentos (modelos); parte de vistas en `api/views.py` |
| `archivos_medicos` | Upload/listado archivos médicos con políticas por rol |
| `estudios` | Estudios complementarios EMR (C6.4.1–C6.4.3): estados, informes versionados, constraint único vigente, descarga PDF protegida |
| `laboratorio` | LIMS nativo: órdenes/resultados (Fase A), muestras transaccionales (B1), vínculo `ResultadoExamen.muestra` (B2), obligatoriedad progresiva + validación tipo muestra al asociar (B2-B / B2-B-A) |
| `api` | Router central, permisos compartidos, **archivo `views.py` muy grande** con ViewSets duplicados respecto a apps |
| `solicitudes` | Solicitudes transversales + integración opcional LIMS |
| `integracion_lims` | Cliente HTTP stub + modelos espejo; URLs webhook no montadas en raíz |
| `internacion` | API sectores/camas/internación simplificada |
| `laboratorio` | LIMS embebido |
| `auditoria` | AuditEvent, middleware, servicio de logging |

---

## Servicios de dominio

- **`turnos/services.py` — `AtencionService`:** transición turno→atención, mapeo tipo recurso→tipo intervención, idempotencia API.
- **`pacientes/services.py` — `ensure_paciente_linked_to_user`:** usado en turnos para pacientes.
- **`auditoria/audit_service.py`:** logging estructurado de eventos.
- **`auditoria/snapshot.py` — `safe_model_snapshot`:** captura estado para before/after.
- **`integracion_lims/lims_service.py`:** HTTP externo (config rígida).

---

## Lógica en views/viewsets

- **Filtros por rol** implementados predominantemente en **`get_queryset`** (no solo en permisos DRF).
- **Acciones custom:** ej. `cargar_resultados`, `validar`, `cerrar`, `buscar`, `resumen`, `etiqueta`.
- **Auth:** funciones `@api_view` para login/logout/current-user/registros en `api/views.py`.

---

## Lógica en serializers

- Validaciones de negocio y anidamiento (p. ej. `ConsultaCreateSerializer`, `SolicitudExamenCreateSerializer` con `@transaction.atomic`).
- Serializers ligeros para listados (`PacienteLightSerializer`, listas de archivos).

---

## Lógica en models

- `save()` / `clean()` en `Turno`, `SolicitudExamen`, `ResultadoExamen`, `Solicitud`, `AuditEvent`, `Internacion` (internacion app), etc.

---

## Validaciones

- Django `ValidationError` en modelos; DRF `ValidationError` en vistas.
- **Unique constraints** y **indexes** declarados en Meta.

---

## Transacciones

- `transaction.atomic` en carga de resultados lab, creación de orden+resultados, servicios de atención.

---

## Permisos

- Mix de `permission_classes` en clase + lógica en `get_queryset`.
- Ver `DOC_PERMISOS_AUDITORIA.md`.

---

## Autenticación

- Session + JWT + Token (config DRF).
- `archivos_medicos` reafirma `JWTAuthentication` y `SessionAuthentication`.

---

## Auditoría / logs

- `AuditEvent` append-only; middleware `RequestContextMiddleware` temprano en `MIDDLEWARE`.
- Python `logging` en views de laboratorio y pacientes.

---

## Manejo de errores

- Respuestas `Response({'error': ...}, status=4xx/5xx)` en acciones custom.
- Excepciones genéricas capturadas en algunos bloques lab con log y 500.

---

## Settings relevantes

- `AUTH_USER_MODEL = 'usuarios.User'`
- `REST_FRAMEWORK`: paginación 20 ítems, filtros globales.
- `SIMPLE_JWT`: tiempos cortos de access token.
- DB: PostgreSQL por variables de entorno.
- `MEDIA_ROOT`, `STATIC_ROOT`
- CORS y CSRF para desarrollo con frontend en :3000

---

## Dependencias importantes

`requirements.txt`: Django ≥5, DRF, cors-headers, django-filter, psycopg2-binary, dotenv, simplejwt, Faker, requests.

---

## Comandos custom

- Bajo `catalogos/management/commands/` (cargas CIE-10, datos de ejemplo, etc.) — ver carpeta para lista exacta.
- `actualizar_cie10_es2026`: simula, aplica o revierte la edición CIE-10-ES 2026 (`DOC_CIE10_VERSIONADO.md`).

**Pendiente de confirmar:** inventario completo ejecutando `python manage.py help`.

---

## Tareas programadas

**No detectado** Celery/cron en `settings.py` o dependencias típicas.

---

## Integración con archivos / documentos

- `FileField` en documentos EMR, registros quirúrgicos/procedimientos, archivos médicos, estudios complementarios.
- **`MEDIA_ROOT`:** `BASE_DIR / 'media'`; **`MEDIA_URL`:** `/media/`.
- **PROD-4:** en producción (`DEBUG=False`) `/media/` **no** se sirve por Django (`synesis/urls.py` condiciona a `DEBUG=True`) ni por Nginx (`deploy/nginx/nginx.prod.example.conf` bloquea la ruta).
- **Descargas seguras:** `ArchivoMedicoViewSet.download`, `DocumentoViewSet.download`, estudios/LIMS vía `FileResponse` autenticado; serializers exponen `download_url` relativo, no `FileField.url`.
- **PROD-4-A [CERRADO — jun 2026]:** `RegistroProcedimiento.adjunto_resultado` y `RegistroQuirurgico.consentimiento_informado` — `adjunto_resultado` / `consentimiento_informado` son `write_only` en lectura; serializers exponen `*_download_url` y `*_nombre`; descarga vía `GET /api/registros-procedimientos/{id}/download-adjunto-resultado/` y `GET /api/registros-quirurgicos/{id}/download-consentimiento-informado/` con `get_object()` + permisos existentes; sin `/media/` en JSON. Tests: **15 passed** (`test_registro_adjuntos_download_prod4a.py`).
- **PROD-4-B [CERRADO — jun 2026]:** descargas exitosas auditan vía `_audit_turnos_registro_download()` → `log_event` (`action='UPDATE'` — patrón Documento/ArchivoMedico/LIMS PDF; acción semántica `DOWNLOAD` evaluable a futuro); `module='turnos'`, `after=None`; metadata: `accion`, `field`, `endpoint`, `view`; sin path, `/media/`, filename ni contenido. Tests: **6 passed** (`test_registro_adjuntos_download_audit_prod4b.py`).
- **Futuro:** S3/MinIO/object storage privado sin implementar en esta fase.

---

## Riesgos técnicos

- **`api/views.py` tamaño** — deuda de mantenimiento y riesgo de divergencia con viewsets “canónicos” de apps.
- **URLs duplicadas** en router (`lab/` y `laboratorio/`) — doble superficie (mismos permisos; duplicación sigue siendo riesgo operativo).

---

## Deuda técnica detectada

- ViewSets duplicados entre `api/views.py` y apps (p. ej. historial de `PacienteViewSet` en ambos archivos; router usa el de `pacientes.views`).
- `integracion_lims` incompleto a nivel URLconf.
- ~~String **`tecnico`** en EMR~~ — retirado; `laboratorio` permanece para LIMS, no en `IsEMRClinician`.
- **LIMS (estado actual):** permisos mínimos en `api/permissions.py` (`LimsCatalogReadPermission`, `LimsSolicitudExamenPermission`) y `laboratorio/views.py`; **sin** `AllowAny` en ViewSets LIMS sensibles.
- **LIMS PDF-1:** `laboratorio/services_informes_pdf.py` — generación PDF en memoria (`reportlab`); acción `SolicitudExamenViewSet.informe_pdf`; dependencia `reportlab>=4.0` en `requirements.txt`.

---

## Riesgos o inconsistencias

Ver `DOC_RIESGOS_DEUDA_TECNICA.md`.

---

## PROD-1 — Configuración y producción (jun 2026)

- **`synesis/env_config.py`:** helpers `resolve_debug`, `resolve_secret_key`, `resolve_allowed_hosts`, `resolve_cors`, `resolve_csrf_trusted_origins`, `resolve_drf_renderers`; validación temprana con `ImproperlyConfigured` si `DEBUG=False` y valores inseguros.
- **`DEBUG`:** `DJANGO_DEBUG` (default `True` — desarrollo local sin romper).
- **`SECRET_KEY`:** obligatoria y no placeholder si `DEBUG=False`. **PROD-1-A:** longitud ≥50, ≥12 caracteres únicos, ≥3 clases (min/may/dígito/símbolo), sin patrones repetitivos; rechaza placeholders documentados (`generate-a-long-random-secret-key`, etc.); compatible con `get_random_secret_key()`.
- **`ALLOWED_HOSTS`:** explícitos en producción; sin `*`; defaults localhost en dev.
- **CORS:** `CORS_ALLOW_ALL_ORIGINS=True` solo si `DEBUG=True`; producción exige `DJANGO_CORS_ALLOWED_ORIGINS`.
- **CSRF:** `DJANGO_CSRF_TRUSTED_ORIGINS` obligatorio en producción.
- **Cookies/HTTPS:** `DJANGO_SESSION_COOKIE_SECURE`, `DJANGO_CSRF_COOKIE_SECURE`, `DJANGO_SECURE_SSL_REDIRECT`, HSTS y `DJANGO_USE_PROXY_SSL_HEADER` por env.
- **DRF:** Browsable API solo con `DEBUG=True`.
- **Media:** `/media/` montado en `urls.py` solo si `DEBUG=True`; archivos clínicos vía endpoints protegidos.
- **Plantillas env:** `.env.example`, `.env.production.example`.
- **Checklist:** `docs_synesis/PROD_CHECKLIST.md`.
- **Tests:** `api/tests/test_prod_settings_security.py`.

---

## Pendiente de confirmar

- **PROD-2-A [IMPLEMENTADO]:** `entrypoint.sh` + `DJANGO_RUNTIME` (`runserver` dev / `gunicorn` prod); `gunicorn>=22,<24` en `requirements.txt`; `docker-compose.yml` dev; `docker-compose.prod.example.yml` plantilla; ver `PROD_RUNTIME.md`.
- **PROD-2-B [CERRADO — jun 2026]:** tests ejecutables de `entrypoint.sh` (24 tests, stubs, sin DB real); healthcheck HTTP `/api/health/` con `DJANGO_HEALTHCHECK_HOST` en compose prod example; regresión documentada; sin impacto EMR/LIMS. Ver `PROD_RUNTIME.md`, `PROD_CHECKLIST.md`, `DOC_TESTS.md`.
- **PROD-3 [CERRADO — jun 2026]:** plantilla `deploy/nginx/nginx.prod.example.conf`; servicio `nginx` en compose; proxy Gunicorn con headers; `/media/` bloqueado; `nginx -t` Docker OK; sin impacto EMR/LIMS. Ver `PROD_RUNTIME.md`.
- **PROD-4 [CERRADO — jun 2026]:** política media privada; tests estáticos + permisos archivos; compose sin media en Nginx; sin S3/MinIO real. Ver `PROD_RUNTIME.md`, `PROD_CHECKLIST.md`.
- **PROD-5 [CERRADO — jun 2026]:** plantillas `deploy/backup/`; ver `PROD_RUNTIME.md`.
- **PROD-5-A [IMPLEMENTADO — jun 2026]:** restore drill — `RESTORE_DRILL_STAGING.md`, `verify_restore.example.sh`; tests `test_prod_restore_drill_config.py`.
- Object storage S3/MinIO productivo (fase posterior).
