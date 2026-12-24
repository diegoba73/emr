"""TURNOS-M09a2b1: protección del vínculo dinero ↔ prestación al operar agenda.

Datos ficticios, SQLite en memoria. La carrera real entre cobro y cambio de titular/recurso
(cerrojos estudio → sesión → turno → paciente → médico → recurso → cuenta) requiere
PostgreSQL y la verifica Codex con una base efímera.
"""
from __future__ import annotations

import pytest
from django import forms
from rest_framework.test import APIClient

from estudios.models import HistorialTurnoSesionActividad, SesionActividad, TipoEstudioSala
from medicos.models import Especialidad, Medico
from movil import caja_agenda as ca
from movil import caja_presencial as cp
from movil.models import PagoReservaTurno
from movil.tests.test_turnos_m05 import _paciente, _user
from movil.tests.test_turnos_m09a2a import (
    _consulta,
    _estudio,
    _reprogramar,
    _reprogramar_sesion,
    on,  # noqa: F401  (fixture)
)
from turnos.admin import HistorialReprogramacionForm, RecursoForm, TurnoForm
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

pytestmark = pytest.mark.django_db


def _admin():
    u = _user('admin-b1', 'admin', is_staff=True, is_superuser=True)
    c = APIClient()
    c.force_authenticate(u)
    return c


def _pago_app(turno):
    return PagoReservaTurno.objects.create(
        paciente=turno.paciente, turno=turno, tipo='CONSULTA', estado='PAGADO', monto='100.00',
    )


def _otro_medico(tag, recurso=None):
    u = _user(f'doc2-{tag}', 'medico')
    return Medico.objects.create(
        user=u, nombre='Otro', apellido=tag, matricula=f'M9B1-{tag}',
        especialidad=Especialidad.objects.create(nombre=f'EspB {tag}'),
    )


def _codigo(fn, *args, **kwargs):
    with pytest.raises(ca.CompromisoAgendaError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


# ============================================================ sin dinero: sin cambios

def test_sin_dinero_nada_cambia():
    env = _consulta('B1SIN')
    assert ca.compromiso(env.turno.pk) is None
    assert ca.tiene_compromiso(env.turno.pk) is False
    otro = _otro_medico('B1SIN')
    assert ca.verificar_edicion_directa(
        env.turno, {'medico': otro.pk, 'paciente': 999, 'estado': 'CANCELADO'},
    ) is None
    r = _admin().patch(f'/api/turnos/{env.turno.pk}/', {'motivo_reserva': 'Editado'}, format='json')
    assert r.status_code == 200, r.data


# ============================================================ API: pago de la app

def test_api_pago_app_bloquea_medico_y_paciente():
    env = _consulta('B1APP')
    _pago_app(env.turno)
    otro = _otro_medico('B1APP')
    _, otro_pac = _paciente('B1APP-P2')
    c = _admin()
    for datos in ({'medico_id': otro.pk}, {'paciente_id': otro_pac.pk}):
        r = c.patch(f'/api/turnos/{env.turno.pk}/', datos, format='json')
        assert r.status_code == 400, r.data
        assert 'pago' in str(r.data).lower()
    env.turno.refresh_from_db()
    assert env.turno.medico_id == env.medico.pk and env.turno.paciente_id == env.paciente.pk


def test_api_pago_app_inocuo_sigue_permitido():
    env = _consulta('B1INO')
    _pago_app(env.turno)
    r = _admin().patch(f'/api/turnos/{env.turno.pk}/', {'motivo_reserva': 'Dato inocuo'}, format='json')
    assert r.status_code == 200, r.data


def test_api_recurso_de_otra_sede_o_tipo_rechazado(on):
    env = _consulta('B1REC')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    otra_sede = Recurso.objects.create(nombre='Otra sede', ubicacion='CEHTA2', tipo_recurso='CONSULTORIO', activo=True)
    otro_tipo = Recurso.objects.create(nombre='Otro tipo', ubicacion='CEHTA', tipo_recurso='SALA_PROCEDIMIENTO', activo=True)
    c = _admin()
    for rec in (otra_sede, otro_tipo):
        r = c.patch(f'/api/turnos/{env.turno.pk}/', {'recurso_id': rec.pk}, format='json')
        assert r.status_code == 400, r.data
    env.turno.refresh_from_db()
    assert env.turno.recurso_id == env.recurso.pk


def test_api_estado_directo_con_compromiso_rechazado():
    env = _consulta('B1EST')
    _pago_app(env.turno)
    r = _admin().patch(f'/api/turnos/{env.turno.pk}/', {'estado': 'CANCELADO'}, format='json')
    assert r.status_code == 400


# ============================================================ cadenas

def test_cadena_reprogramada_conserva_compromiso_en_sucesor():
    env = _consulta('B1CAD')
    _pago_app(env.turno)
    nuevo = _reprogramar(env.turno)
    assert ca.compromiso(nuevo.pk).app is True
    assert ca.compromiso(env.turno.pk).app is True


def test_sucesor_contradictorio_no_se_toca():
    env = _consulta('B1CON')
    _pago_app(env.turno)
    otro = _otro_medico('B1CON')
    nuevo = _reprogramar(env.turno, medico_id=otro.pk)  # sucesor con otro médico
    assert _codigo(ca.verificar_edicion_directa, nuevo, {'recurso': nuevo.recurso_id}) == 'inconsistencia'
    assert _codigo(
        ca.verificar_reagenda, nuevo, medico_id=otro.pk, paciente_id=nuevo.paciente_id,
        recurso_id=nuevo.recurso_id, origen=nuevo.origen, modalidad=nuevo.modalidad_cobertura,
    ) == 'inconsistencia'


def test_cadena_con_rama_y_dinero_es_inconsistente():
    env = _consulta('B1RAM')
    _pago_app(env.turno)
    n1 = _reprogramar(env.turno)
    n2 = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso,
        fecha_hora_inicio=n1.fecha_hora_inicio, fecha_hora_fin=n1.fecha_hora_fin, estado='CANCELADO',
    )
    HistorialReprogramacionTurno.objects.create(turno_anterior=env.turno, turno_nuevo=n2, motivo='rama')
    assert _codigo(ca.compromiso, n1.pk) == 'inconsistencia'
    assert ca.tiene_compromiso(n1.pk) is True  # ante la duda, protege


