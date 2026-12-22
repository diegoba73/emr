"""TURNOS-M08a (revisión Codex): sede del recurso final y PATCH bajo cerrojo — servidor.

1. Reprogramación del personal con sedes limitadas: la sede se exige sobre el recurso
   FINAL resuelto por la franja publicada (con o sin ``recurso_id``), antes de guardar el
   turno nuevo o cancelar el original. ``slots-reprogramacion`` filtra franjas de otra
   sede. Pacientes (portal/app) no quedan alcanzados por esa restricción.
2. PUT/PATCH del personal: el turno se bloquea ANTES de leer la instancia y validar el
   serializer. Una respuesta móvil de asistencia (ASISTIRÉ / NO ASISTIRÉ) ya aplicada no
   se pisa: no se borra ``asistencia_confirmada_en`` ni se reactiva un CANCELADO, y la
   auditoría de ambos lados queda.

Concurrencia: intercalación simulada de forma determinística (la respuesta móvil se
aplica justo antes de que la edición tome el cerrojo) + orden cerrojo → serializer.
Los hilos reales en PostgreSQL quedan para la regresión de Codex.

Datos ficticios, sin red.
"""
from __future__ import annotations

from datetime import time, timedelta

import pytest

from auditoria.models import AuditEvent
from medicos.models import DisponibilidadMedico
from movil import avisos_turno as av
from movil.tests.test_turnos_m05 import _at, _entorno, _user, _web
from movil.tests.test_turnos_m07a import (  # noqa: F401  (consultorio/medico/reloj = fixtures)
    _movil,
    _paciente,
    _responder,
    _turno,
    _vispera,
    consultorio,
    medico,
    reloj,
)
from turnos.models import Recurso, Turno
from turnos.views import TurnoViewSet

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _sin_canales(settings):
    settings.MOBILE_PUSH_ENABLED = False


# ============================================================ 1. sede del recurso final

def _medico_con_franja_en_otra_sede(tag):
    """Médico con franja CONSULTA 9–13 en CEHTA (sede A) y 14–18 en ICPL (sede B)."""
    env = _entorno(tag, ubicacion='CEHTA')
    rec_b = Recurso.objects.create(
        nombre=f'Cons B {tag}', ubicacion='ICPL', tipo_recurso='CONSULTORIO', activo=True,
    )
    DisponibilidadMedico.objects.create(
        medico=env['medico'], dia_semana=env['dia'].weekday(), hora_inicio=time(14),
        hora_fin=time(18), tipo='CONSULTA', recurso=rec_b, activo=True,
    )
    return env, rec_b


def _turno_sede_a(env, tag, hh=9):
    _, p = _paciente()
    return Turno.objects.create(
        paciente=p, medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=_at(env['dia'], hh), fecha_hora_fin=_at(env['dia'], hh, 20),
        estado=Turno.Estado.CONFIRMADO, origen=Turno.Origen.PRESENCIAL,
        motivo_reserva=f'Control {tag}',
    )


def _reprogramar(user, turno, inicio, **extra):
    return _web(user).post(f'/api/turnos/{turno.pk}/reprogramar/', {
        'fecha_hora_inicio': inicio.isoformat(),
        'fecha_hora_fin': (inicio + timedelta(minutes=20)).isoformat(),
        'motivo': 'Cambio pedido en ventanilla',
        **extra,
    }, format='json')


