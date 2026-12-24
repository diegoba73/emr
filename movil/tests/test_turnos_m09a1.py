"""TURNOS-M09a1: libro inmutable de movimientos y asiento de transferencias verificadas.

Sin UI ni endpoints nuevos. Datos ficticios. La concurrencia real está al final
(solo PostgreSQL; se salta en SQLite).
"""
from __future__ import annotations

import importlib
import threading
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.conf import settings as dj_settings
from django.db import IntegrityError, connection, models, transaction
from django.db.models.constants import OnConflict

from auditoria.models import AuditEvent
from movil import caja
from movil import reserva_online as svc
from movil.models import (
    AccionRetencion,
    LibroInmutableError,
    MovimientoCaja,
    PagoReservaTurno,
    RetencionTurnoCBU,
)
from movil.tests.test_turnos_m05 import (
    _at,
    _entorno,
    _img,
    _movil,
    _paciente,
    _reservar,
    _secretaria,
    _subir,
)
from pacientes.models import Paciente
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

MIGRACION = importlib.import_module('movil.migrations.0011_libro_movimientos_caja')


@pytest.fixture
def flag_on(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    return settings


def _en_revision(env, dni, hh=9):
    u, p = _paciente(dni)
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], hh))
    assert _subir(c, ret['id'], _img()).status_code == 201
    return p, ret['id']


def _confirmada(tag, *, ref='REF-0001', hh=9, verificador=None):
    env = _entorno(tag)
    p, rid = _en_revision(env, f'M09-{tag}', hh)
    r = svc.confirmar(verificador or env['user'], rid, ref)
    assert r.aplicada and not r.conflicto
    return env, p, RetencionTurnoCBU.objects.get(pk=rid)


def _sin_asiento(monkeypatch):
    """Simula una confirmación anterior a M09a1 (sin libro)."""
    monkeypatch.setattr(caja, 'registrar_cobro_transferencia', lambda ret, **kw: SimpleNamespace(pk=None))


def _backfill():
    MIGRACION.backfill_transferencias(django_apps, SimpleNamespace(connection=connection))


def _mov_caja(medico, clave='CAJA-1', importe='100.00', tipo='COBRO_CAJA', **extra):
    datos = dict(
        clave_origen=clave, tipo=tipo, medio='EFECTIVO', importe=importe, medico_id=medico.pk,
        origen='CAJA', fecha_operacion=svc.ret_mod.ahora(), sede='CEHTA', sede_certeza='CONFIRMADA',
    )
    datos.update(extra)
    with transaction.atomic():
        return caja.registrar_movimiento(**datos)


def _fijar_hora(monkeypatch, momento):
    monkeypatch.setattr(svc.ret_mod, 'ahora', lambda: momento)


# ============================================================ asiento automático

@pytest.mark.django_db
def test_comprobante_no_asienta_y_confirmacion_asienta_una_vez(flag_on, django_capture_on_commit_callbacks):
    env = _entorno('A1')
    p, rid = _en_revision(env, 'M09-A1')
    assert not MovimientoCaja.objects.exists()  # la subida del comprobante no asienta
    with django_capture_on_commit_callbacks(execute=True):  # la auditoría persiste post-commit
        svc.confirmar(env['user'], rid, 'REF-A1')
    ret = RetencionTurnoCBU.objects.get(pk=rid)
    mov = MovimientoCaja.objects.get()
    assert mov.tipo == 'COBRO_TRANSFERENCIA' and mov.signo == 1 and mov.medio == 'TRANSFERENCIA'
    assert mov.importe == Decimal('10000.00') and mov.moneda == 'ARS'
    assert mov.medico_id == env['medico'].pk and mov.retencion_id == rid
    assert mov.paciente_id_origen == p.pk and mov.turno_id_origen == ret.turno_id
    assert mov.pago_id_origen == ret.pago_id and mov.recurso_id_origen == env['recurso'].pk
    assert mov.sede == 'CEHTA' and mov.sede_certeza == 'CONFIRMADA'
    assert mov.actor_usuario_id == env['user'].pk and mov.origen == 'RETENCION_CBU'
    assert mov.fecha_operacion == ret.verificado_en
    assert mov.fecha_operacion_local == caja.fecha_local_ba(ret.verificado_en)
    assert mov.clave_origen == f'TRF-CBU-RET-{rid}'
    ev = AuditEvent.objects.get(action='CAJA_MOVIMIENTO_REGISTRADO')
    texto = str(ev.metadata) + str(ev.entity_repr)
    for prohibido in ('10000', ret.cbu, 'REF-A1', p.dni, p.apellido):
        assert prohibido not in texto
    conf = AuditEvent.objects.get(action='RESERVA_CBU_CONFIRMADA')
    assert conf.metadata['movimiento_caja_id'] == mov.pk


