"""TURNOS-M09: recorridos completos por la API, con las mismas rutas y claves que usan
las pantallas. Datos ficticios."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from movil import finanzas
from movil.models import CierreCaja, MovimientoCaja
from movil.tests.test_turnos_m05 import _at, _movil, avisos  # noqa: F401
from movil.tests.test_turnos_m09a1 import _confirmada, flag_on  # noqa: F401
from movil.tests.test_turnos_m09a2a import _consulta, on  # noqa: F401
from movil.reserva_online import turno_vigente_id
from turnos import turno_estado
from turnos.models import Turno

pytestmark = pytest.mark.django_db


def _resumen(c, medico, tipo='DIA'):
    r = c.get(f'/api/movil/finanzas/{medico.pk}/resumen/?tipo={tipo}&fecha={finanzas.hoy().isoformat()}')
    assert r.status_code == 200, r.data
    return r.data


def _cerrar(c, medico, data):
    r = c.post(f'/api/movil/finanzas/{medico.pk}/cierres/',
               {'tipo': data['tipo'], 'fecha': data['desde'], 'version': data['version']}, format='json')
    assert r.status_code == 201, r.data


def test_transferencia_cancelacion_devolucion_y_cierre(flag_on):
    env, paciente, ret = _confirmada('INT1')
    with_turno = Turno.objects.get(pk=turno_vigente_id(ret))
    medico = _movil(env['user'].username)
    antes = _resumen(medico, env['medico'])
    assert antes['totales']['ingreso'] == '10000.00'

    turno_estado.cancelar_turno(with_turno, actor=env['user'], motivo='No puede atender')

    pac = _movil(paciente.user.username)
    [comp] = pac.get('/api/movil/compensaciones/').data['compensaciones']
    assert comp['puede_elegir'] and comp['importe'] == '10000.00'
    assert {'id', 'estado', 'medico_nombre', 'turno_cancelado_inicio', 'turno_nuevo'} <= set(comp)
    assert pac.post(f'/api/movil/compensaciones/{comp["id"]}/devolucion/', {}, format='json').status_code == 200

    [pend] = medico.get('/api/movil/compensaciones/verificacion/').data['compensaciones']
    assert pend['puede_confirmar'] and pend['paciente']
    r = medico.post(f'/api/movil/compensaciones/{comp["id"]}/confirmar-devolucion/',
                    {'referencia': 'DEV-INT-0001'}, format='json')
    assert r.status_code == 200, r.data

    despues = _resumen(medico, env['medico'])
    assert (despues['totales']['ingreso'], despues['totales']['en_caja']) == ('0.00', '0.00')
    assert despues['totales']['reintegros'] == '10000.00'
    _cerrar(medico, env['medico'], despues)
    assert CierreCaja.objects.get().totales['ingreso'] == '0.00'


def test_transferencia_cancelacion_y_reubicacion_conserva_el_ingreso(flag_on):
    env, paciente, ret = _confirmada('INT2')
    turno_estado.cancelar_turno(
        Turno.objects.get(pk=turno_vigente_id(ret)), actor=env['user'], motivo='No puede',
    )
    pac = _movil(paciente.user.username)
    [comp] = pac.get('/api/movil/compensaciones/').data['compensaciones']
    r = pac.get(f'/api/movil/compensaciones/{comp["id"]}/horarios/?fecha={env["dia"].isoformat()}')
    assert r.status_code == 200 and r.data['slots'], r.data
    slot = r.data['slots'][-1]
    r = pac.post(f'/api/movil/compensaciones/{comp["id"]}/reubicar/',
                 {'horario_id': slot['horario_id'], 'inicio': slot['inicio']}, format='json')
    assert r.status_code == 200 and r.data['turno_nuevo'], r.data
    assert MovimientoCaja.objects.count() == 1


def test_ventanilla_cobro_garantia_ausencia_y_cierre(on):
    particular = _consulta('INT3')
    web = APIClient()
    web.force_authenticate(particular.user)
    base = f'/api/caja-presencial/turnos/{particular.turno.pk}/'
    assert web.post(base + 'valor/', {'importe': '1000'}, format='json').status_code == 200
    r = web.post(base + 'cobros/', {'importe': '300', 'clave': 'WEB-int-000001'}, format='json')
    assert r.data['saldo'] == '700.00', r.data
    r = web.post(base + 'cobros/', {'importe': '700', 'clave': 'WEB-int-000002'}, format='json')
    assert r.data['saldo'] == '0.00' and [c['concepto'] for c in r.data['cobros']] == ['SENA', 'SALDO']

    os_ = _consulta('INT4', modalidad='OBRA_SOCIAL')
    web.force_authenticate(os_.user)
    cfg = web.put('/api/caja-presencial/garantia-config/', {
        'consulta_habilitada': True, 'consulta_importe': '500', 'estudio_habilitada': False,
        'estudio_importe': None, 'version': 0,
    }, format='json')
    assert cfg.status_code == 200, cfg.data
    base = f'/api/caja-presencial/turnos/{os_.turno.pk}/'
    assert web.post(base + 'abrir/', {}, format='json').data['garantia']['estado'] == 'ACORDADA'
    assert web.post(base + 'garantia/', {'clave': 'WEB-int-000003'}, format='json').status_code == 200
    ini = timezone.now() - timedelta(hours=2)
    Turno.objects.filter(pk=os_.turno.pk).update(fecha_hora_inicio=ini, fecha_hora_fin=ini + timedelta(minutes=20))
    os_.turno.refresh_from_db()
    turno_estado.marcar_no_asistio_turno(os_.turno, actor=os_.user, motivo='No se presentó')

    medico = _movil(os_.user.username)
    data = _resumen(medico, os_.medico)
    assert (data['totales']['ingreso'], data['totales']['garantias_a_devolver']) == ('500.00', '0.00')
    _cerrar(medico, os_.medico, data)
    assert web.get('/api/caja-presencial/garantias-pendientes/').data['garantias'] == []