def test_reprogramar_sin_recurso_id_a_franja_de_otra_sede_no_mueve_ni_anula():
    env, rec_b = _medico_con_franja_en_otra_sede('RFS1')
    t = _turno_sede_a(env, 'RFS1')
    sec_a = _user('sec-a-rfs1', 'secretaria', sedes=['CEHTA'])
    n_turnos = Turno.objects.count()

    # Omitiendo recurso_id: la franja resuelve el consultorio de ICPL → 400 sin efectos.
    r = _reprogramar(sec_a, t, _at(env['dia'], 15))
    assert r.status_code == 400 and 'recurso_id' in r.data, r.data
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO' and t.recurso_id == env['recurso'].pk
    assert Turno.objects.count() == n_turnos  # no se creó el turno nuevo
    assert not AuditEvent.objects.filter(
        entity_type='turnos.Turno', entity_id=str(t.pk), metadata__view__icontains='reprogramar',
    ).exists()

    # Enviando el recurso de B explícitamente: también 400 (control previo).
    r = _reprogramar(sec_a, t, _at(env['dia'], 15), recurso_id=rec_b.pk)
    assert r.status_code == 400 and 'recurso_id' in r.data
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO'

    # Dentro de su sede (franja A) sí reprograma.
    r = _reprogramar(sec_a, t, _at(env['dia'], 11))
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert t.estado == 'CANCELADO'
    nuevo = Turno.objects.get(pk=r.data['turno']['id'])
    assert nuevo.recurso_id == env['recurso'].pk and nuevo.origen == 'PRESENCIAL'


def test_reprogramar_sin_sedes_o_admin_puede_ir_a_otra_sede():
    env, rec_b = _medico_con_franja_en_otra_sede('RFS2')
    t = _turno_sede_a(env, 'RFS2')
    adm = _user('adm-rfs2', 'admin', is_staff=True, sedes=['CEHTA'])  # admin = sin filtro
    r = _reprogramar(adm, t, _at(env['dia'], 15))
    assert r.status_code == 200, r.data
    assert Turno.objects.get(pk=r.data['turno']['id']).recurso_id == rec_b.pk


def test_slots_reprogramacion_filtra_franjas_de_otra_sede():
    env, rec_b = _medico_con_franja_en_otra_sede('RFS3')
    t = _turno_sede_a(env, 'RFS3')
    url = f'/api/turnos/{t.pk}/slots-reprogramacion/?fecha={env["dia"].isoformat()}'

    sec_a = _user('sec-a-rfs3', 'secretaria', sedes=['CEHTA'])
    r = _web(sec_a).get(url)
    assert r.status_code == 200, r.data
    recursos = {s['recurso_id'] for s in r.data['slots']}
    assert recursos and recursos <= {env['recurso'].pk}
    assert rec_b.pk not in recursos

    # Secretaría sin sedes (retrocompat): ve ambas franjas, como antes.
    sec_libre = _user('sec-libre-rfs3', 'secretaria')
    r = _web(sec_libre).get(url)
    assert {s['recurso_id'] for s in r.data['slots']} == {env['recurso'].pk, rec_b.pk}


def test_restriccion_de_sede_no_alcanza_al_paciente():
    """El circuito del paciente no hereda la restricción de sede del personal."""
    u_pac, _ = _paciente()
    u_pac.sedes = ['ICPL']
    u_pac.save(update_fields=['sedes'])
    vista = TurnoViewSet()
    assert vista._sedes_personal(u_pac) is None
    assert vista._validador_sede_reprogramacion(u_pac) is None
    sec = _user('sec-rfs4', 'secretaria', sedes=['ICPL'])
    assert vista._sedes_personal(sec) == ['ICPL']
    assert callable(vista._validador_sede_reprogramacion(sec))


# ============================================================ 2. PATCH/PUT bajo cerrojo

def _intercalar_respuesta_antes_del_cerrojo(monkeypatch, cliente_movil, turno, respuesta):
    """La respuesta móvil se confirma justo antes de que la edición tome el cerrojo.

    Registra además el orden cerrojo → construcción del serializer sobre la instancia.
    """
    orden: list[str] = []
    original_lock = TurnoViewSet._get_turno_locked_for_estado_action
    original_ser = TurnoViewSet.get_serializer
    estado = {'hecho': False}

    def lock(self, pk):
        if not estado['hecho']:
            estado['hecho'] = True
            r = _responder(cliente_movil, turno, respuesta)
            assert r.status_code == 200 and r.data['applied'] is True, r.data
        orden.append('lock')
        return original_lock(self, pk)

    def get_serializer(self, *args, **kwargs):
        if args and isinstance(args[0], Turno) and 'data' in kwargs:
            orden.append('serializer')
            # La instancia que valida y guarda el serializer es la fresca (post-cerrojo).
            orden.append(f'estado={args[0].estado}')
        return original_ser(self, *args, **kwargs)

    monkeypatch.setattr(TurnoViewSet, '_get_turno_locked_for_estado_action', lock)
    monkeypatch.setattr(TurnoViewSet, 'get_serializer', get_serializer)
    return orden


