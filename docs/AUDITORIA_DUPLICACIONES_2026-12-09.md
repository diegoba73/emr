# Auditoría de duplicaciones e inconsistencias de SYNESIS

Fecha: 9 de diciembre de 2026.

La aplicación presenta duplicaciones con efectos funcionales comprobables. La prioridad es recuperar una validación anulada, corregir el acceso legacy a internaciones y consolidar las fuentes de datos clínicos y los servicios web. Eliminar archivos por parecido no resuelve estos problemas: primero deben identificarse los consumidores y preservar los contratos necesarios.

## Alcance y límites

Se inventariaron 1.358 archivos Python y JavaScript/TypeScript en backend, frontend y móvil, incluidos tests y migraciones. Se analizaron sintaxis, redefiniciones y cuerpos idénticos de funciones Python de producción; se inspeccionaron rutas, modelos, servicios, permisos, paginación, sincronización clínica, configuración y CI. El detector de cuerpos idénticos incluyó funciones de al menos nueve líneas, quitando su docstring. La búsqueda de archivos completamente idénticos, con más de 250 caracteres y excluyendo tests y migraciones, no encontró coincidencias dentro de los directorios inspeccionados.

Este alcance no equivale a haber ejecutado cada flujo de negocio. No se auditó el contenido de la base de producción, no se midió rendimiento bajo carga ni se ejecutó la suite completa PostgreSQL. Las consecuencias futuras se identifican como riesgos; los errores reproducidos se distinguen expresamente. No se modificó código funcional ni datos clínicos.

## Hallazgos prioritarios

### 1 Alta prioridad Validación de dietas anulada

Ubicación: internacion/serializers.py, InternacionSerializer.validate, líneas 136 y 227.

La clase declara dos veces validate. Python conserva la segunda definición. La primera contiene la resolución entre tipo_dieta y dieta_texto: enlaza nombres al catálogo, limpia texto cuando se selecciona un FK y normaliza espacios. Esa lógica no se ejecuta.

Comprobación sin base de datos: el método activo comienza en la línea 227 y validate con diagnostico_ingreso y dieta_texto igual a '  prueba  ' conserva los espacios. La primera definición habría normalizado el texto. Riesgo: dieta de catálogo y texto libre pueden conservar valores contradictorios.

Corrección: un único validate que invoque validadores específicos de dieta, admisión y permisos. Verificar selección de catálogo, texto coincidente, texto nuevo, borrado y actualización parcial.

### 2 Alta prioridad Dos sistemas de internaciones y camas persistentes

Ubicaciones: historias_clinicas/models.py:263, catalogos/models.py:143 y 178, internacion/models.py:7, 21 y 72; api/views.py:2390; turnos/situacion_paciente.py:42.

Coexisten historias_clinicas.Internacion con catalogos.CamaInternacion y AreaInternacion, y el sistema operativo internacion.Internacion con Cama y Sector. Ambos tienen modelos y rutas accesibles. /api/internaciones/ resuelve al ViewSet legacy; /api/internacion/internaciones/ resuelve al operativo. La situación del paciente y su timeline toman la internación operativa como fuente.

El ViewSet legacy está marcado DEPRECATED pero sigue siendo ModelViewSet y conserva acciones de alta. No es un simple alias: mantiene otra tabla y otra representación del episodio. Riesgo: episodios, disponibilidad y estados discordantes entre consumidores. No se comprobó cuántos registros existen en cada tabla.

Corrección: conservar una fuente operativa; inventariar registros y consumidores legacy, mapear identificadores y convertir compatibilidad en un adaptador a la misma fuente antes de retirar tablas. No eliminar modelos sin migración de datos.

### 3 Alta prioridad Error reproducido para enfermería en internaciones legacy

Ubicación: api/views.py:2390, InternacionViewSet.get_queryset.

La rama ENFERMERIA ejecuta queryset.filter(activo=True), pero historias_clinicas.Internacion utiliza estado y no tiene activo. El ORM genera FieldError. Se reprodujo construyendo el filtro, sin ejecutar consultas.

