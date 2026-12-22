"""TURNOS-M09a1: libro inmutable de movimientos de caja por profesional.

Registro LOCAL de la aplicación: no ejecuta transferencias ni toca cuentas reales.
Separado de ``PagoReservaTurno`` (no activa la política de pago móvil).

Contrato:
- Importe ``Decimal`` ARS estrictamente positivo con 2 decimales exactos (nunca se
  redondea; ``float``/``bool``/texto no numérico se rechazan). El signo lo fija el tipo.
- ``clave_origen`` es la referencia interna unívoca: repetir la misma clave con la
  MISMA identidad de operación devuelve el asiento existente (fecha original intacta);
  con cualquier diferencia material falla (``ClaveReutilizadaError``) y la transacción
  que lo pidió se revierte completa. Identidad (``calcular_huella``): clave, tipo,
  medio, importe exacto, moneda, origen, médico, paciente/turno/recurso/pago de origen,
  retención, movimiento corregido, sede y certeza, motivo normalizado, actor y la
  fecha de operación SOLO si el llamador la suministra (fecha histórica: transferencia
  verificada). Una hora generada en cada intento (correcciones) no forma parte de la
  identidad: el reintento devuelve el primer asiento aunque llegue tras medianoche.
- Circuitos por tipo (también como CHECK en base):
  * ``COBRO_TRANSFERENCIA``: solo ``registrar_cobro_transferencia`` (retención
    CONFIRMADA + pago PAGADO de ese turno original) o el backfill de la 0011.
  * ``AJUSTE_POSITIVO``/``AJUSTE_NEGATIVO``: solo ``registrar_correccion``, contra un
    asiento persistido (se relee de la base; nunca campos de la instancia recibida).
  * Cobro en caja, garantía, devolución y pérdida: ``registrar_movimiento`` con origen
    ``CAJA``, sin retención, sin vínculo de corrección y sin medio transferencia.
- Fecha de operación real (momento del servidor tras los cerrojos) y su fecha en
  Buenos Aires.
- Auditoría sin importes, CBU, referencia bancaria, motivos ni datos clínicos.
- Orden de cerrojos (M05): Turno → Paciente → Médico → Recurso → Retención → caja. El
  asiento toma (o reafirma, dentro de la misma transacción) el cerrojo del MÉDICO, que
  comparte con los futuros cierres de caja.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction

from . import retenciones as ret_mod
from .models import MovimientoCaja, PagoReservaTurno, RetencionTurnoCBU

logger = logging.getLogger(__name__)

MONEDA_ARS = 'ARS'
ZONA_BA = ZoneInfo('America/Argentina/Buenos_Aires')
CENTAVO = Decimal('0.01')
IMPORTE_MAXIMO = Decimal('9999999999.99')  # max_digits=12, decimal_places=2
MOTIVO_MAX = 500


class LibroCajaError(Exception):
    """El asiento no se puede registrar (sin detalles técnicos para el usuario)."""


class ClaveReutilizadaError(LibroCajaError):
    """La clave de origen ya existe con datos distintos."""


def importe_valido(valor) -> Decimal:
    """Decimal positivo de hasta 2 decimales exactos, sin redondear."""
    if isinstance(valor, (bool, float)) or valor is None:
        raise LibroCajaError('Importe inválido.')
    try:
        d = valor if isinstance(valor, Decimal) else Decimal(str(valor).strip())
    except (InvalidOperation, ValueError):
        raise LibroCajaError('Importe inválido.') from None
    if not d.is_finite() or d <= 0 or d > IMPORTE_MAXIMO or d != d.quantize(CENTAVO):
        raise LibroCajaError('Importe inválido.')
    return d.quantize(CENTAVO)


def fecha_local_ba(momento: datetime) -> date:
    if momento is None or momento.tzinfo is None:
        raise LibroCajaError('Fecha de operación inválida.')
    return momento.astimezone(ZONA_BA).date()


def clave_transferencia(retencion_id: int) -> str:
    return f'TRF-CBU-RET-{int(retencion_id)}'


# TURNOS-M09a2a: prefijos de circuitos propios. Ningún otro circuito (asiento de caja
# genérico o corrección) puede usarlos, así no compiten por la misma referencia.
PREFIJO_TRANSFERENCIA = 'TRF-CBU-RET-'
PREFIJO_PRESENCIAL = 'CAJA-PRES-'
PREFIJO_DEVOLUCION = 'DEV-CBU-RET-'
PREFIJO_GARANTIA_RESUELTA = 'GAR-RES-'
PREFIJOS_RESERVADOS = (
    PREFIJO_TRANSFERENCIA, PREFIJO_PRESENCIAL, PREFIJO_DEVOLUCION, PREFIJO_GARANTIA_RESUELTA,
)


def clave_reservada(clave) -> bool:
    return str(clave or '').strip().upper().startswith(PREFIJOS_RESERVADOS)


def normalizar_motivo(motivo) -> str:
    """Espacios colapsados; nunca se trunca (un motivo largo se rechaza)."""
    texto = ' '.join(str(motivo or '').split())
    if len(texto) > MOTIVO_MAX:
        raise LibroCajaError('Motivo demasiado largo.')
    return texto


def calcular_huella(*, clave_origen, tipo, medio, importe, origen, medico_id,
                    paciente_id_origen, turno_id_origen, recurso_id_origen, pago_id_origen,
                    retencion_id, corrige_id, sede, sede_certeza, motivo, actor_usuario_id,
                    fecha_operacion) -> str:
    """Identidad estable de la operación (la migración 0011 copia la misma regla).

    ``fecha_operacion`` es ``None`` cuando la hora la genera el servidor en cada
    intento: no distingue reintentos. Si el llamador suministra una fecha histórica,
    forma parte de la identidad.
    """
    datos = {
        'clave': clave_origen, 'tipo': tipo, 'medio': medio,
        'importe': str(Decimal(importe).quantize(CENTAVO)), 'moneda': MONEDA_ARS,
        'origen': origen, 'medico': medico_id, 'paciente': paciente_id_origen,
        'turno': turno_id_origen, 'recurso': recurso_id_origen, 'pago': pago_id_origen,
        'retencion': retencion_id, 'corrige': corrige_id, 'sede': sede,
        'sede_certeza': sede_certeza, 'motivo': motivo, 'actor': actor_usuario_id,
        'fecha': fecha_operacion.astimezone(ZONA_BA).isoformat() if fecha_operacion else None,
    }
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()


def _signo(tipo: str) -> int:
    if tipo in MovimientoCaja.TIPOS_INGRESO:
        return 1
    if tipo in MovimientoCaja.TIPOS_EGRESO:
        return -1
    raise LibroCajaError('Tipo de movimiento inválido.')


def _auditar(mov, actor) -> None:
    """Evento por asiento: solo ids, tipo, origen y certeza de sede."""
    try:
        from auditoria.audit_service import log_event

        log_event(
            action='CAJA_MOVIMIENTO_REGISTRADO',
            actor=actor,
            entity_type='movil.MovimientoCaja',
            entity_id=mov.pk,
            entity_repr=f'Movimiento {mov.pk}',
            metadata={
                'medico_id': mov.medico_id, 'tipo': mov.tipo, 'origen': mov.origen,
                'retencion_id': mov.retencion_id, 'corrige_id': mov.corrige_id,
                'sede_certeza': mov.sede_certeza,
            },
            module='movil',
        )
    except Exception:
        logger.exception('Fallo de auditoría del movimiento de caja %s', mov.pk)


def bloquear_medico(medico_id) -> None:
    """Cerrojo compartido entre asientos y cierres (re-entrante en la misma TX)."""
    from medicos.models import Medico

    if medico_id is None or ret_mod.bloquear_fila(Medico, medico_id) is None:
        raise LibroCajaError('Profesional inexistente.')


def _circuito_valido(*, tipo, origen, medio, retencion_id, corrige_id) -> bool:
    """Misma regla que el CHECK ``mov_caja_origen_por_tipo`` (más medio)."""
    O = MovimientoCaja.Origen
    if tipo == MovimientoCaja.Tipo.COBRO_TRANSFERENCIA:
        return (
            origen == O.RETENCION_CBU and medio == MovimientoCaja.Medio.TRANSFERENCIA
            and retencion_id is not None and corrige_id is None
        )
    if tipo in MovimientoCaja.TIPOS_AJUSTE:
        return origen == O.CORRECCION and corrige_id is not None
    if origen == O.DEVOLUCION_CBU:
        return (
            tipo == MovimientoCaja.Tipo.DEVOLUCION_COBRO and medio == MovimientoCaja.Medio.TRANSFERENCIA
            and retencion_id is not None and corrige_id is None
        )
    return (
        tipo in MovimientoCaja.TIPOS_CAJA and origen == O.CAJA and corrige_id is None
        and retencion_id is None and medio != MovimientoCaja.Medio.TRANSFERENCIA
    )


def _insertar(*, clave_origen, tipo, medio, importe, origen, medico_id, fecha_operacion,
              sede, sede_certeza, paciente_id_origen, turno_id_origen, recurso_id_origen,
              pago_id_origen, retencion_id, corrige_id, motivo, actor_usuario_id,
              actor_auditoria) -> tuple[MovimientoCaja, bool]:
    """Inserción común (cerrojo del médico + idempotencia por identidad)."""
    if not transaction.get_connection().in_atomic_block:
        raise LibroCajaError('El asiento requiere una transacción.')
    clave = str(clave_origen or '').strip()
    if not 1 <= len(clave) <= 80:
        raise LibroCajaError('Referencia interna inválida.')
    signo = _signo(tipo)
    if medio not in MovimientoCaja.Medio.values or origen not in MovimientoCaja.Origen.values:
        raise LibroCajaError('Movimiento inválido.')
    monto = importe_valido(importe)
    motivo = normalizar_motivo(motivo)
    if not _circuito_valido(
        tipo=tipo, origen=origen, medio=medio, retencion_id=retencion_id, corrige_id=corrige_id,
    ):
        raise LibroCajaError('Movimiento inválido para su circuito.')
    if tipo in MovimientoCaja.TIPOS_AJUSTE and len(motivo) < 5:
        raise LibroCajaError('La corrección requiere motivo.')
    if sede_certeza not in MovimientoCaja.CertezaSede.values:
        raise LibroCajaError('Sede inválida.')
    sede = str(sede or '').strip()
    if sede_certeza == MovimientoCaja.CertezaSede.PENDIENTE:
        sede = ''
    elif not sede:
        raise LibroCajaError('Sede requerida.')
    if fecha_operacion is not None:
        fecha_local_ba(fecha_operacion)  # valida tz antes del cerrojo
    bloquear_medico(medico_id)

    huella = calcular_huella(
        clave_origen=clave, tipo=tipo, medio=medio, importe=monto, origen=origen,
        medico_id=medico_id, paciente_id_origen=paciente_id_origen,
        turno_id_origen=turno_id_origen, recurso_id_origen=recurso_id_origen,
        pago_id_origen=pago_id_origen, retencion_id=retencion_id, corrige_id=corrige_id,
        sede=sede, sede_certeza=sede_certeza, motivo=motivo,
        actor_usuario_id=actor_usuario_id, fecha_operacion=fecha_operacion,
    )

    def _existente():
        mov = MovimientoCaja.objects.filter(clave_origen=clave).first()
        if mov is None:
            return None
        if mov.huella != huella:
            raise ClaveReutilizadaError('Referencia interna ya usada con otros datos.')
        return mov

    previo = _existente()
    if previo is not None:
        return previo, False  # reintento: fecha y datos del PRIMER asiento
    momento = fecha_operacion or ret_mod.ahora()  # hora real tras el cerrojo
    try:
        with transaction.atomic():
            mov = MovimientoCaja.objects.create(
                clave_origen=clave, huella=huella, tipo=tipo, signo=signo, medio=medio,
                origen=origen, importe=monto, moneda=MONEDA_ARS, medico_id=medico_id,
                paciente_id_origen=paciente_id_origen, turno_id_origen=turno_id_origen,
                recurso_id_origen=recurso_id_origen, pago_id_origen=pago_id_origen,
                actor_usuario_id=actor_usuario_id, sede=sede, sede_certeza=sede_certeza,
                retencion_id=retencion_id, corrige_id=corrige_id, motivo=motivo,
                fecha_operacion=momento, fecha_operacion_local=fecha_local_ba(momento),
                registrado_en=ret_mod.ahora(),
            )
    except IntegrityError:
        previo = _existente()
        if previo is not None:
            return previo, False
        raise LibroCajaError('No se pudo registrar el movimiento.') from None
    _auditar(mov, actor_auditoria)
    return mov, True


def registrar_movimiento(*, clave_origen: str, tipo: str, medio: str, importe, medico_id: int,
                         origen: str = MovimientoCaja.Origen.CAJA, fecha_operacion: datetime | None = None,
                         sede: str = '', sede_certeza: str = MovimientoCaja.CertezaSede.PENDIENTE,
                         paciente_id_origen=None, turno_id_origen=None, recurso_id_origen=None,
                         pago_id_origen=None, retencion=None, corrige=None, motivo: str = '',
                         actor=None) -> tuple[MovimientoCaja, bool]:
    """Asiento de caja (cobro en caja, garantía, devolución, pérdida) o reintento equivalente.

    Las transferencias y las correcciones tienen su propio circuito validado y aquí
    se rechazan. ``fecha_operacion`` suministrada = fecha histórica (parte de la
    identidad); omitida = hora del servidor tras el cerrojo. Debe llamarse dentro de
    ``transaction.atomic``. Devuelve ``(movimiento, creado)``.
    """
    if (
        tipo not in MovimientoCaja.TIPOS_CAJA or origen != MovimientoCaja.Origen.CAJA
        or retencion is not None or corrige is not None
    ):
        raise LibroCajaError('Este movimiento se registra por su circuito propio.')
    if clave_reservada(clave_origen):
        raise LibroCajaError('Referencia interna reservada a otro circuito.')
    return _insertar(
        clave_origen=clave_origen, tipo=tipo, medio=medio, importe=importe, origen=origen,
        medico_id=medico_id, fecha_operacion=fecha_operacion, sede=sede, sede_certeza=sede_certeza,
        paciente_id_origen=paciente_id_origen, turno_id_origen=turno_id_origen,
        recurso_id_origen=recurso_id_origen, pago_id_origen=pago_id_origen,
        retencion_id=None, corrige_id=None, motivo=motivo,
        actor_usuario_id=getattr(actor, 'pk', None), actor_auditoria=actor,
    )


def registrar_cobro_presencial(*, clave_operacion: str, tipo: str, importe, medico_id: int,
                               sede: str, paciente_id_origen: int, turno_id_origen: int,
                               recurso_id_origen: int, actor) -> tuple[MovimientoCaja, bool]:
    """TURNOS-M09a2a: asiento de un cobro presencial YA validado por ``caja_presencial``.

    Solo efectivo, origen ``CAJA``, sede confirmada por el servidor y clave con el
    prefijo propio (nunca ``TRF-CBU-RET-`` ni la de una corrección). Sin pago de la app
    vinculado: no se identifica como pago online.
    """
    if tipo not in (MovimientoCaja.Tipo.COBRO_CAJA, MovimientoCaja.Tipo.GARANTIA_COBRADA):
        raise LibroCajaError('Este movimiento se registra por su circuito propio.')
    return _insertar(
        clave_origen=f'{PREFIJO_PRESENCIAL}{clave_operacion}', tipo=tipo,
        medio=MovimientoCaja.Medio.EFECTIVO, importe=importe, origen=MovimientoCaja.Origen.CAJA,
        medico_id=medico_id, fecha_operacion=None, sede=sede,
        sede_certeza=MovimientoCaja.CertezaSede.CONFIRMADA,
        paciente_id_origen=paciente_id_origen, turno_id_origen=turno_id_origen,
        recurso_id_origen=recurso_id_origen, pago_id_origen=None, retencion_id=None,
        corrige_id=None, motivo='', actor_usuario_id=getattr(actor, 'pk', None),
        actor_auditoria=actor,
    )


def neto_corregido(movimiento: MovimientoCaja) -> Decimal:
    """Importe vigente de un asiento tras sus correcciones (incluidas las encadenadas)."""
    total, frontera, vistos = movimiento.importe * movimiento.signo, [movimiento.pk], {movimiento.pk}
    while frontera:
        filas = [
            m for m in MovimientoCaja.objects.filter(corrige_id__in=frontera) if m.pk not in vistos
        ]
        total += sum((m.importe * m.signo for m in filas), Decimal('0'))
        frontera = [m.pk for m in filas]
        vistos.update(frontera)
    return (total * movimiento.signo).quantize(CENTAVO)


def registrar_resolucion_garantia(*, cuenta_id: int, tipo: str, cobro: MovimientoCaja, turno_id: int,
                                  motivo: str, actor) -> MovimientoCaja:
    """TURNOS-M09d: devolución o pérdida de una garantía, UNA por cuenta (clave única).

    El llamador ya validó permisos y asistencia y tiene bloqueado el turno.
    """
    if tipo not in (MovimientoCaja.Tipo.DEVOLUCION_GARANTIA, MovimientoCaja.Tipo.PERDIDA):
        raise LibroCajaError('Este movimiento se registra por su circuito propio.')
    importe = neto_corregido(cobro)
    if importe <= 0:
        raise LibroCajaError('No hay garantía pendiente.')
    mov, _ = _insertar(
        clave_origen=f'{PREFIJO_GARANTIA_RESUELTA}{cuenta_id}', tipo=tipo, medio=cobro.medio,
        importe=importe, origen=MovimientoCaja.Origen.CAJA, medico_id=cobro.medico_id,
        fecha_operacion=None, sede=cobro.sede, sede_certeza=cobro.sede_certeza,
        paciente_id_origen=cobro.paciente_id_origen, turno_id_origen=turno_id,
        recurso_id_origen=cobro.recurso_id_origen, pago_id_origen=None, retencion_id=None,
        corrige_id=None, motivo=motivo, actor_usuario_id=getattr(actor, 'pk', None),
        actor_auditoria=actor,
    )
    return mov


def _paciente_fusionado(paciente_id) -> bool:
    """El id histórico ya no existe (la fusión borra la ficha duplicada)."""
    from pacientes.models import Paciente

    return paciente_id is not None and not Paciente.objects.filter(pk=paciente_id).exists()


def registrar_cobro_transferencia(ret: RetencionTurnoCBU, *, actor=None,
                                  en_confirmacion: bool = False) -> MovimientoCaja:
    """Asienta la transferencia verificada de una retención CONFIRMADA (una sola vez).

    Fuente de verdad: la retención PERSISTIDA (se relee; importe congelado, médico,
    titular, recurso, turno ORIGINAL aunque luego se reprograme, verificador y fecha de
    verificación) y su ``PagoReservaTurno`` PAGADO por transferencia ligado a ESE turno.
    El turno debe ser del mismo médico y titular. Nunca el comprobante ni importes del
    cliente. Actor registrado = verificador de la retención (un reintento de otro
    usuario autorizado no reatribuye). Sede ``CONFIRMADA`` solo dentro de la
    confirmación; un asiento tardío usa la ubicación actual como ``INFERIDA``.
    """
    from turnos.models import Turno

    ret = RetencionTurnoCBU.objects.filter(pk=getattr(ret, 'pk', None)).first()
    if (
        ret is None or ret.estado != RetencionTurnoCBU.Estado.CONFIRMADA
        or ret.pago_id is None or ret.turno_id is None or ret.verificado_en is None
    ):
        raise LibroCajaError('La transferencia no está verificada.')
    pago = PagoReservaTurno.objects.filter(pk=ret.pago_id).first()
    if (
        pago is None
        or pago.estado != PagoReservaTurno.Estado.PAGADO
        or pago.medio != PagoReservaTurno.Medio.TRANSFERENCIA
        or pago.tipo != PagoReservaTurno.Tipo.CONSULTA
        or pago.paciente_id != ret.paciente_id
        or pago.turno_id != ret.turno_id
        or pago.monto is None or Decimal(pago.monto) != Decimal(ret.importe)
    ):
        raise LibroCajaError('El pago no coincide con la retención verificada.')
    turno = Turno.objects.filter(pk=ret.turno_id).values('medico_id', 'paciente_id').first()
    if turno is None or turno['medico_id'] != ret.medico_id or turno['paciente_id'] != ret.paciente_id:
        raise LibroCajaError('El turno no coincide con la retención verificada.')
    bloquear_medico(ret.medico_id)
    previo = MovimientoCaja.objects.filter(
        retencion_id=ret.pk, tipo=MovimientoCaja.Tipo.COBRO_TRANSFERENCIA,
    ).first()
    if previo is not None:
        # Ya asentada (en vivo o por backfill): debe ser la MISMA operación (pago y
        # fecha de verificación originales). El titular solo puede diferir por una
        # fusión de pacientes (el id histórico ya no existe).
        if (
            previo.clave_origen != clave_transferencia(ret.pk)
            or previo.medico_id != ret.medico_id
            or previo.turno_id_origen != ret.turno_id
            or previo.pago_id_origen != ret.pago_id
            or previo.recurso_id_origen != ret.recurso_id
            or previo.fecha_operacion != ret.verificado_en
            or previo.medio != MovimientoCaja.Medio.TRANSFERENCIA
            or previo.importe != Decimal(ret.importe)
            or (
                previo.paciente_id_origen != ret.paciente_id
                and not _paciente_fusionado(previo.paciente_id_origen)
            )
        ):
            raise ClaveReutilizadaError('Asiento previo con otros datos.')
        return previo
    sede = getattr(ret.recurso, 'ubicacion', '') or ''
    if not sede:
        certeza = MovimientoCaja.CertezaSede.PENDIENTE
    elif en_confirmacion:
        certeza = MovimientoCaja.CertezaSede.CONFIRMADA
    else:
        certeza = MovimientoCaja.CertezaSede.INFERIDA
    mov, _ = _insertar(
        clave_origen=clave_transferencia(ret.pk),
        tipo=MovimientoCaja.Tipo.COBRO_TRANSFERENCIA,
        medio=MovimientoCaja.Medio.TRANSFERENCIA,
        importe=ret.importe,
        origen=MovimientoCaja.Origen.RETENCION_CBU,
        medico_id=ret.medico_id,
        fecha_operacion=ret.verificado_en,
        sede=sede,
        sede_certeza=certeza,
        paciente_id_origen=ret.paciente_id,
        turno_id_origen=ret.turno_id,
        recurso_id_origen=ret.recurso_id,
        pago_id_origen=ret.pago_id,
        retencion_id=ret.pk,
        corrige_id=None,
        motivo='',
        actor_usuario_id=ret.verificado_por_id,
        actor_auditoria=actor,
    )
    return mov


def registrar_correccion(original: MovimientoCaja, *, tipo: str, importe, motivo: str,
                         clave_origen: str, actor=None) -> MovimientoCaja:
    """Corrección = asiento NUEVO de ajuste, vinculado y motivado; el original queda intacto.

    Solo ``AJUSTE_POSITIVO``/``AJUSTE_NEGATIVO``. Médico, medio, sede y datos de origen
    salen del asiento PERSISTIDO (releído bajo el cerrojo del médico), nunca de la
    instancia recibida. La hora es la del servidor en el primer intento: un reintento
    equivalente (misma clave, tipo, importe, motivo, actor y original) devuelve el
    mismo asiento con su fecha original.
    """
    if tipo not in MovimientoCaja.TIPOS_AJUSTE:
        raise LibroCajaError('Tipo de corrección inválido.')
    if clave_reservada(clave_origen):
        raise LibroCajaError('Referencia interna reservada a otro circuito.')
    pk = getattr(original, 'pk', None)
    if pk is None:
        raise LibroCajaError('Movimiento a corregir inexistente.')
    with transaction.atomic():
        medico_id = MovimientoCaja.objects.filter(pk=pk).values_list('medico_id', flat=True).first()
        if medico_id is None:
            raise LibroCajaError('Movimiento a corregir inexistente.')
        bloquear_medico(medico_id)
        base = MovimientoCaja.objects.get(pk=pk)
        mov, _ = _insertar(
            clave_origen=clave_origen, tipo=tipo, medio=base.medio, importe=importe,
            origen=MovimientoCaja.Origen.CORRECCION, medico_id=base.medico_id,
            fecha_operacion=None, sede=base.sede, sede_certeza=base.sede_certeza,
            paciente_id_origen=base.paciente_id_origen, turno_id_origen=base.turno_id_origen,
            recurso_id_origen=base.recurso_id_origen, pago_id_origen=base.pago_id_origen,
            retencion_id=base.retencion_id, corrige_id=base.pk, motivo=motivo,
            actor_usuario_id=getattr(actor, 'pk', None), actor_auditoria=actor,
        )
    return mov


def neto_de_retencion(retencion_id: int) -> Decimal:
    """Lo efectivamente percibido por esa transferencia (cobro, ajustes y devolución)."""
    from django.db.models import DecimalField, ExpressionWrapper, F, Sum

    firmado = ExpressionWrapper(
        F('importe') * F('signo'), output_field=DecimalField(max_digits=14, decimal_places=2),
    )
    total = MovimientoCaja.objects.filter(retencion_id=retencion_id).aggregate(t=Sum(firmado))['t']
    return Decimal(total or 0).quantize(CENTAVO)


def registrar_devolucion_transferencia(ret: RetencionTurnoCBU, *, actor) -> MovimientoCaja:
    """TURNOS-M09b: asienta la devolución del neto percibido, UNA vez por retención.

    Es un registro local: la transferencia la hace el profesional por fuera y la confirma
    el llamador, que ya validó permisos. Requiere una transacción abierta.
    """
    if not transaction.get_connection().in_atomic_block:
        raise LibroCajaError('El asiento requiere una transacción.')
    bloquear_medico(ret.medico_id)
    registrar_cobro_transferencia(ret)  # idempotente: asienta el ingreso si faltara
    neto = neto_de_retencion(ret.pk)
    if neto <= 0:
        raise LibroCajaError('No hay importe pendiente de devolución.')
    cobro = MovimientoCaja.objects.get(
        retencion_id=ret.pk, tipo=MovimientoCaja.Tipo.COBRO_TRANSFERENCIA,
    )
    mov, creado = _insertar(
        clave_origen=f'{PREFIJO_DEVOLUCION}{ret.pk}',
        tipo=MovimientoCaja.Tipo.DEVOLUCION_COBRO, medio=MovimientoCaja.Medio.TRANSFERENCIA,
        importe=neto, origen=MovimientoCaja.Origen.DEVOLUCION_CBU, medico_id=ret.medico_id,
        fecha_operacion=None, sede=cobro.sede, sede_certeza=cobro.sede_certeza,
        paciente_id_origen=ret.paciente_id, turno_id_origen=ret.turno_id,
        recurso_id_origen=ret.recurso_id, pago_id_origen=ret.pago_id, retencion_id=ret.pk,
        corrige_id=None, motivo='', actor_usuario_id=getattr(actor, 'pk', None),
        actor_auditoria=actor,
    )
    if not creado:
        raise LibroCajaError('La devolución ya estaba registrada.')
    return mov


def titular_actual_id(mov: MovimientoCaja):
    """Titular vigente por el vínculo validado (retención), no por el id histórico.

    Tras una fusión de pacientes la retención apunta a la ficha conservada; el
    ``paciente_id_origen`` queda como dato histórico y NO autoriza acceso.
    """
    if mov.retencion_id is not None:
        return RetencionTurnoCBU.objects.filter(pk=mov.retencion_id).values_list(
            'paciente_id', flat=True,
        ).first()
    return None


def saldo_profesional(medico_id: int, *, desde: date | None = None, hasta: date | None = None) -> Decimal:
    """Suma firmada (importe × signo) por profesional y rango de fechas locales BA."""
    from django.db.models import DecimalField, ExpressionWrapper, F, Sum

    qs = MovimientoCaja.objects.filter(medico_id=medico_id)
    if desde is not None:
        qs = qs.filter(fecha_operacion_local__gte=desde)
    if hasta is not None:
        qs = qs.filter(fecha_operacion_local__lte=hasta)
    firmado = ExpressionWrapper(
        F('importe') * F('signo'), output_field=DecimalField(max_digits=14, decimal_places=2),
    )
    total = qs.aggregate(t=Sum(firmado))['t']
    return Decimal(total or 0).quantize(CENTAVO)
