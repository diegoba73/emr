"""TURNOS-M09b: el profesional cancela un turno pagado por la app.

El titular elige: reubicar con el MISMO profesional (sin otra transferencia y sin gastar
su reprogramación) o pedir la devolución, que queda pendiente hasta que el profesional o
su secretaría asignada la confirman con la referencia bancaria. Synesis no transfiere
dinero: solo registra. Funciona aunque el piloto de reservas esté apagado, para no dejar
dinero sin resolver.

Cerrojos: paciente → médico → recurso → compensación (mismo orden que M05 y la caja).
"""
from __future__ import annotations

import logging
from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError as DRFValidationError

from . import alertas_pagos as alertas
from . import caja
from . import reserva_online as svc
from . import retenciones as ret_mod
from .models import CompensacionTurno, RetencionTurnoCBU

logger = logging.getLogger(__name__)

Estado = CompensacionTurno.Estado
MAX_RESUELTAS = 50
MSG_NO_ENCONTRADA = 'No encontramos esa cancelación.'
MSG_YA_RESUELTA = 'Esta cancelación ya no admite esa acción.'
MSG_HORARIO = 'Ese horario ya no está disponible. Elegí otro.'


def _error(mensaje, code, status):
    return svc.ReservaError(mensaje, code, status)


def _auditar(accion: str, *, actor, comp) -> None:
    try:
        from auditoria.audit_service import log_event

        log_event(
            action=f'COMPENSACION_{accion}',
            actor=actor,
            entity_type='movil.CompensacionTurno',
            entity_id=comp.pk,
            entity_repr=f'Compensación {comp.pk}',
            metadata={'retencion_id': comp.retencion_id, 'estado': comp.estado},
            module='movil',
        )
    except Exception:
        logger.exception('Fallo de auditoría de la compensación %s', comp.pk)


# ------------------------------------------------------------------ avisos (post-commit)

def _avisar_paciente(ret, tipo: str, title: str, body: str) -> None:
    user_id = ret.paciente.user_id
    if not user_id:
        return
    data = alertas._data(tipo, ret.pk)
    transaction.on_commit(
        lambda: alertas._enviar_seguro([user_id], title=title, body=body, data=data)
    )


def _avisar_verificadores(ret) -> None:
    data = alertas._data(alertas.AVISO_DEVOLUCION_PEDIDA, ret.pk)

    def enviar():
        ids = alertas.verificadores_user_ids(ret)
        alertas._enviar_seguro(
            ids, title='SYNESIS · devolución pedida',
            body='Un paciente pidió la devolución de un turno cancelado.', data=data,
        )

    transaction.on_commit(enviar)


# ------------------------------------------------------------------ alta

def al_cancelar_turno(turno, *, actor) -> CompensacionTurno | None:
    """Abre la compensación si el turno cancelado tenía una transferencia confirmada.

    Lo llama ``turno_estado.cancelar_turno`` dentro de su transacción, nunca para el
    turno reemplazado por una reprogramación ni para una falta registrada.
    """
    from . import caja_agenda

    if not turno.pk or not turno.paciente_id or not caja_agenda._con_vinculos([turno.pk]):
        return None
    compromiso = caja_agenda.compromiso(turno.pk)
    if compromiso is None or not compromiso.app:
        return None
    ret = (
        RetencionTurnoCBU.objects.select_related('paciente', 'medico')
        .filter(turno_id__in=list(compromiso.turnos), estado=RetencionTurnoCBU.Estado.CONFIRMADA)
        .first()
    )
    if ret is None or ret.paciente_id != turno.paciente_id:
        return None
    previa = CompensacionTurno.objects.filter(
        retencion=ret,
        estado__in=(*CompensacionTurno.ESTADOS_ABIERTOS, Estado.DEVUELTA),
    ).first()
    if previa is not None:
        return previa
    comp = CompensacionTurno.objects.create(
        retencion=ret, turno_cancelado_id=turno.pk, creada_en=ret_mod.ahora(),
        cancelado_por_id=getattr(actor, 'pk', None),
    )
    _auditar('ABIERTA', actor=actor, comp=comp)
    _avisar_paciente(
        ret, alertas.AVISO_TURNO_CANCELADO, 'SYNESIS · turno cancelado',
        'Se canceló tu turno. Abrí la app para elegir otro horario o pedir la devolución.',
    )
    return comp


