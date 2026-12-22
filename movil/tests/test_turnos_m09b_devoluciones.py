"""TURNOS-M09b: cancelación del profesional sobre un turno pagado. Datos ficticios."""
from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection, connections, transaction

from movil import caja, caja_agenda, devoluciones
from movil.models import CompensacionTurno, MovimientoCaja
from movil.politicas_turno import turno_es_consulta_pagada_app
from movil.reserva_online import turno_vigente_id
from movil.tests.test_turnos_m05 import _at, _entorno, _movil, _secretaria, avisos  # noqa: F401
from movil.tests.test_turnos_m09a1 import _confirmada, flag_on  # noqa: F401
from turnos import turno_estado
from turnos.models import HistorialReprogramacionTurno, Turno

pytestmark = pytest.mark.django_db
BASE = '/api/movil/compensaciones'
pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='concurrencia real: PostgreSQL')


def _turno(ret):
    return Turno.objects.get(pk=turno_vigente_id(ret))


def _cancelar(turno, actor, **kw):
    with transaction.atomic():
        turno_estado.cancelar_turno(turno, actor=actor, motivo='Cancela el profesional', **kw)


@pytest.fixture
def cancelada(flag_on, avisos):
    env, paciente, ret = _confirmada('DEV1')
    _cancelar(_turno(ret), env['user'])
    comp = CompensacionTurno.objects.get()
    return env, paciente, ret, comp


def _reubicar(c, comp, env, inicio):
    return c.post(f'{BASE}/{comp.pk}/reubicar/',
                  {'horario_id': env['horario'].pk, 'inicio': inicio.isoformat()}, format='json')


def test_cancelacion_abre_una_compensacion_y_avisa_al_commit(
    flag_on, avisos, django_capture_on_commit_callbacks,
):
    env, paciente, ret = _confirmada('DEV0')
    with django_capture_on_commit_callbacks(execute=True):
        _cancelar(_turno(ret), env['user'])
    comp = CompensacionTurno.objects.get()
    assert comp.estado == 'PENDIENTE' and comp.retencion_id == ret.pk
    enviados = [a for a in avisos if a['data']['tipo'] == 'reserva_cbu_turno_cancelado']
    assert [a['users'] for a in enviados] == [[paciente.user_id]]
    assert '10000' not in str(enviados) and ret.cbu not in str(enviados)


def test_turno_sin_pago_no_genera_compensacion(flag_on):
    env, paciente, ret = _confirmada('DEV2')
    libre = Turno.objects.create(
        paciente=paciente, medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=_at(env['dia'], 12), fecha_hora_fin=_at(env['dia'], 12, 20),
        estado=Turno.Estado.CONFIRMADO,
    )
    _cancelar(libre, env['user'])
    assert not CompensacionTurno.objects.exists()


def test_falta_registrada_no_genera_compensacion(flag_on):
    env, _, ret = _confirmada('DEV3')
    turno_estado.marcar_no_asistio_turno(_turno(ret), actor=env['user'], motivo='No vino')
    assert not CompensacionTurno.objects.exists()


def test_reprogramar_no_es_cancelar(flag_on):
    env, _, ret = _confirmada('DEV4')
    with transaction.atomic():
        turno_estado.reprogramar_turno(
            _turno(ret), actor=env['user'], motivo='Cambio de hora',
            fecha_hora_inicio=_at(env['dia'], 11), fecha_hora_fin=_at(env['dia'], 11, 20),
        )
    assert not CompensacionTurno.objects.exists()


def test_reubicar_conserva_pago_y_reprogramacion(cancelada):
    env, paciente, ret, comp = cancelada
    c = _movil(paciente.user.username)
    r = c.get(f'{BASE}/{comp.pk}/horarios/?fecha={env["dia"].isoformat()}')
    assert r.status_code == 200 and r.data['slots'], r.data
    antes = MovimientoCaja.objects.count()
    r = _reubicar(c, comp, env, _at(env['dia'], 11))
    assert r.status_code == 200, r.data
    assert r.data['estado'] == 'REUBICADA'
    nuevo = Turno.objects.get(pk=r.data['turno_nuevo']['id'])
    assert nuevo.estado == 'CONFIRMADO' and nuevo.reprogramaciones_paciente == 0
    assert turno_vigente_id(ret) == nuevo.pk and turno_es_consulta_pagada_app(nuevo)
    assert MovimientoCaja.objects.count() == antes
    assert caja_agenda.compromiso(nuevo.pk).app
    # Reintento: no crea otro turno.
    assert _reubicar(c, comp, env, _at(env['dia'], 11)).data['turno_nuevo']['id'] == nuevo.pk
    assert Turno.objects.filter(estado='CONFIRMADO', paciente=paciente).count() == 1


def test_cancelar_de_nuevo_abre_otro_caso(cancelada):
    env, paciente, ret, comp = cancelada
    assert _reubicar(_movil(paciente.user.username), comp, env, _at(env['dia'], 11)).status_code == 200
    _cancelar(_turno(ret), env['user'])
    estados = sorted(CompensacionTurno.objects.values_list('estado', flat=True))
    assert estados == ['PENDIENTE', 'REUBICADA']


