"""TURNOS-M09a2b1 (revisión independiente): correcciones contables, volumen por lotes,
cerrojos ordenados, ruta del serializer, admin y carreras PostgreSQL.

Datos ficticios. SQLite en memoria para lo determinista; los casos de carrera real
(``transaction=True``, dos conexiones, coordinación por eventos, cierre en ``finally``)
solo corren en PostgreSQL y se omiten en SQLite.
"""
from __future__ import annotations

import inspect
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib import admin as dj_admin
from django.db import connection, connections, transaction
from rest_framework import serializers as drf_serializers
from rest_framework.test import APIClient

from estudios.models import (
    EstudioComplementario,
    HistorialTurnoSesionActividad,
    MedicoTipoEstudio,
    SesionActividad,
    TipoEstudioSala,
)
from medicos.models import Especialidad, Medico
from movil import caja, caja_agenda as ca
from movil import caja_presencial as cp
from movil import retenciones as ret_mod
from movil.models import CuentaPrestacionCaja, MovimientoCaja, PagoReservaTurno
from movil.tests.test_turnos_m05 import _paciente, _user
from movil.tests.test_turnos_m09a1 import _confirmada, flag_on  # noqa: F401  (fixture)
from movil.tests.test_turnos_m09a2a import (  # noqa: F401  (fixtures)
    _consulta,
    _estudio,
    _inicio,
    _reprogramar,
    on,
)
from pacientes.models import Paciente
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno
from turnos.serializers import RecursoSerializer, TurnoSerializer

pytestmark = pytest.mark.django_db

pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='concurrencia real solo en PostgreSQL')


def _admin():
    u = _user('admin-b1r', 'admin', is_staff=True, is_superuser=True)
    c = APIClient()
    c.force_authenticate(u)
    return c, u


def _pago_app(turno):
    return PagoReservaTurno.objects.create(
        paciente=turno.paciente, turno=turno, tipo='CONSULTA', estado='PAGADO', monto='100.00',
    )


def _otro_medico(tag):
    u = _user(f'doc2r-{tag}', 'medico')
    return Medico.objects.create(
        user=u, nombre='Otro', apellido=tag, matricula=f'M9B1R-{tag}',
        especialidad=Especialidad.objects.create(nombre=f'EspBR {tag}'),
    )


def _otra_sede(turno, nombre='Otra sede'):
    ubic = 'CEHTA2' if turno.recurso.ubicacion != 'CEHTA2' else 'ICPL'
    return Recurso.objects.create(
        nombre=nombre, ubicacion=ubic, tipo_recurso=turno.recurso.tipo_recurso, activo=True,
    )


def _reagenda(turno, recurso):
    return ca.verificar_reagenda(
        turno, medico_id=turno.medico_id, paciente_id=turno.paciente_id, recurso_id=recurso.pk,
        origen=turno.origen, modalidad=turno.modalidad_cobertura,
    )


def _corregir(mov, clave, tipo='AJUSTE_NEGATIVO', actor=None):
    return caja.registrar_correccion(
        mov, tipo=tipo, importe='10.00', motivo='Error de carga', clave_origen=clave, actor=actor,
    )


# ============================================================ 1. correcciones contables

def test_correccion_de_pago_app_no_lo_vuelve_presencial(flag_on):
    env, _, ret = _confirmada('R1A')
    turno = Turno.objects.select_related('recurso').get(pk=ret.turno_id)
    antes = ca.compromiso(turno.pk)
    assert (antes.app, antes.ventanilla) == (True, False)
    otra = _otra_sede(turno)
    assert _reagenda(turno, otra) is not None  # la app admite otra sede habilitada
    mov = MovimientoCaja.objects.get()
    c1 = _corregir(mov, 'R1A-CORR-0001', actor=env['user'])
    c2 = _corregir(c1, 'R1A-CORR-0002', tipo='AJUSTE_POSITIVO', actor=env['user'])  # ajuste sobre ajuste
    for _ in (c1, c2):
        comp = ca.compromiso(turno.pk)
        assert (comp.app, comp.ventanilla) == (True, False)
    assert _reagenda(turno, otra) is not None  # los permisos no cambian por contabilidad