@pytest.mark.django_db
def test_reintentos_equivalentes_no_duplican(flag_on, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        env, p, ret = _confirmada('A2', ref='REF-A2')
        r = svc.confirmar(env['user'], ret.pk, 'ref a2')
        assert r.aplicada is False
        with transaction.atomic():
            again = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
    assert MovimientoCaja.objects.count() == 1 and again.pk == MovimientoCaja.objects.get().pk
    assert AuditEvent.objects.filter(action='CAJA_MOVIMIENTO_REGISTRADO').count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize('falla', [caja.LibroCajaError('x'), RuntimeError('db')])
def test_rollback_total_si_falla_el_libro(flag_on, monkeypatch, falla):
    env = _entorno('RB')
    p, rid = _en_revision(env, 'M09-RB')

    def romper(ret, **kw):
        raise falla

    monkeypatch.setattr(caja, 'registrar_cobro_transferencia', romper)
    if isinstance(falla, caja.LibroCajaError):
        with pytest.raises(svc.ReservaError) as exc:
            svc.confirmar(env['user'], rid, 'REF-RB')
        assert exc.value.code == 'registro_caja'
        assert 'Libro' not in str(exc.value) and 'Error' not in str(exc.value)
    else:
        with pytest.raises(RuntimeError):
            svc.confirmar(env['user'], rid, 'REF-RB')
    ret = RetencionTurnoCBU.objects.get(pk=rid)
    assert ret.estado == 'EN_REVISION' and ret.turno_id is None and ret.pago_id is None
    assert ret.referencia_clave == ''
    assert not Turno.objects.filter(paciente=p).exists()
    assert not PagoReservaTurno.objects.filter(paciente=p).exists()
    assert not MovimientoCaja.objects.exists()
    assert not AccionRetencion.objects.filter(retencion_id=rid, tipo='CONFIRMACION').exists()
    monkeypatch.undo()
    assert svc.confirmar(env['user'], rid, 'REF-RB').aplicada
    assert MovimientoCaja.objects.filter(retencion_id=rid).count() == 1


@pytest.mark.django_db
def test_pago_suelto_o_inconsistente_no_justifica_asiento(flag_on, monkeypatch):
    _sin_asiento(monkeypatch)
    env, p, ret = _confirmada('PS')
    monkeypatch.undo()
    PagoReservaTurno.objects.filter(pk=ret.pago_id).update(monto=Decimal('1.00'))
    with transaction.atomic(), pytest.raises(caja.LibroCajaError):
        caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
    PagoReservaTurno.objects.create(
        paciente=p, tipo='CONSULTA', estado='PAGADO', medio='TRANSFERENCIA', monto=Decimal('5.00'),
    )
    _backfill()
    assert not MovimientoCaja.objects.exists()


# ============================================================ importes y fechas

@pytest.mark.parametrize('valor', [
    0, -1, '0.00', '-5', '10.001', 10.5, True, None, 'abc', 'NaN', 'Infinity', '1e12', '',
])
def test_importes_invalidos(valor):
    with pytest.raises(caja.LibroCajaError):
        caja.importe_valido(valor)


@pytest.mark.parametrize('valor,esperado', [
    ('10.5', '10.50'), (10, '10.00'), (Decimal('10.000'), '10.00'), ('0.01', '0.01'),
])
def test_importes_validos_exactos(valor, esperado):
    assert caja.importe_valido(valor) == Decimal(esperado)


def test_fecha_local_buenos_aires():
    assert caja.fecha_local_ba(datetime(2026, 12, 23, 1, 30, tzinfo=dt_timezone.utc)) == date(2026, 12, 22)
    with pytest.raises(caja.LibroCajaError):
        caja.fecha_local_ba(datetime(2026, 12, 23, 1, 30))


@pytest.mark.django_db
def test_restricciones_de_base(flag_on):
    env = _entorno('DB')
    base = dict(
        huella='x', medio='EFECTIVO', origen='CAJA', moneda='ARS', medico=env['medico'],
        sede='CEHTA', sede_certeza='CONFIRMADA', fecha_operacion=svc.ret_mod.ahora(),
        fecha_operacion_local=date(2026, 12, 22), registrado_en=svc.ret_mod.ahora(),
    )
    valido = MovimientoCaja.objects.create(clave_origen='D0', tipo='COBRO_CAJA', signo=1,
                                           importe=Decimal('1'), **base)
    casos = [
        dict(clave_origen='D1', tipo='COBRO_CAJA', signo=1, importe=Decimal('0')),
        dict(clave_origen='D2', tipo='COBRO_CAJA', signo=-1, importe=Decimal('1')),
        dict(clave_origen='D3', tipo='PERDIDA', signo=1, importe=Decimal('1')),
        dict(clave_origen='D4', tipo='COBRO_CAJA', signo=1, importe=Decimal('1'), moneda='USD'),
        dict(clave_origen='D5', tipo='AJUSTE_POSITIVO', signo=1, importe=Decimal('1'),
             origen='CORRECCION', motivo='Sin vínculo'),
        dict(clave_origen='D6', tipo='COBRO_CAJA', signo=1, importe=Decimal('1'), sede=''),
        dict(clave_origen='D7', tipo='COBRO_TRANSFERENCIA', signo=1, importe=Decimal('1'),
             medio='TRANSFERENCIA', origen='RETENCION_CBU'),
        # Circuito por tipo (mov_caja_origen_por_tipo).
        dict(clave_origen='D8', tipo='COBRO_CAJA', signo=1, importe=Decimal('1'), origen='CORRECCION'),
        dict(clave_origen='D9', tipo='COBRO_CAJA', signo=1, importe=Decimal('1'), origen='CORRECCION',
             corrige=valido, motivo='Simula un cobro'),
        dict(clave_origen='D10', tipo='GARANTIA_COBRADA', signo=1, importe=Decimal('1'),
             corrige=valido, motivo='Simula garantía'),
        dict(clave_origen='D11', tipo='AJUSTE_NEGATIVO', signo=-1, importe=Decimal('1'),
             corrige=valido, motivo='Origen de caja'),
        dict(clave_origen='D12', tipo='PERDIDA', signo=-1, importe=Decimal('1'), origen='RETENCION_CBU'),
    ]
    for caso in casos:
        with pytest.raises(IntegrityError), transaction.atomic():
            MovimientoCaja.objects.create(**{**base, **caso})
    assert list(MovimientoCaja.objects.values_list('pk', flat=True)) == [valido.pk]


# ============================================================ inmutabilidad

@pytest.mark.django_db
def test_inmutable_frente_a_orm(flag_on):
    env, p, ret = _confirmada('IN')
    mov = MovimientoCaja.objects.get()
    mov.importe = Decimal('1.00')
    with pytest.raises(LibroInmutableError):
        mov.save()
    with pytest.raises(LibroInmutableError):
        mov.delete()
    qs = MovimientoCaja.objects.filter(pk=mov.pk)
    for op in (
        lambda: qs.update(importe=Decimal('1.00')),
        lambda: qs.delete(),
        lambda: MovimientoCaja.objects.bulk_update([mov], ['importe']),
        lambda: MovimientoCaja._base_manager.filter(pk=mov.pk).update(medico=None),
        lambda: MovimientoCaja.objects.update_or_create(pk=mov.pk, defaults={'motivo': 'x'}),
    ):
        with pytest.raises(LibroInmutableError):
            op()
    # Upsert (INSERT ... ON CONFLICT DO UPDATE) por cualquier manager/QuerySet y campo único.
    gestores = (
        MovimientoCaja.objects, MovimientoCaja._base_manager, MovimientoCaja._default_manager,
        MovimientoCaja.objects.all(), MovimientoCaja.objects.filter(pk=mov.pk),
        env['medico'].movimientos_caja,
    )
    for gestor in gestores:
        for unico in (['pk'], ['clave_origen']):
            falso = MovimientoCaja.objects.get(pk=mov.pk)
            falso.importe = Decimal('1.00')
            with pytest.raises(LibroInmutableError), transaction.atomic():
                gestor.bulk_create([falso], update_conflicts=True, unique_fields=unico,
                                   update_fields=['importe'])
            with pytest.raises(LibroInmutableError), transaction.atomic():
                gestor.bulk_create([falso], None, False, True, ['importe'], unico)  # posicional
    with pytest.raises(LibroInmutableError), transaction.atomic():
        MovimientoCaja.objects.all()._insert(
            [mov], fields=[MovimientoCaja._meta.get_field('importe')],
            on_conflict=OnConflict.UPDATE,
            update_fields=[MovimientoCaja._meta.get_field('importe')],
            unique_fields=[MovimientoCaja._meta.pk],
        )
    with pytest.raises(models.ProtectedError):
        env['medico'].delete()
    fresco = MovimientoCaja.objects.get(pk=mov.pk)
    assert fresco.importe == Decimal('10000.00') and fresco.medico_id == env['medico'].pk
    # Sin FK a Paciente ni a usuarios: la fusión y la baja de usuarios no lo alcanzan.
    destinos = {f.related_model for f in MovimientoCaja._meta.get_fields() if f.is_relation and f.many_to_one}
    assert Paciente not in destinos
    assert django_apps.get_model(dj_settings.AUTH_USER_MODEL) not in destinos


@pytest.mark.django_db
def test_clave_reutilizada_con_otros_datos_falla(flag_on):
    env = _entorno('CL')
    mov, creado = _mov_caja(env['medico'])
    assert creado
    with transaction.atomic():
        mismo, creado2 = caja.registrar_movimiento(
            clave_origen='CAJA-1', tipo='COBRO_CAJA', medio='EFECTIVO', importe='100.00',
            medico_id=env['medico'].pk, origen='CAJA', fecha_operacion=mov.fecha_operacion,
            sede='CEHTA', sede_certeza='CONFIRMADA',
        )
    assert mismo.pk == mov.pk and creado2 is False
    with pytest.raises(caja.ClaveReutilizadaError):
        _mov_caja(env['medico'], importe='200.00')
    with pytest.raises(caja.ClaveReutilizadaError):
        _mov_caja(env['medico'], tipo='PERDIDA')
    assert MovimientoCaja.objects.count() == 1


@pytest.mark.django_db
def test_correccion_es_asiento_nuevo_vinculado_y_motivado(flag_on):
    env, p, ret = _confirmada('CO')
    original = MovimientoCaja.objects.get()
    corr = caja.registrar_correccion(
        original, tipo='AJUSTE_NEGATIVO', importe='500.00', motivo='Error de carga del importe',
        clave_origen='CORR-1', actor=env['user'],
    )
    assert corr.pk != original.pk and corr.corrige_id == original.pk and corr.signo == -1
    assert corr.origen == 'CORRECCION' and corr.motivo == 'Error de carga del importe'
    assert MovimientoCaja.objects.get(pk=original.pk).importe == Decimal('10000.00')
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('9500.00')
    with pytest.raises(caja.LibroCajaError):
        caja.registrar_correccion(original, tipo='AJUSTE_NEGATIVO', importe='1.00', motivo='',
                                  clave_origen='CORR-2')
    with pytest.raises(caja.LibroCajaError):
        _mov_caja(env['medico'], clave='AJ-SUELTO', tipo='AJUSTE_POSITIVO', motivo='sin vínculo')
    assert MovimientoCaja.objects.count() == 2


# ============================================================ identidad estable (revisión)

T_ANTES = datetime(2026, 12, 23, 2, 59, 50, tzinfo=dt_timezone.utc)  # 22/12 23:59:50 en BA
T_DESPUES = datetime(2026, 12, 23, 3, 0, 5, tzinfo=dt_timezone.utc)  # 23/12 00:00:05 en BA


def _corregir(original, actor, **extra):
    datos = dict(tipo='AJUSTE_NEGATIVO', importe='500.00', motivo='Error de carga del importe',
                 clave_origen='CORR-ID')
    datos.update(extra)
    return caja.registrar_correccion(original, actor=actor, **datos)


@pytest.mark.django_db
def test_correccion_reintento_devuelve_el_primero_aunque_cruce_medianoche(
    flag_on, monkeypatch, django_capture_on_commit_callbacks,
):
    env, p, ret = _confirmada('ID1')
    original = MovimientoCaja.objects.get()
    with django_capture_on_commit_callbacks(execute=True):
        _fijar_hora(monkeypatch, T_ANTES)
        primero = _corregir(original, env['user'])
        _fijar_hora(monkeypatch, T_DESPUES)  # 15 s después, otro día local
        again = _corregir(original, env['user'], motivo='  Error de carga   del importe ')
    assert again.pk == primero.pk
    fresco = MovimientoCaja.objects.get(pk=primero.pk)
    assert fresco.fecha_operacion == T_ANTES and fresco.fecha_operacion_local == date(2026, 12, 22)
    assert MovimientoCaja.objects.filter(corrige=original).count() == 1
    eventos = AuditEvent.objects.filter(action='CAJA_MOVIMIENTO_REGISTRADO')
    assert eventos.count() == 1
    texto = str(eventos.get().metadata) + str(eventos.get().entity_repr)
    for prohibido in ('Error de carga', '500', p.dni, p.apellido):
        assert prohibido not in texto


@pytest.mark.django_db
@pytest.mark.parametrize('cambio', [
    dict(motivo='Otro motivo distinto'), dict(importe='500.01'), dict(tipo='AJUSTE_POSITIVO'),
    'actor', 'original',
])
def test_correccion_misma_clave_con_diferencia_material_falla(flag_on, monkeypatch, cambio):
    env, p, ret = _confirmada('ID2')
    original = MovimientoCaja.objects.get()
    _fijar_hora(monkeypatch, T_ANTES)  # misma hora: solo cambia el dato material
    primero = _corregir(original, env['user'])
    actor, base, extra = env['user'], original, {}
    if cambio == 'actor':
        actor = _secretaria('sec-id2', env['medico'], sedes=['CEHTA'])
    elif cambio == 'original':
        base = primero
    else:
        extra = cambio
    with pytest.raises(caja.ClaveReutilizadaError) as exc:
        _corregir(base, actor, **extra)
    assert 'Otro motivo' not in str(exc.value) and 'Error de carga' not in str(exc.value)
    assert MovimientoCaja.objects.count() == 2
    assert MovimientoCaja.objects.get(pk=primero.pk).motivo == 'Error de carga del importe'


@pytest.mark.django_db
@pytest.mark.parametrize('cambio', [
    dict(sede='ICPL'), dict(sede_certeza='INFERIDA'), dict(medio='OTRO'), dict(paciente_id_origen=999),
    dict(turno_id_origen=998), dict(recurso_id_origen=997), dict(pago_id_origen=996),
    dict(motivo='Otro detalle'), dict(importe='100.01'), dict(tipo='GARANTIA_COBRADA'),
    'actor', 'fecha', 'medico',
])
def test_movimiento_misma_clave_exige_identidad_completa(flag_on, cambio):
    env = _entorno('ID3')
    fecha = datetime(2026, 12, 20, 15, 0, tzinfo=dt_timezone.utc)
    base = dict(fecha_operacion=fecha, paciente_id_origen=1, turno_id_origen=2, recurso_id_origen=3,
                pago_id_origen=4, motivo='Cobro de consulta', actor=env['user'])
    mov, creado = _mov_caja(env['medico'], **base)
    mismo, creado2 = _mov_caja(env['medico'], **dict(base, motivo=' Cobro  de consulta '))
    assert creado and creado2 is False and mismo.pk == mov.pk and mismo.fecha_operacion == fecha
    medico = env['medico']
    if cambio == 'actor':
        base['actor'] = _secretaria('sec-id3', env['medico'], sedes=['CEHTA'])
    elif cambio == 'fecha':
        base['fecha_operacion'] = fecha + timedelta(minutes=1)
    elif cambio == 'medico':
        medico = _entorno('ID3B')['medico']
    else:
        base.update(cambio)
    with pytest.raises(caja.ClaveReutilizadaError):
        _mov_caja(medico, **base)
    assert MovimientoCaja.objects.count() == 1
    assert MovimientoCaja.objects.get().sede == 'CEHTA'


@pytest.mark.django_db
def test_movimiento_sin_fecha_suministrada_conserva_la_del_primer_intento(flag_on, monkeypatch):
    env = _entorno('ID4')
    _fijar_hora(monkeypatch, T_ANTES)
    mov, _ = _mov_caja(env['medico'], fecha_operacion=None)
    _fijar_hora(monkeypatch, T_DESPUES)
    again, creado = _mov_caja(env['medico'], fecha_operacion=None)
    assert again.pk == mov.pk and creado is False
    assert again.fecha_operacion == T_ANTES and again.fecha_operacion_local == date(2026, 12, 22)
    # Una fecha histórica suministrada es otra operación (no se confunde con la generada).
    with pytest.raises(caja.ClaveReutilizadaError):
        _mov_caja(env['medico'], fecha_operacion=T_ANTES)


# ============================================================ circuitos por tipo (revisión)

@pytest.mark.django_db
@pytest.mark.parametrize('tipo', [
    'COBRO_CAJA', 'COBRO_TRANSFERENCIA', 'GARANTIA_COBRADA', 'DEVOLUCION_COBRO',
    'DEVOLUCION_GARANTIA', 'PERDIDA', 'INEXISTENTE',
])
def test_correccion_solo_admite_ajustes(flag_on, tipo):
    env, p, ret = _confirmada('T4')
    original = MovimientoCaja.objects.get()
    with pytest.raises(caja.LibroCajaError):
        _corregir(original, env['user'], tipo=tipo)
    assert MovimientoCaja.objects.count() == 1
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('10000.00')


@pytest.mark.django_db
def test_registrar_movimiento_no_simula_transferencias_ni_correcciones(flag_on):
    env, p, ret = _confirmada('T4M')
    original = MovimientoCaja.objects.get()
    casos = [
        dict(corrige=original, motivo='Corrección encubierta'),
        dict(tipo='AJUSTE_POSITIVO', corrige=original, origen='CORRECCION', motivo='Ajuste por fuera'),
        dict(tipo='AJUSTE_NEGATIVO', motivo='Sin vínculo'),
        dict(tipo='COBRO_TRANSFERENCIA', medio='TRANSFERENCIA', retencion=ret, origen='RETENCION_CBU'),
        dict(tipo='COBRO_TRANSFERENCIA', medio='TRANSFERENCIA'),
        dict(medio='TRANSFERENCIA'),
        dict(origen='CORRECCION'),
        dict(origen='RETENCION_CBU'),
        dict(origen='BACKFILL_M09A1'),
        dict(retencion=ret),
        dict(tipo='GARANTIA_COBRADA', retencion=ret),
        dict(tipo='DEVOLUCION_COBRO', corrige=original, motivo='Devolución encubierta'),
        dict(medio='CHEQUE'),
    ]
    for i, caso in enumerate(casos):
        with pytest.raises(caja.LibroCajaError):
            _mov_caja(env['medico'], clave=f'SIM-{i}', **caso)
    assert MovimientoCaja.objects.count() == 1


@pytest.mark.django_db
def test_correccion_usa_el_original_persistido(flag_on):
    env, p, ret = _confirmada('T4P')
    otro = _entorno('T4Q')
    original = MovimientoCaja.objects.get()
    manipulado = MovimientoCaja.objects.get(pk=original.pk)
    manipulado.medico_id = otro['medico'].pk
    manipulado.medio = 'EFECTIVO'
    manipulado.sede, manipulado.sede_certeza = 'ICPL', 'INFERIDA'
    manipulado.retencion_id = None
    manipulado.paciente_id_origen = 12345
    corr = _corregir(manipulado, env['user'])
    assert corr.medico_id == env['medico'].pk and corr.medio == 'TRANSFERENCIA'
    assert corr.sede == 'CEHTA' and corr.sede_certeza == 'CONFIRMADA'
    assert corr.retencion_id == ret.pk and corr.paciente_id_origen == p.pk
    assert corr.corrige_id == original.pk
    assert caja.saldo_profesional(otro['medico'].pk) == Decimal('0.00')
    for invalido in (MovimientoCaja(medico=env['medico']), SimpleNamespace(pk=10**9), None):
        with pytest.raises(caja.LibroCajaError):
            _corregir(invalido, env['user'], clave_origen='CORR-X')
    assert MovimientoCaja.objects.count() == 2


# ============================================================ pago y turno original (revisión)

def _otro_turno(env, p, hh=11):
    return Turno.objects.create(
        paciente=p, medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=_at(env['dia'], hh), fecha_hora_fin=_at(env['dia'], hh, 30),
        estado='CONFIRMADO', modalidad_cobertura='PARTICULAR',
    )


@pytest.mark.django_db
@pytest.mark.parametrize('dano', ['pago_otro_turno', 'pago_sin_turno', 'turno_otro_medico', 'turno_otro_titular'])
def test_transferencia_exige_pago_y_turno_original_coherentes(flag_on, monkeypatch, dano):
    _sin_asiento(monkeypatch)
    env, p, ret = _confirmada('T6')
    monkeypatch.undo()
    if dano == 'pago_otro_turno':  # otra cita del mismo paciente, mismo importe
        PagoReservaTurno.objects.filter(pk=ret.pago_id).update(turno=_otro_turno(env, p))
    elif dano == 'pago_sin_turno':
        PagoReservaTurno.objects.filter(pk=ret.pago_id).update(turno=None)
    elif dano == 'turno_otro_medico':
        Turno.objects.filter(pk=ret.turno_id).update(medico=_entorno('T6B')['medico'])
    else:
        Turno.objects.filter(pk=ret.turno_id).update(paciente=_paciente('M09-T6X')[1])
    with transaction.atomic(), pytest.raises(caja.LibroCajaError):
        caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
    _backfill()  # sin inferir ingreso ante datos incongruentes
    assert not MovimientoCaja.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize('dano', ['otro_pago', 'otra_fecha', 'titular_vigente_distinto'])
def test_asiento_previo_debe_ser_la_operacion_original(flag_on, dano):
    env, p, ret = _confirmada('T6P')
    mov = MovimientoCaja.objects.get()
    if dano == 'otro_pago':
        nuevo = PagoReservaTurno.objects.create(
            paciente=p, turno_id=ret.turno_id, tipo='CONSULTA', estado='PAGADO',
            medio='TRANSFERENCIA', monto=ret.importe,
        )
        RetencionTurnoCBU.objects.filter(pk=ret.pk).update(pago=nuevo)
    elif dano == 'otra_fecha':
        RetencionTurnoCBU.objects.filter(pk=ret.pk).update(verificado_en=ret.verificado_en + timedelta(days=1))
    else:  # otro titular que sigue existiendo: no es una fusión
        _, otro = _paciente('M09-T6PX')
        RetencionTurnoCBU.objects.filter(pk=ret.pk).update(paciente=otro)
        PagoReservaTurno.objects.filter(pk=ret.pago_id).update(paciente=otro)
        Turno.objects.filter(pk=ret.turno_id).update(paciente=otro)
    with transaction.atomic(), pytest.raises(caja.ClaveReutilizadaError):
        caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
    assert list(MovimientoCaja.objects.values_list('pk', flat=True)) == [mov.pk]


@pytest.mark.django_db
def test_reintento_por_otro_verificador_no_duplica_ni_reatribuye(flag_on):
    env, p, ret = _confirmada('T6V', ref='REF-T6V')
    sec = _secretaria('sec-t6v', env['medico'], sedes=['CEHTA'])
    mov = MovimientoCaja.objects.get()
    assert svc.confirmar(sec, ret.pk, 'ref t6v').aplicada is False
    with transaction.atomic():
        again = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk), actor=sec)
    fresco = MovimientoCaja.objects.get()
    assert again.pk == mov.pk == fresco.pk and fresco.actor_usuario_id == env['user'].pk
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).verificado_por_id == env['user'].pk