Consecuencia: el acceso de enfermería a ese endpoint falla en lugar de listar internaciones activas. Corrección inmediata: usar el campo del modelo legacy mientras se completa la convergencia del hallazgo 2.

### 4 Prioridad media Servicios web repetidos con contratos diferentes

Ubicaciones: frontend/src/services/api.ts, apiService.ts y pacientes.ts; frontend/src/components/PatientIntegratedView.tsx:58; frontend/src/pages/Pacientes.tsx:33.

api.ts y apiService.ts implementan por separado operaciones de pacientes, médicos, turnos y otras entidades. pacientes.ts agrega wrappers y otra función getPacientes. Hay consumidores de ambas familias, incluso dentro del mismo componente.

Diferencias concretas: updatePaciente usa PUT mediante fetch en api.ts y PATCH mediante axios en apiService.ts. getPacientes devuelve un sobre paginado en una familia y extrae solamente results en otra. getMedicos obtiene una página en api.ts y recorre todas en apiService.ts. Esto obliga al consumidor a conocer qué variante importa y puede provocar reemplazos incompletos, listas truncadas y errores distintos ante la misma operación.

Corrección: servicios por dominio con nombres y tipos explícitos para listar páginas, buscar y actualizar parcialmente. Migrar consumidores y dejar reexportaciones temporales; evitar mantener implementaciones paralelas.

### 5 Prioridad media El manejo de errores de pacientes pierde información

Ubicaciones: frontend/src/services/api.ts, createPaciente/updatePaciente; frontend/src/services/pacientes.ts, create/update.

Las operaciones fetch arrojan un Error genérico con estado HTTP, sin adjuntar response ni el detalle JSON. El wrapper intenta reconocer DNI duplicado mediante error.response.status y el texto del servidor. En esa ruta la información que necesita ya se descartó.

Consecuencia: el tratamiento específico de DNI duplicado no puede funcionar como está escrito para esos errores de respuesta. Corrección: conservar un único error estructurado con status, código y errores de campo; no deducir reglas de negocio a partir de mensajes traducidos.

### 6 Prioridad media Resolución de URL y transporte duplicados

Ubicaciones: frontend/src/services/apiBaseUrl.ts; frontend/src/services/apiClient.ts; frontend/src/utils/csrf.ts; frontend/src/contexts/DataContext.tsx:208.

Existe un resolvedor para LAN y configuración centralizada, pero DataContext vuelve a construir API_BASE directamente desde la variable de entorno y usa fetch propio. Su fallback es localhost aunque el resolvedor central puede usar la IP LAN. Además, fetchWithCSRF obtiene el token desde auth/csrf-token y admite el valor del JSON; el interceptor axios intenta obtener la cookie desde la raíz del API.

Riesgo: una pantalla puede funcionar y otra fallar desde otra máquina o ante ausencia inicial de la cookie. Corrección: usar el mismo resolvedor y transporte en DataContext y servicios; unificar bootstrap CSRF y errores. Mantener diferencias de autenticación móvil cuando correspondan a su contrato.

### 7 Prioridad media Paginación y almacenamiento remoto con varias políticas

Ubicaciones: frontend/src/contexts/DataContext.tsx:230; frontend/src/hooks/useApiQueries.ts:15; frontend/src/services/apiService.ts:62; core/pagination.py.

DataContext recorre páginas y mantiene arrays propios; React Query mantiene otra caché. Algunos servicios recorren todas las páginas, otros descartan next. usePacientesQuery pide 1.000 registros y devuelve results sin continuar; el backend limita a 1.000 por página. useTurnosQuery usa la primera página con el tamaño predeterminado de 20. Los nombres no explicitan esos límites.

Riesgo: listados incompletos al superar el límite y datos distintos entre pantallas. La presencia de dos mecanismos de caché requiere coordinar invalidaciones; no implica que cada montaje produzca solicitudes dobles.

