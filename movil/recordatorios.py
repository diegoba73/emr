"""Recordatorios con registro persistente, reintentos y recibos del proveedor.

ACEPTADO/ENTREGADO no significan que el usuario haya leído la notificación.

Tipos:
- CONFIRMAR_TURNO: turnos RESERVADO a más de 1 día (paciente debe confirmar estado).
- ASISTENCIA: turnos CONFIRMADO ~48 hs antes (¿venís?), con adelanto a viernes
  si las 48 hs caen sábado o domingo (p. ej. turno lunes).
- ASISTENCIA_VISPERA: turnos CONFIRMADO sin asistencia confirmada, el día anterior
  (incluso sábado o domingo) entre las 10 y las 21 hs.
- ESTOY_EN_SALA: ~1 h antes del turno (RESERVADO/CONFIRMADO): avisar llegada en sala.

TURNOS-M07a (``movil.avisos_turno``): los turnos PRESENCIAL y PAGADO_APP no reciben
CONFIRMAR_TURNO ni ASISTENCIA (48 hs). Solo un ASISTENCIA_VISPERA el día anterior,
desde las 12:00 (y dentro de la franja de envío), con cuerpo propio de cada tipo:
PRESENCIAL pide responder si asiste; PAGADO_APP solo recuerda y sugiere reagendar
únicamente si M01-M03 aún lo permiten al momento del envío/reintento. El tipo se
recalcula en cada envío y reintento (``vigente``). Legacy y ESTOY_EN_SALA: sin cambios.
"""
from datetime import datetime, time as dtime, timedelta
import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from turnos.models import Turno
from .avisos_turno import (
    TIPO_PAGADO_APP,
    TIPO_PRESENCIAL,
    apertura_aviso,
    clasificar_aviso,
    fin_vispera,
)
from .models import DispositivoPush, RecordatorioTurno
from .politicas_turno import TZ_TURNOS

EXPO_SEND = 'https://exp.host/--/api/v2/push/send'
EXPO_RECEIPTS = 'https://exp.host/--/api/v2/push/getReceipts'

TIPO_ASISTENCIA = RecordatorioTurno.Tipo.ASISTENCIA
TIPO_ASISTENCIA_VISPERA = RecordatorioTurno.Tipo.ASISTENCIA_VISPERA
TIPO_CONFIRMAR = RecordatorioTurno.Tipo.CONFIRMAR_TURNO
TIPO_ESTOY_EN_SALA = RecordatorioTurno.Tipo.ESTOY_EN_SALA

# Horizonte de búsqueda: 48 hs + hasta 2 días de adelanto (domingo→viernes).
_HORIZONTE_ASISTENCIA = timedelta(days=5)
VENTANA_ESTOY_EN_SALA = timedelta(hours=1)
# Franja local de envío del aviso del día anterior.
VISPERA_DESDE = dtime(10, 0)
VISPERA_HASTA = dtime(21, 0)


def headers():
    h = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if settings.EXPO_ACCESS_TOKEN:
        h['Authorization'] = f'Bearer {settings.EXPO_ACCESS_TOKEN}'
    return h


def momento_aviso_asistencia_48h(fecha_hora_inicio):
    """Instante en que el aviso de asistencia queda habilitado.

    Nominal: 48 horas antes del turno.
    Si ese instante cae sábado o domingo (TZ local), se adelanta al viernes
    anterior a la misma hora. Así un turno del lunes no dispara el aviso el
    sábado: se envía el viernes.
    """
    if timezone.is_naive(fecha_hora_inicio):
        inicio = timezone.make_aware(fecha_hora_inicio)
    else:
        inicio = fecha_hora_inicio
    nominal = inicio - timedelta(hours=48)
    local = timezone.localtime(nominal)
    # Monday=0 … Saturday=5, Sunday=6
    if local.weekday() == 5:  # sábado → viernes
        return nominal - timedelta(days=1)
    if local.weekday() == 6:  # domingo → viernes
        return nominal - timedelta(days=2)
    return nominal


def _dispositivos_paciente(user_id, now):
    return DispositivoPush.objects.filter(
        activo=True,
        sesion__user_id=user_id,
        sesion__revocada=False,
        sesion__expira_en__gt=now,
        sesion__user__is_active=True,
    )


