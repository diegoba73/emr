"""TURNOS-M03: cobro exclusivo de la app (preparado, apagado) y separación del portal."""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from medicos.models import DisponibilidadMedico, Especialidad, Medico
from movil.models import PagoReservaTurno
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db

PALABRAS_TECNICAS = ('MOBILE_', 'ENABLED', 'flag', 'desactiv', 'token', 'Token')


@pytest.fixture
def flag_on(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    return settings


@pytest.fixture
def flag_off(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    return settings


def _paciente(dni, *, obra='PARTICULAR', afiliado='', plan=''):
    cache.clear()
    U = get_user_model()
    u = U.objects.create_user(username=dni, password='test-password', rol='paciente')
    p = Paciente.objects.create(
        user=u, nombre='M03', apellido='Test', dni=dni, obra_social=os_ref(obra),
        numero_afiliado=afiliado or None, plan_obra_social=plan or '',
    )
    return u, p


def _movil(username):
    cache.clear()
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c, r.data


def _web(u):
    c = APIClient()
    c.force_authenticate(user=u)
    return c


def _medico(nombre, *, tipo='CONSULTA', tipo_recurso='CONSULTORIO', con_recurso=True, user=None):
    m = Medico.objects.create(
        user=user, nombre='Doc', apellido=nombre, matricula=f'M03-{nombre}',
        especialidad=Especialidad.objects.create(nombre=f'Esp {nombre}'),
    )
    rec = None
    if con_recurso:
        rec = Recurso.objects.create(nombre=f'Rec {nombre}', ubicacion='CEHTA',
                                     tipo_recurso=tipo_recurso, activo=True)
    dia = timezone.localdate() + timedelta(days=7)
    h = DisponibilidadMedico.objects.create(
        medico=m, dia_semana=dia.weekday(), hora_inicio=time(9), hora_fin=time(13),
        tipo=tipo, recurso=rec, activo=True,
    )
    return m, rec, h, dia


def _at(dia, hh, mm=0):
    return timezone.make_aware(datetime.combine(dia, time(hh, mm)))


def _post(c, base, h, inicio, **extra):
    return c.post(f'{base}/turnos/reservar-horario/',
                  {'horario_id': h.pk, 'inicio': inicio.isoformat(), **extra}, format='json')


def _sin_texto_tecnico(r):
    texto = str(r.data)
    for palabra in PALABRAS_TECNICAS:
        assert palabra not in texto, texto


# ============================================================ a) portal web intacto

@pytest.mark.parametrize('flag', ['flag_on', 'flag_off'])
def test_portal_particular_y_os_valida_201_con_cualquier_flag(request, flag):
    request.getfixturevalue(flag)
    u, p = _paciente('M03-W1', obra='OSDE', afiliado='123', plan='210')
    m, rec, h, dia = _medico('W1')
    r = _post(_web(u), '/api', h, _at(dia, 9), modalidad_cobertura='PARTICULAR')
    assert r.status_code == 201, r.data
    Turno.objects.filter(pk=r.data['id']).delete()
    r = _post(_web(u), '/api', h, _at(dia, 10), modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 201, r.data
    assert Turno.objects.get(pk=r.data['id']).modalidad_cobertura == 'OBRA_SOCIAL'
    assert not PagoReservaTurno.objects.exists()


@pytest.mark.parametrize('flag', ['flag_on', 'flag_off'])
def test_portal_sin_modalidad_201_con_cualquier_flag(request, flag):
    request.getfixturevalue(flag)
    u, p = _paciente('M03-W2')
    m, rec, h, dia = _medico('W2')
    r = _post(_web(u), '/api', h, _at(dia, 9))
    assert r.status_code == 201, r.data


@pytest.mark.parametrize('flag', ['flag_on', 'flag_off'])
def test_portal_conserva_cobertura_y_tope_global(request, flag):
    request.getfixturevalue(flag)
    u, p = _paciente('M03-W3', obra='OSDE')  # sin afiliado ni plan
    m, rec, h, dia = _medico('W3')
    m2, rec2, h2, _ = _medico('W3b')
    r = _post(_web(u), '/api', h, _at(dia, 9), modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 400
    _sin_texto_tecnico(r)
    assert _post(_web(u), '/api', h, _at(dia, 9), modalidad_cobertura='PARTICULAR').status_code == 201
    r = _post(_web(u), '/api', h2, _at(dia, 11), modalidad_cobertura='PARTICULAR')
    assert r.status_code == 400
    assert 'secretaría' in str(r.data)
    assert Turno.objects.filter(paciente=p).count() == 1


# ======================================================= b) app con cobro encendido

@pytest.mark.parametrize('obra,afiliado,plan,extra,codigo', [
    ('PARTICULAR', '', '', {}, 'modalidad_no_admitida'),                                  # omisión
    ('OSDE', '123', '210', {'modalidad_cobertura': 'OBRA_SOCIAL'}, 'modalidad_no_admitida'),  # OS válida
    ('OSDE', '', '', {'modalidad_cobertura': 'OBRA_SOCIAL'}, 'modalidad_no_admitida'),        # OS incompleta
    ('OSDE', '123', '210', {}, 'modalidad_no_admitida'),                                  # OS por omisión
    ('PARTICULAR', '', '', {'modalidad_cobertura': 'PARTICULAR'}, 'pago_no_disponible'),
])
def test_app_flag_on_no_da_alta(flag_on, obra, afiliado, plan, extra, codigo):
    u, p = _paciente(f'M03-B-{codigo[:4]}-{obra[:2]}{len(extra)}{afiliado[:1]}', obra=obra,
                     afiliado=afiliado, plan=plan)
    m, rec, h, dia = _medico(f'B{p.pk}')
    c, _ = _movil(u.username)
    r = _post(c, '/api/movil', h, _at(dia, 9), **extra)
    assert r.status_code == 400, r.data
    assert str(r.data['code']) == codigo
    assert 'secretaría' in str(r.data['detail'])
    _sin_texto_tecnico(r)
    assert not Turno.objects.filter(paciente=p).exists()
    assert not PagoReservaTurno.objects.exists()


@pytest.mark.parametrize('falso', [
    {'pagado': True}, {'pago_id': 'X1'}, {'monto': '1000'}, {'estado_pago': 'PAGADO'},
])
def test_app_flag_on_falsa_confirmacion_rechazada(flag_on, falso):
    u, p = _paciente(f'M03-F-{next(iter(falso))[:6]}')
    m, rec, h, dia = _medico(f'F{p.pk}')
    c, _ = _movil(u.username)
    r = _post(c, '/api/movil', h, _at(dia, 9), modalidad_cobertura='PARTICULAR', **falso)
    assert r.status_code == 400, r.data
    _sin_texto_tecnico(r)
    assert not Turno.objects.filter(paciente=p).exists()
    assert not PagoReservaTurno.objects.exists()


# ===================================================== c) app sin cobro: compatibilidad

@pytest.mark.parametrize('obra,afiliado,plan,extra', [
    ('PARTICULAR', '', '', {}),
    ('PARTICULAR', '', '', {'modalidad_cobertura': 'PARTICULAR'}),
    ('OSDE', '123', '210', {'modalidad_cobertura': 'OBRA_SOCIAL'}),
    ('OSDE', '123', '210', {}),
])
def test_app_flag_off_reserva_actual_sin_cobro(flag_off, obra, afiliado, plan, extra):
    u, p = _paciente(f'M03-C-{obra[:2]}{len(extra)}', obra=obra, afiliado=afiliado, plan=plan)
    m, rec, h, dia = _medico(f'C{p.pk}')
    c, _ = _movil(u.username)
    r = _post(c, '/api/movil', h, _at(dia, 9), **extra)
    assert r.status_code == 201, r.data
    assert not PagoReservaTurno.objects.exists()


def test_perfil_informa_modo_reserva(settings):
    u, p = _paciente('M03-ME')
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    c, login = _movil(u.username)
    assert login['user']['reserva_consulta'] == {'modo': 'SIN_COBRO', 'disponible': True, 'mensaje': ''}
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    me = c.get('/api/movil/me/').data
    assert me['puede_turnos'] is True  # lectura de turnos intacta
    rc = me['reserva_consulta']
    assert rc['modo'] == 'PARTICULAR_PAGO_TOTAL' and rc['disponible'] is False
    assert 'pago total' in rc['mensaje'] and 'secretaría' in rc['mensaje']
    for palabra in PALABRAS_TECNICAS:
        assert palabra not in rc['mensaje']


def test_perfil_medico_sin_modo_reserva(flag_on):
    U = get_user_model()
    U.objects.create_user(username='M03-DOC', password='test-password', rol='medico')
    c, login = _movil('M03-DOC')
    assert login['user']['reserva_consulta'] is None


# ======================================================== d) estudios: solo lectura

@pytest.mark.parametrize('flag', ['flag_on', 'flag_off'])
def test_app_no_reserva_franjas_que_no_son_consulta(request, flag):
    request.getfixturevalue(flag)
    u, p = _paciente(f'M03-D-{flag[-2:]}')
    c, _ = _movil(u.username)
    casos = [
        _medico(f'D1{flag}', tipo='ESTUDIO', tipo_recurso='SALA_PROCEDIMIENTO'),
        _medico(f'D2{flag}', tipo='CONSULTA', tipo_recurso='SALA_PROCEDIMIENTO'),  # forzado
        _medico(f'D3{flag}', tipo='ESTUDIO', tipo_recurso='CONSULTORIO'),         # forzado
        _medico(f'D4{flag}', tipo='CONSULTA', con_recurso=False),
    ]
    for m, rec, h, dia in casos:
        r = _post(c, '/api/movil', h, _at(dia, 9), modalidad_cobertura='PARTICULAR')
        assert r.status_code == 400, (h.tipo, rec, r.data)
        _sin_texto_tecnico(r)
    assert not Turno.objects.filter(paciente=p).exists()


def test_slots_paciente_solo_consulta_y_estudios_otorgados_visibles():
    u, p = _paciente('M03-S1')
    du = get_user_model().objects.create_user(username='M03-SDOC', password='test-password', rol='medico')
    m, rec, h, dia = _medico('S1', user=du)
    sala = Recurso.objects.create(nombre='Sala M03', tipo_recurso='SALA_PROCEDIMIENTO', activo=True)
    inicio = _at(dia, 10)
    estudio = Turno.objects.create(paciente=p, medico=m, recurso=sala, fecha_hora_inicio=inicio,
                                   fecha_hora_fin=inicio + timedelta(minutes=20),
                                   estado=Turno.Estado.CONFIRMADO)
    c, _ = _movil(u.username)
    base = f'/api/movil/medicos/{m.pk}/slots/?fecha={dia.isoformat()}'
    assert c.get(base + '&tipo=CONSULTA').status_code == 200
    assert c.get(base).status_code == 200
    for q in ('&tipo=ESTUDIO', '&tipo_estudio=1', '&tipo=CONSULTA&tipo_estudio=1'):
        r = c.get(base + q)
        assert r.status_code == 400, q
        assert str(r.data['code']) == 'solo_consulta'
    lista = c.get('/api/movil/turnos/').data
    filas = lista['results'] if isinstance(lista, dict) else lista
    assert any(t['id'] == estudio.pk and t['tipo'] == 'ESTUDIO' for t in filas)
    det = c.get(f'/api/movil/turnos/{estudio.pk}/')
    assert det.status_code == 200 and det.data['tipo'] == 'ESTUDIO'
    # El médico conserva la consulta completa de su agenda.
    cm, _ = _movil('M03-SDOC')
    assert cm.get(base + '&tipo=ESTUDIO').status_code == 200


# ============================================ e) reagenda de un turno ya pagado

def test_reagenda_de_turno_pagado_no_cobra_aunque_se_active(flag_on):
    u, p = _paciente('M03-E1')
    m, rec, h, dia = _medico('E1')
    t = Turno.objects.create(
        paciente=p, medico=m, recurso=rec, fecha_hora_inicio=_at(dia, 9),
        fecha_hora_fin=_at(dia, 9, 20), estado=Turno.Estado.CONFIRMADO,
        origen=Turno.Origen.SISTEMA, modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR,
    )
    PagoReservaTurno.objects.create(paciente=p, turno=t, tipo=PagoReservaTurno.Tipo.CONSULTA,
                                    estado=PagoReservaTurno.Estado.PAGADO)
    c, login = _movil(u.username)
    assert login['user']['reserva_consulta']['disponible'] is False  # no afecta la reagenda
    r = c.post(f'/api/movil/turnos/{t.pk}/reprogramar-horario/',
               {'horario_id': h.pk, 'inicio': _at(dia, 11).isoformat(), 'motivo': 'Cambio'},
               format='json')
    assert r.status_code == 200, r.data
    nuevo = Turno.objects.get(pk=r.data['id'])  # la reagenda genera el turno nuevo
    assert nuevo.fecha_hora_inicio == _at(dia, 11)
    assert nuevo.estado in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO)
    assert PagoReservaTurno.objects.count() == 1
    assert PagoReservaTurno.objects.get().estado == PagoReservaTurno.Estado.PAGADO