def test_correccion_de_transferencia_historica_sigue_siendo_app(flag_on, monkeypatch):
    """Asiento de backfill (transferencia histórica) + corrección: canal de la app."""
    from types import SimpleNamespace

    monkeypatch.setattr(caja, 'registrar_cobro_transferencia', lambda ret, **kw: SimpleNamespace(pk=None))
    env, _, ret = _confirmada('R1H')  # confirmada sin asiento (anterior al libro)
    assert not MovimientoCaja.objects.exists()
    turno = Turno.objects.select_related('recurso').get(pk=ret.turno_id)
    from movil.tests.test_turnos_m09a1 import _backfill

    _backfill()  # migración 0011: asiento histórico de la transferencia
    historico = MovimientoCaja.objects.get()
    assert historico.origen == 'BACKFILL_M09A1'
    c1 = _corregir(historico, 'R1H-CORR-0001', actor=env['user'])
    _corregir(c1, 'R1H-CORR-0002', tipo='AJUSTE_POSITIVO', actor=env['user'])
    assert ca._origenes_efectivos([turno.pk]) == {'BACKFILL_M09A1'}
    comp = ca.compromiso(turno.pk)
    assert (comp.app, comp.ventanilla) == (True, False)
    assert _reagenda(turno, _otra_sede(turno)) is not None


def test_correccion_de_caja_presencial_no_cambia_canal_ni_sede(on):
    env = _consulta('R1P')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.registrar_cobro(env.user, env.turno.pk, '40.00', 'R1P-COBRO-001')
    mov = MovimientoCaja.objects.get()
    c1 = _corregir(mov, 'R1P-CORR-0001', actor=env.user)
    c2 = _corregir(c1, 'R1P-CORR-0002', tipo='AJUSTE_POSITIVO', actor=env.user)
    assert ca._origenes_efectivos([env.turno.pk]) == {'CAJA'}
    comp = ca.compromiso(env.turno.pk)
    assert (comp.app, comp.ventanilla) == (False, True)
    otra = _otra_sede(env.turno)
    with pytest.raises(ca.CompromisoAgendaError) as exc:
        _reagenda(env.turno, otra)
    assert exc.value.code == 'recurso'
    assert c2.corrige_id == c1.pk


# ============================================================ 2. volumen y lotes

def _turnos_realizados(env, n):
    base = env.turno
    Turno.objects.bulk_create([
        Turno(
            paciente=env.paciente, medico=env.medico, recurso=env.recurso,
            fecha_hora_inicio=base.fecha_hora_inicio + timedelta(minutes=30 * (i + 1)),
            fecha_hora_fin=base.fecha_hora_inicio + timedelta(minutes=30 * (i + 1) + 20),
            estado='REALIZADO', origen='PRESENCIAL', modalidad_cobertura='PARTICULAR',
        )
        for i in range(n)
    ])
    return list(Turno.objects.filter(recurso=env.recurso, estado='REALIZADO').order_by('pk'))


def test_recurso_con_5001_turnos_sin_dinero_no_esta_comprometido():
    env = _consulta('R2V')
    Turno.objects.filter(pk=env.turno.pk).update(estado='REALIZADO')
    _turnos_realizados(env, 5000)
    assert Turno.objects.filter(recurso=env.recurso).count() == 5001
    assert ca.recurso_comprometido(env.recurso.pk) is False
    assert ca.recurso_comprometido(env.recurso.pk, incluir_historicos=True) is False


def test_pago_unico_tras_el_primer_lote_se_encuentra(monkeypatch):
    monkeypatch.setattr(ca, 'LOTE_BUSQUEDA', 3)
    env = _consulta('R2L')
    Turno.objects.filter(pk=env.turno.pk).update(estado='REALIZADO')
    turnos = _turnos_realizados(env, 9)
    assert ca.recurso_comprometido(env.recurso.pk) is False
    _pago_app(turnos[-1])  # el único pago está en el último lote
    assert ca.recurso_comprometido(env.recurso.pk) is True


def test_pago_en_la_cadena_del_ultimo_lote_se_encuentra(monkeypatch):
    monkeypatch.setattr(ca, 'LOTE_BUSQUEDA', 2)
    env = _consulta('R2C')
    turnos = _turnos_realizados(env, 6)
    _pago_app(turnos[0])  # el pago está en el ANTECESOR (primer lote)...
    nuevo = _reprogramar(turnos[0])  # ...y el sucesor queda en otro recurso/lote
    Turno.objects.filter(pk=nuevo.pk).update(recurso=env.recurso, estado='CONFIRMADO')
    assert ca.recurso_comprometido(env.recurso.pk) is True


