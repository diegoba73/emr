"""TURNOS-M09c: panel económico por profesional (día y mes) y cierres de caja.

Solo lee el libro de movimientos; nunca mueve dinero. El período se define por la fecha
de Buenos Aires de cada movimiento, así cada uno se cuenta una sola vez: el mes se
calcula desde el libro y no sumando cierres diarios.

Ver totales y hacer cierres son permisos independientes. Médico titular: ambos.
Secretaría institucional asignada: solo lo que el médico le otorgó, y únicamente si
todos los movimientos del período son de sus sedes. Se revalida dentro de cada operación.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils.crypto import salted_hmac

from usuarios.sedes import normalize_sedes

from . import caja
from . import reserva_online as svc
from . import retenciones as ret_mod
from .configuracion_consulta import secretaria_elegible
from .models import AsignacionSecretariaMedico, CierreCaja, CobroPrestacionCaja, MovimientoCaja

logger = logging.getLogger(__name__)

Tipo = MovimientoCaja.Tipo
PERIODOS = ('DIA', 'MES')
CERO = Decimal('0.00')
MSG_NO_ENCONTRADO = 'No encontramos ese panel.'
MSG_SEDE = 'Hay movimientos de una sede que no tenés asignada. Lo tiene que ver el profesional.'


def _error(mensaje, code, status):
    return svc.ReservaError(mensaje, code, status)


# ------------------------------------------------------------------ permisos

@dataclass(frozen=True)
class Acceso:
    ver: bool
    cerrar: bool
    sedes: frozenset  # vacío = sin restricción


def acceso(user, medico) -> Acceso | None:
    """Derechos vigentes del usuario sobre ese profesional, o ``None``."""
    if user is None or not getattr(user, 'is_active', False):
        return None
    if svc._rol(user) == 'medico':
        if medico.user_id and medico.user_id == user.pk:
            return Acceso(True, True, frozenset())
        return None
    if not secretaria_elegible(medico, user):
        return None
    asignacion = AsignacionSecretariaMedico.objects.filter(
        medico=medico, secretaria=user, activo=True,
    ).first()
    if asignacion is None or not (asignacion.puede_ver_totales or asignacion.puede_hacer_cierres):
        return None
    return Acceso(
        asignacion.puede_ver_totales, asignacion.puede_hacer_cierres,
        frozenset(normalize_sedes(getattr(user, 'sedes', None))),
    )


def _medico_y_acceso(user, medico_id):
    from medicos.models import Medico

    medico = Medico.objects.filter(pk=medico_id).first()
    derechos = acceso(svc._actor_fresco(user), medico) if medico is not None else None
    if derechos is None:
        raise _error(MSG_NO_ENCONTRADO, 'no_encontrado', 404)
    return medico, derechos


def medicos_disponibles(user) -> list[dict]:
    from medicos.models import Medico

    if svc._rol(user) == 'medico':
        qs = Medico.objects.filter(user=user)
    else:
        qs = Medico.objects.filter(pk__in=AsignacionSecretariaMedico.objects.filter(
            secretaria=user, activo=True,
        ).values('medico_id')).order_by('apellido', 'nombre', 'pk')
    salida = []
    for m in qs:
        derechos = acceso(user, m)
        if derechos is not None:
            salida.append({
                'medico_id': m.pk,
                'nombre': f'{m.nombre or ""} {m.apellido or ""}'.strip(),
                'ver_totales': derechos.ver,
                'hacer_cierres': derechos.cerrar,
            })
    return salida


# ------------------------------------------------------------------ período y resumen

def hoy() -> date:
    return caja.fecha_local_ba(ret_mod.ahora())


def rango(tipo: str, fecha: date) -> tuple[date, date]:
    if tipo == 'DIA':
        desde = hasta = fecha
    elif tipo == 'MES':
        desde = fecha.replace(day=1)
        hasta = (desde + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    else:
        raise _error('Revisá el período.', 'datos_invalidos', 400)
    if desde > hoy():
        raise _error('Ese período todavía no empezó.', 'periodo_futuro', 400)
    return desde, hasta


def _movimientos(medico_id, desde, hasta):
    return list(
        MovimientoCaja.objects.filter(
            medico_id=medico_id, fecha_operacion_local__gte=desde, fecha_operacion_local__lte=hasta,
        ).order_by('fecha_operacion', 'pk')
    )


def _exigir_sedes(derechos: Acceso, movimientos) -> None:
    if derechos.sedes and any(m.sede not in derechos.sedes for m in movimientos):
        raise _error(MSG_SEDE, 'sede_no_asignada', 403)


def _originales(movimientos) -> dict:
    """pk -> (tipo, origen) del asiento original (resuelve cadenas de correcciones)."""
    filas = {m.pk: (m.tipo, m.origen, m.corrige_id) for m in movimientos}
    salida = {}
    for m in movimientos:
        pk = m.pk
        for _ in range(len(filas) + 500):
            if pk not in filas:
                filas[pk] = MovimientoCaja.objects.values_list('tipo', 'origen', 'corrige_id').get(pk=pk)
            tipo, origen, corrige = filas[pk]
            if corrige is None:
                break
            pk = corrige
        salida[m.pk] = (tipo, origen)
    return salida


GARANTIA = (Tipo.GARANTIA_COBRADA, Tipo.DEVOLUCION_GARANTIA, Tipo.PERDIDA)


def _historial_garantias(medico_id, hasta) -> list:
    """Garantías y sus correcciones desde siempre hasta el fin del período."""
    filas = list(MovimientoCaja.objects.filter(
        medico_id=medico_id, fecha_operacion_local__lte=hasta, tipo__in=GARANTIA,
    ))
    frontera = [m.pk for m in filas]
    while frontera:
        nuevas = list(MovimientoCaja.objects.filter(
            corrige_id__in=frontera, fecha_operacion_local__lte=hasta,
        ))
        filas += nuevas
        frontera = [m.pk for m in nuevas]
    return filas


def totales(movimientos, historial_garantias=()) -> dict:
    """Cada movimiento en un solo renglón. Una garantía cobrada no es ingreso: lo es
    recién si se pierde por ausencia, y esa pérdida no saca dinero de la caja."""
    t = {k: CERO for k in (
        'cobros_transferencia', 'cobros_efectivo', 'cobros_otros', 'reintegros', 'ajustes',
        'garantias_cobradas', 'garantias_devueltas', 'garantias_perdidas', 'ajustes_garantias',
        'senas', 'saldos', 'ajustes_perdidas',
    )}
    originales = _originales(movimientos)
    conceptos = dict(
        CobroPrestacionCaja.objects.filter(movimiento_id__in=[m.pk for m in movimientos])
        .values_list('movimiento_id', 'concepto')
    )
    for m in movimientos:
        if m.tipo in MovimientoCaja.TIPOS_AJUSTE:
            original = originales[m.pk][0]
            clave = (
                'ajustes_perdidas' if original == Tipo.PERDIDA
                else 'ajustes_garantias' if original in GARANTIA else 'ajustes'
            )
            t[clave] += m.importe * m.signo
        elif m.tipo in (Tipo.COBRO_CAJA, Tipo.COBRO_TRANSFERENCIA):
            medio = {'TRANSFERENCIA': 'transferencia', 'EFECTIVO': 'efectivo'}.get(m.medio, 'otros')
            t[f'cobros_{medio}'] += m.importe
            # Detalle informativo de la caja presencial (ya incluido en cobros).
            if conceptos.get(m.pk) == 'SENA':
                t['senas'] += m.importe
            elif conceptos.get(m.pk) == 'SALDO':
                t['saldos'] += m.importe
        elif m.tipo == Tipo.DEVOLUCION_COBRO:
            t['reintegros'] += m.importe
        elif m.tipo == Tipo.GARANTIA_COBRADA:
            t['garantias_cobradas'] += m.importe
        elif m.tipo == Tipo.DEVOLUCION_GARANTIA:
            t['garantias_devueltas'] += m.importe
        else:
            t['garantias_perdidas'] += m.importe
    cobros = t['cobros_transferencia'] + t['cobros_efectivo'] + t['cobros_otros']
    # Una corrección sobre una pérdida cambia lo reconocido, no el efectivo.
    t['garantias_perdidas'] -= t.pop('ajustes_perdidas')
    t['ingreso'] = cobros - t['reintegros'] + t['ajustes'] + t['garantias_perdidas']
    t['en_caja'] = (
        cobros - t['reintegros'] + t['ajustes'] + t['ajustes_garantias']
        + t['garantias_cobradas'] - t['garantias_devueltas']
    )
    # Saldo acumulado que todavía hay que devolver (o dar por perdido) al fin del período:
    # en el libro todo lo de garantías ya viene con signo.
    t['garantias_a_devolver'] = sum((m.importe * m.signo for m in historial_garantias), CERO)
    return {k: str(v.quantize(caja.CENTAVO)) for k, v in t.items()}


def version_de(medico_id, tipo, desde, movimientos) -> str:
    """Opaca: detecta cambios sin permitir reconstruir importes."""
    base = f'{medico_id}|{tipo}|{desde.isoformat()}|' + ','.join(str(m.pk) for m in movimientos)
    return salted_hmac('turnos-m09c-resumen', base, algorithm='sha256').hexdigest()


def _posteriores(cierre: CierreCaja, del_periodo) -> list[dict]:
    """Lo que no estaba en la foto: movimientos tardíos del período y correcciones
    posteriores de movimientos incluidos. La foto no se toca."""
    from django.contrib.auth import get_user_model

    incluidos = set(cierre.movimiento_ids)
    extra = {m.pk: m for m in del_periodo if m.pk not in incluidos}
    frontera = set(incluidos) | set(extra)
    while frontera:
        nuevos = [
            m for m in MovimientoCaja.objects.filter(corrige_id__in=frontera)
            if m.pk not in incluidos and m.pk not in extra
        ]
        extra.update({m.pk: m for m in nuevos})
        frontera = {m.pk for m in nuevos}
    actores = {
        u.pk: (u.get_full_name() or u.get_username())
        for u in get_user_model().objects.filter(pk__in=[m.actor_usuario_id for m in extra.values()])
    }
    return [
        {
            'id': m.pk, 'tipo': m.tipo, 'importe': str(m.importe * m.signo),
            'fecha': m.fecha_operacion_local.isoformat(),
            'registrado_en': m.registrado_en.isoformat(), 'motivo': m.motivo,
            'actor': actores.get(m.actor_usuario_id, ''), 'corrige_id': m.corrige_id,
        }
        for m in sorted(extra.values(), key=lambda x: x.pk)
    ]


def _cierre_dict(cierre: CierreCaja, *, ver: bool) -> dict:
    data = {
        'id': cierre.pk, 'tipo': cierre.tipo, 'desde': cierre.desde.isoformat(),
        'hasta': cierre.hasta.isoformat(), 'cerrado_en': cierre.cerrado_en.isoformat(),
    }
    if ver:
        data['totales'] = cierre.totales
    return data


def resumen(user, medico_id, tipo: str, fecha: date) -> dict:
    medico, derechos = _medico_y_acceso(user, medico_id)
    desde, hasta = rango(tipo, fecha)
    movimientos = _movimientos(medico.pk, desde, hasta)
    garantias = _historial_garantias(medico.pk, hasta)
    _exigir_sedes(derechos, movimientos + garantias)
    cierre = CierreCaja.objects.filter(medico=medico, tipo=tipo, desde=desde).first()
    data = {
        'medico_id': medico.pk, 'tipo': tipo, 'desde': desde.isoformat(),
        'hasta': hasta.isoformat(), 'moneda': svc.MONEDA,
        'version': version_de(medico.pk, tipo, desde, movimientos),
        'puede_cerrar': derechos.cerrar and cierre is None and hasta <= hoy(),
        'cierre': _cierre_dict(cierre, ver=derechos.ver) if cierre else None,
    }
    if derechos.ver:
        data['totales'] = totales(movimientos, garantias)
        data['posteriores'] = _posteriores(cierre, movimientos) if cierre else []
    return data


def cierres(user, medico_id, limite: int = 60) -> list[dict]:
    medico, derechos = _medico_y_acceso(user, medico_id)
    salida = []
    for c in CierreCaja.objects.filter(medico=medico).order_by('-desde', 'tipo')[:limite]:
        if derechos.sedes and not set(c.sedes) <= derechos.sedes:
            continue
        salida.append(_cierre_dict(c, ver=derechos.ver))
    return salida


def cerrar(user, medico_id, tipo: str, fecha: date, version: str) -> tuple[dict, bool]:
    """Confirmación manual del resumen revisado. Devuelve ``(cierre, creado)``."""
    medico, derechos = _medico_y_acceso(user, medico_id)
    if not derechos.cerrar:
        raise _error('No tenés permiso para cerrar la caja.', 'sin_permiso', 403)
    desde, hasta = rango(tipo, fecha)
    if hasta > hoy():
        raise _error('Ese período todavía no terminó.', 'periodo_abierto', 400)
    with transaction.atomic():
        caja.bloquear_medico(medico.pk)  # el mismo cerrojo que los asientos
        medico, derechos = _medico_y_acceso(user, medico_id)  # permiso releído tras esperar
        if not derechos.cerrar:
            raise _error('No tenés permiso para cerrar la caja.', 'sin_permiso', 403)
        movimientos = _movimientos(medico.pk, desde, hasta)
        garantias = _historial_garantias(medico.pk, hasta)
        _exigir_sedes(derechos, movimientos + garantias)
        previo = CierreCaja.objects.filter(medico=medico, tipo=tipo, desde=desde).first()
        if previo is not None:
            if previo.version == version:
                return _cierre_dict(previo, ver=derechos.ver), False  # reintento
            raise _error('Ese período ya está cerrado.', 'ya_cerrado', 409)
        if version != version_de(medico.pk, tipo, desde, movimientos):
            raise _error(
                'Hubo movimientos nuevos. Volvé a revisar el resumen antes de cerrar.',
                'resumen_desactualizado', 409,
            )
        cierre = CierreCaja.objects.create(
            medico=medico, tipo=tipo, desde=desde, hasta=hasta, version=version,
            totales=totales(movimientos, garantias), movimiento_ids=[m.pk for m in movimientos],
            sedes=sorted({m.sede for m in movimientos}),
            cerrado_por_id=user.pk, cerrado_en=ret_mod.ahora(),
        )
        _auditar(user, cierre)
    return _cierre_dict(cierre, ver=derechos.ver), True


def _auditar(user, cierre) -> None:
    try:
        from auditoria.audit_service import log_event

        log_event(
            action='CAJA_CIERRE_REGISTRADO', actor=user, entity_type='movil.CierreCaja',
            entity_id=cierre.pk, entity_repr=f'Cierre {cierre.pk}',
            metadata={'medico_id': cierre.medico_id, 'tipo': cierre.tipo, 'desde': cierre.desde.isoformat()},
            module='movil',
        )
    except Exception:
        logger.exception('Fallo de auditoría del cierre %s', cierre.pk)