@pytest.mark.django_db
def test_asiento_tardio_infiere_sede_y_conserva_verificador(flag_on, monkeypatch):
    _sin_asiento(monkeypatch)
    env, p, ret = _confirmada('T6T')
    monkeypatch.undo()
    Recurso.objects.filter(pk=env['recurso'].pk).update(ubicacion='ICPL')
    sec = _secretaria('sec-t6t', env['medico'], sedes=['CEHTA'])
    with transaction.atomic():
        mov = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk), actor=sec)
    assert mov.sede == 'ICPL' and mov.sede_certeza == 'INFERIDA'
    assert mov.actor_usuario_id == env['user'].pk and mov.fecha_operacion == ret.verificado_en
    assert mov.pago_id_origen == ret.pago_id and mov.turno_id_origen == ret.turno_id


@pytest.mark.django_db
def test_transferencia_usa_la_retencion_persistida(flag_on, monkeypatch):
    _sin_asiento(monkeypatch)
    env, p, ret = _confirmada('T6I')
    monkeypatch.undo()
    inst = RetencionTurnoCBU.objects.get(pk=ret.pk)
    inst.importe = Decimal('1.00')
    inst.medico_id = _entorno('T6J')['medico'].pk
    with transaction.atomic():
        mov = caja.registrar_cobro_transferencia(inst)
    assert mov.importe == Decimal('10000.00') and mov.medico_id == env['medico'].pk


