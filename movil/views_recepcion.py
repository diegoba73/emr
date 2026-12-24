"""Anuncio de llegada desde la app (Estoy en sala / laboratorio)."""
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from pacientes.services import ensure_paciente_linked_to_user
from recepcion import services as recepcion_services
from recepcion.models import LlegadaRecepcion
from recepcion.ruteo import tipo_actividad_desde_turno
from turnos.models import Turno

from .authentication import AutenticacionMovil, RolMovil

# Ventana: desde 1 h antes del inicio hasta el inicio (no después).
VENTANA_ESTOY_EN_SALA = timedelta(hours=1)


MSG_SALA_EN_CURSO = 'Tu consulta ya está en curso. No hace falta anunciarte en recepción.'


def _consulta_en_curso(turno) -> bool:
    """Consulta en atención o realizada según la presentación del paciente (M02)."""
    from movil.politicas_turno import presentacion_cerrada

    return presentacion_cerrada(turno)


def _paciente_o_403(user):
    if str(user.rol).lower() != 'paciente':
        raise PermissionDenied('Solo el paciente puede anunciarse desde la app.')
    paciente = ensure_paciente_linked_to_user(user)
    if not paciente:
        raise ValidationError('Tu usuario no tiene ficha de paciente vinculada.')
    return paciente


def bloquear_titular_movil(request, paciente_id) -> bool:
    """
    M08b: titularidad actual bajo bloqueo (llamar dentro de ``transaction.atomic``).

    Bloquea la ficha del paciente (solo esa fila) y confirma desde la base que sigue
    vinculada al usuario de la sesión, que la cuenta está activa y que la sesión móvil
    no fue revocada ni venció. No confía en la ficha leída antes del bloqueo.

    Orden único de bloqueo (igual que la edición/reprogramación del personal, que toma
    turno → paciente, y la ventanilla, turno → llegada):
    - «Estoy en sala»: turno → paciente → llegada (el turno se bloquea antes de llamar acá).
    - «Ya voy» y GET de llamado: paciente → llegada (no bloquean turno).
    """
    from pacientes.models import Paciente

    user = request.user
    if not paciente_id or not getattr(user, 'pk', None):
        return False
    bloqueado = (
        # Solo columnas de la ficha (sin joins): el bloqueo es de esa fila.
        Paciente.objects.select_for_update()
        .filter(pk=paciente_id, user_id=user.pk)
        .order_by('pk')  # sin ``Meta.ordering`` (podría sumar joins al FOR UPDATE)
        .values_list('pk', flat=True)
        .first()
    )
    if bloqueado is None:
        return False
    return _cuenta_y_sesion_vigentes(request)


def titular_movil_vigente(request, paciente_id) -> bool:
    """
    M08b (revisión): misma comprobación que ``bloquear_titular_movil`` sin tomar otro
    bloqueo. Se usa al concluir la espera de un bloqueo posterior (p. ej. la llegada del
    «Ya voy»): ficha aún vinculada, cuenta activa y sesión móvil vigente con el reloj actual.
    """
    from pacientes.models import Paciente

    user = request.user
    if not paciente_id or not getattr(user, 'pk', None):
        return False
    if not Paciente.objects.filter(pk=paciente_id, user_id=user.pk).exists():
        return False
    return _cuenta_y_sesion_vigentes(request)


def _cuenta_y_sesion_vigentes(request) -> bool:
    from django.contrib.auth import get_user_model

    from .models import SesionMovil

    user = request.user
    if not get_user_model().objects.filter(pk=user.pk, is_active=True).exists():
        return False
    sesion = getattr(request, 'auth', None)
    if isinstance(sesion, SesionMovil):
        return SesionMovil.objects.filter(
            pk=sesion.pk, user_id=user.pk, revocada=False, expira_en__gt=timezone.now()
        ).exists()
    return True


# M08b: consulta particular pagada por la app → puede esperar sin hacer la fila
# administrativa. Solo para el titular; no es prioridad clínica ni cambia el orden.
MSG_PAGADO_SIN_FILA = (
    'Tu consulta ya está pagada: podés esperar en la sala sin hacer la fila de recepción. '
    'Te van a llamar por pantalla. El orden de atención no cambia.'
)


def campos_pago_titular(pagado: bool) -> dict:
    """Campos aditivos para el titular (sin importe, CBU ni comprobante)."""
    return {
        'pagado_online': bool(pagado),
        'mensaje_pago': MSG_PAGADO_SIN_FILA if pagado else '',
    }


