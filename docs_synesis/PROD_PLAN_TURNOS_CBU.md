# Plan de publicación: turnos con transferencia CBU y caja de recepción

Estado al miércoles 23 de diciembre de 2026. **Nada de esto está subido ni publicado.**

## Qué se publica

- Rama `codex/turnos-cbu`: 11 commits que no están en `origin/master`.
- Se une con `origin/master` sin conflictos (simulado, sin modificar nada).
- 9 migraciones nuevas, todas de la app móvil (`movil` 0006 a 0014). Crean tablas y columnas; no modifican órdenes, resultados ni historias.
- Incluye además el aviso de asistencia del día anterior, que tampoco está en `master`.
- El servidor va a recibir todo lo que tenga `master` y todavía no esté desplegado. **No pude ver qué versión está en producción** (la llave SSH no está cargada).

## Lo que queda apagado

| Interruptor (`.env.server`) | Efecto | Al publicar |
|---|---|---|
| `MOBILE_PAGO_RESERVA_ENABLED` | La app pide transferencia para reservar | apagado |
| `CAJA_PRESENCIAL_ENABLED` | Botones de caja en recepción | apagado |

Con los dos apagados, la reserva desde la app sigue como hoy.

## Pasos

Cada uno se autoriza por separado.

| # | Paso | Tiempo | Corte |
|---|---|---|---|
| 1 | Subir la rama y unirla a `master` (pull request) | 10 min | no |
| 2 | `estado`: ver qué versión está publicada | 1 min | no |
| 3 | `preparar`: backup de la base y armado del backend | unos 2 min | no |
| 4 | `migrar` | 1 a 2 min | no |
| 5 | `build-web` | 30 a 90 min | no, el sistema sigue en uso |
| 6 | `activar` | alrededor de 1 min | **sí** |

Los pasos 2 a 6 son `bash scripts/deploy_prod_pasos.sh <paso>`. Para volver atrás está `volver` (versión anterior; la base no se toca).

Antes del paso 3, cargar la llave SSH:

```bash
eval "$(ssh-agent -a ~/.ssh/agent/s.emr)" && ssh-add
```

## Prueba en el teléfono

La versión de prueba de la app (`preview`) apunta **al servidor real de la clínica**. Por eso va después de publicar, y todo lo que se reserve con ella son turnos reales. Usar un paciente ficticio y cancelar al terminar.

1. Publicar con los dos interruptores apagados y verificar que la app actual sigue funcionando.
2. Compilar la versión de prueba en Expo (envía el código de la app a Expo).
3. Encender un interruptor por vez, en horario sin atención, con el paciente ficticio.

| Qué tocar | Qué debería verse |
|---|---|
| Reservar una consulta | Pide transferencia y muestra los datos CBU del médico |
| Subir un comprobante | Queda «en revisión» |
| Aprobarlo desde la clínica | El turno queda confirmado y llega el aviso |
| Cancelar el turno pagado desde la clínica | La app ofrece devolución o reubicación |
| Entrar como médico, en finanzas | Totales del día y del mes, cierres y garantía |

No hacer transferencias de dinero real para la prueba. Si se aprueba un comprobante ficticio queda asentado en la caja; los asientos no se borran, se corrigen con otro.

## Antes de activar pagos

- Cargar CBU y valores de cada profesional, y quién verifica los comprobantes.
- Los recordatorios e insistencias salen con `python manage.py recordatorios_turnos` cada 5 minutos y `MOBILE_PUSH_ENABLED`. No encontré esa tarea programada en los scripts del repositorio; hay que comprobarlo en el servidor.
- Decidir: hoy una cancelación tardía permite devolver la garantía. ¿Está bien?
- La caja de recepción existe solo en la web, no en la app.

## App en Google Play

Compilar `production`, subir a prueba interna y después publicar. Va después de que el servidor tenga las funciones.
