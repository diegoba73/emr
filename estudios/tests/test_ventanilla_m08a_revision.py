"""TURNOS-M08a (revisión Codex): sede en agenda de estudios y contrato privado — servidor.

3. ``asignar_turno_estudio`` / ``reprogramar_turno_estudio`` (y ``agendar-turno`` con
   estudio previo, que usa el mismo servicio) validan, con indicación → sesión → turno
   bloqueados, la sede del turno REAL previo de la sesión (no el espejo) y la del recurso
   destino releída tras el cerrojo del recurso. Sede A no opera turnos de B, incluso en
   multisesión con espejo en A. Circuitos del paciente sin restricción de sede.
4. ``turno_origen``, ``turno_modalidad_cobertura`` y ``sesiones_turno`` solo para quien
   puede asignar turnos de estudio y, con sedes limitadas, solo para turnos de sus
   sedes. Portal del paciente (ENTREGADO) y roles de solo lectura: se omiten y el cuerpo
   preexistente no cambia.

Datos ficticios, sin red.
"""
from __future__ import annotations

from datetime import time, timedelta

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.test import APIClient

from estudios import services
from estudios.models import (
    EstudioComplementario,
    HistorialTurnoSesionActividad,
    SesionActividad,
    TipoEstudioSala,
)
from estudios.serializers import EstudioComplementarioDetailSerializer
from estudios.tests.test_respuesta_presencial_m07a import (  # noqa: F401  (reloj = fixture)
    _ba,
    _dia,
    _movil,
    _multi,
    _responder,
    _vispera,
    reloj,
)
from medicos.models import DisponibilidadMedico
from turnos.models import Recurso, Turno
from usuarios.models import User

BASE = '/api/estudios-complementarios/'
CAMPOS_PRIVADOS = {'turno_origen', 'turno_modalidad_cobertura', 'sesiones_turno'}


@pytest.fixture(autouse=True)
def _sin_canales(settings, monkeypatch):
    settings.MOBILE_PUSH_ENABLED = False
    monkeypatch.setattr(
        'turnos.notificar_reprogramacion.notificar_reprogramacion', lambda turno: None
    )


@pytest.fixture
def sala_b(db, tipo_estudio, medico):
    """Sala ICPL (sede B) habilitada para el mismo tipo y médico (franja ESTUDIO amplia)."""
    sala = Recurso.objects.create(
        nombre='Sala B ICPL', ubicacion='ICPL', tipo_recurso='SALA_PROCEDIMIENTO', activo=True,
    )
    TipoEstudioSala.objects.get_or_create(tipo_estudio=tipo_estudio, recurso=sala)
    for dia in range(7):
        # Única por (médico, día, inicio, fin): distinta de la franja de la sala A.
        DisponibilidadMedico.objects.get_or_create(
            medico=medico, dia_semana=dia, hora_inicio=time(0, 1), hora_fin=time(23, 58),
            tipo='ESTUDIO', recurso=sala, defaults={'activo': True},
        )
    return sala


def _sec(username, sedes=None):
    extra = {'sedes': sedes} if sedes is not None else {}
    return User.objects.create_user(username=username, password='x', rol='secretaria', **extra)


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


def _asignar(user, estudio, recurso, medico, *, dia=None, hora=10, **extra):
    return _cli(user).post(
        f'{BASE}{estudio.pk}/asignar-turno/',
        _body(recurso, medico, dia or _dia(), hora, **extra),
        format='json',
    )


def _fila(data, sesion_id):
    return next(f for f in data['sesiones_turno'] if f['sesion_id'] == sesion_id)


# ============================================================ 3. reasignación «No asistiré»

