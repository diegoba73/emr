"""Reglas de reserva del paciente (portal / app móvil)."""
from datetime import timedelta

from django.utils import timezone

from turnos.models import Turno

ESTADOS_TURNO_ACTIVO = (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO)


def turno_activo_futuro(paciente):
    """Próximo turno vigente del paciente (reservado o confirmado), si existe."""
    if paciente is None:
        return None
    return (
        Turno.objects.filter(
            paciente=paciente,
            estado__in=ESTADOS_TURNO_ACTIVO,
            fecha_hora_inicio__gt=timezone.now(),
        )
        .select_related('medico', 'recurso')
        .order_by('fecha_hora_inicio')
        .first()
    )


class TopeEspecialidadError(Exception):
    """El paciente ya tiene una consulta futura activa de la misma especialidad."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def bloquear_paciente(paciente):
    """Bloquea la fila del paciente (serializa reservas concurrentes del mismo paciente).

    Debe llamarse dentro de ``transaction.atomic()``, ANTES de verificar topes o
    separación y ANTES de los cerrojos de médico/recurso (orden global: paciente →
    médico → recurso). ``FOR UPDATE OF`` solo la tabla del paciente y orden por pk:
    sin JOINs del ``Meta.ordering`` (PostgreSQL no admite FOR UPDATE en OUTER JOIN).
    """
    from pacientes.models import Paciente

    if paciente is None or getattr(paciente, 'pk', None) is None:
        return None
    return (
        Paciente.objects.select_for_update(of=('self',))
        .filter(pk=paciente.pk)
        .order_by('pk')
        .first()
    )


def especialidad_id_de_medico(medico) -> int | None:
    """Especialidad leída de BD (nunca del cliente)."""
    if medico is None or getattr(medico, 'pk', None) is None:
        return None
    from medicos.models import Medico

    return (
        Medico.objects.filter(pk=medico.pk)
        .values_list('especialidad_id', flat=True)
        .first()
    )


def _es_consulta(turno) -> bool:
    from estudios.pedido_paciente import turno_es_estudio_agenda
    from medicos.agenda import tipo_para_recurso

    if turno_es_estudio_agenda(turno):
        return False
    return tipo_para_recurso(turno.recurso) == 'CONSULTA'


def consulta_activa_misma_especialidad(paciente, especialidad_id, *, excluir_turno_id=None):
    """Consulta futura RESERVADO/CONFIRMADO del paciente en la misma especialidad.

    Cualquier origen (app, portal, secretaría). No cuenta estudios, cancelados,
    realizados ni pasados. ``especialidad_id=None`` agrupa a los médicos sin
    especialidad entre sí, sin bloquear especialidades conocidas.
    """
    if paciente is None:
        return None
    qs = (
        Turno.objects.filter(
            paciente_id=paciente.pk,
            estado__in=ESTADOS_TURNO_ACTIVO,
            fecha_hora_inicio__gt=timezone.now(),
        )
        .select_related('medico', 'medico__especialidad', 'recurso')
        .order_by('fecha_hora_inicio')
    )
    if especialidad_id is None:
        qs = qs.filter(medico__especialidad_id__isnull=True)
    else:
        qs = qs.filter(medico__especialidad_id=especialidad_id)
    if excluir_turno_id:
        qs = qs.exclude(pk=excluir_turno_id)
    for turno in qs:
        if _es_consulta(turno):
            return turno
    return None


MSG_RESERVA_PENDIENTE = (
    'Ya tenés una reserva de {cual} pendiente de pago o en revisión. Solo se puede tener '
    'un turno futuro por especialidad. Revisala en «Mis reservas».'
)


def validar_tope_consulta_por_especialidad(
    paciente, medico, *, excluir_turno_id=None, excluir_retencion=None,
) -> None:
    """Una consulta futura activa por paciente y especialidad (reserva desde la app).

    TURNOS-M05: también cuenta las reservas CBU vigentes (pendientes de comprobante,
    en revisión o en corrección). ``excluir_retencion`` es interno (confirmación).
    """
    especialidad_id = especialidad_id_de_medico(medico)
    existente = consulta_activa_misma_especialidad(
        paciente, especialidad_id, excluir_turno_id=excluir_turno_id
    )
    if existente is None:
        from movil.retenciones import retencion_misma_especialidad

        pendiente = retencion_misma_especialidad(
            paciente, especialidad_id, excluir_retencion=excluir_retencion
        )
        if pendiente is None:
            return
        esp = getattr(pendiente, 'especialidad', None)
        nombre = (getattr(esp, 'nombre', '') or '').strip() if esp is not None else ''
        raise TopeEspecialidadError(
            MSG_RESERVA_PENDIENTE.format(cual=nombre or 'un profesional sin especialidad cargada')
        )
    nombre = ''
    esp = getattr(getattr(existente, 'medico', None), 'especialidad', None)
    if esp is not None:
        nombre = (getattr(esp, 'nombre', '') or '').strip()
    fecha = timezone.localtime(existente.fecha_hora_inicio).strftime('%d/%m/%Y')
    if nombre:
        cual = f'de {nombre}'
    else:
        cual = 'con un profesional sin especialidad cargada'
    raise TopeEspecialidadError(
        f'Ya tenés un turno {cual} el {fecha}. Solo se puede tener un turno futuro '
        'por especialidad. Podés sacar turno con otra especialidad o revisar '
        'ese turno en «Mis turnos».'
    )


def estado_inicial_reserva_paciente(inicio) -> str:
    """
    Hoy o mañana (fecha local) → CONFIRMADO.
    Desde pasado mañana → RESERVADO (el paciente debe confirmar desde la app).
    """
    if timezone.is_naive(inicio):
        inicio_local = timezone.make_aware(inicio)
    else:
        inicio_local = timezone.localtime(inicio)
    dia_turno = inicio_local.date()
    hoy = timezone.localdate()
    if dia_turno <= hoy + timedelta(days=1):
        return Turno.Estado.CONFIRMADO
    return Turno.Estado.RESERVADO
