"""Cobro de reserva de la APP del paciente (``MOBILE_PAGO_RESERVA_ENABLED``).

Exclusivo del canal móvil (``TurnosMovil``). El portal web y la secretaría no
pasan por aquí: ``TurnoViewSet.reservar_horario`` nunca depende de este flag.

Diseño vigente:
- Solo nuevas reservas móviles de consulta PARTICULAR con pago completo.
- Sin intermediación de obra social para reservar (ni omitir la modalidad).
- El cliente nunca informa montos, ids de pago ni estados. Con el flag encendido el
  POST directo de alta (``reservar-horario``) sigue sin dar de alta ni confirmar
  turnos: el único circuito con cobro es la retención con transferencia al CBU del
  médico (``movil.reserva_online``, TURNOS-M05), cuyo turno CONFIRMADO + pago
  PAGADO nace solo al confirmar un verificador autorizado.
- La reprogramación de un turno ya pagado no vuelve a cobrar (no pasa por aquí).

Los mensajes al paciente no mencionan ajustes, tokens ni recomendaciones técnicas.
"""
from __future__ import annotations

from django.conf import settings
from rest_framework.exceptions import ValidationError

MODO_SIN_COBRO = 'SIN_COBRO'
MODO_PARTICULAR_PAGO_TOTAL = 'PARTICULAR_PAGO_TOTAL'

MSG_SOLO_PARTICULAR = (
    'Desde la app solo se reservan consultas particulares con pago total. '
    'Para atenderte con obra social, comunicate con secretaría.'
)
MSG_PAGO_NO_DISPONIBLE = (
    'El pago de la reserva desde la app todavía no está disponible. '
    'Para reservar tu consulta, comunicate con secretaría.'
)
MSG_MODO_PAGO = (
    'Desde la app las consultas se reservan como particulares con pago total. '
    'El pago desde la app todavía no está disponible: para reservar, '
    'comunicate con secretaría.'
)
MSG_SOLO_CONSULTA = (
    'Desde la app solo podés reservar consultas. Los turnos de estudio los '
    'agenda secretaría.'
)


CIRCUITO_TRANSFERENCIA_CBU = 'TRANSFERENCIA_CBU'


def pago_reserva_habilitado() -> bool:
    return bool(getattr(settings, 'MOBILE_PAGO_RESERVA_ENABLED', False))


def reserva_consulta_movil() -> dict:
    """Modo de reserva de consultas desde la app, para ``/me/`` y el login.

    Aditivo: clientes anteriores lo ignoran. ``disponible`` indica si la app
    puede enviar la reserva DIRECTA (``reservar-horario``): con el cobro encendido
    es siempre ``False`` (TURNOS-M05: el alta pasa por retención + transferencia +
    verificación; nunca por el POST directo). Las apps anteriores conservan el
    mensaje; la nueva detecta el circuito por ``circuito`` (clave aditiva).
    """
    if not pago_reserva_habilitado():
        return {'modo': MODO_SIN_COBRO, 'disponible': True, 'mensaje': ''}
    return {
        'modo': MODO_PARTICULAR_PAGO_TOTAL,
        'disponible': False,
        'mensaje': MSG_MODO_PAGO,
        'circuito': CIRCUITO_TRANSFERENCIA_CBU,
    }


def validar_franja_consulta_movil(horario) -> None:
    """La app solo reserva franjas CONSULTA en consultorio (nunca estudios)."""
    from medicos.agenda import tipo_para_recurso

    recurso = getattr(horario, 'recurso', None)
    tipo = str(getattr(horario, 'tipo', '') or '').upper()
    if (
        tipo != 'CONSULTA'
        or recurso is None
        or recurso.tipo_recurso != 'CONSULTORIO'
        or tipo_para_recurso(recurso) != 'CONSULTA'
    ):
        raise ValidationError({'detail': MSG_SOLO_CONSULTA, 'code': 'solo_consulta'})


def assert_reserva_pago_ok(*, paciente, modalidad: str = '', tipo: str = 'CONSULTA') -> None:
    """Gate de cobro de la reserva móvil, antes de validar el tope y crear el turno.

    Flag apagado (default): no hace nada (reserva actual sin cobro, con OS u
    omisión válidas como hasta ahora). Flag encendido: NINGUNA alta pasa por este
    POST directo, sin excepción ni interruptor (el pago se verifica en el circuito
    de retención CBU, que crea el turno recién al confirmar la transferencia).
    """
    if not pago_reserva_habilitado():
        return
    _ = (paciente, tipo)  # nunca se confía en datos de pago del cliente
    if str(modalidad or '').upper() != 'PARTICULAR':
        raise ValidationError({'detail': MSG_SOLO_PARTICULAR, 'code': 'modalidad_no_admitida'})
    raise ValidationError({'detail': MSG_PAGO_NO_DISPONIBLE, 'code': 'pago_no_disponible'})