@pytest.mark.django_db
def test_mono_reasignacion_de_turno_en_b_bloqueada_para_sede_a(
    reloj, estudio_solicitado, recurso_sala, sala_b, medico
):
    e = estudio_solicitado
    sec_b = _sec('sec-b-m08r1', ['ICPL'])
    sec_a = _sec('sec-a-m08r1', ['CEHTA'])
    r = _asignar(sec_b, e, sala_b, medico, origen_turno='PRESENCIAL',
                 modalidad_cobertura='PARTICULAR')
    assert r.status_code == 200, r.data
    e.refresh_from_db()
    t = e.turno
    reloj(_vispera(t, 14))
    assert _responder(_movil(e.paciente), t, 'NO_ASISTIRE').status_code == 200
    sesion = SesionActividad.objects.get(estudio=e, numero_sesion=1)

    # Sede A, aunque el destino sea su propia sala: 400 y nada cambia.
    r = _asignar(sec_a, e, recurso_sala, medico, hora=13)
    assert r.status_code == 400, r.data
    assert 'detail' in r.data and 'Traceback' not in str(r.data)
    sesion.refresh_from_db()
    assert sesion.turno_id == t.pk and sesion.estado_sesion == 'PENDIENTE'
    assert not HistorialTurnoSesionActividad.objects.filter(turno_anterior=t).exists()

    # Llamada directa al servicio (sin la vista): mismo rechazo.
    ini = _ba(_dia(), 13)
    with pytest.raises(DjangoValidationError):
        services.asignar_turno_estudio(
            e, user=sec_a, recurso=recurso_sala, fecha_hora_inicio=ini,
            fecha_hora_fin=ini + timedelta(minutes=20), medico=medico,
        )

    # La sede del turno liberado (B) sí reasigna y conserva origen y cobertura.
    r = _asignar(sec_b, e, sala_b, medico, hora=13)
    assert r.status_code == 200, r.data
    sesion.refresh_from_db()
    assert sesion.turno.origen == 'PRESENCIAL' and sesion.turno.recurso_id == sala_b.pk


@pytest.mark.django_db
def test_multisesion_espejo_en_a_no_habilita_reasignar_turno_real_en_b(
    reloj, paciente, tipo_estudio, admin_user, recurso_sala, sala_b, medico
):
    e, (s1, s2) = _multi(paciente, tipo_estudio, admin_user, medico)
    sec_libre = _sec('sec-libre-m08r2')
    sec_a = _sec('sec-a-m08r2', ['CEHTA'])
    assert _asignar(sec_libre, e, recurso_sala, medico, hora=9, sesion_id=s1.pk,
                    origen_turno='PRESENCIAL').status_code == 200
    assert _asignar(sec_libre, e, sala_b, medico, dia=_dia(17), hora=9, sesion_id=s2.pk,
                    origen_turno='PRESENCIAL').status_code == 200
    s1.refresh_from_db()
    s2.refresh_from_db()
    t2 = s2.turno
    reloj(_vispera(t2, 12))
    assert _responder(_movil(paciente), t2, 'NO_ASISTIRE').status_code == 200
    e.refresh_from_db()
    assert e.turno_id == s1.turno_id  # espejo = único vigente, en sede A

    r = _asignar(sec_a, e, recurso_sala, medico, dia=_dia(17), hora=15, sesion_id=s2.pk)
    assert r.status_code == 400, r.data
    s2.refresh_from_db()
    assert s2.turno_id == t2.pk and s2.estado_sesion == 'PENDIENTE'
    assert not HistorialTurnoSesionActividad.objects.filter(turno_anterior=t2).exists()


# ============================================================ 3. reprogramación

