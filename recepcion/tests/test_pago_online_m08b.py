"""TURNOS-M08b: tablero de recepción, distintivo privado de pago online, check-in y pase.

Datos ficticios. Sin red ni envíos reales. Las carreras con dos conexiones solo corren en
PostgreSQL (``select_for_update`` real); en SQLite se prueba la secuencia equivalente.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from medicos.models import Especialidad, Medico
from movil.models import PagoReservaTurno
from movil.politicas_turno import ids_turnos_consulta_pagada_app, turno_es_consulta_pagada_app
from pacientes.models import Paciente
from recepcion import services
from recepcion.models import CoberturaRecepcion, LlegadaRecepcion, PuestoRecepcion, ReglaRuteoRecepcion
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

F = LlegadaRecepcion.EstadoFlujo
TABLERO = '/api/recepcion/llegadas/tablero/'
CHECKIN = '/api/recepcion/llegadas/checkin-turno/'
FIJO = datetime(2027, 3, 15, 12, 0, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))


@pytest.fixture
def mediodia():
    with patch('django.utils.timezone.now', return_value=FIJO):
        yield FIJO


@pytest.fixture
def ent(db, mediodia):
    return _crear_entorno()


def _crear_entorno():
    ReglaRuteoRecepcion.objects.all().delete()
    LlegadaRecepcion.objects.all().delete()
    CoberturaRecepcion.objects.all().delete()
    PuestoRecepcion.objects.all().delete()
    comun = PuestoRecepcion.objects.create(
        codigo='m08b-comun', nombre='Común', modo='TODO', activo=True, es_fallback=True, orden=1
    )
    icpl = PuestoRecepcion.objects.create(
        codigo='m08b-icpl', nombre='ICPL', modo='TODO', activo=True, orden=2, ubicacion='ICPL'
    )
    _n['i'] += 1
    du = get_user_model().objects.create_user(username=f'm08b-doc-{_n["i"]}', password='x', rol='medico')
    medico = Medico.objects.create(
        user=du, nombre='Doc', apellido='Mochob', matricula=f'M08B-M{_n["i"]}',
        especialidad=Especialidad.objects.create(nombre=f'Clínica M08b {_n["i"]}'),
    )
    rec_cehta = Recurso.objects.create(nombre='Cons CEHTA', tipo_recurso='CONSULTORIO', activo=True, ubicacion='CEHTA')
    rec_icpl = Recurso.objects.create(nombre='Cons ICPL', tipo_recurso='CONSULTORIO', activo=True, ubicacion='ICPL')
    return {'comun': comun, 'icpl': icpl, 'medico': medico, 'du': du, 'cehta': rec_cehta, 'rec_icpl': rec_icpl}


_n = {'i': 0}


def _pac():
    _n['i'] += 1
    return Paciente.objects.create(nombre='Ficticio', apellido=f'M08B{_n["i"]}', dni=f'M08B-{_n["i"]}')


def _turno(ent, *, pac=None, recurso=None, modalidad='PARTICULAR', estado='CONFIRMADO', minutos=30):
    inicio = FIJO + timedelta(minutes=minutos)
    return Turno.objects.create(
        paciente=pac or _pac(), medico=ent['medico'], recurso=recurso or ent['cehta'],
        fecha_hora_inicio=inicio, fecha_hora_fin=inicio + timedelta(minutes=20),
        estado=estado, modalidad_cobertura=modalidad,
    )


def _pagar(t, *, paciente=None, estado='PAGADO', tipo='CONSULTA'):
    return PagoReservaTurno.objects.create(
        paciente=paciente or t.paciente, turno=t, tipo=tipo, estado=estado
    )


def _user(username, rol='secretaria', sedes=None, **extra):
    return get_user_model().objects.create_user(
        username=username, password='x', rol=rol, sedes=sedes or [], **extra
    )


def _cli(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def _tablero(user):
    r = _cli(user).get(TABLERO)
    assert r.status_code == 200, r.data
    return r.data


def _llegada(t, puesto, estado=F.EN_ESPERA_RECEPCION, tipo='CONSULTA'):
    return LlegadaRecepcion.objects.create(
        paciente=t.paciente, turno=t, puesto=puesto, tipo_actividad=tipo, estado_flujo=estado,
        fecha=FIJO.date(), checkin_en=FIJO,
    )


def _pases(llegada):
    return [
        e for e in AuditEvent.objects.filter(entity_type='recepcion.LlegadaRecepcion')
        if str(e.entity_id) == str(llegada.pk) and (e.metadata or {}).get('evento') == 'pase_cola_medico'
    ]


# ------------------------------------------------------------------ distintivo privado

def test_tablero_distintivo_solo_pago_real_de_consulta_particular(ent):
    sec = _user('m08b-sec')
    pagado = _turno(ent)
    _pagar(pagado)
    sin_pago = _turno(ent, minutos=40)
    pendiente_pago = _turno(ent, minutos=50)
    _pagar(pendiente_pago, estado='PENDIENTE')
    obra = _turno(ent, modalidad='OBRA_SOCIAL', minutos=60)
    _pagar(obra)
    ajeno = _turno(ent, minutos=70)
    _pagar(ajeno, paciente=_pac())  # pago de otra persona
    garantia = _turno(ent, minutos=80)
    _pagar(garantia, tipo='GARANTIA_OS')
    d = _tablero(sec)
    por_turno = {i['turno_id']: i for i in d['turnos_pendientes_checkin']}
    assert por_turno[pagado.pk]['pagado_online'] is True
    assert por_turno[pagado.pk]['distintivo_pago'] == services.DISTINTIVO_PAGADO_ONLINE
    for t in (sin_pago, pendiente_pago, obra, ajeno, garantia):
        assert por_turno[t.pk]['pagado_online'] is False
        assert por_turno[t.pk]['distintivo_pago'] is None
    # Sin importe, CBU ni comprobante en el tablero.
    texto = str(d).lower()
    for prohibido in ('importe', 'monto', 'cbu', 'alias', 'comprobante'):
        assert prohibido not in texto


def test_distintivo_en_llegada_vigente_y_no_en_turno_cerrado(ent):
    sec = _user('m08b-sec2')
    t = _turno(ent)
    _pagar(t)
    ll = _llegada(t, ent['comun'])
    cerrado = _turno(ent, minutos=45, estado='REALIZADO')
    _pagar(cerrado)
    ll_cerrado = _llegada(cerrado, ent['comun'], estado=F.ATENDIDO)
    d = _tablero(sec)
    por_id = {i['id']: i for i in d['llegadas']}
    assert por_id[ll.pk]['pagado_online'] is True
    assert por_id[ll_cerrado.pk]['pagado_online'] is False


@pytest.mark.parametrize('rol', ['secretaria_lab', 'laboratorio', 'medico'])
def test_sin_distintivo_para_laboratorio_ni_medico(ent, rol):
    t = _turno(ent)
    _pagar(t)
    _llegada(t, ent['comun'])
    u = ent['du'] if rol == 'medico' else _user(f'm08b-{rol}', rol=rol)
    r = _cli(u).get(TABLERO)
    if r.status_code != 200:
        assert r.status_code in (401, 403)
        return
    for item in list(r.data['llegadas']) + list(r.data['turnos_pendientes_checkin']):
        assert 'pagado_online' not in item and 'distintivo_pago' not in item


def test_serializer_general_y_pantalla_publica_sin_distintivo(ent):
    sec = _user('m08b-sec3')
    t = _turno(ent)
    _pagar(t)
    _llegada(t, ent['comun'], estado=F.LLAMADO)
    r = _cli(sec).get('/api/recepcion/llegadas/')
    assert r.status_code == 200
    items = r.data['results'] if isinstance(r.data, dict) and 'results' in r.data else r.data
    assert items and all('pagado_online' not in i for i in items)
    pub = APIClient().get('/api/recepcion/pantalla/llamados/')
    if pub.status_code == 200:
        assert 'pagado' not in str(pub.data).lower()


def test_pago_del_turno_anterior_tras_reprogramacion(ent):
    sec = _user('m08b-sec4')
    pac = _pac()
    original = _turno(ent, pac=pac, minutos=-60 * 24 * 3, estado='CANCELADO')
    medio = _turno(ent, pac=pac, minutos=-60 * 24 * 2, estado='CANCELADO')
    nuevo = _turno(ent, pac=pac)
    _pagar(original)
    HistorialReprogramacionTurno.objects.create(turno_anterior=original, turno_nuevo=medio, motivo='Ficticio')
    HistorialReprogramacionTurno.objects.create(turno_anterior=medio, turno_nuevo=nuevo, motivo='Ficticio')
    assert turno_es_consulta_pagada_app(nuevo) is True
    assert ids_turnos_consulta_pagada_app([nuevo]) == {nuevo.pk}
    d = _tablero(sec)
    item = next(i for i in d['turnos_pendientes_checkin'] if i['turno_id'] == nuevo.pk)
    assert item['pagado_online'] is True


def test_lote_equivale_al_helper_canonico(ent):
    pac = _pac()
    casos = []
    for i, (modalidad, pagar) in enumerate([('PARTICULAR', True), ('PARTICULAR', False), ('OBRA_SOCIAL', True)]):
        t = _turno(ent, pac=pac, modalidad=modalidad, minutos=30 + i)
        if pagar:
            _pagar(t)
        casos.append(t)
    ciclo_a = _turno(ent, pac=pac, minutos=90)
    ciclo_b = _turno(ent, pac=pac, minutos=91)
    HistorialReprogramacionTurno.objects.create(turno_anterior=ciclo_a, turno_nuevo=ciclo_b, motivo='F')
    HistorialReprogramacionTurno.objects.create(turno_anterior=ciclo_b, turno_nuevo=ciclo_a, motivo='F')
    casos += [ciclo_a, ciclo_b]
    esperado = {t.pk for t in casos if turno_es_consulta_pagada_app(t)}
    assert ids_turnos_consulta_pagada_app(casos) == esperado


def test_tablero_coste_estable_con_varios_pagados(ent):
    sec = _user('m08b-sec5')
    creados = {'n': 0}

    def agregar(k):
        for _ in range(k):
            i = creados['n']
            creados['n'] += 1
            pac = _pac()
            viejo = _turno(ent, pac=pac, minutos=-60 * 24 - i, estado='CANCELADO')
            t = _turno(ent, pac=pac, minutos=30 + i)
            _pagar(viejo)
            HistorialReprogramacionTurno.objects.create(turno_anterior=viejo, turno_nuevo=t, motivo='F')
            if i % 2:
                _llegada(t, ent['comun'])

    def medir():
        c = _cli(sec)
        with CaptureQueriesContext(connection) as ctx:
            r = c.get(TABLERO)
        assert r.status_code == 200
        items = list(r.data['llegadas']) + list(r.data['turnos_pendientes_checkin'])
        assert sum(1 for i in items if i.get('pagado_online')) == creados['n']
        return len(ctx.captured_queries)

    agregar(2)
    con_dos = medir()
    agregar(3)
    assert medir() == con_dos


# ------------------------------------------------------------------ pendientes vs llegadas

def test_turno_con_llegada_oculta_o_trasladada_no_reaparece_pendiente(ent):
    sec = _user('m08b-sec6', sedes=['CEHTA'])
    sin_sede = Recurso.objects.create(nombre='Cons común', tipo_recurso='CONSULTORIO', activo=True)
    t = _turno(ent, recurso=sin_sede)
    ll = _llegada(t, ent['icpl'])  # trasladada a un puesto de otra sede: invisible para sec
    d = _tablero(sec)
    assert ll.pk not in {i['id'] for i in d['llegadas']}
    assert t.pk not in {i['turno_id'] for i in d['turnos_pendientes_checkin']}
    # Llegada cancelada del día: tampoco reaparece como pendiente (mismo criterio previo).
    LlegadaRecepcion.objects.filter(pk=ll.pk).update(estado_flujo=F.CANCELADO, puesto=ent['comun'])
    assert t.pk not in {i['turno_id'] for i in _tablero(sec)['turnos_pendientes_checkin']}


def test_pendientes_respetan_sede_del_turno_y_del_puesto_sugerido(ent):
    sec = _user('m08b-sec7', sedes=['CEHTA'])
    otra_sede = _turno(ent, recurso=ent['rec_icpl'])
    propia = _turno(ent, minutos=40)
    d = _tablero(sec)
    ids = {i['turno_id'] for i in d['turnos_pendientes_checkin']}
    assert propia.pk in ids and otra_sede.pk not in ids
    # Una regla o el balanceo hacia un puesto de otra sede nunca se sugiere: el puesto
    # sugerido sale de los comunes o de las sedes del usuario.
    _llegada(_turno(ent, minutos=50), ent['comun'])  # cola en el común: el balanceo iría a ICPL
    ReglaRuteoRecepcion.objects.create(puesto=ent['icpl'], tipo_actividad='CONSULTA', prioridad=1, activo=True)
    d = _tablero(sec)
    item = next(i for i in d['turnos_pendientes_checkin'] if i['turno_id'] == propia.pk)
    assert item['puesto_sugerido_id'] == ent['comun'].pk


def test_pendientes_respetan_cobertura_del_dia(ent):
    sec = _user('m08b-sec8')
    CoberturaRecepcion.objects.create(usuario=sec, fecha=FIJO.date(), puesto=ent['comun'], tipos=['ESTUDIO'])
    t = _turno(ent)
    assert t.pk not in {i['turno_id'] for i in _tablero(sec)['turnos_pendientes_checkin']}
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 403
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


# ------------------------------------------------------------------ check-in: acceso

def test_checkin_turno_de_otra_sede_rechazado(ent):
    sec = _user('m08b-sec9', sedes=['CEHTA'])
    t = _turno(ent, recurso=ent['rec_icpl'])
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 403
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


def test_checkin_puesto_de_otra_sede_rechazado_aunque_exista_llegada(ent):
    sec = _user('m08b-sec10', sedes=['CEHTA'])
    t = _turno(ent)
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk, 'puesto_id': ent['icpl'].pk}, format='json')
    assert r.status_code == 400
    ll = _llegada(t, ent['comun'])
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk, 'puesto_id': ent['icpl'].pk}, format='json')
    assert r.status_code == 400
    ll.refresh_from_db()
    assert ll.puesto_id == ent['comun'].pk


def test_checkin_puesto_automatico_nunca_de_otra_sede(ent):
    sec = _user('m08b-sec11', sedes=['CEHTA'])
    PuestoRecepcion.objects.filter(pk=ent['icpl'].pk).update(es_fallback=True, orden=0)
    PuestoRecepcion.objects.filter(pk=ent['comun'].pk).update(es_fallback=False)
    t = _turno(ent)
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 201, r.data
    assert LlegadaRecepcion.objects.get(turno=t).puesto_id == ent['comun'].pk


def test_checkin_no_devuelve_llegada_existente_invisible(ent):
    sec = _user('m08b-sec12', sedes=['CEHTA'])
    sin_sede = Recurso.objects.create(nombre='Cons común 2', tipo_recurso='CONSULTORIO', activo=True)
    t = _turno(ent, recurso=sin_sede)
    ll = _llegada(t, ent['icpl'])
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 403
    assert 'paciente' not in str(r.data).lower()
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA_RECEPCION


@pytest.mark.parametrize('rol', ['secretaria_lab', 'laboratorio', 'medico'])
def test_checkin_consulta_rechazado_para_laboratorio_y_medico(ent, rol):
    u = ent['du'] if rol == 'medico' else _user(f'm08b-ck-{rol}', rol=rol)
    t = _turno(ent)
    r = _cli(u).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 403
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


@pytest.mark.parametrize('estado', ['CANCELADO', 'REALIZADO'])
def test_checkin_no_reabre_turno_cancelado_o_cerrado(ent, estado):
    sec = _user(f'm08b-sec-{estado}')
    t = _turno(ent, estado=estado)
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk}, format='json')
    assert r.status_code == 400
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


# ------------------------------------------------------------------ pase a cola médico

def test_pase_un_clic_solo_pagado_y_una_auditoria(ent, django_capture_on_commit_callbacks):
    sec = _user('m08b-sec13')
    t = _turno(ent)
    _pagar(t)
    c = _cli(sec)
    # La auditoría se escribe al confirmar la transacción: se ejecutan esos callbacks.
    with django_capture_on_commit_callbacks(execute=True):
        r = c.post(CHECKIN, {'turno_id': t.pk, 'pasar_a_medico': True}, format='json')
    assert r.status_code == 201, r.data
    ll = LlegadaRecepcion.objects.get(turno=t)
    assert ll.estado_flujo == F.EN_ESPERA
    with django_capture_on_commit_callbacks(execute=True):
        r2 = c.post(CHECKIN, {'turno_id': t.pk, 'pasar_a_medico': True}, format='json')
    assert r2.status_code == 201
    assert LlegadaRecepcion.objects.filter(turno=t).count() == 1
    assert len(_pases(ll)) == 1
    audit = _pases(ll)[0]
    texto = str({k: v for k, v in vars(audit).items() if not k.startswith('_')}).lower()
    assert 'dni' not in texto and 'cbu' not in texto and 'importe' not in texto


def test_pase_un_clic_rechazado_si_no_pagado_sin_efectos(ent):
    sec = _user('m08b-sec14')
    t = _turno(ent)
    r = _cli(sec).post(CHECKIN, {'turno_id': t.pk, 'pasar_a_medico': True}, format='json')
    assert r.status_code == 400
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


def test_derivar_doble_clic_una_transicion(ent, django_capture_on_commit_callbacks):
    sec = _user('m08b-sec15')
    t = _turno(ent)
    ll = _llegada(t, ent['comun'])
    c = _cli(sec)
    url = f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/'
    with django_capture_on_commit_callbacks(execute=True):
        assert c.post(url).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        assert c.post(url).status_code == 400
    assert len(_pases(ll)) == 1


@pytest.mark.parametrize('estado', ['CANCELADO', 'REALIZADO'])
def test_derivar_no_reabre_turno_cerrado(ent, estado):
    sec = _user(f'm08b-sec16-{estado}')
    t = _turno(ent)
    ll = _llegada(t, ent['comun'])
    Turno.objects.filter(pk=t.pk).update(estado=estado)
    r = _cli(sec).post(f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/')
    assert r.status_code == 400
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA_RECEPCION
    assert not _pases(ll)


def test_derivar_revalida_cobertura_bajo_bloqueo(ent):
    sec = _user('m08b-sec17')
    t = _turno(ent)
    ll = _llegada(t, ent['comun'], estado=F.LLAMADO)  # visible aunque cambie la cobertura
    CoberturaRecepcion.objects.create(usuario=sec, fecha=FIJO.date(), puesto=ent['comun'], tipos=['ESTUDIO'])
    r = _cli(sec).post(f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/')
    assert r.status_code == 403
    ll.refresh_from_db()
    assert ll.estado_flujo == F.LLAMADO


# ------------------------------------------------------------------ estudio multisesión

def test_estudio_multisesion_usa_la_sesion_real_sin_n_mas_1(ent):
    from estudios.models import EstudioComplementario, SesionActividad

    sec = _user('m08b-sec18')
    creados = {'n': 0}

    def agregar(k):
        for _ in range(k):
            creados['n'] += 1
            pac = _pac()
            primero = _turno(ent, pac=pac, minutos=-60 * 24)
            ec = EstudioComplementario.objects.create(
                paciente=pac, tipo_actividad='ESTUDIO', permite_multi_sesion=True, turno=primero
            )
            t = _turno(ent, pac=pac, minutos=30 + creados['n'])
            SesionActividad.objects.create(estudio=ec, numero_sesion=2, turno=t)

    def medir():
        with CaptureQueriesContext(connection) as ctx:
            d = _tablero(sec)
        tipos = [i['tipo_actividad'] for i in d['turnos_pendientes_checkin']]
        assert tipos.count('ESTUDIO') == creados['n']  # sesión 2: estudio, no consulta
        return len(ctx.captured_queries)

    agregar(1)
    con_uno = medir()
    agregar(2)
    assert medir() == con_uno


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


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_ventanilla_y_app_una_llegada(mediodia):
    ent_ = _crear_entorno()
    sec = _user('m08b-race-sec')
    t = _turno(ent_)

    def ventanilla():
        services.checkin_turno(turno=Turno.objects.get(pk=t.pk), user=sec)

    def app():
        services.checkin_turno(turno=Turno.objects.get(pk=t.pk), motivo='CON_TURNO', paciente_esperado_id=t.paciente_id)

    errores = _en_hilos(ventanilla, app)
    assert not errores, errores
    vigentes = LlegadaRecepcion.objects.filter(turno=t).exclude(estado_flujo__in=['CANCELADO', 'NO_ASISTIO'])
    assert vigentes.count() == 1
    assert vigentes.get().codigo_llamado  # un solo código asignado


@pg
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_carrera_doble_pase_una_transicion_y_auditoria(mediodia):
    ent_ = _crear_entorno()
    sec = _user('m08b-race-sec2')
    t = _turno(ent_)
    _pagar(t)
    ll = _llegada(t, ent_['comun'])
    url = f'/api/recepcion/llegadas/{ll.pk}/derivar-espera/'
    codigos = []

    def clic():
        codigos.append(_cli(sec).post(url).status_code)

    _en_hilos(clic, clic)
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA
    assert sorted(codigos) == [200, 400]
    assert len(_pases(ll)) == 1