# ============================================================ reprogramación y sede

@pytest.mark.django_db
def test_reprogramar_no_duplica_ni_cambia_duenio(flag_on):
    env, p, ret = _confirmada('RP')
    original_id = ret.turno_id
    viejo = Turno.objects.get(pk=original_id)
    nuevo = Turno.objects.create(
        paciente=p, medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=_at(env['dia'], 11), fecha_hora_fin=_at(env['dia'], 11, 30),
        estado='CONFIRMADO', modalidad_cobertura='PARTICULAR',
    )
    HistorialReprogramacionTurno.objects.create(turno_anterior=viejo, turno_nuevo=nuevo, motivo='Pedido')
    Turno.objects.filter(pk=original_id).update(estado='CANCELADO')
    with transaction.atomic():
        mov = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
    _backfill()
    assert MovimientoCaja.objects.count() == 1
    assert mov.turno_id_origen == original_id and mov.medico_id == env['medico'].pk
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('10000.00')
    # Reagendar no traslada pago ni retención al turno nuevo.
    assert PagoReservaTurno.objects.get(pk=ret.pago_id).turno_id == original_id
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).turno_id == original_id
    assert mov.pago_id_origen == ret.pago_id


@pytest.mark.django_db
def test_sede_registrada_al_confirmar_no_cambia_si_se_mueve_el_recurso(flag_on):
    env, p, ret = _confirmada('SD')
    Recurso.objects.filter(pk=env['recurso'].pk).update(ubicacion='ICPL')
    mov = MovimientoCaja.objects.get()
    assert mov.sede == 'CEHTA' and mov.sede_certeza == 'CONFIRMADA'


