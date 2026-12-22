"""TURNOS-M07a: avisos por origen y respuesta de asistencia del paciente (solo app).

Política compartida por el DTO de la app (``aviso_asistencia``), el endpoint de
respuesta y los recordatorios push. Hora de referencia: Buenos Aires. No reemplaza
las políticas M01-M03 (``movil.politicas_turno``): las consume.

Tipos de aviso (solo paciente dueño, turno RESERVADO/CONFIRMADO):

- ``PRESENCIAL``: turno sacado en ventanilla (``Turno.origen=PRESENCIAL``), consulta
  o estudio, particular u obra social. Desde las 12:00 del día calendario anterior
  y hasta el inicio: «Sí, asistiré» (confirma reserva y asistencia en una sola
  operación) o «No asistiré» (libera el horario, previa confirmación del paciente).
  Sin reprogramación por app. Sin respuesta se conserva el horario. Si secretaría
  propuso un horario pendiente de aceptación, el aviso no se ofrece: rige
  aceptar/rechazar la propuesta.
- ``PAGADO_APP``: consulta particular abonada por la app (pago real e historial de
  reprogramaciones, ``turno_es_consulta_pagada_app``). Solo recordatorio el día
  anterior y «Reagendar» únicamente si M01-M03 aún lo permiten. Nunca «no asistiré»,
  cancelación ni pedido de confirmar asistencia.
- Resto (``None``): comportamiento previo (legacy), sin cambios.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from turnos.models import Turno

from .politicas_turno import TZ_TURNOS

TIPO_PRESENCIAL = 'PRESENCIAL'
TIPO_PAGADO_APP = 'PAGADO_APP'

RESPUESTA_ASISTIRE = 'ASISTIRE'
RESPUESTA_NO_ASISTIRE = 'NO_ASISTIRE'
RESPUESTAS = (RESPUESTA_ASISTIRE, RESPUESTA_NO_ASISTIRE)

ACCION_REAGENDAR = 'REAGENDAR'

HORA_APERTURA_AVISO = time(12, 0, 0)
MOTIVO_NO_ASISTIRE = 'Paciente informó desde la app que no asistirá'

_ESTADOS_VIGENTES = (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO)

# Mensajes para el paciente (sin detalles técnicos).
MSG_NO_APLICA = 'Este turno no admite esta respuesta desde la app.'
MSG_HORARIO_CAMBIADO = 'Tu turno cambió. Revisá los datos actualizados antes de responder.'
MSG_NO_VIGENTE = 'Este turno ya no admite cambios desde la app.'
MSG_PASADO = 'El turno ya comenzó o pasó.'
MSG_EN_CURSO = 'Ya registramos tu llegada o la atención está en curso.'
MSG_PROPUESTA = 'Primero aceptá o rechazá el horario que propuso secretaría.'
MSG_ANTES_DE_HORA = 'Podés responder desde las 12:00 del día anterior al turno.'
MSG_YA_RESPONDIO = (
    'Ya confirmaste tu asistencia. Si no podés ir, comunicate con secretaría.'
)
MSG_CONFIRMAR_LIBERACION = 'Confirmá que querés liberar el horario.'
MSG_CONFIRMAR_PRESENCIAL = 'Respondé el aviso de asistencia del turno desde la app.'
MSG_SIN_CONFIRMACION_PAGADO = 'Este turno ya está abonado y confirmado; no hace falta confirmarlo.'


class RespuestaAsistenciaError(Exception):
    """Rechazo de negocio de la respuesta de asistencia (mensaje apto para el paciente)."""

    def __init__(self, message: str, code: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def _ahora() -> datetime:
    from . import politicas_turno

    return politicas_turno._ahora()


def apertura_aviso(inicio: datetime) -> datetime:
    """12:00 (Buenos Aires) del día calendario anterior al inicio del turno."""
    from django.utils import timezone

    dia = timezone.localtime(inicio, TZ_TURNOS).date() - timedelta(days=1)
    return datetime.combine(dia, HORA_APERTURA_AVISO, tzinfo=TZ_TURNOS)


def fin_vispera(inicio: datetime) -> datetime:
    """00:00 (Buenos Aires) del día del turno: termina la víspera («mañana»)."""
    from django.utils import timezone

    dia = timezone.localtime(inicio, TZ_TURNOS).date()
    return datetime.combine(dia, time(0, 0, 0), tzinfo=TZ_TURNOS)


def cierre_aviso(tipo: str, inicio: datetime) -> datetime:
    """Cierre del aviso (no es el límite de reagenda).

    - PRESENCIAL: se puede responder hasta antes del inicio del turno.
    - PAGADO_APP: recordatorio de la víspera; deja de mostrarse a las 00:00 del día
      del turno (o al inicio, si fuera antes).
    """
    from django.utils import timezone

    if tipo == TIPO_PAGADO_APP:
        return timezone.localtime(min(fin_vispera(inicio), inicio), TZ_TURNOS)
    return timezone.localtime(inicio, TZ_TURNOS)


def titular_en_bd(user, turno: Turno) -> bool:
    """Titularidad revalidada en la BD (sin caché de ``user.paciente``).

    Bloquea la fila del paciente si sigue vinculada al usuario (orden: turno →
    paciente, el mismo que la reprogramación). Si el vínculo se perdió mientras se
    esperaba el cerrojo, devuelve ``False``.
    """
    from pacientes.models import Paciente

    if not turno.paciente_id or not getattr(user, 'pk', None):
        return False
    return (
        Paciente.objects.select_for_update(of=('self',))
        .filter(pk=turno.paciente_id, user_id=user.pk)
        .order_by('pk')
        .values_list('pk', flat=True)
        .first()
    ) is not None


def _inicio_utc(inicio: datetime) -> str:
    from datetime import timezone as dt_timezone

    return inicio.astimezone(dt_timezone.utc).replace(microsecond=0).isoformat()


ACCION_AUDIT_RESPUESTA = 'respuesta_asistencia_paciente'


def evidencia_no_asistire(user, turno: Turno) -> bool:
    """True solo si ESTE paciente liberó ESTE turno en ESTE horario con «No asistiré».

    Evidencia: evento de auditoría atómico (misma TX que la cancelación) escrito por
    ``registrar_respuesta_auditada``. Una cancelación de secretaría, del médico o la
    anulación del estudio no dejan este evento.
    """
    from auditoria.models import AuditEvent

    return AuditEvent.objects.filter(
        entity_type=Turno._meta.label,
        entity_id=str(turno.pk),
        actor_id=getattr(user, 'pk', None),
        success=True,
        metadata__accion=ACCION_AUDIT_RESPUESTA,
        metadata__respuesta=RESPUESTA_NO_ASISTIRE,
        metadata__estado_nuevo=Turno.Estado.CANCELADO,
        metadata__inicio=_inicio_utc(turno.fecha_hora_inicio),
    ).exists()


def registrar_respuesta_auditada(
    user, turno: Turno, *, respuesta: str, estado_anterior: str, extra: dict | None = None
) -> None:
    """Auditoría atómica (en la TX del cambio) de la respuesta del paciente; sin PHI."""
    import uuid

    from auditoria.context import get_request_id
    from auditoria.models import AuditEvent

    AuditEvent.objects.create(
        actor_id=getattr(user, 'pk', None),
        action='UPDATE',
        module='turnos',
        entity_type=Turno._meta.label,
        entity_id=str(turno.pk),
        entity_repr=f'{Turno._meta.label}:{turno.pk}',
        request_id=str(get_request_id() or uuid.uuid4()),
        metadata={
            'accion': ACCION_AUDIT_RESPUESTA,
            'respuesta': respuesta,
            'canal': 'app_movil',
            'turno_id': turno.pk,
            'inicio': _inicio_utc(turno.fecha_hora_inicio),
            'estado_anterior': estado_anterior,
            'estado_nuevo': turno.estado,
            'view': 'TurnosMovil.respuesta_asistencia',
            **(extra or {}),
        },
        success=True,
    )


def es_presencial(turno: Turno) -> bool:
    return (getattr(turno, 'origen', '') or '') == Turno.Origen.PRESENCIAL


def clasificar_aviso(turno: Turno) -> str | None:
    """``PRESENCIAL`` / ``PAGADO_APP`` / ``None`` (legacy). No mira estado ni hora."""
    if turno is None or not turno.pk or not turno.paciente_id:
        return None
    if es_presencial(turno):
        return TIPO_PRESENCIAL
    from .politicas_turno import turno_es_consulta_pagada_app

    if turno_es_consulta_pagada_app(turno):
        return TIPO_PAGADO_APP
    return None


def _llegada_o_atencion(turno: Turno) -> bool:
    """Llegada vigente del mismo turno/paciente o atención clínica ya iniciada."""
    from .politicas_turno import _atencion_de, llegada_pertinente

    return llegada_pertinente(turno) is not None or _atencion_de(turno) is not None


@dataclass(frozen=True)
class AvisoTurno:
    tipo: str
    apertura: datetime
    cierre: datetime
    hora_referencia: datetime
    elegible: bool
    acciones: tuple[str, ...]
    respondido: bool
    # Límite M01-M03 para reagendar (solo PAGADO_APP); distinto del cierre del aviso.
    reagendar_hasta: datetime | None = None

    def as_dict(self) -> dict:
        return {
            'tipo': self.tipo,
            'apertura': self.apertura.isoformat(),
            'cierre': self.cierre.isoformat(),
            'hora_referencia': self.hora_referencia.isoformat(),
            'elegible': self.elegible,
            'acciones': list(self.acciones),
            'respondido': self.respondido,
            'reagendar_hasta': (
                self.reagendar_hasta.isoformat() if self.reagendar_hasta is not None else None
            ),
        }


def evaluar_aviso_turno(
    user, turno: Turno, *, ahora: datetime | None = None, tipo: str | None = None,
    puede_reagendar=None,
) -> AvisoTurno | None:
    """Aviso del turno para el paciente dueño; ``None`` si no corresponde (legacy/otros).

    ``puede_reagendar`` (callable opcional) permite reutilizar la evaluación M01-M03
    ya calculada por el serializer.
    """
    from django.utils import timezone

    from .politicas_turno import _es_paciente_dueno, evaluar_reprogramacion_app

    if str(getattr(user, 'rol', '') or '').lower() != 'paciente':
        return None
    if turno.estado not in _ESTADOS_VIGENTES:
        return None
    if not _es_paciente_dueno(user, turno):
        return None
    tipo = tipo or clasificar_aviso(turno)
    if tipo is None:
        return None
    ahora = (ahora or _ahora()).replace(microsecond=0)
    inicio = turno.fecha_hora_inicio
    apertura = apertura_aviso(inicio)
    cierre = cierre_aviso(tipo, inicio)
    en_ventana = apertura <= ahora < cierre
    referencia = timezone.localtime(ahora, TZ_TURNOS)

    if tipo == TIPO_PRESENCIAL:
        respondido = turno.asistencia_confirmada_en is not None
        elegible = (
            en_ventana
            and not respondido
            and not bool(getattr(turno, 'requiere_aceptacion_paciente', False))
            and not _llegada_o_atencion(turno)
        )
        acciones = (RESPUESTA_ASISTIRE, RESPUESTA_NO_ASISTIRE) if elegible else ()
        return AvisoTurno(tipo, apertura, cierre, referencia, elegible, acciones, respondido)

    # PAGADO_APP: recordatorio de la víspera; «Reagendar» si M01-M03 aún lo permiten.
    from .politicas_turno import dentro_de_plazo_pagada, limite_reprogramacion_pagada

    limite = timezone.localtime(limite_reprogramacion_pagada(inicio), TZ_TURNOS)
    elegible = en_ventana and not _llegada_o_atencion(turno)
    acciones: tuple[str, ...] = ()
    if elegible and dentro_de_plazo_pagada(inicio, ahora):
        if puede_reagendar is None:
            puede = evaluar_reprogramacion_app(user, turno, ahora=ahora).puede
        else:
            puede = bool(puede_reagendar())
        if puede:
            acciones = (ACCION_REAGENDAR,)
    return AvisoTurno(
        tipo, apertura, cierre, referencia, elegible, acciones, False, reagendar_hasta=limite
    )


# ---------------------------------------------------------------------------
# Respuesta de asistencia (revalidación bajo lock).
# ---------------------------------------------------------------------------

def turno_fue_reemplazado(turno: Turno) -> bool:
    """True si el turno tiene un sucesor (reprogramación de consulta o de estudio)."""
    from estudios.models import HistorialTurnoSesionActividad
    from turnos.models import HistorialReprogramacionTurno

    if HistorialReprogramacionTurno.objects.filter(turno_anterior_id=turno.pk).exists():
        return True
    return HistorialTurnoSesionActividad.objects.filter(turno_anterior_id=turno.pk).exclude(
        turno_nuevo_id=turno.pk
    ).exists()


def validar_respuesta(user, turno: Turno, respuesta: str, inicio_cliente) -> bool:
    """Revalida (con el turno ya bloqueado) la respuesta del paciente.

    Devuelve ``True`` si la operación ya estaba aplicada (idempotente, sin cambios) y
    ``False`` si hay que aplicarla. Lanza ``RespuestaAsistenciaError`` si no corresponde.
    """
    from .politicas_turno import mismo_instante, presentacion_cerrada

    if str(getattr(user, 'rol', '') or '').lower() != 'paciente':
        raise RespuestaAsistenciaError('La asistencia la responde el propio paciente.', 'rol', 403)
    if not titular_en_bd(user, turno):
        # Revalidado en BD con el turno bloqueado (no desde la caché de la sesión).
        # Mismo resultado que un turno inexistente: no se revela titularidad ajena.
        raise RespuestaAsistenciaError('No encontrado.', 'no_encontrado', 404)
    if respuesta not in RESPUESTAS:
        raise RespuestaAsistenciaError('Respuesta inválida.', 'respuesta_invalida', 400)
    if turno_fue_reemplazado(turno) or not mismo_instante(inicio_cliente, turno.fecha_hora_inicio):
        raise RespuestaAsistenciaError(MSG_HORARIO_CAMBIADO, 'horario_cambiado', 409)
    if not es_presencial(turno):
        raise RespuestaAsistenciaError(MSG_NO_APLICA, 'no_aplica', 403)

    # Idempotencia: misma respuesta ya aplicada. Un CANCELADO solo es reintento válido
    # con evidencia de que lo liberó este paciente con «No asistiré» en este horario;
    # si canceló secretaría/médico o se anuló el estudio, es conflicto.
    if turno.estado == Turno.Estado.CANCELADO:
        if respuesta == RESPUESTA_NO_ASISTIRE and evidencia_no_asistire(user, turno):
            return True
        raise RespuestaAsistenciaError(MSG_NO_VIGENTE, 'no_vigente', 409)
    if (
        respuesta == RESPUESTA_ASISTIRE
        and turno.estado == Turno.Estado.CONFIRMADO
        and turno.asistencia_confirmada_en is not None
    ):
        return True

    if turno.estado not in _ESTADOS_VIGENTES:
        raise RespuestaAsistenciaError(MSG_NO_VIGENTE, 'no_vigente', 409)
    ahora = _ahora().replace(microsecond=0)
    if turno.fecha_hora_inicio <= ahora:
        raise RespuestaAsistenciaError(MSG_PASADO, 'turno_pasado', 409)
    if _llegada_o_atencion(turno) or presentacion_cerrada(turno):
        raise RespuestaAsistenciaError(MSG_EN_CURSO, 'en_curso', 409)
    if bool(getattr(turno, 'requiere_aceptacion_paciente', False)):
        raise RespuestaAsistenciaError(MSG_PROPUESTA, 'propuesta_pendiente', 409)
    if ahora < apertura_aviso(turno.fecha_hora_inicio):
        raise RespuestaAsistenciaError(MSG_ANTES_DE_HORA, 'antes_de_hora', 409)
    if respuesta == RESPUESTA_NO_ASISTIRE and turno.asistencia_confirmada_en is not None:
        raise RespuestaAsistenciaError(MSG_YA_RESPONDIO, 'ya_respondio', 409)
    return False


def motivo_bloqueo_canal_heredado(turno: Turno, *, accion: str) -> str | None:
    """Cierra los atajos heredados (``/asistencia/``, ``/confirmar/``) para turnos M07.

    - Propuesta de staff pendiente (``requiere_aceptacion_paciente``): ``/confirmar/``
      sigue siendo la aceptación (sin cambios).
    - PRESENCIAL: la confirmación va por la respuesta validada (ventana 12:00).
    - PAGADO_APP: no se pide ni se registra confirmación de asistencia.
    - Legacy: sin cambios (``None``).
    """
    if accion == 'confirmar' and bool(getattr(turno, 'requiere_aceptacion_paciente', False)):
        return None
    tipo = clasificar_aviso(turno)
    if tipo == TIPO_PRESENCIAL:
        return MSG_CONFIRMAR_PRESENCIAL
    if tipo == TIPO_PAGADO_APP:
        return MSG_SIN_CONFIRMACION_PAGADO
    return None