def _payload_anuncio(llegada, *, modo: str, tipo_actividad: str, turno_id=None, pagado=None):
    msg = getattr(llegada, '_mensaje_paciente', '') or (
        f'Tu código es {llegada.codigo_llamado or "—"}. Esperá el llamado.'
    )
    data = {
        'ok': True,
        'modo': modo,
        'mensaje': msg,
        'llegada_id': llegada.pk,
        'turno_id': turno_id or llegada.turno_id,
        'codigo_llamado': llegada.codigo_llamado or '',
        'numero_orden_dia': llegada.numero_orden_dia,
        'prefijo_llamado': llegada.prefijo_llamado or '',
        'tipo_actividad': tipo_actividad,
        'puesto': llegada.puesto.label_publico if llegada.puesto_id else '',
        'estado_flujo': llegada.estado_flujo,
    }
    if pagado is not None:
        data.update(campos_pago_titular(pagado))
    return data


def _inicio_aware(turno):
    inicio = turno.fecha_hora_inicio
    if timezone.is_naive(inicio):
        inicio = timezone.make_aware(inicio)
    return inicio


def _en_ventana_estoy_en_sala(turno, now=None) -> bool:
    """True si el turno es hoy y ahora está en [inicio-1h, inicio)."""
    now = now or timezone.now()
    inicio = _inicio_aware(turno)
    if timezone.localdate(inicio) != timezone.localdate(now):
        return False
    return inicio - VENTANA_ESTOY_EN_SALA <= now < inicio


def _iso_local(dt) -> str:
    """ISO 8601 con zona (hora local del servidor), con la precisión original."""
    return timezone.localtime(dt).isoformat()


def campos_ventana(turno) -> dict:
    """
    M08b (aditivo): límites de la ventana «Estoy en sala» [desde, hasta) en ISO con zona,
    para que el celular calcule la apertura con la hora del servidor (``servidor_ahora``)
    aunque su reloj esté desajustado. Se calcula como ``_en_ventana_estoy_en_sala``.
    """
    inicio = _inicio_aware(turno)
    return {
        'ventana_desde': _iso_local(inicio - VENTANA_ESTOY_EN_SALA),
        'ventana_hasta': _iso_local(inicio),
    }


ESTADOS_ANUNCIABLES = (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO)
TIPOS_ANUNCIABLES = ('CONSULTA', 'ESTUDIO', 'PROCEDIMIENTO')
MSG_TURNO_NO_DISPONIBLE = 'Ese turno no está disponible para anunciarte hoy.'


def _rango_hoy():
    hoy = timezone.localdate()
    start = timezone.make_aware(datetime.strptime(hoy.isoformat(), '%Y-%m-%d'))
    return start, start + timedelta(days=1)


_FLUJOS_NO_REUTILIZABLES = (
    LlegadaRecepcion.EstadoFlujo.CANCELADO,
    LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
)


def _llegadas_ajenas_hoy(turno_ref, paciente_id):
    """Llegadas de hoy del turno que ``checkin_turno`` reutilizaría y no son del paciente."""
    return (
        LlegadaRecepcion.objects.filter(turno=turno_ref, fecha=timezone.localdate())
        .exclude(estado_flujo__in=_FLUJOS_NO_REUTILIZABLES)
        .exclude(paciente_id=paciente_id)
    )


def _turnos_hoy_consulta_estudio(paciente):
    from movil.politicas_turno import prefetch_presentacion
    from recepcion.ruteo import prefetch_sesiones_estudio

    from django.db.models import Exists, OuterRef

    start, end = _rango_hoy()
    turnos = list(
        Turno.objects.filter(
            paciente=paciente,
            fecha_hora_inicio__gte=start,
            fecha_hora_inicio__lt=end,
            estado__in=ESTADOS_ANUNCIABLES,
        )
        # Mismo criterio que bloquea el POST (llegada vigente de hoy del turno, de
        # otra persona), en la misma consulta: sin queries por turno ni datos ajenos.
        .annotate(llegada_ajena_hoy=Exists(_llegadas_ajenas_hoy(OuterRef('pk'), paciente.pk)))
        # Presentación (en curso) sin consultas extra por turno.
        .select_related('recurso', 'medico', 'atencion', 'estudio_complementario')
        # Sesiones 2..N de un estudio multisesión: el tipo sale del prefetch (sin N+1).
        .prefetch_related(prefetch_presentacion(), prefetch_sesiones_estudio())
        .order_by('fecha_hora_inicio')
    )
    out = []
    for t in turnos:
        tipo = tipo_actividad_desde_turno(t)
        # Consulta, estudio y procedimiento de sala (misma UI de anuncio).
        if tipo in TIPOS_ANUNCIABLES:
            out.append((t, tipo))
    return out


