"""Operaciones de recepción: anuncio, check-in, llamado, tablero."""
from __future__ import annotations

import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import (
    TIPOS_COBERTURA_SECRETARIA,
    CoberturaRecepcion,
    LlegadaRecepcion,
    PuestoRecepcion,
)
from .ruteo import ContextoRuteo, contexto_desde_turno, resolver_puesto, tipo_actividad_desde_turno

# Motivo kiosco → prefijo de código (códigos internos / cola; no todos son del QR papel).
PREFIJO_POR_MOTIVO = {
    'CON_TURNO': 'T',
    'SIN_TURNO': 'S',
    'ESTUDIO': 'E',
    'PROCEDIMIENTO': 'P',
    'CIRUGIA': 'P',
    'EXTRACCION': 'L',
    # Legacy / tipología interna
    'CONSULTA': 'T',
}

# QR papel: solo recepción (puesto 1) o sala de extracción.
MOTIVOS_KIOSCO_PAPEL = frozenset({'SIN_TURNO', 'EXTRACCION'})
MOTIVOS_KIOSCO = MOTIVOS_KIOSCO_PAPEL

CODIGO_PUESTO_1 = 'puesto-1'


def puesto_recepcion_1() -> PuestoRecepcion:
    """Puesto físico 1 (QR papel / anuncio walk-in a secretaría)."""
    try:
        return PuestoRecepcion.objects.get(codigo=CODIGO_PUESTO_1, activo=True)
    except PuestoRecepcion.DoesNotExist as exc:
        raise ValidationError(
            {'puesto': 'No está configurado el puesto 1 de recepción.'}
        ) from exc


def prefijo_desde_motivo(motivo: str) -> str:
    m = (motivo or '').strip().upper()
    return PREFIJO_POR_MOTIVO.get(m, 'S')


def prefijo_desde_llegada(*, tipo_actividad: str, tiene_turno: bool, motivo: str | None = None) -> str:
    if motivo:
        return prefijo_desde_motivo(motivo)
    tipo = (tipo_actividad or '').strip().upper()
    if tipo == 'EXTRACCION':
        return 'L'
    if tipo == 'ESTUDIO':
        return 'E'
    if tipo in ('PROCEDIMIENTO', 'CIRUGIA'):
        return 'P'
    if tipo == 'SIN_TURNO':
        return 'S'
    if tipo == 'CONSULTA' and tiene_turno:
        return 'T'
    if tiene_turno:
        return 'T'
    return 'S'


def _siguiente_numero_prefijo(fecha, prefijo: str) -> int:
    agg = (
        LlegadaRecepcion.objects.filter(fecha=fecha, prefijo_llamado=prefijo)
        .aggregate(m=Max('numero_orden_dia'))
    )
    return (agg['m'] or 0) + 1


def _siguiente_numero_orden(fecha) -> int:
    """Fallback global (legacy); preferir _siguiente_numero_prefijo."""
    agg = LlegadaRecepcion.objects.filter(fecha=fecha).aggregate(m=Max('numero_orden_dia'))
    return (agg['m'] or 0) + 1


def asignar_codigo_llamado(
    llegada: LlegadaRecepcion,
    *,
    motivo: str | None = None,
    force: bool = False,
) -> LlegadaRecepcion:
    """Asigna prefijo + codigo_llamado (T03) una sola vez por llegada."""
    if llegada.codigo_llamado and not force:
        return llegada
    prefijo = prefijo_desde_llegada(
        tipo_actividad=llegada.tipo_actividad,
        tiene_turno=bool(llegada.turno_id),
        motivo=motivo,
    )
    n = _siguiente_numero_prefijo(llegada.fecha, prefijo)
    llegada.prefijo_llamado = prefijo
    llegada.numero_orden_dia = n
    llegada.codigo_llamado = f'{prefijo}{n:02d}'
    llegada.save(
        update_fields=[
            'prefijo_llamado',
            'numero_orden_dia',
            'codigo_llamado',
            'updated_at',
        ]
    )
    return llegada