# ============================================================ backfill

@pytest.mark.django_db
def test_backfill_idempotente_historico_y_sede_inferida(flag_on, monkeypatch):
    _sin_asiento(monkeypatch)
    env1, p1, r1 = _confirmada('B1', ref='REF-B1')
    env2, p2, r2 = _confirmada('B2', ref='REF-B2')
    env3, p3, r3 = _confirmada('B3', ref='REF-B3')
    env4, p4, r4 = _confirmada('B4', ref='REF-B4')
    env5 = _entorno('B5')
    _en_revision(env5, 'M09-B5')  # no cobrada: nunca se asienta
    monkeypatch.undo()
    assert not MovimientoCaja.objects.exists()
    historico = datetime(2026, 10, 15, 2, 0, tzinfo=dt_timezone.utc)  # 14/10 en BA
    RetencionTurnoCBU.objects.filter(pk=r1.pk).update(verificado_en=historico, verificado_por=None)
    Recurso.objects.filter(pk=env2['recurso'].pk).update(ubicacion='ICPL')
    Recurso.objects.filter(pk=env3['recurso'].pk).update(ubicacion='')
    PagoReservaTurno.objects.filter(pk=r4.pago_id).update(estado='ANULADO')

    _backfill()
    _backfill()

    assert MovimientoCaja.objects.count() == 3
    m1 = MovimientoCaja.objects.get(retencion_id=r1.pk)
    assert m1.fecha_operacion == historico and m1.fecha_operacion_local == date(2026, 10, 14)
    assert m1.actor_usuario_id is None and m1.origen == 'BACKFILL_M09A1'
    assert m1.turno_id_origen == r1.turno_id and m1.importe == Decimal('10000.00')
    assert m1.pago_id_origen == r1.pago_id and m1.recurso_id_origen == r1.recurso_id
    assert m1.huella == caja.calcular_huella(
        clave_origen=m1.clave_origen, tipo=m1.tipo, medio=m1.medio, importe=m1.importe,
        origen='BACKFILL_M09A1', medico_id=m1.medico_id, paciente_id_origen=m1.paciente_id_origen,
        turno_id_origen=m1.turno_id_origen, recurso_id_origen=r1.recurso_id,
        pago_id_origen=r1.pago_id, retencion_id=r1.pk, corrige_id=None, sede=m1.sede,
        sede_certeza=m1.sede_certeza, motivo='', actor_usuario_id=None,
        fecha_operacion=historico,
    )
    m2 = MovimientoCaja.objects.get(retencion_id=r2.pk)
    assert m2.sede == 'ICPL' and m2.sede_certeza == 'INFERIDA'
    m3 = MovimientoCaja.objects.get(retencion_id=r3.pk)
    assert m3.sede == '' and m3.sede_certeza == 'PENDIENTE'
    assert not MovimientoCaja.objects.filter(retencion_id=r4.pk).exists()
    # El asiento vivo posterior reconoce el del backfill (sin duplicar).
    with transaction.atomic():
        again = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=r2.pk))
    assert again.pk == m2.pk and MovimientoCaja.objects.count() == 3


