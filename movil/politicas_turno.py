"""Políticas de turnos propias de la APP MÓVIL (TURNOS-M01).

Reprogramación por el propio paciente desde la app:

- Turno de ventanilla (``origen=PRESENCIAL``): no se reagenda por app.
- Consulta particular pagada por app (``PagoReservaTurno`` CONSULTA/PAGADO del
  mismo paciente, sobre el turno o un turno anterior de su cadena de
  reprogramaciones, con ``modalidad_cobertura=PARTICULAR``): una sola
  reprogramación, mismo médico, hasta las 14:00:00 inclusive del día hábil
  anterior al turno (hora de Buenos Aires; se descuentan sábados, domingos y
  feriados institucionales activos).
- Resto (turnos antiguos no identificados): política normal de compatibilidad
  (``turnos.turno_estado.puede_reprogramar_turno``).

El portal web y secretaría no usan este módulo.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from turnos.models import Turno

TZ_TURNOS = ZoneInfo('America/Argentina/Buenos_Aires')
HORA_LIMITE_REPROGRAMACION = time(14, 0, 0)
MAX_REPROGRAMACIONES_APP = 1
# Tope defensivo de días a retroceder buscando un día hábil.
_MAX_DIAS_RETROCESO = 31

MSG_PRESENCIAL = (
    'Este turno se sacó en ventanilla. Para cambiarlo comunicate con secretaría.'
)
MSG_MISMO_HORARIO = 'Elegí un horario distinto al de tu turno actual.'


def mismo_instante(nuevo, actual: datetime | None) -> bool:
    """True si ``nuevo`` (texto ISO o datetime) es el mismo instante que ``actual``.

    Compara instantes normalizados (zona horaria y sin fracciones de segundo), no
    texto: ``10:00-03:00`` y ``13:00Z`` son el mismo instante. Un valor inválido
    devuelve False y lo rechaza la validación habitual.
    """
    if actual is None or not nuevo:
        return False
    from django.utils.dateparse import parse_datetime

    try:
        valor = nuevo if isinstance(nuevo, datetime) else parse_datetime(str(nuevo))
    except (TypeError, ValueError):
        return False
    if valor is None:
        return False
    if timezone.is_naive(valor):
        valor = timezone.make_aware(valor, timezone.get_current_timezone())
    return valor.replace(microsecond=0) == actual.replace(microsecond=0)


def _ahora() -> datetime:
    """Hora actual (aislada para poder congelarla en tests)."""
    return timezone.now()


def _es_dia_habil(dia: date) -> bool:
    if dia.weekday() >= 5:
        return False
    from medicos.models import Feriado

    return not Feriado.objects.filter(fecha=dia, activo=True).exists()


def feriados_activos_entre(desde: date, hasta: date) -> set[date]:
    """Feriados institucionales ACTIVOS en ``[desde, hasta]`` con UNA consulta."""
    from medicos.models import Feriado

    return set(
        Feriado.objects.filter(activo=True, fecha__gte=desde, fecha__lte=hasta)
        .values_list('fecha', flat=True)
    )


def primeras_fechas_tras_dias_habiles(fecha_solicitud: date, cantidades) -> dict[int, date | None]:
    """TURNOS-M06c. Para cada N de ``cantidades``: primera fecha local de turno tal que
    entre ``fecha_solicitud`` y ella transcurren N días hábiles COMPLETOS.

    Se excluyen ambos extremos, sábados, domingos y feriados activos (mismo calendario
    que ``dia_habil_anterior``). Los días de atención del médico NO cuentan acá: solo
    condicionan la oferta de horarios. La fecha devuelta es el día siguiente al N-ésimo
    día hábil (desde ahí rige la disponibilidad normal de la agenda).

    Resuelve todos los N juntos, trayendo los feriados por bloques de fechas (en la
    práctica una sola consulta), nunca por día ni por horario. Si el cálculo excediera el
    rango de ``date`` devuelve ``None`` para ese N (sin fecha posible).
    """
    ns = sorted({int(n) for n in cantidades if int(n) >= 0})
    resultado: dict[int, date | None] = {}
    if not ns:
        return resultado
    idx = 0
    while idx < len(ns) and ns[idx] == 0:
        resultado[0] = fecha_solicitud
        idx += 1
    objetivo = ns[-1]
    contados = 0
    dia = fecha_solicitud
    try:
        while contados < objetivo:
            # Ventana estimada con margen para feriados; si no alcanza, sigue otro bloque.
            hasta = dia + timedelta(days=(objetivo - contados) * 7 // 5 + 14)
            feriados = feriados_activos_entre(dia + timedelta(days=1), hasta)
            while dia < hasta and contados < objetivo:
                dia += timedelta(days=1)
                if dia.weekday() < 5 and dia not in feriados:
                    contados += 1
                    while idx < len(ns) and ns[idx] == contados:
                        resultado[contados] = dia + timedelta(days=1)
                        idx += 1
    except OverflowError:
        pass
    for n in ns:
        resultado.setdefault(n, None)
    return resultado


def dia_habil_anterior(dia: date) -> date:
    """Día hábil inmediatamente anterior a ``dia`` (sin sábados, domingos ni feriados)."""
    candidato = dia - timedelta(days=1)
    for _ in range(_MAX_DIAS_RETROCESO):
        if _es_dia_habil(candidato):
            return candidato
        candidato -= timedelta(days=1)
    return candidato


def limite_reprogramacion_pagada(inicio: datetime) -> datetime:
    """14:00:00 (Buenos Aires) del día hábil anterior al inicio del turno."""
    dia_turno = timezone.localtime(inicio, TZ_TURNOS).date()
    dia = dia_habil_anterior(dia_turno)
    return datetime.combine(dia, HORA_LIMITE_REPROGRAMACION, tzinfo=TZ_TURNOS)


def dentro_de_plazo_pagada(inicio: datetime, ahora: datetime | None = None) -> bool:
    """Inclusive hasta 14:00:00; a las 14:00:01 ya no (se ignoran fracciones de segundo)."""
    ahora = ahora or _ahora()
    return ahora.replace(microsecond=0) <= limite_reprogramacion_pagada(inicio)


def _ids_cadena_turno(turno: Turno) -> list[int]:
    """El turno y sus anteriores según el historial de reprogramaciones."""
    from turnos.models import HistorialReprogramacionTurno

    ids = [turno.pk]
    actual = turno.pk
    for _ in range(20):
        anterior = (
            HistorialReprogramacionTurno.objects.filter(turno_nuevo_id=actual)
            .values_list('turno_anterior_id', flat=True)
            .first()
        )
        if not anterior or anterior in ids:
            break
        ids.append(anterior)
        actual = anterior
    return ids


def turno_es_consulta_pagada_app(turno: Turno) -> bool:
    """Consulta particular pagada por la app (pago propio, PAGADO, tipo CONSULTA).

    El pago queda vinculado al turno original; tras reagendar se lo encuentra por
    el historial de reprogramaciones (no se mueve ni se duplica).
    """
    if turno is None or not turno.pk or not turno.paciente_id:
        return False
    if (getattr(turno, 'modalidad_cobertura', '') or '') != Turno.ModalidadCobertura.PARTICULAR:
        return False
    from movil.models import PagoReservaTurno

    return PagoReservaTurno.objects.filter(
        paciente_id=turno.paciente_id,
        turno_id__in=_ids_cadena_turno(turno),
        tipo=PagoReservaTurno.Tipo.CONSULTA,
        estado=PagoReservaTurno.Estado.PAGADO,
    ).exists()


def ids_turnos_consulta_pagada_app(turnos) -> set[int]:
    """Versión por lotes de :func:`turno_es_consulta_pagada_app` (M08b).

    Mismo criterio (pago propio, PAGADO, tipo CONSULTA, cadena de reprogramaciones con
    el mismo orden y tope que ``_ids_cadena_turno``) con coste estable: una consulta por
    nivel de la cadena más larga + una de pagos, sin importar cuántos turnos se evalúan.
    Devuelve los ``pk`` pagados. Sin importes ni datos del pago.
    """
    from movil.models import PagoReservaTurno
    from turnos.models import HistorialReprogramacionTurno

    cand = {}
    for t in turnos:
        if t is None or not getattr(t, 'pk', None) or not getattr(t, 'paciente_id', None):
            continue
        if (getattr(t, 'modalidad_cobertura', '') or '') != Turno.ModalidadCobertura.PARTICULAR:
            continue
        cand[t.pk] = t
    if not cand:
        return set()
    cadenas = {pk: [pk] for pk in cand}
    frontera = {pk: pk for pk in cand}
    for _ in range(20):
        if not frontera:
            break
        anteriores: dict[int, int] = {}
        filas = (
            HistorialReprogramacionTurno.objects.filter(turno_nuevo_id__in=set(frontera.values()))
            .order_by('-created_at', '-id')
            .values_list('turno_nuevo_id', 'turno_anterior_id')
        )
        for nuevo, anterior in filas:
            anteriores.setdefault(nuevo, anterior)  # igual que ``.first()`` del helper
        siguiente = {}
        for raiz, actual in frontera.items():
            anterior = anteriores.get(actual)
            if not anterior or anterior in cadenas[raiz]:
                continue
            cadenas[raiz].append(anterior)
            siguiente[raiz] = anterior
        frontera = siguiente
    todos = {tid for ids in cadenas.values() for tid in ids}
    pagados = set(
        PagoReservaTurno.objects.filter(
            turno_id__in=todos,
            paciente_id__in={t.paciente_id for t in cand.values()},
            tipo=PagoReservaTurno.Tipo.CONSULTA,
            estado=PagoReservaTurno.Estado.PAGADO,
        ).values_list('turno_id', 'paciente_id')
    )
    return {
        pk
        for pk, t in cand.items()
        if any((tid, t.paciente_id) in pagados for tid in cadenas[pk])
    }


def _turno_es_presencial(turno: Turno) -> bool:
    return (getattr(turno, 'origen', '') or '') == Turno.Origen.PRESENCIAL


def _es_paciente_dueno(user, turno: Turno) -> bool:
    if str(getattr(user, 'rol', '') or '').lower() != 'paciente':
        return False
    from pacientes.services import ensure_paciente_linked_to_user

    paciente = ensure_paciente_linked_to_user(user)
    return bool(paciente and turno.paciente_id == paciente.pk)


def _fmt_limite(limite: datetime) -> str:
    return limite.strftime('%d/%m/%Y a las %H:%M')


@dataclass(frozen=True)
class EvaluacionReprogramacion:
    """Resultado único de la política para un turno (evita recalcular por campo)."""

    motivo_bloqueo: str | None
    reprogramar_hasta: str | None

    @property
    def puede(self) -> bool:
        return self.motivo_bloqueo is None


def evaluar_reprogramacion_app(
    user, turno: Turno, *, ahora: datetime | None = None
) -> EvaluacionReprogramacion:
    """Evalúa una sola vez pago, historial, feriados y plazo para el turno.

    Otros roles: se delega en la política normal (no se amplían acciones).
    ``ahora`` (M07a, opcional): hora de referencia del plazo de la consulta pagada
    (p. ej. el envío de un recordatorio); por defecto, la hora actual.
    """
    from turnos import turno_estado

    if str(getattr(user, 'rol', '') or '').lower() != 'paciente':
        if turno_estado.puede_reprogramar_turno(user, turno):
            return EvaluacionReprogramacion(None, None)
        return EvaluacionReprogramacion('No puede reprogramar este turno.', None)
    if not _es_paciente_dueno(user, turno):
        return EvaluacionReprogramacion('No podés reprogramar este turno.', None)
    if presentacion_cerrada(turno):
        return EvaluacionReprogramacion(MSG_EN_CURSO, None)
    # Sin consultas de historial/pago/feriados si el turno ya no puede cambiarse.
    if turno.estado not in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO):
        return EvaluacionReprogramacion('Este turno ya no admite reprogramación.', None)
    ahora = ahora or _ahora()
    if turno.fecha_hora_inicio <= ahora:
        return EvaluacionReprogramacion('El turno ya comenzó o pasó.', None)
    if _turno_es_presencial(turno):
        return EvaluacionReprogramacion(MSG_PRESENCIAL, None)
    if not turno_es_consulta_pagada_app(turno):
        # Compatibilidad: turnos antiguos sin pago móvil identificado.
        if turno_estado.puede_reprogramar_turno(user, turno):
            return EvaluacionReprogramacion(None, None)
        return EvaluacionReprogramacion(
            turno_estado.motivo_bloqueo_reprogramacion_paciente(turno), None
        )

    limite = limite_reprogramacion_pagada(turno.fecha_hora_inicio)
    hasta = limite.isoformat()

    def bloqueo(msg: str) -> EvaluacionReprogramacion:
        return EvaluacionReprogramacion(msg, hasta)

    if not turno_estado._turno_es_consulta_agenda(turno):
        return bloqueo('Los turnos de estudio los gestiona secretaría.')
    if turno.estado not in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO):
        return bloqueo('Este turno ya no admite reprogramación.')
    if turno.fecha_hora_inicio <= ahora:
        return bloqueo('El turno ya comenzó o pasó.')
    if bool(getattr(turno, 'requiere_aceptacion_paciente', False)):
        return bloqueo('Primero aceptá o rechazá el horario que propuso secretaría.')
    if int(getattr(turno, 'reprogramaciones_paciente', 0) or 0) >= MAX_REPROGRAMACIONES_APP:
        return bloqueo(
            'Ya usaste tu única reprogramación desde la app. '
            'Para otro cambio comunicate con secretaría.'
        )
    if ahora.replace(microsecond=0) > limite:
        return bloqueo(
            f'El plazo para reprogramar venció el {_fmt_limite(limite)} h '
            '(día hábil anterior al turno). Comunicate con secretaría.'
        )
    return EvaluacionReprogramacion(None, hasta)


# --------------------------------------------------------------------------
# TURNOS-M02: estado de presentación para el PACIENTE en la app (solo lectura).
#
# No modifica estados en BD. Señales, en orden de prioridad:
#   1. Turno CANCELADO (incluye no asistencia)          → CANCELADO
#   2. Atención clínica FINALIZADA (cierre del médico)  → REALIZADO
#   3. Atención ABIERTA / EN_REVISION                   → EN_ATENCION
#   4. Llegada del MISMO turno y paciente (no lab) en cola clínica:
#      EN_ESPERA (pase de secretaría), LLAMADO zona MEDICO, EN_ATENCION → EN_ATENCION
#   5. Turno REALIZADO sin atención (histórico administrativo) → REALIZADO
#   6. Llegada anunciada en sala (EN_ESPERA_RECEPCION) o llamada a ventanilla
#      (LLAMADO fuera de zona MEDICO)                   → CONFIRMADO
#   7. Estado del turno (RESERVADO / CONFIRMADO).
# ATENDIDO de recepción es administrativo: no es cierre clínico.
# Estudios y otros perfiles: se muestra el estado del turno sin cambios.
# --------------------------------------------------------------------------

PRESENTACION_EN_ATENCION = 'EN_ATENCION'
PRESENTACION_REALIZADO = Turno.Estado.REALIZADO
ESTADOS_PRESENTACION_CERRADA = (PRESENTACION_EN_ATENCION, PRESENTACION_REALIZADO)
ATTR_LLEGADAS_PREFETCH = 'llegadas_pertinentes_m02'


def queryset_llegadas_pertinentes():
    """Llegadas que pueden representar al turno: sin laboratorio ni anuladas, recientes primero."""
    from recepcion.models import LlegadaRecepcion

    return (
        LlegadaRecepcion.objects.exclude(
            tipo_actividad=LlegadaRecepcion.TipoActividad.EXTRACCION
        )
        .exclude(
            estado_flujo__in=(
                LlegadaRecepcion.EstadoFlujo.CANCELADO,
                LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
            )
        )
        .order_by('-id')
    )


def prefetch_presentacion():
    """``Prefetch`` para listar turnos sin N+1 (usar junto a ``select_related('atencion')``)."""
    from django.db.models import Prefetch

    return Prefetch(
        'llegadas_recepcion',
        queryset=queryset_llegadas_pertinentes(),
        to_attr=ATTR_LLEGADAS_PREFETCH,
    )


def llegada_pertinente(turno: Turno):
    """Llegada vigente más reciente del MISMO turno y paciente (nunca otra del día)."""
    if not turno.pk or not turno.paciente_id:
        return None
    llegadas = getattr(turno, ATTR_LLEGADAS_PREFETCH, None)
    if llegadas is None:
        llegadas = list(
            queryset_llegadas_pertinentes().filter(
                turno_id=turno.pk, paciente_id=turno.paciente_id
            )[:1]
        )
    for llegada in llegadas:
        if llegada.paciente_id == turno.paciente_id:
            return llegada
    return None


def _atencion_de(turno: Turno):
    """Atención clínica del turno, solo si es del MISMO paciente."""
    from django.core.exceptions import ObjectDoesNotExist

    try:
        atencion = turno.atencion
    except ObjectDoesNotExist:
        return None
    if atencion is None or atencion.paciente_id != turno.paciente_id:
        return None
    return atencion


def _es_estudio_para_presentacion(turno: Turno) -> bool:
    from django.core.exceptions import ObjectDoesNotExist
    from medicos.agenda import tipo_para_recurso

    if tipo_para_recurso(turno.recurso) == 'ESTUDIO':
        return True
    try:
        return getattr(turno, 'estudio_complementario', None) is not None
    except ObjectDoesNotExist:
        return False


def estado_presentacion_paciente(turno: Turno) -> str:
    """Estado a mostrar al paciente en la app para una consulta (ver tabla arriba)."""
    from recepcion.models import LlegadaRecepcion

    estado = turno.estado
    if estado == Turno.Estado.CANCELADO:
        return estado
    if _es_estudio_para_presentacion(turno):
        return estado

    from turnos.models import Atencion

    atencion = _atencion_de(turno)
    if atencion is not None:
        if atencion.estado_clinico == Atencion.EstadoClinico.FINALIZADA:
            return PRESENTACION_REALIZADO
        if atencion.estado_clinico in (
            Atencion.EstadoClinico.ABIERTA,
            Atencion.EstadoClinico.EN_REVISION,
        ):
            return PRESENTACION_EN_ATENCION

    flujo = LlegadaRecepcion.EstadoFlujo
    llegada = llegada_pertinente(turno)
    zona_medico = bool(llegada) and (llegada.zona_llamado or '') == 'MEDICO'
    if llegada is not None and (
        llegada.estado_flujo in (flujo.EN_ESPERA, flujo.EN_ATENCION)
        or (llegada.estado_flujo == flujo.LLAMADO and zona_medico)
    ):
        return PRESENTACION_EN_ATENCION
    if estado == Turno.Estado.REALIZADO:
        return estado  # histórico administrativo: no se inventa epicrisis
    if llegada is not None and (
        llegada.estado_flujo == flujo.EN_ESPERA_RECEPCION
        or (llegada.estado_flujo == flujo.LLAMADO and not zona_medico)
    ):
        return Turno.Estado.CONFIRMADO
    return estado


def presentacion_cerrada(turno: Turno) -> bool:
    """True si la consulta ya está en atención o realizada (sin cambios desde la app)."""
    return estado_presentacion_paciente(turno) in ESTADOS_PRESENTACION_CERRADA


MSG_EN_CURSO = 'La consulta ya está en curso o finalizada; no admite cambios desde la app.'


def motivo_bloqueo_reprogramacion_app(user, turno: Turno) -> str | None:
    """Mensaje de bloqueo para el paciente en la app, o ``None`` si puede reprogramar."""
    return evaluar_reprogramacion_app(user, turno).motivo_bloqueo


def puede_reprogramar_turno_app(user, turno: Turno) -> bool:
    return evaluar_reprogramacion_app(user, turno).puede