def test_historial_de_sesion_con_ciclo_desconectado_es_inconsistente(on):
    env = _estudio('B1CIC')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    a = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso,
        fecha_hora_inicio=env.turno.fecha_hora_inicio, fecha_hora_fin=env.turno.fecha_hora_fin,
        estado='CANCELADO',
    )
    b = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso,
        fecha_hora_inicio=env.turno.fecha_hora_inicio, fecha_hora_fin=env.turno.fecha_hora_fin,
        estado='CANCELADO',
    )
    HistorialTurnoSesionActividad.objects.create(sesion=env.sesion, turno_anterior=a, turno_nuevo=b, motivo='x')
    HistorialTurnoSesionActividad.objects.create(sesion=env.sesion, turno_anterior=b, turno_nuevo=a, motivo='y')
    assert _codigo(ca.compromiso, env.turno.pk) == 'inconsistencia'


def test_sesion_sin_final_real_con_dinero_es_inconsistente(on):
    env = _estudio('B1FIN')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    nuevo = _reprogramar_sesion(env)
    SesionActividad.objects.filter(pk=env.sesion.pk).update(turno=None)
    assert _codigo(ca.compromiso, nuevo.pk) == 'inconsistencia'


def test_dos_sesiones_de_una_orden_no_se_mezclan(on):
    env = _estudio('B1DOS')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    otro = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso,
        fecha_hora_inicio=env.turno.fecha_hora_inicio, fecha_hora_fin=env.turno.fecha_hora_fin,
        estado='RESERVADO', origen='PRESENCIAL', modalidad_cobertura='PARTICULAR',
    )
    SesionActividad.objects.create(estudio=env.estudio, numero_sesion=2, turno=otro, estado_sesion='PROGRAMADA')
    assert ca.compromiso(otro.pk) is None
    assert ca.compromiso(env.turno.pk) is not None


# ============================================================ reagenda

def test_reagenda_con_dinero_conserva_medico_titular_y_sede(on):
    env = _consulta('B1REA')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    otro = _otro_medico('B1REA')
    base = dict(
        medico_id=env.medico.pk, paciente_id=env.paciente.pk, recurso_id=env.recurso.pk,
        origen=env.turno.origen, modalidad=env.turno.modalidad_cobertura,
    )
    assert ca.verificar_reagenda(env.turno, **base) is not None
    assert _codigo(ca.verificar_reagenda, env.turno, **{**base, 'medico_id': otro.pk}) == 'compromiso'
    assert _codigo(ca.verificar_reagenda, env.turno, **{**base, 'origen': 'SISTEMA'}) == 'compromiso'
    otra_sede = Recurso.objects.create(nombre='Otra', ubicacion='CEHTA2', tipo_recurso='CONSULTORIO', activo=True)
    assert _codigo(ca.verificar_reagenda, env.turno, **{**base, 'recurso_id': otra_sede.pk}) == 'recurso'
    inactivo = Recurso.objects.create(nombre='Baja', ubicacion='CEHTA', tipo_recurso='CONSULTORIO', activo=False)
    assert _codigo(ca.verificar_reagenda, env.turno, **{**base, 'recurso_id': inactivo.pk}) == 'recurso'