def test_cadenas_de_pacientes_distintos_no_se_mezclan(monkeypatch):
    """Dos cadenas coherentes con identidades distintas en un mismo lote no son una
    contradicción: cada cadena se evalúa por separado."""
    monkeypatch.setattr(ca, 'LOTE_BUSQUEDA', 50)
    env1 = _consulta('R2M1')
    env2 = _consulta('R2M2')
    Turno.objects.filter(pk=env2.turno.pk).update(recurso=env1.recurso)
    _pago_app(env1.turno)
    _pago_app(Turno.objects.get(pk=env2.turno.pk))
    # Dos pagos de identidades distintas (médico/paciente): comprometido, sin incoherencia.
    assert ca.recurso_comprometido(env1.recurso.pk) is True
    assert ca.tiene_compromiso(env1.turno.pk) is True
    assert ca.tiene_compromiso(env2.turno.pk) is True
    assert ca.compromiso(env1.turno.pk).identidad != ca.compromiso(env2.turno.pk).identidad


def test_cadena_realmente_ambigua_protege(monkeypatch):
    env = _consulta('R2A')
    a = env.turno
    n1 = _reprogramar(a)
    n2 = _reprogramar(n1, dias=7)
    Turno.objects.filter(pk__in=(a.pk, n1.pk, n2.pk)).update(estado='REALIZADO')
    assert ca.recurso_comprometido(env.recurso.pk) is False  # sin dinero, cadena sana
    HistorialReprogramacionTurno.objects.create(turno_anterior=n2, turno_nuevo=a, motivo='ciclo')
    _pago_app(a)
    assert ca.recurso_comprometido(env.recurso.pk) is True  # ciclo con dinero
    monkeypatch.setattr(ca, 'LIMITE_CADENA', 1)
    assert ca.recurso_comprometido(env.recurso.pk) is True  # cadena que supera el límite


# ============================================================ 3. cerrojos ordenados

class _RegistroCerrojos:
    def __init__(self, monkeypatch):
        self.eventos = []
        original = ret_mod.bloquear_fila

        def espiar(modelo, pk):
            self.eventos.append((modelo.__name__, pk))
            return original(modelo, pk)

        monkeypatch.setattr(ret_mod, 'bloquear_fila', espiar)

    def primeros(self):
        vistos, resultado = set(), []
        for e in self.eventos:
            if e not in vistos:
                vistos.add(e)
                resultado.append(e)
        return resultado


RANGO = {'EstudioComplementario': 0, 'SesionActividad': 1, 'Turno': 2, 'Paciente': 3, 'Medico': 4, 'Recurso': 5}


def _assert_orden(eventos):
    rangos = [RANGO[m] for m, _ in eventos]
    assert rangos == sorted(rangos), eventos
    for modelo in ('Paciente', 'Medico', 'Recurso'):
        pks = [pk for m, pk in eventos if m == modelo]
        assert pks == sorted(pks), eventos


def test_edicion_directa_toma_cerrojos_en_orden_global(monkeypatch):
    env = _consulta('R3O')
    otro = _otro_medico('R3O')
    _, otro_pac = _paciente('R3O-P2')
    otra = _otra_sede(env.turno)
    registro = _RegistroCerrojos(monkeypatch)
    with transaction.atomic():
        ca.proteger_edicion_turno(
            env.turno.pk, {'paciente': otro_pac, 'medico': otro, 'recurso': otra},
        )
    nombres = [m for m, _ in registro.primeros()]
    assert nombres.count('Paciente') == 2 and nombres.count('Medico') == 2 and nombres.count('Recurso') == 2
    _assert_orden(registro.primeros())


def test_api_toma_cerrojos_en_orden_global_y_actualiza(monkeypatch):
    env = _consulta('R3A')
    _, otro_pac = _paciente('R3A-P2')
    registro = _RegistroCerrojos(monkeypatch)
    cliente, _ = _admin()
    r = cliente.patch(f'/api/turnos/{env.turno.pk}/', {'paciente_id': otro_pac.pk}, format='json')
    assert r.status_code == 200, r.data
    _assert_orden(registro.primeros())


