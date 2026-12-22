"""TURNOS-M08a: turnos de estudio dados en ventanilla — solo servidor.

- ``origen_turno`` / ``modalidad_cobertura`` en asignar-turno y agendar-turno (no se
  confunden con ``origen`` clínico INTERNO/EXTERNO del estudio).
- ``PRESENCIAL`` nace RESERVADO (aviso de la víspera, M07); sin enviar, como antes.
- Reasignación tras «No asistiré» (M07a) y reprogramación conservan origen y cobertura.
- Contrato privado del escritorio: ``turno_origen``, ``turno_modalidad_cobertura`` y
  ``sesiones_turno`` (turno real de cada sesión + ``reasignable_tras_no_asistencia``).
- Sede y rol ajenos, compatibilidad con pedidos por app/portal.

Datos ficticios, sin red.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from estudios.models import EstudioComplementario, HistorialTurnoSesionActividad, SesionActividad
from estudios.services import asignar_turno_estudio
from estudios.tests.test_respuesta_presencial_m07a import (  # noqa: F401  (reloj = fixture)
    _ba,
    _dia,
    _movil,
    _multi,
    _responder,
    _vispera,
    reloj,
)
from movil.avisos_turno import TIPO_PRESENCIAL, clasificar_aviso
from movil.models import PagoReservaTurno
from turnos.models import Turno
from usuarios.models import User

BASE = '/api/estudios-complementarios/'


@pytest.fixture(autouse=True)
def _sin_canales(settings, monkeypatch):
    settings.MOBILE_PUSH_ENABLED = False
    monkeypatch.setattr(
        'turnos.notificar_reprogramacion.notificar_reprogramacion', lambda turno: None
    )


def _cli(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _body(recurso, medico, dia, hora, **extra):
    ini = _ba(dia, hora)
    return {
        'recurso_id': recurso.pk,
        'medico_id': medico.pk,
        'fecha_hora_inicio': ini.isoformat(),
        'fecha_hora_fin': (ini + timedelta(minutes=20)).isoformat(),
        **extra,
    }


def _asignar_api(user, estudio, recurso, medico, *, dia=None, hora=10, **extra):
    return _cli(user).post(
        f'{BASE}{estudio.pk}/asignar-turno/',
        _body(recurso, medico, dia or _dia(), hora, **extra),
        format='json',
    )


def _fila(data, sesion_id):
    return next(f for f in data['sesiones_turno'] if f['sesion_id'] == sesion_id)


# ============================================================ alta en ventanilla

@pytest.mark.django_db
@pytest.mark.parametrize('cobertura', ['PARTICULAR', 'OBRA_SOCIAL'])
def test_asignar_ventanilla_presencial_nace_reservado(
    estudio_solicitado, secretaria, recurso_sala, medico, cobertura
):
    e = estudio_solicitado
    origen_clinico = e.origen
    r = _asignar_api(secretaria, e, recurso_sala, medico,
                     origen_turno='PRESENCIAL', modalidad_cobertura=cobertura)
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    t = e.turno
    # Estado logístico del turno ≠ estado de la orden clínica.
    assert t.estado == 'RESERVADO' and e.estado == 'CONFIRMADO'
    assert t.origen == 'PRESENCIAL' and t.modalidad_cobertura == cobertura
    assert e.origen == origen_clinico  # origen clínico intacto
    assert clasificar_aviso(t) == TIPO_PRESENCIAL
    assert not PagoReservaTurno.objects.filter(turno=t).exists()
    # Contrato del escritorio.
    assert r.data['turno_id'] == t.pk and r.data['turno_estado'] == 'RESERVADO'
    assert r.data['turno_origen'] == 'PRESENCIAL'
    assert r.data['turno_modalidad_cobertura'] == cobertura
    sesion = SesionActividad.objects.get(estudio=e, numero_sesion=1)
    fila = _fila(r.data, sesion.pk)
    assert fila['turno_id'] == t.pk and fila['estado_sesion'] == 'PROGRAMADA'
    assert fila['turno_origen'] == 'PRESENCIAL' and fila['reasignable_tras_no_asistencia'] is False
    ev = AuditEvent.objects.filter(
        entity_id=str(e.pk), metadata__accion='estudio_asignar_turno'
    ).latest('id')
    assert ev.metadata['origen_turno'] == 'PRESENCIAL'
    assert ev.metadata['modalidad_cobertura'] == cobertura
    assert ev.metadata['estado_turno'] == 'RESERVADO'
    assert e.paciente.dni not in str(ev.metadata)


@pytest.mark.django_db
def test_asignar_sin_origen_sigue_como_antes(estudio_solicitado, secretaria, recurso_sala, medico):
    r = _asignar_api(secretaria, estudio_solicitado, recurso_sala, medico)
    assert r.status_code == 200, r.data
    estudio_solicitado.refresh_from_db()
    t = estudio_solicitado.turno
    assert t.estado == 'CONFIRMADO' and t.origen == 'SISTEMA' and t.modalidad_cobertura == ''
    assert clasificar_aviso(t) is None


@pytest.mark.django_db
def test_asignar_valores_invalidos_400(estudio_solicitado, secretaria, recurso_sala, medico):
    for extra in ({'origen_turno': 'INTERNO'}, {'modalidad_cobertura': 'PREPAGA'}):
        r = _asignar_api(secretaria, estudio_solicitado, recurso_sala, medico, **extra)
        assert r.status_code == 400
    estudio_solicitado.refresh_from_db()
    assert estudio_solicitado.turno_id is None and estudio_solicitado.estado == 'SOLICITADO'


@pytest.mark.django_db
def test_agendar_turno_no_confunde_origen_clinico_con_origen_turno(
    paciente, tipo_estudio, secretaria, recurso_sala, medico
):
    body = _body(recurso_sala, medico, _dia(), 11,
                 paciente_id=paciente.pk, tipo_estudio=tipo_estudio.pk,
                 origen='EXTERNO', origen_turno='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    r = _cli(secretaria).post(f'{BASE}agendar-turno/', body, format='json')
    assert r.status_code == 201, r.data
    e = EstudioComplementario.objects.get(pk=r.data['id'])
    assert e.origen == 'EXTERNO' and e.estado == 'CONFIRMADO'
    assert e.turno.origen == 'PRESENCIAL' and e.turno.estado == 'RESERVADO'
    assert e.turno.modalidad_cobertura == 'PARTICULAR'
    assert r.data['origen'] == 'EXTERNO' and r.data['turno_origen'] == 'PRESENCIAL'


@pytest.mark.django_db
def test_agendar_turno_sin_origen_turno_compatible(
    paciente, tipo_estudio, secretaria, recurso_sala, medico
):
    body = _body(recurso_sala, medico, _dia(), 12,
                 paciente_id=paciente.pk, tipo_estudio=tipo_estudio.pk)
    r = _cli(secretaria).post(f'{BASE}agendar-turno/', body, format='json')
    assert r.status_code == 201, r.data
    e = EstudioComplementario.objects.get(pk=r.data['id'])
    assert e.turno.origen == 'SISTEMA' and e.turno.estado == 'CONFIRMADO'


# ============================================================ M07a + reasignación (mono)

@pytest.mark.django_db
def test_mono_no_asistire_contrato_y_reasignacion_conserva(
    reloj, estudio_solicitado, secretaria, recurso_sala, medico
):
    e = estudio_solicitado
    r = _asignar_api(secretaria, e, recurso_sala, medico,
                     origen_turno='PRESENCIAL', modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    t = e.turno
    c = _movil(e.paciente)
    reloj(_vispera(t, 14))
    assert _responder(c, t, 'NO_ASISTIRE').status_code == 200

    det = _cli(secretaria).get(f'{BASE}{e.pk}/')
    assert det.status_code == 200
    sesion = SesionActividad.objects.get(estudio=e, numero_sesion=1)
    fila = _fila(det.data, sesion.pk)
    assert det.data['estado'] == 'CONFIRMADO' and det.data['turno_estado'] == 'CANCELADO'
    assert fila['turno_id'] == t.pk and fila['estado_sesion'] == 'PENDIENTE'
    assert fila['turno_estado'] == 'CANCELADO' and fila['reasignable_tras_no_asistencia'] is True

    # Cambiar origen o cobertura al reasignar: 400 sin efectos.
    for extra in ({'origen_turno': 'TELEFONO'}, {'modalidad_cobertura': 'PARTICULAR'}):
        r = _asignar_api(secretaria, e, recurso_sala, medico, hora=13, **extra)
        assert r.status_code == 400, r.data
    assert not HistorialTurnoSesionActividad.objects.filter(turno_anterior=t).exists()

    # Reenviar los mismos valores (o ninguno) reasigna y conserva.
    r = _asignar_api(secretaria, e, recurso_sala, medico, hora=13,
                     origen_turno='PRESENCIAL', modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 200, r.data
    sesion.refresh_from_db()
    nuevo = sesion.turno
    assert nuevo.pk != t.pk and nuevo.estado == 'RESERVADO'
    assert nuevo.origen == 'PRESENCIAL' and nuevo.modalidad_cobertura == 'OBRA_SOCIAL'
    fila = _fila(r.data, sesion.pk)
    assert fila['turno_id'] == nuevo.pk and fila['reasignable_tras_no_asistencia'] is False
    assert r.data['turno_id'] == nuevo.pk
    # Segundo aviso en el turno nuevo.
    reloj(_vispera(nuevo, 13))
    aviso = c.get(f'/api/movil/turnos/{nuevo.pk}/').data['aviso_asistencia']
    assert aviso['tipo'] == 'PRESENCIAL' and aviso['elegible'] is True


# ============================================================ multisesión

@pytest.mark.django_db
def test_multi_sesion_turno_real_y_reasignacion(
    reloj, paciente, tipo_estudio, admin_user, secretaria, recurso_sala, medico
):
    e, (s1, s2) = _multi(paciente, tipo_estudio, admin_user, medico)
    r1 = _asignar_api(secretaria, e, recurso_sala, medico, dia=_dia(), hora=9, sesion_id=s1.pk,
                      origen_turno='PRESENCIAL', modalidad_cobertura='PARTICULAR')
    assert r1.status_code == 200, r1.data
    r2 = _asignar_api(secretaria, e, recurso_sala, medico, dia=_dia(17), hora=9,
                      sesion_id=s2.pk, origen_turno='TELEFONO', modalidad_cobertura='OBRA_SOCIAL')
    assert r2.status_code == 200, r2.data
    s1.refresh_from_db()
    s2.refresh_from_db()
    t1, t2 = s1.turno, s2.turno
    assert t1.estado == 'RESERVADO' and t2.estado == 'CONFIRMADO'
    # Con 2 vigentes el espejo queda vacío: el escritorio usa sesiones_turno.
    assert r2.data['turno_id'] is None
    assert _fila(r2.data, s1.pk)['turno_id'] == t1.pk
    assert _fila(r2.data, s2.pk)['turno_id'] == t2.pk
    assert _fila(r2.data, s2.pk)['turno_origen'] == 'TELEFONO'

    c = _movil(paciente)
    reloj(_vispera(t1, 12))
    assert _responder(c, t1, 'NO_ASISTIRE').status_code == 200
    det = _cli(secretaria).get(f'{BASE}{e.pk}/').data
    assert _fila(det, s1.pk)['reasignable_tras_no_asistencia'] is True
    assert _fila(det, s2.pk)['reasignable_tras_no_asistencia'] is False
    assert det['turno_id'] == t2.pk  # un solo vigente

    r = _asignar_api(secretaria, e, recurso_sala, medico, dia=_dia(), hora=15, sesion_id=s1.pk,
                     modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 400
    r = _asignar_api(secretaria, e, recurso_sala, medico, dia=_dia(), hora=15, sesion_id=s1.pk)
    assert r.status_code == 200, r.data
    s1.refresh_from_db()
    s2.refresh_from_db()
    assert s1.turno.origen == 'PRESENCIAL' and s1.turno.modalidad_cobertura == 'PARTICULAR'
    assert s1.turno.estado == 'RESERVADO' and s2.turno_id == t2.pk


# ============================================================ reprogramación

@pytest.mark.django_db
def test_reprogramar_estudio_conserva_origen_y_cobertura(
    estudio_solicitado, secretaria, recurso_sala, medico
):
    e = estudio_solicitado
    r = _asignar_api(secretaria, e, recurso_sala, medico,
                     origen_turno='PRESENCIAL', modalidad_cobertura='OBRA_SOCIAL')
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    anterior = e.turno
    url = f'{BASE}{e.pk}/reprogramar-turno/'
    base = _body(recurso_sala, medico, _dia(), 14, motivo='Pedido en ventanilla')
    for extra in ({'origen_turno': 'SISTEMA'}, {'modalidad_cobertura': 'PARTICULAR'}):
        r = _cli(secretaria).post(url, {**base, **extra}, format='json')
        assert r.status_code == 400, r.data
    anterior.refresh_from_db()
    assert anterior.estado == 'RESERVADO'
    r = _cli(secretaria).post(url, base, format='json')
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    nuevo = e.turno
    assert nuevo.pk != anterior.pk
    assert nuevo.origen == 'PRESENCIAL' and nuevo.modalidad_cobertura == 'OBRA_SOCIAL'
    assert r.data['turno_origen'] == 'PRESENCIAL'


@pytest.mark.django_db
def test_reprogramar_estudio_legacy_sigue_sistema(
    estudio_solicitado, secretaria, recurso_sala, medico
):
    e = estudio_solicitado
    assert _asignar_api(secretaria, e, recurso_sala, medico).status_code == 200
    r = _cli(secretaria).post(
        f'{BASE}{e.pk}/reprogramar-turno/',
        _body(recurso_sala, medico, _dia(), 15, motivo='Cambio'), format='json',
    )
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    assert e.turno.origen == 'SISTEMA' and e.turno.modalidad_cobertura == ''


# ============================================================ sede y roles

@pytest.mark.django_db
def test_sede_ajena_en_asignar_agendar_y_reprogramar(
    estudio_solicitado, paciente, tipo_estudio, secretaria, recurso_sala, medico
):
    sec_icpl = User.objects.create_user(
        username='sec-icpl-m08e', password='x', rol='secretaria', sedes=['ICPL'],
    )
    e = estudio_solicitado
    r = _asignar_api(sec_icpl, e, recurso_sala, medico, origen_turno='PRESENCIAL')
    assert r.status_code == 400 and 'recurso_id' in r.data
    e.refresh_from_db()
    assert e.turno_id is None and e.estado == 'SOLICITADO'

    body = _body(recurso_sala, medico, _dia(), 11, paciente_id=paciente.pk,
                 tipo_estudio=tipo_estudio.pk, origen_turno='PRESENCIAL')
    n = EstudioComplementario.objects.count()
    r = _cli(sec_icpl).post(f'{BASE}agendar-turno/', body, format='json')
    assert r.status_code == 400 and 'recurso_id' in r.data
    assert EstudioComplementario.objects.count() == n

    # Turno vigente en CEHTA (otra secretaría): ICPL no lo reprograma.
    assert _asignar_api(secretaria, e, recurso_sala, medico).status_code == 200
    e.refresh_from_db()
    t = e.turno
    r = _cli(sec_icpl).post(
        f'{BASE}{e.pk}/reprogramar-turno/',
        _body(recurso_sala, medico, _dia(), 16, motivo='x'), format='json',
    )
    assert r.status_code == 400
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO'


@pytest.mark.django_db
@pytest.mark.parametrize('rol', ['enfermeria', 'laboratorio', 'paciente'])
def test_rol_ajeno_no_asigna_ni_agenda(
    estudio_solicitado, paciente, tipo_estudio, recurso_sala, medico, rol
):
    u = User.objects.create_user(username=f'u-{rol}-m08e', password='x', rol=rol)
    r = _asignar_api(u, estudio_solicitado, recurso_sala, medico, origen_turno='PRESENCIAL')
    assert r.status_code in (403, 404)
    body = _body(recurso_sala, medico, _dia(), 11, paciente_id=paciente.pk,
                 tipo_estudio=tipo_estudio.pk, origen_turno='PRESENCIAL')
    r = _cli(u).post(f'{BASE}agendar-turno/', body, format='json')
    assert r.status_code == 403
    estudio_solicitado.refresh_from_db()
    assert estudio_solicitado.turno_id is None


# ============================================================ compatibilidad servicio

@pytest.mark.django_db
def test_servicio_sin_origen_y_pedido_app_como_antes(
    estudio_solicitado, admin_user, recurso_sala, medico
):
    """Camino del pedido por app/portal: ``estado_turno=RESERVADO`` sin origen →
    SISTEMA y cobertura sin informar (sin cambios)."""
    ini = _ba(_dia(), 10)
    asignar_turno_estudio(
        estudio_solicitado, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), medico=medico,
        estado_turno=Turno.Estado.RESERVADO,
    )
    estudio_solicitado.refresh_from_db()
    t = estudio_solicitado.turno
    assert t.estado == 'RESERVADO' and t.origen == 'SISTEMA' and t.modalidad_cobertura == ''


@pytest.mark.django_db
def test_servicio_rechaza_cambio_en_reasignacion(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    e = estudio_solicitado
    ini = _ba(_dia(), 9)
    asignar_turno_estudio(
        e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), medico=medico,
        origen_turno=Turno.Origen.PRESENCIAL,
        modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR,
    )
    e.refresh_from_db()
    t = e.turno
    assert t.estado == 'RESERVADO'
    reloj(_vispera(t, 13))
    assert _responder(_movil(e.paciente), t, 'NO_ASISTIRE').status_code == 200
    with pytest.raises(DjangoValidationError):
        asignar_turno_estudio(
            e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini + timedelta(hours=3),
            fecha_hora_fin=ini + timedelta(hours=3, minutes=20), medico=medico,
            origen_turno=Turno.Origen.SISTEMA,
        )