Corrección: helpers comunes para paginación; consultas con filtros y páginas explícitas; React Query como almacenamiento remoto compartido donde se adopte. DataContext puede conservar sesión y estado de interfaz.

### 8 Prioridad media Proyección clínica que no limpia valores anteriores

Ubicación: historias_clinicas/services.py:76, sync_consulta_hc_desde_ambulatoria.

La sincronización copia el diagnóstico solo si dx es verdadero y las notas solo si notas es verdadero. Si se borran los diagnósticos o el contenido que forma las notas en ConsultaAmbulatoria, este método no borra el valor previo en Consulta HC. Esto surge del flujo del método; no se ejecutó una reproducción persistente con PostgreSQL.

La duplicación documental tiene una finalidad explícita: Consulta HC vincula archivos y pedidos. El problema es que la proyección no expresa correctamente todos los cambios de su fuente.

Corrección: definir la propiedad de cada campo y sincronizar borrados de manera explícita, protegiendo contenido que pudiera pertenecer al documento de destino. Verificar edición, borrado y reintentos.

## Duplicaciones adicionales verificadas

### 9 ViewSets antiguos junto a los activos

api/views.py conserva PacienteViewSet, MedicoViewSet, EspecialidadViewSet, ConsultaViewSet, TurnoViewSet, RecursoViewSet y AtencionViewSet. api/urls.py registra las versiones de las aplicaciones específicas para esos recursos. El resolvedor confirmó turnos.views.TurnoViewSet para /api/turnos/.

En el TurnoViewSet antiguo hay dos update, líneas 1208 y 1439: la segunda anula la primera. No atribuir su comportamiento a la ruta activa. El problema principal es el código muerto o de compatibilidad que puede recibir cambios por equivocación.

Corrección: verificar imports externos y tests antes de retirar clases; mover helpers compartidos fuera del módulo de vistas. No eliminar api/views.py completo, porque contiene endpoints activos.

### 10 Redefinición de configuración

emr/apps.py define EmrConfig dos veces, líneas 4 y 11, e importa AppConfig dos veces. Las clases actuales son equivalentes, por lo que no se observó un fallo funcional. Mantener una sola evita cambios futuros sobre una definición descartada.

### 11 Siete grupos de funciones con cuerpos idénticos

El detector AST encontró estos grupos, excluyendo docstrings:

- api/permissions.py:56, 78 y 1231: has_permission idénticos en tres clases.
- turnos/notificar_reprogramacion.py:42 y laboratorio/services_envio_informe.py:103: normalización de teléfonos WhatsApp.
- laboratorio/views.py:659 y laboratorio/views_microbiologia.py:287: filter_queryset.
- laboratorio/ctog_pdf.py:83 y laboratorio/proteinograma_pdf.py:91: helper de celda PDF.
- laboratorio/views_microbiologia.py:1070, 1163 y 1316: get_queryset con el mismo cuerpo.
- laboratorio/views_microbiologia.py:1433 y 1587: otro grupo de get_queryset.
- Dos comandos de catálogo: seed_catalogo_solicitud_papel.py:79 y reparar_paneles_iaca.py:94, _referencia_defaults.

Corrección: helpers de teléfonos y PDF compartidos; mixins o funciones de alcance para queryset y permisos cuando expresen la misma política. Los métodos que usan self pueden depender de atributos distintos: revisar el contexto de cada clase antes de fusionarlos. Igualdad textual no demuestra por sí sola redundancia funcional.

### 12 Rutas alternativas y permisos distribuidos

api/urls.py expone lab y laboratorio para varios ViewSets; centros-fisicos y tipos-atencion tienen rutas directas y bajo catalogos. Reutilizan las mismas clases, por lo que no duplican necesariamente lógica ni tablas. Sin embargo, aumentan los contratos que deben mantenerse y comprobarse.

usuarios/roles.py ya centraliza conjuntos de roles. La web mantiene sus equivalentes y existen comprobaciones locales de rol y administración con propósitos distintos. No se confirmó una vulneración por ello. Conviene expresar capacidades en un contrato común y comprobar paridad entre backend y clientes; no convertir todos los permisos diferentes en una regla universal.

