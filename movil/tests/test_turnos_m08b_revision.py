"""TURNOS-M08b (segunda revisión): orden de bloqueos de «Estoy en sala», revalidación tras
las esperas, «Ya voy» con reloj posterior al bloqueo, puesto por sede del turno desde la app
y hora de referencia del servidor en GET /recepcion/hoy/.

Datos ficticios; sin red. Las carreras con dos conexiones corren solo en PostgreSQL; cada
hilo cierra su conexión en ``finally``. En SQLite se verifica la secuencia equivalente.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models.query import QuerySet
from django.utils import timezone
from rest_framework.test import APIClient

from medicos.models import Especialidad, Medico
from movil.models import PagoReservaTurno, SesionMovil
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from recepcion import services
from recepcion.models import LlegadaRecepcion, PuestoRecepcion
from turnos.models import Recurso, Turno

F = LlegadaRecepcion.EstadoFlujo
TZ = ZoneInfo('America/Argentina/Buenos_Aires')
FIJO = datetime(2027, 3, 15, 12, 0, tzinfo=TZ)
HOY = '/api/movil/recepcion/hoy/'
SALA = '/api/movil/recepcion/estoy-en-sala/'
LLAMADO = '/api/movil/llamado-activo/'

_n = {'i': 0}


@pytest.fixture
def reloj():
    """Reloj del servidor controlable (las pruebas lo mueven durante una espera simulada)."""
    estado = {'ahora': FIJO}
    with patch('django.utils.timezone.now', side_effect=lambda: estado['ahora']):
        yield estado


def _login_paciente():
    _n['i'] += 1
    cache.clear()
    u = get_user_model().objects.create_user(
        username=f'm08br-pac-{_n["i"]}', password='test-password', rol='paciente'
    )
    p = Paciente.objects.create(
        user=u, nombre='Ficticio', apellido=f'M08BR{_n["i"]}', dni=f'M08BR-{_n["i"]}',
        obra_social=os_ref('PARTICULAR'),
    )
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': u.username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c, u, p


def _crear_base(ubicacion=None):
    _n['i'] += 1
    du = get_user_model().objects.create_user(username=f'm08br-doc-{_n["i"]}', password='x', rol='medico')
    m = Medico.objects.create(
        user=du, nombre='Doc', apellido='M08BR', matricula=f'M08BR-M{_n["i"]}',
        especialidad=Especialidad.objects.create(nombre=f'Clínica M08b rev {_n["i"]}'),
    )
    rec = Recurso.objects.create(
        nombre=f'Cons M08br {_n["i"]}', tipo_recurso='CONSULTORIO', activo=True, ubicacion=ubicacion or ''
    )
    puesto = PuestoRecepcion.objects.create(
        codigo=f'm08br-{_n["i"]}', nombre='Puesto común M08br', modo='TODO', activo=True
    )
    return m, rec, puesto


@pytest.fixture
def base(db, reloj):
    c, u, p = _login_paciente()
    m, rec, puesto = _crear_base()
    return c, u, p, m, rec, puesto


def _turno(p, m, rec, *, minutos=30, modalidad='PARTICULAR', estado='CONFIRMADO', inicio=None):
    inicio = inicio or FIJO + timedelta(minutes=minutos)
    return Turno.objects.create(
        paciente=p, medico=m, recurso=rec, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado=estado, modalidad_cobertura=modalidad,
    )


def _llamado(p, t, puesto, *, llamado_en, fecha=None):
    return LlegadaRecepcion.objects.create(
        paciente=p, turno=t, puesto=puesto, tipo_actividad='CONSULTA', estado_flujo=F.LLAMADO,
        fecha=fecha or timezone.localdate(llamado_en), checkin_en=llamado_en - timedelta(minutes=20),
        zona_llamado='MEDICO', llamado_en=llamado_en, destino_label='Consultorio 3',
    )


def _espiar_bloqueos(al_bloquear=None):
    """Registra el modelo de cada ``select_for_update`` (orden de bloqueo) y permite
    simular un cambio concurrente justo antes de obtener cada bloqueo."""
    orden = []
    original = QuerySet.select_for_update

    def espia(self, *a, **k):
        orden.append(self.model.__name__)
        if al_bloquear is not None:
            al_bloquear(self.model.__name__, orden)
        return original(self, *a, **k)

    return orden, patch.object(QuerySet, 'select_for_update', espia)


def _primeros(orden):
    vistos = []
    for nombre in orden:
        if nombre not in vistos:
            vistos.append(nombre)
    return vistos


# ------------------------------------------------------------------ 1. orden de bloqueos

def test_estoy_en_sala_bloquea_turno_luego_paciente_luego_llegada(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    orden, espia = _espiar_bloqueos()
    with espia:
        r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 200, r.data
    assert _primeros(orden)[:3] == ['Turno', 'Paciente', 'LlegadaRecepcion']


def test_ya_voy_bloquea_paciente_luego_llegada_sin_turno(base, reloj):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    _llamado(p, t, puesto, llamado_en=FIJO - timedelta(minutes=5))
    orden, espia = _espiar_bloqueos()
    with espia:
        r = c.post(LLAMADO)
    assert r.status_code == 200, r.content
    assert _primeros(orden) == ['Paciente', 'LlegadaRecepcion']


def test_turno_reasignado_mientras_espera_el_bloqueo(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    otro = Paciente.objects.create(nombre='Otro', apellido='M08BR', dni='M08BR-OTRO')

    def cambio(modelo, orden):
        if modelo == 'Turno' and orden.count('Turno') == 1:
            Turno.objects.filter(pk=t.pk).update(paciente=otro)  # edición del personal

    _, espia = _espiar_bloqueos(cambio)
    with espia:
        r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert r.data.get('code') == 'turno_no_disponible'
    assert 'Otro' not in json.dumps(r.data, default=str)
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


@pytest.mark.parametrize('cambio', ['revocada', 'vencida', 'inactivo', 'desvinculado'])
def test_titular_revalidado_despues_de_esperar_el_turno(base, cambio):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)

    def al_bloquear(modelo, orden):
        if modelo != 'Turno' or orden.count('Turno') != 1:
            return
        if cambio == 'revocada':
            SesionMovil.objects.filter(user=u).update(revocada=True)
        elif cambio == 'vencida':
            SesionMovil.objects.filter(user=u).update(expira_en=FIJO - timedelta(seconds=1))
        elif cambio == 'inactivo':
            get_user_model().objects.filter(pk=u.pk).update(is_active=False)
        else:
            Paciente.objects.filter(pk=p.pk).update(user=None)

    _, espia = _espiar_bloqueos(al_bloquear)
    with espia:
        r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert r.data.get('code') == 'turno_no_disponible'
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


@pytest.mark.parametrize('salto', ['fin_ventana', 'otro_dia'])
def test_dia_y_ventana_revalidados_con_el_reloj_posterior_a_la_espera(base, reloj, salto):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, minutos=30)
    nuevo = FIJO + (timedelta(minutes=31) if salto == 'fin_ventana' else timedelta(hours=13))

    def al_bloquear(modelo, orden):
        if modelo == 'Paciente' and orden.count('Paciente') == 1:
            reloj['ahora'] = nuevo  # la espera del bloqueo cruzó el inicio o el día

    _, espia = _espiar_bloqueos(al_bloquear)
    with espia:
        r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


# ------------------------------------------------------------------ 2. puesto por sede (app)

def test_app_usa_puesto_de_la_sede_del_turno_no_el_fallback_global(db, reloj):
    PuestoRecepcion.objects.all().delete()
    c, u, p = _login_paciente()
    m, rec, _ = _crear_base(ubicacion='CEHTA')
    PuestoRecepcion.objects.all().delete()
    icpl = PuestoRecepcion.objects.create(
        codigo='m08br-icpl', nombre='ICPL', modo='TODO', activo=True, es_fallback=True, orden=0, ubicacion='ICPL'
    )
    cehta = PuestoRecepcion.objects.create(
        codigo='m08br-cehta', nombre='CEHTA', modo='TODO', activo=True, orden=5, ubicacion='CEHTA'
    )
    t = _turno(p, m, rec)
    r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 200, r.data
    ll = LlegadaRecepcion.objects.get(turno=t)
    assert ll.puesto_id == cehta.pk and ll.puesto_id != icpl.pk


def test_app_sin_puesto_valido_falla_seguro_y_sin_texto_tecnico(db, reloj):
    c, u, p = _login_paciente()
    m, rec, _ = _crear_base(ubicacion='CEHTA')
    PuestoRecepcion.objects.all().delete()
    PuestoRecepcion.objects.create(
        codigo='m08br-icpl2', nombre='ICPL', modo='TODO', activo=True, es_fallback=True, ubicacion='ICPL'
    )
    t = _turno(p, m, rec)
    r = c.post(SALA, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert r.data.get('code') == 'anuncio_no_disponible'
    assert 'puesto' not in json.dumps(r.data, default=str).lower()
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


# ------------------------------------------------------------------ 3. «Ya voy» tras la espera

def _post_estricto(c, ll):
    d = c.get(LLAMADO).json()
    assert d['activo'] is True and d['llegada_id'] == ll.pk
    return d, (lambda: c.post(LLAMADO, {'llegada_id': d['llegada_id'], 'llamado_en': d['llamado_en']}, format='json'))


def _durante_bloqueo_llegada(accion):
    original = services._bloquear_llegada

    def envoltura(llegada_id):
        accion()
        return original(llegada_id)

    return patch.object(services, '_bloquear_llegada', envoltura)


def test_ya_voy_estricto_iso_exacto(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5, microseconds=-654321))
    d = c.get(LLAMADO).json()
    truncado = timezone.localtime(ll.llamado_en).replace(microsecond=0).isoformat()
    r = c.post(LLAMADO, {'llegada_id': ll.pk, 'llamado_en': truncado}, format='json')
    assert r.status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO
    r = c.post(LLAMADO, {'llegada_id': ll.pk, 'llamado_en': d['llamado_en']}, format='json')
    assert r.status_code == 200, r.content
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION


@pytest.mark.parametrize('modo', ['estricto', 'compatible'])
def test_ya_voy_vencido_al_obtener_el_bloqueo(base, reloj, modo):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5))
    _, enviar = _post_estricto(c, ll)

    def vencer():
        reloj['ahora'] = FIJO + services.VIGENCIA_LLAMADO_MOVIL

    with _durante_bloqueo_llegada(vencer):
        r = enviar() if modo == 'estricto' else c.post(LLAMADO)
    if modo == 'estricto':
        assert r.status_code == 409
    else:
        assert r.status_code == 200 and r.data == {'ok': True, 'activo': False}
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_ya_voy_cambio_de_dia_al_obtener_el_bloqueo(db, reloj):
    noche = datetime(2027, 3, 15, 23, 58, tzinfo=TZ)
    reloj['ahora'] = noche
    c, u, p = _login_paciente()
    m, rec, puesto = _crear_base()
    t = _turno(p, m, rec, inicio=noche - timedelta(minutes=10))
    ll = _llamado(p, t, puesto, llamado_en=noche - timedelta(minutes=3))
    _, enviar = _post_estricto(c, ll)

    def pasar_medianoche():
        reloj['ahora'] = noche + timedelta(minutes=3)  # 00:01 del día siguiente

    with _durante_bloqueo_llegada(pasar_medianoche):
        r = enviar()
    assert r.status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_ya_voy_reloj_atrasado_tras_la_espera_no_confirma_llamado_futuro(base, reloj):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=1))
    _, enviar = _post_estricto(c, ll)

    def atrasar():
        reloj['ahora'] = FIJO - timedelta(minutes=2)  # el llamado quedaría "en el futuro"

    with _durante_bloqueo_llegada(atrasar):
        r = enviar()
    assert r.status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_ya_voy_rellamado_durante_la_espera_no_confirma_otro_llamado(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5))
    _, enviar = _post_estricto(c, ll)

    def rellamar():
        LlegadaRecepcion.objects.filter(pk=ll.pk).update(llamado_en=FIJO - timedelta(minutes=1))

    with _durante_bloqueo_llegada(rellamar):
        r = enviar()
    assert r.status_code == 409
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


@pytest.mark.parametrize('modo', ['estricto', 'compatible'])
@pytest.mark.parametrize('cambio', ['revocada', 'vencida', 'inactivo', 'desvinculado'])
def test_ya_voy_revalida_cuenta_y_sesion_al_concluir_la_espera(base, modo, cambio):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5))
    _, enviar = _post_estricto(c, ll)

    def invalidar():
        if cambio == 'revocada':
            SesionMovil.objects.filter(user=u).update(revocada=True)
        elif cambio == 'vencida':
            SesionMovil.objects.filter(user=u).update(expira_en=FIJO)
        elif cambio == 'inactivo':
            get_user_model().objects.filter(pk=u.pk).update(is_active=False)
        else:
            Paciente.objects.filter(pk=p.pk).update(user=None)

    with _durante_bloqueo_llegada(invalidar):
        r = enviar() if modo == 'estricto' else c.post(LLAMADO)
    assert r.status_code in ((409,) if modo == 'estricto' else (200,))
    if modo == 'compatible':
        assert r.data == {'ok': True, 'activo': False}
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


def test_ya_voy_cuerpo_vacio_sigue_confirmando(base):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5))
    with _durante_bloqueo_llegada(lambda: None):
        r = c.post(LLAMADO)
    assert r.status_code == 200, r.content
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ATENCION


def test_servicio_con_reloj_inyectado_lo_conserva(base, reloj):
    c, u, p, m, rec, puesto = base
    ll = _llamado(p, _turno(p, m, rec), puesto, llamado_en=FIJO - timedelta(minutes=5))

    def mover():
        reloj['ahora'] = FIJO + timedelta(days=1)  # ignorado: el instante es el inyectado

    with _durante_bloqueo_llegada(mover):
        out = services.confirmar_ya_voy_paciente(
            paciente_id=p.pk, llegada_id=ll.pk, llamado_en=ll.llamado_en, ahora=FIJO
        )
    assert out is not None and out.estado_flujo == F.EN_ATENCION


# ------------------------------------------------------------------ 4. GET /recepcion/hoy/

def test_hoy_expone_hora_del_servidor_y_ventana_del_turno_apto(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, minutos=90)  # fuera de ventana todavía (abre 12:30)
    r = c.get(HOY)
    assert r.status_code == 200
    d = r.json()
    ahora = datetime.fromisoformat(d['servidor_ahora'])
    assert ahora.tzinfo is not None and ahora == FIJO
    item = next(i for i in d['turnos_estoy_en_sala'] if i['turno_id'] == t.pk)
    assert item['en_ventana'] is False and item['puedo_estoy_en_sala'] is False
    assert datetime.fromisoformat(item['ventana_desde']) == FIJO + timedelta(minutes=30)
    assert datetime.fromisoformat(item['ventana_hasta']) == FIJO + timedelta(minutes=90)
    assert 'servidor_ahora' not in item  # la referencia va solo en el objeto raíz
    # Booleans y mensajes previos intactos.
    for clave in ('turno_hoy_id', 'puedo_estoy_en_sala', 'estoy_en_sala', 'lab'):
        assert clave in d


def test_hoy_pago_visible_al_titular_y_omitido_si_llegada_ajena_bloquea(base):
    c, u, p, m, rec, puesto = base
    libre = _turno(p, m, rec, minutos=30)
    bloqueado = _turno(p, m, rec, minutos=40)
    for t in (libre, bloqueado):
        PagoReservaTurno.objects.create(paciente=p, turno=t, tipo='CONSULTA', estado='PAGADO')
    ajeno = Paciente.objects.create(nombre='Ajeno', apellido='M08BR', dni='M08BR-AJ')
    LlegadaRecepcion.objects.create(
        paciente=ajeno, turno=bloqueado, puesto=puesto, tipo_actividad='CONSULTA',
        estado_flujo=F.EN_ESPERA_RECEPCION, fecha=FIJO.date(), checkin_en=FIJO,
    )
    d = c.get(HOY).json()
    items = {i['turno_id']: i for i in d['turnos_estoy_en_sala']}
    assert items[libre.pk]['pagado_online'] is True and items[libre.pk]['mensaje_pago']
    assert set(items[bloqueado.pk]) == {
        'turno_id', 'tipo_actividad', 'en_ventana', 'puedo_estoy_en_sala',
        'anunciado', 'en_curso', 'codigo_llamado',
    }
    assert 'Ajeno' not in json.dumps(d)
    # Tras anunciarse, el titular recibe la indicación de espera sin fila.
    r = c.post(SALA, {'turno_id': libre.pk}, format='json')
    assert r.status_code == 200 and r.data['pagado_online'] is True
    est = c.get(HOY).json()['estoy_en_sala']
    assert est['pagado_online'] is True and est['mensaje_pago']


# ------------------------------------------------------------------ carreras (PostgreSQL)

def _en_hilos(*fns):
    errores, barrera = [], threading.Barrier(len(fns))

    def correr(fn):
        try:
            barrera.wait(timeout=10)
            fn()
        except Exception as exc:  # noqa: BLE001 - se reporta abajo
            errores.append(exc)
        finally:
            connection.close()

    hilos = [threading.Thread(target=correr, args=(fn,)) for fn in fns]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    return errores


pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='Requiere bloqueos reales (PostgreSQL).')


@pytest.fixture
def mediodia_fijo():
    with patch('django.utils.timezone.now', return_value=FIJO):
        yield FIJO


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_edicion_personal_turno_paciente_y_estoy_en_sala_sin_deadlock(mediodia_fijo):
    c, u, p = _login_paciente()
    m, rec, _ = _crear_base()
    t = _turno(p, m, rec)
    tomado = threading.Event()
    codigos = []

    def personal():  # mismo orden que la edición/reprogramación: turno → paciente
        with transaction.atomic():
            Turno.objects.select_for_update().filter(pk=t.pk).first()
            tomado.set()
            time.sleep(0.3)
            Paciente.objects.select_for_update().filter(pk=p.pk).first()

    def app():
        tomado.wait(timeout=10)
        codigos.append(c.post(SALA, {'turno_id': t.pk}, format='json').status_code)

    errores = _en_hilos(personal, app)
    assert not errores, errores
    assert codigos == [200]
    assert LlegadaRecepcion.objects.filter(turno=t).count() == 1


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_ventanilla_y_app_endpoint_una_llegada(mediodia_fijo):
    c, u, p = _login_paciente()
    m, rec, _ = _crear_base()
    sec = get_user_model().objects.create_user(username='m08br-race-sec', password='x', rol='secretaria')
    t = _turno(p, m, rec)
    codigos = []

    def ventanilla():
        services.checkin_turno(turno=Turno.objects.get(pk=t.pk), user=sec)

    def app():
        codigos.append(c.post(SALA, {'turno_id': t.pk}, format='json').status_code)

    errores = _en_hilos(ventanilla, app)
    assert not errores, errores
    assert codigos and codigos[0] in (200, 400)
    vigentes = LlegadaRecepcion.objects.filter(turno=t).exclude(estado_flujo__in=['CANCELADO', 'NO_ASISTIO'])
    assert vigentes.count() == 1 and vigentes.get().codigo_llamado
