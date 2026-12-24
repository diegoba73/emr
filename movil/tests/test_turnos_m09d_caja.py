"""TURNOS-M09d: API de caja presencial y resolución de garantías. Datos ficticios."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from movil import caja_presencial as cp
from movil import finanzas
from movil.models import CuentaPrestacionCaja, MovimientoCaja
from movil.tests.test_turnos_m05 import _movil
from movil.tests.test_turnos_m09a2a import _consulta, on  # noqa: F401
from turnos import turno_estado
from turnos.models import Turno

pytestmark = pytest.mark.django_db
E = CuentaPrestacionCaja.EstadoGarantia


@pytest.fixture
def env(on):
    env = _consulta('GAR1', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(
        env.user, consulta_habilitada=True, consulta_importe='100', estudio_habilitada=False,
        estudio_importe=None, version=0,
    )
    cp.registrar_garantia(env.user, env.turno.pk, 'GAR-OP-1')
    return env


def _mover(turno, horas):
    ini = timezone.now() + timedelta(hours=horas)
    Turno.objects.filter(pk=turno.pk).update(fecha_hora_inicio=ini, fecha_hora_fin=ini + timedelta(minutes=30))
    turno.refresh_from_db()


def _cuenta():
    return CuentaPrestacionCaja.objects.get()


def _totales(env):
    return finanzas.resumen(env.user, env.medico.pk, 'DIA', finanzas.hoy())['totales']


def _ausente(env):
    return turno_estado.marcar_no_asistio_turno(env.turno, actor=env.user, motivo='No se presentó')


def _realizado(env):
    Turno.objects.filter(pk=env.turno.pk).update(estado=Turno.Estado.REALIZADO)
    env.turno.refresh_from_db()


def test_ausencia_pierde_la_garantia_y_pasa_a_ingreso(env):
    t = _totales(env)
    assert (t['en_caja'], t['ingreso'], t['garantias_a_devolver']) == ('100.00', '0.00', '100.00')
    _mover(env.turno, -2)
    _ausente(env)
    assert _cuenta().garantia_estado == E.PERDIDA
    t = _totales(env)
    assert (t['en_caja'], t['ingreso'], t['garantias_a_devolver']) == ('100.00', '100.00', '0.00')


def test_antes_del_horario_no_se_registra_ausencia(env):
    _mover(env.turno, 3)
    with pytest.raises(turno_estado.TurnoEstadoTransitionError):
        _ausente(env)
    env.turno.refresh_from_db()
    assert env.turno.estado != Turno.Estado.CANCELADO
    assert _cuenta().garantia_estado == E.PENDIENTE_RESOLUCION
    assert MovimientoCaja.objects.count() == 1


def test_devolucion_al_asistir_una_sola_vez(env):
    c = _movil(env.user.username)
    url = f'/api/movil/caja/turnos/{env.turno.pk}/garantia/devolver/'
    r = c.post(url, {}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'sin_asistencia'
    _realizado(env)
    r = c.post(url, {}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['garantia']['estado'] == E.DEVUELTA
    assert c.post(url, {}, format='json').data['code'] == 'sin_garantia'
    t = _totales(env)
    assert (t['en_caja'], t['ingreso'], t['garantias_a_devolver']) == ('0.00', '0.00', '0.00')


def test_cancelado_permite_devolver(env):
    turno_estado.cancelar_turno(env.turno, actor=env.user, motivo='Canceló a tiempo')
    cp.devolver_garantia(env.user, env.turno.pk)
    assert _cuenta().garantia_estado == E.DEVUELTA


def test_ajeno_no_devuelve(env):
    otro = _consulta('GAR2')
    _realizado(env)
    with pytest.raises(cp.CajaPresencialError) as exc:
        cp.devolver_garantia(otro.user, env.turno.pk)
    assert exc.value.code == 'sin_permiso'
    assert _cuenta().garantia_estado == E.PENDIENTE_RESOLUCION


def test_api_web_y_datos_invalidos(env):
    web = APIClient()
    url = f'/api/caja-presencial/turnos/{env.turno.pk}/'
    assert web.get(url).status_code in (401, 403)
    web.force_authenticate(env.user)
    r = web.get(url)
    assert r.status_code == 200 and r.data['garantia']['importe'] == '100.00', r.data
    assert r['Cache-Control'] == 'no-store'
    assert web.post(url + 'cobros/', {'importe': '10'}, format='json').status_code == 400
    assert web.post(url + 'valor/', {'importe': '10'}, format='json').data['code'] == 'no_particular'
    cfg = web.get('/api/caja-presencial/garantia-config/')
    assert cfg.data['version'] == 1 and cfg.data['consulta_importe'] == '100.00'


def test_ausencia_sin_garantia_no_cambia_nada(on):
    env = _consulta('GAR3')
    _mover(env.turno, 3)  # sin garantía se conserva el comportamiento anterior
    _ausente(env)
    env.turno.refresh_from_db()
    assert env.turno.estado == Turno.Estado.CANCELADO


def test_pendientes_incluye_cancelados_y_respeta_asignacion(env):
    web = APIClient()
    web.force_authenticate(env.user)
    url = '/api/caja-presencial/garantias-pendientes/'
    assert web.get('/api/caja-presencial/estado/').data == {'habilitada': True}
    assert web.get(url).data['garantias'][0]['puede_devolver'] is False
    turno_estado.cancelar_turno(env.turno, actor=env.user, motivo='Canceló')
    fila = web.get(url).data['garantias'][0]
    assert fila['turno_id'] == env.turno.pk and fila['puede_devolver'] is True
    web.force_authenticate(_consulta('GAR4').user)
    assert web.get(url).data['garantias'] == []
