# Pruebas funcionales manuales — auditoría 9 de diciembre de 2026

Cubren los cambios de la rama `auditoria/2026-12-09-estabilidad`. Ejecutarlas en el entorno local (`http://localhost:3000`, `docs/dev-start.md`) con **pacientes de prueba**, nunca con pacientes reales. En producción solo se repiten las marcadas «Post-deploy», después de desplegar y con pacientes de prueba dados de alta al terminar.

Cada prueba: anotar OK / Falla y, si falla, la captura y la hora.

Usuarios necesarios: `admin`, un `medico`, `enfermeria`, `secretaria` (institucional), `secretaria_lab`, `laboratorio`, `bioquimico` y un `paciente` vinculado (app móvil).

## 1. Internación (prioridad alta)

Preparar: un sector con 3 camas libres (A, B, C) y tres pacientes de prueba (P1, P2, P3).

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 1.1 | Médico interna P1 en cama A con diagnóstico de ingreso. | Se crea con número `INT-AAAAMMDD-NNN`; cama A pasa a Ocupada. |
| 1.2 | Intentar internar P2 en cama A. | Error claro de cama ocupada; no se crea nada. |
| 1.3 | Intentar internar P1 otra vez (cama B). | Error «el paciente ya está internado en la cama A». |
| 1.4 | Internar P2 en cama B. Desde P1, «Mover de cama» a B (ocupada). | Intercambio: P1 queda en B, P2 en A; ambas camas Ocupadas; número de internación de cada uno sin cambios. Post-deploy. |
| 1.5 | Repetir 1.4 en sentido inverso (desde P2 hacia la cama de P1). | Vuelven a la posición original. Post-deploy. |
| 1.6 | Mover P1 a la cama C (libre). | P1 en C; su cama anterior queda Disponible; C Ocupada. Post-deploy. |
| 1.7 | Mover P1 a una cama en Limpieza o Mantenimiento. | Error con el estado de la cama; P1 no se mueve. |
| 1.8 | Mover P1 a una cama retirada de uso (admin la retira antes). | Error «La cama destino está retirada de uso». |
| 1.9 | Dar de alta a P2 escribiendo diagnóstico de egreso. | Internación inactiva; su cama pasa a Limpieza; el diagnóstico de egreso aparece como problema principal del paciente. |
| 1.10 | Volver a pulsar «Alta» sobre P2 (otra pestaña abierta antes del alta). | «Esta internación ya fue dada de alta»; nada cambia. |
| 1.11 | Alta de un paciente sin diagnóstico de ingreso ni de egreso. | Error pidiendo diagnóstico de egreso. |
| 1.12 | **Concurrencia (dos navegadores):** usuario 1 abre el intercambio P1↔P3; usuario 2 da el alta de P3. Pulsar ambos lo más simultáneo posible. Repetir 3 veces. | Nunca un error 500 ni «deadlock». O se intercambian y luego se da el alta, o el alta gana y el intercambio responde «La cama destino no está disponible. Estado: LIMPIEZA». Tablero de camas coherente. Post-deploy. |
| 1.13 | **Concurrencia:** dos usuarios intercambian el mismo par de camas en sentidos opuestos a la vez. | Ningún error 500; cada paciente queda en una sola cama y ambas Ocupadas. |
| 1.14 | Editar internación: cambiar la cama desde el formulario de edición (si la pantalla lo permite). | Igual que traslado: cama vieja Disponible, nueva Ocupada. |

### Dieta

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 1.20 | Elegir una dieta del catálogo. | Se guarda la dieta de catálogo; el texto libre queda vacío. |
| 1.21 | Escribir a mano el nombre exacto de una dieta del catálogo, con espacios y otras mayúsculas («  hiposódica  »). | Queda vinculada a la dieta de catálogo (cambio esperado de esta auditoría). |
| 1.22 | Escribir una dieta que no está en el catálogo. | Se guarda como texto libre, sin espacios sobrantes. |
| 1.23 | Borrar la dieta (catálogo vacío y texto vacío). | La internación queda sin dieta; no reaparece la anterior. |
| 1.24 | Editar otro campo (alergias) sin tocar la dieta. | La dieta no cambia. |

### Enfermería y vistas legacy

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 1.30 | Con `enfermeria`, abrir Internación y el tablero de camas. | Lista sin errores; solo lectura según su rol. |
| 1.31 | Con `enfermeria`, `GET /api/internaciones/` (legacy) desde el navegador o con la sesión. | Responde 200 con la lista (antes daba error 500). |