def preparar_recordatorios_asistencia(now=None):
    """Push ~48 hs (regla finde→viernes) para CONFIRMADO sin asistencia confirmada."""
    now = now or timezone.now()
    turnos = Turno.objects.filter(
        estado=Turno.Estado.CONFIRMADO,
        fecha_hora_inicio__gt=now,
        fecha_hora_inicio__lte=now + _HORIZONTE_ASISTENCIA,
        asistencia_confirmada_en__isnull=True,
        paciente__user__isnull=False,
    ).select_related('paciente')
    count = 0
    for turno in turnos.iterator():
        if now < momento_aviso_asistencia_48h(turno.fecha_hora_inicio):
            continue
        if clasificar_aviso(turno) is not None:
            continue  # M07a: presencial / pagado por app no reciben el aviso de 48 hs
        for dispositivo in _dispositivos_paciente(turno.paciente.user_id, now):
            _, created = RecordatorioTurno.objects.get_or_create(
                turno=turno,
                dispositivo=dispositivo,
                fecha_turno=turno.fecha_hora_inicio,
                tipo=TIPO_ASISTENCIA,
                defaults={'proximo_intento': now},
            )
            count += created
    return count


def _corresponde_vispera(turno, tipo_aviso, now) -> bool:
    """Condición del aviso del día anterior según el tipo M07a (sin mirar la fecha)."""
    if tipo_aviso is None:  # legacy: sin cambios
        return turno.estado == Turno.Estado.CONFIRMADO and not turno.asistencia_confirmada_en
    if turno.estado not in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO):
        return False
    if now < apertura_aviso(turno.fecha_hora_inicio):
        return False  # nunca antes de las 12:00 del día anterior
    if tipo_aviso == TIPO_PRESENCIAL:
        return (
            not turno.asistencia_confirmada_en
            and not bool(getattr(turno, 'requiere_aceptacion_paciente', False))
        )
    return True  # PAGADO_APP: solo recordatorio


def preparar_recordatorios_asistencia_vispera(now=None):
    """Push el día anterior.

    Legacy: CONFIRMADO sin asistencia confirmada; si el aviso de 48 hs salió hoy
    mismo, no se manda un segundo aviso igual en el día.
    M07a: PRESENCIAL (RESERVADO/CONFIRMADO sin respuesta ni propuesta pendiente) y
    PAGADO_APP, desde las 12:00 del día anterior.
    """
    now = now or timezone.now()
    local = timezone.localtime(now)
    if not VISPERA_DESDE <= local.time() < VISPERA_HASTA:
        return 0
    hoy = local.date()
    inicio_hoy, inicio_manana, fin_manana = (
        timezone.make_aware(datetime.combine(hoy + timedelta(days=d), dtime.min))
        for d in (0, 1, 2)
    )
    turnos = Turno.objects.filter(
        estado__in=[Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO],
        fecha_hora_inicio__gte=inicio_manana,
        fecha_hora_inicio__lt=fin_manana,
        paciente__user__isnull=False,
    ).select_related('paciente')
    count = 0
    for turno in turnos.iterator():
        tipo_aviso = clasificar_aviso(turno)
        if not _corresponde_vispera(turno, tipo_aviso, now):
            continue
        for dispositivo in _dispositivos_paciente(turno.paciente.user_id, now):
            # proximo_intento queda en el momento del envío (los recibos no lo
            # modifican); actualizado_en no sirve porque cambia con cada recibo.
            if tipo_aviso is None and RecordatorioTurno.objects.filter(
                turno=turno,
                dispositivo=dispositivo,
                fecha_turno=turno.fecha_hora_inicio,
                tipo=TIPO_ASISTENCIA,
                estado__in=['PENDIENTE', 'ACEPTADO', 'ENTREGADO'],
                proximo_intento__gte=inicio_hoy,
            ).exists():
                continue
            _, created = RecordatorioTurno.objects.get_or_create(
                turno=turno,
                dispositivo=dispositivo,
                fecha_turno=turno.fecha_hora_inicio,
                tipo=TIPO_ASISTENCIA_VISPERA,
                defaults={'proximo_intento': now},
            )
            count += created
    return count


def preparar_recordatorios_confirmacion(now=None):
    """Push para turnos RESERVADO desde pasado mañana (confirmar estado en la app)."""
    now = now or timezone.now()
    pasado_manana = timezone.localdate() + timedelta(days=2)
    umbral = timezone.make_aware(datetime.combine(pasado_manana, dtime.min))
    turnos = Turno.objects.filter(
        estado=Turno.Estado.RESERVADO,
        fecha_hora_inicio__gte=umbral,
        paciente__user__isnull=False,
    ).select_related('paciente')
    count = 0
    for turno in turnos.iterator():
        if clasificar_aviso(turno) is not None:
            continue  # M07a: presencial / pagado por app no reciben «confirmalo»
        for dispositivo in _dispositivos_paciente(turno.paciente.user_id, now):
            _, created = RecordatorioTurno.objects.get_or_create(
                turno=turno,
                dispositivo=dispositivo,
                fecha_turno=turno.fecha_hora_inicio,
                tipo=TIPO_CONFIRMAR,
                defaults={'proximo_intento': now},
            )
            count += created
    return count