def test_estudio_cerrojos_estudio_sesion_turno_primero(on, monkeypatch):
    env = _estudio('R3E')
    otro = _otro_medico('R3E')
    registro = _RegistroCerrojos(monkeypatch)
    with transaction.atomic():
        ca.proteger_edicion_turno(env.turno.pk, {'medico': otro})
    _assert_orden(registro.primeros())
    assert registro.primeros()[0][0] == 'EstudioComplementario'


def test_serializer_directo_con_compromiso_rechaza_y_el_inocuo_pasa(on):
    env = _consulta('R3S')
    _pago_app(env.turno)
    otro = _otro_medico('R3S')
    _, otro_pac = _paciente('R3S-P2')
    otra = _otra_sede(env.turno)
    # La validación del serializer ya frena parte de los casos; los que la superan caen
    # en la regla única de ``update`` (recurso de otra sede con pago de la app no aplica:
    # se usa un cambio de franja/estado que sí llega a ``update``).
    for datos in ({'medico_id': otro.pk}, {'paciente_id': otro_pac.pk}):
        s = TurnoSerializer(Turno.objects.get(pk=env.turno.pk), data=datos, partial=True)
        if s.is_valid():
            with pytest.raises(drf_serializers.ValidationError):
                s.save()
    s = TurnoSerializer(Turno.objects.get(pk=env.turno.pk), data={'estado': 'CANCELADO'}, partial=True)
    if s.is_valid():
        with pytest.raises(drf_serializers.ValidationError):
            s.save()
    assert Turno.objects.get(pk=env.turno.pk).estado != 'CANCELADO'
    # Con cuenta de caja la sede acordada también se protege en la ruta directa.
    env2 = _consulta('R3S2')
    cp.fijar_valor(env2.user, env2.turno.pk, '100.00')
    otra2 = _otra_sede(env2.turno, 'Otra sede 2')
    r = TurnoSerializer(Turno.objects.get(pk=env2.turno.pk), data={'recurso_id': otra2.pk}, partial=True)
    assert r.is_valid(), r.errors
    with pytest.raises(drf_serializers.ValidationError):
        r.save()
    assert Turno.objects.get(pk=env2.turno.pk).recurso_id == env2.recurso.pk
    inocuo = TurnoSerializer(Turno.objects.get(pk=env.turno.pk), data={'motivo_reserva': 'Sin riesgo'}, partial=True)
    assert inocuo.is_valid(), inocuo.errors
    inocuo.save()
    turno = Turno.objects.get(pk=env.turno.pk)
    assert turno.medico_id == env.medico.pk and turno.paciente_id == env.paciente.pk
    assert turno.motivo_reserva == 'Sin riesgo'


def test_serializer_recurso_instancia_desactualizada_no_revierte_sede():
    env = _consulta('R3R')
    vieja = Recurso.objects.get(pk=env.recurso.pk)  # lectura anterior a la mudanza
    Recurso.objects.filter(pk=env.recurso.pk).update(ubicacion='ICPL')
    s = RecursoSerializer(vieja, data={'nombre': 'Renombrado'}, partial=True)
    assert s.is_valid(), s.errors
    s.save()
    actual = Recurso.objects.get(pk=env.recurso.pk)
    assert actual.nombre == 'Renombrado' and actual.ubicacion == 'ICPL'


def test_serializer_recurso_con_compromiso_no_cambia_sede_pero_si_nombre(on):
    env = _consulta('R3Q')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    s = RecursoSerializer(Recurso.objects.get(pk=env.recurso.pk), data={'ubicacion': 'ICPL'}, partial=True)
    assert s.is_valid(), s.errors
    with pytest.raises(drf_serializers.ValidationError):
        s.save()
    ok = RecursoSerializer(Recurso.objects.get(pk=env.recurso.pk), data={'nombre': 'Solo nombre'}, partial=True)
    assert ok.is_valid(), ok.errors
    ok.save()
    assert Recurso.objects.get(pk=env.recurso.pk).ubicacion == env.recurso.ubicacion


# ============================================================ admin: borrados en la propia transacción

class _Msg:
    def __init__(self):
        self.mensajes = []

    def __call__(self, request, mensaje, nivel=None, **kw):
        self.mensajes.append(mensaje)