## Comprobaciones ejecutadas

- Django manage.py check con SQLite en memoria: correcto, sin incidencias.
- TypeScript web, tsc --noEmit: correcto.
- TypeScript móvil, npm run typecheck: correcto.
- Pruebas móviles, npm test: 14 aprobadas.
- Lint móvil: 10 errores y 14 advertencias. Incluye dependencias de memoización incompatibles con React Compiler y escritura de refs durante render en mobile/src/lib/useLiveRefresh.ts:30 y 32. Es una deuda existente, separada de las duplicaciones.
- Análisis AST del backend: sin errores de sintaxis en los archivos inspeccionados; tres nombres redefinidos dentro del mismo ámbito y siete grupos de funciones con cuerpos idénticos.
- Reproducciones sin base de datos: validate activo en línea 227, dieta sin normalizar y FieldError por activo en internación legacy.
- Pruebas web completas: 104 suites y 571 pruebas aprobadas (136,651 segundos). Hay advertencias de React Router y mensajes de consola de tests; la ejecución finalizó con código 0.

## Orden recomendado de corrección

1. Recuperar validación de dieta y corregir filtro legacy de enfermería con pruebas de regresión focales.
2. Definir y consolidar fuente única para internación y camas, con inventario y migración de datos legacy.
3. Unificar servicios de pacientes, manejo de errores, transporte y paginación; migrar consumidores gradualmente.
4. Corregir borrados en la proyección clínica y establecer propiedad de campos.
5. Retirar ViewSets sin consumidores y EmrConfig repetido; extraer helpers realmente comunes.
6. Normalizar caché e invalidaciones, reducir aliases después de medir sus consumidores y corregir lint móvil.
7. Añadir detección de redefiniciones al CI y cobertura con PostgreSQL para los invariantes de admisión, camas y sincronización.

Criterio de finalización: cada dato clínico tiene una fuente operativa definida; todos los endpoints y clientes que lo modifican usan las mismas reglas; los aliases restantes son adaptadores documentados; las listas indican su política de paginación; los errores conservan estructura; los checks y regresiones relevantes pasan.

## Estado de corrección (9 de diciembre de 2026)

Cambios locales, sin despliegue ni migraciones en producción. Los hallazgos originales de arriba se conservan sin editar; esta sección registra qué se hizo, con qué evidencia y qué queda pendiente.

### 1 Dietas — resuelto

`InternacionSerializer` tiene un único `validate` que llama, en orden, a `_validar_cama`, `_validar_situacion_paciente`, `_validar_diagnostico`, `_validar_permiso_hc_ingreso` y `_resolver_dieta`, con los mensajes originales. Resolución de dieta: si no se envía ninguna clave de dieta, no se cambia nada; un FK no nulo limpia el texto; un FK nulo sin texto solo desvincula, sin volver a vincular a partir del texto guardado; un texto con contenido se normaliza y, si coincide (sin distinguir mayúsculas) con un `TipoDieta` activo, se vincula al FK y el texto queda vacío; un texto vacío solo limpia el texto. Tests: `internacion/tests/test_tipos_dieta.py`. El test `vincula_fk`, que fallaba en HEAD, ahora pasa.

Cambio de comportamiento esperado: un texto libre que coincide con el catálogo ahora queda vinculado al FK, como pretendía la primera definición.

### 2 Internaciones y camas duplicadas — parcial; la unificación depende de los datos

