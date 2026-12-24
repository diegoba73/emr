"""TURNOS-M09c: panel económico y cierres. Datos ficticios."""
from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, connections, transaction

from movil import caja, finanzas
from movil.models import AsignacionSecretariaMedico, CierreCaja, LibroInmutableError, MovimientoCaja
from movil.tests.test_turnos_m05 import _movil, _secretaria, avisos  # noqa: F401
from movil.tests.test_turnos_m09a1 import _confirmada, _mov_caja, flag_on  # noqa: F401

pytestmark = pytest.mark.django_db
BASE = '/api/movil/finanzas'
pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='solo PostgreSQL')


@pytest.fixture
def env(flag_on):
    env, paciente, ret = _confirmada('PAN1')
    env['paciente'], env['ret'] = paciente, ret
    return env


def _url(env, sufijo):
    return f'{BASE}/{env["medico"].pk}/{sufijo}'


def _resumen(c, env, tipo='DIA', fecha=None):
    return c.get(_url(env, f'resumen/?tipo={tipo}&fecha={(fecha or finanzas.hoy()).isoformat()}'))


def _cerrar(c, env, version, tipo='DIA', fecha=None):
    return c.post(_url(env, 'cierres/'), {
        'tipo': tipo, 'fecha': (fecha or finanzas.hoy()).isoformat(), 'version': version,
    }, format='json')


def _sec(env, nombre, *, ver=False, cerrar=False, sedes=None):
    u = _secretaria(nombre, env['medico'], sedes=sedes)
    AsignacionSecretariaMedico.objects.filter(secretaria=u).update(
        puede_ver_totales=ver, puede_hacer_cierres=cerrar,
    )
    return u


def test_totales_sin_doble_conteo_y_garantia_aparte(env):
    medico = env['medico']
    cobro = _mov_caja(medico, 'CAJA-P1', '2000.00')[0]
    _mov_caja(medico, 'CAJA-P2', '700.00', 'GARANTIA_COBRADA')
    _mov_caja(medico, 'CAJA-P3', '100.00', 'DEVOLUCION_COBRO')
    caja.registrar_correccion(
        cobro, tipo='AJUSTE_NEGATIVO', importe='50.00', motivo='Vuelto mal cargado',
        clave_origen='AJ-P1', actor=env['user'],
    )
    t = _resumen(_movil(env['user'].username), env).data['totales']
    assert t['cobros_transferencia'] == '10000.00' and t['cobros_efectivo'] == '2000.00'
    assert t['reintegros'] == '100.00' and t['ajustes'] == '-50.00'
    assert t['garantias_cobradas'] == '700.00'
    assert t['ingreso'] == '11850.00' and t['en_caja'] == '12550.00'
    assert t['garantias_a_devolver'] == '700.00'


def test_cierre_congela_y_muestra_lo_posterior_aparte(env):
    c = _movil(env['user'].username)
    r = _resumen(c, env)
    assert r.data['puede_cerrar'] and r.data['cierre'] is None
    cierre = _cerrar(c, env, r.data['version'])
    assert cierre.status_code == 201, cierre.data
    assert _cerrar(c, env, r.data['version']).status_code == 200  # reintento
    original = MovimientoCaja.objects.get()
    caja.registrar_correccion(
        original, tipo='AJUSTE_NEGATIVO', importe='500.00', motivo='Importe real menor',
        clave_origen='AJ-P2', actor=env['user'],
    )
    r2 = _resumen(c, env)
    assert r2.data['cierre']['totales']['ingreso'] == '10000.00'
    assert r2.data['totales']['ingreso'] == '9500.00'
    assert [p['importe'] for p in r2.data['posteriores']] == ['-500.00']
    assert r2.data['posteriores'][0]['motivo'] == 'Importe real menor'
    assert _cerrar(c, env, r2.data['version']).status_code == 409  # ya cerrado
    assert CierreCaja.objects.count() == 1


def test_resumen_desactualizado_no_cierra(env):
    c = _movil(env['user'].username)
    version = _resumen(c, env).data['version']
    _mov_caja(env['medico'], 'CAJA-P4', '10.00')
    r = _cerrar(c, env, version)
    assert r.status_code == 409 and r.data['code'] == 'resumen_desactualizado'
    assert not CierreCaja.objects.exists()