def test_admin_turno_borrado_por_lote_con_pago_sobrevenido(monkeypatch):
    ma = dj_admin.site._registry[Turno]
    msg = _Msg()
    monkeypatch.setattr(ma, 'message_user', msg)
    e1, e2 = _consulta('R4A'), _consulta('R4B')
    # El pago llega después de armar la selección (pago sobrevenido).
    seleccion = Turno.objects.filter(pk__in=(e1.turno.pk, e2.turno.pk))
    _pago_app(e2.turno)
    ma.delete_queryset(None, seleccion)
    assert Turno.objects.filter(pk__in=(e1.turno.pk, e2.turno.pk)).count() == 2
    assert msg.mensajes
    ma.delete_queryset(None, Turno.objects.filter(pk=e1.turno.pk))  # sin dinero: se borra
    assert not Turno.objects.filter(pk=e1.turno.pk).exists()


def test_admin_turno_borrado_individual_protegido(monkeypatch):
    ma = dj_admin.site._registry[Turno]
    monkeypatch.setattr(ma, 'message_user', _Msg())
    env = _consulta('R4I')
    _pago_app(env.turno)
    ma.delete_model(None, env.turno)
    assert Turno.objects.filter(pk=env.turno.pk).exists()
    assert ma.has_delete_permission(None, env.turno) is False


def test_admin_historial_borrado_por_lote_de_cadena_con_pago(monkeypatch):
    ma = dj_admin.site._registry[HistorialReprogramacionTurno]
    msg = _Msg()
    monkeypatch.setattr(ma, 'message_user', msg)
    env = _consulta('R4H')
    nuevo = _reprogramar(env.turno)
    seleccion = HistorialReprogramacionTurno.objects.filter(turno_anterior=env.turno)
    _pago_app(env.turno)  # sobrevenido
    ma.delete_queryset(None, seleccion)
    assert HistorialReprogramacionTurno.objects.filter(turno_nuevo=nuevo).exists()
    assert msg.mensajes


def test_admin_recurso_borrado_por_lote_con_compromiso(monkeypatch, on):
    ma = dj_admin.site._registry[Recurso]
    msg = _Msg()
    monkeypatch.setattr(ma, 'message_user', msg)
    env = _consulta('R4R')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    ma.delete_queryset(None, Recurso.objects.filter(pk=env.recurso.pk))
    assert Recurso.objects.filter(pk=env.recurso.pk).exists() and msg.mensajes


def test_recepcion_usa_importacion_local_normal():
    from recepcion import services

    fuente = inspect.getsource(services._normalizar_medico_turno)
    assert '__import__' not in fuente and 'tiene_compromiso' in fuente


# ============================================================ 4. servicios reales de estudio

def _admin_user():
    from django.contrib.auth import get_user_model

    existente = get_user_model().objects.filter(username='adm-b1r-est').first()
    return existente or _user('adm-b1r-est', 'admin', is_staff=True, is_superuser=True)


def _franja(medico, recurso, dias):
    """Franja ESTUDIO publicada del médico en la sala, el día de la reagenda."""
    from datetime import time as hora

    from medicos.models import DisponibilidadMedico

    dia = _inicio(dias, 11).date()
    DisponibilidadMedico.objects.get_or_create(
        medico=medico, recurso=recurso, dia_semana=dia.weekday(), tipo='ESTUDIO',
        defaults=dict(hora_inicio=hora(9, 0), hora_fin=hora(14, 0), activo=True),
    )


def _reprogramar_estudio(env, user, *, medico=None, recurso=None, dias=8, sesion_id=None):
    from estudios.services import reprogramar_turno_estudio

    ini = _inicio(dias, 11)
    _franja(medico or env.medico, recurso or env.recurso, dias)
    return reprogramar_turno_estudio(
        EstudioComplementario.objects.get(pk=env.estudio.pk), user=user,
        recurso=recurso or env.recurso, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=30), motivo='Cambio de agenda',
        medico=medico or env.medico, sesion_id=sesion_id,
    )


def test_reprogramacion_de_estudio_valida_conserva_importe(on):
    env = _estudio('R5V')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    _reprogramar_estudio(env, _admin_user())
    sesion = SesionActividad.objects.get(pk=env.sesion.pk)
    assert sesion.turno_id != env.turno.pk
    cuentas = CuentaPrestacionCaja.objects.all()
    assert cuentas.count() == 1 and cuentas.get().importe_total == Decimal('100.00')
    comp = ca.compromiso(sesion.turno_id)
    assert comp is not None and comp.ventanilla is True