- Fuente operativa: `internacion.Internacion` + `Cama`/`Sector`. La usan `Atencion.internacion`, la situación del paciente, las evoluciones, el timeline y todas las pantallas web. El sistema legacy (`historias_clinicas.Internacion` + `catalogos.CamaInternacion`/`AreaInternacion`) no tiene FKs entrantes ni consumidores web o móviles. Los métodos legacy de `api.ts` no se usan. `pacientes/eliminacion.py` bloquea el borrado por ambas relaciones.
- No se borraron tablas, rutas ni campos, y no se inventó ninguna equivalencia entre `CamaInternacion` y `Cama`.
- Invariantes protegidos en la fuente operativa:
  - Admisión: lock del paciente y de la cama dentro de `transaction.atomic`, con revalidación.
  - Numeración: `pg_advisory_xact_lock` para `numero_internacion`. Se descubrió una carrera preexistente: dos admisiones simultáneas colisionaban en el número único y devolvían 500.
  - Alta: lock de la internación y revalidación de `activo`.
  - Traslado: locks en orden internación → camas (por pk).
  - Alta legacy: `dar_alta` con lock y revalidación.
- Tests de concurrencia con PostgreSQL (`internacion/tests/test_concurrencia_pg.py`, 5 tests): misma cama, numeración, reintento del mismo paciente, doble alta y dos traslados a la misma cama. Fallaban contra HEAD y pasan con el cambio.
- Preparado, NO ejecutado:
  - `scripts/internacion/precheck_unicidad_internacion.sql`: conteos de solo lectura. En local dio 0 conflictos.
  - `scripts/internacion/apply_unicidad_internacion.sql`: índices únicos parciales `CONCURRENTLY` (una internación activa por cama y otra por paciente).
  - Condiciones para aplicar el segundo: backup, precheck en 0 en producción, ejecución fuera de transacción y luego reflejarlo en Django con `SeparateDatabaseAndState`.
  - Nota: `.gitignore` ignora `*.sql`, así que hay que versionarlos con `git add -f`.
- Pendiente: contar registros legacy en producción y decidir entre retirar `/api/internaciones/` o convertirlo en adaptador.
- ~~Riesgo residual: deadlock entre intercambio de camas y alta.~~ Resuelto en la segunda etapa (ver «Segunda etapa»).

### 3 Enfermería en internaciones legacy — resuelto

`filter(estado='ACTIVA')` reemplaza a `activo=True`. Test: `api/tests/test_internaciones_legacy_api.py` (lista solo activas, el detalle de un alta da 404 y admin ve todo). Contra el código original fallaba con `FieldError`.

### 4 Servicios web repetidos — parcial, con adaptadores

- `api.ts` `createPaciente`/`deletePaciente` delegan en las versiones axios canónicas de `apiService.ts`.
- `updatePaciente` de `api.ts` sigue con PUT a propósito (reemplazo completo, documentado); las pantallas usan el PATCH de `apiService.ts`.
- Exports sin consumidores marcados `@deprecated` con su límite real: `apiService.getPacientes` (primera página), `pacientes.ts getPacientes` (sobre crudo) y los hooks de `useApiQueries`.
- No se cambió ningún método entre PUT y PATCH ni ninguna firma pública.

### 5 Errores de pacientes — resuelto

- `services/httpError.ts`: `ApiHttpError` con `status`, `code` y `fieldErrors`, más `getApiErrorInfo` e `isDniValidationError` (400 con error en `dni`).
- Los `fetch` de `api.ts` lanzan errores estructurados sin cambiar el texto visible. En las acciones de turno no se expone `response` (`exposeResponse: false`) para que `getSafeClinicalActionMessage` no reemplace el texto del servidor.
- `pacientes.ts` detecta DNI duplicado por estado y campo, no por el texto del mensaje.

Cambio esperado: en los diálogos LIMS que crean pacientes ahora se muestra el error de validación real (p. ej. DNI) en vez del mensaje genérico, y un 401 en esa alta redirige a login como el resto de las llamadas axios.

### 6 URL y transporte — resuelto

- `DataContext` usa `apiClient`, con la base resuelta en vivo para LAN o producción y CSRF, junto con `fetchAllPages` (límite de 50 páginas con aviso). Ya no reconstruye `API_BASE` con fallback a localhost.
- `utils/csrf.ts ensureCSRFToken` es el bootstrap único para axios y `fetchWithCSRF`. Orden: cookie, luego `/auth/csrf-token/`, y por último el GET a la raíz histórico. Nunca lanza.
- `fetchWithCSRF` no fuerza JSON con `FormData`.
- Se conservan las cookies y `withCredentials`, y los 403 no cierran la sesión.