# ============================================================ fusión de pacientes

@pytest.mark.django_db
@pytest.mark.parametrize('con_pago', [True, False])
def test_fusion_de_pacientes_conserva_historico(flag_on, con_pago):
    from pacientes.fusion import ejecutar_fusion

    if con_pago:
        env, dup, ret = _confirmada('FU1')
    else:
        env = _entorno('FU0')
        dup, rid = _en_revision(env, 'M09-FU0')
        ret = RetencionTurnoCBU.objects.get(pk=rid)
    conservar = Paciente.objects.create(nombre='Otro', apellido='Ficticio', dni=f'FUS-{int(con_pago)}')
    ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=dup.pk)
    assert not Paciente.objects.filter(pk=dup.pk).exists()
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).paciente_id == conservar.pk
    if con_pago:
        mov = MovimientoCaja.objects.get()
        assert mov.paciente_id_origen == dup.pk  # dato histórico intacto
        assert caja.titular_actual_id(mov) == conservar.pk  # titular vigente por la retención
        with transaction.atomic():
            again = caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk))
        assert again.pk == mov.pk and MovimientoCaja.objects.count() == 1
    else:
        assert not MovimientoCaja.objects.exists()


# ============================================================ PostgreSQL: concurrencia

def _en_paralelo(funciones):
    barrera = threading.Barrier(len(funciones))
    resultados = [None] * len(funciones)
    errores = []

    def correr(i, fn):
        from django.db import connection as conn

        try:
            barrera.wait(timeout=10)
            resultados[i] = fn()
        except svc.ReservaError as exc:
            resultados[i] = exc.code
        except BaseException as exc:  # noqa: BLE001 - se re-afirma abajo
            errores.append((i, repr(exc)))
        finally:
            conn.close()

    hilos = [threading.Thread(target=correr, args=(i, fn)) for i, fn in enumerate(funciones)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert not any(h.is_alive() for h in hilos), 'hilos colgados'
    assert errores == [], errores
    return resultados


def _resultado(r):
    return ('ok', r.aplicada) if isinstance(r, svc.ResultadoConfirmacion) else r


pg = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Requiere PostgreSQL (select_for_update real).'),
]


