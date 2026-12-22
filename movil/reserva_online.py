"""TURNOS-M05: reserva de consulta desde la app con transferencia al CBU del médico.

Piloto SOLO CBU, pago TOTAL, consulta PARTICULAR (la obra social solo puede dar una
tarifa especial configurada por el médico; una obra no atendida nunca bloquea la
consulta particular y nunca se factura a la obra). Sin efectivo, Mercado Pago ni seña.

Circuito: cotizar (token firmado) → retener (aceptación explícita de condiciones;
recién ahí se entrega CBU/titular al dueño) → comprobante (≤ 2 h exactas) →
verificador confirma con referencia bancaria (Turno CONFIRMADO + PagoReservaTurno
PAGADO en un único atomic), pide corrección (retiene) o descarta con motivo (libera).

Orden de cerrojos SIEMPRE: paciente → médico → recurso → retención. El reloj se lee
después de tomar los cerrojos. Nada de montos, estados ni ids ajenos viene del cliente.
Cada cerrojo es ``FOR UPDATE OF`` una sola tabla, sin JOINs (``retenciones.bloquear_fila``).

Unicidad de la referencia bancaria: CBU congelado (22 dígitos ASCII validados) +
referencia normalizada, ÚNICOS en la BD sin importar titular, médico ni clave de firma
(dos profesionales pueden compartir cuenta). ``destino_hash`` solo liga la cotización
al destino vigente (médico, CBU y titular) para exigir recotizar si cambian.
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, Max, OuterRef
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError as DRFValidationError

from . import condiciones_consulta as condiciones
from . import retenciones as ret_mod
from .configuracion_consulta import (
    MOTIVO_ANTICIPACION,
    MOTIVO_DIA,
    ZONA_BA,
    afiliacion_vigente,
    cumple_anticipacion,
    evaluar_condiciones,
    fecha_minima_reserva,
    fechas_minimas_reserva,
    plazo_dias_habiles,
    resolver_precio,
    secretaria_elegible,
)
from .models import (
    PLAZO_COMPROBANTE_HORAS,
    AccionRetencion,
    AsignacionSecretariaMedico,
    ComprobanteRetencion,
    ConfiguracionConsultaOnline,
    PagoReservaTurno,
    RetencionTurnoCBU,
    cbu_valido,
)
from .pago_reserva import pago_reserva_habilitado

VIGENCIA_COTIZACION_SEG = 15 * 60
SALT_COTIZACION = 'movil.reserva_cbu.cotizacion.v1'
MONEDA = 'ARS'

MSG_NO_DISPONIBLE = 'La reserva con pago desde la app no está disponible en este momento.'
MSG_MEDICO_NO_HABILITADO = 'Este profesional no tiene turnos online disponibles.'
MSG_HORARIO_NO_DISPONIBLE = 'Ese horario ya no está disponible. Elegí otro.'
MSG_DIA = 'El profesional no atiende turnos online ese día.'
MSG_RECOTIZAR = 'El precio, los datos de pago o las condiciones cambiaron. Revisá la nueva cotización.'
MSG_COTIZACION_VENCIDA = 'La cotización venció. Volvé a elegir el horario.'
MSG_COTIZACION_INVALIDA = 'No pudimos validar la cotización. Volvé a elegir el horario.'
MSG_ACEPTAR = 'Para reservar tenés que leer y aceptar las condiciones del servicio.'
MSG_VENCIDA = (
    'El plazo de 2 horas para cargar el comprobante venció y el horario se liberó. '
    'Si ya transferiste, comunicate con secretaría.'
)
MSG_EN_REVISION = 'Tu comprobante ya está en revisión. Te avisamos cuando lo verifiquen.'
MSG_NO_ADMITE = 'Esta reserva ya no admite cambios.'
MSG_MOTIVO = 'Indicá el motivo (entre 5 y 500 caracteres).'
MSG_REFERENCIA = 'Indicá la referencia bancaria de la transferencia (4 a 40 letras o números).'
MSG_REFERENCIA_USADA = 'Esa referencia bancaria ya se usó para otra reserva de esta cuenta.'
MSG_REGISTRO_CAJA = (
    'No se pudo registrar el cobro. La reserva sigue en revisión; intentá de nuevo en unos minutos.'
)
MSG_CONFLICTO = (
    'El horario ya no está libre en la agenda. La reserva sigue en revisión y el pago no se '
    'pierde: coordiná un nuevo horario con el paciente.'
)
MSG_CONFLICTO_ESPECIALIDAD = (
    'El paciente ya tiene otro turno de la misma especialidad. La reserva sigue en revisión y '
    'el pago no se pierde: coordiná con el paciente antes de confirmar.'
)
MSG_CONFLICTO_PASADO = (
    'El horario de esta reserva ya pasó y no se puede confirmar. La reserva sigue en revisión '
    'y el pago no se pierde: coordiná un nuevo horario con el paciente.'
)
MSG_SIN_ACCESO = 'No tenés acceso a esta reserva.'
MSG_DESCARTE_ESTADO = 'Solo se descarta una reserva con comprobante en revisión o en corrección.'
MSG_NO_ENCONTRADA = 'No encontramos esa reserva.'
MSG_VERSION_OBSOLETA = (
    'El comprobante cambió desde que lo revisaste. Actualizamos la bandeja: '
    'revisá el último comprobante antes de decidir.'
)

# Bandeja de verificación: solo la cola operativa (nunca el histórico) y acotada.
ESTADOS_COLA_VERIFICACION = (
    RetencionTurnoCBU.Estado.EN_REVISION, RetencionTurnoCBU.Estado.CORRECCION,
)
MAX_COLA_VERIFICACION = 200
MAX_HISTORICO_PACIENTE = 50


class ReservaError(Exception):
    def __init__(self, mensaje: str, code: str = 'reserva_invalida', status: int = 400,
                 extra: dict | None = None):
        self.mensaje, self.code, self.status = mensaje, code, status
        self.extra = dict(extra or {})  # datos útiles para la app (nunca técnicos)
        super().__init__(mensaje)


def _rol(user) -> str:
    return str(getattr(user, 'rol', '') or '').lower()


# ------------------------------------------------------------------ configuración del médico

def config_habilitada(medico) -> ConfiguracionConsultaOnline | None:
    cfg = ConfiguracionConsultaOnline.objects.filter(medico=medico, habilitada=True).first()
    if cfg is None or cfg.importe_particular is None or not cbu_valido(cfg.cbu):
        return None
    if not (cfg.cbu_titular or '').strip():
        return None
    return cfg


# TURNOS-M06c: una sola política de anticipación para listar médicos, horarios, cotizar y
# retener: N días hábiles completos (``configuracion_consulta.fecha_minima_reserva``).
# Solo alcanza NUEVAS reservas: comprobante, corrección y confirmación de una retención ya
# creada no la vuelven a aplicar.

def _fmt_fecha(d) -> str:
    return d.strftime('%d/%m/%Y')


def anticipacion_payload(plazo: int, fecha_minima) -> dict:
    """Plazo y primera fecha permitida (YYYY-MM-DD, hora de Buenos Aires)."""
    return {
        'anticipacion_minima_dias_habiles': plazo,
        'fecha_minima_reserva': fecha_minima.isoformat() if fecha_minima else None,
        # Compatibilidad con apps anteriores (texto «al menos N h»): equivalente
        # informativo, NO es la regla (la regla son días hábiles completos).
        'anticipacion_minima_horas': plazo * 24,
    }


def error_anticipacion(plazo: int, fecha_minima) -> ReservaError:
    texto = (
        f'Este profesional pide reservar con al menos {plazo} días hábiles completos de '
        'anticipación, para poder verificar la transferencia.'
    )
    if fecha_minima is not None:
        texto += f' Podés elegir turnos desde el {_fmt_fecha(fecha_minima)}.'
    else:
        texto += ' Por ahora no hay fechas disponibles con este profesional.'
    return ReservaError(texto, 'anticipacion_minima', 400, extra=anticipacion_payload(plazo, fecha_minima))


def destino_hash(medico_id: int, cbu: str, titular: str) -> str:
    """Hash con clave del servidor: liga la COTIZACIÓN al destino vigente sin exponerlo.

    No es la clave de unicidad de la referencia bancaria (esa es CBU + referencia).
    """
    return salted_hmac('movil.reserva_cbu.destino', f'{medico_id}|{cbu}|{titular.strip()}').hexdigest()


def _aviso_obra_social(paciente, precio) -> str:
    os_obj, _ = afiliacion_vigente(paciente)
    if os_obj is None and not precio.cobertura_no_atendida:
        return ''
    if precio.cobertura_no_atendida:
        return (
            'El profesional no atiende tu obra social: la consulta es particular, a la tarifa '
            'particular. No se factura a tu obra social.'
        )
    return condiciones.AVISO_SIN_OBRA_SOCIAL


def _medicos_qs():
    from medicos.models import DisponibilidadMedico

    franjas = DisponibilidadMedico.objects.filter(
        medico_id=OuterRef('medico_id'), activo=True, tipo='CONSULTA',
        recurso__tipo_recurso='CONSULTORIO', recurso__activo=True,
    )
    return (
        ConfiguracionConsultaOnline.objects.filter(habilitada=True, importe_particular__isnull=False)
        .exclude(cbu='')
        .filter(Exists(franjas))
        .select_related('medico', 'medico__especialidad')
        .order_by('medico__apellido', 'medico__nombre', 'medico_id')
    )


def medicos_habilitados(paciente, momento: datetime | None = None) -> list[dict]:
    """Médicos con consulta online habilitada y precio aplicable al paciente (sin CBU).

    ``momento``: reloj de la solicitud (el mismo que se informa como ``fecha_servidor``).
    """
    afiliacion = afiliacion_vigente(paciente)
    habilitadas = []
    for cfg in _medicos_qs():
        if not cbu_valido(cfg.cbu) or not (cfg.cbu_titular or '').strip():
            continue
        precio = resolver_precio(cfg, paciente, afiliacion=afiliacion)
        if precio.importe is not None:
            habilitadas.append((cfg, precio))
    # Un solo reloj y un solo cálculo de calendario para todos los plazos distintos.
    fechas = fechas_minimas_reserva(
        {plazo_dias_habiles(c) for c, _ in habilitadas}, momento or ret_mod.ahora(),
    )
    salida = []
    for cfg, precio in habilitadas:
        m = cfg.medico
        plazo = plazo_dias_habiles(cfg)
        salida.append({
            'id': m.pk,
            'nombre': f'{m.nombre or ""} {m.apellido or ""}'.strip(),
            'especialidad_id': m.especialidad_id,
            'especialidad': getattr(m.especialidad, 'nombre', '') if m.especialidad_id else '',
            'importe': str(precio.importe),
            'moneda': MONEDA,
            'origen_precio': precio.origen,
            'cobertura_no_atendida': precio.cobertura_no_atendida,
            **anticipacion_payload(plazo, fechas.get(plazo)),
            'dias_semana': list(cfg.dias_efectivos()),
        })
    return salida


# ------------------------------------------------------------------ slots y validación

def _medico_habilitado(medico_id):
    from medicos.models import Medico

    medico = Medico.objects.select_related('especialidad').filter(pk=medico_id).first()
    cfg = config_habilitada(medico) if medico is not None else None
    if cfg is None:
        raise ReservaError(MSG_MEDICO_NO_HABILITADO, 'medico_no_habilitado', 404)
    return medico, cfg


def horarios_para_paciente(medico_id, fecha) -> dict:
    """Slots de CONSULTA en CONSULTORIO para ``fecha`` + plazo y fecha mínima del médico.

    UNA lectura de configuración y UN reloj para los horarios y la fecha mínima de la
    respuesta. Una fecha anterior a la mínima no lista horarios (ni consulta la agenda).
    """
    from medicos.agenda import slots_disponibles
    from turnos.models import Recurso

    medico, cfg = _medico_habilitado(medico_id)
    momento = ret_mod.ahora()
    plazo = plazo_dias_habiles(cfg)
    fecha_minima = fecha_minima_reserva(cfg, momento)
    respuesta = {
        'fecha': fecha.isoformat(), 'fecha_servidor': momento.isoformat(),
        **anticipacion_payload(plazo, fecha_minima), 'slots': [],
    }
    if fecha_minima is None or fecha < fecha_minima or fecha.weekday() not in cfg.dias_efectivos():
        return respuesta
    slots = list(slots_disponibles(medico, fecha, 'CONSULTA'))
    consultorios = set(
        Recurso.objects.filter(
            pk__in={s['recurso_id'] for s in slots}, tipo_recurso='CONSULTORIO', activo=True,
        ).values_list('pk', flat=True)
    )
    for s in slots:
        inicio = parse_datetime(s['inicio'])
        if s['recurso_id'] not in consultorios or not cumple_anticipacion(inicio, fecha_minima):
            continue
        if inicio.astimezone(ZONA_BA).weekday() not in cfg.dias_efectivos():
            continue
        if inicio <= momento:
            continue
        respuesta['slots'].append({
            'horario_id': s['horario_id'], 'inicio': s['inicio'], 'fin': s['fin'],
            'duracion_min': s['duracion_min'],
        })
    return respuesta


def slots_para_paciente(medico_id, fecha) -> list[dict]:
    """Compatibilidad: solo la lista de horarios de ``horarios_para_paciente``."""
    return horarios_para_paciente(medico_id, fecha)['slots']


def _a_reserva_error(exc: DRFValidationError) -> ReservaError:
    return ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)


def _validar_slot(*, paciente, medico, cfg, horario, inicio, momento, bajo_lock, excluir_retencion=None):
    """Revalida todo en el servidor. Devuelve (fin, precio)."""
    from medicos.agenda import duracion_de, franja_publicada, ocupado, validar_reserva
    from turnos.paciente_reserva import TopeEspecialidadError, validar_tope_consulta_por_especialidad
    from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

    from .pago_reserva import validar_franja_consulta_movil

    if (
        horario is None or horario.medico_id != medico.pk or not horario.activo
        or not getattr(horario.recurso, 'activo', False)
    ):
        raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)
    try:
        validar_franja_consulta_movil(horario)
    except DRFValidationError:
        raise ReservaError(
            'Desde la app solo podés reservar consultas en consultorio.', 'solo_consulta', 400,
        ) from None
    if not isinstance(inicio, datetime) or timezone.is_naive(inicio):
        raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 400)
    # Mismo ``cfg`` y mismo ``momento`` que el llamador (al retener: leídos después de
    # los cerrojos, así que cubre el paso de medianoche y un plazo ampliado entre medio).
    fecha_minima = fecha_minima_reserva(cfg, momento)
    cond = evaluar_condiciones(
        medico, paciente, inicio, ahora=momento, config=cfg, fecha_minima=fecha_minima,
    )
    if not cond.disponible:
        if cond.motivo == MOTIVO_DIA:
            raise ReservaError(MSG_DIA, 'dia_no_habilitado', 400)
        if cond.motivo == MOTIVO_ANTICIPACION:
            raise error_anticipacion(plazo_dias_habiles(cfg), fecha_minima)
        raise ReservaError(MSG_MEDICO_NO_HABILITADO, 'medico_no_habilitado', 400)
    if cond.precio is None or cond.precio.importe is None:
        raise ReservaError(MSG_MEDICO_NO_HABILITADO, 'medico_no_habilitado', 400)
    try:
        fin = inicio + duracion_de(medico)
    except OverflowError:
        raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 400) from None
    try:
        if bajo_lock:
            validar_reserva(
                medico, inicio, fin, horario.recurso, exigir_horario=True, horario_id=horario.pk,
                excluir_retencion=excluir_retencion,
            )
        else:
            if franja_publicada(medico, inicio, fin, tipo='CONSULTA', horario_id=horario.pk) is None:
                raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)
            if ocupado(medico, inicio, fin, horario.recurso):
                raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)
    except DRFValidationError as exc:
        raise _a_reserva_error(exc) from None
    try:
        validar_tope_consulta_por_especialidad(paciente, medico, excluir_retencion=excluir_retencion)
    except TopeEspecialidadError as exc:
        raise ReservaError(exc.message, 'tope_especialidad', 400) from None
    try:
        validar_separacion_paciente(
            paciente=paciente, inicio=inicio, fin=fin, recurso=horario.recurso,
            estado='RESERVADO', excluir_retencion=excluir_retencion,
        )
    except SeparacionPacienteError as exc:
        raise ReservaError(exc.message, 'separacion', 400) from None
    return fin, cond.precio


def _horario(horario_id):
    from medicos.models import DisponibilidadMedico

    return (
        DisponibilidadMedico.objects.select_related('medico', 'recurso')
        .filter(pk=horario_id, activo=True).first()
    )


def _exigir_flag():
    if not pago_reserva_habilitado():
        raise ReservaError(MSG_NO_DISPONIBLE, 'reserva_no_disponible', 403)


# ------------------------------------------------------------------ cotizar

def cotizar(paciente, *, horario_id: int, inicio: datetime) -> dict:
    _exigir_flag()
    horario = _horario(horario_id)
    if horario is None:
        raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)
    medico, cfg = _medico_habilitado(horario.medico_id)
    momento = ret_mod.ahora()
    fin, precio = _validar_slot(
        paciente=paciente, medico=medico, cfg=cfg, horario=horario, inicio=inicio,
        momento=momento, bajo_lock=False,
    )
    payload = {
        'v': 1, 'p': paciente.pk, 'm': medico.pk, 'h': horario.pk, 'r': horario.recurso_id,
        'i': inicio.isoformat(), 'f': fin.isoformat(), 'imp': str(precio.importe),
        'o': precio.origen, 'na': bool(precio.cobertura_no_atendida),
        'dh': destino_hash(medico.pk, cfg.cbu, cfg.cbu_titular),
        'cv': condiciones.VERSION, 'ch': condiciones.condiciones_hash(),
        'n': secrets.token_hex(8),
    }
    token = signing.dumps(payload, salt=SALT_COTIZACION, compress=True)
    return {
        'cotizacion': token,
        'vence_en': (momento + timedelta(seconds=VIGENCIA_COTIZACION_SEG)).isoformat(),
        'medico_id': medico.pk,
        'horario_id': horario.pk,
        'inicio': inicio.isoformat(),
        'fin': fin.isoformat(),
        'importe': str(precio.importe),
        'moneda': MONEDA,
        'origen_precio': precio.origen,
        'cobertura_no_atendida': precio.cobertura_no_atendida,
        'modalidad': 'PARTICULAR',
        'medio_pago': 'TRANSFERENCIA_CBU',
        'pago_total': True,
        'factura_obra_social': False,
        'aviso_obra_social': _aviso_obra_social(paciente, precio) or condiciones.AVISO_SIN_OBRA_SOCIAL,
        'plazo_comprobante_horas': PLAZO_COMPROBANTE_HORAS,
        'condiciones': condiciones.condiciones_payload(),
    }


# ------------------------------------------------------------------ cerrojos

def _bloquear(paciente_id, medico_id, recurso_id, retencion_id=None):
    """Cerrojos en orden fijo paciente → médico → recurso → retención.

    Cada uno es ``FOR UPDATE OF`` una sola tabla sin JOINs (``Medico.Meta.ordering`` y la
    especialidad nullable de la retención generaban LEFT JOIN, que PostgreSQL rechaza).
    La retención se relee DESPUÉS del cerrojo, con sus relacionados, en otra consulta.
    """
    from medicos.models import Medico
    from pacientes.models import Paciente
    from turnos.models import Recurso

    ret_mod.bloquear_fila(Paciente, paciente_id)
    ret_mod.bloquear_fila(Medico, medico_id)
    ret_mod.bloquear_fila(Recurso, recurso_id)
    if retencion_id is None:
        return None
    if ret_mod.bloquear_fila(RetencionTurnoCBU, retencion_id) is None:
        raise ReservaError(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
    return (
        RetencionTurnoCBU.objects.select_related('medico', 'recurso', 'paciente', 'especialidad')
        .get(pk=retencion_id)
    )


def _accion(ret, tipo, *, actor, estado_anterior='', motivo='', version=None):
    AccionRetencion.objects.create(
        retencion=ret, tipo=tipo, estado_anterior=estado_anterior, estado_nuevo=ret.estado,
        actor=actor, motivo=motivo[:500], comprobante_version=version,
    )


def _auditar(accion: str, *, actor, ret, metadata: dict | None = None) -> None:
    """Auditoría sin PHI ni datos bancarios: solo ids y estados."""
    try:
        from auditoria.audit_service import log_event

        log_event(
            action=f'RESERVA_CBU_{accion}',
            actor=actor,
            entity_type='movil.RetencionTurnoCBU',
            entity_id=ret.pk,
            entity_repr=f'Retención {ret.pk}',
            metadata={'medico_id': ret.medico_id, 'estado': ret.estado, **(metadata or {})},
            module='movil',
        )
    except Exception:
        import logging

        logging.getLogger(__name__).exception('Fallo de auditoría de retención %s', ret.pk)


# ------------------------------------------------------------------ retener

def _cargar_token(token: str) -> dict:
    try:
        data = signing.loads(token, salt=SALT_COTIZACION, max_age=VIGENCIA_COTIZACION_SEG)
    except signing.SignatureExpired:
        raise ReservaError(MSG_COTIZACION_VENCIDA, 'recotizar', 409) from None
    except (signing.BadSignature, ValueError, TypeError):
        raise ReservaError(MSG_COTIZACION_INVALIDA, 'cotizacion_invalida', 400) from None
    if not isinstance(data, dict) or data.get('v') != 1:
        raise ReservaError(MSG_COTIZACION_INVALIDA, 'cotizacion_invalida', 400)
    return data


def _paciente_vinculado(user, paciente_id) -> bool:
    """Relectura (bajo cerrojo del paciente) del vínculo usuario ↔ ficha y del usuario."""
    from django.contrib.auth import get_user_model

    from pacientes.models import Paciente

    actor = get_user_model().objects.filter(pk=getattr(user, 'pk', None)).first()
    if actor is None or not actor.is_active or _rol(actor) != 'paciente':
        return False
    return Paciente.objects.filter(pk=paciente_id, user_id=actor.pk).exists()


def retener(user, paciente, *, cotizacion: str, acepta_condiciones: bool, condiciones_version: str):
    """Crea la retención. Idempotente por cotización (doble tap = misma retención)."""
    data = _cargar_token(cotizacion)
    if data.get('p') != paciente.pk:
        raise ReservaError(MSG_COTIZACION_INVALIDA, 'cotizacion_invalida', 400)
    coti_hash = hashlib.sha256(cotizacion.encode()).hexdigest()
    existente = RetencionTurnoCBU.objects.filter(cotizacion_hash=coti_hash, paciente=paciente).first()
    if existente is not None:
        return existente, False
    if acepta_condiciones is not True:
        raise ReservaError(MSG_ACEPTAR, 'condiciones_no_aceptadas', 400)
    _exigir_flag()
    if (
        condiciones_version != condiciones.VERSION
        or data.get('cv') != condiciones.VERSION
        or data.get('ch') != condiciones.condiciones_hash()
    ):
        raise ReservaError(MSG_RECOTIZAR, 'recotizar', 409)
    inicio = parse_datetime(str(data.get('i') or ''))
    horario = _horario(data.get('h'))
    if horario is None or horario.medico_id != data.get('m') or horario.recurso_id != data.get('r'):
        raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)

    try:
        with transaction.atomic():
            _bloquear(paciente.pk, horario.medico_id, horario.recurso_id)
            existente = RetencionTurnoCBU.objects.filter(cotizacion_hash=coti_hash).first()
            if existente is not None:
                if existente.paciente_id != paciente.pk:
                    raise ReservaError(MSG_COTIZACION_INVALIDA, 'cotizacion_invalida', 400)
                return existente, False
            # Todo lo que pudo cambiar mientras tanto se relee DESPUÉS de los cerrojos.
            if not _paciente_vinculado(user, paciente.pk):
                raise ReservaError(MSG_SIN_ACCESO, 'sin_acceso', 403)
            horario = _horario(data.get('h'))
            if (
                horario is None or horario.medico_id != data.get('m')
                or horario.recurso_id != data.get('r')
            ):
                raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409)
            medico, cfg = _medico_habilitado(horario.medico_id)
            momento = ret_mod.ahora()  # reloj después de los cerrojos
            fin, precio = _validar_slot(
                paciente=paciente, medico=medico, cfg=cfg, horario=horario, inicio=inicio,
                momento=momento, bajo_lock=True,
            )
            dh = destino_hash(medico.pk, cfg.cbu, cfg.cbu_titular)
            if (
                str(precio.importe) != data.get('imp')
                or precio.origen != data.get('o')
                or bool(precio.cobertura_no_atendida) != data.get('na')
                or dh != data.get('dh')
                or fin.isoformat() != data.get('f')
            ):
                raise ReservaError(MSG_RECOTIZAR, 'recotizar', 409)
            ret = RetencionTurnoCBU.objects.create(
                paciente=paciente, medico=medico, especialidad_id=medico.especialidad_id,
                horario=horario, recurso=horario.recurso,
                fecha_hora_inicio=inicio, fecha_hora_fin=fin,
                importe=Decimal(str(precio.importe)), origen_precio=precio.origen,
                cobertura_no_atendida=bool(precio.cobertura_no_atendida),
                cbu=cfg.cbu, cbu_titular=cfg.cbu_titular.strip(), destino_hash=dh,
                politica_version=condiciones.VERSION, condiciones_hash=condiciones.condiciones_hash(),
                condiciones_aceptadas_en=momento, cotizacion_hash=coti_hash,
                creado_en=momento, vence_en=momento + timedelta(hours=PLAZO_COMPROBANTE_HORAS),
            )
            _accion(ret, AccionRetencion.Tipo.CREADA, actor=user)
            _auditar('CREADA', actor=user, ret=ret)
    except IntegrityError:
        existente = RetencionTurnoCBU.objects.filter(cotizacion_hash=coti_hash, paciente=paciente).first()
        if existente is None:
            raise ReservaError(MSG_HORARIO_NO_DISPONIBLE, 'horario_no_disponible', 409) from None
        return existente, False
    return ret, True


# ------------------------------------------------------------------ comprobante (paciente)

def cargar_comprobante(user, paciente, retencion_id: int, imagen):
    """``imagen``: ``ImagenNormalizada`` ya decodificada FUERA de la transacción."""
    base = (
        RetencionTurnoCBU.objects.filter(pk=retencion_id, paciente=paciente)
        .values('paciente_id', 'medico_id', 'recurso_id').first()
    )
    if base is None:
        raise ReservaError('No encontramos esa reserva.', 'no_encontrada', 404)
    with transaction.atomic():
        ret = _bloquear(base['paciente_id'], base['medico_id'], base['recurso_id'], retencion_id)
        momento = ret_mod.ahora()  # después de los cerrojos: sin carrera con el vencimiento
        ultima = ret.comprobantes.order_by('-version').values('version', 'sha256').first()
        if ret.estado == RetencionTurnoCBU.Estado.EN_REVISION:
            if ultima is not None and ultima['sha256'] == imagen.sha256:
                return ret, False  # reintento / doble tap
            raise ReservaError(MSG_EN_REVISION, 'en_revision', 409)
        if ret.estado == RetencionTurnoCBU.Estado.PENDIENTE_COMPROBANTE:
            if momento > ret.vence_en:
                raise ReservaError(MSG_VENCIDA, 'vencida', 409)
        elif ret.estado != RetencionTurnoCBU.Estado.CORRECCION:
            raise ReservaError(MSG_NO_ADMITE, 'no_admite', 409)
        version = (ultima['version'] if ultima else 0) + 1
        ComprobanteRetencion.objects.create(
            retencion=ret, version=version, contenido=imagen.contenido, formato=imagen.formato,
            ancho=imagen.ancho, alto=imagen.alto, tamano=imagen.tamano, sha256=imagen.sha256,
            subido_por=user,
        )
        anterior = ret.estado
        ret.estado = RetencionTurnoCBU.Estado.EN_REVISION
        ret.motivo = ''
        ret.save(update_fields=['estado', 'motivo', 'actualizado_en'])
        _accion(ret, AccionRetencion.Tipo.COMPROBANTE, actor=user, estado_anterior=anterior, version=version)
        _auditar('COMPROBANTE', actor=user, ret=ret, metadata={'version': version})
        from .alertas_pagos import programar_aviso_verificadores

        programar_aviso_verificadores(ret.pk)
    return ret, True


# ------------------------------------------------------------------ verificadores

def _sede_ok(user, recurso) -> bool:
    from usuarios.sedes import normalize_sedes

    sedes = normalize_sedes(getattr(user, 'sedes', None))
    return not sedes or getattr(recurso, 'ubicacion', None) in sedes


def secretaria_puede_verificar(user, retencion, *, medicos_asignados=None) -> bool:
    """Secretaría institucional activa, asignada a ESE médico y de la sede del recurso."""
    if not secretaria_elegible(retencion.medico, user) or not _sede_ok(user, retencion.recurso):
        return False
    if medicos_asignados is not None:
        return retencion.medico_id in medicos_asignados
    return AsignacionSecretariaMedico.objects.filter(
        medico_id=retencion.medico_id, secretaria=user, activo=True,
    ).exists()


def puede_verificar(user, retencion, *, medicos_asignados=None) -> bool:
    if user is None or not getattr(user, 'is_active', False):
        return False
    if _rol(user) == 'medico':
        return bool(retencion.medico.user_id and retencion.medico.user_id == user.pk)
    # Secretaría institucional (nunca laboratorio ni por is_staff/admin).
    return secretaria_puede_verificar(user, retencion, medicos_asignados=medicos_asignados)


def es_verificador(user) -> bool:
    if user is None or not getattr(user, 'is_active', False):
        return False
    if _rol(user) == 'medico':
        return getattr(user, 'medico', None) is not None
    from usuarios.roles import es_secretaria_institucional, es_secretaria_lab

    return es_secretaria_institucional(user) and not es_secretaria_lab(user)


def puede_verificar_transferencias(user) -> bool:
    """TURNOS-M06: capacidad aditiva para ``/me/`` (solo decide si la app muestra el acceso).

    Médico con ficha vinculada, o secretaría institucional activa con al menos una
    asignación activa a un médico de sede compatible. La API de verificación revalida
    titularidad, asignación y sede en CADA petición; esto no otorga permisos.
    """
    if not es_verificador(user):
        return False
    if _rol(user) == 'medico':
        return True
    from medicos.models import DisponibilidadMedico
    from usuarios.sedes import normalize_sedes

    sedes = set(normalize_sedes(getattr(user, 'sedes', None)))
    asignaciones = AsignacionSecretariaMedico.objects.select_related('medico').filter(
        secretaria=user, activo=True,
    )[:MAX_COLA_VERIFICACION]
    for a in asignaciones:
        if not secretaria_elegible(a.medico, user):
            continue
        if not sedes:
            return True
        # Misma regla que ``_sede_ok``: la sede del consultorio debe ser de la secretaría.
        if (
            DisponibilidadMedico.objects.filter(
                medico_id=a.medico_id, activo=True, recurso__ubicacion__in=sedes,
            ).exists()
            or RetencionTurnoCBU.objects.filter(
                medico_id=a.medico_id, estado__in=ESTADOS_COLA_VERIFICACION,
                recurso__ubicacion__in=sedes,
            ).exists()
        ):
            return True
    return False


MAX_SALTOS_REPROGRAMACION = 20


def turno_vigente_id(ret) -> int | None:
    """Turno vigente de una reserva CONFIRMADA siguiendo las reprogramaciones.

    ``ret.turno_id`` es el turno ORIGINAL (recibo); reprogramar crea un turno nuevo
    (``HistorialReprogramacionTurno``). Solo sigue eslabones del MISMO paciente y
    profesional de la reserva, sin ciclos y con tope de saltos; si el último turno
    está cancelado o no pasa los controles, devuelve ``None`` (nunca un id ajeno).
    """
    from turnos.models import HistorialReprogramacionTurno, Turno

    if ret.estado != RetencionTurnoCBU.Estado.CONFIRMADA or not ret.turno_id:
        return None
    actual = ret.turno_id
    vistos = {actual}
    for _ in range(MAX_SALTOS_REPROGRAMACION):
        siguiente = (
            HistorialReprogramacionTurno.objects.filter(
                turno_anterior_id=actual,
                turno_nuevo__paciente_id=ret.paciente_id,
                turno_nuevo__medico_id=ret.medico_id,
            )
            .order_by('-id')
            .values_list('turno_nuevo_id', flat=True)
            .first()
        )
        if siguiente is None or siguiente in vistos:
            break
        vistos.add(siguiente)
        actual = siguiente
    return (
        Turno.objects.filter(pk=actual, paciente_id=ret.paciente_id, medico_id=ret.medico_id)
        .exclude(estado=Turno.Estado.CANCELADO)
        .values_list('pk', flat=True)
        .first()
    )


def retenciones_verificables(user, *, estado: str | None = None) -> list:
    """Cola operativa: SOLO ``EN_REVISION`` y ``CORRECCION``, acotada.

    Nunca el histórico (confirmadas/descartadas/vencidas): no se expone recaudación
    reconstruible a quien no tiene permiso de ver totales.
    """
    if estado and estado not in ESTADOS_COLA_VERIFICACION:
        return []
    if not es_verificador(user):
        return []
    qs = (
        RetencionTurnoCBU.objects.filter(estado__in=[estado] if estado else ESTADOS_COLA_VERIFICACION)
        .select_related('medico', 'recurso', 'paciente', 'especialidad')
        .annotate(n_comprobantes=Count('comprobantes'), ultima_version=Max('comprobantes__version'))
        .order_by('fecha_hora_inicio', 'id')
    )
    if _rol(user) == 'medico':
        return list(qs.filter(medico__user=user)[:MAX_COLA_VERIFICACION])
    asignados = set(
        AsignacionSecretariaMedico.objects.filter(secretaria=user, activo=True)
        .values_list('medico_id', flat=True)
    )
    salida = []
    for r in qs.filter(medico_id__in=asignados).iterator(chunk_size=MAX_COLA_VERIFICACION):
        if puede_verificar(user, r, medicos_asignados=asignados):
            salida.append(r)
            if len(salida) >= MAX_COLA_VERIFICACION:
                break
    return salida


def puede_descargar_comprobante(user, retencion) -> bool:
    """El médico dueño descarga cualquier versión; la secretaría solo en la cola operativa."""
    if not puede_verificar(user, retencion):
        return False
    return _rol(user) == 'medico' or retencion.estado in ESTADOS_COLA_VERIFICACION


def _actor_fresco(user):
    """Relee el usuario (activo, rol, sedes) para revalidar bajo cerrojo."""
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(pk=getattr(user, 'pk', None)).first()


def _con_retencion_verificable(user, retencion_id: int, operar):
    preview = (
        RetencionTurnoCBU.objects.select_related('medico', 'recurso')
        .filter(pk=retencion_id).first()
    )
    if preview is None or not puede_verificar(user, preview):
        raise ReservaError(MSG_NO_ENCONTRADA, 'no_encontrada', 404)
    with transaction.atomic():
        ret = _bloquear(preview.paciente_id, preview.medico_id, preview.recurso_id, retencion_id)
        # Revalidado bajo cerrojo con datos RELEÍDOS: usuario (baja, rol, sedes), vínculo
        # médico ↔ usuario, asignación activa y sede del recurso.
        actor = _actor_fresco(user)
        if actor is None or not puede_verificar(actor, ret):
            raise ReservaError(MSG_SIN_ACCESO, 'sin_acceso', 403)
        return operar(ret)


def _exigir_version_revisada(ret, version_comprobante: int) -> None:
    """TURNOS-M06b: la decisión vale SOLO para el comprobante que se revisó.

    Se llama BAJO el cerrojo de la retención (el mismo que toma ``cargar_comprobante``)
    y antes de cualquier efecto. Sin comprobantes no compara: decide el control de
    estado (409 ``estado_invalido``). La vista traduce "versión omitida" a 1, nunca a
    "la última", así que una omisión con v2+ cargada se rechaza acá.
    """
    ultima = ret.comprobantes.aggregate(m=Max('version'))['m']
    if ultima is not None and ultima != version_comprobante:
        raise ReservaError(MSG_VERSION_OBSOLETA, 'version_obsoleta', 409)


def _motivo_limpio(motivo) -> str:
    texto = ' '.join(str(motivo or '').split())
    if not 5 <= len(texto) <= 500:
        raise ReservaError(MSG_MOTIVO, 'motivo_requerido', 400)
    return texto


def solicitar_correccion(user, retencion_id: int, motivo, version_comprobante: int = 1) -> RetencionTurnoCBU:
    texto = _motivo_limpio(motivo)

    def operar(ret):
        _exigir_version_revisada(ret, version_comprobante)
        if ret.estado == RetencionTurnoCBU.Estado.CORRECCION and ret.motivo == texto:
            return ret  # reintento idempotente
        if ret.estado != RetencionTurnoCBU.Estado.EN_REVISION:
            raise ReservaError('Solo se pide corrección de un comprobante en revisión.', 'estado_invalido', 409)
        anterior = ret.estado
        ret.estado, ret.motivo = RetencionTurnoCBU.Estado.CORRECCION, texto
        ret.save(update_fields=['estado', 'motivo', 'actualizado_en'])
        _accion(
            ret, AccionRetencion.Tipo.CORRECCION, actor=user, estado_anterior=anterior, motivo=texto,
            version=version_comprobante,
        )
        _auditar('CORRECCION', actor=user, ret=ret, metadata={'version': version_comprobante})
        from .alertas_pagos import AVISO_CORRECCION, programar_aviso_paciente

        programar_aviso_paciente(ret.pk, AVISO_CORRECCION)
        return ret

    return _con_retencion_verificable(user, retencion_id, operar)


def descartar(user, retencion_id: int, motivo, version_comprobante: int = 1) -> RetencionTurnoCBU:
    """Único camino que libera el horario de una retención con comprobante o en corrección.

    Nunca descarta una ``PENDIENTE_COMPROBANTE`` (vigente: el paciente aún puede estar
    transfiriendo; vencida: ya no bloquea y no hay nada que resolver) ni una sin
    comprobante. Reintento con la misma decisión: idempotente.
    """
    texto = _motivo_limpio(motivo)

    def operar(ret):
        _exigir_version_revisada(ret, version_comprobante)
        if ret.estado == RetencionTurnoCBU.Estado.DESCARTADA:
            return ret
        if ret.estado == RetencionTurnoCBU.Estado.CONFIRMADA:
            raise ReservaError('La reserva ya está confirmada.', 'estado_invalido', 409)
        if ret.estado not in ESTADOS_COLA_VERIFICACION or not ret.comprobantes.exists():
            raise ReservaError(MSG_DESCARTE_ESTADO, 'estado_invalido', 409)
        anterior = ret.estado
        ret.estado, ret.motivo = RetencionTurnoCBU.Estado.DESCARTADA, texto
        ret.verificado_por, ret.verificado_en = user, ret_mod.ahora()
        ret.save(update_fields=['estado', 'motivo', 'verificado_por', 'verificado_en', 'actualizado_en'])
        _accion(
            ret, AccionRetencion.Tipo.DESCARTE, actor=user, estado_anterior=anterior, motivo=texto,
            version=version_comprobante,
        )
        _auditar('DESCARTADA', actor=user, ret=ret, metadata={'version': version_comprobante})
        from .alertas_pagos import AVISO_DESCARTADA, programar_aviso_paciente

        programar_aviso_paciente(ret.pk, AVISO_DESCARTADA)
        return ret

    return _con_retencion_verificable(user, retencion_id, operar)


def normalizar_referencia(referencia) -> str:
    """Forma de presentación/conciliación: mayúsculas, sin espacios, conserva guiones.

    Rechaza (400, sin eco del valor) caracteres no ASCII alfanuméricos/guion, largo
    fuera de 4–40 y referencias de solo separadores (clave canónica de menos de 4).
    """
    texto = ''.join(str(referencia or '').split()).upper()
    if not 4 <= len(texto) <= 40 or not all(c.isascii() and (c.isalnum() or c == '-') for c in texto):
        raise ReservaError(MSG_REFERENCIA, 'referencia_invalida', 400)
    if len(clave_referencia(texto)) < 4:
        raise ReservaError(MSG_REFERENCIA, 'referencia_invalida', 400)
    return texto


def clave_referencia(referencia) -> str:
    """Clave canónica de unicidad: solo [A-Z0-9] ASCII ("COMP-777" ≡ "comp 777")."""
    return ''.join(c for c in str(referencia or '').upper() if c.isascii() and c.isalnum())


@dataclass(frozen=True)
class ResultadoConfirmacion:
    retencion: RetencionTurnoCBU
    conflicto: bool = False
    aplicada: bool = True
    mensaje: str = ''
    code: str = ''


def referencia_usada(cbu: str, referencia: str, *, excluir_pk=None) -> bool:
    """Misma cuenta (CBU congelado) + misma clave canónica, de cualquier médico/titular."""
    clave = clave_referencia(referencia)
    if not clave:
        return False
    qs = RetencionTurnoCBU.objects.filter(cbu=cbu, referencia_clave=clave)
    if excluir_pk is not None:
        qs = qs.exclude(pk=excluir_pk)
    return qs.exists()


def _motivo_conflicto(ret, momento):
    """Revalidación bajo cerrojo. Devuelve ``(code, mensaje)`` o ``None`` si se puede confirmar.

    Excluye SOLO la propia retención: hora no pasada, agenda (turnos y otras
    retenciones del médico/recurso), tope por especialidad (cualquier canal) y
    separación del paciente.
    """
    from medicos.agenda import validar_reserva
    from turnos.paciente_reserva import TopeEspecialidadError, validar_tope_consulta_por_especialidad
    from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

    if ret.fecha_hora_inicio <= momento:
        return 'horario_pasado', MSG_CONFLICTO_PASADO
    try:
        validar_reserva(
            ret.medico, ret.fecha_hora_inicio, ret.fecha_hora_fin, ret.recurso,
            exigir_horario=True, excluir_retencion=ret.pk,
        )
    except DRFValidationError:
        return 'conflicto_agenda', MSG_CONFLICTO
    try:
        validar_tope_consulta_por_especialidad(ret.paciente, ret.medico, excluir_retencion=ret.pk)
    except TopeEspecialidadError:
        return 'conflicto_especialidad', MSG_CONFLICTO_ESPECIALIDAD
    try:
        validar_separacion_paciente(
            paciente=ret.paciente, inicio=ret.fecha_hora_inicio, fin=ret.fecha_hora_fin,
            recurso=ret.recurso, estado='CONFIRMADO', excluir_retencion=ret.pk,
        )
    except SeparacionPacienteError:
        return 'conflicto_agenda', MSG_CONFLICTO
    return None


def confirmar(user, retencion_id: int, referencia, version_comprobante: int = 1) -> ResultadoConfirmacion:
    """Turno CONFIRMADO + PagoReservaTurno PAGADO en un único atomic, o conflicto sin perder nada."""
    ref = normalizar_referencia(referencia)
    clave = clave_referencia(ref)

    def operar(ret):
        from turnos.models import Turno

        # Antes de todo (incluida la repetición idempotente): nunca un turno ni un
        # pago por un comprobante distinto del que se revisó.
        _exigir_version_revisada(ret, version_comprobante)
        if ret.estado == RetencionTurnoCBU.Estado.CONFIRMADA:
            # Reintento con la misma clave (cualquier representación): idempotente.
            if ret.referencia_clave == clave:
                return ResultadoConfirmacion(ret, aplicada=False)  # repetición idempotente
            raise ReservaError('La reserva ya está confirmada.', 'estado_invalido', 409)
        if ret.estado != RetencionTurnoCBU.Estado.EN_REVISION or not ret.comprobantes.exists():
            raise ReservaError(
                'Solo se confirma una reserva con comprobante en revisión.', 'estado_invalido', 409,
            )
        if referencia_usada(ret.cbu, ref, excluir_pk=ret.pk):
            raise ReservaError(MSG_REFERENCIA_USADA, 'referencia_usada', 409)
        momento = ret_mod.ahora()  # después de los cerrojos
        conflicto = _motivo_conflicto(ret, momento)
        if conflicto is not None:
            code, mensaje = conflicto
            # EN_REVISION se conserva (sin turno ni pago): nada se pierde.
            _accion(
                ret, AccionRetencion.Tipo.CONFLICTO, actor=user, estado_anterior=ret.estado,
                version=version_comprobante,
            )
            _auditar('CONFLICTO', actor=user, ret=ret, metadata={'motivo': code, 'version': version_comprobante})
            return ResultadoConfirmacion(ret, conflicto=True, aplicada=False, mensaje=mensaje, code=code)
        try:
            with transaction.atomic():
                turno = Turno.objects.create(
                    paciente=ret.paciente, medico=ret.medico, recurso=ret.recurso,
                    fecha_hora_inicio=ret.fecha_hora_inicio, fecha_hora_fin=ret.fecha_hora_fin,
                    estado=Turno.Estado.CONFIRMADO,
                    motivo_reserva='Reserva desde la app (transferencia)',
                    origen=Turno.Origen.SISTEMA,
                    modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR,
                )
                pago = PagoReservaTurno.objects.create(
                    paciente=ret.paciente, turno=turno, tipo=PagoReservaTurno.Tipo.CONSULTA,
                    estado=PagoReservaTurno.Estado.PAGADO, medio=PagoReservaTurno.Medio.TRANSFERENCIA,
                    monto=ret.importe, referencia=ref,
                )
                anterior = ret.estado
                ret.estado = RetencionTurnoCBU.Estado.CONFIRMADA
                ret.turno, ret.pago, ret.referencia_transferencia = turno, pago, ref
                ret.referencia_clave = clave
                ret.verificado_por, ret.verificado_en, ret.motivo = user, momento, ''
                ret.save(update_fields=[
                    'estado', 'turno', 'pago', 'referencia_transferencia', 'referencia_clave',
                    'verificado_por',
                    'verificado_en', 'motivo', 'actualizado_en',
                ])
        except IntegrityError:
            raise ReservaError(MSG_REFERENCIA_USADA, 'referencia_usada', 409) from None
        # TURNOS-M09a1: asiento de la transferencia verificada en la MISMA transacción
        # exterior (cerrojos paciente → médico → recurso → retención ya tomados). Si el
        # libro falla, se revierte todo: turno, pago y confirmación.
        from . import caja

        try:
            movimiento = caja.registrar_cobro_transferencia(ret, actor=user, en_confirmacion=True)
        except caja.LibroCajaError:
            raise ReservaError(MSG_REGISTRO_CAJA, 'registro_caja', 409) from None
        _accion(
            ret, AccionRetencion.Tipo.CONFIRMACION, actor=user, estado_anterior=anterior,
            version=version_comprobante,
        )
        _auditar('CONFIRMADA', actor=user, ret=ret, metadata={
            'turno_id': turno.pk, 'pago_id': pago.pk, 'version': version_comprobante,
            'movimiento_caja_id': movimiento.pk,
        })
        from .alertas_pagos import AVISO_CONFIRMADA, programar_aviso_paciente

        programar_aviso_paciente(ret.pk, AVISO_CONFIRMADA)
        return ResultadoConfirmacion(ret)

    return _con_retencion_verificable(user, retencion_id, operar)


def registrar_descarga(user, ret, version: int) -> None:
    _accion(ret, AccionRetencion.Tipo.DESCARGA, actor=user, estado_anterior=ret.estado, version=version)
    _auditar('DESCARGA', actor=user, ret=ret, metadata={'version': version})


# ------------------------------------------------------------------ serialización

def serializar_para_paciente(ret, momento=None) -> dict:
    momento = momento or ret_mod.ahora()
    estado = ret_mod.estado_efectivo(ret, momento)
    pendiente_vigente = estado == RetencionTurnoCBU.Estado.PENDIENTE_COMPROBANTE
    medico = ret.medico
    return {
        'id': ret.pk,
        'estado': estado,
        'medico': {
            'id': medico.pk,
            'nombre': f'{medico.nombre or ""} {medico.apellido or ""}'.strip(),
            'especialidad': getattr(ret.especialidad, 'nombre', '') if ret.especialidad_id else '',
        },
        'fecha_hora_inicio': ret.fecha_hora_inicio.isoformat(),
        'fecha_hora_fin': ret.fecha_hora_fin.isoformat(),
        'importe': str(ret.importe),
        'moneda': MONEDA,
        'vence_en': ret.vence_en.isoformat() if pendiente_vigente else None,
        'fecha_servidor': momento.isoformat(),
        'motivo': ret.motivo if ret.estado in (
            RetencionTurnoCBU.Estado.CORRECCION, RetencionTurnoCBU.Estado.DESCARTADA,
        ) else '',
        # Recibo: turno ORIGINAL de la confirmación (no cambia al reprogramar).
        'turno_id': ret.turno_id if ret.estado == RetencionTurnoCBU.Estado.CONFIRMADA else None,
        # TURNOS-M06 (aditivo): turno vigente tras reprogramaciones (mismo paciente y
        # profesional); ``None`` si se canceló o no corresponde.
        'turno_vigente_id': turno_vigente_id(ret),
        'puede_cargar_comprobante': estado in (
            RetencionTurnoCBU.Estado.PENDIENTE_COMPROBANTE, RetencionTurnoCBU.Estado.CORRECCION,
        ),
        'comprobantes_cargados': getattr(ret, 'n_comprobantes', None),
        'condiciones_version': ret.politica_version,
        # Instrucciones de transferencia SOLO mientras la retención está vigente y sin
        # comprobante: nunca en vencidas ni en corrección (no hay segunda transferencia).
        'transferencia': {
            'cbu': ret.cbu,
            'titular': ret.cbu_titular,
            'importe': str(ret.importe),
            'moneda': MONEDA,
        } if pendiente_vigente else None,
    }


def serializar_para_verificador(ret, momento=None) -> dict:
    momento = momento or ret_mod.ahora()
    paciente = ret.paciente
    return {
        'id': ret.pk,
        'estado': ret_mod.estado_efectivo(ret, momento),
        'medico_id': ret.medico_id,
        # TURNOS-M06: con varios médicos asignados, saber de quién es la reserva.
        'medico_nombre': f'{ret.medico.nombre or ""} {ret.medico.apellido or ""}'.strip(),
        'paciente': f'{paciente.apellido or ""}, {paciente.nombre or ""}'.strip(', '),
        'fecha_hora_inicio': ret.fecha_hora_inicio.isoformat(),
        'importe': str(ret.importe),
        'moneda': MONEDA,
        'sede': getattr(ret.recurso, 'ubicacion', ''),
        'comprobantes': getattr(ret, 'n_comprobantes', 0) or 0,
        'ultima_version': getattr(ret, 'ultima_version', None),
        'motivo': ret.motivo,
        'turno_id': ret.turno_id,
        'creado_en': ret.creado_en.isoformat(),
        'actualizado_en': ret.actualizado_en.isoformat() if ret.actualizado_en else None,
        'fecha_servidor': momento.isoformat(),
    }