def test_reprogramacion_de_estudio_con_profesional_distinto_se_rechaza(on):
    from django.core.exceptions import ValidationError as DjValidationError
    from rest_framework.exceptions import ValidationError as DrfValidationError

    env = _estudio('R5M')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    otro = _otro_medico('R5M')
    MedicoTipoEstudio.objects.create(medico=otro, tipo_estudio=env.tipo)
    with pytest.raises((DjValidationError, DrfValidationError)):
        _reprogramar_estudio(env, _admin_user(), medico=otro)
    assert SesionActividad.objects.get(pk=env.sesion.pk).turno_id == env.turno.pk
    assert not HistorialTurnoSesionActividad.objects.filter(sesion=env.sesion).exists()


def test_reprogramacion_de_estudio_sala_habilitada_y_no_habilitada(on):
    from django.core.exceptions import ValidationError as DjValidationError
    from rest_framework.exceptions import ValidationError as DrfValidationError

    env = _estudio('R5S')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    sala = Recurso.objects.create(
        nombre='Sala 2', ubicacion=env.recurso.ubicacion, tipo_recurso='SALA_PROCEDIMIENTO', activo=True,
    )
    with pytest.raises((DjValidationError, DrfValidationError)):
        _reprogramar_estudio(env, _admin_user(), recurso=sala)  # sin habilitar
    TipoEstudioSala.objects.create(tipo_estudio=env.tipo, recurso=sala)
    _reprogramar_estudio(env, _admin_user(), recurso=sala)
    assert SesionActividad.objects.get(pk=env.sesion.pk).turno.recurso_id == sala.pk


def test_reprogramacion_de_estudio_con_dos_sesiones_solo_toca_la_suya(on):
    env = _estudio('R5D')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    ini = _inicio(4, 15)
    otro = Turno.objects.create(
        paciente=env.paciente, medico=env.medico, recurso=env.recurso, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), estado='RESERVADO', origen='PRESENCIAL',
        modalidad_cobertura='PARTICULAR',
    )
    SesionActividad.objects.create(estudio=env.estudio, numero_sesion=2, turno=otro, estado_sesion='PROGRAMADA')
    assert ca.compromiso(otro.pk) is None  # la 2.ª sesión no hereda el dinero de la 1.ª
    _reprogramar_estudio(env, _admin_user(), sesion_id=env.sesion.pk)
    assert SesionActividad.objects.get(estudio=env.estudio, numero_sesion=2).turno_id == otro.pk
    assert ca.compromiso(otro.pk) is None


@pytest.mark.parametrize('medico_distinto', [False, True])
def test_reasignacion_tras_no_asistencia_con_dinero(on, monkeypatch, medico_distinto):
    from django.core.exceptions import ValidationError as DjValidationError
    from rest_framework.exceptions import ValidationError as DrfValidationError

    from estudios import services as svc

    env = _estudio('R5R' + ('X' if medico_distinto else 'N'))
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    Turno.objects.filter(pk=env.turno.pk).update(estado='CANCELADO')
    SesionActividad.objects.filter(pk=env.sesion.pk).update(estado_sesion='PENDIENTE')
    EstudioComplementario.objects.filter(pk=env.estudio.pk).update(estado='CONFIRMADO')
    monkeypatch.setattr(svc, '_evidencia_no_asistencia_estudio', lambda *a, **k: True)
    medico = env.medico
    if medico_distinto:
        medico = _otro_medico('R5RX')
        MedicoTipoEstudio.objects.create(medico=medico, tipo_estudio=env.tipo)
    ini = _inicio(9, 11)
    _franja(medico, env.recurso, 9)
    llamar = lambda: svc.asignar_turno_estudio(  # noqa: E731
        EstudioComplementario.objects.get(pk=env.estudio.pk), user=_admin_user(), recurso=env.recurso,
        fecha_hora_inicio=ini, fecha_hora_fin=ini + timedelta(minutes=30), medico=medico,
    )
    if medico_distinto:
        with pytest.raises((DjValidationError, DrfValidationError)):
            llamar()
        assert SesionActividad.objects.get(pk=env.sesion.pk).turno_id == env.turno.pk
    else:
        llamar()
        nuevo = SesionActividad.objects.get(pk=env.sesion.pk).turno_id
        assert nuevo != env.turno.pk
        assert CuentaPrestacionCaja.objects.get().importe_total == Decimal('100.00')


# ============================================================ 5. carreras PostgreSQL