# ------------------------------------------------------------------ titular

def _de_paciente(paciente, comp_id: int) -> CompensacionTurno:
    comp = (
        CompensacionTurno.objects.select_related('retencion', 'retencion__medico', 'retencion__paciente')
        .filter(pk=comp_id, retencion__paciente=paciente)
        .first()
    )
    if comp is None:
        raise _error(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
    return comp


def _bloquear_compensacion(comp_id: int) -> CompensacionTurno:
    ret_mod.bloquear_fila(CompensacionTurno, comp_id)
    return (
        CompensacionTurno.objects.select_related('retencion', 'retencion__medico', 'retencion__paciente')
        .get(pk=comp_id)
    )


def pedir_devolucion(user, paciente, comp_id: int) -> CompensacionTurno:
    """Definitiva: el profesional puede transferir apenas la ve."""
    with transaction.atomic():
        _de_paciente(paciente, comp_id)
        comp = _bloquear_compensacion(comp_id)
        if comp.estado in (Estado.DEVOLUCION_SOLICITADA, Estado.DEVUELTA):
            return comp  # reintento
        if comp.estado != Estado.PENDIENTE:
            raise _error(MSG_YA_RESUELTA, 'estado_invalido', 409)
        comp.estado = Estado.DEVOLUCION_SOLICITADA
        comp.elegida_en = ret_mod.ahora()
        comp.save(update_fields=['estado', 'elegida_en'])
        _auditar('DEVOLUCION_PEDIDA', actor=user, comp=comp)
        _avisar_verificadores(comp.retencion)
    return comp


def _dias_habilitados(medico):
    from .models import ConfiguracionConsultaOnline

    cfg = ConfiguracionConsultaOnline.objects.filter(medico=medico).first()
    return cfg.dias_efectivos() if cfg else None


def horarios(paciente, comp_id: int, fecha: date) -> list[dict]:
    """Horarios de consultorio del mismo profesional. Sin plazo mínimo de anticipación:
    ese plazo es para verificar transferencias y acá ya está verificada."""
    from medicos.agenda import slots_disponibles
    from turnos.models import Recurso

    comp = _de_paciente(paciente, comp_id)
    if comp.estado != Estado.PENDIENTE:
        raise _error(MSG_YA_RESUELTA, 'estado_invalido', 409)
    medico = comp.retencion.medico
    dias = _dias_habilitados(medico)
    if dias is not None and fecha.weekday() not in dias:
        return []
    slots = list(slots_disponibles(medico, fecha, 'CONSULTA'))
    consultorios = set(
        Recurso.objects.filter(
            pk__in={s['recurso_id'] for s in slots}, tipo_recurso='CONSULTORIO', activo=True,
        ).values_list('pk', flat=True)
    )
    return [
        {k: s[k] for k in ('horario_id', 'inicio', 'fin', 'duracion_min')}
        for s in slots
        if s['recurso_id'] in consultorios and parse_datetime(s['inicio']) > ret_mod.ahora()
    ]


def reubicar(user, paciente, comp_id: int, *, horario_id: int, inicio: datetime) -> CompensacionTurno:
    from medicos.agenda import duracion_de, validar_reserva
    from turnos.models import HistorialReprogramacionTurno, Turno
    from turnos.paciente_reserva import TopeEspecialidadError, validar_tope_consulta_por_especialidad
    from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

    from .pago_reserva import validar_franja_consulta_movil

    previa = _de_paciente(paciente, comp_id)
    horario = svc._horario(horario_id)
    medico = previa.retencion.medico
    if (
        horario is None or horario.medico_id != medico.pk
        or not getattr(horario.recurso, 'activo', False)
        or not isinstance(inicio, datetime) or timezone.is_naive(inicio)
    ):
        raise _error(MSG_HORARIO, 'horario_no_disponible', 409)
    try:
        validar_franja_consulta_movil(horario)
    except DRFValidationError:
        raise _error(MSG_HORARIO, 'horario_no_disponible', 409) from None
    dias = _dias_habilitados(medico)
    if dias is not None and timezone.localtime(inicio, svc.ZONA_BA).weekday() not in dias:
        raise _error(MSG_HORARIO, 'horario_no_disponible', 409)

    with transaction.atomic():
        svc._bloquear(paciente.pk, medico.pk, horario.recurso_id)
        comp = _bloquear_compensacion(comp_id)
        if comp.retencion.paciente_id != paciente.pk:
            raise _error(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
        if comp.estado == Estado.REUBICADA and comp.turno_nuevo.fecha_hora_inicio == inicio:
            return comp  # reintento
        if comp.estado != Estado.PENDIENTE:
            raise _error(MSG_YA_RESUELTA, 'estado_invalido', 409)
        momento = ret_mod.ahora()  # después de los cerrojos
        if inicio <= momento:
            raise _error(MSG_HORARIO, 'horario_no_disponible', 409)
        try:
            fin = inicio + duracion_de(medico)
            validar_reserva(
                medico, inicio, fin, horario.recurso, exigir_horario=True, horario_id=horario.pk,
            )
        except (DRFValidationError, OverflowError):
            raise _error(MSG_HORARIO, 'horario_no_disponible', 409) from None
        try:
            validar_tope_consulta_por_especialidad(comp.retencion.paciente, medico)
        except TopeEspecialidadError as exc:
            raise _error(exc.message, 'tope_especialidad', 400) from None
        try:
            validar_separacion_paciente(
                paciente=comp.retencion.paciente, inicio=inicio, fin=fin,
                recurso=horario.recurso, estado='CONFIRMADO',
            )
        except SeparacionPacienteError as exc:
            raise _error(exc.message, 'separacion', 400) from None

        anterior = comp.turno_cancelado
        turno = Turno(
            paciente=comp.retencion.paciente, medico=medico, recurso=horario.recurso,
            fecha_hora_inicio=inicio, fecha_hora_fin=fin, estado=Turno.Estado.CONFIRMADO,
            motivo_reserva=anterior.motivo_reserva, origen=anterior.origen,
            modalidad_cobertura=anterior.modalidad_cobertura,
            # No consume la reprogramación voluntaria: se conserva la cuenta.
            reprogramaciones_paciente=anterior.reprogramaciones_paciente,
        )
        turno.full_clean()
        turno.save()
        # El vínculo mantiene el pago original unido al turno vigente.
        HistorialReprogramacionTurno.objects.create(
            turno_anterior_id=anterior.pk, turno_nuevo=turno, actor=user,
            motivo='Reubicación por cancelación del profesional',
        )
        comp.estado = Estado.REUBICADA
        comp.turno_nuevo = turno
        comp.elegida_en = comp.resuelta_en = momento
        comp.resuelta_por_id = user.pk
        comp.save(update_fields=[
            'estado', 'turno_nuevo', 'elegida_en', 'resuelta_en', 'resuelta_por_id',
        ])
        _auditar('REUBICADA', actor=user, comp=comp)
    return comp


# ------------------------------------------------------------------ profesional / secretaría

def confirmar_devolucion(user, comp_id: int, referencia) -> CompensacionTurno:
    ref = svc.clave_referencia(svc.normalizar_referencia(referencia))
    with transaction.atomic():
        comp = (
            CompensacionTurno.objects.select_related('retencion', 'retencion__medico')
            .filter(pk=comp_id).first()
        )
        if comp is None or not svc.puede_verificar(svc._actor_fresco(user), comp.retencion):
            raise _error(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
        caja.bloquear_medico(comp.retencion.medico_id)
        comp = _bloquear_compensacion(comp_id)
        # Permiso releído tras esperar el cerrojo (baja de asignación o de sede).
        if not svc.puede_verificar(svc._actor_fresco(user), comp.retencion):
            raise _error(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
        if comp.estado == Estado.DEVUELTA:
            if comp.referencia_clave == ref:
                return comp  # reintento
            raise _error(MSG_YA_RESUELTA, 'estado_invalido', 409)
        if comp.estado != Estado.DEVOLUCION_SOLICITADA:
            raise _error(MSG_YA_RESUELTA, 'estado_invalido', 409)
        if CompensacionTurno.objects.filter(
            referencia_clave=ref, retencion__cbu=comp.retencion.cbu,
        ).exclude(pk=comp.pk).exists():
            raise _error(svc.MSG_REFERENCIA_USADA, 'referencia_usada', 409)
        try:
            mov = caja.registrar_devolucion_transferencia(comp.retencion, actor=user)
        except (caja.LibroCajaError, IntegrityError) as exc:
            raise _error(
                'No se pudo registrar la devolución. Revisá los movimientos de esta reserva.',
                'no_registrable', 409,
            ) from exc
        comp.estado = Estado.DEVUELTA
        comp.movimiento = mov
        comp.referencia_clave = ref
        comp.resuelta_en = ret_mod.ahora()
        comp.resuelta_por_id = user.pk
        comp.save(update_fields=[
            'estado', 'movimiento', 'referencia_clave', 'resuelta_en', 'resuelta_por_id',
        ])
        _auditar('DEVUELTA', actor=user, comp=comp)
        _avisar_paciente(
            comp.retencion, alertas.AVISO_DEVOLUCION_CONFIRMADA, 'SYNESIS · devolución registrada',
            'El profesional informó que hizo la devolución de tu turno cancelado.',
        )
    return comp


# ------------------------------------------------------------------ lectura

def _base():
    return CompensacionTurno.objects.select_related(
        'retencion', 'retencion__medico', 'retencion__paciente', 'retencion__recurso',
        'turno_cancelado', 'turno_nuevo', 'movimiento',
    )


def serializar(comp, *, verificador: bool = False) -> dict:
    ret = comp.retencion
    medico = ret.medico
    importe = comp.movimiento.importe if comp.movimiento_id else caja.neto_de_retencion(ret.pk)
    data = {
        'id': comp.pk,
        'estado': comp.estado,
        'reserva_id': ret.pk,
        'medico_nombre': f'{medico.nombre or ""} {medico.apellido or ""}'.strip(),
        'turno_cancelado_inicio': comp.turno_cancelado.fecha_hora_inicio.isoformat(),
        'turno_nuevo': {
            'id': comp.turno_nuevo_id,
            'inicio': comp.turno_nuevo.fecha_hora_inicio.isoformat(),
        } if comp.turno_nuevo_id else None,
        'importe': str(importe),
        'moneda': svc.MONEDA,
        'puede_elegir': not verificador and comp.estado == Estado.PENDIENTE,
        'puede_confirmar': verificador and comp.estado == Estado.DEVOLUCION_SOLICITADA,
    }
    if verificador:
        p = ret.paciente
        data['paciente'] = f'{p.apellido or ""}, {p.nombre or ""}'.strip(', ')
    return data


def del_paciente(paciente) -> list[dict]:
    """Todas las abiertas, sin tope, y las últimas resueltas."""
    qs = _base().filter(retencion__paciente=paciente)
    abiertas = list(qs.filter(estado__in=CompensacionTurno.ESTADOS_ABIERTOS))
    resueltas = list(qs.exclude(estado__in=CompensacionTurno.ESTADOS_ABIERTOS)[:MAX_RESUELTAS])
    return [serializar(c) for c in abiertas + resueltas]


def para_verificar(user) -> list[dict]:
    """Solo las abiertas que este usuario puede atender (sin totales ni histórico)."""
    if not svc.es_verificador(user):
        return []
    qs = _base().filter(estado__in=CompensacionTurno.ESTADOS_ABIERTOS)
    if svc._rol(user) == 'medico':
        qs = qs.filter(retencion__medico__user=user)
    else:
        from .models import AsignacionSecretariaMedico

        qs = qs.filter(retencion__medico_id__in=AsignacionSecretariaMedico.objects.filter(
            secretaria=user, activo=True,
        ).values('medico_id'))
    return [
        serializar(c, verificador=True) for c in qs
        if svc.puede_verificar(user, c.retencion)
    ]