@pytest.mark.django_db
def test_reprogramar_turno_real_en_b_bloqueado_para_sede_a(
    estudio_solicitado, recurso_sala, sala_b, medico
):
    e = estudio_solicitado
    sec_b = _sec('sec-b-m08r3', ['ICPL'])
    sec_a = _sec('sec-a-m08r3', ['CEHTA'])
    assert _asignar(sec_b, e, sala_b, medico).status_code == 200
    e.refresh_from_db()
    t = e.turno
    url = f'{BASE}{e.pk}/reprogramar-turno/'
    r = _cli(sec_a).post(url, _body(recurso_sala, medico, _dia(), 15, motivo='x'), format='json')
    assert r.status_code == 400, r.data
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO'
    ini = _ba(_dia(), 16)
    with pytest.raises(DjangoValidationError):
        services.reprogramar_turno_estudio(
            e, user=sec_a, recurso=recurso_sala, fecha_hora_inicio=ini,
            fecha_hora_fin=ini + timedelta(minutes=20), motivo='x', medico=medico,
        )
    t.refresh_from_db()
    assert t.estado == 'CONFIRMADO'
    # Sede B: reprograma normalmente.
    r = _cli(sec_b).post(url, _body(sala_b, medico, _dia(), 15, motivo='Cambio'), format='json')
    assert r.status_code == 200, r.data


@pytest.mark.django_db
@pytest.mark.parametrize('accion', ['asignar', 'agendar', 'reprogramar'])
def test_destino_revalidado_bajo_cerrojo(
    monkeypatch, estudio_solicitado, paciente, recurso_sala, medico, accion
):
    """El recurso destino cambia de sede después del chequeo temprano: no se guarda."""
    e = estudio_solicitado
    sec_a = _sec(f'sec-a-m08r4-{accion}', ['CEHTA'])
    if accion == 'reprogramar':
        assert _asignar(sec_a, e, recurso_sala, medico).status_code == 200
        e.refresh_from_db()
    turno_previo_id = e.turno_id
    from estudios import disponibilidad

    original = disponibilidad.validar_disponibilidad_reserva_estudio

    def con_cambio_concurrente(**kwargs):
        original(**kwargs)  # toma los cerrojos de médico y recurso
        Recurso.objects.filter(pk=recurso_sala.pk).update(ubicacion='ICPL')

    monkeypatch.setattr(disponibilidad, 'validar_disponibilidad_reserva_estudio',
                        con_cambio_concurrente)
    if accion == 'asignar':
        r = _asignar(sec_a, e, recurso_sala, medico, hora=12)
    elif accion == 'agendar':
        r = _cli(sec_a).post(f'{BASE}agendar-turno/', _body(
            recurso_sala, medico, _dia(), 12, paciente_id=paciente.pk, estudio_id=e.pk,
        ), format='json')
    else:
        r = _cli(sec_a).post(f'{BASE}{e.pk}/reprogramar-turno/',
                             _body(recurso_sala, medico, _dia(), 12, motivo='x'), format='json')
    assert r.status_code == 400 and 'recurso_id' in r.data, r.data
    e.refresh_from_db()
    assert e.turno_id == turno_previo_id
    if accion != 'reprogramar':
        assert e.estado == 'SOLICITADO'
    else:
        assert Turno.objects.get(pk=turno_previo_id).estado == 'CONFIRMADO'


@pytest.mark.django_db
def test_paciente_no_queda_alcanzado_por_sede_del_personal(paciente, recurso_sala):
    paciente.user.sedes = ['ICPL']
    paciente.user.save(update_fields=['sedes'])
    # Sin excepción: la sede del personal no se aplica al circuito del paciente.
    services._assert_sedes_bajo_cerrojo(paciente.user, recurso_destino=recurso_sala)
    sec = _sec('sec-m08r5', ['ICPL'])
    with pytest.raises(DjangoValidationError):
        services._assert_sedes_bajo_cerrojo(sec, recurso_destino=recurso_sala)


# ============================================================ 4. contrato privado (lectura)

