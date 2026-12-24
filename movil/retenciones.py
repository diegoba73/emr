"""TURNOS-M05: vigencia de retenciones CBU y su efecto en la agenda (módulo liviano).

Lo importan ``medicos.agenda``, ``turnos.paciente_reserva`` y
``turnos.separacion_paciente``. Sin dependencias de vistas ni de cobro.

Vigencia (sin cron): una retención bloquea si está ``EN_REVISION`` o ``CORRECCION``
(nunca caducan) o si está ``PENDIENTE_COMPROBANTE`` y ``ahora <= vence_en`` (creado +
2 h exactas). ``CONFIRMADA`` bloquea por su Turno; ``DESCARTADA`` no bloquea.

``excluir_retencion`` es un parámetro INTERNO (solo lo usa la confirmación de la
propia retención); ninguna API lo recibe del cliente.
"""
from __future__ import annotations

from datetime import datetime

from django.db.models import Q
from django.utils import timezone

ESTADO_PENDIENTE = 'PENDIENTE_COMPROBANTE'
ESTADO_EN_REVISION = 'EN_REVISION'
ESTADO_CORRECCION = 'CORRECCION'
ESTADO_CONFIRMADA = 'CONFIRMADA'
ESTADO_DESCARTADA = 'DESCARTADA'
ESTADO_VENCIDA = 'VENCIDA'  # solo de presentación: nunca se persiste
ESTADOS_SIN_VENCIMIENTO = (ESTADO_EN_REVISION, ESTADO_CORRECCION)


def ahora() -> datetime:
    """Reloj único del circuito (aislado para congelarlo en tests)."""
    return timezone.now()


def bloquear_fila(modelo, pk):
    """``SELECT … FOR UPDATE OF <tabla>`` de UNA fila, sin JOINs.

    PostgreSQL rechaza ``FOR UPDATE`` sobre el lado nullable de un OUTER JOIN, y el
    ``Meta.ordering`` de algunos modelos (p. ej. ``Medico`` ordena por ``user__…``)
    agrega un LEFT JOIN aun sin ``select_related``. Por eso: orden explícito por pk,
    solo la pk en el SELECT y ``of=('self',)``. Devuelve la pk o ``None``.
    """
    if pk is None:
        return None
    return (
        modelo.objects.select_for_update(of=('self',))
        .filter(pk=pk)
        .order_by('pk')
        .values_list('pk', flat=True)
        .first()
    )


def q_vigentes(momento: datetime | None = None) -> Q:
    momento = momento or ahora()
    return Q(estado__in=ESTADOS_SIN_VENCIMIENTO) | Q(estado=ESTADO_PENDIENTE, vence_en__gte=momento)


def es_vigente(retencion, momento: datetime | None = None) -> bool:
    momento = momento or ahora()
    if retencion.estado in ESTADOS_SIN_VENCIMIENTO:
        return True
    return retencion.estado == ESTADO_PENDIENTE and momento <= retencion.vence_en


def estado_efectivo(retencion, momento: datetime | None = None) -> str:
    if retencion.estado == ESTADO_PENDIENTE and not es_vigente(retencion, momento):
        return ESTADO_VENCIDA
    return retencion.estado


def _modelo():
    from movil.models import RetencionTurnoCBU

    return RetencionTurnoCBU


def vigentes(momento: datetime | None = None):
    return _modelo().objects.filter(q_vigentes(momento))


def _pk(obj):
    return getattr(obj, 'pk', obj)


def retencion_solapada(medico, inicio, fin, recurso=None, *, excluir_retencion=None) -> bool:
    """True si una retención vigente del médico O del recurso se solapa con [inicio, fin)."""
    if not inicio or not fin:
        return False
    alcance = Q(pk__in=[])
    if medico is not None:
        alcance |= Q(medico_id=_pk(medico))
    if recurso is not None:
        alcance |= Q(recurso_id=_pk(recurso))
    qs = vigentes().filter(alcance, fecha_hora_inicio__lt=fin, fecha_hora_fin__gt=inicio)
    if excluir_retencion:
        qs = qs.exclude(pk=_pk(excluir_retencion))
    return qs.exists()


def intervalos_retenidos(medico, desde, hasta, recurso_ids=()) -> list[tuple]:
    """Una sola consulta para generar slots: [(inicio, fin, medico_id, recurso_id)]."""
    alcance = Q(medico_id=_pk(medico)) if medico is not None else Q(pk__in=[])
    ids = [r for r in recurso_ids if r]
    if ids:
        alcance |= Q(recurso_id__in=ids)
    return list(
        vigentes()
        .filter(alcance, fecha_hora_inicio__lt=hasta, fecha_hora_fin__gt=desde)
        .values_list('fecha_hora_inicio', 'fecha_hora_fin', 'medico_id', 'recurso_id')
    )


def solapa_en_memoria(retenidos, medico_id, recurso_id, inicio, fin) -> bool:
    return any(
        a < fin and b > inicio and (m == medico_id or (recurso_id and r == recurso_id))
        for a, b, m, r in retenidos
    )


def retenciones_vigentes_paciente(paciente, *, excluir_retencion=None):
    if paciente is None:
        return _modelo().objects.none()
    qs = vigentes().filter(paciente_id=_pk(paciente)).select_related('recurso', 'especialidad')
    if excluir_retencion:
        qs = qs.exclude(pk=_pk(excluir_retencion))
    return qs.order_by('fecha_hora_inicio')


def retencion_misma_especialidad(paciente, especialidad_id, *, excluir_retencion=None):
    """Reserva pendiente vigente y futura del paciente en la especialidad (regla móvil)."""
    qs = retenciones_vigentes_paciente(paciente, excluir_retencion=excluir_retencion).filter(
        fecha_hora_inicio__gt=ahora()
    )
    if especialidad_id is None:
        qs = qs.filter(especialidad_id__isnull=True)
    else:
        qs = qs.filter(especialidad_id=especialidad_id)
    return qs.first()


# ------------------------------------------------------------------ pagos ya confirmados

def turno_con_pago_app(turno) -> bool:
    """El turno (o un anterior de su cadena de reprogramaciones) tiene pago PAGADO de la app.

    Ese pago no se traslada a otro paciente ni a otro profesional.
    """
    if turno is None or not getattr(turno, 'pk', None):
        return False
    from movil.models import PagoReservaTurno
    from movil.politicas_turno import _ids_cadena_turno

    return PagoReservaTurno.objects.filter(
        turno_id__in=_ids_cadena_turno(turno),
        estado=PagoReservaTurno.Estado.PAGADO,
    ).exists()


MSG_PAGO_NO_TRASLADABLE = (
    'Este turno tiene un pago registrado desde la app: no se puede pasar a otro paciente '
    'ni a otro profesional. Comunicate con administración.'
)