@pg[0]
@pg[1]
@pytest.mark.parametrize('refs', [('CPG-1', 'cpg 1'), ('CPG-1', 'CPG-2')])
def test_pg_aprobaciones_concurrentes_un_solo_asiento(settings, refs):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    # Referencias válidas (clave canónica >= 4): la prueba ejercita la carrera, no la validación.
    assert len(svc.clave_referencia(svc.normalizar_referencia(refs[1]))) >= 4
    tag = f'PGA{refs[1][-1]}'
    env = _entorno(tag)
    sec = _secretaria(f'sec-{tag}', env['medico'], sedes=['CEHTA'])
    p, rid = _en_revision(env, f'M09-{tag}')
    res = _en_paralelo([
        lambda: svc.confirmar(env['user'], rid, refs[0]),
        lambda: svc.confirmar(sec, rid, refs[1]),
    ])
    res = sorted(map(_resultado, res), key=str)
    if refs[1] == 'cpg 1':  # misma clave canónica: la segunda es un reintento idempotente
        assert res == [('ok', False), ('ok', True)], res
    else:
        assert res == [('ok', True), 'estado_invalido'], res
    ret = RetencionTurnoCBU.objects.get(pk=rid)
    assert ret.estado == 'CONFIRMADA'
    mov = MovimientoCaja.objects.get(retencion_id=rid)
    assert mov.pago_id_origen == ret.pago_id and mov.turno_id_origen == ret.turno_id
    assert mov.actor_usuario_id == ret.verificado_por_id  # sin reatribuir al segundo verificador
    assert PagoReservaTurno.objects.filter(paciente=p).count() == 1
    assert AccionRetencion.objects.filter(retencion=ret, tipo='CONFIRMACION').count() == 1


