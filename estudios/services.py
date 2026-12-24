"""Servicios de negocio — estudios complementarios (C6.4.1)."""

from __future__ import annotations

import logging
import os
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import FileResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from archivos_medicos.models import ArchivoMedico
from auditoria.audit_service import log_event
from auditoria.context import get_request_id
from auditoria.models import AuditEvent
from auditoria.snapshot import safe_model_snapshot
import uuid

from .access import (
    usuario_es_realizador_o_admin,
    usuario_puede_cerrar_cirugia,
    usuario_puede_descargar_pdf_informe,
    usuario_puede_entregar_estudio,
    usuario_puede_modificar_contenido_estudio,
    usuario_puede_validar_informe,
)
from .actividad_rules import (
    CAMPOS_A2_PROTEGIDOS,
    ESTADOS_POST_REALIZACION,
    MSG_ANESTESISTA_REQUERIDO,
    MSG_CAMPOS_PROTEGIDOS,
    MSG_CIERRE_PROTOCOLO,
    MSG_DX_PRE_REQUERIDO,
    MSG_ENTREGA_SIN_CIERRE,
    MSG_MULTI_SESION,
    MSG_PROFESIONAL_CIRUGIA_REQUERIDO,
    MSG_PROFESIONAL_REQUERIDO,
    assert_altas_proc_cirugia_deshabilitadas,
    assert_circuito_estudio_legacy,
    assert_no_multi_acciones_legacy,
    assert_paciente_identidad_para_realizacion,
    snapshot_esperado_para,
    validar_correspondencia_actividad,
)
from .estado import aplicar_transicion_estudio
from .models import (
    ArchivoEstudioComplementario,
    EstudioComplementario,
    HistorialCierreEstudioComplementario,
    HistorialEntregaEstudioComplementario,
    HistorialTurnoSesionActividad,
    InformeEstudioComplementario,
)

logger = logging.getLogger(__name__)


def _safe_audit(callable_, *args, **kwargs):
    try:
        callable_(*args, **kwargs)
    except Exception:  # pragma: no cover
        logger.exception('Fallo silencioso en auditoría: %s', getattr(callable_, '__name__', 'audit'))


def _estudio_meta(estudio: EstudioComplementario, **extra: Any) -> dict:
    return {'estudio_id': estudio.pk, **extra}


def _informe_snapshot(informe: InformeEstudioComplementario) -> dict:
    snap = safe_model_snapshot(informe)
    snap.pop('texto', None)
    return snap


_ESTADOS_CREAR_EMITIR_INFORME = frozenset({
    EstudioComplementario.Estado.REALIZADO,
    EstudioComplementario.Estado.INFORMADO,
})


def _exigir_estado_estudio(
    estudio: EstudioComplementario,
    estados_permitidos: frozenset,
    mensaje: str,
) -> None:
    if estudio.estado not in estados_permitidos:
        raise ValidationError(mensaje)


def nombre_seguro_pdf_informe(estudio_id: int, version: int) -> str:
    return f'estudio-complementario-{estudio_id}-informe-v{version}.pdf'


def _siguiente_version_informe(estudio_id: int) -> int:
    last = (
        InformeEstudioComplementario.objects.filter(estudio_id=estudio_id)
        .order_by('-version')
        .values_list('version', flat=True)
        .first()
    )
    return (last or 0) + 1


def _resolver_estudio_diagnostico(validated_data: dict) -> None:
    """Si no viene FK al catálogo clínico, enlazar por nombre del tipo CEHTA."""
    if validated_data.get('estudio_diagnostico'):
        return
    tipo = validated_data.get('tipo_estudio')
    nombre = getattr(tipo, 'nombre', None) if tipo else None
    if not nombre:
        return
    from catalogos.models import EstudioDiagnostico

    cat = EstudioDiagnostico.objects.filter(nombre__iexact=nombre, activo=True).first()
    if cat:
        validated_data['estudio_diagnostico'] = cat


@transaction.atomic
def crear_estudio(validated_data: dict, *, user) -> EstudioComplementario:
    data = dict(validated_data)
    tipo = data.get('tipo_actividad') or EstudioComplementario.TipoActividad.ESTUDIO
    assert_altas_proc_cirugia_deshabilitadas(tipo)
    if data.get('permite_multi_sesion'):
        raise ValidationError({'permite_multi_sesion': MSG_MULTI_SESION})
    data['permite_multi_sesion'] = False

    if tipo == EstudioComplementario.TipoActividad.PROCEDIMIENTO:
        cat = data.get('procedimiento_catalogo')
        if cat is None:
            raise ValidationError(
                {'procedimiento_catalogo': 'PROCEDIMIENTO exige procedimiento_catalogo.'}
            )
        data['clasificacion_quirurgica_snapshot'] = (
            EstudioComplementario.ClasificacionQuirurgicaSnapshot.NO_QUIRURGICO
        )
        data['tipo_estudio'] = None
        data['practica'] = None
        data['estudio_diagnostico'] = None
        data['cirugia_especialidad'] = None
        data['cirugia_procedimiento'] = None
        data['cirugia_abordaje'] = None
        data['cirugia_especialidad_snapshot'] = ''
        data['cirugia_procedimiento_snapshot'] = ''
        data['cirugia_abordaje_snapshot'] = ''
        data['anestesista_previsto'] = None
        validar_correspondencia_actividad(
            tipo_actividad=tipo,
            procedimiento_catalogo=cat,
            clasificacion_quirurgica_snapshot=data['clasificacion_quirurgica_snapshot'],
            permite_multi_sesion=False,
        )
    elif tipo == EstudioComplementario.TipoActividad.CIRUGIA:
        esp = data.get('cirugia_especialidad')
        proc_c = data.get('cirugia_procedimiento')
        abr = data.get('cirugia_abordaje')
        if esp is None or proc_c is None:
            raise ValidationError(
                {
                    'cirugia_procedimiento': (
                        'CIRUGIA exige especialidad y procedimiento del catálogo quirúrgico.'
                    )
                }
            )
        if data.get('anestesista_previsto') is None:
            raise ValidationError(
                {'anestesista_previsto': 'CIRUGIA exige anestesista previsto en el alta.'}
            )
        data['procedimiento_catalogo'] = None
        data['clasificacion_quirurgica_snapshot'] = (
            EstudioComplementario.ClasificacionQuirurgicaSnapshot.QUIRURGICO
        )
        data['tipo_estudio'] = None
        data['practica'] = None
        data['estudio_diagnostico'] = None
        data['cirugia_especialidad_snapshot'] = getattr(esp, 'nombre', '') or ''
        data['cirugia_procedimiento_snapshot'] = getattr(proc_c, 'nombre', '') or ''
        data['cirugia_abordaje_snapshot'] = getattr(abr, 'nombre', '') or '' if abr else ''
        validar_correspondencia_actividad(
            tipo_actividad=tipo,
            procedimiento_catalogo=None,
            clasificacion_quirurgica_snapshot=data['clasificacion_quirurgica_snapshot'],
            permite_multi_sesion=False,
            cirugia_especialidad=esp,
            cirugia_procedimiento=proc_c,
            cirugia_abordaje=abr,
        )
    else:
        # ESTUDIO (default): estructura limpia sin proc/cirugía.
        data['tipo_actividad'] = EstudioComplementario.TipoActividad.ESTUDIO
        data['procedimiento_catalogo'] = None
        data['cirugia_especialidad'] = None
        data['cirugia_procedimiento'] = None
        data['cirugia_abordaje'] = None
        data['cirugia_especialidad_snapshot'] = ''
        data['cirugia_procedimiento_snapshot'] = ''
        data['cirugia_abordaje_snapshot'] = ''
        data['anestesista_previsto'] = None
        data['clasificacion_quirurgica_snapshot'] = None
        _resolver_estudio_diagnostico(data)

    estudio = EstudioComplementario(**data)
    estudio.creado_por = user
    estudio.modificado_por = user
    if not estudio.fecha_solicitud:
        estudio.fecha_solicitud = timezone.now()
    estudio.full_clean()
    estudio.save()
    from estudios.sesion_sync import crear_sesion_inicial_post_alta

    crear_sesion_inicial_post_alta(estudio)
    _safe_audit(
        log_event,
        action='CREATE',
        actor=user,
        entity=estudio,
        after=safe_model_snapshot(estudio),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_complementario_create',
            'view': 'EstudioComplementarioViewSet',
            **_estudio_meta(estudio, estado=estudio.estado),
        },
    )
    return estudio


def _assert_puede_modificar_contenido(estudio: EstudioComplementario, user) -> None:
    if not usuario_puede_modificar_contenido_estudio(user, estudio):
        raise PermissionDenied(
            'No tiene permiso para modificar este estudio. '
            'Tras la validación solo puede editarlo quien lo realizó (o un administrador).'
        )


@transaction.atomic
def actualizar_estudio(estudio: EstudioComplementario, validated_data: dict, *, user) -> EstudioComplementario:
    _assert_puede_modificar_contenido(estudio, user)
    if estudio.es_terminal:
        raise ValidationError('El estudio no admite modificaciones en su estado actual.')
    protected_hit = [k for k in CAMPOS_A2_PROTEGIDOS if k in validated_data]
    if protected_hit:
        raise ValidationError({k: MSG_CAMPOS_PROTEGIDOS for k in protected_hit})
    before = safe_model_snapshot(estudio)
    for key, value in validated_data.items():
        setattr(estudio, key, value)
    estudio.modificado_por = user
    estudio.full_clean()
    estudio.save()
    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=estudio,
        before=before,
        after=safe_model_snapshot(estudio),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_complementario_update',
            'view': 'EstudioComplementarioViewSet',
            **_estudio_meta(estudio, estado=estudio.estado),
        },
    )
    return estudio


def _assert_admin(user) -> None:
    rol = str(getattr(user, 'rol', '') or '').lower()
    if not (getattr(user, 'is_superuser', False) or rol == 'admin'):
        raise PermissionDenied('Solo un administrador puede corregir la clasificación.')