Cambio esperado: un 401 en las cargas de `DataContext` ahora redirige a login, igual que cualquier llamada axios. Antes se registraba en silencio.

### 7 Paginación y caché — parcial

- `services/pagination.ts` (`fetchPage`, `fetchAllPages` con `truncated`, `fetchAllItems`, `toApiRelativeUrl`) reemplaza los bucles duplicados de `apiService.ts`.
- Dejaron de truncar en 20 las listas acotadas:
  - camas (tablero UCO/UCE), sectores e internaciones en `apiService.ts` e `internacion.ts`;
  - archivos por paciente, consulta y atención.
- Pacientes y turnos globales siguen con paginación o búsqueda remota por pantalla; no se cargó la base entera.
- `useApiQueries` (sin consumidores) quedó documentado: polling propio y una sola página. No se adoptó para no duplicar el polling con `DataContext`/`useLiveRefresh`.
- Pendiente: una política de caché común con React Query, que requiere migrar pantallas una por una.

### 8 Proyección clínica — resuelto (decisión del usuario: propagar borrados de diagnóstico y notas)

`sync_consulta_hc_desde_ambulatoria(consulta_amb, previo)` "compara y limpia":
- Los serializers toman la foto `proyeccion_previa_ambulatoria` antes de guardar.
- La HC se limpia solo si conserva exactamente el valor que proyectó esa fuente. No toca ediciones directas de la HC, los signos vitales agregados por evolución ni una Consulta HC preexistente; en un alta no se limpia nada.
- Campo omitido: se conserva. `''`/`null`: limpian.
- Un reintento es idempotente.
- Archivos, LIMS y estudios no se tocan.

Tests: `historias_clinicas/tests/test_sync_consulta_ambulatoria.py`.

Impacto aceptado: `laboratorio/orden_cabecera.py` calcula el diagnóstico de la cabecera en vivo. Si se borra el diagnóstico en la ambulatoria, las órdenes LIMS ya existentes ligadas a esa consulta muestran el diagnóstico de respaldo (la lista de diagnósticos o los antecedentes).

### 9 ViewSets antiguos — parcial

- Los siete ViewSets legacy de `api/views.py` no están enrutados y no tienen imports externos, patches ni subclases.
- Se quitó el primer `TurnoViewSet.update`, que estaba anulado por el segundo: comportamiento idéntico.
- Se agregó al `TurnoViewSet` el docstring de legacy con la clase activa, como ya tenía `AtencionViewSet`.
- No se borraron clases; retirarlas es un paso aparte.

### 10 EmrConfig repetido — resuelto

Queda una sola definición.

### 11 Cuerpos idénticos — evaluado caso por caso

- Extraídos (misma semántica, funciones puras o mismos atributos):
  - `has_permission` de los 3 permisos de catálogo LIMS pasó a `_LimsCatalogoLecturaEscrituraPermission`; las subclases conservan nombre y roles.
  - Teléfono WhatsApp en `core/telefonos.py`, con alias `_normalize_whatsapp_phone` en ambos módulos.
  - Celda y escape PDF en `laboratorio/informe_pdf_celdas.py`, con alias `_celda`/`_escape`.
- No fusionados:
  - `filter_queryset` del listado LIMS: cada clase usa otro `_busqueda_listado_rapida`.
  - `get_queryset` de microbiología: son políticas de acceso de recursos distintos que pueden divergir.
  - `_referencia_defaults` de los comandos de seed y reparación de catálogo, por la regla de compatibilidad con base viva.

### 12 Rutas alternativas — sin cambios

`lab/` y `laboratorio/` ya registran las mismas clases (delegación). Se mantienen ambos contratos.

### Lint móvil y CI