def preparar_recordatorios_estoy_en_sala(now=None):
    """Push ~1 h antes: avisar llegada en sala (RESERVADO o CONFIRMADO)."""
    now = now or timezone.now()
    # Incluye turnos cuyo inicio está entre ahora y ahora+1h (ya entraron en ventana).
    turnos = Turno.objects.filter(
        estado__in=[Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO],
        fecha_hora_inicio__gt=now,
        fecha_hora_inicio__lte=now + VENTANA_ESTOY_EN_SALA,
        paciente__user__isnull=False,
    ).select_related('paciente')
    count = 0
    for turno in turnos.iterator():
        for dispositivo in _dispositivos_paciente(turno.paciente.user_id, now):
            _, created = RecordatorioTurno.objects.get_or_create(
                turno=turno,
                dispositivo=dispositivo,
                fecha_turno=turno.fecha_hora_inicio,
                tipo=TIPO_ESTOY_EN_SALA,
                defaults={'proximo_intento': now},
            )
            count += created
    return count


def preparar_recordatorios(now=None):
    """Prepara todos los tipos de recordatorio. Compatibilidad con el comando periódico."""
    now = now or timezone.now()
    return (
        preparar_recordatorios_asistencia(now)
        + preparar_recordatorios_asistencia_vispera(now)
        + preparar_recordatorios_confirmacion(now)
        + preparar_recordatorios_estoy_en_sala(now)
    )


def vigente(recordatorio, turno, dispositivo, now):
    if not (
        turno.fecha_hora_inicio == recordatorio.fecha_turno
        and turno.fecha_hora_inicio > now
        and turno.paciente_id
        and turno.paciente.user_id == dispositivo.sesion.user_id
        and dispositivo.activo
        and not dispositivo.sesion.revocada
        and dispositivo.sesion.expira_en > now
        and dispositivo.sesion.user.is_active
    ):
        return False
    tipo = getattr(recordatorio, 'tipo', None) or TIPO_ASISTENCIA
    if tipo == TIPO_ESTOY_EN_SALA:
        return turno.estado in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO)
    # M07a: el tipo de aviso se recalcula en cada envío y reintento.
    tipo_aviso = clasificar_aviso(turno)
    if tipo == TIPO_CONFIRMAR:
        return tipo_aviso is None and turno.estado == Turno.Estado.RESERVADO
    if tipo == TIPO_ASISTENCIA_VISPERA:
        # El texto dice «mañana»: un reintento pasada la medianoche ya no vale.
        # M07a: calendario argentino explícito (no depende de TIME_ZONE).
        tz = TZ_TURNOS if tipo_aviso is not None else None
        manana = timezone.localtime(now, tz).date() + timedelta(days=1)
        if timezone.localtime(turno.fecha_hora_inicio, tz).date() != manana:
            return False
        return _corresponde_vispera(turno, tipo_aviso, now)
    if tipo_aviso is not None:
        return False  # ASISTENCIA (48 hs) nunca para presencial / pagado por app
    return (
        turno.estado == Turno.Estado.CONFIRMADO
        and not turno.asistencia_confirmada_en
    )


def _cuerpo_vispera_m07(tipo_aviso, turno, now):
    """Cuerpo del aviso del día anterior para PRESENCIAL / PAGADO_APP (sin PHI)."""
    from .politicas_turno import evaluar_reprogramacion_app, limite_reprogramacion_pagada

    hora = timezone.localtime(turno.fecha_hora_inicio, TZ_TURNOS).strftime('%H:%M')
    base = {'turno_id': turno.pk, 'institucion': settings.MOBILE_INSTITUTION_CODE}
    if tipo_aviso == TIPO_PRESENCIAL:
        return (
            f'Mañana a las {hora} tenés un turno. Abrí la app y contanos si vas a asistir.',
            {**base, 'tipo': 'asistencia_presencial'},
        )
    user = getattr(turno.paciente, 'user', None)
    puede = bool(user) and evaluar_reprogramacion_app(user, turno, ahora=now).puede
    cuerpo = f'Mañana a las {hora} tenés tu turno.'
    if puede:
        limite = timezone.localtime(limite_reprogramacion_pagada(turno.fecha_hora_inicio), TZ_TURNOS)
        cuerpo += (
            ' Si necesitás cambiarlo, podés reagendarlo desde la app hasta el '
            f'{limite.strftime("%d/%m")} a las {limite.strftime("%H:%M")}.'
        )
    return cuerpo, {**base, 'tipo': 'recordatorio_turno', 'puede_reagendar': puede}


