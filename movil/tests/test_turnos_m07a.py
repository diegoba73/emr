"""TURNOS-M07a: aviso por origen y respuesta de asistencia (servidor, consultas).

Datos ficticios. Reloj de negocio fijado con ``movil.politicas_turno._ahora``.
Estudios: ``estudios/tests/test_respuesta_presencial_m07a.py``.
Recordatorios push: ``movil/tests/test_turnos_m07a_recordatorios.py``.
"""
from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta

import pytest
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from medicos.models import Medico
from movil import avisos_turno as av
from movil.models import PagoReservaTurno
from movil.politicas_turno import TZ_TURNOS
from pacientes.models import Paciente
from turnos import turno_estado
from turnos.models import Recurso, Turno
from usuarios.models import User

pytestmark = pytest.mark.django_db

PALABRAS_TECNICAS = ('Traceback', 'Error:', 'Exception', 'MOBILE_', 'select_for_update')


def _uid():
    return uuid.uuid4().hex[:8]


def _dia_turno():
    """Miércoles a ≥10 días: víspera martes hábil (sin depender del día de la corrida)."""
    d = timezone.localdate() + timedelta(days=10)
    while d.weekday() != 2:
        d += timedelta(days=1)
    return d


def _ba(d, h=0, m=0, s=0):
    return datetime.combine(d, time(h, m, s), tzinfo=TZ_TURNOS)


@pytest.fixture
def reloj(monkeypatch):
    estado = {'ahora': None}

    def fijar(momento):
        estado['ahora'] = momento

    monkeypatch.setattr(
        'movil.politicas_turno._ahora', lambda: estado['ahora'] or timezone.now()
    )
    return fijar


def _paciente():
    cache.clear()
    u = User.objects.create_user(username=f'm07a_{_uid()}', password='x', rol='paciente')
    p = Paciente.objects.create(user=u, nombre='Pac', apellido='M07a', dni=f'D{_uid()}')
    return u, p


def _movil(u):
    cache.clear()
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': u.username, 'password': 'x'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c


@pytest.fixture
def consultorio():
    return Recurso.objects.create(
        nombre=f'Cons {_uid()}', ubicacion='CEHTA', tipo_recurso='CONSULTORIO', activo=True
    )


@pytest.fixture
def medico():
    return Medico.objects.create(nombre='Doc', apellido='M07a', matricula=f'M7-{_uid()}')


def _turno(p, medico, recurso, *, dia=None, origen=Turno.Origen.PRESENCIAL,
           estado=Turno.Estado.RESERVADO, modalidad=''):
    dia = dia or _dia_turno()
    inicio = _ba(dia, 10)
    return Turno.objects.create(
        paciente=p, medico=medico, recurso=recurso, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado=estado, origen=origen,
        modalidad_cobertura=modalidad,
    )


def _pagado_app(p, medico, recurso):
    t = _turno(p, medico, recurso, origen=Turno.Origen.SISTEMA,
               modalidad=Turno.ModalidadCobertura.PARTICULAR, estado=Turno.Estado.CONFIRMADO)
    PagoReservaTurno.objects.create(
        paciente=p, turno=t, tipo=PagoReservaTurno.Tipo.CONSULTA,
        estado=PagoReservaTurno.Estado.PAGADO,
    )
    return t


def _responder(c, t, respuesta, *, inicio=None, confirmar=True):
    body = {
        'respuesta': respuesta,
        'inicio': (inicio or t.fecha_hora_inicio).isoformat(),
        'confirmar_liberacion': confirmar,
    }
    return c.post(f'/api/movil/turnos/{t.pk}/respuesta-asistencia/', body, format='json')


def _sin_texto_tecnico(r):
    texto = str(getattr(r, 'data', ''))
    for palabra in PALABRAS_TECNICAS:
        assert palabra not in texto, texto