@pytest.mark.django_db
def test_lectura_multisesion_por_sede(
    paciente, tipo_estudio, admin_user, recurso_sala, sala_b, medico
):
    e, (s1, s2) = _multi(paciente, tipo_estudio, admin_user, medico)
    sec_libre = _sec('sec-libre-m08r6')
    assert _asignar(sec_libre, e, recurso_sala, medico, hora=9, sesion_id=s1.pk,
                    origen_turno='PRESENCIAL', modalidad_cobertura='PARTICULAR').status_code == 200
    assert _asignar(sec_libre, e, sala_b, medico, dia=_dia(17), hora=9, sesion_id=s2.pk,
                    origen_turno='TELEFONO', modalidad_cobertura='OBRA_SOCIAL').status_code == 200
    s1.refresh_from_db()
    s2.refresh_from_db()

    det = _cli(_sec('sec-a-m08r6', ['CEHTA'])).get(f'{BASE}{e.pk}/').data
    f1, f2 = _fila(det, s1.pk), _fila(det, s2.pk)
    assert f1['turno_id'] == s1.turno_id and f1['turno_origen'] == 'PRESENCIAL'
    # Sesión con turno real en B: ids de sesión sí, datos del turno no.
    assert f2 == {
        'sesion_id': s2.pk, 'numero_sesion': s2.numero_sesion,
        'estado_sesion': s2.estado_sesion, 'reasignable_tras_no_asistencia': False,
    }
    assert 'OBRA_SOCIAL' not in str(det['sesiones_turno'])

    det_b = _cli(_sec('sec-b-m08r6', ['ICPL'])).get(f'{BASE}{e.pk}/').data
    assert _fila(det_b, s2.pk)['turno_modalidad_cobertura'] == 'OBRA_SOCIAL'
    assert set(_fila(det_b, s1.pk)) == {
        'sesion_id', 'numero_sesion', 'estado_sesion', 'reasignable_tras_no_asistencia',
    }

    det_adm = _cli(admin_user).get(f'{BASE}{e.pk}/').data
    assert _fila(det_adm, s1.pk)['turno_id'] and _fila(det_adm, s2.pk)['turno_id']


@pytest.mark.django_db
def test_lectura_espejo_de_otra_sede_omite_canal_y_cobertura(
    estudio_solicitado, recurso_sala, sala_b, medico
):
    e = estudio_solicitado
    assert _asignar(_sec('sec-b-m08r7', ['ICPL']), e, sala_b, medico,
                    origen_turno='PRESENCIAL', modalidad_cobertura='OBRA_SOCIAL').status_code == 200
    det = _cli(_sec('sec-a-m08r7', ['CEHTA'])).get(f'{BASE}{e.pk}/')
    assert det.status_code == 200
    assert 'turno_origen' not in det.data and 'turno_modalidad_cobertura' not in det.data
    assert 'turno_id' in det.data  # cuerpo preexistente intacto
    sesion = SesionActividad.objects.get(estudio=e, numero_sesion=1)
    assert 'turno_id' not in _fila(det.data, sesion.pk)


@pytest.mark.django_db
@pytest.mark.parametrize('rol', ['enfermeria', 'paciente'])
def test_roles_sin_asignacion_no_reciben_campos_privados(
    estudio_solicitado, secretaria, recurso_sala, medico, rol
):
    e = estudio_solicitado
    assert _asignar(secretaria, e, recurso_sala, medico, origen_turno='PRESENCIAL',
                    modalidad_cobertura='PARTICULAR').status_code == 200
    if rol == 'paciente':
        EstudioComplementario.objects.filter(pk=e.pk).update(
            estado=EstudioComplementario.Estado.ENTREGADO
        )
        lector = e.paciente.user
    else:
        lector = User.objects.create_user(username='enf-m08r8', password='x', rol='enfermeria')
    r = _cli(lector).get(f'{BASE}{e.pk}/')
    assert r.status_code == 200, r.data
    assert not CAMPOS_PRIVADOS & set(r.data)
    # Cuerpo preexistente: exactamente los campos de siempre.
    esperado = set(EstudioComplementarioDetailSerializer.Meta.fields) - CAMPOS_PRIVADOS
    assert set(r.data) == esperado
    assert 'PARTICULAR' not in str(r.data) and 'PRESENCIAL' not in str(r.data)


@pytest.mark.django_db
def test_serializer_sin_request_omite_campos_privados(estudio_solicitado):
    data = EstudioComplementarioDetailSerializer(estudio_solicitado).data
    assert not CAMPOS_PRIVADOS & set(data)