## 2. Pacientes (prioridad alta)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 2.1 | Alta de paciente con DNI nuevo. | Se crea. |
| 2.2 | Alta con un DNI ya existente desde la pantalla Pacientes. | Mensaje claro de DNI duplicado (no un error genérico). |
| 2.3 | Alta con DNI duplicado desde un diálogo de LIMS que crea pacientes. | Se muestra el error real de DNI (cambio esperado). |
| 2.4 | Editar teléfono y obra social de un paciente. | Se guardan solo esos campos; el resto queda igual. |
| 2.5 | Lista de pacientes: paginar y buscar por apellido y DNI. | Resultados correctos; sin listas cortadas en 20. |
| 2.6 | Eliminar un paciente de prueba con internación. | Bloqueado con mensaje. |

## 3. Sesión, conexión y listados (prioridad media)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 3.1 | Login, recargar la página, logout. | Funciona; tras logout, la recarga vuelve a login. |
| 3.2 | Abrir la web desde otra PC de la red local (IP LAN). | Carga y opera igual que en localhost (antes algunas pantallas apuntaban a localhost). |
| 3.3 | Borrar cookies, entrar y guardar algo de inmediato (p. ej. editar un paciente). | Guarda sin error CSRF. |
| 3.4 | Dejar expirar la sesión (o cerrar sesión en otra pestaña) y navegar. | Redirige a login (cambio esperado: antes algunas cargas fallaban en silencio). |
| 3.5 | Usuario sin permiso abre una pantalla restringida. | Mensaje de permiso; no se cierra la sesión. |
| 3.6 | Tablero de camas con más de 20 camas (o sectores con muchas camas). | Se ven todas. |
| 3.7 | Archivos de un paciente con más de 20 archivos. | Se ven todos. |
| 3.8 | Subir un archivo a un paciente. | Se sube; no hay error de formato. |

## 4. Consulta ambulatoria e historia clínica (prioridad media)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 4.1 | Médico registra consulta ambulatoria con diagnóstico y notas. | La historia clínica muestra diagnóstico y notas. |
| 4.2 | Editar la consulta y borrar el diagnóstico. | En la historia clínica el diagnóstico se borra (cambio esperado). |
| 4.3 | Editar la historia clínica directamente y luego editar otro campo de la ambulatoria. | La edición directa de la HC se conserva. |
| 4.4 | Pedido de laboratorio ligado a esa consulta después de 4.2. | La cabecera de la orden muestra el diagnóstico de respaldo (lista de diagnósticos o antecedentes). |

## 5. Notificaciones y PDFs (prioridad media)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 5.1 | Reprogramar un turno de paciente con teléfono `0280 15 1234567`. | Enlace/aviso de WhatsApp con número `54…` correcto. |
| 5.2 | Enviar por WhatsApp un informe de laboratorio finalizado. | Mismo formato de número; el enlace abre el informe. |
| 5.3 | Imprimir PDF de curva de tolerancia (CTOG) y de proteinograma. | Tablas y textos iguales a antes, con acentos y símbolos (`<`, `&`) correctos. |

## 6. Permisos de catálogos (prioridad alta, hallazgo sin corregir)

| # | Prueba | Resultado esperado hoy |
|---|--------|------------------------|
| 6.1 | Con `secretaria` institucional, programar un turno de PROCEDIMIENTO o CIRUGÍA y abrir el selector de procedimiento. | **Probable falla**: el catálogo no carga (403). Confirma el hallazgo de regresión; anotar el resultado antes de decidir la corrección. |
| 6.2 | Mismo paso con `medico` y con `admin`. | Carga normalmente. |

## 7. App móvil (prioridad media)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 7.1 | Paciente: Inicio, Turnos, Estudios. | Cargan y se actualizan al volver a la pantalla. |
| 7.2 | Paciente: reservar turno; cambiar de médico y de fecha varias veces. | Los horarios se vacían y se recargan con cada cambio; no aparece un horario del médico anterior. |
| 7.3 | Paciente: reprogramar una consulta con más de 48 h. | Permitido una vez; la segunda vez, bloqueado con mensaje. |
| 7.4 | Personal de laboratorio: nueva orden; elegir paciente, contexto, avanzar a ítems, volver y cambiar contexto. | El catálogo de ítems corresponde al contexto elegido cada vez. |
| 7.5 | Detalle de un turno. | Se ve sin errores. |

## 8. Auditoría SQL de solo lectura (antes de cualquier índice)

| # | Prueba | Resultado esperado |
|---|--------|--------------------|
| 8.1 | Correr `scripts/internacion/auditoria_readonly_internacion.sql` en producción según `scripts/internacion/PROCEDIMIENTO_SQL_INTERNACION.md`, paso A. | Termina con `ROLLBACK`, `solo_lectura = on`. Guardar el archivo y revisar las secciones 1b, 2 y 3. |