@transaction.atomic
def corregir_clasificacion_snapshot(
    estudio: EstudioComplementario,
    *,
    clasificacion_quirurgica_snapshot: str,
    motivo: str,
    user,
) -> EstudioComplementario:
    """A2b: corrección admin compatible con tipo_actividad; TX + audit atómicos."""
    _assert_admin(user)
    motivo_limpio = (motivo or '').strip()
    if not motivo_limpio:
        raise ValidationError({'motivo': 'El motivo es obligatorio.'})

    tipo = estudio.tipo_actividad or EstudioComplementario.TipoActividad.ESTUDIO
    if tipo not in (
        EstudioComplementario.TipoActividad.PROCEDIMIENTO,
        EstudioComplementario.TipoActividad.CIRUGIA,
    ):
        raise ValidationError(
            {'tipo_actividad': 'Solo PROCEDIMIENTO o CIRUGIA admiten corrección de snapshot.'}
        )

    if estudio.estado in ESTADOS_POST_REALIZACION:
        raise ValidationError(
            {
                'estado': (
                    'No se puede corregir la clasificación tras realización, '
                    'informe, validación, entrega o anulación.'
                ),
            }
        )

    esperado = snapshot_esperado_para(tipo)
    snap = (clasificacion_quirurgica_snapshot or '').strip()
    if snap != esperado:
        raise ValidationError(
            {
                'clasificacion_quirurgica_snapshot': (
                    f'Para {tipo} el snapshot debe ser exactamente {esperado}.'
                ),
            }
        )

    before_snap = estudio.clasificacion_quirurgica_snapshot
    before = safe_model_snapshot(estudio)
    estudio.clasificacion_quirurgica_snapshot = snap
    estudio.modificado_por = user
    estudio.full_clean()
    estudio.save(
        update_fields=[
            'clasificacion_quirurgica_snapshot',
            'modificado_por',
            'updated_at',
        ]
    )
    # Audit en la misma TX (create directo: fallo → rollback; no on_commit diferido).
    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        before_state=before,
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_clasificacion_correccion',
            'view': 'EstudioComplementarioViewSet.corregir_clasificacion_snapshot',
            'motivo': motivo_limpio[:500],
            'snapshot_anterior': before_snap,
            'snapshot_nuevo': snap,
            'tipo_actividad': tipo,
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return estudio


def _auditar_cambio_estado(
    estudio: EstudioComplementario,
    *,
    user,
    accion: str,
    estado_anterior: str,
    estado_nuevo: str,
    extra: dict | None = None,
):
    meta = {
        'accion': accion,
        'view': 'EstudioComplementarioViewSet',
        'estado_anterior': estado_anterior,
        'estado_nuevo': estado_nuevo,
        **_estudio_meta(estudio),
    }
    if extra:
        meta.update(extra)
    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=estudio,
        after=safe_model_snapshot(estudio),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        module='estudios',
        metadata=meta,
    )


_TIPOS_RECURSO_ESTUDIO = frozenset({'SALA_PROCEDIMIENTO', 'SALA_HEMODINAMIA'})
_TIPOS_RECURSO_CIRUGIA = frozenset({'QUIROFANO', 'SALA_HEMODINAMIA'})


def _recurso_admitido_para_actividad(estudio, recurso) -> bool:
    tipo = getattr(estudio, 'tipo_actividad', None) or EstudioComplementario.TipoActividad.ESTUDIO
    if tipo == EstudioComplementario.TipoActividad.CIRUGIA:
        return recurso.tipo_recurso in _TIPOS_RECURSO_CIRUGIA
    return recurso.tipo_recurso in _TIPOS_RECURSO_ESTUDIO



def _motivo_turno_desde_estudio(estudio: EstudioComplementario) -> str:
    nombre = ''
    if estudio.tipo_actividad == EstudioComplementario.TipoActividad.PROCEDIMIENTO:
        cat = estudio.procedimiento_catalogo
        nombre = getattr(cat, 'nombre', None) or f'Procedimiento #{estudio.pk}'
        return f'Procedimiento: {nombre}'[:255]
    if estudio.tipo_estudio_id and estudio.tipo_estudio:
        nombre = estudio.tipo_estudio.nombre
    if not nombre:
        nombre = estudio.get_practica_display()
    return f'Estudio: {nombre}'[:255]


# --------------------------------------------------------------------------
# TURNOS-M08a: origen de la reserva y cobertura del turno de estudio.
# --------------------------------------------------------------------------
# ``origen_turno`` es el canal logístico del Turno (SISTEMA/TELEFONO/PRESENCIAL);
# no es ``EstudioComplementario.origen`` (INTERNO/EXTERNO, dato clínico de la orden).

MSG_ORIGEN_COBERTURA_FIJOS = (
    'El origen de la reserva y la cobertura se conservan del turno anterior; '
    'no se pueden cambiar al reasignar o reprogramar.'
)
MSG_RECURSO_OTRA_SEDE = 'El recurso pertenece a otra sede; su usuario no opera en ella.'


def assert_recurso_en_sedes_usuario(user, recurso, *, campo: str = 'recurso_id') -> None:
    """Sede institucional del recurso (``usuarios.sedes``); admin/sin sedes = sin filtro."""
    from usuarios.sedes import sedes_efectivas

    if recurso is None:
        return
    sedes = sedes_efectivas(user)
    if sedes is not None and getattr(recurso, 'ubicacion', None) not in sedes:
        raise ValidationError({campo: MSG_RECURSO_OTRA_SEDE})


MSG_TURNO_OTRA_SEDE = 'El turno vigente pertenece a otra sede; su usuario no opera en ella.'


def _assert_sedes_bajo_cerrojo(user, *, recurso_destino, turno_previo=None) -> None:
    """M08a: sede del personal ya con indicación → sesión → turno bloqueados.

    - ``turno_previo``: turno REAL de la sesión (no el espejo del estudio), p. ej. el
      liberado por «No asistiré» o el que se reprograma.
    - ``recurso_destino``: se relee su ubicación en BD tras el cerrojo del recurso.
    Admin / sin sedes = sin filtro (``sedes_efectivas``). Los circuitos del paciente
    (app/portal) no pasan por acá con su usuario.
    """
    from turnos.models import Recurso
    from usuarios.sedes import sedes_efectivas

    if (getattr(user, 'rol', '') or '').lower() == 'paciente':
        return  # circuito del paciente: sin restricción de sede del personal
    sedes = sedes_efectivas(user)
    if sedes is None:
        return
    if turno_previo is not None and turno_previo.recurso_id:
        ubic_prev = (
            Recurso.objects.filter(pk=turno_previo.recurso_id)
            .values_list('ubicacion', flat=True).first()
        )
        if ubic_prev not in sedes:
            raise ValidationError({'detail': MSG_TURNO_OTRA_SEDE})
    if recurso_destino is not None:
        ubic = (
            Recurso.objects.filter(pk=recurso_destino.pk)
            .values_list('ubicacion', flat=True).first()
        )
        if ubic not in sedes:
            raise ValidationError({'recurso_id': MSG_RECURSO_OTRA_SEDE})


def _exigir_origen_cobertura_conservados(turno_base, origen_turno, modalidad_cobertura) -> None:
    """Reasignación/reprogramación: valores enviados deben coincidir con el turno base."""
    errores = {}
    if origen_turno is not None and origen_turno != (turno_base.origen or ''):
        errores['origen_turno'] = MSG_ORIGEN_COBERTURA_FIJOS
    if modalidad_cobertura is not None and modalidad_cobertura != (
        turno_base.modalidad_cobertura or ''
    ):
        errores['modalidad_cobertura'] = MSG_ORIGEN_COBERTURA_FIJOS
    if errores:
        raise ValidationError(errores)


def _verificar_reagenda_compromiso(turno_previo, medico, paciente_id, recurso) -> None:
    """M09a2b1: reagenda de estudio con dinero (app o ventanilla) → mismo médico, titular,
    origen, cobertura y sala habilitada de la sede acordada. Mensajes sin datos sensibles."""
    from movil import caja_agenda

    try:
        caja_agenda.verificar_reagenda(
            turno_previo,
            medico_id=getattr(medico, 'pk', None),
            paciente_id=paciente_id,
            recurso_id=getattr(recurso, 'pk', None),
            origen=turno_previo.origen,
            modalidad=turno_previo.modalidad_cobertura,
        )
    except caja_agenda.CompromisoAgendaError as exc:
        raise ValidationError({exc.campo or 'detail': exc.message}) from None


