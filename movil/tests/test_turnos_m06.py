"""TURNOS-M06: contratos aditivos del backend para las pantallas móviles de pagos CBU.

- ``/me/`` informa ``puede_verificar_transferencias`` (solo médico con ficha y secretaría
  institucional asignada de sede compatible; nunca paciente, laboratorio ni sin asignación).
- La bandeja de verificación incluye ``medico_nombre`` (secretaría con varios médicos).
- «Mis pagos» separa el recibo (``turno_id`` original) del ``turno_vigente_id`` tras
  reprogramaciones, solo con eslabones del mismo paciente y profesional, sin ciclos.

Datos ficticios; SQLite en memoria.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from movil import reserva_online as svc
from movil.models import AsignacionSecretariaMedico, RetencionTurnoCBU
from movil.tests.test_turnos_m05 import (
    BASE,
    CBU_OK,
    TITULAR,
    _at,
    _entorno,
    _movil,
    _paciente,
    _reservar,
    _secretaria,
    _subir,
    _user,
    flag_on,  # noqa: F401  (fixture)
)
from turnos.models import HistorialReprogramacionTurno, Turno

pytestmark = pytest.mark.django_db


def _confirmada(tag):
    env = _entorno(tag)
    u, p = _paciente(f'M06-{tag}')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    assert _subir(c, ret['id']).status_code == 201
    r = _movil(env['user'].username).post(
        f'{BASE}/{ret["id"]}/confirmar/', {'referencia': f'{tag}-REF1'}, format='json',
    )
    assert r.status_code == 200, r.data
    return env, u, p, c, RetencionTurnoCBU.objects.get(pk=ret['id'])


def _turno_nuevo(original, *, paciente=None, medico=None, horas=1, estado='CONFIRMADO'):
    inicio = original.fecha_hora_inicio + timedelta(hours=horas)
    return Turno.objects.create(
        paciente=paciente or original.paciente,
        medico=medico or original.medico,
        recurso=original.recurso,
        fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20),
        estado=estado,
        modalidad_cobertura='PARTICULAR',
    )


def _reprogramar(anterior, nuevo):
    Turno.objects.filter(pk=anterior.pk).update(estado='CANCELADO')
    HistorialReprogramacionTurno.objects.create(turno_anterior=anterior, turno_nuevo=nuevo, motivo='Ficticio')


# ============================================================ perfil

def test_perfil_capacidad_verificador_por_rol_asignacion_y_sede(flag_on):
    # Médico sin sedes propias: la sede la define el consultorio (misma regla que la bandeja).
    env = _entorno('CAP', ubicacion='CEHTA')
    u, _ = _paciente('M06-CAP')
    _secretaria('m06-sec-ok', env['medico'], sedes=['CEHTA'])
    _secretaria('m06-sec-sin', env['medico'], asignar=False)
    _secretaria('m06-sec-icpl', env['medico'], sedes=['ICPL'])
    baja = _secretaria('m06-sec-baja', env['medico'])
    AsignacionSecretariaMedico.objects.filter(secretaria=baja).update(activo=False)
    _secretaria('m06-sec-lab', env['medico'], rol='secretaria_lab')
    _user('m06-lab', 'laboratorio')
    _user('m06-doc-sin-ficha', 'medico')

    esperado = {
        env['user'].username: True,
        'm06-sec-ok': True,
        'm06-sec-sin': False,
        'm06-sec-icpl': False,
        'm06-sec-baja': False,
        'm06-sec-lab': False,
        'm06-lab': False,
        'm06-doc-sin-ficha': False,
        u.username: False,
    }
    for username, valor in esperado.items():
        me = _movil(username).get('/api/movil/me/')
        assert me.status_code == 200
        assert me.data['puede_verificar_transferencias'] is valor, username
    # Aditivo: no amplía ``puede_turnos`` (la secretaría sigue sin agenda en la app).
    assert _movil('m06-sec-ok').get('/api/movil/me/').data['puede_turnos'] is False


def test_perfil_capacidad_no_depende_del_flag(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    env = _entorno('CAPOFF')
    me = _movil(env['user'].username).get('/api/movil/me/').data
    # Con el piloto apagado el verificador conserva el acceso a reservas en trámite.
    assert me['puede_verificar_transferencias'] is True
    assert me['reserva_consulta'] is None  # médico: sin modo de reserva de paciente


# ============================================================ bandeja

def test_bandeja_incluye_medico_nombre_sin_datos_bancarios(flag_on):
    env_a = _entorno('NOMA')
    env_b = _entorno('NOMB', ubicacion=env_a['recurso'].ubicacion)
    sec = _secretaria('m06-sec-multi', env_a['medico'])
    AsignacionSecretariaMedico.objects.create(medico=env_b['medico'], secretaria=sec, activo=True)
    ids = {}
    for env, tag in ((env_a, 'A'), (env_b, 'B')):
        u, _ = _paciente(f'M06-NOM{tag}')
        c = _movil(u.username)
        ret = _reservar(c, env, _at(env['dia'], 9))
        _subir(c, ret['id'])
        ids[ret['id']] = env['medico']
    data = _movil(sec.username).get(f'{BASE}/verificacion/').data
    assert {x['id'] for x in data['reservas']} == set(ids)
    for item in data['reservas']:
        m = ids[item['id']]
        assert item['medico_nombre'] == f'{m.nombre} {m.apellido}'
        assert item['medico_id'] == m.pk
    assert CBU_OK not in str(data) and TITULAR not in str(data)
    # La respuesta de una acción también lo informa.
    rid = next(iter(ids))
    r = _movil(sec.username).post(f'{BASE}/{rid}/corregir/', {'motivo': 'Falta la fecha'}, format='json')
    assert r.status_code == 200 and r.data['medico_nombre'] == f'{ids[rid].nombre} {ids[rid].apellido}'


# ============================================================ turno vigente

def test_mis_pagos_separa_recibo_y_turno_vigente_tras_reprogramar(flag_on):
    env, u, p, c, ret = _confirmada('VIG')
    original = ret.turno
    mias = c.get(f'{BASE}/').data['reservas']
    assert mias[0]['turno_id'] == original.pk and mias[0]['turno_vigente_id'] == original.pk

    t2 = _turno_nuevo(original, horas=1)
    _reprogramar(original, t2)
    t3 = _turno_nuevo(t2, horas=1)
    _reprogramar(t2, t3)
    mias = c.get(f'{BASE}/').data['reservas']
    # Recibo: el turno ORIGINAL; enlace: el vigente.
    assert mias[0]['turno_id'] == original.pk and mias[0]['turno_vigente_id'] == t3.pk
    assert c.get(f'/api/movil/turnos/{t3.pk}/').status_code == 200

    # Último turno cancelado: sin enlace (el recibo se conserva).
    Turno.objects.filter(pk=t3.pk).update(estado='CANCELADO')
    mias = c.get(f'{BASE}/').data['reservas']
    assert mias[0]['turno_id'] == original.pk and mias[0]['turno_vigente_id'] is None


def test_turno_vigente_no_sigue_eslabones_ajenos_ni_ciclos(flag_on):
    env, u, p, c, ret = _confirmada('AJE')
    original = ret.turno
    _, otro_paciente = _paciente('M06-AJE-OTRO')
    otro_env = _entorno('AJE2')

    # Eslabón a otro paciente: se ignora (nunca un id ajeno).
    ajeno = _turno_nuevo(original, paciente=otro_paciente, horas=2)
    HistorialReprogramacionTurno.objects.create(turno_anterior=original, turno_nuevo=ajeno, motivo='x')
    assert svc.turno_vigente_id(ret) == original.pk

    # Eslabón a otro profesional: se ignora.
    otro_medico = _turno_nuevo(original, medico=otro_env['medico'], horas=3)
    HistorialReprogramacionTurno.objects.create(turno_anterior=original, turno_nuevo=otro_medico, motivo='x')
    assert svc.turno_vigente_id(ret) == original.pk

    # Ciclo t2 → t3 → t2: termina sin colgarse y devuelve un turno propio vigente.
    t2 = _turno_nuevo(original, horas=4)
    _reprogramar(original, t2)
    t3 = _turno_nuevo(t2, horas=1)
    _reprogramar(t2, t3)
    Turno.objects.filter(pk=t2.pk).update(estado='CONFIRMADO')
    HistorialReprogramacionTurno.objects.create(turno_anterior=t3, turno_nuevo=t2, motivo='ciclo')
    vigente = svc.turno_vigente_id(ret)
    assert vigente in {t2.pk, t3.pk}
    assert Turno.objects.get(pk=vigente).paciente_id == p.pk

    mias = c.get(f'{BASE}/').data['reservas']
    assert mias[0]['turno_vigente_id'] not in {ajeno.pk, otro_medico.pk}


def test_turno_vigente_nulo_si_no_confirmada(flag_on):
    env = _entorno('NOC')
    u, _ = _paciente('M06-NOC')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    mias = c.get(f'{BASE}/').data['reservas']
    assert mias[0]['id'] == ret['id']
    assert mias[0]['turno_id'] is None and mias[0]['turno_vigente_id'] is None