def ensure_token_publico(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    """Garantiza token para QR / página de espera del paciente."""
    if llegada.token_publico:
        return llegada
    for _ in range(8):
        candidate = secrets.token_urlsafe(18)[:32]
        if not LlegadaRecepcion.objects.filter(token_publico=candidate).exists():
            llegada.token_publico = candidate
            llegada.save(update_fields=['token_publico', 'updated_at'])
            return llegada
    raise ValidationError({'token_publico': 'No se pudo generar token de espera.'})


def _destino_desde_turno(turno) -> tuple:
    recurso = getattr(turno, 'recurso', None)
    if recurso:
        return recurso, recurso.nombre
    return None, ''


def _normalizar_medico_turno(turno) -> None:
    """
    Si el turno apunta a un Medico huérfano (sin user) y existe un homónimo
    con usuario, reasigna al perfil canónico para que el médico lo vea en recepción.
    """
    from medicos.models import Medico
    from movil.caja_agenda import tiene_compromiso

    medico = getattr(turno, 'medico', None)
    if not medico or getattr(medico, 'user_id', None):
        return
    ap = (medico.apellido or '').strip()
    primer = ((medico.nombre or '').strip().split() or [''])[0]
    if not ap:
        return
    q = Medico.objects.filter(apellido__iexact=ap, user__isnull=False).exclude(pk=medico.pk)
    if primer:
        q = q.filter(nombre__istartswith=primer)
    canon = None if tiene_compromiso(turno.pk) else q.order_by('id').first()  # M09a2b1: un compromiso de pago no pasa a un homónimo
    if not canon:
        return
    turno.medico = canon
    turno.save(update_fields=['medico', 'updated_at'] if hasattr(turno, 'updated_at') else ['medico'])


@transaction.atomic
def checkin_turno(
    *,
    turno,
    puesto_id=None,
    user=None,
    motivo: str | None = None,
    pasar_a_medico: bool = False,
    paciente_esperado_id=None,
) -> LlegadaRecepcion:
    """
    Registra llegada vinculada a un turno.

    Por defecto queda en EN_ESPERA_RECEPCION (anuncio / recepción).
    pasar_a_medico=True: check-in administrativo → cola del médico (EN_ESPERA).
    No aplica a EXTRACCION (cola laboratorio).

    M08b: antes de buscar/crear la llegada se bloquea y relee el turno (orden de bloqueo
    turno → llegada, igual que el anuncio desde la app). Así una carrera app/ventanilla
    deja una sola llegada y un solo pase. Se revalida que el turno siga siendo del mismo
    paciente (``paciente_esperado_id`` o el leído por el llamador), de hoy y no cancelado;
    con ``user``, también rol y sede del turno y del puesto (no se confía en ids enviados).
    """
    from turnos.models import Turno

    esperado = paciente_esperado_id if paciente_esperado_id is not None else turno.paciente_id
    if not turno.pk or not Turno.objects.select_for_update().filter(pk=turno.pk).exists():
        raise ValidationError({'turno': 'El turno no está disponible.'})
    turno.refresh_from_db()
    if not turno.paciente_id:
        raise ValidationError({'turno': 'El turno no tiene paciente.'})
    if esperado is not None and turno.paciente_id != esperado:
        raise ValidationError({'turno': 'El turno cambió. Volvé a buscarlo.'})
    ctx = contexto_desde_turno(turno)
    validar_acceso_turno_recepcion(user, turno, tipo_actividad=ctx.tipo_actividad)
    hoy = timezone.localdate()
    inicio = timezone.localtime(turno.fecha_hora_inicio).date()
    if inicio != hoy:
        raise ValidationError({'turno': 'Solo se puede hacer check-in de turnos de hoy.'})
    if turno.estado in ('CANCELADO',):
        raise ValidationError({'turno': 'El turno está cancelado.'})

    # M08b: el puesto (explícito o automático) se valida siempre, también cuando se
    # devuelve una llegada existente; nunca un puesto de otra sede ni la sala L.
    # M08b (revisión): el puesto también debe ser común o de la sede del turno (aunque
    # el personal tenga varias sedes o venga de la app sin usuario de recepción).
    sedes_usuario = None
    if user is not None:
        from usuarios.sedes import sedes_efectivas

        sedes_usuario = sedes_efectivas(user)
    sede_turno = sede_de_turno(turno)
    puesto_explicito = None
    if ctx.tipo_actividad != 'EXTRACCION' and puesto_id:
        try:
            puesto_explicito = PuestoRecepcion.objects.get(pk=puesto_id, activo=True)
        except (PuestoRecepcion.DoesNotExist, TypeError, ValueError):
            raise ValidationError({'puesto_id': 'Puesto inválido.'})
        _validar_puesto_para_usuario(user, puesto_explicito)
        if not puesto_compatible_con_sede(puesto_explicito, sede_turno):
            raise ValidationError({'puesto_id': 'Puesto inválido.'})

    _normalizar_medico_turno(turno)

    existente = (
        LlegadaRecepcion.objects.select_for_update()
        .filter(turno=turno, fecha=hoy)
        .exclude(estado_flujo__in=['CANCELADO', 'NO_ASISTIO'])
        .first()
    )
    if existente and existente.paciente_id != turno.paciente_id:
        # Llegada vigente de otro titular (turno reasignado): no se reutiliza ni se toca.
        raise ValidationError(
            {'turno': 'La llegada registrada no corresponde al paciente del turno. Revisala en recepción.'}
        )
    if existente and existente.estado_flujo not in (
        LlegadaRecepcion.EstadoFlujo.PROGRAMADO,
    ):
        llegada = ensure_token_publico(existente)
        if not llegada.codigo_llamado:
            llegada = asignar_codigo_llamado(llegada, motivo=motivo)
        if pasar_a_medico and llegada.tipo_actividad != 'EXTRACCION':
            if llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION:
                llegada = derivar_a_espera_clinica(llegada)
        llegada._mensaje_paciente = f'Andá al {llegada.puesto.label_publico}.'  # type: ignore[attr-defined]
        llegada._reutilizada = True  # type: ignore[attr-defined]
        return llegada

    # Alta (o reapertura de una PROGRAMADO): nunca sobre un turno ya realizado.
    if turno.estado in ESTADOS_TURNO_CERRADO:
        raise ValidationError({'turno': 'El turno ya está cerrado.'})
    if ctx.tipo_actividad == 'EXTRACCION':
        puesto = puesto_sala_extraccion()
        resultado_msg = f'Andá al {puesto.label_publico}.'
    elif puesto_explicito is not None:
        puesto = puesto_explicito
        resultado_msg = 'Esperá en recepción. Te van a llamar por pantalla.'
    else:
        puesto = puesto_placeholder_recepcion(sedes=sedes_usuario, sede_turno=sede_turno)
        resultado_msg = 'Esperá en recepción. Te van a llamar por pantalla.'

    destino, destino_label = _destino_desde_turno(turno)
    now = timezone.now()
    if existente:
        existente.puesto = puesto
        existente.estado_flujo = LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION
        existente.checkin_en = now
        existente.tipo_actividad = ctx.tipo_actividad
        existente.destino_recurso = destino
        existente.destino_label = destino_label
        existente.save()
        llegada = existente
    else:
        llegada = LlegadaRecepcion.objects.create(
            paciente_id=turno.paciente_id,
            puesto=puesto,
            turno=turno,
            tipo_actividad=ctx.tipo_actividad,
            estado_flujo=LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION,
            fecha=hoy,
            checkin_en=now,
            destino_recurso=destino,
            destino_label=destino_label,
        )
    llegada = ensure_token_publico(llegada)
    llegada = asignar_codigo_llamado(llegada, motivo=motivo)
    if hasattr(turno, 'asistencia_confirmada_en') and not turno.asistencia_confirmada_en:
        turno.asistencia_confirmada_en = now
        turno.save(update_fields=['asistencia_confirmada_en', 'updated_at'])

    # Check-in administrativo explícito → cola médico (nunca L).
    if (
        pasar_a_medico
        and llegada.tipo_actividad != 'EXTRACCION'
        and llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION
    ):
        llegada = derivar_a_espera_clinica(llegada)

    llegada._mensaje_paciente = resultado_msg  # type: ignore[attr-defined]
    llegada._reutilizada = bool(existente)  # type: ignore[attr-defined]
    return llegada


@transaction.atomic
def checkin_walkin(
    *,
    paciente,
    tipo_actividad='SIN_TURNO',
    puesto_id=None,
    notas='',
    motivo: str | None = None,
) -> LlegadaRecepcion:
    hoy = timezone.localdate()
    tipo = tipo_actividad or 'SIN_TURNO'
    if tipo == 'EXTRACCION':
        puesto = puesto_sala_extraccion()
        msg = f'Andá al {puesto.label_publico}.'
    elif puesto_id:
        try:
            puesto = PuestoRecepcion.objects.get(pk=puesto_id, activo=True)
        except PuestoRecepcion.DoesNotExist:
            raise ValidationError({'puesto_id': 'Puesto inválido.'})
        msg = 'Esperá en recepción. Te van a llamar por pantalla.'
    else:
        puesto = puesto_placeholder_recepcion()
        msg = 'Esperá en recepción. Te van a llamar por pantalla.'

    abierta = (
        LlegadaRecepcion.objects.select_for_update()
        .filter(
            paciente=paciente,
            fecha=hoy,
            turno__isnull=True,
            estado_flujo__in=[
                LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION,
                LlegadaRecepcion.EstadoFlujo.EN_ESPERA,
                LlegadaRecepcion.EstadoFlujo.LLAMADO,
            ],
        )
        .first()
    )
    if abierta:
        abierta = ensure_token_publico(abierta)
        if not abierta.codigo_llamado:
            abierta = asignar_codigo_llamado(abierta, motivo=motivo or tipo)
        abierta._mensaje_paciente = msg  # type: ignore[attr-defined]
        return abierta

    llegada = LlegadaRecepcion.objects.create(
        paciente=paciente,
        puesto=puesto,
        turno=None,
        tipo_actividad=tipo,
        estado_flujo=LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION,
        fecha=hoy,
        checkin_en=timezone.now(),
        notas=notas or '',
        destino_label=puesto.label_publico if tipo == 'EXTRACCION' else '',
    )
    llegada = ensure_token_publico(llegada)
    llegada = asignar_codigo_llamado(llegada, motivo=motivo or tipo)
    llegada._mensaje_paciente = msg  # type: ignore[attr-defined]
    return llegada


@transaction.atomic
def mover_puesto(llegada: LlegadaRecepcion, puesto_id: int) -> LlegadaRecepcion:
    try:
        puesto = PuestoRecepcion.objects.get(pk=puesto_id, activo=True)
    except PuestoRecepcion.DoesNotExist:
        raise ValidationError({'puesto_id': 'Puesto inválido.'})
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    llegada.puesto = puesto
    llegada.save(update_fields=['puesto', 'updated_at'])
    return llegada


@transaction.atomic
def derivar_a_espera_clinica(llegada: LlegadaRecepcion, *, user=None) -> LlegadaRecepcion:
    """
    Check-in administrativo: pasa de recepción a cola del médico.

    M08b: bloqueo en el mismo orden que el check-in (turno → llegada) y revalidación bajo
    bloqueo del vínculo turno/paciente, del estado del turno (cancelado o realizado no se
    reabre) y, con ``user``, del acceso por rol, cobertura y sede. Un doble clic o dos
    pases simultáneos dejan una sola transición (el segundo ve EN_ESPERA y se rechaza).
    """
    from turnos.models import Turno

    turno_id = (
        LlegadaRecepcion.objects.filter(pk=llegada.pk).values_list('turno_id', flat=True).first()
    )
    turno = Turno.objects.select_for_update().filter(pk=turno_id).first() if turno_id else None
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    if llegada.turno_id != turno_id:
        raise ValidationError({'turno': 'El turno cambió. Revisalo en recepción.'})
    if turno is not None:
        llegada.turno = turno  # versión releída bajo bloqueo
    if llegada.tipo_actividad == LlegadaRecepcion.TipoActividad.EXTRACCION:
        raise ValidationError(
            {'tipo_actividad': 'Extracción/laboratorio no pasa a cola del médico.'}
        )
    if not llegada.turno_id or turno is None or not turno.medico_id:
        raise ValidationError(
            {'turno': 'Hace falta un turno con médico para el check-in a consulta.'}
        )
    # M08b: vínculo vigente bajo bloqueo (turno reasignado, cancelado o cerrado → sin pase).
    if turno.paciente_id != llegada.paciente_id or turno.estado in ESTADOS_TURNO_CERRADO:
        raise ValidationError({'turno': 'El turno cambió. Revisalo en recepción.'})
    if user is not None:
        validar_acceso_turno_recepcion(user, turno, tipo_actividad=llegada.tipo_actividad)
        # M08b (revisión): puesto actual de la llegada, releído bajo bloqueo (pudo
        # trasladarse a otra sede mientras se esperaba): mismo criterio que el tablero.
        from usuarios.sedes import sedes_efectivas

        if llegada.puesto_id and not puesto_en_sedes(llegada.puesto, sedes_efectivas(user)):
            raise PermissionDenied(MSG_SIN_ACCESO_TURNO)
    if llegada.estado_flujo not in (
        LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION,
        LlegadaRecepcion.EstadoFlujo.PROGRAMADO,
        LlegadaRecepcion.EstadoFlujo.LLAMADO,
    ):
        raise ValidationError({'estado_flujo': 'La llegada no está en recepción.'})
    if (
        llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.LLAMADO
        and (llegada.zona_llamado or '') == 'MEDICO'
    ):
        raise ValidationError(
            {'estado_flujo': 'Este paciente ya está en la cola del médico.'}
        )
    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.EN_ESPERA
    if llegada.turno.recurso_id:
        llegada.destino_recurso_id = llegada.turno.recurso_id
        llegada.destino_label = llegada.turno.recurso.nombre
    llegada.zona_llamado = ''
    llegada.save(
        update_fields=[
            'estado_flujo',
            'destino_recurso',
            'destino_label',
            'zona_llamado',
            'updated_at',
        ]
    )
    return llegada


@transaction.atomic
def volver_a_recepcion(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    """Deshace el check-in administrativo: cola médico → espera en recepción."""
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    if llegada.tipo_actividad == LlegadaRecepcion.TipoActividad.EXTRACCION:
        raise ValidationError(
            {'tipo_actividad': 'Extracción/laboratorio no usa cola del médico.'}
        )
    if llegada.estado_flujo != LlegadaRecepcion.EstadoFlujo.EN_ESPERA:
        raise ValidationError(
            {
                'estado_flujo': (
                    'Solo se puede devolver a recepción si el paciente está '
                    'en cola del médico (aún no llamado a consultorio).'
                )
            }
        )
    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION
    llegada.zona_llamado = ''
    llegada.llamado_en = None
    llegada.save(
        update_fields=['estado_flujo', 'zona_llamado', 'llamado_en', 'updated_at']
    )
    return llegada


CODIGO_SALA_EXTRACCION = 'sala-extraccion'


def sede_de_turno(turno) -> str | None:
    """Sede del recurso del turno (``None`` = turno sin sede: sin restricción de puesto)."""
    ubic = (getattr(getattr(turno, 'recurso', None), 'ubicacion', None) or '').strip().upper()
    return ubic or None


def puesto_compatible_con_sede(puesto, sede: str | None) -> bool:
    """Puesto común (sin sede) o de la misma sede del turno."""
    if puesto is None or not sede:
        return True
    ubic = (getattr(puesto, 'ubicacion', None) or '').strip().upper()
    return not ubic or ubic == sede


def puesto_placeholder_recepcion(*, sedes=None, sede_turno=None) -> PuestoRecepcion:
    """
    Puesto genérico al anunciarse (antes de que una secretaria llame).

    M08b: con ``sedes`` (alta en ventanilla) el puesto automático debe ser común o de
    una sede del usuario; nunca uno de otra sede. Con ``sede_turno`` (siempre que el
    turno tenga sede, también desde la app sin usuario) solo un puesto común o de esa
    sede: un fallback global de otra sede dejaría la llegada invisible en el tablero.
    Sin opción válida se rechaza (el turno sigue pendiente para su sede).
    """
    qs = PuestoRecepcion.objects.filter(activo=True).exclude(codigo=CODIGO_SALA_EXTRACCION)
    if sedes is not None:
        qs = qs.filter(Q(ubicacion__isnull=True) | Q(ubicacion='') | Q(ubicacion__in=list(sedes)))
    if sede_turno:
        qs = qs.filter(Q(ubicacion__isnull=True) | Q(ubicacion='') | Q(ubicacion__iexact=sede_turno))
    p = qs.order_by('-es_fallback', 'orden', 'id').first()
    if not p:
        raise ValidationError({'puesto': 'No hay puestos de recepción activos.'})
    return p


def cobertura_hoy(*, usuario, fecha=None) -> CoberturaRecepcion | None:
    fecha = fecha or timezone.localdate()
    return (
        CoberturaRecepcion.objects.select_related('puesto')
        .filter(usuario=usuario, fecha=fecha)
        .first()
    )


def guardar_cobertura_hoy(
    *,
    usuario,
    puesto_id: int,
    tipos: list,
    sede: str | None = None,
    fecha=None,
) -> CoberturaRecepcion:
    fecha = fecha or timezone.localdate()
    try:
        puesto = PuestoRecepcion.objects.get(pk=puesto_id, activo=True)
    except PuestoRecepcion.DoesNotExist:
        raise ValidationError({'puesto_id': 'Puesto inválido.'})
    if puesto.codigo == CODIGO_SALA_EXTRACCION:
        raise ValidationError(
            {'puesto_id': 'Sala de extracción es solo para laboratorio.'}
        )
    tipos_limpios = []
    for t in tipos or []:
        t = str(t).strip().upper()
        if t in TIPOS_COBERTURA_SECRETARIA and t not in tipos_limpios:
            tipos_limpios.append(t)
    if not tipos_limpios:
        raise ValidationError({'tipos': 'Elegí al menos un tipo de atención.'})
    sede_val = (sede or '').strip().upper() or None
    if sede_val and sede_val not in ('CEHTA', 'ICPL'):
        raise ValidationError({'sede': 'Sede inválida.'})
    obj, _ = CoberturaRecepcion.objects.update_or_create(
        usuario=usuario,
        fecha=fecha,
        defaults={
            'puesto': puesto,
            'tipos': tipos_limpios,
            'sede': sede_val,
        },
    )
    return obj


def puesto_sala_extraccion() -> PuestoRecepcion:
    """Puesto dedicado a cola L (laboratorio)."""
    puesto = PuestoRecepcion.objects.filter(codigo=CODIGO_SALA_EXTRACCION, activo=True).first()
    if puesto:
        return puesto
    # Fallback: resolver por regla EXTRACCION
    r = resolver_puesto(ContextoRuteo(tipo_actividad='EXTRACCION'))
    return r.puesto


def _asegurar_puesto_extraccion(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    sala = puesto_sala_extraccion()
    if llegada.puesto_id != sala.id:
        llegada.puesto = sala
    return llegada


@transaction.atomic
def llamar_paciente(llegada: LlegadaRecepcion, *, user=None) -> LlegadaRecepcion:
    from .permissions import es_laboratorio_recepcion, es_medico_recepcion

    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    if llegada.estado_flujo not in (
        LlegadaRecepcion.EstadoFlujo.EN_ESPERA_RECEPCION,
        LlegadaRecepcion.EstadoFlujo.EN_ESPERA,
        LlegadaRecepcion.EstadoFlujo.LLAMADO,
    ):
        raise ValidationError({'estado_flujo': 'No se puede llamar en este estado.'})

    es_medico = bool(user and es_medico_recepcion(user))
    es_lab = bool(user and es_laboratorio_recepcion(user))

    # Médico: solo tras check-in administrativo (cola clínica). Sin cobertura.
    if es_medico:
        en_cola_clinica = llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.EN_ESPERA or (
            llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.LLAMADO
            and (llegada.zona_llamado or '') == 'MEDICO'
        )
        if not en_cola_clinica:
            raise ValidationError(
                {
                    'estado_flujo': (
                        'El paciente aún está en recepción. Esperá el check-in administrativo.'
                    )
                }
            )
        zona = 'MEDICO'
        llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.LLAMADO
        llegada.llamado_en = timezone.now()
        llegada.zona_llamado = zona
        if llegada.turno_id and llegada.turno and llegada.turno.recurso_id:
            llegada.destino_recurso_id = llegada.turno.recurso_id
            llegada.destino_label = llegada.turno.recurso.nombre
        elif llegada.destino_label:
            pass
        else:
            llegada.destino_label = 'Consultorio'
        llegada.save(
            update_fields=[
                'estado_flujo',
                'llamado_en',
                'zona_llamado',
                'destino_recurso',
                'destino_label',
                'updated_at',
            ]
        )
        try:
            from .push_llamado import enviar_push_llamado

            enviar_push_llamado(llegada)
        except Exception:
            pass
        return llegada

    # Zona TV: recepción (o sala extracción para L).
    if llegada.tipo_actividad == LlegadaRecepcion.TipoActividad.EXTRACCION or es_lab:
        zona = 'RECEPCION'
    elif llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.EN_ESPERA:
        # No debería llamar secretaría en cola clínica; por seguridad no reabrir recepción.
        raise ValidationError(
            {'estado_flujo': 'Este paciente ya está en la cola del médico.'}
        )
    elif (
        llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.LLAMADO
        and (llegada.zona_llamado or '') == 'MEDICO'
    ):
        raise ValidationError(
            {'estado_flujo': 'Este paciente ya está en la cola del médico.'}
        )
    else:
        zona = 'RECEPCION'

    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.LLAMADO
    llegada.llamado_en = timezone.now()
    llegada.zona_llamado = zona
    if llegada.tipo_actividad == LlegadaRecepcion.TipoActividad.EXTRACCION:
        llegada = _asegurar_puesto_extraccion(llegada)
        llegada.destino_label = llegada.puesto.label_publico
    else:
        # Secretaría: preferir ventanilla de cobertura; sin cobertura usa puesto actual/fallback.
        # (No bloquear el llamado: check-in administrativo es independiente.)
        if user is not None:
            cov = cobertura_hoy(usuario=user)
            if cov:
                if cov.tipos and llegada.tipo_actividad not in list(cov.tipos):
                    raise ValidationError(
                        {
                            'cobertura': (
                                f'Hoy no atendés {llegada.tipo_actividad}. '
                                'Actualizá tu cobertura o pedile a otra secretaria.'
                            )
                        }
                    )
                llegada.puesto = cov.puesto
                llegada.destino_label = cov.puesto.label_publico
            else:
                if not llegada.puesto_id:
                    llegada.puesto = puesto_placeholder_recepcion()
                llegada.destino_label = llegada.puesto.label_publico
        else:
            llegada.destino_label = llegada.puesto.label_publico
    llegada.save(
        update_fields=[
            'estado_flujo',
            'llamado_en',
            'zona_llamado',
            'puesto',
            'destino_recurso',
            'destino_label',
            'updated_at',
        ]
    )
    try:
        from .push_llamado import enviar_push_llamado

        enviar_push_llamado(llegada)
    except Exception:
        pass
    return llegada


@transaction.atomic
def marcar_en_atencion(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.EN_ATENCION
    llegada.save(update_fields=['estado_flujo', 'updated_at'])
    return llegada


@transaction.atomic
def marcar_atendido(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.ATENDIDO
    llegada.save(update_fields=['estado_flujo', 'updated_at'])
    return llegada


def marcar_atendido_por_turno_id(
    turno_id: int, *, fecha=None
) -> LlegadaRecepcion | None:
    """
    Tras cerrar consulta: pasa a ATENDIDO la llegada activa del turno (hoy).
    Idempotente si ya está ATENDIDO. No toca CANCELADO / NO_ASISTIO.
    """
    from django.utils import timezone as dj_tz

    if not turno_id:
        return None
    dia = fecha or dj_tz.localdate()
    llegada = (
        LlegadaRecepcion.objects.filter(turno_id=turno_id, fecha=dia)
        .exclude(
            estado_flujo__in=[
                LlegadaRecepcion.EstadoFlujo.CANCELADO,
                LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
            ]
        )
        .order_by('-id')
        .first()
    )
    if not llegada:
        return None
    if llegada.estado_flujo == LlegadaRecepcion.EstadoFlujo.ATENDIDO:
        return llegada
    return marcar_atendido(llegada)


@transaction.atomic
def marcar_no_asistio(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.NO_ASISTIO
    llegada.save(update_fields=['estado_flujo', 'updated_at'])
    return llegada


@transaction.atomic
def paciente_ya_voy(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    """
    Paciente confirma el llamado («Ya voy»).
    Solo aplica si está LLAMADO. No marca ATENDIDO (eso es secretaría/médico).
    - Zona MEDICO: EN_ATENCION (sale del destacado TV consultorio).
    - Zona RECEPCION / lab: queda en LLAMADO (solo acusa recibo en el celular);
      secretaría sigue operando en el tablero.
    """
    llegada = LlegadaRecepcion.objects.select_for_update().get(pk=llegada.pk)
    return _aplicar_ya_voy(llegada)


def _aplicar_ya_voy(llegada: LlegadaRecepcion) -> LlegadaRecepcion:
    """Transición «Ya voy» sobre una llegada ya bloqueada."""
    if llegada.estado_flujo != LlegadaRecepcion.EstadoFlujo.LLAMADO:
        return llegada
    if (llegada.zona_llamado or '') == 'MEDICO':
        llegada.estado_flujo = LlegadaRecepcion.EstadoFlujo.EN_ATENCION
        llegada.save(update_fields=['estado_flujo', 'updated_at'])
    return llegada


# ---------------------------------------------------------------------------
# TURNOS-M08b: distintivo privado «PARTICULAR PAGADO ONLINE» (tablero de recepción)
#
# Fuente de verdad: movil.politicas_turno.turno_es_consulta_pagada_app (pago propio,
# PAGADO, tipo CONSULTA; también tras reprogramar por el historial). Nunca por ``origen``.
# Solo booleano + etiqueta fija: sin importe, CBU, comprobante ni datos de transferencia.
# No se agrega al serializer genérico ni a respuestas públicas (TV, kiosco, espera QR).
# ---------------------------------------------------------------------------

DISTINTIVO_PAGADO_ONLINE = 'PARTICULAR PAGADO ONLINE'


def rol_ve_distintivo_pago(user) -> bool:
    """Solo recepción administrativa (secretaría/enfermería/admin); nunca lab ni médico."""
    from .permissions import (
        es_laboratorio_recepcion,
        es_medico_recepcion,
        puede_operar_recepcion,
    )

    if not puede_operar_recepcion(user):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return not es_laboratorio_recepcion(user) and not es_medico_recepcion(user)


def _candidato_pago_online(turno, tipo_actividad: str) -> bool:
    from turnos.models import Turno

    if turno is None or not getattr(turno, 'pk', None) or not turno.paciente_id:
        return False
    if (tipo_actividad or '') != 'CONSULTA':
        return False
    # Consulta vigente: un turno cancelado o ya realizado no lleva distintivo.
    if (getattr(turno, 'estado', '') or '') not in ESTADOS_TURNO_VIGENTE:
        return False
    return (getattr(turno, 'modalidad_cobertura', '') or '') == Turno.ModalidadCobertura.PARTICULAR


ESTADOS_TURNO_VIGENTE = ('RESERVADO', 'CONFIRMADO')
ESTADOS_TURNO_CERRADO = ('CANCELADO', 'REALIZADO')


def ids_turnos_pagados_online(pares) -> set:
    """
    ``pares``: iterable de ``(turno, tipo_actividad)``. Devuelve los ``turno.pk`` cuya
    consulta particular vigente está realmente pagada por la app.

    Mismo criterio que ``movil.politicas_turno.turno_es_consulta_pagada_app`` (incluido el
    pago del turno anterior a una reprogramación), por lotes y con coste estable.
    """
    candidatos = [t for t, tipo in pares if _candidato_pago_online(t, tipo)]
    if not candidatos:
        return set()
    from movil.politicas_turno import ids_turnos_consulta_pagada_app

    return ids_turnos_consulta_pagada_app(candidatos)


def turno_pagado_online(turno, tipo_actividad: str) -> bool:
    return bool(
        turno is not None
        and turno.pk in ids_turnos_pagados_online([(turno, tipo_actividad)])
    )


def campos_distintivo_pago(pagado: bool) -> dict:
    """Campos aditivos del tablero privado (solo rol habilitado)."""
    return {
        'pagado_online': bool(pagado),
        'distintivo_pago': DISTINTIVO_PAGADO_ONLINE if pagado else None,
    }


MSG_SIN_ACCESO_TURNO = 'No podés registrar la llegada de este turno.'


def validar_acceso_turno_recepcion(user, turno, *, tipo_actividad: str | None = None) -> None:
    """
    Recepción administrativa sobre un turno (check-in y pase). Mismos filtros que la vista
    de llegadas / pendientes del tablero:

    - rol: recepción habilitada; nunca médico (salvo superusuario) ni laboratorio puro;
      personal de laboratorio (aunque opere el puesto común) no opera consultas ni
      estudios, solo EXTRACCION;
    - cobertura del día: si la secretaría declaró tipos, solo esos tipos;
    - sede del recurso del turno dentro de las sedes del usuario.

    Mensaje fijo, sin datos del paciente ni del motivo.
    """
    from usuarios.sedes import sedes_efectivas

    from .permissions import (
        es_laboratorio_recepcion,
        es_medico_recepcion,
        es_solo_laboratorio,
        puede_operar_recepcion,
    )

    if user is None:
        return
    superuser = bool(getattr(user, 'is_superuser', False))
    if not puede_operar_recepcion(user) or (es_medico_recepcion(user) and not superuser):
        raise PermissionDenied(MSG_SIN_ACCESO_TURNO)
    if es_solo_laboratorio(user):
        raise PermissionDenied(MSG_SIN_ACCESO_TURNO)
    tipo = tipo_actividad or tipo_actividad_desde_turno(turno)
    if not superuser and es_laboratorio_recepcion(user) and tipo != 'EXTRACCION':
        raise PermissionDenied(MSG_SIN_ACCESO_TURNO)
    if not superuser and not es_laboratorio_recepcion(user) and tipo != 'EXTRACCION':
        cov = cobertura_hoy(usuario=user)
        if cov and cov.tipos and tipo not in list(cov.tipos):
            raise PermissionDenied(MSG_SIN_ACCESO_TURNO)
    sedes = sedes_efectivas(user)
    ubic = (getattr(getattr(turno, 'recurso', None), 'ubicacion', None) or '').strip().upper()
    if sedes is not None and ubic and ubic not in sedes:
        raise PermissionDenied(MSG_SIN_ACCESO_TURNO)


def puesto_en_sedes(puesto, sedes) -> bool:
    """Puesto sin sede = común; con sede, debe estar entre las del usuario (``None`` = todas)."""
    if sedes is None or puesto is None:
        return True
    ubic = (getattr(puesto, 'ubicacion', None) or '').strip().upper()
    return not ubic or ubic in sedes


def _validar_puesto_para_usuario(user, puesto: PuestoRecepcion) -> None:
    from usuarios.sedes import sedes_efectivas

    if puesto.codigo == CODIGO_SALA_EXTRACCION:
        raise ValidationError({'puesto_id': 'Puesto inválido.'})
    if user is None:
        return
    if not puesto_en_sedes(puesto, sedes_efectivas(user)):
        raise ValidationError({'puesto_id': 'Puesto inválido.'})


# ---------------------------------------------------------------------------
# TURNOS-M08b: «Ya voy» del paciente desde la app (GET/POST /api/movil/llamado-activo/)
# ---------------------------------------------------------------------------

# Igual que la TV (pantalla_llamados): un LLAMADO más viejo ya no se muestra ni confirma.
VIGENCIA_LLAMADO_MOVIL = timedelta(hours=4)


def _qs_llamados_paciente(paciente_id, ahora):
    # ``fecha`` es el día local (zona del servidor) de ``ahora``; ``llamado_en`` es aware.
    return (
        LlegadaRecepcion.objects.filter(
            paciente_id=paciente_id,
            fecha=timezone.localdate(ahora),
            estado_flujo=LlegadaRecepcion.EstadoFlujo.LLAMADO,
            llamado_en__isnull=False,
            llamado_en__gte=ahora - VIGENCIA_LLAMADO_MOVIL,
            llamado_en__lte=ahora,  # nunca un llamado "futuro"
        )
        .filter(Q(turno__isnull=True) | Q(turno__paciente_id=paciente_id))
        .exclude(turno__estado__in=ESTADOS_TURNO_CERRADO)
    )


def llamado_vigente_paciente(paciente_id, *, ahora=None):
    """Elección única (GET y POST): LLAMADO de hoy más reciente, vigente y del titular."""
    if not paciente_id:
        return None
    ahora = ahora or timezone.now()
    return (
        _qs_llamados_paciente(paciente_id, ahora)
        .select_related('destino_recurso')
        .order_by('-llamado_en', '-id')
        .first()
    )


def _bloquear_llegada(llegada_id):
    """Bloqueo solo de la fila de la llegada (sin joins nullable con FOR UPDATE)."""
    return LlegadaRecepcion.objects.select_for_update().filter(pk=llegada_id).first()


def confirmar_ya_voy_paciente(
    *, paciente_id, llegada_id=None, llamado_en=None, ahora=None, revalidar=None
):
    """
    «Ya voy» del titular. Devuelve la llegada confirmada o ``None`` (nada que confirmar).

    - Compatible (``llegada_id`` None, body vacío de apps anteriores): confirma la elección
      vigente.
    - Estricto (``llegada_id`` + ``llamado_en`` aware): solo esa llegada y ese llamado,
      identificado por igualdad exacta del instante ISO que entregó la API (GET o push,
      con su precisión original de microsegundos). Un llamado anterior del mismo paciente
      en el mismo segundo, o un re-llamado posterior, no coincide.

    En ambos modos, bajo bloqueo de la llegada se rehace la misma elección: si ya no es el
    llamado vigente del titular (otro paciente, otra fecha, re-llamado, vencido, futuro,
    otro estado o turno reasignado/cancelado/cerrado) no se confirma nada ni se toca otro
    llamado. La titularidad de la cuenta se verifica antes, bajo bloqueo, en la vista.

    M08b (revisión): ``ahora`` inyectado (pruebas) se usa en toda la operación; si no se
    inyecta, se vuelve a tomar el reloj después de obtener el bloqueo de la llegada (la
    espera pudo cruzar el día o vencer el llamado). ``revalidar`` (callable sin
    argumentos) se ejecuta al concluir la espera: cuenta activa, ficha vinculada y sesión
    móvil vigente; si devuelve falso no se confirma nada.
    Orden de bloqueo del «Ya voy»: paciente (vista) → llegada; nunca turno.
    """
    inyectado = ahora
    ahora = inyectado or timezone.now()
    estricto = llegada_id is not None
    if estricto and (llamado_en is None or timezone.is_naive(llamado_en) or llamado_en > ahora):
        return None
    with transaction.atomic():
        if not estricto:
            candidato = llamado_vigente_paciente(paciente_id, ahora=ahora)
            if candidato is None:
                return None
            llegada_id = candidato.pk
            llamado_en = candidato.llamado_en
        llegada = _bloquear_llegada(llegada_id)
        if llegada is None or llegada.paciente_id != paciente_id:
            return None
        if revalidar is not None and not revalidar():
            return None
        ahora = inyectado or timezone.now()
        if llamado_en > ahora:
            return None  # nunca un llamado "futuro" respecto del reloj tras la espera
        elegido = llamado_vigente_paciente(paciente_id, ahora=ahora)
        if elegido is None or elegido.pk != llegada.pk:
            return None
        if llegada.llamado_en is None or llegada.llamado_en != llamado_en:
            return None
        return _aplicar_ya_voy(llegada)


def nombre_publico_paciente(paciente) -> str:
    ap = (getattr(paciente, 'apellido', None) or '').strip().upper()
    no = (getattr(paciente, 'nombre', None) or '').strip()
    inicial = (no[:1] + '.') if no else ''
    if ap and inicial:
        return f'{ap}, {inicial}'
    return ap or inicial or 'PACIENTE'


def evaluar_prioridad_horario(*, turno=None, ahora=None) -> dict:
    """
    Prioridad clara para kiosco / recepción según horario del turno.

    Ventana EN_HORARIO: desde 15 min antes hasta 20 min después.
    """
    if turno is None:
        return {
            'codigo': 'SIN_TURNO',
            'label': 'Sin turno',
            'detalle': 'Te van a ubicar en el orden de llegada.',
            'es_prioridad': False,
            'hora_turno': None,
            'minutos': None,
        }

    ahora = ahora or timezone.now()
    inicio = timezone.localtime(turno.fecha_hora_inicio)
    minutos = int((inicio - ahora).total_seconds() // 60)
    hora = inicio.strftime('%H:%M')

    if -20 <= minutos <= 15:
        return {
            'codigo': 'EN_HORARIO',
            'label': 'Prioridad por horario',
            'detalle': f'Tu turno es a las {hora}. Tenés prioridad ahora.',
            'es_prioridad': True,
            'hora_turno': hora,
            'minutos': minutos,
        }
    if minutos > 15:
        return {
            'codigo': 'ANTICIPADO',
            'label': 'Turno más tarde',
            'detalle': (
                f'Tu turno es a las {hora} (en {minutos} min). '
                'Te van a llamar cerca de esa hora.'
            ),
            'es_prioridad': False,
            'hora_turno': hora,
            'minutos': minutos,
        }
    tarde = abs(minutos)
    return {
        'codigo': 'TARDE',
        'label': 'Fuera de horario',
        'detalle': (
            f'Tu turno era a las {hora} (hace {tarde} min). '
            'Recepción te acomodará en la cola.'
        ),
        'es_prioridad': False,
        'hora_turno': hora,
        'minutos': minutos,
    }