def _cuerpo_y_data(recordatorio, turno, now=None):
    tipo = getattr(recordatorio, 'tipo', None) or TIPO_ASISTENCIA
    if tipo == TIPO_ASISTENCIA_VISPERA:
        tipo_aviso = clasificar_aviso(turno)
        if tipo_aviso in (TIPO_PRESENCIAL, TIPO_PAGADO_APP):
            return _cuerpo_vispera_m07(tipo_aviso, turno, now or timezone.now())
    if tipo == TIPO_CONFIRMAR:
        return (
            'Tenés un turno reservado. Abrí la app para confirmarlo. '
            'Si no podés ir, contactá a secretaría para liberar el horario.',
            {
                'turno_id': turno.pk,
                'institucion': settings.MOBILE_INSTITUTION_CODE,
                'tipo': 'confirmar_turno',
            },
        )
    if tipo == TIPO_ESTOY_EN_SALA:
        return (
            'Falta 1 hora para tu turno. Cuando llegues, avisá que estás en la sala '
            'desde la app (Mis turnos → Estoy en sala).',
            {
                'turno_id': turno.pk,
                'institucion': settings.MOBILE_INSTITUTION_CODE,
                'tipo': 'estoy_en_sala',
            },
        )
    if tipo == TIPO_ASISTENCIA_VISPERA:
        hora = timezone.localtime(turno.fecha_hora_inicio).strftime('%H:%M')
        return (
            f'Mañana a las {hora} tenés un turno. Abrí la app para confirmar tu asistencia. '
            'Si no podés ir, contactá a secretaría.',
            {
                'turno_id': turno.pk,
                'institucion': settings.MOBILE_INSTITUTION_CODE,
                'tipo': 'asistencia',
            },
        )
    return (
        'En menos de 48 horas tenés un turno. Abrí la app para confirmar tu asistencia. '
        'Si necesitás cancelar, contactá a secretaría.',
        {
            'turno_id': turno.pk,
            'institucion': settings.MOBILE_INSTITUTION_CODE,
            'tipo': 'asistencia',
        },
    )


def _ttl_segundos(recordatorio, turno, data, now) -> int:
    """TTL del push: nunca más allá del inicio del turno.

    M07a (víspera PRESENCIAL / PAGADO_APP): tampoco pasada la medianoche argentina (el
    texto dice «mañana») y, si ofrece reagendar, tampoco después del límite M01-M03.
    """
    hasta = turno.fecha_hora_inicio
    tipo = getattr(recordatorio, 'tipo', None) or TIPO_ASISTENCIA
    if tipo == TIPO_ASISTENCIA_VISPERA and (data or {}).get('tipo') in (
        'asistencia_presencial',
        'recordatorio_turno',
    ):
        hasta = min(hasta, fin_vispera(turno.fecha_hora_inicio))
        if (data or {}).get('puede_reagendar'):
            from .politicas_turno import limite_reprogramacion_pagada

            # El límite es inclusive (hasta 14:00:00).
            hasta = min(
                hasta,
                limite_reprogramacion_pagada(turno.fecha_hora_inicio) + timedelta(seconds=1),
            )
    return max(1, int((hasta - now).total_seconds()))