- Lint móvil: de 10 errores y 14 advertencias a 0 errores y 13 advertencias, sin desactivar reglas.
  - `useLiveRefresh` actualiza los refs en un efecto.
  - Las dependencias de los callbacks usan `rol` en vez de `user?.rol`.
  - `now` en Home pasa a estado, como en las otras pantallas.
  - En `lab/nueva`, el catálogo se carga al entrar al paso de ítems.
  - En `reservar`, el reset de horarios se hace con el patrón de React para ajustar estado cuando cambia una entrada.
  - No se tocaron APIs de Expo.
- CI: `scripts/check_redefiniciones.py` (solo stdlib, AST) se agregó a `.github/workflows/smoke.yml` y a `scripts/smoke_local.sh`.

### Verificación ejecutada

- `manage.py check`: sin incidencias.
- Backend con SQLite, apps `laboratorio`, `turnos`, `internacion`, `historias_clinicas`, `api`, `pacientes` y `catalogos`: mismos 103 fallos o errores que en HEAD (worktree aparte, misma orden). Ninguno es nuevo y uno quedó corregido (dieta).
  - Ejemplos de fallos preexistentes: fixtures con `obra_social` como texto, configuración docker/nginx, conclusiones de hemograma, import ICPL.
- Backend con PostgreSQL local (`test_*` aislada): 142 aprobados. Incluye concurrencia de internación, legacy, dieta, proyección HC, consulta ambulatoria, notificación de turnos y envío de informes.
- Web:
  - `tsc --noEmit`: correcto.
  - Jest: 105 suites y 586 tests (571 de base más 15 nuevos en `services/httpTransport.test.ts`).
  - Un timeout de `PacienteAgendaSelect` bajo carga pasó al correrlo aislado.
- Móvil: typecheck correcto y 14 tests aprobados.

## Segunda etapa (9 de diciembre de 2026, tarde)

Sin despliegue, sin migraciones y sin tocar la base de producción.

### Deadlock entre traslados y altas — resuelto

Causa reproducida en PostgreSQL: el intercambio bloqueaba su internación y las dos camas y recién al final escribía la internación de la cama destino; el alta bloqueaba esa internación y luego escribía su cama. Cada una esperaba a la otra. También dos intercambios del mismo par en sentidos opuestos.

Corrección (`internacion/views.py`, `mover_cama`): un único orden de bloqueo para todas las operaciones de cama, primero las internaciones involucradas (por pk) y después las camas (por pk). El intercambio identifica al ocupante de la cama destino, lo bloquea antes que las camas, revalida tras bloquear y, si el ocupante cambió en el medio, reintenta hasta 3 veces (luego 409). La edición con cambio de cama (`InternacionSerializer.update`) bloquea ambas camas en el mismo orden.

Tests (`internacion/tests/test_concurrencia_pg.py`): entrelazado forzado intercambio + alta del ocupante, e intercambios opuestos. Ambos fallaban con `deadlock detected` antes del cambio; pasan después, en 3 repeticiones.

### Scripts SQL — el índice único rompía los intercambios

`apply_unicidad_internacion.sql` (preparado en la primera etapa) era incompatible con el código: el intercambio dejaba por un instante dos internaciones activas en la misma cama y el índice parcial (no diferible) lo rechazaba con 500. Reproducido en test aplicando el script real. El intercambio ahora desactiva transitoriamente al ocupante dentro de la transacción, así nunca hay dos activas en la misma cama.

Además: el script ya no usa `IF NOT EXISTS` (un índice INVALID previo se daba por bueno en silencio); se agregaron `verify_`, `rollback_`, `auditoria_readonly_internacion.sql` y `PROCEDIMIENTO_SQL_INTERNACION.md`. Los tests aplican, verifican, revierten y re-aplican los scripts reales. Orden obligatorio: desplegar el código antes de crear los índices.