@transaction.atomic
def asignar_turno_estudio(
    estudio: EstudioComplementario,
    *,
    user,
    recurso,
    fecha_hora_inicio,
    fecha_hora_fin,
    medico=None,
    sesion_id=None,
    estado_turno=None,
    origen_turno=None,
    modalidad_cobertura=None,
):
    """Asigna turno a la sesión del estudio.

    M08a: ``origen_turno``/``modalidad_cobertura`` opcionales (sin enviar = como antes:
    origen SISTEMA, cobertura sin informar). ``PRESENCIAL`` sin ``estado_turno`` nace
    RESERVADO para el aviso de la víspera (M07). En la reasignación tras «No asistiré»
    se conservan los del turno liberado (enviar otros valores → 400).
    """
    from turnos.models import Turno
    from estudios.sesion_sync import resolver_sesion_para_asignacion, sync_asignar_turno_a_sesion

    # Bloqueo consistente: indicación → sesión (A4).
    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    sesion = resolver_sesion_para_asignacion(estudio, sesion_id)
    # M07a: única excepción — sesión PENDIENTE cuyo turno quedó CANCELADO por
    # «No asistiré» del paciente. Se reemplaza ese vínculo y se registra el historial.
    turno_reemplazado = _turno_reasignable_tras_no_asistencia(sesion)
    # M08a: la reasignación tras «No asistiré» exige la sede del turno real liberado.
    _assert_sedes_bajo_cerrojo(user, recurso_destino=None, turno_previo=turno_reemplazado)

    multi = bool(estudio.permite_multi_sesion)
    if multi:
        if estudio.estado not in (
            EstudioComplementario.Estado.SOLICITADO,
            EstudioComplementario.Estado.CONFIRMADO,
        ):
            raise ValidationError(
                'Solo se puede asignar turno a estudios en estado Solicitado o Confirmado.'
            )
        if sesion.turno_id and turno_reemplazado is None:
            raise ValidationError('La sesión ya tiene un turno asignado.')
    elif turno_reemplazado is not None:
        if estudio.estado != EstudioComplementario.Estado.CONFIRMADO:
            raise ValidationError('Solo se puede asignar turno a estudios en estado Solicitado.')
        if estudio.turno_id not in (None, turno_reemplazado.pk):
            raise ValidationError('El estudio ya tiene un turno asignado.')
    else:
        if estudio.estado != EstudioComplementario.Estado.SOLICITADO:
            raise ValidationError('Solo se puede asignar turno a estudios en estado Solicitado.')
        if estudio.turno_id or sesion.turno_id:
            raise ValidationError('El estudio ya tiene un turno asignado.')

    if not _recurso_admitido_para_actividad(estudio, recurso):
        raise ValidationError(
            {'recurso_id': 'El recurso debe ser sala de procedimiento o hemodinamia.'}
        )
    if fecha_hora_fin and fecha_hora_fin <= fecha_hora_inicio:
        raise ValidationError(
            {'fecha_hora_fin': 'La fecha/hora de fin debe ser posterior al inicio.'}
        )

    tipo_act = getattr(estudio, 'tipo_actividad', None) or EstudioComplementario.TipoActividad.ESTUDIO
    medico_turno = medico or getattr(estudio, 'medico_solicitante', None)
    if tipo_act == EstudioComplementario.TipoActividad.ESTUDIO and estudio.tipo_estudio_id:
        if medico_turno is None:
            raise ValidationError(
                {'medico_id': 'Indicá el médico para el turno de estudio tipificado.'}
            )
        from estudios.pedido_paciente import validar_catalogo_agenda_estudio

        validar_catalogo_agenda_estudio(
            medico=medico_turno,
            tipo_estudio=estudio.tipo_estudio,
            recurso=recurso,
        )

    from estudios.disponibilidad import validar_disponibilidad_reserva_estudio
    from turnos.paciente_reserva import bloquear_paciente

    # Cerrojo del paciente antes de médico/recurso: la separación no compite con una
    # reserva CBU del mismo paciente.
    bloquear_paciente(estudio.paciente)
    tipificado = (
        tipo_act == EstudioComplementario.TipoActividad.ESTUDIO
        and bool(estudio.tipo_estudio_id)
    )
    validar_disponibilidad_reserva_estudio(
        medico=medico_turno,
        recurso=recurso,
        fecha_hora_inicio=fecha_hora_inicio,
        fecha_hora_fin=fecha_hora_fin,
        exigir_franja_estudio=tipificado,
    )
    # Sede destino releída con el recurso ya bloqueado (validar_disponibilidad...).
    _assert_sedes_bajo_cerrojo(user, recurso_destino=recurso)

    if turno_reemplazado is not None:
        _exigir_origen_cobertura_conservados(turno_reemplazado, origen_turno, modalidad_cobertura)
        origen_final = turno_reemplazado.origen
        modalidad_final = turno_reemplazado.modalidad_cobertura or ''
        # M09a2b1: con pago de app o cuenta de caja, la reasignación conserva médico,
        # titular y la sala/sede acordadas (el médico solicitante no sustituye al
        # prestador de la sesión con dinero). Sin compromiso: sin cambios.
        _verificar_reagenda_compromiso(
            turno_reemplazado, medico_turno, estudio.paciente_id, recurso,
        )
    else:
        origen_final = origen_turno or Turno.Origen.SISTEMA
        modalidad_final = modalidad_cobertura or ''

    if turno_reemplazado is not None and estado_turno is None:
        # Reasignación tras «No asistiré»: el nuevo turno vuelve a esperar la respuesta
        # del paciente (RESERVADO → segundo aviso presencial).
        estado_turno = Turno.Estado.RESERVADO
    if estado_turno is None and origen_final == Turno.Origen.PRESENCIAL:
        # M08a: ventanilla nace RESERVADO; el paciente confirma en el aviso (M07).
        estado_turno = Turno.Estado.RESERVADO
    estado_final = estado_turno or Turno.Estado.CONFIRMADO
    if estado_final not in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO):
        raise ValidationError({'estado_turno': 'Estado de turno no permitido.'})

    from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

    try:
        validar_separacion_paciente(
            paciente=estudio.paciente,
            inicio=fecha_hora_inicio,
            fin=fecha_hora_fin,
            recurso=recurso,
            estado=estado_final,
        )
    except SeparacionPacienteError as exc:
        raise ValidationError({'fecha_hora_inicio': exc.message}) from exc

    turno = Turno(
        paciente=estudio.paciente,
        medico=medico_turno,
        recurso=recurso,
        fecha_hora_inicio=fecha_hora_inicio,
        fecha_hora_fin=fecha_hora_fin,
        estado=estado_final,
        motivo_reserva=_motivo_turno_desde_estudio(estudio),
        # Reasignación: conserva origen (PRESENCIAL) y cobertura del turno liberado.
        origen=origen_final,
        modalidad_cobertura=modalidad_final,
    )
    turno.full_clean()
    turno.save()

    estudio.modificado_por = user
    anterior = estudio.estado
    if estudio.estado == EstudioComplementario.Estado.SOLICITADO:
        anterior = aplicar_transicion_estudio(
            estudio,
            accion='asignar_turno',
            nuevo_estado=EstudioComplementario.Estado.CONFIRMADO,
        )
    estudio.save(update_fields=['modificado_por', 'updated_at'])

    sync_asignar_turno_a_sesion(estudio, sesion, turno)

    extra_reasignacion = {}
    if turno_reemplazado is not None:
        HistorialTurnoSesionActividad.objects.create(
            sesion=sesion,
            turno_anterior=turno_reemplazado,
            turno_nuevo=turno,
            actor=user,
            motivo=MOTIVO_REASIGNACION_NO_ASISTENCIA,
        )
        extra_reasignacion = {
            'turno_anterior_id': turno_reemplazado.pk,
            'reasignacion_tras_no_asistencia': True,
        }

    # Auditoría atómica en TX (rollback si falla — A4).
    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_asignar_turno',
            'view': 'EstudioComplementarioViewSet',
            'turno_id': turno.pk,
            'sesion_id': sesion.pk,
            'numero_sesion': sesion.numero_sesion,
            'estado_anterior': anterior,
            'estado_nuevo': estudio.estado,
            'estado_turno': turno.estado,
            'origen_turno': turno.origen,
            'modalidad_cobertura': turno.modalidad_cobertura,
            **extra_reasignacion,
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return estudio


# --------------------------------------------------------------------------
# TURNOS-M07a: «No asistiré» del paciente en un turno presencial de estudio.
# --------------------------------------------------------------------------

MOTIVO_NO_ASISTENCIA_PACIENTE = 'Paciente informó desde la app que no asistirá'
MOTIVO_REASIGNACION_NO_ASISTENCIA = 'Reasignación tras «No asistiré» del paciente'


class NoEsTurnoDeEstudio(Exception):
    """El turno no está vinculado a una sesión de estudio (usar el camino de consulta)."""