def enviar_pendientes(now=None, limit=100):
    """Envía los recordatorios PENDIENTE vencidos.

    ``now`` explícito (pruebas/cron con reloj fijo) se respeta tal cual; sin él, la
    hora se vuelve a leer DESPUÉS de tomar los cerrojos de cada recordatorio, para
    que la vigencia, el cuerpo y el TTL usen el reloj real del envío/reintento.
    """
    if not settings.MOBILE_PUSH_ENABLED:
        return 0
    reloj_fijo = now
    now = now or timezone.now()
    ids = list(
        RecordatorioTurno.objects.filter(estado='PENDIENTE', proximo_intento__lte=now)
        .order_by('proximo_intento')
        .values_list('id', flat=True)[:limit]
    )
    enviados = 0
    for pk in ids:
        with transaction.atomic():
            r = RecordatorioTurno.objects.select_for_update().get(pk=pk)
            if r.estado != 'PENDIENTE' or r.proximo_intento > now:
                continue
            turno = Turno.objects.select_for_update().get(pk=r.turno_id)
            # Evitar select_related en el FOR UPDATE (paciente puede ser NULL → outer join).
            turno = Turno.objects.select_related('paciente').get(pk=turno.pk)
            dispositivo = DispositivoPush.objects.select_related('sesion__user').get(
                pk=r.dispositivo_id
            )
            # Reloj del envío: releído tras los cerrojos (salvo reloj explícito).
            now = reloj_fijo or timezone.now()
            if not vigente(r, turno, dispositivo, now):
                r.estado = 'OMITIDO'
                r.save()
                continue
            r.intentos += 1
            body, data = _cuerpo_y_data(r, turno, now)
            try:
                response = requests.post(
                    EXPO_SEND,
                    headers=headers(),
                    timeout=10,
                    json={
                        'to': dispositivo.token,
                        'title': f'SYNESIS movil · {settings.MOBILE_INSTITUTION_NAME}',
                        'body': body,
                        'data': data,
                        'sound': 'default',
                        'channelId': 'turnos',
                        'ttl': _ttl_segundos(r, turno, data, now),
                    },
                )
                response.raise_for_status()
                payload = response.json().get('data', {})
                if not isinstance(payload, dict):
                    raise ValueError('Formato inválido')
                if payload.get('status') == 'ok' and payload.get('id'):
                    r.ticket = str(payload['id'])[:128]
                    r.error_codigo = ''
                    enviados += 1
                    if r.tipo == TIPO_CONFIRMAR:
                        # Reintento diario hasta confirmar / cancelar / vencer.
                        r.estado = 'PENDIENTE'
                        r.proximo_intento = now + timedelta(days=1)
                    else:
                        r.estado = 'ACEPTADO'
                else:
                    code = (payload.get('details') or {}).get('error', 'ProviderError')
                    r.error_codigo = (
                        code
                        if code
                        in (
                            'DeviceNotRegistered',
                            'MessageRateExceeded',
                            'InvalidCredentials',
                            'MessageTooBig',
                        )
                        else 'ProviderError'
                    )
                    if code == 'DeviceNotRegistered':
                        dispositivo.activo = False
                        dispositivo.save(update_fields=['activo'])
                    r.estado = (
                        'PENDIENTE'
                        if code == 'MessageRateExceeded' and r.intentos < 5
                        else 'ERROR'
                    )
                    r.proximo_intento = now + timedelta(minutes=min(60, 2**r.intentos))
            except (requests.RequestException, ValueError, TypeError, AttributeError):
                r.error_codigo = 'TransportError'
                r.estado = 'PENDIENTE' if r.intentos < 5 else 'ERROR'
                r.proximo_intento = now + timedelta(minutes=min(60, 2**r.intentos))
            else:
                if r.estado == 'ACEPTADO':
                    r.proximo_intento = now + timedelta(minutes=min(60, 2**r.intentos))
            r.save()
    return enviados


def consultar_recibos(now=None, limit=100):
    if not settings.MOBILE_PUSH_ENABLED:
        return 0
    now = now or timezone.now()
    pendientes = list(
        RecordatorioTurno.objects.filter(
            estado='ACEPTADO', actualizado_en__lte=now - timedelta(minutes=15)
        ).exclude(ticket='')[:limit]
    )
    if not pendientes:
        return 0
    try:
        response = requests.post(
            EXPO_RECEIPTS,
            headers=headers(),
            timeout=10,
            json={'ids': [r.ticket for r in pendientes]},
        )
        response.raise_for_status()
        data = response.json().get('data') or {}
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return 0
    actualizados = 0
    for r in pendientes:
        info = data.get(r.ticket) if isinstance(data, dict) else None
        if not isinstance(info, dict):
            continue
        if info.get('status') == 'ok':
            r.estado = 'ENTREGADO'
            r.save(update_fields=['estado', 'actualizado_en'])
            actualizados += 1
        elif info.get('status') == 'error':
            details = info.get('details') or {}
            code = details.get('error', 'ProviderError')
            r.error_codigo = code if isinstance(code, str) else 'ProviderError'
            if code == 'DeviceNotRegistered':
                DispositivoPush.objects.filter(pk=r.dispositivo_id).update(activo=False)
            r.estado = 'ERROR'
            r.save(update_fields=['estado', 'error_codigo', 'actualizado_en'])
            actualizados += 1
    return actualizados