def _editar_motivo(metodo, sec, t, p, medico, consultorio, on_commit):
    """PATCH o PUT del personal (solo motivo), ejecutando la auditoría on_commit."""
    with on_commit(execute=True):
        if metodo == 'patch':
            return _web(sec).patch(f'/api/turnos/{t.pk}/', {'motivo_reserva': 'Motivo editado'},
                                   format='json')
        return _web(sec).put(f'/api/turnos/{t.pk}/', {
            'paciente_id': p.pk, 'medico_id': medico.pk, 'recurso_id': consultorio.pk,
            'fecha_hora_inicio': t.fecha_hora_inicio.isoformat(),
            'fecha_hora_fin': t.fecha_hora_fin.isoformat(),
            'motivo_reserva': 'Motivo editado',
        }, format='json')


def _audit_update_staff(turno_id):
    return AuditEvent.objects.filter(
        entity_type='turnos.Turno', entity_id=str(turno_id), action='UPDATE',
        metadata__view='TurnoViewSet.perform_update',
    )


@pytest.mark.parametrize('metodo', ['patch', 'put'])
def test_edicion_concurrente_con_asistire_no_borra_confirmacion(
    reloj, medico, consultorio, monkeypatch, metodo, django_capture_on_commit_callbacks
):
    on_commit = django_capture_on_commit_callbacks
    u, p = _paciente()
    t = _turno(p, medico, consultorio)  # PRESENCIAL RESERVADO
    c = _movil(u)
    reloj(_vispera(t, 13))
    sec = _user(f'sec-asis-{metodo}', 'secretaria', sedes=['CEHTA'])
    orden = _intercalar_respuesta_antes_del_cerrojo(monkeypatch, c, t, 'ASISTIRE')

    r = _editar_motivo(metodo, sec, t, p, medico, consultorio, on_commit)
    assert r.status_code == 200, r.data
    assert orden[:3] == ['lock', 'serializer', 'estado=CONFIRMADO']

    t.refresh_from_db()
    assert t.motivo_reserva == 'Motivo editado'
    assert t.estado == 'CONFIRMADO' and t.asistencia_confirmada_en is not None
    assert r.data['estado'] == 'CONFIRMADO'
    # Auditoría de ambos lados, sin PHI.
    ev_pac = AuditEvent.objects.get(
        entity_type='turnos.Turno', entity_id=str(t.pk), metadata__accion=av.ACCION_AUDIT_RESPUESTA,
    )
    assert ev_pac.metadata['respuesta'] == 'ASISTIRE'
    ev_sec = _audit_update_staff(t.pk).latest('id')
    assert ev_sec.actor_id == sec.pk
    assert p.dni not in str(ev_sec.metadata)


@pytest.mark.parametrize('metodo', ['patch', 'put'])
def test_edicion_concurrente_con_no_asistire_no_reactiva_cancelado(
    reloj, medico, consultorio, monkeypatch, metodo, django_capture_on_commit_callbacks
):
    on_commit = django_capture_on_commit_callbacks
    u, p = _paciente()
    t = _turno(p, medico, consultorio, estado=Turno.Estado.CONFIRMADO)
    c = _movil(u)
    reloj(_vispera(t, 18))
    sec = _user(f'sec-noasis-{metodo}', 'secretaria')
    orden = _intercalar_respuesta_antes_del_cerrojo(monkeypatch, c, t, 'NO_ASISTIRE')

    r = _editar_motivo(metodo, sec, t, p, medico, consultorio, on_commit)
    assert r.status_code == 200, r.data
    assert orden[:3] == ['lock', 'serializer', 'estado=CANCELADO']

    t.refresh_from_db()
    assert t.estado == 'CANCELADO'  # no se reactiva con una copia vieja de la fila
    assert av.evidencia_no_asistire(u, t)
    assert AuditEvent.objects.filter(
        entity_type='turnos.Turno', entity_id=str(t.pk), metadata__accion=av.ACCION_AUDIT_RESPUESTA,
        metadata__respuesta='NO_ASISTIRE',
    ).exists()
    assert _audit_update_staff(t.pk).exists()