def _hilo(fn, resultados, clave):
    try:
        resultados[clave] = ('ok', fn())
    except Exception as exc:  # noqa: BLE001
        resultados[clave] = ('error', f'{type(exc).__name__}')
    finally:
        connections.close_all()


def _lanzar(fn, resultados, clave):
    h = threading.Thread(target=_hilo, args=(fn, resultados, clave))
    h.start()
    return h


def _cliente_thread():
    u = _user('admin-b1r-th', 'admin', is_staff=True, is_superuser=True)
    c = APIClient()
    c.force_authenticate(u)
    return c


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_cobro_primero_luego_cambio_de_titular_se_rechaza(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('RG1')
    _, otro_pac = _paciente('RG1-P2')
    tomado, liberar, res = threading.Event(), threading.Event(), {}

    def cobro():
        with transaction.atomic():
            ca.bloquear_turno(env.turno.pk)
            tomado.set()
            cp.fijar_valor(env.user, env.turno.pk, '100.00')
            liberar.wait(10)

    def patch():
        return _cliente_thread().patch(
            f'/api/turnos/{env.turno.pk}/', {'paciente_id': otro_pac.pk}, format='json',
        ).status_code

    h1 = _lanzar(cobro, res, 'cobro')
    try:
        assert tomado.wait(10)
        h2 = _lanzar(patch, res, 'patch')
        h2.join(0.7)
        assert h2.is_alive()  # espera el cerrojo del turno: sin cambios intermedios
        liberar.set()
        h1.join(20)
        h2.join(20)
        assert not h1.is_alive() and not h2.is_alive()
    finally:
        liberar.set()
        connections.close_all()
    assert res['cobro'][0] == 'ok' and res['patch'] == ('ok', 400), res
    turno = Turno.objects.get(pk=env.turno.pk)
    assert turno.paciente_id == env.paciente.pk
    assert CuentaPrestacionCaja.objects.get().paciente_id == env.paciente.pk


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_cambio_de_titular_primero_luego_cobro_coherente(settings, monkeypatch):
    settings.CAJA_PRESENCIAL_ENABLED = True
    from turnos.views import TurnoViewSet

    env = _consulta('RG2')
    _, otro_pac = _paciente('RG2-P2')
    en_vuelo, seguir, res = threading.Event(), threading.Event(), {}
    original = TurnoViewSet._validar_agenda

    def frenado(self, serializer, instance=None):
        en_vuelo.set()
        seguir.wait(10)
        return original(self, serializer, instance)

    monkeypatch.setattr(TurnoViewSet, '_validar_agenda', frenado)

    def patch():
        return _cliente_thread().patch(
            f'/api/turnos/{env.turno.pk}/', {'paciente_id': otro_pac.pk}, format='json',
        ).status_code

    h1 = _lanzar(patch, res, 'patch')
    try:
        assert en_vuelo.wait(10)
        h2 = _lanzar(lambda: cp.fijar_valor(env.user, env.turno.pk, '100.00'), res, 'cobro')
        h2.join(0.7)
        assert h2.is_alive()  # el cobro espera el cerrojo del turno
        seguir.set()
        h1.join(20)
        h2.join(20)
        assert not h1.is_alive() and not h2.is_alive()
    finally:
        seguir.set()
        connections.close_all()
    assert res['patch'] == ('ok', 200), res
    turno = Turno.objects.get(pk=env.turno.pk)
    assert turno.paciente_id == otro_pac.pk
    # Cualquier cuenta existente corresponde al titular FINAL (nunca queda cruzada).
    assert all(c.paciente_id == turno.paciente_id for c in CuentaPrestacionCaja.objects.all())


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_cobro_primero_luego_cambio_de_sede_se_rechaza(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('RG3')
    tomado, liberar, res = threading.Event(), threading.Event(), {}

    def cobro():
        with transaction.atomic():
            ca.bloquear_turno(env.turno.pk)
            ret_mod.bloquear_fila(Recurso, env.recurso.pk)
            tomado.set()
            cp.fijar_valor(env.user, env.turno.pk, '100.00')
            liberar.wait(10)

    def patch():
        return _cliente_thread().patch(
            f'/api/recursos/{env.recurso.pk}/', {'ubicacion': 'ICPL'}, format='json',
        ).status_code

    h1 = _lanzar(cobro, res, 'cobro')
    try:
        assert tomado.wait(10)
        h2 = _lanzar(patch, res, 'patch')
        h2.join(0.7)
        assert h2.is_alive()
        liberar.set()
        h1.join(20)
        h2.join(20)
        assert not h1.is_alive() and not h2.is_alive()
    finally:
        liberar.set()
        connections.close_all()
    assert res['patch'] == ('ok', 400), res
    assert Recurso.objects.get(pk=env.recurso.pk).ubicacion == env.recurso.ubicacion


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_cambio_de_sede_primero_luego_cobro_usa_la_sede_final(settings, monkeypatch):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('RG4')
    en_vuelo, seguir, res = threading.Event(), threading.Event(), {}
    original = ca.proteger_cambio_recurso

    def frenado(recurso_pk, data):
        resultado = original(recurso_pk, data)  # recurso ya bloqueado y verificado
        en_vuelo.set()
        seguir.wait(10)
        return resultado

    monkeypatch.setattr(ca, 'proteger_cambio_recurso', frenado)

    def patch():
        return _cliente_thread().patch(
            f'/api/recursos/{env.recurso.pk}/', {'ubicacion': 'ICPL'}, format='json',
        ).status_code

    h1 = _lanzar(patch, res, 'patch')
    try:
        assert en_vuelo.wait(10)
        h2 = _lanzar(lambda: cp.fijar_valor(env.user, env.turno.pk, '100.00'), res, 'cobro')
        h2.join(0.7)
        seguir.set()
        h1.join(20)
        h2.join(20)
        assert not h1.is_alive() and not h2.is_alive()
    finally:
        seguir.set()
        connections.close_all()
    assert res['patch'] == ('ok', 200), res
    sede_final = Recurso.objects.get(pk=env.recurso.pk).ubicacion
    assert sede_final == 'ICPL'
    for cuenta in CuentaPrestacionCaja.objects.all():
        assert cuenta.sede == sede_final  # nunca una cuenta con la sede vieja


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_cambios_cruzados_de_titular_no_se_bloquean_entre_si():
    e1, e2 = _consulta('RG5A'), _consulta('RG5B')
    res = {}

    clientes = [APIClient(), APIClient()]
    admin = _user('admin-b1r-th', 'admin', is_staff=True, is_superuser=True)
    for c in clientes:
        c.force_authenticate(admin)

    def patch(cliente, turno, paciente):
        return lambda: cliente.patch(
            f'/api/turnos/{turno.pk}/', {'paciente_id': paciente.pk}, format='json',
        ).status_code

    hilos = [
        _lanzar(patch(clientes[0], e1.turno, e2.paciente), res, 'uno'),
        _lanzar(patch(clientes[1], e2.turno, e1.paciente), res, 'dos'),
    ]
    try:
        for h in hilos:
            h.join(30)
        assert not any(h.is_alive() for h in hilos)
    finally:
        connections.close_all()
    assert all(r[0] == 'ok' for r in res.values()), res  # sin deadlock ni excepción
    assert set(Paciente.objects.values_list('pk', flat=True)) >= {e1.paciente.pk, e2.paciente.pk}


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_borrado_por_lote_con_pago_sobrevenido_no_borra(monkeypatch):
    ma = dj_admin.site._registry[Turno]
    monkeypatch.setattr(ma, 'message_user', _Msg())
    e1, e2 = _consulta('RG6A'), _consulta('RG6B')
    tomado, liberar, res = threading.Event(), threading.Event(), {}

    def pagar():
        with transaction.atomic():
            ca.bloquear_turno(e2.turno.pk)
            tomado.set()
            _pago_app(Turno.objects.get(pk=e2.turno.pk))
            liberar.wait(10)

    def borrar():
        ma.delete_queryset(None, Turno.objects.filter(pk__in=(e1.turno.pk, e2.turno.pk)))

    h1 = _lanzar(pagar, res, 'pago')
    try:
        assert tomado.wait(10)
        h2 = _lanzar(borrar, res, 'borrado')
        h2.join(0.7)
        assert h2.is_alive()  # espera el cerrojo del turno con pago en curso
        liberar.set()
        h1.join(20)
        h2.join(20)
        assert not h1.is_alive() and not h2.is_alive()
    finally:
        liberar.set()
        connections.close_all()
    assert Turno.objects.filter(pk__in=(e1.turno.pk, e2.turno.pk)).count() == 2