def _vispera(t, h=12, m=0, s=0):
    return _ba(timezone.localtime(t.fecha_hora_inicio, TZ_TURNOS).date() - timedelta(days=1), h, m, s)


def _aviso(c, t):
    r = c.get(f'/api/movil/turnos/{t.pk}/')
    assert r.status_code == 200, r.data
    return r.data['aviso_asistencia']


# ============================================================ 1. aviso en el DTO

def test_aviso_presencial_ventana_desde_las_12_del_dia_anterior(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    c = _movil(u)

    reloj(_vispera(t, 11, 59, 59))
    a = _aviso(c, t)
    assert a['tipo'] == 'PRESENCIAL'
    assert a['elegible'] is False and a['acciones'] == []
    assert a['reagendar_hasta'] is None

    reloj(_vispera(t, 12))
    a = _aviso(c, t)
    assert a['elegible'] is True
    assert a['acciones'] == ['ASISTIRE', 'NO_ASISTIRE']
    assert datetime.fromisoformat(a['apertura']) == _vispera(t, 12)
    # PRESENCIAL: se responde hasta antes del inicio (el cierre es el inicio).
    assert datetime.fromisoformat(a['cierre']) == t.fecha_hora_inicio
    assert datetime.fromisoformat(a['hora_referencia']) == _vispera(t, 12)

    reloj(t.fecha_hora_inicio - timedelta(seconds=1))
    assert _aviso(c, t)['elegible'] is True  # el mismo día, hasta antes de comenzar
    reloj(t.fecha_hora_inicio)
    assert _aviso(c, t)['elegible'] is False


def test_aviso_presencial_no_elegible_con_propuesta_de_staff(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    Turno.objects.filter(pk=t.pk).update(requiere_aceptacion_paciente=True)
    reloj(_vispera(t, 13))
    a = _aviso(_movil(u), t)
    assert a['elegible'] is False and a['acciones'] == []


def test_aviso_pagado_app_es_de_la_vispera_y_distingue_limite_de_reagenda(
    reloj, medico, consultorio
):
    u, p = _paciente()
    t = _pagado_app(p, medico, consultorio)
    c = _movil(u)
    dia = timezone.localtime(t.fecha_hora_inicio, TZ_TURNOS).date()

    reloj(_vispera(t, 12))
    a = _aviso(c, t)
    assert a['tipo'] == 'PAGADO_APP'
    assert a['elegible'] is True
    assert a['acciones'] == ['REAGENDAR']
    # Cierre del aviso: medianoche argentina del día del turno (no el inicio).
    assert datetime.fromisoformat(a['cierre']) == _ba(dia)
    # Límite de reagenda M01-M03 (14:00:00 del hábil anterior), distinto del cierre.
    assert datetime.fromisoformat(a['reagendar_hasta']) == _vispera(t, 14)
    assert 'NO_ASISTIRE' not in a['acciones'] and 'ASISTIRE' not in a['acciones']

    reloj(_vispera(t, 14))
    assert _aviso(c, t)['acciones'] == ['REAGENDAR']  # inclusive
    reloj(_vispera(t, 14, 0, 1))
    a = _aviso(c, t)
    assert a['elegible'] is True and a['acciones'] == []

    reloj(_ba(dia) - timedelta(seconds=1))
    assert _aviso(c, t)['elegible'] is True
    reloj(_ba(dia))  # el día del turno ya no es «mañana»
    a = _aviso(c, t)
    assert a['elegible'] is False and a['acciones'] == []


def test_aviso_pagado_app_sin_reagendar_si_ya_uso_la_reprogramacion(reloj, medico, consultorio):
    u, p = _paciente()
    t = _pagado_app(p, medico, consultorio)
    Turno.objects.filter(pk=t.pk).update(reprogramaciones_paciente=1)
    reloj(_vispera(t, 12))
    a = _aviso(_movil(u), t)
    assert a['elegible'] is True and a['acciones'] == []


def test_aviso_legacy_y_otros_roles_sin_objeto(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio, origen=Turno.Origen.SISTEMA)
    reloj(_vispera(t, 13))
    assert _aviso(_movil(u), t) is None
    # Evaluación directa: otro paciente o rol médico → None.
    otro, _ = _paciente()
    t2 = _turno(p, medico, consultorio)
    assert av.evaluar_aviso_turno(otro, t2) is None
    med_user = User.objects.create_user(username=f'med_{_uid()}', password='x', rol='medico')
    assert av.evaluar_aviso_turno(med_user, t2) is None


# ============================================================ 2. respuesta: consulta

def test_si_asistire_confirma_reserva_y_asistencia_en_una_operacion(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    c = _movil(u)
    reloj(_vispera(t, 12))
    r = _responder(c, t, 'ASISTIRE')
    assert r.status_code == 200, r.data
    assert r.data['applied'] is True and r.data['estado'] == 'CONFIRMADO'
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO' and t.asistencia_confirmada_en is not None
    ev = AuditEvent.objects.get(
        entity_type='turnos.Turno', entity_id=str(t.pk),
        metadata__accion=av.ACCION_AUDIT_RESPUESTA,
    )
    assert ev.actor_id == u.pk
    assert ev.metadata['respuesta'] == 'ASISTIRE'
    assert ev.metadata['estado_anterior'] == 'RESERVADO'
    assert 'dni' not in str(ev.metadata).lower() and p.dni not in str(ev.metadata)

    # Idempotente: misma respuesta, sin cambios ni auditoría nueva.
    r = _responder(c, t, 'ASISTIRE')
    assert r.status_code == 200 and r.data['applied'] is False
    assert AuditEvent.objects.filter(metadata__accion=av.ACCION_AUDIT_RESPUESTA).count() == 1


def test_no_asistire_exige_confirmacion_y_libera_el_horario(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio, estado=Turno.Estado.CONFIRMADO)
    c = _movil(u)
    reloj(_vispera(t, 18))
    r = _responder(c, t, 'NO_ASISTIRE', confirmar=False)
    assert r.status_code == 400 and r.data['code'] == 'confirmar_liberacion'
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO'

    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 200, r.data
    assert r.data['applied'] is True and r.data['estado'] == 'CANCELADO'
    t.refresh_from_db()
    assert t.estado == 'CANCELADO'
    assert av.evidencia_no_asistire(u, t)

    # Reintento con evidencia de ESTE paciente/turno/horario: idempotente.
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 200 and r.data['applied'] is False


def test_acciones_opuestas(reloj, medico, consultorio):
    u, p = _paciente()
    c = _movil(u)
    t1 = _turno(p, medico, consultorio)
    reloj(_vispera(t1, 12))
    assert _responder(c, t1, 'ASISTIRE').status_code == 200
    r = _responder(c, t1, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'ya_respondio'
    _sin_texto_tecnico(r)
    t1.refresh_from_db()
    assert t1.estado == 'CONFIRMADO'

    t2 = _turno(p, medico, consultorio, dia=_dia_turno() + timedelta(days=7))
    reloj(_vispera(t2, 12))
    assert _responder(c, t2, 'NO_ASISTIRE').status_code == 200
    r = _responder(c, t2, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'
    t2.refresh_from_db()
    assert t2.estado == 'CANCELADO'


def test_cancelado_por_secretaria_no_se_atribuye_al_paciente(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    sec = User.objects.create_user(username=f'sec_{_uid()}', password='x', rol='secretaria')
    turno_estado.cancelar_turno(t, actor=sec, motivo='Agenda cerrada')
    reloj(_vispera(t, 13))
    r = _responder(_movil(u), t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'
    assert not AuditEvent.objects.filter(metadata__accion=av.ACCION_AUDIT_RESPUESTA).exists()


def test_cancelado_por_el_paciente_por_otro_canal_no_es_reintento(reloj, medico, consultorio):
    """Evidencia inequívoca: un CANCELADO sin la respuesta «No asistiré» es conflicto."""
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    Turno.objects.filter(pk=t.pk).update(estado=Turno.Estado.CANCELADO)
    reloj(_vispera(t, 13))
    r = _responder(_movil(u), t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'


def test_horario_movido_o_cliente_desactualizado(reloj, medico, consultorio):
    u, p = _paciente()
    c = _movil(u)
    t = _turno(p, medico, consultorio)
    visto = t.fecha_hora_inicio
    reloj(_vispera(t, 12))
    # Secretaría movió el horario después de que el paciente vio el aviso.
    Turno.objects.filter(pk=t.pk).update(
        fecha_hora_inicio=visto + timedelta(hours=1),
        fecha_hora_fin=visto + timedelta(hours=1, minutes=20),
    )
    for resp in ('ASISTIRE', 'NO_ASISTIRE'):
        r = _responder(c, t, resp, inicio=visto)
        assert r.status_code == 409 and r.data['code'] == 'horario_cambiado'
    t.refresh_from_db()
    assert t.estado == 'RESERVADO' and t.asistencia_confirmada_en is None


def test_turno_reprogramado_no_admite_respuesta_en_el_anterior(reloj, medico, consultorio):
    from turnos.models import HistorialReprogramacionTurno

    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    nuevo = _turno(p, medico, consultorio, dia=_dia_turno() + timedelta(days=7))
    HistorialReprogramacionTurno.objects.create(turno_anterior=t, turno_nuevo=nuevo)
    reloj(_vispera(t, 12))
    r = _responder(_movil(u), t, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'horario_cambiado'


def test_limites_de_hora(reloj, medico, consultorio):
    u, p = _paciente()
    c = _movil(u)
    t = _turno(p, medico, consultorio)
    reloj(_vispera(t, 11, 59, 59))
    r = _responder(c, t, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'antes_de_hora'
    reloj(t.fecha_hora_inicio)
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'turno_pasado'
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'


def test_propuesta_de_staff_pendiente_se_responde_por_aceptar_rechazar(
    reloj, medico, consultorio
):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    Turno.objects.filter(pk=t.pk).update(requiere_aceptacion_paciente=True)
    c = _movil(u)
    reloj(_vispera(t, 13))
    r = _responder(c, t, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'propuesta_pendiente'
    # La aceptación de la propuesta por /confirmar/ sigue igual.
    r = c.post(f'/api/movil/turnos/{t.pk}/confirmar/', {}, format='json')
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO' and t.requiere_aceptacion_paciente is False


def test_pagado_app_y_legacy_no_admiten_respuesta(reloj, medico, consultorio):
    u, p = _paciente()
    c = _movil(u)
    pagado = _pagado_app(p, medico, consultorio)
    legacy = _turno(p, medico, consultorio, origen=Turno.Origen.TELEFONO,
                    dia=_dia_turno() + timedelta(days=7))
    for t in (pagado, legacy):
        reloj(_vispera(t, 13))
        for resp in ('ASISTIRE', 'NO_ASISTIRE'):
            r = _responder(c, t, resp)
            assert r.status_code == 403 and r.data['code'] == 'no_aplica', r.data
        t.refresh_from_db()
        assert t.estado != 'CANCELADO'


def test_roles_cruzados_y_titularidad(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    reloj(_vispera(t, 13))
    # Otro paciente: 404 genérico (no revela el turno ajeno).
    otro, _ = _paciente()
    r = _responder(_movil(otro), t, 'NO_ASISTIRE')
    assert r.status_code == 404
    # Médico del turno: no responde por el paciente.
    med_user = User.objects.create_user(username=f'med_{_uid()}', password='x', rol='medico')
    Medico.objects.filter(pk=medico.pk).update(user=med_user)
    cm = APIClient()
    cm.force_authenticate(med_user)
    r = cm.post(f'/api/movil/turnos/{t.pk}/respuesta-asistencia/',
                {'respuesta': 'ASISTIRE', 'inicio': t.fecha_hora_inicio.isoformat()},
                format='json')
    assert r.status_code in (403, 404)
    # Sin autenticación.
    r = APIClient().post(f'/api/movil/turnos/{t.pk}/respuesta-asistencia/', {}, format='json')
    assert r.status_code in (401, 403)
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'


def test_titularidad_revalidada_en_bd_bajo_cerrojo(reloj, medico, consultorio):
    """Aunque ``user.paciente`` esté en caché, si el vínculo se perdió no responde."""
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    reloj(_vispera(t, 13))
    assert u.paciente.pk == p.pk  # caché poblada (como en get_queryset)
    Paciente.objects.filter(pk=p.pk).update(user=None)
    with transaction.atomic():
        locked = Turno.objects.select_for_update().get(pk=t.pk)
        with pytest.raises(av.RespuestaAsistenciaError) as exc:
            av.validar_respuesta(u, locked, 'NO_ASISTIRE', t.fecha_hora_inicio)
    assert exc.value.status == 404
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'


def test_llegada_o_atencion_bloquea(reloj, medico, consultorio):
    from turnos.models import Atencion

    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    Atencion.objects.create(
        turno=t, paciente=p, medico_principal=medico, tipo_atencion='CONSULTORIO',
        tipo_intervencion='CONSULTA', estado_clinico='ABIERTA',
    )
    reloj(_vispera(t, 13))
    r = _responder(_movil(u), t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'en_curso'


def test_rechazo_de_estado_controlado_no_es_500(reloj, medico, consultorio, monkeypatch):
    u, p = _paciente()
    t = _turno(p, medico, consultorio)
    reloj(_vispera(t, 13))

    def falla(*_a, **_k):
        raise turno_estado.TurnoEstadoTransitionError('detalle interno')

    monkeypatch.setattr(turno_estado, 'confirmar_turno', falla)
    r = _responder(_movil(u), t, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'
    assert 'detalle interno' not in str(r.data)
    t.refresh_from_db()
    assert t.estado == 'RESERVADO' and t.asistencia_confirmada_en is None
    assert not AuditEvent.objects.filter(metadata__accion=av.ACCION_AUDIT_RESPUESTA).exists()


# ============================================================ 3. atajos heredados

def test_atajos_heredados_cerrados_para_presencial_y_pagado(reloj, medico, consultorio):
    u, p = _paciente()
    c = _movil(u)
    presencial = _turno(p, medico, consultorio)
    pagado = _pagado_app(p, medico, consultorio)
    for t in (presencial, pagado):
        reloj(_vispera(t, 13))
        r = c.post(f'/api/movil/turnos/{t.pk}/asistencia/', {}, format='json')
        assert r.status_code == 403, r.data
        r = c.post(f'/api/movil/turnos/{t.pk}/cancelar/', {'motivo': 'x'}, format='json')
        assert r.status_code in (400, 403), r.data
    r = c.post(f'/api/movil/turnos/{presencial.pk}/confirmar/', {}, format='json')
    assert r.status_code == 403, r.data
    presencial.refresh_from_db()
    pagado.refresh_from_db()
    assert presencial.estado == 'RESERVADO' and presencial.asistencia_confirmada_en is None
    assert pagado.estado == 'CONFIRMADO' and pagado.asistencia_confirmada_en is None


def test_legacy_conserva_asistencia_por_canal_anterior(reloj, medico, consultorio):
    u, p = _paciente()
    t = _turno(p, medico, consultorio, origen=Turno.Origen.SISTEMA, estado=Turno.Estado.CONFIRMADO)
    r = _movil(u).post(f'/api/movil/turnos/{t.pk}/asistencia/', {}, format='json')
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert t.asistencia_confirmada_en is not None
