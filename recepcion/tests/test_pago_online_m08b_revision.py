"""TURNOS-M08b (segunda revisión): lugar del paciente por sede del turno (app y ventanilla),
puesto sugerido de pendientes, acceso por puesto actual del pase y diferencia entre
``laboratorio`` (exclusivo) y ``secretaria_lab`` (rol compartido previo).

Datos ficticios. Sin red. En SQLite los cambios concurrentes se simulan justo antes de
obtener el bloqueo; las carreras reales las valida Codex en PostgreSQL.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from django.db.models.query import QuerySet
from rest_framework.exceptions import ValidationError

from auditoria.models import AuditEvent
from recepcion import services
from recepcion.models import CoberturaRecepcion, LlegadaRecepcion, PuestoRecepcion, ReglaRuteoRecepcion
from recepcion.tests.test_pago_online_m08b import (
    CHECKIN,
    FIJO,
    F,
    _cli,
    _crear_entorno,
    _llegada,
    _pagar,
    _tablero,
    _turno,
    _user,
)


@pytest.fixture
def ent(db):
    with patch('django.utils.timezone.now', return_value=FIJO):
        e = _crear_entorno()
        e['p_cehta'] = PuestoRecepcion.objects.create(
            codigo='m08br-cehta', nombre='CEHTA', modo='TODO', activo=True, orden=3, ubicacion='CEHTA'
        )
        yield e


def _app_checkin(t):
    """Mismo llamado que «Estoy en sala» desde la app (sin usuario de recepción)."""
    return services.checkin_turno(turno=t, motivo='CON_TURNO', paciente_esperado_id=t.paciente_id)


def _ids_llegadas(user):
    return {i['id'] for i in _tablero(user)['llegadas']}


def _ids_pendientes(user):
    return {i['turno_id'] for i in _tablero(user)['turnos_pendientes_checkin']}


def _pases(llegada):
    return [
        e for e in AuditEvent.objects.filter(entity_type='recepcion.LlegadaRecepcion')
        if str(e.entity_id) == str(llegada.pk) and (e.metadata or {}).get('evento') == 'pase_cola_medico'
    ]


# ------------------------------------------------------------------ app: puesto por sede

def test_app_otra_sede_como_primer_fallback_no_se_usa(ent):
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True, orden=0)
    PuestoRecepcion.objects.filter(pk=ent['comun'].pk).update(es_fallback=False)
    t = _turno(ent)  # recurso CEHTA
    ll = _app_checkin(t)
    assert ll.puesto_id in (ent['comun'].pk, ent['p_cehta'].pk)
    assert ll.puesto_id != ent['icpl'].pk


def test_app_puesto_comun_cuando_no_hay_de_la_sede(ent):
    PuestoRecepcion.objects.filter(pk=ent['p_cehta'].pk).update(activo=False)
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True, orden=0)
    PuestoRecepcion.objects.filter(pk=ent['comun'].pk).update(es_fallback=False)
    ll = _app_checkin(_turno(ent))
    assert ll.puesto_id == ent['comun'].pk


def test_llegada_app_visible_solo_para_personal_autorizado(ent):
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True, orden=0)
    ll = _app_checkin(_turno(ent))
    assert ll.pk in _ids_llegadas(_user('m08br-cehta', sedes=['CEHTA']))
    assert ll.pk in _ids_llegadas(_user('m08br-global'))  # sin filtro de sede
    assert ll.pk in _ids_llegadas(_user('m08br-ambas', sedes=['CEHTA', 'ICPL']))
    assert ll.pk not in _ids_llegadas(_user('m08br-icpl', sedes=['ICPL']))
    assert ll.pk not in _ids_llegadas(_user('m08br-lab', rol='laboratorio'))


def test_app_sin_puesto_valido_falla_seguro_y_turno_sigue_pendiente_en_su_sede(ent):
    PuestoRecepcion.objects.filter(pk__in=[ent['comun'].pk, ent['p_cehta'].pk]).update(activo=False)
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True)
    t = _turno(ent)
    with pytest.raises(ValidationError):
        _app_checkin(t)
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()
    sec = _user('m08br-cehta2', sedes=['CEHTA'])
    item = next(i for i in _tablero(sec)['turnos_pendientes_checkin'] if i['turno_id'] == t.pk)
    assert item['puesto_sugerido_id'] is None  # nunca un puesto de otra sede
    assert t.pk not in _ids_pendientes(_user('m08br-icpl2', sedes=['ICPL']))


# ------------------------------------------------------------------ ventanilla: varias sedes

def test_personal_con_varias_sedes_no_envia_puesto_de_otra_sede_del_turno(ent):
    sec = _user('m08br-multi', sedes=['CEHTA', 'ICPL'])
    t = _turno(ent)  # CEHTA
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk, 'puesto_id': ent['icpl'].pk}, format='json')
    assert r.status_code == 400
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk, 'puesto_id': ent['p_cehta'].pk}, format='json')
    assert r.status_code == 201, r.data
    assert LlegadaRecepcion.objects.get(turno=t).puesto_id == ent['p_cehta'].pk


def test_personal_global_puesto_automatico_de_la_sede_del_turno(ent):
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True, orden=0)
    PuestoRecepcion.objects.filter(pk=ent['comun'].pk).update(es_fallback=False)
    sec = _user('m08br-global2')
    t = _turno(ent)
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 201, r.data
    assert LlegadaRecepcion.objects.get(turno=t).puesto_id != ent['icpl'].pk


# ------------------------------------------------------------------ pendientes: puesto sugerido

def test_pendiente_regla_hacia_otra_sede_se_ignora_si_hay_puestos_correctos(ent):
    sec = _user('m08br-global3')  # acceso global: sin filtro por sedes del usuario
    ReglaRuteoRecepcion.objects.create(puesto=ent['icpl'], tipo_actividad='CONSULTA', prioridad=1, activo=True)
    propio = _turno(ent)  # CEHTA
    de_icpl = _turno(ent, recurso=ent['rec_icpl'], minutos=40)
    d = _tablero(sec)
    por_turno = {i['turno_id']: i for i in d['turnos_pendientes_checkin']}
    assert por_turno[propio.pk]['puesto_sugerido_id'] in (ent['comun'].pk, ent['p_cehta'].pk)
    assert por_turno[de_icpl.pk]['puesto_sugerido_id'] == ent['icpl'].pk  # la regla vale en su sede


def test_pendientes_coste_estable_con_varias_sedes(ent):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    sec = _user('m08br-global4')

    def medir():
        with CaptureQueriesContext(connection) as ctx:
            _tablero(sec)
        return len(ctx.captured_queries)

    _turno(ent)
    _turno(ent, recurso=ent['rec_icpl'], minutos=35)
    uno = medir()
    for k in range(3):
        _turno(ent, minutos=40 + k)
        _turno(ent, recurso=ent['rec_icpl'], minutos=50 + k)
    assert medir() == uno


# ------------------------------------------------------------------ pase: puesto/tipo actual

def _cambiar_antes_de_bloquear_llegada(cambio):
    original = QuerySet.select_for_update
    hecho = {'v': False}

    def espia(self, *a, **k):
        if self.model is LlegadaRecepcion and not hecho['v']:
            hecho['v'] = True
            cambio()
        return original(self, *a, **k)

    return patch.object(QuerySet, 'select_for_update', espia)


def test_pase_rechazado_si_la_llegada_se_traslado_a_otra_sede_durante_la_espera(ent, django_capture_on_commit_callbacks):
    sec = _user('m08br-pase', sedes=['CEHTA'])
    t = _turno(ent)
    ll = _llegada(t, ent['comun'], estado=F.LLAMADO)
    url = f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/'
    mover = lambda: LlegadaRecepcion.objects.filter(pk=ll.pk).update(puesto=ent['icpl'])  # noqa: E731
    with _cambiar_antes_de_bloquear_llegada(mover), django_capture_on_commit_callbacks(execute=True):
        r = _cli(sec).post(url)
    assert r.status_code == 403
    assert 'paciente' not in str(r.data).lower()
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO and not _pases(ll)


def test_pase_revalida_tipo_actual_tras_la_espera(ent, django_capture_on_commit_callbacks):
    sec = _user('m08br-pase2')
    CoberturaRecepcion.objects.create(usuario=sec, fecha=FIJO.date(), puesto=ent['comun'], tipos=['CONSULTA'])
    t = _turno(ent)
    ll = _llegada(t, ent['comun'], estado=F.LLAMADO)
    url = f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/'
    cambiar = lambda: LlegadaRecepcion.objects.filter(pk=ll.pk).update(tipo_actividad='ESTUDIO')  # noqa: E731
    with _cambiar_antes_de_bloquear_llegada(cambiar), django_capture_on_commit_callbacks(execute=True):
        r = _cli(sec).post(url)
    assert r.status_code == 403
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO and not _pases(ll)


def test_pase_en_la_sede_correcta_sigue_funcionando(ent, django_capture_on_commit_callbacks):
    sec = _user('m08br-pase3', sedes=['CEHTA'])
    t = _turno(ent)
    ll = _llegada(t, ent['p_cehta'])
    with django_capture_on_commit_callbacks(execute=True):
        r = _cli(sec).post(f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/')
    assert r.status_code == 200, r.data
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA and len(_pases(ll)) == 1


# ------------------------------------------------------------------ laboratorio vs secretaria_lab

def test_secretaria_lab_conserva_tablero_sin_pago_ni_pase_de_consulta(ent):
    """``secretaria_lab`` es un rol compartido previo (secretaría EMR + laboratorio): sigue
    viendo el tablero como antes, pero sin distintivo de pago ni check-in/pase de consultas."""
    u = _user('m08br-seclab', rol='secretaria_lab')
    t = _turno(ent)
    _pagar(t)
    ll = _llegada(t, ent['comun'])
    d = _tablero(u)
    assert ll.pk in {i['id'] for i in d['llegadas']}  # acceso preexistente conservado
    for item in list(d['llegadas']) + list(d['turnos_pendientes_checkin']):
        assert 'pagado_online' not in item and 'distintivo_pago' not in item
    r = _cli(u).post(f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/')
    assert r.status_code in (403, 404)
    otro = _turno(ent, minutos=45)
    _pagar(otro)
    r = _cli(u).post(CHECKIN, {'turno_id': otro.pk, 'pasar_a_medico': True}, format='json')
    assert r.status_code == 403
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA_RECEPCION
    assert not LlegadaRecepcion.objects.filter(turno=otro).exists()


def test_laboratorio_exclusivo_no_ve_ni_opera_consultas(ent):
    u = _user('m08br-labx', rol='laboratorio')
    t = _turno(ent)
    _pagar(t)
    ll = _llegada(t, ent['comun'])
    d = _tablero(u)
    assert ll.pk not in {i['id'] for i in d['llegadas']}
    assert t.pk not in {i['turno_id'] for i in d['turnos_pendientes_checkin']}
    r = _cli(u).post(f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/')
    assert r.status_code in (403, 404)
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA_RECEPCION