MSG_ANUNCIO_EN_RECEPCION = (
    'No pudimos anunciarte desde la app para este turno. Acercate a recepción.'
)


def _llegada_activa_turno(turno):
    """Llegada de hoy del turno, solo si es del paciente titular (nunca de otra persona)."""
    hoy = timezone.localdate()
    if not turno.paciente_id:
        return None
    return (
        LlegadaRecepcion.objects.filter(turno=turno, fecha=hoy, paciente_id=turno.paciente_id)
        .exclude(
            estado_flujo__in=[
                LlegadaRecepcion.EstadoFlujo.CANCELADO,
                LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
                LlegadaRecepcion.EstadoFlujo.ATENDIDO,
            ]
        )
        .select_related('puesto')
        .order_by('-id')
        .first()
    )


def _llegada_lab_hoy(paciente):
    """Extracción de hoy del paciente: walk-in sin turno o con turno propio (nunca ajeno)."""
    from django.db.models import Q

    hoy = timezone.localdate()
    return (
        LlegadaRecepcion.objects.filter(
            paciente=paciente,
            fecha=hoy,
            tipo_actividad='EXTRACCION',
        )
        .filter(Q(turno__isnull=True) | Q(turno__paciente_id=paciente.pk))
        .exclude(
            estado_flujo__in=[
                LlegadaRecepcion.EstadoFlujo.CANCELADO,
                LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
                LlegadaRecepcion.EstadoFlujo.ATENDIDO,
            ]
        )
        .select_related('puesto')
        .order_by('-id')
        .first()
    )


def _llegadas_activas_por_turno(turnos) -> dict:
    """Igual que ``_llegada_activa_turno`` para varios turnos, en una sola consulta."""
    turnos = [t for t in turnos if t.pk and t.paciente_id]
    if not turnos:
        return {}
    duenos = {t.pk: t.paciente_id for t in turnos}
    out: dict = {}
    qs = (
        LlegadaRecepcion.objects.filter(turno_id__in=list(duenos), fecha=timezone.localdate())
        .exclude(
            estado_flujo__in=[
                LlegadaRecepcion.EstadoFlujo.CANCELADO,
                LlegadaRecepcion.EstadoFlujo.NO_ASISTIO,
                LlegadaRecepcion.EstadoFlujo.ATENDIDO,
            ]
        )
        .select_related('puesto')
        .order_by('-id')
    )
    for llegada in qs:
        if llegada.paciente_id == duenos.get(llegada.turno_id):
            out.setdefault(llegada.turno_id, llegada)
    return out


def _pagados_titular(turnos_tipos) -> set:
    """Turnos de consulta vigentes pagados por la app (lote, coste estable)."""
    return recepcion_services.ids_turnos_pagados_online(turnos_tipos)


def _estado_turnos_estoy_en_sala(paciente, candidatos=None, now=None):
    """
    Por cada turno de hoy (consulta/estudio): ventana + anuncio (+ pago y ventana, aditivos).

    Contrato mínimo de cada ítem (siempre): ``turno_id``, ``tipo_actividad``, ``en_ventana``,
    ``puedo_estoy_en_sala``, ``anunciado``, ``en_curso``, ``codigo_llamado``.
    Campos opcionales M08b (el cliente M08d debe tolerar su ausencia):
    - ``pagado_online`` / ``mensaje_pago``: se omiten si una llegada vigente de otra
      persona bloquea el ítem (no se revela motivo ni dato ajeno); en el resto se envían.
    - ``ventana_desde`` / ``ventana_hasta``: solo en ítems aptos para anunciarse más
      tarde o ahora (sin bloqueo, sin anuncio previo y sin consulta en curso).
    La hora de referencia del servidor va una sola vez en el objeto raíz (``servidor_ahora``).
    """
    items = []
    now = now or timezone.now()
    candidatos = _turnos_hoy_consulta_estudio(paciente) if candidatos is None else candidatos
    llegadas = _llegadas_activas_por_turno([t for t, _ in candidatos])
    pagados = _pagados_titular(candidatos)
    for turno, tipo in candidatos:
        llegada = llegadas.get(turno.pk)
        anunciado = bool(
            llegada
            and llegada.estado_flujo != LlegadaRecepcion.EstadoFlujo.PROGRAMADO
        )
        en_ventana = _en_ventana_estoy_en_sala(turno, now)
        en_curso = _consulta_en_curso(turno)
        # Sin exponer el motivo: si el POST lo rechazaría por una llegada ajena, no se ofrece.
        bloqueado = bool(getattr(turno, 'llegada_ajena_hoy', False))
        puedo = en_ventana and not anunciado and not en_curso and not bloqueado
        item = {
            'turno_id': turno.pk,
            'tipo_actividad': tipo,
            'en_ventana': en_ventana,
            'puedo_estoy_en_sala': puedo,
            'anunciado': anunciado,
            'en_curso': en_curso,
            'codigo_llamado': (llegada.codigo_llamado or '') if anunciado and llegada else '',
        }
        if not bloqueado:
            # M08b (aditivo, solo titular): espera sin fila administrativa.
            item.update(campos_pago_titular(turno.pk in pagados))
            if not anunciado and not en_curso:
                item.update(campos_ventana(turno))
        items.append(item)
    return items


