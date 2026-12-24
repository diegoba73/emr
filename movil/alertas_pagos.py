"""TURNOS-M05: avisos del circuito de transferencia (post-commit, sin datos sensibles).

- Paciente: al confirmar, pedir corrección o descartar (solo la fecha de SU turno).
- Verificadores (médico dueño + secretarías asignadas elegibles): nueva carga de
  comprobante (sin nombre del paciente, montos ni datos bancarios).
- TURNOS-M07b: ``insistir_revisiones_pendientes`` (comando periódico) insiste a los
  verificadores por comprobantes EN_REVISION sin resolver.

Se programan con ``transaction.on_commit``: nada se envía si hay rollback y ningún
fallo del canal afecta la operación ya confirmada. ``_transporte`` es el único punto
de salida (los tests lo reemplazan); sin ``MOBILE_PUSH_ENABLED`` no sale nada a red.

Payload ``data`` de TODOS los avisos de pago (mínimo, para navegar en la app):
``{"institucion": MOBILE_INSTITUTION_CODE, "tipo": "reserva_cbu_<...>", "reserva_id": <id>}``
con tipo ``reserva_cbu_confirmada|correccion|descartada`` (paciente) o
``reserva_cbu_nuevo_comprobante|revision_pendiente`` (verificadores). Nunca paciente,
CBU, titular, monto, imagen ni motivo.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Least
from django.utils import timezone

logger = logging.getLogger(__name__)

AVISO_CONFIRMADA = 'confirmada'
AVISO_CORRECCION = 'correccion'
AVISO_DESCARTADA = 'descartada'
AVISO_NUEVO_COMPROBANTE = 'nuevo_comprobante'
AVISO_REVISION_PENDIENTE = 'revision_pendiente'
AVISO_TURNO_CANCELADO = 'turno_cancelado'  # M09b: al paciente, para elegir
AVISO_DEVOLUCION_PEDIDA = 'devolucion_pedida'  # M09b: a verificadores
AVISO_DEVOLUCION_CONFIRMADA = 'devolucion_confirmada'  # M09b: al paciente

EXPO_SEND = 'https://exp.host/--/api/v2/push/send'

# --- TURNOS-M07b: insistencia a verificadores (ajustar SOLO aquí y en DOC_REGLAS_NEGOCIO).
# Primer aviso de insistencia: INTERVALO después de la última carga de comprobante;
# siguientes: INTERVALO después del último aviso aceptado. Solo en horario diurno
# argentino [HORA_DESDE, HORA_HASTA). Una carga nueva reinicia el plazo.
INSISTENCIA_INTERVALO = timedelta(hours=4)
INSISTENCIA_HORA_DESDE = 8
INSISTENCIA_HORA_HASTA = 20
INSISTENCIA_LOTE = 20                            # retenciones por corrida del comando
INSISTENCIA_RECLAMO = timedelta(minutes=15)      # cerrojo mientras una corrida envía
INSISTENCIA_REINTENTO_BASE = timedelta(minutes=30)  # fallo de canal: 30, 60, 120, 240, 240…
INSISTENCIA_REINTENTO_MAX_EXP = 3                # 30 × 2**3 = 240 min (tope = INTERVALO)
CONTADOR_MAX = 32767                             # tope de PositiveSmallIntegerField
TZ_INSISTENCIA = ZoneInfo('America/Argentina/Buenos_Aires')


def espera_reintento(fallos: int) -> timedelta:
    """Espera tras ``fallos`` fallos consecutivos; el exponente se acota ANTES de calcular."""
    exp = min(max(int(fallos) - 1, 0), INSISTENCIA_REINTENTO_MAX_EXP)
    return min(INSISTENCIA_REINTENTO_BASE * (2 ** exp), INSISTENCIA_INTERVALO)


def _data(tipo: str, reserva_id: int) -> dict:
    return {
        'institucion': settings.MOBILE_INSTITUTION_CODE,
        'tipo': f'reserva_cbu_{tipo}',
        'reserva_id': reserva_id,
    }


def _transporte(user_ids, *, title: str, body: str, data: dict) -> int:
    """Envía push Expo a los dispositivos activos de esos usuarios. Devuelve aceptados."""
    if not getattr(settings, 'MOBILE_PUSH_ENABLED', False) or not user_ids:
        return 0
    import requests

    from movil.models import DispositivoPush
    from movil.recordatorios import headers as expo_headers

    tokens = list(
        DispositivoPush.objects.filter(
            activo=True,
            sesion__user_id__in=list(user_ids),
            sesion__revocada=False,
            sesion__expira_en__gt=timezone.now(),
        ).values_list('token', flat=True)[:50]
    )
    if not tokens:
        return 0
    mensajes = [{'to': t, 'title': title, 'body': body, 'data': data, 'sound': 'default'} for t in tokens]
    # Mismas cabeceras que los recordatorios: Authorization solo si hay EXPO_ACCESS_TOKEN.
    response = requests.post(EXPO_SEND, json=mensajes, headers=expo_headers(), timeout=8)
    response.raise_for_status()
    return sum(1 for item in (response.json() or {}).get('data', []) if item.get('status') == 'ok')


def _enviar_seguro(user_ids, *, title, body, data) -> None:
    try:
        _transporte(user_ids, title=title, body=body, data=data)
    except Exception as exc:  # el aviso nunca rompe la operación confirmada
        # Solo el tipo de excepción: el mensaje o la traza podrían contener credenciales.
        logger.warning(
            'Fallo de aviso de reserva por transferencia tipo=%s error=%s',
            data.get('tipo'), type(exc).__name__,
        )


def _fecha(dt) -> str:
    return timezone.localtime(dt).strftime('%d/%m/%Y a las %H:%M')


def _texto_paciente(tipo: str, retencion) -> tuple[str, str]:
    if tipo == AVISO_CONFIRMADA:
        return 'SYNESIS · turno confirmado', (
            f'Recibimos tu transferencia. Tu turno del {_fecha(retencion.fecha_hora_inicio)} '
            'quedó confirmado.'
        )
    if tipo == AVISO_CORRECCION:
        return 'SYNESIS · revisá tu comprobante', (
            'Necesitamos que vuelvas a cargar el comprobante de tu reserva. '
            'Abrí la app para ver el detalle. Tu horario sigue reservado.'
        )
    return 'SYNESIS · reserva no confirmada', (
        'Tu reserva no pudo confirmarse. Abrí la app para ver el motivo.'
    )


# Estado que debe seguir vigente al enviar: si cambió (p. ej. se resolvió entre el
# commit y el envío, o llegó otra decisión), el aviso ya es obsoleto y no sale.
ESTADO_ESPERADO = {
    AVISO_CONFIRMADA: 'CONFIRMADA',
    AVISO_CORRECCION: 'CORRECCION',
    AVISO_DESCARTADA: 'DESCARTADA',
    AVISO_NUEVO_COMPROBANTE: 'EN_REVISION',
}


def _usuario_con_rol(user, rol: str) -> bool:
    return bool(
        user is not None
        and getattr(user, 'is_active', False)
        and str(getattr(user, 'rol', '') or '').lower() == rol
    )


def programar_aviso_paciente(retencion_id: int, tipo: str) -> None:
    def _enviar():
        from movil.models import RetencionTurnoCBU

        ret = (
            RetencionTurnoCBU.objects.select_related('paciente', 'paciente__user')
            .filter(pk=retencion_id).first()
        )
        if ret is None or ret.estado != ESTADO_ESPERADO.get(tipo):
            return
        user = ret.paciente.user if ret.paciente.user_id else None
        if not _usuario_con_rol(user, 'paciente'):
            return
        title, body = _texto_paciente(tipo, ret)
        _enviar_seguro(
            [user.pk], title=title, body=body,
            data=_data(tipo, ret.pk),
        )

    transaction.on_commit(_enviar)


def verificadores_user_ids(retencion) -> list[int]:
    """Médico dueño (usuario activo con rol médico) + secretarías asignadas elegibles."""
    from movil.configuracion_consulta import secretarias_destinatarias
    from movil.reserva_online import secretaria_puede_verificar

    ids = []
    medico_user = retencion.medico.user if retencion.medico.user_id else None
    if _usuario_con_rol(medico_user, 'medico'):
        ids.append(medico_user.pk)
    for asignacion in secretarias_destinatarias(retencion.medico):
        if secretaria_puede_verificar(asignacion.secretaria, retencion) and asignacion.secretaria_id not in ids:
            ids.append(asignacion.secretaria_id)
    return ids


def programar_aviso_verificadores(retencion_id: int) -> None:
    def _enviar():
        from movil.models import RetencionTurnoCBU

        ret = (
            RetencionTurnoCBU.objects.select_related('medico', 'medico__user', 'recurso')
            .filter(pk=retencion_id).first()
        )
        if ret is None or ret.estado != ESTADO_ESPERADO[AVISO_NUEVO_COMPROBANTE]:
            return
        _enviar_seguro(
            verificadores_user_ids(ret),
            title='SYNESIS · comprobante para revisar',
            body='Hay un comprobante de transferencia nuevo para revisar en la app.',
            data=_data(AVISO_NUEVO_COMPROBANTE, ret.pk),
        )

    transaction.on_commit(_enviar)


def pendientes_de_revision(*, desde=None):
    """Retenciones EN_REVISION (más antiguas primero). Compatibilidad M05."""
    from movil.models import RetencionTurnoCBU

    qs = RetencionTurnoCBU.objects.filter(estado=RetencionTurnoCBU.Estado.EN_REVISION)
    if desde is not None:
        qs = qs.filter(actualizado_en__lte=desde)
    return qs.order_by('actualizado_en', 'id')


# ======================================================== TURNOS-M07b: insistencia

def en_horario_insistencia(ahora) -> bool:
    hora = ahora.astimezone(TZ_INSISTENCIA).hour
    return INSISTENCIA_HORA_DESDE <= hora < INSISTENCIA_HORA_HASTA


def _ultimo_comprobante(retencion_id):
    """(version, creado_en) de la última carga, o (None, None)."""
    from movil.models import ComprobanteRetencion

    fila = (
        ComprobanteRetencion.objects.filter(retencion_id=retencion_id)
        .order_by('-version').values_list('version', 'creado_en').first()
    )
    return fila or (None, None)


def _candidatas(ahora, limite):
    """Ids vencidos para insistir, sin postergar siempre los mismos.

    Orden: nunca intentadas primero y luego por intento más viejo (quien recibió aviso
    pasa al final), después carga más vieja. Excluye las reclamadas por otra corrida
    o en espera de reintento (``no_antes_de`` futuro).
    """
    from movil.models import ComprobanteRetencion, RetencionTurnoCBU

    ultima = ComprobanteRetencion.objects.filter(retencion=OuterRef('pk')).order_by('-version')
    corte = ahora - INSISTENCIA_INTERVALO
    return list(
        RetencionTurnoCBU.objects.filter(estado=RetencionTurnoCBU.Estado.EN_REVISION)
        .annotate(
            comp_version=Subquery(ultima.values('version')[:1]),
            comp_en=Subquery(ultima.values('creado_en')[:1]),
        )
        .filter(comp_en__lte=corte)
        .filter(
            Q(insistencia__isnull=True)
            | Q(insistencia__no_antes_de__isnull=True)
            | Q(insistencia__no_antes_de__lte=ahora)
        )
        .filter(
            Q(insistencia__isnull=True)
            | ~Q(insistencia__comprobante_version=F('comp_version'))
            | Q(insistencia__ultimo_aviso_en__isnull=True)
            | Q(insistencia__ultimo_aviso_en__lte=corte)
        )
        .order_by(F('insistencia__ultimo_intento_en').asc(nulls_first=True), 'comp_en', 'id')
        .values_list('id', flat=True)[:limite]
    )


def _vigente(retencion_id, version) -> bool:
    """Relectura justo antes de enviar: sigue EN_REVISION y con la misma carga."""
    from movil.models import RetencionTurnoCBU

    return (
        RetencionTurnoCBU.objects.filter(
            pk=retencion_id, estado=RetencionTurnoCBU.Estado.EN_REVISION,
        ).exists()
        and _ultimo_comprobante(retencion_id)[0] == version
    )


def _insistir_una(retencion_id, ahora) -> str:
    """Reclama, relee, envía fuera de transacción y registra. Nunca toca la retención."""
    from movil.models import InsistenciaRevisionCBU, RetencionTurnoCBU

    ins, _ = InsistenciaRevisionCBU.objects.get_or_create(retencion_id=retencion_id)
    # Reclamo atómico (un UPDATE condicional): dos corridas simultáneas o repetidas no
    # envían dos veces; en PostgreSQL la segunda reevalúa el WHERE tras el cerrojo de fila.
    reclamada = (
        InsistenciaRevisionCBU.objects.filter(pk=ins.pk)
        .filter(Q(no_antes_de__isnull=True) | Q(no_antes_de__lte=ahora))
        .update(no_antes_de=ahora + INSISTENCIA_RECLAMO, ultimo_intento_en=ahora)
    )
    if not reclamada:
        return 'ocupada'
    fila = InsistenciaRevisionCBU.objects.filter(pk=ins.pk)
    ins.refresh_from_db()

    ret = (
        RetencionTurnoCBU.objects.select_related('medico', 'medico__user', 'recurso')
        .filter(pk=retencion_id).first()
    )
    version, cargado_en = _ultimo_comprobante(retencion_id)
    corte = ahora - INSISTENCIA_INTERVALO
    if ret is None or ret.estado != RetencionTurnoCBU.Estado.EN_REVISION or version is None:
        fila.update(no_antes_de=None)
        return 'resuelta'
    nueva_carga = ins.comprobante_version != version
    if cargado_en > corte or (
        not nueva_carga and ins.ultimo_aviso_en is not None and ins.ultimo_aviso_en > corte
    ):
        fila.update(no_antes_de=None)  # no vencida (p. ej. carga nueva): reinicia plazo
        return 'no_vencida'
    if nueva_carga:
        fila.update(comprobante_version=version, ultimo_aviso_en=None, avisos=0, fallos=0)
        ins.fallos = 0

    # Destinatarios releídos ahora (rol, actividad, asignación y sede vigentes).
    destinatarios = verificadores_user_ids(ret)
    if not _vigente(retencion_id, version):  # resuelta o recargada entre preparar y enviar
        fila.update(no_antes_de=None)
        return 'resuelta'
    if not destinatarios:
        fila.update(no_antes_de=ahora + INSISTENCIA_INTERVALO)
        return 'sin_destinatarios'
    try:
        aceptados = _transporte(
            destinatarios,
            title='SYNESIS · comprobante pendiente',
            body='Hay un comprobante de transferencia esperando revisión en la app.',
            data=_data(AVISO_REVISION_PENDIENTE, retencion_id),
        )
    except Exception as exc:  # canal caído: reintento con espera creciente, sin datos
        fallos = min(ins.fallos + 1, CONTADOR_MAX)  # saturado: nunca desborda la columna
        fila.update(fallos=fallos, no_antes_de=ahora + espera_reintento(fallos))
        logger.warning(
            'Fallo de insistencia de revisión reserva=%s error=%s', retencion_id, type(exc).__name__,
        )
        return 'fallo'
    if aceptados:
        fila.filter(comprobante_version=version).update(
            ultimo_aviso_en=ahora, avisos=Least(F('avisos') + 1, Value(CONTADOR_MAX)), fallos=0,
            no_antes_de=ahora + INSISTENCIA_INTERVALO,
        )
        return 'enviada'
    # Sin dispositivos activos con sesión vigente: se reevalúa en el próximo intervalo.
    fila.update(no_antes_de=ahora + INSISTENCIA_INTERVALO)
    return 'sin_destinatarios'


def insistir_revisiones_pendientes(*, ahora=None, limite: int = INSISTENCIA_LOTE) -> int:
    """Paso del comando periódico. Devuelve avisos de insistencia enviados.

    No debe llamarse dentro de una transacción: cada paso es una sentencia corta en
    autocommit y la red nunca queda dentro de un bloque atómico. Nunca libera, descarta
    ni modifica retenciones, aunque la configuración online del médico esté apagada.
    """
    reloj_fijo = ahora is not None  # pruebas: el ahora explícito no se altera
    ahora = ahora or timezone.now()
    if not en_horario_insistencia(ahora):
        return 0
    enviados = 0
    for retencion_id in _candidatas(ahora, limite):
        # Modo normal: reloj real releído por candidata; si envíos lentos cruzaron las
        # 20 h (o cualquier borde de la ventana), el resto del lote no sale.
        momento = ahora if reloj_fijo else timezone.now()
        if not en_horario_insistencia(momento):
            break
        try:
            if _insistir_una(retencion_id, momento) == 'enviada':
                enviados += 1
        except Exception as exc:  # una retención con problema no frena el lote
            logger.warning(
                'Insistencia de revisión omitida reserva=%s error=%s', retencion_id, type(exc).__name__,
            )
    return enviados