@pg[0]
@pg[1]
def test_pg_dos_retenciones_mismo_medico_en_paralelo(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env = _entorno('PGM')
    sec = _secretaria('sec-pgm', env['medico'], sedes=['CEHTA'])
    _, r1 = _en_revision(env, 'M09-PGM1', 9)
    _, r2 = _en_revision(env, 'M09-PGM2', 10)
    res = _en_paralelo([
        lambda: svc.confirmar(env['user'], r1, 'PGM-1'),
        lambda: svc.confirmar(sec, r2, 'PGM-2'),
    ])
    assert list(map(_resultado, res)) == [('ok', True), ('ok', True)], res
    assert MovimientoCaja.objects.filter(medico=env['medico']).count() == 2
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('20000.00')


@pg[0]
@pg[1]
def test_pg_reintentos_concurrentes_del_asiento(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env, p, ret = _confirmada('PGR')

    def reintentar():
        with transaction.atomic():
            return caja.registrar_cobro_transferencia(RetencionTurnoCBU.objects.get(pk=ret.pk)).pk

    res = _en_paralelo([reintentar, reintentar])
    assert res[0] == res[1] and MovimientoCaja.objects.count() == 1


@pg[0]
@pg[1]
def test_pg_confirmacion_con_reasignacion_de_secretaria_concurrente(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    from movil.models import AsignacionSecretariaMedico

    env = _entorno('PGS')
    sec = _secretaria('sec-pgs', env['medico'], sedes=['CEHTA'])
    _, rid = _en_revision(env, 'M09-PGS')

    def reasignar():
        with transaction.atomic():
            caja.bloquear_medico(env['medico'].pk)
            AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)

    res = _en_paralelo([lambda: svc.confirmar(sec, rid, 'PGS-1'), reasignar])
    confirmada = RetencionTurnoCBU.objects.get(pk=rid).estado == 'CONFIRMADA'
    # O confirmó antes de la reasignación, o la vio y se rechazó con un código (sin excepción técnica).
    assert (_resultado(res[0]) == ('ok', True)) == confirmada, res
    assert confirmada or isinstance(res[0], str), res
    assert MovimientoCaja.objects.filter(retencion_id=rid).count() == (1 if confirmada else 0)


@pg[0]
@pg[1]
@pytest.mark.parametrize('motivos', [('Error de carga', ' Error  de carga '), ('Error de carga', 'Otro motivo')])
def test_pg_correcciones_concurrentes_misma_clave(settings, motivos):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env, p, ret = _confirmada(f'PGC{len(motivos[1])}')
    original = MovimientoCaja.objects.get()

    def corregir(motivo):
        def fn():
            try:
                return caja.registrar_correccion(
                    original, tipo='AJUSTE_NEGATIVO', importe='100.00', motivo=motivo,
                    clave_origen='CORR-PG', actor=env['user'],
                ).pk
            except caja.ClaveReutilizadaError:
                return 'clave_reutilizada'
        return fn

    res = _en_paralelo([corregir(motivos[0]), corregir(motivos[1])])
    corr = MovimientoCaja.objects.get(corrige=original)
    if motivos[1].split() == motivos[0].split():  # equivalentes: ambos reciben el mismo asiento
        assert res == [corr.pk, corr.pk], res
    else:
        assert sorted(res, key=str) == sorted([corr.pk, 'clave_reutilizada'], key=str), res
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('9900.00')


@pg[0]
@pg[1]
def test_pg_trigger_rechaza_update_y_delete_directos(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    _confirmada('PGT')
    mov = MovimientoCaja.objects.get()
    for sql in (
        'UPDATE movil_movimientocaja SET importe = 1 WHERE id = %s',
        'DELETE FROM movil_movimientocaja WHERE id = %s',
    ):
        with pytest.raises(Exception), transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql, [mov.pk])
    assert MovimientoCaja.objects.get(pk=mov.pk).importe == Decimal('10000.00')