class RecepcionHoyMovil(APIView):
    """Estado de anuncio del día para la UI (Estoy en sala / lab)."""

    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]

    def get(self, request):
        paciente = _paciente_o_403(request.user)
        now = timezone.now()
        items = _estado_turnos_estoy_en_sala(paciente, now=now)
        elegible = next((i for i in items if i['puedo_estoy_en_sala']), None)
        # «Esperá el llamado» solo para un anuncio que todavía espera en recepción.
        anunciado_item = next((i for i in items if i['anunciado'] and not i['en_curso']), None)
        turno_hoy_id = None
        if elegible:
            turno_hoy_id = elegible['turno_id']
        elif anunciado_item:
            turno_hoy_id = anunciado_item['turno_id']
        elif items:
            turno_hoy_id = items[0]['turno_id']

        llegada_turno = None
        if anunciado_item:
            turno = Turno.objects.filter(pk=anunciado_item['turno_id'], paciente=paciente).first()
            llegada_turno = _llegada_activa_turno(turno) if turno else None

        lab = _llegada_lab_hoy(paciente)
        return Response(
            {
                'turno_hoy_id': turno_hoy_id,
                # M08b (aditivo): hora de referencia del servidor (ISO con zona), la misma
                # con la que se calcularon ``en_ventana`` y ``puedo_estoy_en_sala``.
                'servidor_ahora': _iso_local(now),
                'puedo_estoy_en_sala': bool(elegible),
                'turnos_estoy_en_sala': items,
                'estoy_en_sala': (
                    _payload_anuncio(
                        llegada_turno,
                        modo='turno',
                        tipo_actividad=llegada_turno.tipo_actividad,
                        turno_id=anunciado_item['turno_id'],
                        pagado=anunciado_item.get('pagado_online', False),
                    )
                    if anunciado_item and llegada_turno
                    else None
                ),
                'lab': (
                    _payload_anuncio(
                        lab, modo='walkin', tipo_actividad='EXTRACCION'
                    )
                    if lab
                    else None
                ),
            }
        )


