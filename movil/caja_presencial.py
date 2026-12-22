"""TURNOS-M09a2a: caja PRESENCIAL de ventanilla (servicio interno, sin API ni pantallas).

Apagado por defecto (``CAJA_PRESENCIAL_ENABLED``). Solo registra cobros YA percibidos
en efectivo; nunca usa ni genera ``PagoReservaTurno`` y no marca nada como pago online.

Prestación (resuelta SIEMPRE por el turno actual, nunca por ids, sede, importes o
marcas del cliente):
- CONSULTA: turno de recurso ``CONSULTORIO`` sin vínculo con estudios. Cuenta única
  por cadena de reprogramación (``HistorialReprogramacionTurno``) hasta su raíz; ramas,
  ciclos o cadenas fuera de rango se rechazan (nunca se truncan).
- ESTUDIO: sesión real (``SesionActividad``) del turno, estudio tipificado no anulado,
  sala habilitada (``TipoEstudioSala``) y prestador habilitado (``MedicoTipoEstudio``).
  Cuenta única por sesión; el historial de turnos de la sesión debe ser UNA cadena
  conexa, lineal y sin ciclos que termine en el turno actual. Extracción, guardia, recurso faltante, monosesión sin
  sesión materializada o cualquier otro caso se rechaza.
- Turno cobrable: ventanilla (``origen=PRESENCIAL``), con paciente, RESERVADO /
  CONFIRMADO / REALIZADO, sin propuesta pendiente, no sustituido y sin pago ni
  retención de la app en toda su cadena. Modalidad PARTICULAR u OBRA_SOCIAL explícita.

Autorización (servidor, también al leer o reintentar): el médico real del turno con
cuenta activa y rol médico, o una secretaría institucional activa asignada (M04) a
ese médico. Nunca staff, laboratorio, solicitante del estudio ni acceso a la agenda.
Sede del recurso del turno validada contra ``Medico.sedes``, el usuario médico y el
operador (lista vacía = sin restricción; sedes desconocidas o corruptas = rechazo).
Usuario, rol y asignación se releen DESPUÉS del cerrojo del médico (el mismo que toma
``views_configuracion`` al revocar).

Integridad: saldo y cobros se derivan de los asientos reales del libro; antes de
informar u operar se valida cuenta ↔ vínculo ↔ asiento (``_verificar_integridad``) y
cualquier inconsistencia rechaza con ``inconsistencia`` (incluidos conceptos fuera de
orden: TOTAL único, SENA con saldo positivo, SALDO tras seña y agotando la deuda). El
vínculo es inmutable y la condición de la cuenta (valor fijado, garantía acordada,
titular, sede, médico, modalidad, raíz/sesión) queda congelada (ORM y triggers
PostgreSQL de la 0012). La garantía nunca suma al ingreso; los ajustes del libro no
crean deuda nueva.

Cerrojos: estudio → sesión → turno → paciente → médico → recurso → cuenta (el libro
reafirma el del médico). Todo bajo ``transaction.atomic``: si el asiento falla, no
queda nada. Auditoría y errores sin datos personales, importes ni referencias.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q

from . import caja
from . import retenciones as ret_mod
from .models import (
    AsignacionSecretariaMedico,
    CobroPrestacionCaja,
    CondicionGarantiaCaja,
    CuentaPrestacionCaja,
    MovimientoCaja,
    PagoReservaTurno,
    RetencionTurnoCBU,
)

logger = logging.getLogger(__name__)

LIMITE_CADENA = 500  # límite técnico: superarlo rechaza (nunca trunca la historia)
_CLAVE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9-]{7,39}$')
ESTADOS_COBRABLES = ('RESERVADO', 'CONFIRMADO', 'REALIZADO')
CERO = Decimal('0.00')

MSG = {
    'caja_apagada': 'La caja presencial no está habilitada.',
    'sin_permiso': 'No tenés permiso para operar la caja de este profesional.',
    'turno_no_cobrable': 'Este turno no admite cobros en caja.',
    'prestacion_ambigua': 'No se pudo identificar la prestación del turno. Revisá la agenda.',
    'cambio_material': 'La prestación cambió de profesional, sede, paciente o cobertura. Revisá el turno.',
    'sede_invalida': 'La sede del turno o del usuario no es válida.',
    'importe_invalido': 'El importe no es válido.',
    'valor_ya_fijado': 'El valor de la prestación ya fue fijado.',
    'sin_valor': 'Primero fijá el valor de la prestación.',
    'supera_saldo': 'El importe supera el saldo pendiente.',
    'no_particular': 'Esta operación es solo para prestaciones particulares.',
    'garantia_no_aplica': 'Esta prestación no tiene garantía habilitada.',
    'garantia_ya_cobrada': 'La garantía de esta prestación ya fue cobrada.',
    'clave_invalida': 'La referencia de la operación no es válida.',
    'clave_reutilizada': 'La referencia ya se usó para otra operación.',
    'datos_invalidos': 'Los datos de la garantía no son válidos.',
    'version_desactualizada': 'La configuración cambió. Recargá antes de guardar.',
    'inconsistencia': 'La cuenta de caja de esta prestación necesita revisión antes de operar.',
    'sin_garantia': 'Este turno no tiene una garantía pendiente.',
    'sin_asistencia': 'La garantía se devuelve cuando el paciente asiste o si el turno se cancela.',
    'ausencia_no_comprobable': (
        'El turno tiene una garantía cobrada: la ausencia se registra después del horario y '
        'solo si no figura que el paciente haya llegado.'
    ),
    'no_registrado': 'No se pudo registrar la operación de caja.',
}


class CajaPresencialError(Exception):
    """Rechazo con mensaje apto para el usuario (sin detalles técnicos)."""

    def __init__(self, code: str = 'no_registrado'):
        self.code = code if code in MSG else 'no_registrado'
        self.message = MSG[self.code]
        super().__init__(self.message)


def habilitada() -> bool:
    return bool(getattr(settings, 'CAJA_PRESENCIAL_ENABLED', False))


def _rechazo(code: str):
    raise CajaPresencialError(code)


# ------------------------------------------------------------------ utilidades

def _id_entero(valor) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        _rechazo('prestacion_ambigua')
    return valor


def _importe(valor) -> Decimal:
    try:
        return caja.importe_valido(valor)
    except caja.LibroCajaError:
        raise CajaPresencialError('importe_invalido') from None


def _clave(valor) -> str:
    # Cadena completa (``fullmatch``): ``$`` aceptaría un salto de línea final. Nunca se
    # normaliza (espacios o caracteres de control, aun al final, se rechazan).
    if not isinstance(valor, str) or not _CLAVE_RE.fullmatch(valor) or caja.clave_reservada(valor):
        _rechazo('clave_invalida')
    return valor


def _sedes_estrictas(raw) -> frozenset:
    """Lista vacía/nula = sin restricción; cualquier valor desconocido o corrupto = rechazo."""
    from usuarios.sedes import SEDES

    if raw is None:
        return frozenset()
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        _rechazo('sede_invalida')
    salida = set()
    for item in raw:
        if not isinstance(item, str) or item.strip().upper() not in SEDES:
            _rechazo('sede_invalida')
        salida.add(item.strip().upper())
    return frozenset(salida)


def _bloquear(modelo, pk) -> None:
    if pk is None or ret_mod.bloquear_fila(modelo, pk) is None:
        _rechazo('prestacion_ambigua')


# ------------------------------------------------------------------ resolución

@dataclass
class _Contexto:
    tipo: str
    turno_id: int
    paciente_id: int
    medico_id: int
    recurso_id: int
    sede: str
    modalidad: str
    raiz_id: int | None
    sesion_id: int | None
    actor_id: int
    turnos: frozenset = frozenset()  # turnos de la cadena/sesión validada
    cuenta: CuentaPrestacionCaja | None = None
    cobrado: Decimal = CERO  # ingreso derivado de los asientos reales (sin la garantía)
    cobros: tuple = ()  # (vínculo, asiento) ya verificados


def _cadena_consulta(turno_id: int) -> tuple[int, list[int]]:
    """Raíz e ids de la cadena de reprogramación de consulta. Rama/ciclo/exceso → rechazo."""
    from turnos.models import HistorialReprogramacionTurno as H

    ids, visto, actual = [turno_id], {turno_id}, turno_id
    while True:
        anteriores = list(H.objects.filter(turno_nuevo_id=actual).values_list('turno_anterior_id', flat=True)[:2])
        if not anteriores:
            return actual, ids
        if len(anteriores) > 1:
            _rechazo('prestacion_ambigua')  # dos orígenes para un mismo turno
        ant = anteriores[0]
        if ant in visto or H.objects.filter(turno_anterior_id=ant).count() != 1:
            _rechazo('prestacion_ambigua')  # ciclo o rama hacia adelante
        visto.add(ant)
        ids.append(ant)
        if len(ids) > LIMITE_CADENA:
            _rechazo('prestacion_ambigua')
        actual = ant


def _historial_sesion(sesion_id: int, turno_id: int) -> set[int]:
    """Turnos de la sesión: UNA sola cadena conexa y lineal que termina en el turno actual.

    Se recorre hacia atrás desde el turno actual; todas las filas del historial de la
    sesión deben quedar en ese recorrido (un ciclo o una secuencia desconectada, aunque
    exista además una cadena válida, se rechaza). Historial vacío o alta inicial con
    ``turno_anterior`` nulo (solo como primer eslabón) son válidos.
    """
    from estudios.models import HistorialTurnoSesionActividad as HS

    filas = list(HS.objects.filter(sesion_id=sesion_id).values_list('turno_anterior_id', 'turno_nuevo_id'))
    if len(filas) > LIMITE_CADENA:
        _rechazo('prestacion_ambigua')
    if not filas:
        return {turno_id}
    nuevos = [n for _, n in filas]
    anteriores = [a for a, _ in filas if a is not None]
    if (
        None in nuevos or len(set(nuevos)) != len(nuevos)
        or len(set(anteriores)) != len(anteriores) or turno_id in anteriores
    ):
        _rechazo('prestacion_ambigua')
    previo_de = {n: a for a, n in filas}
    visto, actual, recorridas = {turno_id}, turno_id, 0
    while actual in previo_de:
        anterior = previo_de[actual]
        recorridas += 1
        if anterior is None:
            break  # alta inicial: primer eslabón
        if anterior in visto:
            _rechazo('prestacion_ambigua')  # ciclo
        visto.add(anterior)
        actual = anterior
    if recorridas != len(filas):
        _rechazo('prestacion_ambigua')  # filas fuera de la cadena (ciclo o secuencia ajena)
    return visto


def _vinculos_ajenos(ids, *, sesion_id=None, estudio_id=None) -> bool:
    """Algún turno de la cadena pertenece a otra sesión/estudio o a otro circuito."""
    from estudios.models import EstudioComplementario, HistorialTurnoSesionActividad as HS, SesionActividad
    from turnos.models import HistorialReprogramacionTurno as H

    ids = list(ids)
    if sesion_id is None:
        return (
            SesionActividad.objects.filter(turno_id__in=ids).exists()
            or EstudioComplementario.objects.filter(turno_id__in=ids).exists()
            or HS.objects.filter(Q(turno_nuevo_id__in=ids) | Q(turno_anterior_id__in=ids)).exists()
        )
    return (
        SesionActividad.objects.filter(turno_id__in=ids).exclude(pk=sesion_id).exists()
        or EstudioComplementario.objects.filter(turno_id__in=ids).exclude(pk=estudio_id).exists()
        or HS.objects.filter(Q(turno_nuevo_id__in=ids) | Q(turno_anterior_id__in=ids))
        .exclude(sesion_id=sesion_id).exists()
        or H.objects.filter(Q(turno_nuevo_id__in=ids) | Q(turno_anterior_id__in=ids)).exists()
    )


def _autorizar(actor_id: int, medico_id: int, sede: str) -> None:
    """Relee médico, usuario médico, operador y asignación (ya con el médico bloqueado)."""
    from django.contrib.auth import get_user_model

    from medicos.models import Medico

    from .configuracion_consulta import secretaria_elegible

    User = get_user_model()
    fila = Medico.objects.filter(pk=medico_id).values('user_id', 'sedes').first()
    if fila is None or fila['user_id'] is None:
        _rechazo('sin_permiso')
    if sede not in (_sedes_estrictas(fila['sedes']) or {sede}):
        _rechazo('sin_permiso')
    medico_user = User.objects.filter(pk=fila['user_id']).first()
    if (
        medico_user is None or not medico_user.is_active
        or str(getattr(medico_user, 'rol', '') or '').lower() != 'medico'
        or sede not in (_sedes_estrictas(getattr(medico_user, 'sedes', None)) or {sede})
    ):
        _rechazo('sin_permiso')  # cuenta del prestador desvinculada, inactiva o sin rol
    if actor_id == medico_user.pk:
        return
    operador = User.objects.filter(pk=actor_id).first()
    if operador is None or not operador.is_active:
        _rechazo('sin_permiso')
    medico = Medico(pk=medico_id, sedes=fila['sedes'] or [])
    if (
        not secretaria_elegible(medico, operador)
        or not AsignacionSecretariaMedico.objects.filter(
            medico_id=medico_id, secretaria_id=operador.pk, activo=True,
        ).exists()
        or sede not in (_sedes_estrictas(getattr(operador, 'sedes', None)) or {sede})
    ):
        _rechazo('sin_permiso')


def _resolver(actor, turno_id, *, crear_cuenta: bool) -> _Contexto:
    """Resuelve y bloquea la prestación del turno actual; autoriza; bloquea la cuenta."""
    from estudios.models import (
        EstudioComplementario,
        MedicoTipoEstudio,
        SesionActividad,
        TipoEstudioSala,
    )
    from medicos.models import Medico
    from pacientes.models import Paciente
    from turnos.models import HistorialReprogramacionTurno as H, Recurso, Turno

    if not habilitada():
        _rechazo('caja_apagada')
    actor_id = getattr(actor, 'pk', None)
    if actor_id is None or not getattr(actor, 'is_authenticated', False):
        _rechazo('sin_permiso')
    turno_id = _id_entero(turno_id)

    # 1) Estudio → sesión (si el turno es de una sesión), luego el turno.
    previa = SesionActividad.objects.filter(turno_id=turno_id).values('pk', 'estudio_id').first()
    sesion = estudio = None
    if previa is not None:
        _bloquear(EstudioComplementario, previa['estudio_id'])
        _bloquear(SesionActividad, previa['pk'])
        sesion = SesionActividad.objects.filter(pk=previa['pk']).values(
            'pk', 'estudio_id', 'turno_id', 'estado_sesion',
        ).first()
        if sesion is None or sesion['turno_id'] != turno_id or sesion['estudio_id'] != previa['estudio_id']:
            _rechazo('prestacion_ambigua')
        estudio = EstudioComplementario.objects.filter(pk=sesion['estudio_id']).values(
            'pk', 'paciente_id', 'estado', 'tipo_actividad', 'tipo_estudio_id',
        ).first()
    _bloquear(Turno, turno_id)
    if sesion is None and (
        SesionActividad.objects.filter(turno_id=turno_id).exists()
        or EstudioComplementario.objects.filter(turno_id=turno_id).exists()
    ):
        _rechazo('prestacion_ambigua')  # estudio sin sesión materializada o vínculo nuevo
    turno = Turno.objects.filter(pk=turno_id).values(
        'estado', 'paciente_id', 'medico_id', 'recurso_id', 'origen', 'modalidad_cobertura',
        'requiere_aceptacion_paciente',
    ).first()
    if turno is None:
        _rechazo('prestacion_ambigua')
    if (
        turno['paciente_id'] is None or turno['estado'] not in ESTADOS_COBRABLES
        or turno['requiere_aceptacion_paciente'] or turno['origen'] != Turno.Origen.PRESENCIAL
    ):
        _rechazo('turno_no_cobrable')  # libre, cancelado, propuesta pendiente o no ventanilla
    if turno['modalidad_cobertura'] not in CuentaPrestacionCaja.Modalidad.values:
        _rechazo('prestacion_ambigua')
    if turno['medico_id'] is None or turno['recurso_id'] is None:
        _rechazo('prestacion_ambigua')

    # 2) Paciente → médico → recurso.
    _bloquear(Paciente, turno['paciente_id'])
    if ret_mod.bloquear_fila(Medico, turno['medico_id']) is None:
        _rechazo('sin_permiso')
    _bloquear(Recurso, turno['recurso_id'])
    recurso = Recurso.objects.filter(pk=turno['recurso_id']).values('tipo_recurso', 'ubicacion').first()
    if recurso is None:
        _rechazo('prestacion_ambigua')
    sede = recurso['ubicacion']
    if not _sedes_estrictas([sede]):
        _rechazo('sede_invalida')

    # 3) Sustitución y tipo de prestación.
    from estudios.models import HistorialTurnoSesionActividad as HS

    if H.objects.filter(turno_anterior_id=turno_id).exists() or HS.objects.filter(
        turno_anterior_id=turno_id,
    ).exists():
        _rechazo('turno_no_cobrable')  # turno sustituido por otro
    if sesion is None:
        if recurso['tipo_recurso'] != Recurso.TipoRecurso.CONSULTORIO:
            _rechazo('prestacion_ambigua')  # extracción, guardia, sala u otro
        raiz_id, ids = _cadena_consulta(turno_id)
        if _vinculos_ajenos(ids):
            _rechazo('prestacion_ambigua')
        tipo = CuentaPrestacionCaja.TipoPrestacion.CONSULTA
    else:
        if (
            estudio is None
            or estudio['paciente_id'] != turno['paciente_id']
            or estudio['estado'] == EstudioComplementario.Estado.ANULADO
            or estudio['tipo_actividad'] != EstudioComplementario.TipoActividad.ESTUDIO
            or estudio['tipo_estudio_id'] is None
            or sesion['estado_sesion'] not in (
                SesionActividad.EstadoSesion.PROGRAMADA, SesionActividad.EstadoSesion.REALIZADA,
            )
            or recurso['tipo_recurso'] not in (
                Recurso.TipoRecurso.SALA_PROCEDIMIENTO, Recurso.TipoRecurso.SALA_HEMODINAMIA,
            )
            or not TipoEstudioSala.objects.filter(
                tipo_estudio_id=estudio['tipo_estudio_id'], recurso_id=turno['recurso_id'],
            ).exists()
            or not MedicoTipoEstudio.objects.filter(
                medico_id=turno['medico_id'], tipo_estudio_id=estudio['tipo_estudio_id'],
            ).exists()
        ):
            _rechazo('prestacion_ambigua')
        ids = _historial_sesion(sesion['pk'], turno_id)
        if _vinculos_ajenos(ids, sesion_id=sesion['pk'], estudio_id=estudio['pk']):
            _rechazo('prestacion_ambigua')
        raiz_id = None
        tipo = CuentaPrestacionCaja.TipoPrestacion.ESTUDIO

    # 4) Nunca sobre pagos de la app (ni retenciones CBU) en la cadena.
    if (
        PagoReservaTurno.objects.filter(turno_id__in=list(ids)).exists()
        or RetencionTurnoCBU.objects.filter(turno_id__in=list(ids)).exists()
    ):
        _rechazo('turno_no_cobrable')

    # 5) Autorización releída tras el cerrojo del médico.
    _autorizar(actor_id, turno['medico_id'], sede)

    ctx = _Contexto(
        tipo=tipo, turno_id=turno_id, paciente_id=turno['paciente_id'],
        medico_id=turno['medico_id'], recurso_id=turno['recurso_id'], sede=sede,
        modalidad=turno['modalidad_cobertura'], raiz_id=raiz_id,
        sesion_id=sesion['pk'] if sesion else None, actor_id=actor_id,
        turnos=frozenset(ids),
    )
    ctx.cuenta = _cuenta(ctx, crear=crear_cuenta)
    _verificar_integridad(ctx)
    return ctx


def _filtro_cuenta(ctx: _Contexto) -> dict:
    if ctx.tipo == CuentaPrestacionCaja.TipoPrestacion.CONSULTA:
        return {'turno_raiz_id': ctx.raiz_id}
    return {'sesion_id': ctx.sesion_id}


def _cuenta_bloqueada(ctx: _Contexto) -> CuentaPrestacionCaja | None:
    pk = CuentaPrestacionCaja.objects.filter(**_filtro_cuenta(ctx)).values_list('pk', flat=True).first()
    if pk is None or ret_mod.bloquear_fila(CuentaPrestacionCaja, pk) is None:
        return None
    cuenta = CuentaPrestacionCaja.objects.get(pk=pk)
    if (
        cuenta.tipo_prestacion != ctx.tipo or cuenta.medico_id != ctx.medico_id
        or cuenta.paciente_id != ctx.paciente_id or cuenta.sede != ctx.sede
        or cuenta.modalidad != ctx.modalidad
    ):
        _rechazo('cambio_material')
    return cuenta


def _cuenta(ctx: _Contexto, *, crear: bool) -> CuentaPrestacionCaja | None:
    cuenta = _cuenta_bloqueada(ctx)
    if cuenta is not None or not crear:
        return cuenta
    estado, importe, version = CuentaPrestacionCaja.EstadoGarantia.NO_APLICA, None, None
    if ctx.modalidad == CuentaPrestacionCaja.Modalidad.OBRA_SOCIAL:
        # Acuerdo congelado al abrir la cuenta (cambios posteriores no la afectan).
        cond = CondicionGarantiaCaja.objects.filter(medico_id=ctx.medico_id).first()
        if cond is not None:
            if ctx.tipo == CuentaPrestacionCaja.TipoPrestacion.CONSULTA:
                habil, monto = cond.consulta_habilitada, cond.consulta_importe
            else:
                habil, monto = cond.estudio_habilitada, cond.estudio_importe
            if habil and monto is not None:
                estado, importe, version = CuentaPrestacionCaja.EstadoGarantia.ACORDADA, monto, cond.version
    try:
        with transaction.atomic():
            cuenta = CuentaPrestacionCaja.objects.create(
                tipo_prestacion=ctx.tipo, modalidad=ctx.modalidad, paciente_id=ctx.paciente_id,
                paciente_id_origen=ctx.paciente_id, medico_id=ctx.medico_id, sede=ctx.sede,
                garantia_estado=estado, garantia_importe=importe, garantia_condicion_version=version,
                creado_por_usuario_id=ctx.actor_id, creado_en=ret_mod.ahora(), **_filtro_cuenta(ctx),
            )
    except IntegrityError:
        cuenta = _cuenta_bloqueada(ctx)
        if cuenta is None:
            raise CajaPresencialError('no_registrado') from None
        return cuenta
    _auditar('CAJA_PRESENCIAL_CUENTA_ABIERTA', actor_id=ctx.actor_id, cuenta=cuenta)
    return cuenta


# ------------------------------------------------------------------ auditoría y resumen

def _auditar(accion: str, *, actor_id, cuenta, **extra) -> None:
    """Solo ids, tipo, modalidad y estado. Nunca importes, nombres ni referencias."""
    try:
        from django.contrib.auth import get_user_model

        from auditoria.audit_service import log_event

        log_event(
            action=accion,
            actor=get_user_model().objects.filter(pk=actor_id).first(),
            entity_type='movil.CuentaPrestacionCaja',
            entity_id=cuenta.pk,
            entity_repr=f'Cuenta caja {cuenta.pk}',
            metadata={
                'medico_id': cuenta.medico_id, 'tipo_prestacion': cuenta.tipo_prestacion,
                'modalidad': cuenta.modalidad, 'garantia_estado': cuenta.garantia_estado, **extra,
            },
            module='movil',
        )
    except Exception:
        logger.exception('Fallo de auditoría de la cuenta de caja %s', getattr(cuenta, 'pk', None))


def _inconsistente(ctx: _Contexto) -> None:
    logger.warning(
        'Caja presencial: enlace inconsistente (cuenta=%s médico=%s)',
        getattr(ctx.cuenta, 'pk', None), ctx.medico_id,
    )
    _rechazo('inconsistencia')


def _huella_valida(m: MovimientoCaja) -> bool:
    """El asiento coincide con su propia huella (fecha generada por el servidor)."""
    return m.huella == caja.calcular_huella(
        clave_origen=m.clave_origen, tipo=m.tipo, medio=m.medio, importe=m.importe,
        origen=m.origen, medico_id=m.medico_id, paciente_id_origen=m.paciente_id_origen,
        turno_id_origen=m.turno_id_origen, recurso_id_origen=m.recurso_id_origen,
        pago_id_origen=m.pago_id_origen, retencion_id=m.retencion_id, corrige_id=m.corrige_id,
        sede=m.sede, sede_certeza=m.sede_certeza, motivo=m.motivo,
        actor_usuario_id=m.actor_usuario_id, fecha_operacion=None,
    )


def _conceptos_en_orden(conceptos, total: Decimal) -> bool:
    """Conceptos de ingreso (en orden de alta) compatibles con el saldo de la cuenta.

    TOTAL: único cobro y salda todo. SENA: deja saldo positivo. SALDO: solo tras al menos
    una seña y agota exactamente la deuda restante. Con saldo cero no hay más cobros.
    Las correcciones del libro (ajustes) son asientos independientes y no entran acá.
    """
    C = CobroPrestacionCaja.Concepto
    acumulado, previos = CERO, []
    for concepto, importe in conceptos:
        if acumulado >= total:
            return False  # cobro posterior a la cuenta saldada
        acumulado += importe
        if concepto == C.TOTAL:
            valido = not previos and acumulado == total
        elif concepto == C.SENA:
            valido = acumulado < total
        elif concepto == C.SALDO:
            valido = bool(previos) and all(p == C.SENA for p in previos) and acumulado == total
        else:
            valido = False
        if not valido:
            return False
        previos.append(concepto)
    return True


def _verificar_integridad(ctx: _Contexto) -> None:
    """Valida cuenta ↔ vínculos ↔ asientos ANTES de informar saldo u operar.

    El ingreso se deriva del asiento real (nunca de la copia del vínculo). Cualquier
    diferencia detectable (asiento ausente o ajeno, otra cuenta o turno, importe,
    concepto/tipo, clave, médico, sede, actor, paciente no relacionado, huella, garantía
    incoherente o asiento presencial de la cadena sin vínculo) rechaza sin operar.
    Las correcciones (ajustes) del libro no cambian el saldo del paciente.
    """
    C, T = CobroPrestacionCaja.Concepto, MovimientoCaja.Tipo
    cuenta = ctx.cuenta
    turnos = list(ctx.turnos)
    presenciales = set(
        MovimientoCaja.objects.filter(
            clave_origen__startswith=caja.PREFIJO_PRESENCIAL, turno_id_origen__in=turnos,
        ).values_list('pk', flat=True)
    )
    if cuenta is None:
        if presenciales:
            _inconsistente(ctx)  # asientos de la prestación sin cuenta ni vínculo
        ctx.cobrado, ctx.cobros = CERO, ()
        return
    vinculos = list(CobroPrestacionCaja.objects.filter(cuenta_id=cuenta.pk).order_by('id'))
    asientos = {
        m.pk: m for m in MovimientoCaja.objects.filter(pk__in=[v.movimiento_id for v in vinculos])
    }
    if presenciales != set(asientos):
        _inconsistente(ctx)  # asiento sin vínculo, de otra cuenta o vínculo a otro asiento
    pacientes = {cuenta.paciente_id, cuenta.paciente_id_origen}
    ingreso, garantias, pares, conceptos = CERO, [], [], []
    for v in vinculos:
        m = asientos.get(v.movimiento_id)
        es_garantia = v.concepto == C.GARANTIA
        if (
            m is None or v.concepto not in C.values
            or m.tipo != (T.GARANTIA_COBRADA if es_garantia else T.COBRO_CAJA)
            or m.signo != 1 or m.origen != MovimientoCaja.Origen.CAJA
            or m.medio != MovimientoCaja.Medio.EFECTIVO or m.moneda != caja.MONEDA_ARS
            or m.retencion_id is not None or m.corrige_id is not None or m.pago_id_origen is not None
            or m.clave_origen != f'{caja.PREFIJO_PRESENCIAL}{v.clave_operacion}'
            or m.importe != v.importe
            or m.medico_id != cuenta.medico_id
            or m.sede != cuenta.sede or m.sede_certeza != MovimientoCaja.CertezaSede.CONFIRMADA
            or m.actor_usuario_id is None or m.actor_usuario_id != v.actor_usuario_id
            or m.turno_id_origen != v.turno_id_origen or v.turno_id_origen not in ctx.turnos
            or (m.paciente_id_origen not in pacientes and not caja._paciente_fusionado(m.paciente_id_origen))
            or not _huella_valida(m)
        ):
            _inconsistente(ctx)
        if es_garantia:
            garantias.append(m.importe)
        else:
            ingreso += m.importe
            conceptos.append((v.concepto, m.importe))
        pares.append((v, m))
    E = CuentaPrestacionCaja.EstadoGarantia
    nombres = [c for c, _ in conceptos]
    if conceptos and (
        cuenta.modalidad != CuentaPrestacionCaja.Modalidad.PARTICULAR
        or cuenta.importe_total is None or ingreso > cuenta.importe_total
        or (C.TOTAL in nombres and (len(nombres) != 1 or ingreso != cuenta.importe_total))
        or not _conceptos_en_orden(conceptos, cuenta.importe_total)
    ):
        _inconsistente(ctx)
    if cuenta.garantia_estado in (E.NO_APLICA, E.ACORDADA):
        if garantias:
            _inconsistente(ctx)  # garantía asentada sin estado coherente
    elif len(garantias) != 1 or garantias[0] != cuenta.garantia_importe:
        _inconsistente(ctx)  # estado cobrado sin el asiento esperado
    ctx.cobrado, ctx.cobros = ingreso.quantize(caja.CENTAVO), tuple(pares)


def _txt(valor):
    return None if valor is None else str(Decimal(valor).quantize(caja.CENTAVO))


def _resumen(ctx: _Contexto) -> dict:
    cuenta = ctx.cuenta
    base = {
        'tipo_prestacion': ctx.tipo, 'modalidad': ctx.modalidad, 'sede': ctx.sede,
        'cuenta_abierta': cuenta is not None,
    }
    if cuenta is None:
        return {**base, 'importe_total': None, 'cobrado': _txt(CERO), 'saldo': None,
                'garantia': {'estado': None, 'importe': None}, 'cobros': []}
    cobrado = ctx.cobrado  # derivado de los asientos reales ya verificados
    total = cuenta.importe_total
    cobros = [
        {
            'id': v.pk, 'concepto': v.concepto, 'importe': _txt(m.importe),
            'fecha': m.fecha_operacion_local.isoformat(),
        }
        for v, m in ctx.cobros
    ]
    return {
        **base,
        'importe_total': _txt(total),
        'cobrado': _txt(cobrado),  # ingreso por la prestación (sin la garantía)
        'saldo': _txt(total - cobrado) if total is not None else None,
        # Garantía separada del ingreso: pendiente de resolución hasta M09a2b.
        'garantia': {'estado': cuenta.garantia_estado, 'importe': _txt(cuenta.garantia_importe)},
        'cobros': cobros,
    }


# ------------------------------------------------------------------ API interna

def resumen(actor, turno_id) -> dict:
    """Resumen de la prestación para un operador autorizado (no abre la cuenta)."""
    with transaction.atomic():
        return _resumen(_resolver(actor, turno_id, crear_cuenta=False))


def abrir_cuenta(actor, turno_id) -> dict:
    """Abre (o devuelve) la cuenta y congela el acuerdo de garantía vigente."""
    with transaction.atomic():
        return _resumen(_resolver(actor, turno_id, crear_cuenta=True))


def fijar_valor(actor, turno_id, importe) -> dict:
    """Fija UNA sola vez el valor en ARS de la prestación PARTICULAR (repetirlo igual es inocuo)."""
    monto = _importe(importe)
    with transaction.atomic():
        ctx = _resolver(actor, turno_id, crear_cuenta=True)
        cuenta = ctx.cuenta
        if cuenta.modalidad != CuentaPrestacionCaja.Modalidad.PARTICULAR:
            _rechazo('no_particular')
        if cuenta.importe_total is not None:
            if cuenta.importe_total != monto:
                _rechazo('valor_ya_fijado')
            return _resumen(ctx)
        cuenta.importe_total = monto
        cuenta.valor_fijado_por_usuario_id = ctx.actor_id
        cuenta.valor_fijado_en = ret_mod.ahora()
        cuenta.save(update_fields=[
            'importe_total', 'valor_fijado_por_usuario_id', 'valor_fijado_en', 'actualizado_en',
        ])
        _auditar('CAJA_PRESENCIAL_VALOR_FIJADO', actor_id=ctx.actor_id, cuenta=cuenta)
        return _resumen(ctx)


def _previo(clave: str, ctx: _Contexto, *, garantia: bool, monto: Decimal | None):
    """Misma clave: misma operación → vínculo existente; cualquier diferencia → rechazo."""
    previo = CobroPrestacionCaja.objects.filter(clave_operacion=clave).first()
    if previo is None:
        return None
    es_garantia = previo.concepto == CobroPrestacionCaja.Concepto.GARANTIA
    if (
        previo.cuenta_id != ctx.cuenta.pk or es_garantia != garantia
        or previo.actor_usuario_id != ctx.actor_id
        or (monto is not None and previo.importe != monto)
    ):
        _rechazo('clave_reutilizada')
    return previo


def _asentar(ctx: _Contexto, *, clave: str, tipo: str, concepto: str, monto: Decimal, actor):
    try:
        mov, creado = caja.registrar_cobro_presencial(
            clave_operacion=clave, tipo=tipo, importe=monto, medico_id=ctx.medico_id,
            sede=ctx.sede, paciente_id_origen=ctx.paciente_id, turno_id_origen=ctx.turno_id,
            recurso_id_origen=ctx.recurso_id, actor=actor,
        )
    except caja.ClaveReutilizadaError:
        raise CajaPresencialError('clave_reutilizada') from None
    except caja.LibroCajaError:
        raise CajaPresencialError('no_registrado') from None
    if not creado:
        _rechazo('clave_reutilizada')  # asiento sin vínculo: nunca se reutiliza
    return CobroPrestacionCaja.objects.create(
        cuenta=ctx.cuenta, movimiento=mov, concepto=concepto, importe=monto,
        clave_operacion=clave, turno_id_origen=ctx.turno_id, actor_usuario_id=ctx.actor_id,
        creado_en=ret_mod.ahora(),
    )


def registrar_cobro(actor, turno_id, importe, clave_operacion) -> dict:
    """Seña o cobro total en EFECTIVO ya percibido de una prestación PARTICULAR.

    Nunca supera el saldo (valor fijado − cobrado). Reintento con la misma clave y la
    misma operación devuelve el mismo cobro (aunque haya cambiado el día o el turno de
    la cadena); otra operación con esa clave se rechaza.
    """
    monto = _importe(importe)
    clave = _clave(clave_operacion)
    with transaction.atomic():
        ctx = _resolver(actor, turno_id, crear_cuenta=True)
        cuenta = ctx.cuenta
        previo = _previo(clave, ctx, garantia=False, monto=monto)
        if previo is not None:
            return {**_resumen(ctx), 'cobro_id': previo.pk, 'creado': False}
        if cuenta.modalidad != CuentaPrestacionCaja.Modalidad.PARTICULAR:
            _rechazo('no_particular')
        if cuenta.importe_total is None:
            _rechazo('sin_valor')
        cobrado = ctx.cobrado
        saldo = cuenta.importe_total - cobrado
        if monto > saldo:
            _rechazo('supera_saldo')
        if monto == saldo:
            concepto = CobroPrestacionCaja.Concepto.TOTAL if cobrado == 0 else CobroPrestacionCaja.Concepto.SALDO
        else:
            concepto = CobroPrestacionCaja.Concepto.SENA
        cobro = _asentar(
            ctx, clave=clave, tipo=MovimientoCaja.Tipo.COBRO_CAJA, concepto=concepto,
            monto=monto, actor=actor,
        )
        _verificar_integridad(ctx)  # el resumen sale del libro, incluido el asiento nuevo
        _auditar('CAJA_PRESENCIAL_COBRO', actor_id=ctx.actor_id, cuenta=cuenta,
                 cobro_id=cobro.pk, concepto=concepto)
        return {**_resumen(ctx), 'cobro_id': cobro.pk, 'creado': True}


def registrar_garantia(actor, turno_id, clave_operacion) -> dict:
    """Garantía de OBRA_SOCIAL cobrada (una sola por prestación), por el importe congelado.

    Queda PENDIENTE de resolución: la devolución al asistir y la pérdida por ausencia
    son de M09a2b (no se ejecutan ni se automatizan acá).
    """
    clave = _clave(clave_operacion)
    with transaction.atomic():
        ctx = _resolver(actor, turno_id, crear_cuenta=True)
        cuenta = ctx.cuenta
        previo = _previo(clave, ctx, garantia=True, monto=None)
        if previo is not None:
            return {**_resumen(ctx), 'cobro_id': previo.pk, 'creado': False}
        if cuenta.garantia_estado == CuentaPrestacionCaja.EstadoGarantia.NO_APLICA:
            _rechazo('garantia_no_aplica')
        if cuenta.garantia_estado != CuentaPrestacionCaja.EstadoGarantia.ACORDADA:
            _rechazo('garantia_ya_cobrada')
        cobro = _asentar(
            ctx, clave=clave, tipo=MovimientoCaja.Tipo.GARANTIA_COBRADA,
            concepto=CobroPrestacionCaja.Concepto.GARANTIA, monto=cuenta.garantia_importe,
            actor=actor,
        )
        cuenta.garantia_estado = CuentaPrestacionCaja.EstadoGarantia.PENDIENTE_RESOLUCION
        cuenta.save(update_fields=['garantia_estado', 'actualizado_en'])
        _verificar_integridad(ctx)
        _auditar('CAJA_PRESENCIAL_GARANTIA', actor_id=ctx.actor_id, cuenta=cuenta, cobro_id=cobro.pk)
        return {**_resumen(ctx), 'cobro_id': cobro.pk, 'creado': True}


def configurar_garantia(actor, *, consulta_habilitada, consulta_importe, estudio_habilitada,
                        estudio_importe, version) -> CondicionGarantiaCaja:
    """Solo el médico titular (rol médico, activo, con ficha) define SU garantía.

    Nunca afecta cuentas ya abiertas (cada una congeló su acuerdo).
    """
    from django.contrib.auth import get_user_model

    from medicos.models import Medico

    if not habilitada():
        _rechazo('caja_apagada')
    for flag in (consulta_habilitada, estudio_habilitada):
        if not isinstance(flag, bool):
            _rechazo('datos_invalidos')
    if isinstance(version, bool) or not isinstance(version, int):
        _rechazo('datos_invalidos')

    def _monto(habil, valor):
        if valor is None:
            if habil:
                _rechazo('datos_invalidos')
            return None
        return _importe(valor)

    imp_consulta = _monto(consulta_habilitada, consulta_importe)
    imp_estudio = _monto(estudio_habilitada, estudio_importe)
    actor_id = getattr(actor, 'pk', None)
    if actor_id is None or not getattr(actor, 'is_authenticated', False):
        _rechazo('sin_permiso')
    with transaction.atomic():
        medico_id = (
            Medico.objects.select_for_update(of=('self',)).filter(user_id=actor_id)
            .order_by('pk').values_list('pk', flat=True).first()
        )
        usuario = get_user_model().objects.filter(pk=actor_id).first()
        if (
            medico_id is None or usuario is None or not usuario.is_active
            or str(getattr(usuario, 'rol', '') or '').lower() != 'medico'
        ):
            _rechazo('sin_permiso')
        cond = CondicionGarantiaCaja.objects.select_for_update().filter(medico_id=medico_id).first()
        if version != (cond.version if cond else 0):
            _rechazo('version_desactualizada')
        if cond is None:
            cond = CondicionGarantiaCaja(medico_id=medico_id, version=0)
        cond.consulta_habilitada, cond.consulta_importe = consulta_habilitada, imp_consulta
        cond.estudio_habilitada, cond.estudio_importe = estudio_habilitada, imp_estudio
        cond.version += 1
        cond.actualizado_por_usuario_id = actor_id
        cond.save()
    try:
        from auditoria.audit_service import log_event

        log_event(
            action='CAJA_PRESENCIAL_GARANTIA_CONDICION', actor=usuario,
            entity_type='movil.CondicionGarantiaCaja', entity_id=cond.pk,
            entity_repr=f'Garantía en caja médico={medico_id}',
            metadata={
                'medico_id': medico_id, 'version': cond.version,
                'consulta_habilitada': cond.consulta_habilitada,
                'estudio_habilitada': cond.estudio_habilitada,
            },
            module='movil',
        )
    except Exception:
        logger.exception('Fallo de auditoría de la garantía en caja del médico %s', medico_id)
    return cond


# ------------------------------------------------------------------ garantías (M09d)

def _asistio(turno) -> bool:
    from estudios.models import SesionActividad
    from recepcion.models import LlegadaRecepcion
    from turnos.models import Turno

    E = LlegadaRecepcion.EstadoFlujo
    return (
        turno.estado == Turno.Estado.REALIZADO
        or SesionActividad.objects.filter(
            turno_id=turno.pk, estado_sesion=SesionActividad.EstadoSesion.REALIZADA,
        ).exists()
        or LlegadaRecepcion.objects.filter(turno_id=turno.pk)
        .filter(Q(checkin_en__isnull=False) | Q(estado_flujo__in=(E.EN_ATENCION, E.ATENDIDO)))
        .exists()
    )


def _garantia_de(turno_id: int):
    """Cuenta con garantía cobrada sin resolver en la cadena del turno (bloqueada) y su cobro."""
    from . import caja_agenda

    E = CuentaPrestacionCaja.EstadoGarantia
    pendientes = CuentaPrestacionCaja.objects.filter(garantia_estado=E.PENDIENTE_RESOLUCION)
    if not pendientes.exists():
        return None, None  # sin garantías cobradas: nada cambia
    try:
        comp = caja_agenda.compromiso(turno_id)
    except caja_agenda.CompromisoAgendaError:
        _rechazo('inconsistencia')
    if comp is None:
        return None, None
    ids = list(
        pendientes.filter(Q(turno_raiz_id__in=comp.turnos) | Q(sesion_id__in=comp.sesiones))
        .values_list('pk', flat=True)
    )
    if not ids:
        return None, None
    if len(ids) > 1:
        _rechazo('inconsistencia')
    cuenta = CuentaPrestacionCaja.objects.get(pk=ids[0])
    caja.bloquear_medico(cuenta.medico_id)
    ret_mod.bloquear_fila(CuentaPrestacionCaja, cuenta.pk)
    cuenta = CuentaPrestacionCaja.objects.get(pk=cuenta.pk)
    if cuenta.garantia_estado != E.PENDIENTE_RESOLUCION:
        return None, None
    vinculo = CobroPrestacionCaja.objects.filter(
        cuenta_id=cuenta.pk, concepto=CobroPrestacionCaja.Concepto.GARANTIA,
    ).select_related('movimiento').first()
    if vinculo is None or vinculo.movimiento.medico_id != cuenta.medico_id:
        _rechazo('inconsistencia')
    return cuenta, vinculo.movimiento


def _resolver_garantia(cuenta, cobro, *, estado, tipo, turno_id, motivo, actor) -> None:
    try:
        movimiento = caja.registrar_resolucion_garantia(
            cuenta_id=cuenta.pk, tipo=tipo, cobro=cobro, turno_id=turno_id,
            motivo=motivo[:255], actor=actor,
        )
    except caja.LibroCajaError:
        raise CajaPresencialError('no_registrado') from None
    cuenta.garantia_estado = estado
    cuenta.garantia_resolucion = movimiento
    cuenta.save(update_fields=['garantia_estado', 'garantia_resolucion', 'actualizado_en'])
    _auditar(f'CAJA_PRESENCIAL_GARANTIA_{estado}', actor_id=getattr(actor, 'pk', None), cuenta=cuenta)


def devolver_garantia(actor, turno_id) -> dict:
    """El personal confirma que ENTREGÓ la garantía (asistió o el turno se canceló).
    No mueve dinero real: registra la devolución hecha en ventanilla."""
    from turnos.models import HistorialReprogramacionTurno as H, Turno

    from . import caja_agenda

    if not habilitada():
        _rechazo('caja_apagada')
    actor_id = getattr(actor, 'pk', None)
    if actor_id is None or not getattr(actor, 'is_authenticated', False):
        _rechazo('sin_permiso')
    turno_id = _id_entero(turno_id)
    with transaction.atomic():
        caja_agenda.bloquear_turno(turno_id)
        turno = Turno.objects.filter(pk=turno_id).first()
        if turno is None or H.objects.filter(turno_anterior_id=turno_id).exists():
            _rechazo('sin_garantia')
        cuenta, cobro = _garantia_de(turno_id)
        if cuenta is None:
            _rechazo('sin_garantia')
        _autorizar(actor_id, cuenta.medico_id, cuenta.sede)
        if not (turno.estado == Turno.Estado.CANCELADO or _asistio(turno)):
            _rechazo('sin_asistencia')
        _resolver_garantia(
            cuenta, cobro, estado=CuentaPrestacionCaja.EstadoGarantia.DEVUELTA,
            tipo=MovimientoCaja.Tipo.DEVOLUCION_GARANTIA, turno_id=turno_id, motivo='', actor=actor,
        )
    return {'garantia': {'estado': cuenta.garantia_estado, 'importe': _txt(cuenta.garantia_importe)}}


def perder_por_ausencia(turno, *, actor, motivo: str) -> None:
    """Llamar SOLO desde la acción de no asistencia, en su transacción y con el turno
    bloqueado. Sin garantía cobrada no hace nada."""
    cuenta, cobro = _garantia_de(turno.pk)
    if cuenta is None:
        return
    if (
        turno.fecha_hora_inicio > ret_mod.ahora() or turno.requiere_aceptacion_paciente
        or _asistio(turno)
    ):
        _rechazo('ausencia_no_comprobable')
    _resolver_garantia(
        cuenta, cobro, estado=CuentaPrestacionCaja.EstadoGarantia.PERDIDA,
        tipo=MovimientoCaja.Tipo.PERDIDA, turno_id=turno.pk, motivo=motivo, actor=actor,
    )


def _turno_vigente(turno_id: int) -> int:
    """Último turno de la cadena a partir del que recibió el cobro."""
    from estudios.models import HistorialTurnoSesionActividad as HS
    from turnos.models import HistorialReprogramacionTurno as H

    visto = {turno_id}
    while len(visto) <= LIMITE_CADENA:
        siguiente = (
            H.objects.filter(turno_anterior_id=turno_id).values_list('turno_nuevo_id', flat=True).first()
            or HS.objects.filter(turno_anterior_id=turno_id).values_list('turno_nuevo_id', flat=True).first()
        )
        if siguiente is None or siguiente in visto:
            break
        visto.add(siguiente)
        turno_id = siguiente
    return turno_id


def garantias_pendientes(actor) -> list[dict]:
    """Garantías cobradas sin resolver de los profesionales que el operador puede atender.

    Incluye turnos cancelados, que ya no figuran en el tablero y hay que devolver."""
    from medicos.models import Medico
    from turnos.models import Turno

    if not habilitada():
        _rechazo('caja_apagada')
    actor_id = getattr(actor, 'pk', None)
    if actor_id is None or not getattr(actor, 'is_authenticated', False):
        _rechazo('sin_permiso')
    medicos = set(Medico.objects.filter(user_id=actor_id).values_list('pk', flat=True))
    medicos |= set(AsignacionSecretariaMedico.objects.filter(
        secretaria_id=actor_id, activo=True,
    ).values_list('medico_id', flat=True))
    salida = []
    cuentas = (
        CuentaPrestacionCaja.objects.filter(
            medico_id__in=medicos,
            garantia_estado=CuentaPrestacionCaja.EstadoGarantia.PENDIENTE_RESOLUCION,
        ).select_related('paciente', 'medico').order_by('creado_en', 'pk')
    )
    for cuenta in cuentas:
        try:
            _autorizar(actor_id, cuenta.medico_id, cuenta.sede)
        except CajaPresencialError:
            continue
        cobrado_en = CobroPrestacionCaja.objects.filter(
            cuenta_id=cuenta.pk, concepto=CobroPrestacionCaja.Concepto.GARANTIA,
        ).values_list('turno_id_origen', flat=True).first()
        turno = Turno.objects.filter(pk=_turno_vigente(cobrado_en)).first() if cobrado_en else None
        if turno is None:
            continue
        salida.append({
            'turno_id': turno.pk,
            'paciente_nombre': f'{cuenta.paciente.apellido}, {cuenta.paciente.nombre}',
            'medico_nombre': f'{cuenta.medico.apellido}, {cuenta.medico.nombre}',
            'inicio': turno.fecha_hora_inicio.isoformat(),
            'importe': _txt(cuenta.garantia_importe),
            'puede_devolver': turno.estado == Turno.Estado.CANCELADO or _asistio(turno),
        })
    return salida