def test_el_mes_sale_del_libro_y_no_se_cierra_abierto(env):
    c = _movil(env['user'].username)
    dia = _resumen(c, env)
    assert _cerrar(c, env, dia.data['version']).status_code == 201
    mes = _resumen(c, env, 'MES')
    assert mes.data['totales']['ingreso'] == '10000.00'
    if finanzas.rango('MES', finanzas.hoy())[1] > finanzas.hoy():
        assert not mes.data['puede_cerrar']
        assert _cerrar(c, env, mes.data['version'], 'MES').status_code == 400
    pasado = finanzas.hoy().replace(day=1) - timedelta(days=1)
    anterior = _resumen(c, env, 'MES', pasado)
    assert anterior.data['totales']['ingreso'] == '0.00'
    assert _cerrar(c, env, anterior.data['version'], 'MES', pasado).status_code == 201


def test_periodo_futuro(env):
    c = _movil(env['user'].username)
    assert _resumen(c, env, fecha=finanzas.hoy() + timedelta(days=1)).status_code == 400


def test_permisos_independientes(env):
    solo_cierra = _movil(_sec(env, 'sec-cierra', cerrar=True).username)
    r = _resumen(solo_cierra, env)
    assert r.status_code == 200 and 'totales' not in r.data and 'posteriores' not in r.data
    assert '10000' not in str(r.data)
    cierre = _cerrar(solo_cierra, env, r.data['version'])
    assert cierre.status_code == 201 and 'totales' not in cierre.data
    assert '10000' not in str(solo_cierra.get(_url(env, 'cierres/')).data)

    solo_ve = _movil(_sec(env, 'sec-ve', ver=True).username)
    r = _resumen(solo_ve, env)
    assert r.data['totales']['ingreso'] == '10000.00' and not r.data['puede_cerrar']
    assert _cerrar(solo_ve, env, r.data['version']).status_code == 403

    nada = _movil(_sec(env, 'sec-nada').username)
    assert _resumen(nada, env).status_code == 404
    assert nada.get(f'{BASE}/medicos/').data['medicos'] == []


def test_ajenos_y_baja(env):
    otro, _, _ = _confirmada('PAN2', ref='REF-0002')
    assert _resumen(_movil(otro['user'].username), env).status_code == 404
    assert _resumen(_movil(env['paciente'].user.username), env).status_code == 403
    sec = _sec(env, 'sec-baja', ver=True, cerrar=True)
    c = _movil(sec.username)
    assert _resumen(c, env).status_code == 200
    AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)
    assert _resumen(c, env).status_code == 404


def test_sede_no_asignada(env):
    _mov_caja(env['medico'], 'CAJA-P5', '30.00', sede='OTRA')
    sec = _sec(env, 'sec-sede', ver=True, cerrar=True, sedes=['CEHTA'])
    r = _resumen(_movil(sec.username), env)
    assert r.status_code == 403 and r.data['code'] == 'sede_no_asignada'
    assert _resumen(_movil(env['user'].username), env).status_code == 200


def test_cierre_inmutable(env):
    c = _movil(env['user'].username)
    assert _cerrar(c, env, _resumen(c, env).data['version']).status_code == 201
    cierre = CierreCaja.objects.get()
    with pytest.raises(LibroInmutableError):
        cierre.save()
    with pytest.raises(LibroInmutableError):
        CierreCaja.objects.all().update(version='x')
    with pytest.raises(LibroInmutableError):
        CierreCaja.objects.all().delete()


@pg
def test_pg_sql_directo_no_modifica(env):
    finanzas.cerrar(
        env['user'], env['medico'].pk, 'DIA', finanzas.hoy(),
        finanzas.resumen(env['user'], env['medico'].pk, 'DIA', finanzas.hoy())['version'],
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('DELETE FROM movil_cierrecaja')


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_dos_cierres_a_la_vez_dejan_uno(env):
    version = finanzas.resumen(env['user'], env['medico'].pk, 'DIA', finanzas.hoy())['version']
    res, salida = [], threading.Barrier(2)

    def hilo():
        try:
            salida.wait(10)
            _, creado = finanzas.cerrar(env['user'], env['medico'].pk, 'DIA', finanzas.hoy(), version)
            res.append(creado)
        except Exception as exc:  # noqa: BLE001
            res.append(type(exc).__name__)
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=hilo) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(40)
    assert sorted(res, key=str) == [False, True], res
    assert CierreCaja.objects.count() == 1