class EstoyEnSalaMovil(APIView):
    """Paciente con turno hoy (consulta/estudio) se anuncia a cola de recepción."""

    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]

    def post(self, request):
        paciente = _paciente_o_403(request.user)
        turno_id = request.data.get('turno_id')
        candidatos = _turnos_hoy_consulta_estudio(paciente)
        if not candidatos:
            raise ValidationError(
                'No tenés un turno de consulta o estudio para hoy. Acercate a recepción.'
            )
        turno = None
        tipo = None
        if turno_id is not None:
            try:
                tid = int(turno_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError('turno_id inválido.') from exc
            for t, tip in candidatos:
                if t.pk == tid:
                    turno, tipo = t, tip
                    break
            if turno is None:
                raise ValidationError(MSG_TURNO_NO_DISPONIBLE)
        else:
            # Preferir uno en ventana sin llegada ajena; si no, el primero en ventana o del
            # día (fallará abajo con respuesta segura; todo se revalida bajo lock).
            en_ventana = [(t, tip) for t, tip in candidatos if _en_ventana_estoy_en_sala(t)]
            elegibles = [(t, tip) for t, tip in en_ventana if not getattr(t, 'llegada_ajena_hoy', False)]
            turno, tipo = (elegibles or en_ventana or candidatos)[0]

        if not _en_ventana_estoy_en_sala(turno):
            raise ValidationError(
                'Solo podés anunciarte desde 1 hora antes del turno y hasta la hora de inicio.'
            )

        no_disponible = {'detail': MSG_TURNO_NO_DISPONIBLE, 'code': 'turno_no_disponible'}
        with transaction.atomic():
            # M08b (revisión): un solo orden de bloqueo turno → paciente → llegada, igual
            # que la edición/reprogramación del personal (turno → paciente) y la ventanilla
            # (turno → llegada). Primero el turno, solo su fila (sin joins nullable).
            bloqueado = Turno.objects.select_for_update().filter(pk=turno.pk).first()
            if bloqueado is None:
                raise ValidationError(no_disponible)
            # Titularidad, cuenta y sesión desde la base bajo bloqueo de la ficha; se
            # comprueba después de esperar el turno (pudo revocarse mientras tanto).
            if not bloquear_titular_movil(request, paciente.pk):
                raise ValidationError(no_disponible)
            # Releer el turno ya bloqueado (nadie más puede cambiarlo) y revalidar dueño,
            # día, estado, tipo y ventana con el reloj posterior a las esperas.
            start, end = _rango_hoy()
            turno = (
                Turno.objects.filter(
                    pk=bloqueado.pk,
                    paciente=paciente,
                    estado__in=ESTADOS_ANUNCIABLES,
                    fecha_hora_inicio__gte=start,
                    fecha_hora_inicio__lt=end,
                )
                .select_related('recurso', 'estudio_complementario')
                .first()
            )
            tipo = tipo_actividad_desde_turno(turno) if turno is not None else None
            if turno is None or tipo not in TIPOS_ANUNCIABLES:
                raise ValidationError(no_disponible)
            if not _en_ventana_estoy_en_sala(turno):
                raise ValidationError(
                    'Solo podés anunciarte desde 1 hora antes del turno y hasta la hora de inicio.'
                )
            # Si la consulta ya pasó con el médico o terminó, no se reenvía al
            # paciente a ventanilla (también por acceso directo).
            if _consulta_en_curso(turno):
                raise ValidationError({'detail': MSG_SALA_EN_CURSO, 'code': 'consulta_en_curso'})
            # El servicio reutiliza cualquier llegada vigente del turno de hoy: si hay
            # una de otra persona, no se anuncia ni se toca (sin datos ajenos).
            ajena = _llegadas_ajenas_hoy(turno, paciente.pk).exists()
            if ajena:
                raise ValidationError({'detail': MSG_ANUNCIO_EN_RECEPCION, 'code': 'anuncio_no_disponible'})
            motivo = 'CON_TURNO' if tipo == 'CONSULTA' else 'ESTUDIO'
            tipo_resp = 'CONSULTA' if tipo == 'CONSULTA' else 'ESTUDIO'
            try:
                llegada = recepcion_services.checkin_turno(
                    turno=turno, motivo=motivo, pasar_a_medico=False, paciente_esperado_id=paciente.pk
                )
            except ValidationError as exc:
                # Sin puesto válido para la sede del turno: rechazo seguro, sin texto
                # técnico; el turno sigue pendiente en el tablero de su sede.
                if isinstance(exc.detail, dict) and 'puesto' in exc.detail:
                    raise ValidationError(
                        {'detail': MSG_ANUNCIO_EN_RECEPCION, 'code': 'anuncio_no_disponible'}
                    ) from exc
                raise
            # Defensa final: fila incompatible → rollback del atomic, sin payload.
            if llegada.turno_id != turno.pk or llegada.paciente_id != paciente.pk:
                raise ValidationError({'detail': MSG_ANUNCIO_EN_RECEPCION, 'code': 'anuncio_no_disponible'})
            pagado = turno.pk in _pagados_titular([(turno, tipo)])
        return Response(
            _payload_anuncio(
                llegada, modo='turno', tipo_actividad=tipo_resp, turno_id=turno.pk, pagado=pagado
            )
        )


class AnuncioLabMovil(APIView):
    """Paciente se anuncia a sala de extracción (sin reingresar DNI)."""

    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]

    def post(self, request):
        paciente = _paciente_o_403(request.user)
        with transaction.atomic():
            llegada = recepcion_services.checkin_walkin(
                paciente=paciente,
                tipo_actividad='EXTRACCION',
                motivo='EXTRACCION',
            )
        return Response(
            _payload_anuncio(llegada, modo='walkin', tipo_actividad='EXTRACCION')
        )