La auditoría de solo lectura, corrida sobre la base **local**, ya muestra casos a revisar en producción: 11 atenciones abiertas de internaciones dadas de alta, 7 altas sin diagnóstico de egreso (anteriores a su obligatoriedad), 4 grupos de DNI iguales al normalizar y 21 grupos de pacientes con igual nombre y fecha de nacimiento.

### Clasificación de los fallos preexistentes de la suite SQLite

Corrida completa de `laboratorio turnos internacion historias_clinicas api pacientes catalogos` con SQLite: 104 fallos o errores en la copia de trabajo y 104 en `HEAD`. Diferencias: el test de dieta (corregido) y un test inestable. Ninguno es atribuible a los cambios de esta auditoría.

| Categoría | Cant. | Detalle |
|-----------|------:|---------|
| Error real del sistema | 1 visible + 1 oculto | `ProcedimientoCatalogoPermission` y `CirugiaCatalogoPermission`: el commit `6966f87` reemplazó `secretaria` por `secretaria_lab` en vez de agregarlo; la secretaría institucional no puede leer los catálogos de procedimientos y cirugías que usa al programar turnos (documentado como permitido). Oculto: `LimsMicrobiologiaPermission` restringe a `secretaria_lab` a lectura (no crea, inicia, cancela ni imprime etiquetas micro), contra la regla documentada; su test falla antes, en el alta. **No corregidos**: zona de permisos, requiere decisión. |
| Pruebas desactualizadas por reglas nuevas e intencionales | 77 | `material_pedido` obligatorio (21), `fecha_programada_toma` obligatoria (24), muestra obligatoria por examen (5), `obra_social` ahora es FK (13), reglas del paciente en turnos y cobertura (3), nombres en mayúsculas (2), lectura amplia del médico y visibilidad de `secretaria_lab` (3), recepción automática al cargar con tubo TOMADA (1), orina permitida en guardia (2), grado de anemia en la conclusión del hemograma (3). |
| Errores de las propias pruebas | 20 | ICPL usa `SimpleTestCase` con base (7), médico crea micro por endpoint que ya no le corresponde (2), lookup sin autenticar (1), código de tubo buscado en bytes del PDF (1), `TipoContenedor` duplicado con el sembrado (1), dependencia de seed ENA (1), `NameError` `pan_art` (1), caché de `user.profile` (1), desvalidar sobre orden finalizada (1). A confirmar con laboratorio: orden del panel hemograma (1), `admite_examen_orina` en la respuesta PATCH (1), validar con muestra recibida y sincronización a `LISTO_PARA_VALIDAR` (2). |
| Datos de catálogo | 1 | `ELP_AG` sin rango de referencia en el seed. |
| Configuración | 2 | `docker-compose.yml` con valor sin comillas (YAML equivalente) y `alias` de archivos públicos fijos en el ejemplo nginx (APK y páginas legales; `/media/` sigue denegado). |
| Incompatibilidad SQLite | 2 | Carga de hemograma: el schema editor de SQLite no funciona con FK activas dentro de `atomic`. |
| Inestable (depende del orden) | 1 | `test_validar_ok_tras_cancelar_tubo_pendiente_sin_quitar_examen`: pasa solo y con su archivo; falla tras otros archivos (orden queda `EN_PROCESO`). Merece investigación: podría ser una sincronización de estado no determinista. |

Conflictos documentación ↔ código detectados (gana el código, se reporta): `DOC_FLUJOS_LIMS.md` y `DOC_REGLAS_NEGOCIO.md` siguen diciendo que cargar con muestra exige RECIBIDA (el código recepciona automáticamente una TOMADA); el docstring de `LimsMicrobiologiaPermission` dice que el médico crea estudios (el código lo deriva a `pedidos-completos`). Revisión clínica sugerida: `conclusion_hemograma.py` clasifica Hb 7–<10 como anemia moderada; la OMS usa < 8 g/dL como severa.

### Verificación de la segunda etapa

Ver el informe final de la rama `auditoria/2026-12-09-estabilidad`. Pruebas manuales: `docs/PRUEBAS_MANUALES_AUDITORIA_2026-12-09.md`.

