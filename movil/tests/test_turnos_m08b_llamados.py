"""TURNOS-M08b: llamados «Ya voy» (GET/POST /api/movil/llamado-activo/), push mínimo y
estado de hoy con aviso de pago para el titular.

Datos ficticios; sin red (``requests.post`` simulado). Las carreras con dos conexiones
corren solo en PostgreSQL; cada hilo cierra su conexión en ``finally``.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext, override_settings
from rest_framework.test import APIClient

from medicos.models import Especialidad, Medico
from movil.models import PagoReservaTurno
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from recepcion import push_llamado
from recepcion.models import LlegadaRecepcion, PuestoRecepcion
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

F = LlegadaRecepcion.EstadoFlujo
URL = '/api/movil/llamado-activo/'
HOY = '/api/movil/recepcion/hoy/'
SALA = '/api/movil/recepcion/estoy-en-sala/'
FIJO = datetime(2027, 3, 15, 12, 0, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))
INST = 'M08BTEST'


@pytest.fixture
def mediodia():
    with patch('django.utils.timezone.now', return_value=FIJO):
        yield FIJO


_n = {'i': 0}


def _login_paciente():
    _n['i'] += 1
    cache.clear()
    u = get_user_model().objects.create_user(username=f'm08b-pac-{_n["i"]}', password='test-password', rol='paciente')
    p = Paciente.objects.create(
        user=u, nombre='Ficticio', apellido=f'M08B{_n["i"]}', dni=f'M08BP-{_n["i"]}',
        obra_social=os_ref('PARTICULAR'),
    )
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': u.username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c, u, p


def _crear_base():
    _n['i'] += 1
    du = get_user_model().objects.create_user(username=f'm08b-doc-m{_n["i"]}', password='x', rol='medico')
    m = Medico.objects.create(
        user=du, nombre='Doc', apellido='M08B', matricula=f'M08B-MM{_n["i"]}',
        especialidad=Especialidad.objects.create(nombre=f'Clínica M08b móvil {_n["i"]}'),
    )
    rec = Recurso.objects.create(nombre=f'Cons M08b {_n["i"]}', tipo_recurso='CONSULTORIO', activo=True)
    puesto = PuestoRecepcion.objects.create(
        codigo=f'm08b-mov-{_n["i"]}', nombre='Puesto M08b', modo='TODO', activo=True
    )
    return m, rec, puesto


@pytest.fixture
def base(db, mediodia):
    c, u, p = _login_paciente()
    m, rec, puesto = _crear_base()
    return c, u, p, m, rec, puesto


def _turno(p, m, rec, *, minutos=30, modalidad='PARTICULAR', estado='CONFIRMADO'):
    inicio = FIJO + timedelta(minutes=minutos)
    return Turno.objects.create(
        paciente=p, medico=m, recurso=rec, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado=estado, modalidad_cobertura=modalidad,
    )


def _llamado(p, t, puesto, *, hace=timedelta(minutes=5), micro=123456, zona='MEDICO'):
    return LlegadaRecepcion.objects.create(
        paciente=p, turno=t, puesto=puesto, tipo_actividad='CONSULTA', estado_flujo=F.LLAMADO,
        fecha=FIJO.date(), checkin_en=FIJO - timedelta(minutes=20), zona_llamado=zona,
        llamado_en=FIJO - hace + timedelta(microseconds=micro), destino_label='Consultorio 3',
    )


def _get(c):
    r = c.get(URL)
    assert r.status_code == 200, r.content
    return json.loads(r.content)


def _post_json(c, cuerpo):
    return c.generic('POST', URL, cuerpo, content_type='application/json')


# ------------------------------------------------------------------ GET / POST estricto

@override_settings(MOBILE_INSTITUTION_CODE=INST)
def test_get_y_post_con_el_llamado_exacto_de_la_api(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    d = _get(c)
    assert d['activo'] is True and d['llegada_id'] == ll.pk and d['institucion'] == INST
    assert 'dni' not in json.dumps(d).lower()
    r = c.post(URL, {'llegada_id': d['llegada_id'], 'llamado_en': d['llamado_en'], 'institucion': INST}, format='json')
    assert r.status_code == 200, r.content
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION
    # Reenvío del mismo llamado ya confirmado: no vigente, sin otra transición.
    r = c.post(URL, {'llegada_id': d['llegada_id'], 'llamado_en': d['llamado_en']}, format='json')
    assert r.status_code == 409


@pytest.mark.parametrize('cuerpo', [None, '{}'])
def test_cuerpo_vacio_conserva_modo_compatible(base, cuerpo):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    r = c.post(URL) if cuerpo is None else _post_json(c, cuerpo)
    assert r.status_code == 200, r.content
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION


@pytest.mark.parametrize('cuerpo', [
    '[]', 'null', '"hola"', '5', '{roto',
    '{"otra": 1}',
    '{"llegada_id": %(id)s}',
    '{"llamado_en": "%(ts)s"}',
    '{"llegada_id": %(id)s, "llamado_en": "%(ts)s", "extra": 1}',
    '{"llegada_id": %(id)s.0, "llamado_en": "%(ts)s"}',
    '{"llegada_id": true, "llamado_en": "%(ts)s"}',
    '{"llegada_id": -1, "llamado_en": "%(ts)s"}',
    '{"llegada_id": 99999999999999, "llamado_en": "%(ts)s"}',
    '{"llegada_id": "%(id)s ", "llamado_en": "%(ts)s"}',
    '{"llegada_id": %(id)s, "llamado_en": "2027-13-45T10:00:00Z"}',
    '{"llegada_id": %(id)s, "llamado_en": "2027-03-15T11:55:00"}',
    '{"llegada_id": %(id)s, "llamado_en": "2027-03-15T13:00:00-03:00"}',
    '{"llegada_id": %(id)s, "llamado_en": 1773590100}',
    '{"llegada_id": %(id)s, "llamado_en": "%(ts)s", "institucion": "OTRA"}',
    '{"llegada_id": %(id)s, "llamado_en": "%(ts)s", "institucion": null}',
])
@override_settings(MOBILE_INSTITUTION_CODE=INST)
def test_cuerpos_invalidos_nunca_usan_modo_compatible(base, cuerpo):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    ts = _get(c)['llamado_en']
    r = _post_json(c, cuerpo % {'id': ll.pk, 'ts': ts} if '%(' in cuerpo else cuerpo)
    assert r.status_code == 400, r.content
    assert json.loads(r.content)['code'] == 'llamado_invalido'
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_llamado_anterior_en_el_mismo_segundo_no_confirma(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, micro=900000)
    viejo = (ll.llamado_en - timedelta(microseconds=800000)).isoformat()  # mismo segundo
    r = c.post(URL, {'llegada_id': ll.pk, 'llamado_en': viejo}, format='json')
    assert r.status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_rellamado_mientras_espera_invalida_el_aviso_viejo(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    viejo = _get(c)['llamado_en']
    LlegadaRecepcion.objects.filter(pk=ll.pk).update(llamado_en=FIJO - timedelta(seconds=30))
    r = c.post(URL, {'llegada_id': ll.pk, 'llamado_en': viejo}, format='json')
    assert r.status_code == 409
    nuevo = _get(c)['llamado_en']
    assert c.post(URL, {'llegada_id': ll.pk, 'llamado_en': nuevo}, format='json').status_code == 200


def test_llamado_vencido_no_se_muestra_ni_confirma(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, hace=timedelta(hours=5))
    assert _get(c) == {'activo': False}
    r = c.post(URL, {'llegada_id': ll.pk, 'llamado_en': ll.llamado_en.isoformat()}, format='json')
    assert r.status_code == 409
    assert c.post(URL).status_code == 200  # compatible: nada que confirmar
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_llamado_futuro_en_base_no_se_elige(base):
    c, u, p, m, rec, puesto = base
    _llamado(p, _turno(p, m, rec), puesto, hace=-timedelta(minutes=10))
    assert _get(c) == {'activo': False}


def test_llamado_ajeno_de_otra_sesion_no_se_muestra_ni_confirma(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    ts = _get(c)['llamado_en']
    c2, u2, p2 = _login_paciente()
    assert _get(c2) == {'activo': False}
    r = c2.post(URL, {'llegada_id': ll.pk, 'llamado_en': ts}, format='json')
    assert r.status_code == 409
    assert c2.post(URL).status_code == 200
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_turno_reasignado_a_otro_titular_no_confirma(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    ll = _llamado(p, t, puesto)
    ts = _get(c)['llamado_en']
    otro = Paciente.objects.create(nombre='Otro', apellido='M08B', dni='M08B-OTRO')
    Turno.objects.filter(pk=t.pk).update(paciente=otro)
    assert c.post(URL, {'llegada_id': ll.pk, 'llamado_en': ts}, format='json').status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_titularidad_se_revalida_en_base_bajo_bloqueo(base):
    """La ficha leída antes del bloqueo ya no es del usuario: no se muestra ni confirma."""
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    ts = _get(c)['llamado_en']
    otro_user = get_user_model().objects.create_user(username='m08b-nuevo-titular', password='x', rol='paciente')
    Paciente.objects.filter(pk=p.pk).update(user=otro_user)
    with patch('movil.views.ensure_paciente_linked_to_user', return_value=p):
        assert _get(c) == {'activo': False}
        assert c.post(URL, {'llegada_id': ll.pk, 'llamado_en': ts}, format='json').status_code == 409
        assert c.post(URL).status_code == 200
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


@pytest.mark.parametrize('rol', ['laboratorio', 'medico', 'secretaria'])
def test_otros_roles_no_ven_ni_confirman_llamados(base, rol):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    cache.clear()
    get_user_model().objects.create_user(username=f'm08b-rol-{rol}', password='test-password', rol=rol)
    c2 = APIClient()
    r = c2.post('/api/movil/login/', {'username': f'm08b-rol-{rol}', 'password': 'test-password'}, format='json')
    if r.status_code != 200:
        return  # el rol no usa la app
    c2.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    g = c2.get(URL)
    assert g.status_code in (200, 403)
    if g.status_code == 200:
        assert json.loads(g.content) == {'activo': False}
    c2.post(URL, {'llegada_id': ll.pk, 'llamado_en': ll.llamado_en.isoformat()}, format='json')
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_llamado_a_ventanilla_solo_acusa_recibo(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, zona='RECEPCION')
    d = _get(c)
    r = c.post(URL, {'llegada_id': ll.pk, 'llamado_en': d['llamado_en']}, format='json')
    assert r.status_code == 200
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO  # secretaría sigue operando en el tablero


# ------------------------------------------------------------------ push mínimo

@override_settings(MOBILE_INSTITUTION_CODE=INST, MOBILE_PUSH_ENABLED=True)
def test_push_datos_minimos_y_reutilizables_en_ya_voy(base):
    from movil.models import DispositivoPush, SesionMovil

    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto)
    DispositivoPush.objects.create(
        token='ExponentPushToken[m08b]', plataforma='android', activo=True,
        sesion=SesionMovil.objects.filter(user=u).first(),
    )
    with patch.object(push_llamado.requests, 'post') as envio:
        envio.return_value.ok = True
        assert push_llamado.enviar_push_llamado(ll) == 1
    cuerpo = envio.call_args.kwargs['json']
    data = cuerpo['data']
    assert set(data) == {'tipo', 'institucion', 'llegada_id', 'llamado_en', 'destino', 'numero_orden_dia', 'codigo_llamado'}
    assert data['institucion'] == INST and data['llegada_id'] == ll.pk
    texto = json.dumps(cuerpo).lower()
    for prohibido in (p.dni.lower(), p.apellido.lower(), 'importe', 'cbu'):
        assert prohibido not in texto
    r = c.post(URL, {'llegada_id': data['llegada_id'], 'llamado_en': data['llamado_en'], 'institucion': INST},
               format='json')
    assert r.status_code == 200, r.content
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION


# ------------------------------------------------------------------ estado de hoy / pago

def _pagar(t):
    return PagoReservaTurno.objects.create(paciente=t.paciente, turno=t, tipo='CONSULTA', estado='PAGADO')


def test_estado_hoy_y_anuncio_indican_espera_sin_fila_solo_si_pagado(base):
    c, u, p, m, rec, puesto = base
    pagado = _turno(p, m, rec, minutos=30)
    _pagar(pagado)
    sin_pago = _turno(p, m, rec, minutos=40)
    d = c.get(HOY).data
    items = {i['turno_id']: i for i in d['turnos_estoy_en_sala']}
    assert items[pagado.pk]['pagado_online'] is True and 'sin hacer la fila' in items[pagado.pk]['mensaje_pago']
    assert items[sin_pago.pk]['pagado_online'] is False and items[sin_pago.pk]['mensaje_pago'] == ''
    r = c.post(SALA, {'turno_id': pagado.pk}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['pagado_online'] is True and r.data['mensaje_pago']
    assert 'prioridad' not in r.data['mensaje_pago'].lower() or 'no cambia' in r.data['mensaje_pago'].lower()
    r = c.post(SALA, {'turno_id': sin_pago.pk}, format='json')
    assert r.status_code == 200 and r.data['pagado_online'] is False
    # Reenvío del mismo turno: misma llegada, sin duplicar.
    assert c.post(SALA, {'turno_id': pagado.pk}, format='json').status_code == 200
    assert LlegadaRecepcion.objects.filter(turno=pagado).count() == 1
    d = c.get(HOY).data
    assert d['estoy_en_sala'] is None or 'pagado_online' in d['estoy_en_sala']


def test_estado_hoy_pago_tras_reprogramacion_y_obra_social(base):
    c, u, p, m, rec, puesto = base
    viejo = _turno(p, m, rec, minutos=-60 * 24, estado='CANCELADO')
    nuevo = _turno(p, m, rec, minutos=30)
    _pagar(viejo)
    HistorialReprogramacionTurno.objects.create(turno_anterior=viejo, turno_nuevo=nuevo, motivo='F')
    obra = _turno(p, m, rec, minutos=45, modalidad='OBRA_SOCIAL')
    _pagar(obra)
    items = {i['turno_id']: i for i in c.get(HOY).data['turnos_estoy_en_sala']}
    assert items[nuevo.pk]['pagado_online'] is True
    assert items[obra.pk]['pagado_online'] is False


def test_estado_hoy_no_expone_pago_de_otro_paciente(base):
    c, u, p, m, rec, puesto = base
    c2, u2, p2 = _login_paciente()
    _pagar(_turno(p2, m, rec))
    assert c.get(HOY).data['turnos_estoy_en_sala'] == []


def test_estado_hoy_coste_estable_con_pagados_y_historial(base):
    c, u, p, m, rec, puesto = base
    creados = {'n': 0}

    def agregar(k):
        for _ in range(k):
            creados['n'] += 1
            viejo = _turno(p, m, rec, minutos=-60 * 24 - creados['n'], estado='CANCELADO')
            t = _turno(p, m, rec, minutos=10 + creados['n'] * 5)
            _pagar(viejo)
            HistorialReprogramacionTurno.objects.create(turno_anterior=viejo, turno_nuevo=t, motivo='F')

    def medir():
        with CaptureQueriesContext(connection) as ctx:
            d = c.get(HOY).data
        assert sum(1 for i in d['turnos_estoy_en_sala'] if i['pagado_online']) == creados['n']
        return len(ctx.captured_queries)

    agregar(1)
    con_uno = medir()
    agregar(2)
    assert medir() == con_uno


def test_estoy_en_sala_revalida_titular_bajo_bloqueo(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    otro_user = get_user_model().objects.create_user(username='m08b-otro-sala', password='x', rol='paciente')
    with patch('movil.views_recepcion.ensure_paciente_linked_to_user', return_value=p):
        Paciente.objects.filter(pk=p.pk).update(user=otro_user)
        r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


# ------------------------------------------------------------------ carreras (PostgreSQL)

pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='Requiere bloqueos reales (PostgreSQL).')


def _en_hilos(*fns):
    errores, barrera = [], threading.Barrier(len(fns))

    def correr(fn):
        try:
            barrera.wait(timeout=10)
            fn()
        except Exception as exc:  # noqa: BLE001
            errores.append(exc)
        finally:
            connection.close()

    hilos = [threading.Thread(target=correr, args=(fn,)) for fn in fns]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    return errores


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_dos_ya_voy_una_transicion(mediodia):
    c, u, p = _login_paciente()
    m, rec, puesto = _crear_base()
    ll = _llamado(p, _turno(p, m, rec), puesto)
    ts = _get(c)['llamado_en']
    token = c._credentials['HTTP_AUTHORIZATION']
    codigos = []

    def ya_voy(cuerpo):
        def _f():
            cli = APIClient()
            cli.credentials(HTTP_AUTHORIZATION=token)
            codigos.append(cli.post(URL, cuerpo, format='json').status_code)
        return _f

    errores = _en_hilos(ya_voy({'llegada_id': ll.pk, 'llamado_en': ts}), ya_voy({}))
    assert not errores, errores
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION
    assert all(code in (200, 409) for code in codigos)


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_dos_estoy_en_sala_una_llegada(mediodia):
    c, u, p = _login_paciente()
    m, rec, puesto = _crear_base()
    t = _turno(p, m, rec)
    token = c._credentials['HTTP_AUTHORIZATION']

    def anuncio():
        cli = APIClient()
        cli.credentials(HTTP_AUTHORIZATION=token)
        cli.post(SALA, {'turno_id': t.pk}, format='json')

    errores = _en_hilos(anuncio, anuncio)
    assert not errores, errores
    assert LlegadaRecepcion.objects.filter(turno=t).count() == 1