def test_patch_valida_sede_vigente_y_destino_bajo_cerrojo(monkeypatch):
    """Si el turno pasó a otra sede antes del cerrojo, la edición no se aplica."""
    env = _entorno('PSED', ubicacion='CEHTA')
    _, p = _paciente()
    t = Turno.objects.create(
        paciente=p, medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=_at(env['dia'], 9), fecha_hora_fin=_at(env['dia'], 9, 20),
        estado=Turno.Estado.CONFIRMADO, motivo_reserva='Original',
    )
    sec = _user('sec-psed', 'secretaria', sedes=['CEHTA'])
    original_lock = TurnoViewSet._get_turno_locked_for_estado_action

    def lock(self, pk):
        obj = original_lock(self, pk)
        # Cambio concurrente ya confirmado: el consultorio del turno pasa a ICPL.
        Recurso.objects.filter(pk=env['recurso'].pk).update(ubicacion='ICPL')
        return obj

    monkeypatch.setattr(TurnoViewSet, '_get_turno_locked_for_estado_action', lock)
    r = _web(sec).patch(f'/api/turnos/{t.pk}/', {'motivo_reserva': 'Editado'}, format='json')
    assert r.status_code == 404  # la instancia fresca ya no es visible para su sede
    t.refresh_from_db()
    assert t.motivo_reserva == 'Original'
    assert not _audit_update_staff(t.pk).exists()


def test_patch_destino_fijado_por_franja_de_otra_sede_rechazado():
    """Cambiar el horario a una franja de B (sin enviar recurso) no se guarda.

    Ya lo cubría la regla de franja (el consultorio debe ser el de la agenda); queda
    además el control de sede del recurso final dentro de la operación.
    """
    env, rec_b = _medico_con_franja_en_otra_sede('PDST')
    t = _turno_sede_a(env, 'PDST')
    sec_a = _user('sec-a-pdst', 'secretaria', sedes=['CEHTA'])
    ini = _at(env['dia'], 15)
    r = _web(sec_a).patch(f'/api/turnos/{t.pk}/', {
        'fecha_hora_inicio': ini.isoformat(),
        'fecha_hora_fin': (ini + timedelta(minutes=20)).isoformat(),
    }, format='json')
    assert r.status_code == 400, r.data
    t.refresh_from_db()
    assert t.recurso_id == env['recurso'].pk and t.fecha_hora_inicio == _at(env['dia'], 9)
    # Enviando el recurso de B: rechazo por sede.
    r = _web(sec_a).patch(f'/api/turnos/{t.pk}/', {
        'fecha_hora_inicio': ini.isoformat(),
        'fecha_hora_fin': (ini + timedelta(minutes=20)).isoformat(),
        'recurso_id': rec_b.pk,
    }, format='json')
    assert r.status_code == 400 and 'recurso_id' in r.data, r.data
    t.refresh_from_db()
    assert t.recurso_id == env['recurso'].pk


@pytest.mark.parametrize('rol, esperado', [('medico', 403), ('paciente', 403),
                                           ('enfermeria', 403), ('laboratorio', 403)])
def test_roles_sin_gestion_siguen_sin_editar(medico, consultorio, rol, esperado):
    _, p = _paciente()
    t = _turno(p, medico, consultorio)
    u = _user(f'u-{rol}-m08rev', rol)
    r = _web(u).patch(f'/api/turnos/{t.pk}/', {'motivo_reserva': 'x'}, format='json')
    assert r.status_code in (esperado, 404)
    t.refresh_from_db()
    assert t.motivo_reserva != 'x'