class RespuestaEstudioConflicto(Exception):
    """El vínculo sesión/turno cambió o el estudio ya no admite la respuesta."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.message = message
        self.code = code


ACCION_AUDIT_NO_ASISTENCIA = 'estudio_no_asistencia_paciente'


def _evidencia_no_asistencia_estudio(estudio_id: int, sesion_id: int, turno_id: int) -> bool:
    """Evento atómico escrito por ``registrar_no_asistencia_turno_estudio`` para ese
    estudio, sesión y turno (una cancelación de staff o una anulación no lo dejan)."""
    return AuditEvent.objects.filter(
        entity_type=EstudioComplementario._meta.label,
        entity_id=str(estudio_id),
        success=True,
        metadata__accion=ACCION_AUDIT_NO_ASISTENCIA,
        metadata__sesion_id=sesion_id,
        metadata__turno_id=turno_id,
    ).exists()


def _turno_reasignable_tras_no_asistencia(sesion):
    """Turno CANCELADO por «No asistiré» del paciente en una sesión PENDIENTE (con
    evidencia de auditoría), bloqueado en orden estudio → sesión → turno; si no, ``None``."""
    from estudios.models import HistorialTurnoSesionActividad, SesionActividad
    from turnos.models import Turno

    if not sesion.turno_id or sesion.estado_sesion != SesionActividad.EstadoSesion.PENDIENTE:
        return None
    turno = Turno.objects.select_for_update().filter(pk=sesion.turno_id).first()
    if not _turno_cumple_reasignacion(sesion, turno):
        return None
    return turno


def _turno_cumple_reasignacion(sesion, turno) -> bool:
    from turnos.models import Turno

    if turno is None or turno.estado != Turno.Estado.CANCELADO:
        return False
    if HistorialTurnoSesionActividad.objects.filter(turno_anterior_id=turno.pk).exists():
        return False  # ya se reasignó una vez
    return _evidencia_no_asistencia_estudio(sesion.estudio_id, sesion.pk, turno.pk)


def sesion_reasignable_tras_no_asistencia(sesion) -> bool:
    """Lectura sin cerrojos (contrato del escritorio, M08a): misma regla que la
    excepción M07a de ``asignar_turno_estudio``. La acción revalida bajo lock."""
    from estudios.models import SesionActividad

    if not sesion.turno_id or sesion.estado_sesion != SesionActividad.EstadoSesion.PENDIENTE:
        return False
    return _turno_cumple_reasignacion(sesion, sesion.turno)


def ubicar_sesion_de_turno(turno_id: int):
    """``(estudio_id, sesion_id)`` del turno, sin bloquear; ``None`` si no es de estudio.

    Multisesión: por ``SesionActividad.turno``. Monosesión sin sesión materializada:
    por el espejo ``EstudioComplementario.turno``.
    """
    from estudios.models import SesionActividad

    fila = (
        SesionActividad.objects.filter(turno_id=turno_id)
        .values_list('estudio_id', 'pk')
        .first()
    )
    if fila:
        return fila
    estudio_id = (
        EstudioComplementario.objects.filter(turno_id=turno_id, permite_multi_sesion=False)
        .values_list('pk', flat=True)
        .first()
    )
    if estudio_id:
        return (estudio_id, None)
    return None


@transaction.atomic
def registrar_no_asistencia_turno_estudio(*, turno_id: int, user, validar, ubicacion=None):
    """Libera el turno de estudio por «No asistiré» sin anular la indicación clínica.

    Cerrojos en orden estudio → sesión → turno (compatible con asignar/reprogramar/
    anular). ``validar(turno) -> bool`` revalida la política del canal con el turno
    bloqueado (``True`` = ya aplicado, idempotente). Efectos, en una sola TX:

    - turno → CANCELADO vía ``turno_estado.cancelar_turno`` (motivo fijo, desde el
      módulo de estudios);
    - estudio sigue CONFIRMADO (sin ``anular_estudio``) y conserva la referencia al
      turno cancelado; la sesión vuelve a PENDIENTE para reasignación en ventanilla;
    - espejo sincronizado; auditoría atómica; otras sesiones e informes intactos.

    Devuelve ``(turno, applied)``.
    """
    from estudios.models import SesionActividad
    from estudios.sesion_sync import asegurar_sesion_uno, sincronizar_espejo_turno
    from turnos import turno_estado
    from turnos.models import Turno

    ubicacion = ubicacion or ubicar_sesion_de_turno(turno_id)
    if ubicacion is None:
        raise NoEsTurnoDeEstudio()
    estudio_id, sesion_id = ubicacion

    conflicto_horario = RespuestaEstudioConflicto(
        'Tu turno cambió. Revisá los datos actualizados antes de responder.',
        'horario_cambiado',
    )
    estudio = EstudioComplementario.objects.select_for_update().filter(pk=estudio_id).first()
    if estudio is None:
        raise conflicto_horario
    if sesion_id is None:
        sesion_id = asegurar_sesion_uno(estudio).pk
    sesion = (
        SesionActividad.objects.select_for_update()
        .filter(pk=sesion_id, estudio_id=estudio.pk)
        .first()
    )
    turno = Turno.objects.select_for_update().filter(pk=turno_id).first()
    if turno is None or sesion is None or sesion.turno_id != turno.pk:
        raise conflicto_horario

    if validar(turno):
        return turno, False

    if (
        estudio.estado != EstudioComplementario.Estado.CONFIRMADO
        or sesion.estado_sesion != SesionActividad.EstadoSesion.PROGRAMADA
    ):
        raise RespuestaEstudioConflicto(
            'Este turno ya no admite cambios desde la app.', 'no_vigente'
        )
    assert_circuito_estudio_legacy(estudio)

    estado_anterior_turno = turno.estado
    turno_estado.cancelar_turno(
        turno,
        actor=user,
        motivo=MOTIVO_NO_ASISTENCIA_PACIENTE,
        view_name='estudios.registrar_no_asistencia_turno_estudio',
        desde_modulo_estudios=True,
        extra_metadata={'respuesta_paciente': 'NO_ASISTIRE', 'canal': 'app_movil'},
    )
    sesion.estado_sesion = SesionActividad.EstadoSesion.PENDIENTE
    sesion.save(update_fields=['estado_sesion', 'updated_at'])
    sincronizar_espejo_turno(estudio)

    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': ACCION_AUDIT_NO_ASISTENCIA,
            'view': 'TurnosMovil.respuesta_asistencia',
            'turno_id': turno.pk,
            'sesion_id': sesion.pk,
            'numero_sesion': sesion.numero_sesion,
            'estado_turno_anterior': estado_anterior_turno,
            'estado_turno_nuevo': turno.estado,
            'estado_sesion_nuevo': sesion.estado_sesion,
            'estado_estudio': estudio.estado,
            'motivo': MOTIVO_NO_ASISTENCIA_PACIENTE,
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return turno, True


def _resolver_practica_estudio(*, tipo_estudio=None, practica=None) -> str:
    if tipo_estudio is not None:
        return tipo_estudio.practica
    if practica:
        return practica
    raise ValidationError(
        {'tipo_estudio': 'Indique el tipo de estudio o la práctica.'}
    )


@transaction.atomic
def agendar_turno_estudio_desde_agenda(
    *,
    user,
    paciente,
    recurso,
    fecha_hora_inicio,
    fecha_hora_fin,
    estudio=None,
    tipo_estudio=None,
    practica=None,
    origen=None,
    descripcion_clinica='',
    medico=None,
    sesion_id=None,
    origen_turno=None,
    modalidad_cobertura=None,
):
    """
    Turnera: asigna turno a un estudio ya solicitado (estudio_id) o crea uno nuevo
    (p. ej. pedido externo) y lo confirma en la misma operación.
    Alta nueva: siempre monosesión. sesion_id solo aplica al camino estudio existente.
    ``origen`` = origen clínico del estudio (INTERNO/EXTERNO); ``origen_turno`` y
    ``modalidad_cobertura`` = datos logísticos del Turno (M08a).
    """
    turno_kwargs = {'origen_turno': origen_turno, 'modalidad_cobertura': modalidad_cobertura}
    if estudio is not None:
        if estudio.paciente_id != paciente.id:
            raise ValidationError(
                {'estudio_id': 'El estudio seleccionado no corresponde al paciente.'}
            )
        # Validación tipificada ocurre dentro de asignar_turno_estudio
        # (medico o medico_solicitante + catálogo).
        return asignar_turno_estudio(
            estudio,
            user=user,
            recurso=recurso,
            fecha_hora_inicio=fecha_hora_inicio,
            fecha_hora_fin=fecha_hora_fin,
            medico=medico,
            sesion_id=sesion_id,
            **turno_kwargs,
        )

    practica_resuelta = _resolver_practica_estudio(
        tipo_estudio=tipo_estudio,
        practica=practica,
    )
    if origen is None:
        origen = EstudioComplementario.Origen.EXTERNO

    # Alta tipificada: validar catálogo antes de crear el estudio.
    if tipo_estudio is not None:
        if medico is None:
            raise ValidationError(
                {'medico_id': 'Indicá el médico para el turno de estudio tipificado.'}
            )
        from estudios.pedido_paciente import validar_catalogo_agenda_estudio

        validar_catalogo_agenda_estudio(
            medico=medico,
            tipo_estudio=tipo_estudio,
            recurso=recurso,
        )
    elif practica:
        # practica sin tipo_estudio no omite la tipificación: exigir tipo del catálogo.
        raise ValidationError(
            {
                'tipo_estudio': (
                    'Para agenda de estudios tipificados indique el tipo de estudio '
                    '(no solo la práctica). Configure médico, tipo y sala en el catálogo.'
                )
            }
        )

    nuevo = crear_estudio(
        {
            'paciente': paciente,
            'tipo_estudio': tipo_estudio,
            'practica': practica_resuelta,
            'origen': origen,
            'descripcion_clinica': descripcion_clinica or '',
        },
        user=user,
    )
    # Alta nueva: monosesión; no propagar sesion_id (sesión aún no elegible).
    return asignar_turno_estudio(
        nuevo,
        user=user,
        recurso=recurso,
        fecha_hora_inicio=fecha_hora_inicio,
        fecha_hora_fin=fecha_hora_fin,
        medico=medico,
        **turno_kwargs,
    )


@transaction.atomic
def marcar_realizado(
    estudio: EstudioComplementario,
    *,
    user,
    fecha_realizacion=None,
    profesional=None,
    recurso=None,
    anestesista=None,
    diagnostico_preoperatorio: str | None = None,
):
    """
    ESTUDIO: comportamiento previo (realizado_por = actor si no se indica profesional).
    PROCEDIMIENTO (C): profesional obligatorio; Atencion+Registro solo con turno o sala.
    CIRUGIA (D): profesional + anestesista + dx pre; siempre Atencion+RegistroQuirurgico.
    Actor (user) ≠ profesional: secretaría no queda como realizador clínico.
    """
    from estudios.sesion_sync import asegurar_sesion_uno, sync_realizar_sesion_uno
    from estudios.procedimiento_realizacion import ensure_atencion_y_registro_procedimiento
    from estudios.cirugia_realizacion import ensure_atencion_y_registro_quirurgico
    from estudios.access import usuario_puede_marcar_realizado

    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if not usuario_puede_marcar_realizado(user):
        raise PermissionDenied('No tiene permiso para marcar como realizado.')

    if estudio.estado == EstudioComplementario.Estado.REALIZADO:
        # Idempotencia: ya realizado.
        return estudio

    assert_paciente_identidad_para_realizacion(estudio.paciente)

    tipo = estudio.tipo_actividad or EstudioComplementario.TipoActividad.ESTUDIO
    profesional_user = None
    if tipo in (
        EstudioComplementario.TipoActividad.PROCEDIMIENTO,
        EstudioComplementario.TipoActividad.CIRUGIA,
    ):
        msg_prof = (
            MSG_PROFESIONAL_CIRUGIA_REQUERIDO
            if tipo == EstudioComplementario.TipoActividad.CIRUGIA
            else MSG_PROFESIONAL_REQUERIDO
        )
        if profesional is None:
            raise ValidationError({'profesional_id': msg_prof})
        profesional_user = getattr(profesional, 'user', None)
        if profesional_user is None:
            raise ValidationError(
                {
                    'profesional_id': (
                        'El profesional responsable debe tener usuario de sistema '
                        'vinculado para el circuito clínico.'
                    )
                }
            )
        if tipo == EstudioComplementario.TipoActividad.CIRUGIA:
            if anestesista is None:
                raise ValidationError({'anestesista_id': MSG_ANESTESISTA_REQUERIDO})
            if not (diagnostico_preoperatorio or '').strip():
                raise ValidationError({'diagnostico_preoperatorio': MSG_DX_PRE_REQUERIDO})
    elif profesional is not None:
        profesional_user = getattr(profesional, 'user', None) or user
    else:
        profesional_user = user

    from estudios.models import SesionActividad

    sesion = asegurar_sesion_uno(estudio)
    sesion = SesionActividad.objects.select_for_update().filter(pk=sesion.pk).first()

    atencion = None
    registro = None
    if tipo == EstudioComplementario.TipoActividad.PROCEDIMIENTO:
        atencion, registro = ensure_atencion_y_registro_procedimiento(
            estudio=estudio,
            sesion=sesion,
            medico=profesional,
            recurso=recurso,
            actor=user,
        )
        estudio.refresh_from_db()
    elif tipo == EstudioComplementario.TipoActividad.CIRUGIA:
        atencion, registro = ensure_atencion_y_registro_quirurgico(
            estudio=estudio,
            sesion=sesion,
            medico=profesional,
            anestesista=anestesista,
            diagnostico_preoperatorio=diagnostico_preoperatorio or '',
            recurso=recurso,
            actor=user,
        )
        estudio.refresh_from_db()

    estudio.fecha_realizacion = fecha_realizacion or timezone.now()
    estudio.modificado_por = user
    estudio.realizado_por = profesional_user
    estudio.full_clean()
    anterior = aplicar_transicion_estudio(
        estudio,
        accion='marcar_realizado',
        nuevo_estado=EstudioComplementario.Estado.REALIZADO,
    )
    fields = [
        'fecha_realizacion',
        'modificado_por',
        'realizado_por',
        'updated_at',
    ]
    if tipo in (
        EstudioComplementario.TipoActividad.PROCEDIMIENTO,
        EstudioComplementario.TipoActividad.CIRUGIA,
    ):
        fields.insert(-1, 'atencion')
    estudio.save(update_fields=fields)

    sync_realizar_sesion_uno(
        estudio,
        fecha_realizacion=estudio.fecha_realizacion,
        realizado_por=estudio.realizado_por,
    )
    # Auditoría atómica (C/A4/B/D): fallo → rollback de realización/atención/registro.
    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_marcar_realizado',
            'view': 'EstudioComplementarioViewSet',
            'estado_anterior': anterior,
            'estado_nuevo': estudio.estado,
            'tipo_actividad': tipo,
            'profesional_id': getattr(profesional, 'pk', None),
            'anestesista_id': getattr(anestesista, 'pk', None),
            'actor_id': getattr(user, 'pk', None),
            'atencion_id': getattr(atencion, 'pk', None),
            'registro_procedimiento_id': (
                getattr(registro, 'pk', None)
                if tipo == EstudioComplementario.TipoActividad.PROCEDIMIENTO
                else None
            ),
            'registro_quirurgico_id': (
                getattr(registro, 'pk', None)
                if tipo == EstudioComplementario.TipoActividad.CIRUGIA
                else None
            ),
            'recurso_id': getattr(recurso, 'pk', None),
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return estudio


@transaction.atomic
def anular_estudio(estudio: EstudioComplementario, *, user, motivo: str):
    """B: anula solicitud previa a realización y libera reserva vigente (CANCELADO)."""
    from turnos.models import Turno
    from turnos import turno_estado
    from estudios.sesion_sync import asegurar_sesion_uno, sync_anular_sesion_uno

    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if not motivo or not str(motivo).strip():
        raise ValidationError({'motivo_anulacion': 'El motivo de anulación es obligatorio.'})
    motivo_limpio = motivo.strip()

    if estudio.estado not in (
        EstudioComplementario.Estado.SOLICITADO,
        EstudioComplementario.Estado.CONFIRMADO,
    ):
        raise ValidationError(
            'Solo se puede anular un estudio en estado Solicitado o Confirmado '
            '(antes de la realización).'
        )

    from estudios.models import SesionActividad

    sesion = asegurar_sesion_uno(estudio)
    sesion = SesionActividad.objects.select_for_update().filter(pk=sesion.pk).first()
    turno_id = sesion.turno_id or estudio.turno_id
    turno = None
    if turno_id:
        turno = Turno.objects.select_for_update().filter(pk=turno_id).first()

    estudio.motivo_anulacion = motivo_limpio
    estudio.modificado_por = user
    anterior = aplicar_transicion_estudio(
        estudio,
        accion='anular',
        nuevo_estado=EstudioComplementario.Estado.ANULADO,
    )
    estudio.save(update_fields=['motivo_anulacion', 'modificado_por', 'updated_at'])
    sync_anular_sesion_uno(estudio)

    if turno is not None and turno.estado in (
        Turno.Estado.RESERVADO,
        Turno.Estado.CONFIRMADO,
        Turno.Estado.DISPONIBLE,
    ):
        turno_estado.cancelar_turno(
            turno,
            actor=user,
            motivo=motivo_limpio,
            view_name='estudios.anular_estudio',
            desde_modulo_estudios=True,
        )

    _auditar_cambio_estado(
        estudio,
        user=user,
        accion='estudio_anular',
        estado_anterior=anterior,
        estado_nuevo=estudio.estado,
    )
    return estudio


@transaction.atomic
def reprogramar_turno_estudio(
    estudio: EstudioComplementario,
    *,
    user,
    recurso,
    fecha_hora_inicio,
    fecha_hora_fin,
    motivo: str,
    medico=None,
    sesion_id=None,
    origen_turno=None,
    modalidad_cobertura=None,
):
    """
    B: turno nuevo + cancelar anterior + historial + sync + auditoría en una TX.
    Fallo → rollback; reserva anterior intacta.
    M08a: el turno nuevo conserva origen y cobertura del anterior (valores distintos → 400).
    """
    from turnos.models import Turno
    from turnos import turno_estado
    from estudios.disponibilidad import validar_disponibilidad_reserva_estudio
    from estudios.sesion_sync import (
        resolver_sesion_para_asignacion,
        sincronizar_espejo_turno,
    )

    if not motivo or not str(motivo).strip():
        raise ValidationError({'motivo': 'El motivo de reprogramación es obligatorio.'})
    motivo_limpio = motivo.strip()

    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)

    if estudio.estado != EstudioComplementario.Estado.CONFIRMADO:
        raise ValidationError(
            'Solo se puede reprogramar un estudio en estado Confirmado.'
        )

    sesion = resolver_sesion_para_asignacion(estudio, sesion_id)
    if not sesion.turno_id:
        raise ValidationError('La sesión no tiene un turno vigente para reprogramar.')

    turno_anterior = Turno.objects.select_for_update().get(pk=sesion.turno_id)
    # M08a: sede del turno REAL de la sesión (no del espejo), bajo cerrojo.
    _assert_sedes_bajo_cerrojo(user, recurso_destino=None, turno_previo=turno_anterior)
    if turno_anterior.estado not in (
        Turno.Estado.RESERVADO,
        Turno.Estado.CONFIRMADO,
    ):
        raise ValidationError(
            'No hay una reserva vigente para reprogramar.'
        )
    _exigir_origen_cobertura_conservados(turno_anterior, origen_turno, modalidad_cobertura)

    if not _recurso_admitido_para_actividad(estudio, recurso):
        raise ValidationError(
            {'recurso_id': 'El recurso debe ser sala de procedimiento o hemodinamia.'}
        )

    medico_efectivo = medico if medico is not None else turno_anterior.medico
    from turnos.paciente_reserva import bloquear_paciente

    # Cerrojo del paciente antes de médico/recurso (separación vs. reservas CBU).
    bloquear_paciente(estudio.paciente)
    tipificado = (
        getattr(estudio, 'tipo_actividad', None) == EstudioComplementario.TipoActividad.ESTUDIO
        and bool(estudio.tipo_estudio_id)
    )
    validar_disponibilidad_reserva_estudio(
        medico=medico_efectivo,
        recurso=recurso,
        fecha_hora_inicio=fecha_hora_inicio,
        fecha_hora_fin=fecha_hora_fin,
        excluir_turno_id=turno_anterior.pk,
        exigir_franja_estudio=tipificado,
    )
    _assert_sedes_bajo_cerrojo(user, recurso_destino=recurso)
    # M09a2b1: con pago de app o cuenta de caja, mismo médico, titular, origen, cobertura
    # y sala habilitada de la sede acordada. Sin compromiso: sin cambios.
    _verificar_reagenda_compromiso(turno_anterior, medico_efectivo, estudio.paciente_id, recurso)

    from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

    try:
        validar_separacion_paciente(
            paciente=estudio.paciente,
            inicio=fecha_hora_inicio,
            fin=fecha_hora_fin,
            recurso=recurso,
            excluir_turno_id=turno_anterior.pk,
            estado=Turno.Estado.RESERVADO,
        )
    except SeparacionPacienteError as exc:
        raise ValidationError({'fecha_hora_inicio': exc.message}) from exc

    pedir_aceptacion = bool(estudio.paciente_id)
    turno_nuevo = Turno(
        paciente=estudio.paciente,
        medico=medico_efectivo,
        recurso=recurso,
        fecha_hora_inicio=fecha_hora_inicio,
        fecha_hora_fin=fecha_hora_fin,
        estado=Turno.Estado.RESERVADO if pedir_aceptacion else Turno.Estado.CONFIRMADO,
        motivo_reserva=_motivo_turno_desde_estudio(estudio),
        requiere_aceptacion_paciente=pedir_aceptacion,
        origen=turno_anterior.origen or Turno.Origen.SISTEMA,
        modalidad_cobertura=turno_anterior.modalidad_cobertura or '',
    )
    turno_nuevo.full_clean()
    turno_nuevo.save()

    turno_estado.cancelar_turno(
        turno_anterior,
        actor=user,
        motivo=motivo_limpio,
        view_name='estudios.reprogramar_turno_estudio',
        desde_modulo_estudios=True,
    )

    from estudios.models import SesionActividad

    sesion.turno = turno_nuevo
    if sesion.estado_sesion == SesionActividad.EstadoSesion.PENDIENTE:
        sesion.estado_sesion = SesionActividad.EstadoSesion.PROGRAMADA
    sesion.save(update_fields=['turno', 'estado_sesion', 'updated_at'])
    sincronizar_espejo_turno(estudio)

    HistorialTurnoSesionActividad.objects.create(
        sesion=sesion,
        turno_anterior=turno_anterior,
        turno_nuevo=turno_nuevo,
        actor=user,
        motivo=motivo_limpio,
    )

    estudio.modificado_por = user
    estudio.save(update_fields=['modificado_por', 'updated_at'])

    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_reprogramar_turno',
            'view': 'EstudioComplementarioViewSet',
            'turno_anterior_id': turno_anterior.pk,
            'turno_nuevo_id': turno_nuevo.pk,
            'sesion_id': sesion.pk,
            'numero_sesion': sesion.numero_sesion,
            'motivo': motivo_limpio,
            'requiere_aceptacion_paciente': pedir_aceptacion,
            'origen_turno': turno_nuevo.origen,
            'modalidad_cobertura': turno_nuevo.modalidad_cobertura,
            **_estudio_meta(estudio),
        },
        success=True,
    )

    # Aviso al paciente (push + WhatsApp); fallos de canal no revierten la reprogramación.
    try:
        from turnos.notificar_reprogramacion import notificar_reprogramacion

        turno_notif = (
            Turno.objects.select_related('paciente', 'medico')
            .filter(pk=turno_nuevo.pk)
            .first()
        )
        if turno_notif is not None:
            notificar_reprogramacion(turno_notif)
    except Exception:
        logger.exception(
            'Fallo notificando reprogramación de estudio turno_id=%s',
            turno_nuevo.pk,
        )

    return estudio


def _informe_vigente_validado(estudio: EstudioComplementario) -> InformeEstudioComplementario | None:
    return (
        InformeEstudioComplementario.objects.filter(
            estudio=estudio,
            es_vigente=True,
            estado=InformeEstudioComplementario.EstadoInforme.VALIDADO,
        )
        .order_by('-version')
        .first()
    )


@transaction.atomic
def entregar_estudio(estudio: EstudioComplementario, *, user):
    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if not usuario_puede_entregar_estudio(user, estudio):
        raise PermissionDenied('No tiene permiso para entregar este estudio.')
    informe_vig = _informe_vigente_validado(estudio)
    if not informe_vig:
        raise ValidationError('Entregar requiere un informe validado vigente.')
    if estudio.estado != EstudioComplementario.Estado.VALIDADO:
        raise ValidationError('El estudio debe estar en estado VALIDADO para entregar.')

    cierre_hist = None
    if estudio.tipo_actividad == EstudioComplementario.TipoActividad.CIRUGIA:
        if (
            not estudio.protocolo_cierre_informe_id
            or estudio.protocolo_cierre_informe_id != informe_vig.pk
            or not estudio.cerrado_por_id
            or not estudio.fecha_cierre
        ):
            raise ValidationError(MSG_ENTREGA_SIN_CIERRE)
        cierre_hist = (
            HistorialCierreEstudioComplementario.objects.filter(
                estudio=estudio,
                informe_id=informe_vig.pk,
            )
            .order_by('-fecha_cierre', '-id')
            .first()
        )

    anterior = aplicar_transicion_estudio(
        estudio,
        accion='entregar',
        nuevo_estado=EstudioComplementario.Estado.ENTREGADO,
    )
    estudio.modificado_por = user
    estudio.save(update_fields=['modificado_por', 'updated_at'])

    if estudio.tipo_actividad == EstudioComplementario.TipoActividad.CIRUGIA:
        HistorialEntregaEstudioComplementario.objects.create(
            estudio=estudio,
            informe=informe_vig,
            version_protocolo=informe_vig.version,
            entregado_por=user,
            fecha_entrega=timezone.now(),
            cierre=cierre_hist,
        )

    _auditar_cambio_estado(
        estudio,
        user=user,
        accion='estudio_entregar',
        estado_anterior=anterior,
        estado_nuevo=estudio.estado,
    )
    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_entregar',
            'view': 'EstudioComplementarioViewSet.entregar',
            'informe_id': informe_vig.pk,
            'version_protocolo': informe_vig.version,
            'cierre_historial_id': getattr(cierre_hist, 'pk', None),
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return estudio


@transaction.atomic
def cerrar_cirugia(estudio: EstudioComplementario, *, user):
    """D: cierre administrativo. Gate: protocolo completo y validado. Idempotente por version."""
    estudio = EstudioComplementario.objects.select_for_update().get(pk=estudio.pk)
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if estudio.tipo_actividad != EstudioComplementario.TipoActividad.CIRUGIA:
        raise ValidationError({'tipo_actividad': 'El cierre administrativo aplica solo a CIRUGIA.'})
    if not usuario_puede_cerrar_cirugia(user, estudio):
        raise PermissionDenied('No tiene permiso para cerrar esta cirugia.')
    if estudio.estado != EstudioComplementario.Estado.VALIDADO:
        raise ValidationError('La cirugia debe estar VALIDADA para cerrar.')

    informe = (
        InformeEstudioComplementario.objects.select_for_update()
        .filter(
            estudio=estudio,
            es_vigente=True,
            estado=InformeEstudioComplementario.EstadoInforme.VALIDADO,
        )
        .order_by('-version')
        .first()
    )
    if informe is None or not (informe.texto or '').strip():
        raise ValidationError(MSG_CIERRE_PROTOCOLO)
    if not informe.validado_por_id or not informe.fecha_validacion:
        raise ValidationError(MSG_CIERRE_PROTOCOLO)

    if (
        estudio.protocolo_cierre_informe_id == informe.pk
        and estudio.cerrado_por_id
        and estudio.fecha_cierre
    ):
        return estudio

    ahora = timezone.now()
    hist = HistorialCierreEstudioComplementario.objects.create(
        estudio=estudio,
        informe=informe,
        version_protocolo=informe.version,
        cerrado_por=user,
        fecha_cierre=ahora,
    )
    estudio.cerrado_por = user
    estudio.fecha_cierre = ahora
    estudio.protocolo_cierre_informe = informe
    estudio.modificado_por = user
    estudio.save(
        update_fields=[
            'cerrado_por',
            'fecha_cierre',
            'protocolo_cierre_informe',
            'modificado_por',
            'updated_at',
        ]
    )
    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='estudios',
        entity_type=estudio._meta.label,
        entity_id=str(estudio.pk),
        entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
        after_state=safe_model_snapshot(estudio),
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': 'estudio_cerrar_cirugia',
            'view': 'EstudioComplementarioViewSet.cerrar',
            'informe_id': informe.pk,
            'version_protocolo': informe.version,
            'validado_por_id': informe.validado_por_id,
            'fecha_validacion': (
                informe.fecha_validacion.isoformat() if informe.fecha_validacion else None
            ),
            'cerrado_por_id': user.pk,
            'fecha_cierre': ahora.isoformat(),
            'historial_cierre_id': hist.pk,
            **_estudio_meta(estudio),
        },
        success=True,
    )
    return estudio


_ORIGENES_ASOCIAR_ARCHIVO = frozenset({
    EstudioComplementario.Origen.EXTERNO,
    EstudioComplementario.Origen.IMPORTADO_HISTORICO,
})


@transaction.atomic
def asociar_archivo(
    estudio: EstudioComplementario,
    *,
    user,
    archivo_medico_id: int,
    tipo_rol: str = ArchivoEstudioComplementario.TipoRol.OTRO,
    descripcion: str = '',
    orden: int = 0,
    es_principal: bool = False,
) -> ArchivoEstudioComplementario:
    _assert_puede_modificar_contenido(estudio, user)
    if estudio.es_terminal:
        raise ValidationError('No se pueden asociar archivos a un estudio terminal.')
    if estudio.origen not in _ORIGENES_ASOCIAR_ARCHIVO:
        raise ValidationError(
            'Los estudios hechos en la clínica deben subir el archivo desde el estudio '
            '(no asociar desde Archivos). La asociación solo aplica a estudios externos '
            'o importados históricos.'
        )
    try:
        archivo_medico = ArchivoMedico.objects.get(pk=archivo_medico_id)
    except ArchivoMedico.DoesNotExist as exc:
        raise ValidationError({'archivo_medico_id': 'Archivo médico no encontrado.'}) from exc

    vinculo = ArchivoEstudioComplementario(
        estudio=estudio,
        archivo_medico=archivo_medico,
        tipo_rol=tipo_rol,
        descripcion=descripcion or '',
        orden=orden,
        es_principal=es_principal,
        subido_por=user,
    )
    vinculo.full_clean()
    vinculo.save()
    _safe_audit(
        log_event,
        action='CREATE',
        actor=user,
        entity=vinculo,
        after=safe_model_snapshot(vinculo),
        entity_repr=f'estudios.ArchivoEstudioComplementario:{vinculo.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_archivo_asociar',
            'view': 'EstudioComplementarioViewSet.agregar_archivo',
            'archivo_estudio_id': vinculo.pk,
            'archivo_medico_id': archivo_medico.pk,
            **_estudio_meta(estudio),
        },
    )
    return vinculo


@transaction.atomic
def subir_archivo_estudio(
    estudio: EstudioComplementario,
    *,
    user,
    archivo,
    titulo: str,
    tipo_archivo: str = 'PDF',
    tipo_rol: str = ArchivoEstudioComplementario.TipoRol.OTRO,
    descripcion: str = '',
    orden: int = 0,
    es_principal: bool = False,
) -> ArchivoEstudioComplementario:
    """Crea ArchivoMedico (sin consulta/atención) y lo vincula al estudio."""
    _assert_puede_modificar_contenido(estudio, user)
    if estudio.es_terminal:
        raise ValidationError('No se pueden subir archivos a un estudio terminal.')
    if not archivo:
        raise ValidationError({'archivo': 'Debe adjuntar un archivo.'})

    titulo_clean = (titulo or '').strip() or getattr(archivo, 'name', None) or 'Archivo de estudio'
    tipos_ok = {c[0] for c in ArchivoMedico.TIPO_CHOICES}
    if tipo_archivo not in tipos_ok:
        raise ValidationError({'tipo_archivo': 'Tipo de archivo no válido.'})

    archivo_medico = ArchivoMedico(
        paciente=estudio.paciente,
        titulo=titulo_clean[:200],
        descripcion=descripcion or '',
        tipo_archivo=tipo_archivo,
        archivo=archivo,
        subido_por=user,
    )
    archivo_medico.full_clean()
    archivo_medico.save()

    vinculo = ArchivoEstudioComplementario(
        estudio=estudio,
        archivo_medico=archivo_medico,
        tipo_rol=tipo_rol,
        descripcion=descripcion or '',
        orden=orden,
        es_principal=es_principal,
        subido_por=user,
    )
    vinculo.full_clean()
    vinculo.save()
    _safe_audit(
        log_event,
        action='CREATE',
        actor=user,
        entity=vinculo,
        after=safe_model_snapshot(vinculo),
        entity_repr=f'estudios.ArchivoEstudioComplementario:{vinculo.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_archivo_subir',
            'view': 'EstudioComplementarioViewSet.subir_archivo',
            'archivo_estudio_id': vinculo.pk,
            'archivo_medico_id': archivo_medico.pk,
            **_estudio_meta(estudio),
        },
    )
    return vinculo


@transaction.atomic
def quitar_archivo_estudio(
    estudio: EstudioComplementario,
    *,
    user,
    archivo_estudio_id: int,
) -> dict:
    """
    Quita el archivo del estudio (elimina el vínculo).

    Si el ArchivoMedico fue subido solo para este estudio (sin consulta/atención
    y sin otros vínculos), también se elimina ese registro para que no reaparezca
    en el menú Archivos. Archivos traídos por el paciente (asociados) solo se
    desvinculan.
    """
    _assert_puede_modificar_contenido(estudio, user)
    if estudio.es_terminal:
        raise ValidationError('No se pueden quitar archivos de un estudio terminal.')
    try:
        vinculo = estudio.archivos_estudio.select_related('archivo_medico').get(
            pk=archivo_estudio_id
        )
    except ArchivoEstudioComplementario.DoesNotExist as exc:
        raise ValidationError({'archivo_estudio_id': 'Archivo no vinculado a este estudio.'}) from exc

    archivo_medico = vinculo.archivo_medico
    archivo_medico_id = archivo_medico.pk
    before = safe_model_snapshot(vinculo)
    _safe_audit(
        log_event,
        action='DELETE',
        actor=user,
        entity=vinculo,
        before=before,
        entity_repr=f'estudios.ArchivoEstudioComplementario:{vinculo.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_archivo_quitar',
            'view': 'EstudioComplementarioViewSet.quitar_archivo',
            'archivo_estudio_id': vinculo.pk,
            'archivo_medico_id': archivo_medico_id,
            **_estudio_meta(estudio),
        },
    )
    vinculo.delete()

    eliminado_archivo_medico = False
    # Solo borrar el ArchivoMedico si nació como carga del estudio interno
    # (huérfano). Archivos asociados (externos) se desvinculan y quedan en Archivos.
    es_huerfano_estudio = (
        estudio.origen == EstudioComplementario.Origen.INTERNO
        and archivo_medico.consulta_id is None
        and archivo_medico.atencion_id is None
        and not archivo_medico.vinculos_estudio.exists()
    )
    if es_huerfano_estudio:
        before_am = safe_model_snapshot(archivo_medico)
        # Quitar fichero del storage si existe (best-effort).
        try:
            if archivo_medico.archivo:
                archivo_medico.archivo.delete(save=False)
        except Exception:  # pragma: no cover
            logger.exception('No se pudo borrar el fichero físico del ArchivoMedico huérfano')
        archivo_medico.delete()
        eliminado_archivo_medico = True
        _safe_audit(
            log_event,
            action='DELETE',
            actor=user,
            entity=None,
            before=before_am,
            entity_repr=f'archivos_medicos.ArchivoMedico:{archivo_medico_id}',
            module='estudios',
            metadata={
                'accion': 'estudio_archivo_medico_huerfano_eliminar',
                'view': 'EstudioComplementarioViewSet.quitar_archivo',
                'archivo_medico_id': archivo_medico_id,
                **_estudio_meta(estudio),
            },
        )

    return {
        'ok': True,
        'archivo_estudio_id': archivo_estudio_id,
        'archivo_medico_id': archivo_medico_id,
        'archivo_medico_eliminado': eliminado_archivo_medico,
    }


def servir_descarga_archivo_estudio(vinculo: ArchivoEstudioComplementario, *, user):
    archivo = vinculo.archivo_medico
    if not archivo.archivo:
        raise ValidationError('Archivo no encontrado en el servidor.')

    try:
        storage_path = archivo.archivo.path
    except Exception as exc:
        raise ValidationError('Archivo no encontrado en el servidor.') from exc

    if not os.path.exists(storage_path):
        logger.error('Archivo clínico ausente en almacenamiento (estudio)')
        raise ValidationError('Archivo no encontrado en el servidor.')

    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=vinculo,
        after=safe_model_snapshot(vinculo),
        entity_repr=f'estudios.ArchivoEstudioComplementario:{vinculo.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_archivo_download',
            'view': 'EstudioComplementarioViewSet.download_archivo',
            'archivo_estudio_id': vinculo.pk,
            'archivo_medico_id': archivo.pk,
            **_estudio_meta(vinculo.estudio),
        },
    )

    response = FileResponse(open(storage_path, 'rb'), content_type='application/octet-stream')
    nombre_descarga = os.path.basename(archivo.archivo.name) or 'archivo'
    nombre_descarga = nombre_descarga.replace('"', '_')
    response['Content-Disposition'] = f'attachment; filename="{nombre_descarga}"'
    return response


def _vincular_informe_a_registro_procedimiento(
    informe: InformeEstudioComplementario,
    estudio: EstudioComplementario,
) -> None:
    """C: canónico = informe; FK al RegistroProcedimiento si existe (sin copiar texto)."""
    if estudio.tipo_actividad != EstudioComplementario.TipoActividad.PROCEDIMIENTO:
        return
    if not estudio.atencion_id:
        return
    from turnos.models import RegistroProcedimiento

    reg = RegistroProcedimiento.objects.filter(pk=estudio.atencion_id).first()
    if reg is None:
        return
    if informe.registro_procedimiento_id != reg.pk:
        informe.registro_procedimiento = reg
        informe.save(update_fields=['registro_procedimiento', 'updated_at'])


def _vincular_informe_a_registro_quirurgico(
    informe: InformeEstudioComplementario,
    estudio: EstudioComplementario,
) -> None:
    """D: canónico = informe; FK al RegistroQuirurgico si existe."""
    if estudio.tipo_actividad != EstudioComplementario.TipoActividad.CIRUGIA:
        return
    if not estudio.atencion_id:
        return
    from turnos.models import RegistroQuirurgico

    reg = RegistroQuirurgico.objects.filter(pk=estudio.atencion_id).first()
    if reg is None:
        return
    if informe.registro_quirurgico_id != reg.pk:
        informe.registro_quirurgico = reg
        informe.save(update_fields=['registro_quirurgico', 'updated_at'])


def _sincronizar_proyeccion_protocolo_cirugia(
    informe: InformeEstudioComplementario,
    estudio: EstudioComplementario,
) -> None:
    """D: unica via de escritura de RegistroQuirurgico.protocolo_quirurgico en circuito modulo."""
    if estudio.tipo_actividad != EstudioComplementario.TipoActividad.CIRUGIA:
        return
    from estudios.cirugia_realizacion import sincronizar_proyeccion_protocolo
    from turnos.models import RegistroQuirurgico

    reg = None
    if informe.registro_quirurgico_id:
        reg = RegistroQuirurgico.objects.filter(pk=informe.registro_quirurgico_id).first()
    elif estudio.atencion_id:
        reg = RegistroQuirurgico.objects.filter(pk=estudio.atencion_id).first()
    if reg is None:
        return
    sincronizar_proyeccion_protocolo(reg, informe.texto or '')


def _invalidar_cierre_actual_cirugia(estudio: EstudioComplementario) -> None:
    """Tras rectificacion: conserva historial; limpia cierre vigente."""
    if estudio.tipo_actividad != EstudioComplementario.TipoActividad.CIRUGIA:
        return
    if not (
        estudio.cerrado_por_id
        or estudio.fecha_cierre
        or estudio.protocolo_cierre_informe_id
    ):
        return
    estudio.cerrado_por = None
    estudio.fecha_cierre = None
    estudio.protocolo_cierre_informe = None
    estudio.save(
        update_fields=[
            'cerrado_por',
            'fecha_cierre',
            'protocolo_cierre_informe',
            'updated_at',
        ]
    )


@transaction.atomic
def crear_informe(
    estudio: EstudioComplementario,
    *,
    user,
    texto: str = '',
    tipo: str = InformeEstudioComplementario.TipoInforme.FINAL,
) -> InformeEstudioComplementario:
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    _assert_puede_modificar_contenido(estudio, user)
    _exigir_estado_estudio(
        estudio,
        _ESTADOS_CREAR_EMITIR_INFORME,
        'Solo se puede crear un informe cuando el estudio está REALIZADO o INFORMADO.',
    )
    informe = InformeEstudioComplementario(
        estudio=estudio,
        version=_siguiente_version_informe(estudio.pk),
        texto=texto or '',
        tipo=tipo,
        creado_por=user,
        es_vigente=False,
    )
    informe.save()
    _vincular_informe_a_registro_procedimiento(informe, estudio)
    _vincular_informe_a_registro_quirurgico(informe, estudio)
    _sincronizar_proyeccion_protocolo_cirugia(informe, estudio)
    _safe_audit(
        log_event,
        action='CREATE',
        actor=user,
        entity=informe,
        after=_informe_snapshot(informe),
        entity_repr=f'estudios.InformeEstudioComplementario:{informe.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_informe_create',
            'view': 'EstudioComplementarioViewSet.informes',
            'informe_id': informe.pk,
            'version_informe': informe.version,
            **_estudio_meta(estudio),
        },
    )
    return informe


@transaction.atomic
def emitir_informe(informe: InformeEstudioComplementario, *, user, medico=None):
    estudio = informe.estudio
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if estudio.estado in (
        EstudioComplementario.Estado.VALIDADO,
        EstudioComplementario.Estado.ENTREGADO,
    ):
        if not usuario_es_realizador_o_admin(user, estudio):
            raise PermissionDenied(
                'Solo quien realizó el estudio o un administrador pueden emitir '
                'la rectificación.'
            )
    else:
        _assert_puede_modificar_contenido(estudio, user)
    if informe.estado != InformeEstudioComplementario.EstadoInforme.BORRADOR:
        raise ValidationError('Solo se puede emitir un informe en borrador.')
    estados_emitir = set(_ESTADOS_CREAR_EMITIR_INFORME)
    if informe.reemplaza_a_id:
        estados_emitir |= {
            EstudioComplementario.Estado.VALIDADO,
            EstudioComplementario.Estado.ENTREGADO,
        }
    _exigir_estado_estudio(
        estudio,
        frozenset(estados_emitir),
        'Solo se puede emitir un informe cuando el estudio está en un estado compatible.',
    )
    if estudio.estado in (
        EstudioComplementario.Estado.ENTREGADO,
        EstudioComplementario.Estado.VALIDADO,
    ) and not informe.reemplaza_a_id:
        raise ValidationError(
            'No se puede emitir un informe nuevo en un estudio validado/entregado sin rectificación.'
        )
    informe.estado = InformeEstudioComplementario.EstadoInforme.EMITIDO
    informe.fecha_informe = timezone.now()
    if medico:
        informe.informado_por = medico
    informe.save()
    _vincular_informe_a_registro_procedimiento(informe, estudio)
    _vincular_informe_a_registro_quirurgico(informe, estudio)
    _sincronizar_proyeccion_protocolo_cirugia(informe, estudio)
    if estudio.estado == EstudioComplementario.Estado.REALIZADO:
        anterior = aplicar_transicion_estudio(
            estudio,
            accion='informar',
            nuevo_estado=EstudioComplementario.Estado.INFORMADO,
        )
        _auditar_cambio_estado(
            estudio,
            user=user,
            accion='estudio_estado_cambio',
            estado_anterior=anterior,
            estado_nuevo=estudio.estado,
        )
    elif estudio.estado in (
        EstudioComplementario.Estado.ENTREGADO,
        EstudioComplementario.Estado.VALIDADO,
    ) and informe.reemplaza_a_id:
        accion = (
            'rectificar'
            if estudio.estado == EstudioComplementario.Estado.VALIDADO
            else 'informar'
        )
        anterior = aplicar_transicion_estudio(
            estudio,
            accion=accion,
            nuevo_estado=EstudioComplementario.Estado.INFORMADO,
            permitir_reapertura_por_rectificacion=True,
        )
        _auditar_cambio_estado(
            estudio,
            user=user,
            accion='estudio_estado_cambio',
            estado_anterior=anterior,
            estado_nuevo=estudio.estado,
        )
        _invalidar_cierre_actual_cirugia(estudio)
        if informe.reemplaza_a_id:
            _safe_audit(
                log_event,
                action='UPDATE',
                actor=user,
                entity=estudio,
                after=safe_model_snapshot(estudio),
                entity_repr=f'estudios.EstudioComplementario:{estudio.pk}',
                module='estudios',
                metadata={
                    'accion': 'estudio_rectificacion_emitir',
                    'view': 'EstudioComplementarioViewSet.emitir_informe',
                    'informe_id': informe.pk,
                    'version_informe': informe.version,
                    'estado_anterior': anterior,
                    'estado_nuevo': estudio.estado,
                    **_estudio_meta(estudio),
                },
            )
    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=informe,
        after=_informe_snapshot(informe),
        entity_repr=f'estudios.InformeEstudioComplementario:{informe.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_informe_emitir',
            'view': 'EstudioComplementarioViewSet.emitir_informe',
            'informe_id': informe.pk,
            'version_informe': informe.version,
            **_estudio_meta(estudio),
        },
    )
    return informe


@transaction.atomic
def validar_informe(informe: InformeEstudioComplementario, *, user):
    estudio_previo = informe.estudio
    assert_circuito_estudio_legacy(estudio_previo)
    assert_no_multi_acciones_legacy(estudio_previo)
    if not usuario_puede_validar_informe(user, estudio_previo):
        raise PermissionDenied(
            'No tiene permiso para validar este informe. '
            'Solo quien realizó el estudio o un administrador pueden validarlo.'
        )
    if informe.estado != InformeEstudioComplementario.EstadoInforme.EMITIDO:
        raise ValidationError('Solo se puede validar un informe emitido.')
    estudio = (
        EstudioComplementario.objects.select_for_update()
        .filter(pk=informe.estudio_id)
        .first()
    )
    if not estudio:
        raise ValidationError('Estudio no encontrado.')
    informe = (
        InformeEstudioComplementario.objects.select_for_update()
        .filter(pk=informe.pk, estudio_id=estudio.pk)
        .first()
    )
    if not informe:
        raise ValidationError('Informe no encontrado.')
    if estudio.estado != EstudioComplementario.Estado.INFORMADO:
        raise ValidationError(
            'Solo se puede validar un informe cuando el estudio está INFORMADO.'
        )
    if informe.estudio_id != estudio.pk:
        raise ValidationError('El informe no pertenece a este estudio.')
    otro_vigente_validado = (
        InformeEstudioComplementario.objects.filter(
            estudio=estudio,
            es_vigente=True,
            estado=InformeEstudioComplementario.EstadoInforme.VALIDADO,
        )
        .exclude(pk=informe.pk)
        .order_by('-version')
        .first()
    )
    if otro_vigente_validado and informe.version < otro_vigente_validado.version:
        raise ValidationError(
            'Ya existe un informe validado vigente más reciente; use rectificación.'
        )
    InformeEstudioComplementario.objects.filter(estudio=estudio).exclude(
        pk=informe.pk
    ).update(es_vigente=False)
    informe.estado = InformeEstudioComplementario.EstadoInforme.VALIDADO
    informe.validado_por = user
    informe.fecha_validacion = timezone.now()
    informe.es_vigente = True
    try:
        informe.save()
    except IntegrityError as exc:
        raise ValidationError(
            'No se pudo dejar un único informe vigente; reintente la operación.'
        ) from exc
    anterior = aplicar_transicion_estudio(
        estudio,
        accion='validar',
        nuevo_estado=EstudioComplementario.Estado.VALIDADO,
    )
    _auditar_cambio_estado(
        estudio,
        user=user,
        accion='estudio_estado_cambio',
        estado_anterior=anterior,
        estado_nuevo=estudio.estado,
    )
    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=informe,
        after=_informe_snapshot(informe),
        entity_repr=f'estudios.InformeEstudioComplementario:{informe.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_informe_validar',
            'view': 'EstudioComplementarioViewSet.validar_informe',
            'informe_id': informe.pk,
            'version_informe': informe.version,
            **_estudio_meta(estudio),
        },
    )
    _vincular_informe_a_registro_quirurgico(informe, estudio)
    _sincronizar_proyeccion_protocolo_cirugia(informe, estudio)
    return informe

def rectificar_informe(
    informe: InformeEstudioComplementario,
    *,
    user,
    motivo: str | None = None,
    motivo_rectificacion: str | None = None,
    texto: str = '',
):
    if informe.estado != InformeEstudioComplementario.EstadoInforme.VALIDADO:
        raise ValidationError('Solo se puede rectificar un informe validado.')
    estudio = informe.estudio
    assert_circuito_estudio_legacy(estudio)
    assert_no_multi_acciones_legacy(estudio)
    if not usuario_es_realizador_o_admin(user, estudio):
        raise PermissionDenied(
            'Solo quien realizó el estudio o un administrador pueden rectificar el informe.'
        )
    motivo_final = (motivo_rectificacion or motivo or '').strip()
    if not motivo_final:
        raise ValidationError({'motivo_rectificacion': 'El motivo de rectificación es obligatorio.'})
    estudio = informe.estudio
    if estudio.estado not in (
        EstudioComplementario.Estado.VALIDADO,
        EstudioComplementario.Estado.ENTREGADO,
    ):
        raise ValidationError(
            'La rectificación solo está permitida en estudios VALIDADO o ENTREGADO.'
        )
    if estudio.estado == EstudioComplementario.Estado.ANULADO:
        raise ValidationError('El estudio no admite rectificación en su estado actual.')

    nuevo = InformeEstudioComplementario(
        estudio=estudio,
        version=_siguiente_version_informe(estudio.pk),
        estado=InformeEstudioComplementario.EstadoInforme.BORRADOR,
        tipo=informe.tipo,
        texto=texto or '',
        es_vigente=False,
        reemplaza_a=informe,
        motivo_rectificacion=motivo_final,
        creado_por=user,
    )
    nuevo.save()

    _safe_audit(
        log_event,
        action='CREATE',
        actor=user,
        entity=nuevo,
        after=_informe_snapshot(nuevo),
        entity_repr=f'estudios.InformeEstudioComplementario:{nuevo.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_informe_rectificar',
            'view': 'EstudioComplementarioViewSet.rectificar_informe',
            'informe_id': nuevo.pk,
            'version_informe': nuevo.version,
            'informe_reemplazado_id': informe.pk,
            **_estudio_meta(estudio),
        },
    )
    return nuevo


def servir_descarga_informe_pdf(
    informe: InformeEstudioComplementario,
    *,
    user,
):
    estudio = informe.estudio
    if not usuario_puede_descargar_pdf_informe(user, estudio, informe):
        raise PermissionDenied('No tiene permiso para descargar este informe.')
    if not informe.archivo_pdf:
        raise ValidationError('PDF no disponible para este informe.')

    try:
        storage_path = informe.archivo_pdf.path
    except Exception as exc:
        raise ValidationError('PDF no encontrado en el servidor.') from exc

    if not os.path.exists(storage_path):
        logger.error('PDF de informe ausente en almacenamiento')
        raise ValidationError('PDF no encontrado en el servidor.')

    _safe_audit(
        log_event,
        action='UPDATE',
        actor=user,
        entity=informe,
        after=_informe_snapshot(informe),
        entity_repr=f'estudios.InformeEstudioComplementario:{informe.pk}',
        module='estudios',
        metadata={
            'accion': 'estudio_informe_pdf_download',
            'view': 'EstudioComplementarioViewSet.download_pdf_informe',
            'informe_id': informe.pk,
            'version_informe': informe.version,
            **_estudio_meta(estudio),
        },
    )

    response = FileResponse(open(storage_path, 'rb'), content_type='application/pdf')
    nombre = nombre_seguro_pdf_informe(estudio.pk, informe.version)
    response['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return response


@transaction.atomic
def enviar_pdf_informe_estudio(informe, *, user):
    """Adjunta el PDF al correo registrado del paciente; no altera el estado clínico."""
    from django.conf import settings
    from django.core.mail import EmailMessage
    from django.core.validators import validate_email
    from .access import usuario_puede_enviar_pdf_informe

    estudio = EstudioComplementario.objects.select_for_update().get(pk=informe.estudio_id)
    informe = InformeEstudioComplementario.objects.select_for_update().get(pk=informe.pk)
    if not usuario_puede_enviar_pdf_informe(user, estudio, informe):
        raise PermissionDenied('Solo se puede enviar un informe validado vigente de un estudio validado o entregado.')
    if settings.EMAIL_BACKEND in {
        'django.core.mail.backends.console.EmailBackend',
        'django.core.mail.backends.dummy.EmailBackend',
        'django.core.mail.backends.filebased.EmailBackend',
    }:
        raise ValidationError('El envío real de correo no está configurado en este entorno.')
    destino = (estudio.paciente.email or '').strip()
    if not destino:
        raise ValidationError('El paciente no tiene correo registrado. Completalo en su ficha antes de enviar.')
    validate_email(destino)
    if not informe.archivo_pdf:
        raise ValidationError('PDF no disponible para este informe.')
    try:
        with informe.archivo_pdf.open('rb') as archivo:
            pdf = archivo.read()
    except (OSError, ValueError) as exc:
        raise ValidationError('No se pudo leer el PDF del informe.') from exc
    mensaje = EmailMessage(
        subject='Informe de estudio disponible',
        body='Adjuntamos el informe de su estudio. Ante cualquier consulta, comuníquese con la institución.',
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[destino],
    )
    mensaje.attach(nombre_seguro_pdf_informe(estudio.pk, informe.version), pdf, 'application/pdf')
    try:
        if mensaje.send(fail_silently=False) != 1:
            raise ValidationError('El servidor de correo no confirmó el envío.')
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError('No se pudo enviar el informe. Revisá la configuración de correo del servidor antes de reintentar.') from exc
    _safe_audit(
        log_event, action='UPDATE', actor=user, entity=informe,
        entity_repr=f'estudios.InformeEstudioComplementario:{informe.pk}',
        module='estudios',
        metadata={'accion': 'estudio_informe_email', 'informe_id': informe.pk,
                  'version_informe': informe.version, **_estudio_meta(estudio)},
    )
