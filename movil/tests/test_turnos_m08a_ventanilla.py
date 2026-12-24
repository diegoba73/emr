"""TURNOS-M08a: alta de consulta en ventanilla (origen PRESENCIAL) — solo servidor.

- Secretaría elige ``origen`` y ``modalidad_cobertura`` (PARTICULAR / OBRA_SOCIAL).
- ``origen=PRESENCIAL`` explícito nace RESERVADO (aviso de la víspera, M07); sin origen
  o con SISTEMA/TELEFONO, CONFIRMADO como antes.
- PATCH/PUT no recalifica el origen ni cambia la cobertura de un turno pagado por la app;
  no hay forma de simular un pago. Reprogramar conserva origen y cobertura.
- Sede del recurso en alta, edición y reprogramación; roles ajenos sin escritura.
- Portal web del paciente intacto.

Datos ficticios, sin red.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from auditoria.models import AuditEvent
from movil.avisos_turno import TIPO_PRESENCIAL, clasificar_aviso
from movil.models import PagoReservaTurno
from movil.tests.test_turnos_m05 import _at, _entorno, _paciente, _user, _web
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _sin_canales(settings):
    settings.MOBILE_PUSH_ENABLED = False


def _alta(user, p, env, hh=9, mm=0, **extra):
    return _web(user).post('/api/turnos/', {
        'paciente_id': p.pk if p else None,
        'medico_id': env['medico'].pk,
        'recurso_id': env['recurso'].pk,
        'fecha_hora_inicio': _at(env['dia'], hh, mm).isoformat(),
        'fecha_hora_fin': _at(env['dia'], hh, mm + 20).isoformat(),
        **extra,
    }, format='json')


def _ultimo_audit_create(turno_id):
    return AuditEvent.objects.filter(
        entity_type='turnos.Turno', entity_id=str(turno_id), action='CREATE',
    ).order_by('-id').first()


# ============================================================ alta de ventanilla

@pytest.mark.parametrize('cobertura', ['PARTICULAR', 'OBRA_SOCIAL'])
def test_ventanilla_presencial_nace_reservado_con_cobertura(
    cobertura, django_capture_on_commit_callbacks
):
    env = _entorno(f'V{cobertura[:3]}')
    _, p = _paciente(f'M08A-V{cobertura[:3]}')
    sec = _user(f'sec-v-{cobertura}', 'secretaria')
    with django_capture_on_commit_callbacks(execute=True):
        r = _alta(sec, p, env, origen='PRESENCIAL', modalidad_cobertura=cobertura)
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'RESERVADO'
    assert r.data['origen'] == 'PRESENCIAL' and r.data['modalidad_cobertura'] == cobertura
    t = Turno.objects.get(pk=r.data['id'])
    assert t.asistencia_confirmada_en is None and not t.requiere_aceptacion_paciente
    # Se ofrece el aviso PRESENCIAL de la víspera (M07); no es "pagado por app".
    assert clasificar_aviso(t) == TIPO_PRESENCIAL
    assert not PagoReservaTurno.objects.filter(turno=t).exists()
    ev = _ultimo_audit_create(t.pk)
    assert ev is not None
    assert ev.metadata.get('origen') == 'PRESENCIAL'
    assert ev.metadata.get('modalidad_cobertura') == cobertura
    assert ev.metadata.get('estado_alta') == 'RESERVADO'
    assert p.dni not in str(ev.metadata)


@pytest.mark.parametrize('extra, origen', [
    ({}, 'SISTEMA'),
    ({'origen': 'SISTEMA'}, 'SISTEMA'),
    ({'origen': 'TELEFONO', 'modalidad_cobertura': 'OBRA_SOCIAL'}, 'TELEFONO'),
])
def test_alta_sin_presencial_sigue_confirmado(extra, origen):
    tag = origen[:3] + str(len(extra))
    env = _entorno(f'C{tag}')
    _, p = _paciente(f'M08A-C{tag}')
    sec = _user(f'sec-c-{tag}', 'secretaria')
    r = _alta(sec, p, env, **extra)
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'CONFIRMADO' and r.data['origen'] == origen
    assert r.data['modalidad_cobertura'] == extra.get('modalidad_cobertura', '')


def test_presencial_exige_paciente_y_no_acepta_estado_del_cliente():
    env = _entorno('VPAC')
    sec = _user('sec-vpac', 'secretaria')
    r = _alta(sec, None, env, origen='PRESENCIAL')
    assert r.status_code == 400 and 'paciente_id' in r.data
    _, p = _paciente('M08A-VPAC')
    # El estado lo fija el servidor: CONFIRMADO enviado por el cliente no salta el aviso.
    r = _alta(sec, p, env, origen='PRESENCIAL', estado='CONFIRMADO')
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'RESERVADO'


def test_secretaria_confirma_en_persona_el_turno_de_ventanilla():
    env = _entorno('VCONF')
    _, p = _paciente('M08A-VCONF')
    sec = _user('sec-vconf', 'secretaria')
    r = _alta(sec, p, env, origen='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    tid = r.data['id']
    r = _web(sec).post(f'/api/turnos/{tid}/confirmar/', {}, format='json')
    assert r.status_code == 200, r.data
    t = Turno.objects.get(pk=tid)
    assert t.estado == 'CONFIRMADO' and t.origen == 'PRESENCIAL'


# ============================================================ PATCH / PUT protegidos

def _turno_ventanilla(tag, cobertura='PARTICULAR'):
    env = _entorno(tag)
    _, p = _paciente(f'M08A-{tag}')
    sec = _user(f'sec-{tag}', 'secretaria')
    r = _alta(sec, p, env, origen='PRESENCIAL', modalidad_cobertura=cobertura)
    assert r.status_code == 201, r.data
    return env, p, sec, Turno.objects.get(pk=r.data['id'])


@pytest.mark.parametrize('nuevo', ['SISTEMA', 'TELEFONO'])
def test_patch_no_recalifica_origen(nuevo):
    env, p, sec, t = _turno_ventanilla(f'PO{nuevo[:3]}')
    r = _web(sec).patch(f'/api/turnos/{t.pk}/', {'origen': nuevo}, format='json')
    assert r.status_code == 400 and 'origen' in r.data
    t.refresh_from_db()
    assert t.origen == 'PRESENCIAL'
    # Mismo valor: idempotente.
    r = _web(sec).patch(f'/api/turnos/{t.pk}/', {'origen': 'PRESENCIAL'}, format='json')
    assert r.status_code == 200, r.data


def test_patch_tampoco_vuelve_presencial_un_historico():
    env = _entorno('POHIS')
    _, p = _paciente('M08A-POHIS')
    sec = _user('sec-pohis', 'secretaria')
    r = _alta(sec, p, env, origen='TELEFONO')
    tid = r.data['id']
    r = _web(sec).patch(f'/api/turnos/{tid}/', {'origen': 'PRESENCIAL'}, format='json')
    assert r.status_code == 400
    assert Turno.objects.get(pk=tid).origen == 'TELEFONO'


def test_put_no_recalifica_origen():
    env, p, sec, t = _turno_ventanilla('PUTO')
    payload = {
        'paciente_id': p.pk, 'medico_id': env['medico'].pk, 'recurso_id': env['recurso'].pk,
        'fecha_hora_inicio': t.fecha_hora_inicio.isoformat(),
        'fecha_hora_fin': t.fecha_hora_fin.isoformat(),
        'origen': 'SISTEMA', 'modalidad_cobertura': 'PARTICULAR',
    }
    r = _web(sec).put(f'/api/turnos/{t.pk}/', payload, format='json')
    assert r.status_code == 400 and 'origen' in r.data
    t.refresh_from_db()
    assert t.origen == 'PRESENCIAL'


def test_patch_cobertura_permitido_sin_pago_y_bloqueado_con_pago_app():
    env, p, sec, t = _turno_ventanilla('PCOB')
    r = _web(sec).patch(f'/api/turnos/{t.pk}/', {'modalidad_cobertura': 'OBRA_SOCIAL'},
                        format='json')
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert t.modalidad_cobertura == 'OBRA_SOCIAL'

    # Turno con pago de la app: la cobertura queda fija (no se altera el pago).
    env2 = _entorno('PCOB2')
    _, p2 = _paciente('M08A-PCOB2')
    pagado = Turno.objects.create(
        paciente=p2, medico=env2['medico'], recurso=env2['recurso'],
        fecha_hora_inicio=_at(env2['dia'], 10), fecha_hora_fin=_at(env2['dia'], 10, 20),
        estado=Turno.Estado.CONFIRMADO, origen=Turno.Origen.SISTEMA,
        modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR,
    )
    PagoReservaTurno.objects.create(
        paciente=p2, turno=pagado, tipo=PagoReservaTurno.Tipo.CONSULTA,
        estado=PagoReservaTurno.Estado.PAGADO,
    )
    adm = _user('adm-pcob', 'admin', is_staff=True)
    for actor in (sec, adm):
        r = _web(actor).patch(f'/api/turnos/{pagado.pk}/', {'modalidad_cobertura': 'OBRA_SOCIAL'},
                              format='json')
        assert r.status_code == 400 and 'modalidad_cobertura' in r.data
    pagado.refresh_from_db()
    assert pagado.modalidad_cobertura == 'PARTICULAR'


def test_no_se_puede_simular_pago_online():
    env, p, sec, t = _turno_ventanilla('SIMP')
    r = _web(sec).patch(f'/api/turnos/{t.pk}/', {
        'pagado': True, 'pago_estado': 'PAGADO', 'estado_pago': 'PAGADO',
        'asistencia_confirmada_en': '2030-01-01T10:00:00Z',
        'requiere_aceptacion_paciente': True,
    }, format='json')
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert not PagoReservaTurno.objects.filter(turno=t).exists()
    assert t.asistencia_confirmada_en is None and not t.requiere_aceptacion_paciente
    assert clasificar_aviso(t) == TIPO_PRESENCIAL  # sigue siendo ventanilla, no "pagado"
    # Alta con campos de pago: tampoco crea pago.
    _, p2 = _paciente('M08A-SIMP2')
    r = _alta(sec, p2, env, 11, origen='SISTEMA', modalidad_cobertura='PARTICULAR',
              pagado=True, pago_estado='PAGADO')
    assert r.status_code == 201, r.data
    assert not PagoReservaTurno.objects.filter(turno_id=r.data['id']).exists()


# ============================================================ reprogramación

def test_reprogramar_consulta_conserva_origen_y_cobertura():
    env, p, sec, t = _turno_ventanilla('REPR', cobertura='OBRA_SOCIAL')
    nuevo_ini = _at(env['dia'], 11)
    body = {
        'fecha_hora_inicio': nuevo_ini.isoformat(),
        'fecha_hora_fin': (nuevo_ini + timedelta(minutes=20)).isoformat(),
        'motivo': 'Pedido del paciente en ventanilla',
    }
    # Intentar cambiar origen o cobertura en la reprogramación: 400, sin cambios.
    for extra in ({'origen': 'SISTEMA'}, {'modalidad_cobertura': 'PARTICULAR'}):
        r = _web(sec).post(f'/api/turnos/{t.pk}/reprogramar/', {**body, **extra}, format='json')
        assert r.status_code == 400, r.data
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'
    r = _web(sec).post(f'/api/turnos/{t.pk}/reprogramar/', body, format='json')
    assert r.status_code == 200, r.data
    nuevo = Turno.objects.exclude(pk=t.pk).get(paciente=p, estado__in=['RESERVADO', 'CONFIRMADO'])
    assert nuevo.origen == 'PRESENCIAL' and nuevo.modalidad_cobertura == 'OBRA_SOCIAL'


# ============================================================ sede y roles

def test_sede_ajena_en_alta_edicion_y_reprogramacion():
    env = _entorno('SEDE', ubicacion='CEHTA')
    _, p = _paciente('M08A-SEDE')
    sec_icpl = _user('sec-icpl-m08', 'secretaria', sedes=['ICPL'])
    r = _alta(sec_icpl, p, env, origen='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    assert r.status_code == 400 and 'recurso_id' in r.data
    assert not Turno.objects.filter(paciente=p).exists()

    sec_cehta = _user('sec-cehta-m08', 'secretaria', sedes=['CEHTA'])
    r = _alta(sec_cehta, p, env, origen='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    assert r.status_code == 201, r.data
    tid = r.data['id']
    otra = Recurso.objects.create(
        nombre='Cons ICPL M08', ubicacion='ICPL', tipo_recurso='CONSULTORIO', activo=True,
    )
    r = _web(sec_cehta).patch(f'/api/turnos/{tid}/', {'recurso_id': otra.pk}, format='json')
    assert r.status_code == 400
    assert Turno.objects.get(pk=tid).recurso_id == env['recurso'].pk
    ini = _at(env['dia'], 12)
    r = _web(sec_cehta).post(f'/api/turnos/{tid}/reprogramar/', {
        'fecha_hora_inicio': ini.isoformat(),
        'fecha_hora_fin': (ini + timedelta(minutes=20)).isoformat(),
        'motivo': 'Cambio', 'recurso_id': otra.pk,
    }, format='json')
    assert r.status_code == 400 and 'recurso_id' in r.data
    # Secretaría de otra sede no ve ni edita el turno.
    r = _web(sec_icpl).patch(f'/api/turnos/{tid}/', {'modalidad_cobertura': 'OBRA_SOCIAL'},
                             format='json')
    assert r.status_code == 404


@pytest.mark.parametrize('rol', ['enfermeria', 'laboratorio', 'medico', 'paciente'])
def test_roles_ajenos_no_dan_turno_de_ventanilla(rol):
    env = _entorno(f'R{rol[:4]}')
    _, p = _paciente(f'M08A-R{rol[:4]}')
    u = _user(f'u-{rol}-m08', rol)
    r = _alta(u, p, env, origen='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    assert r.status_code == 403
    assert not Turno.objects.filter(paciente=p).exists()


# ============================================================ portal intacto

def test_portal_web_paciente_sin_cambios():
    env = _entorno('PORT')
    u, p = _paciente('M08A-PORT')
    c = _web(u)
    ini = _at(env['dia'], 9)
    # El portal no admite origen: el canal lo fija el servidor.
    r = c.post('/api/turnos/reservar-horario/', {
        'horario_id': env['horario'].pk, 'inicio': ini.isoformat(), 'origen': 'PRESENCIAL',
    }, format='json')
    assert r.status_code == 400
    r = c.post('/api/turnos/reservar-horario/', {
        'horario_id': env['horario'].pk, 'inicio': ini.isoformat(),
    }, format='json')
    assert r.status_code == 201, r.data
    assert r.data['origen'] == 'SISTEMA'