def test_devolucion_completa(cancelada, django_capture_on_commit_callbacks, avisos):
    env, paciente, ret, comp = cancelada
    cp, cm = _movil(paciente.user.username), _movil(env['user'].username)
    url = f'{BASE}/{comp.pk}/confirmar-devolucion/'
    assert cm.post(url, {'referencia': 'DEV-1001'}, format='json').status_code == 409  # sin pedido
    with django_capture_on_commit_callbacks(execute=True):
        r = cp.post(f'{BASE}/{comp.pk}/devolucion/')
    assert r.status_code == 200 and r.data['estado'] == 'DEVOLUCION_SOLICITADA'
    assert any(a['data']['tipo'] == 'reserva_cbu_devolucion_pedida' for a in avisos)
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('10000.00')  # pedir no descuenta
    lista = cm.get(f'{BASE}/verificacion/').data['compensaciones']
    assert [x['id'] for x in lista] == [comp.pk] and lista[0]['puede_confirmar']
    r = cm.post(url, {'referencia': 'DEV-1001'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'DEVUELTA', r.data
    assert caja.saldo_profesional(env['medico'].pk) == Decimal('0.00')
    assert cm.post(url, {'referencia': 'dev 1001'}, format='json').status_code == 200  # reintento
    assert cm.post(url, {'referencia': 'DEV-2002'}, format='json').status_code == 409
    assert MovimientoCaja.objects.filter(tipo='DEVOLUCION_COBRO').count() == 1
    # Ya devuelta: no se reubica ni se reactiva.
    assert _reubicar(cp, comp, env, _at(env['dia'], 11)).status_code == 409
    assert caja_agenda.compromiso(comp.turno_cancelado_id).app


def test_devuelve_el_neto_tras_una_correccion(cancelada):
    env, paciente, ret, comp = cancelada
    cobro = MovimientoCaja.objects.get()
    caja.registrar_correccion(
        cobro, tipo='AJUSTE_NEGATIVO', importe='500.00', motivo='Importe real menor',
        clave_origen='AJ-DEV-1', actor=env['user'],
    )
    devoluciones.pedir_devolucion(paciente.user, paciente, comp.pk)
    comp = devoluciones.confirmar_devolucion(env['user'], comp.pk, 'DEV-3003')
    assert comp.movimiento.importe == Decimal('9500.00')


def test_pedida_la_devolucion_ya_no_se_reubica(cancelada):
    env, paciente, ret, comp = cancelada
    c = _movil(paciente.user.username)
    assert c.post(f'{BASE}/{comp.pk}/devolucion/').status_code == 200
    assert _reubicar(c, comp, env, _at(env['dia'], 11)).status_code == 409


def test_permisos(cancelada):
    env, paciente, ret, comp = cancelada
    devoluciones.pedir_devolucion(paciente.user, paciente, comp.pk)
    otro_env, otro_pac, _ = _confirmada('DEV9', ref='REF-0009')
    ajeno = _movil(otro_pac.user.username)
    assert ajeno.get(f'{BASE}/').data['compensaciones'] == []
    assert ajeno.post(f'{BASE}/{comp.pk}/devolucion/').status_code == 404
    otro_doc = _movil(otro_env['user'].username)
    assert otro_doc.get(f'{BASE}/verificacion/').data['compensaciones'] == []
    url = f'{BASE}/{comp.pk}/confirmar-devolucion/'
    assert otro_doc.post(url, {'referencia': 'DEV-4004'}, format='json').status_code == 404
    sin = _secretaria('sec-sin-dev', env['medico'], asignar=False)
    assert _movil(sin.username).post(url, {'referencia': 'DEV-4004'}, format='json').status_code == 404
    assert ajeno.post(url, {'referencia': 'DEV-4004'}, format='json').status_code == 403
    sec = _secretaria('sec-dev', env['medico'])
    assert _movil(sec.username).post(url, {'referencia': 'DEV-4004'}, format='json').status_code == 200


def test_con_el_piloto_apagado_se_puede_resolver(cancelada, settings):
    env, paciente, ret, comp = cancelada
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    c = _movil(paciente.user.username)
    assert [x['id'] for x in c.get(f'{BASE}/').data['compensaciones']] == [comp.pk]
    assert _reubicar(c, comp, env, _at(env['dia'], 11)).status_code == 200


def test_horario_ocupado_o_de_otro_profesional(cancelada):
    env, paciente, ret, comp = cancelada
    c = _movil(paciente.user.username)
    otro = _entorno('DEV8')
    assert _reubicar(c, comp, otro, _at(otro['dia'], 11)).status_code == 409
    Turno.objects.create(
        medico=env['medico'], recurso=env['recurso'], fecha_hora_inicio=_at(env['dia'], 11),
        fecha_hora_fin=_at(env['dia'], 11, 30), estado=Turno.Estado.CONFIRMADO,
    )
    assert _reubicar(c, comp, env, _at(env['dia'], 11)).status_code == 409
    assert CompensacionTurno.objects.get().estado == 'PENDIENTE'


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_devolver_y_reubicar_a_la_vez_deja_un_solo_resultado(cancelada):
    env, paciente, ret, comp = cancelada
    res = {}
    salida = threading.Barrier(2)

    def correr(clave, fn):
        def hilo():
            try:
                salida.wait(10)
                fn()
                res[clave] = 'ok'
            except Exception as exc:  # noqa: BLE001
                res[clave] = getattr(exc, 'code', type(exc).__name__)
            finally:
                connections.close_all()
        h = threading.Thread(target=hilo)
        h.start()
        return h

    hilos = [
        correr('devolver', lambda: devoluciones.pedir_devolucion(paciente.user, paciente, comp.pk)),
        correr('reubicar', lambda: devoluciones.reubicar(
            paciente.user, paciente, comp.pk, horario_id=env['horario'].pk, inicio=_at(env['dia'], 11),
        )),
    ]
    for h in hilos:
        h.join(40)
    assert not any(h.is_alive() for h in hilos)
    assert sorted(res.values()) == ['estado_invalido', 'ok'], res
    comp.refresh_from_db()
    assert comp.estado in ('DEVOLUCION_SOLICITADA', 'REUBICADA')
    assert bool(comp.turno_nuevo_id) == (comp.estado == 'REUBICADA')