def test_estudio_sala_destino_debe_estar_habilitada(on):
    env = _estudio('B1SAL')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    sala = Recurso.objects.create(
        nombre='Sala sin habilitar', ubicacion=env.recurso.ubicacion,
        tipo_recurso='SALA_PROCEDIMIENTO', activo=True,
    )
    t = env.turno
    # Edición directa de recurso de misma sede y tipo, pero sin habilitación para la práctica.
    assert _codigo(ca.verificar_edicion_directa, t, {'recurso': sala.pk}) == 'recurso'
    TipoEstudioSala.objects.create(tipo_estudio=env.tipo, recurso=sala)
    assert ca.verificar_edicion_directa(t, {'recurso': sala.pk}) is not None


# ============================================================ admin

def test_admin_recurso_sede_y_tipo_fijos_con_compromiso(on):
    env = _consulta('B1ADM')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    form = RecursoForm(
        data={'nombre': env.recurso.nombre, 'ubicacion': 'CEHTA2', 'tipo_recurso': env.recurso.tipo_recurso, 'activo': True},
        instance=env.recurso,
    )
    assert not form.is_valid()
    baja = RecursoForm(
        data={'nombre': env.recurso.nombre, 'ubicacion': env.recurso.ubicacion,
              'tipo_recurso': env.recurso.tipo_recurso},  # activo omitido = baja lógica
        instance=Recurso.objects.get(pk=env.recurso.pk),
    )
    assert baja.is_valid(), baja.errors


def test_admin_historial_no_toca_cadenas_protegidas():
    env = _consulta('B1HIS')
    _pago_app(env.turno)
    nuevo = _reprogramar(env.turno)
    suelto = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso,
        fecha_hora_inicio=nuevo.fecha_hora_inicio, fecha_hora_fin=nuevo.fecha_hora_fin, estado='CANCELADO',
    )
    form = HistorialReprogramacionForm(data={
        'turno_anterior': nuevo.pk, 'turno_nuevo': suelto.pk, 'motivo': 'manual',
    })
    assert not form.is_valid()


def test_admin_turno_no_cambia_titular_con_pago_app():
    env = _consulta('B1TUR')
    _pago_app(env.turno)
    otro = _otro_medico('B1TUR')
    with pytest.raises(forms.ValidationError):
        TurnoForm._proteger_compromiso(
            env.turno,
            {'medico_id': env.medico.pk, 'paciente_id': env.paciente.pk, 'recurso_id': env.recurso.pk,
             'estado': env.turno.estado, 'fecha_hora_inicio': env.turno.fecha_hora_inicio,
             'fecha_hora_fin': env.turno.fecha_hora_fin, 'origen': env.turno.origen,
             'modalidad_cobertura': env.turno.modalidad_cobertura},
            {'medico': otro},
        )


# ============================================================ recepción: homónimos

def test_recepcion_no_mueve_compromiso_a_homonimo():
    from recepcion.services import _normalizar_medico_turno

    env = _consulta('B1HOM')
    Medico.objects.filter(pk=env.medico.pk).update(user=None)  # prestador sin usuario
    homonimo_user = _user('hom-b1', 'medico')
    Medico.objects.create(
        user=homonimo_user, nombre='Doc', apellido=env.medico.apellido, matricula='M9B1-HOM',
        especialidad=Especialidad.objects.create(nombre='Esp hom'),
    )
    _pago_app(env.turno)
    turno = Turno.objects.select_related('medico').get(pk=env.turno.pk)
    _normalizar_medico_turno(turno)
    turno.refresh_from_db()
    assert turno.medico_id == env.medico.pk


def test_recepcion_sin_dinero_sigue_normalizando_homonimo():
    from recepcion.services import _normalizar_medico_turno

    env = _consulta('B1HO2')
    Medico.objects.filter(pk=env.medico.pk).update(user=None)
    canon = Medico.objects.create(
        user=_user('hom2-b1', 'medico'), nombre='Doc', apellido=env.medico.apellido, matricula='M9B1-HO2',
        especialidad=Especialidad.objects.create(nombre='Esp hom2'),
    )
    turno = Turno.objects.select_related('medico').get(pk=env.turno.pk)
    _normalizar_medico_turno(turno)
    turno.refresh_from_db()
    assert turno.medico_id == canon.pk
