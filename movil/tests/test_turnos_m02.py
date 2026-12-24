"""TURNOS-M02: estado de presentación del turno para el paciente en la app."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from medicos.models import Especialidad, Medico
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from recepcion.models import LlegadaRecepcion, PuestoRecepcion
from recepcion.services import derivar_a_espera_clinica, volver_a_recepcion
from turnos.models import Atencion, Recurso, Turno

pytestmark = pytest.mark.django_db

F = LlegadaRecepcion.EstadoFlujo


def _login(username, rol='paciente'):
    cache.clear()
    U = get_user_model()
    u = U.objects.create_user(username=username, password='test-password', rol=rol)
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c, u


@pytest.fixture
def base():
    c, u = _login('M02-PAC')
    p = Paciente.objects.create(user=u, nombre='Pac', apellido='M02', dni='M02-P', obra_social=os_ref('PARTICULAR'))
    du = get_user_model().objects.create_user(username='M02-DOC', password='test-password', rol='medico')
    m = Medico.objects.create(user=du, nombre='Doc', apellido='M02', matricula='M02-M',
                              especialidad=Especialidad.objects.create(nombre='Clínica M02'))
    rec = Recurso.objects.create(nombre='Cons M02', tipo_recurso='CONSULTORIO', activo=True)
    puesto = PuestoRecepcion.objects.create(codigo='m02-puesto', nombre='Puesto M02', modo='TODO')
    return c, u, p, m, rec, puesto


def _turno(p, m, rec, *, horas=1, estado=Turno.Estado.CONFIRMADO, recurso=None):
    inicio = timezone.now() + timedelta(hours=horas)
    return Turno.objects.create(
        paciente=p, medico=m, recurso=recurso or rec, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado=estado,
    )


def _llegada(p, t, puesto, estado, *, tipo='CONSULTA', zona=''):
    return LlegadaRecepcion.objects.create(
        paciente=p, turno=t, puesto=puesto, tipo_actividad=tipo, estado_flujo=estado,
        fecha=timezone.localdate(), checkin_en=timezone.now(), zona_llamado=zona,
    )


def _atencion(t, estado):
    return Atencion.objects.create(
        turno=t, paciente=t.paciente, medico_principal=t.medico,
        tipo_atencion='CONSULTORIO', estado_clinico=estado,
    )


def _pres(c, t):
    r = c.get(f'/api/movil/turnos/{t.pk}/')
    assert r.status_code == 200, r.data
    return r.data


def test_base_sin_llegada_conserva_estado(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, estado=Turno.Estado.RESERVADO)
    d = _pres(c, t)
    assert d['estado'] == 'RESERVADO' and d['estado_presentacion'] == 'RESERVADO'


@pytest.mark.parametrize('estado,zona', [(F.EN_ESPERA_RECEPCION, ''), (F.LLAMADO, 'RECEPCION')])
def test_anunciado_o_llamado_a_ventanilla_es_confirmado(base, estado, zona):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, estado=Turno.Estado.RESERVADO)
    _llegada(p, t, puesto, estado, zona=zona)
    assert _pres(c, t)['estado_presentacion'] == 'CONFIRMADO'


def test_pase_de_secretaria_es_en_atencion_y_devolucion_vuelve(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    ll = _llegada(p, t, puesto, F.EN_ESPERA_RECEPCION)
    derivar_a_espera_clinica(ll)
    d = _pres(c, t)
    assert d['estado'] == 'CONFIRMADO'  # el estado clínico en BD no cambia
    assert d['estado_presentacion'] == 'EN_ATENCION'
    assert d['puede_reprogramar'] is False and d['puede_cancelar'] is False
    assert 'en curso' in d['motivo_bloqueo_reprogramar']
    volver_a_recepcion(ll)
    assert _pres(c, t)['estado_presentacion'] == 'CONFIRMADO'


@pytest.mark.parametrize('estado,zona,esperado', [
    (F.LLAMADO, 'MEDICO', 'EN_ATENCION'),
    (F.EN_ATENCION, '', 'EN_ATENCION'),
    (F.ATENDIDO, '', 'CONFIRMADO'),  # administrativo: no es cierre clínico
])
def test_llegada_cola_medica(base, estado, zona, esperado):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    _llegada(p, t, puesto, estado, zona=zona)
    assert _pres(c, t)['estado_presentacion'] == esperado


def test_en_atencion_aunque_ya_paso_el_horario(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=-2)
    _llegada(p, t, puesto, F.EN_ESPERA)
    assert _pres(c, t)['estado_presentacion'] == 'EN_ATENCION'


@pytest.mark.parametrize('turno_estado', [Turno.Estado.CONFIRMADO, Turno.Estado.REALIZADO])
@pytest.mark.parametrize('clinico', [Atencion.EstadoClinico.ABIERTA, Atencion.EstadoClinico.EN_REVISION])
def test_atencion_abierta_sigue_en_atencion(base, turno_estado, clinico):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, estado=turno_estado)
    _atencion(t, clinico)
    assert _pres(c, t)['estado_presentacion'] == 'EN_ATENCION'


@pytest.mark.parametrize('turno_estado', [Turno.Estado.CONFIRMADO, Turno.Estado.REALIZADO])
def test_finalizada_prevalece_sobre_cola(base, turno_estado):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, estado=turno_estado)
    _llegada(p, t, puesto, F.EN_ESPERA)
    _atencion(t, Atencion.EstadoClinico.FINALIZADA)
    d = _pres(c, t)
    assert d['estado_presentacion'] == 'REALIZADO'
    assert d['puede_reprogramar'] is False


def test_realizado_historico_sin_atencion_se_conserva(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=-48, estado=Turno.Estado.REALIZADO)
    assert _pres(c, t)['estado_presentacion'] == 'REALIZADO'


def test_cancelado_se_mantiene(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, estado=Turno.Estado.CANCELADO)
    _llegada(p, t, puesto, F.EN_ESPERA)
    assert _pres(c, t)['estado_presentacion'] == 'CANCELADO'


def test_laboratorio_y_llegada_ajena_no_cuentan(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    _llegada(p, t, puesto, F.EN_ATENCION, tipo='EXTRACCION')
    otro = Paciente.objects.create(nombre='Otro', apellido='M02', dni='M02-OTRO')
    LlegadaRecepcion.objects.create(
        paciente=otro, turno=t, puesto=puesto, tipo_actividad='CONSULTA',
        estado_flujo=F.EN_ESPERA, fecha=timezone.localdate(),
    )
    assert _pres(c, t)['estado_presentacion'] == 'CONFIRMADO'


def test_dos_turnos_mismo_dia_solo_el_derivado(base):
    c, u, p, m, rec, puesto = base
    m2 = Medico.objects.create(nombre='Doc', apellido='M02b', matricula='M02-M2')
    t1 = _turno(p, m, rec, horas=1)
    t2 = _turno(p, m2, rec, horas=3)
    derivar_a_espera_clinica(_llegada(p, t1, puesto, F.EN_ESPERA_RECEPCION))
    data = c.get('/api/movil/turnos/').data
    items = data['results'] if isinstance(data, dict) else data
    lista = {x['id']: x['estado_presentacion'] for x in items}
    assert lista[t1.pk] == 'EN_ATENCION'
    assert lista[t2.pk] == 'CONFIRMADO'


def test_estudio_conserva_estado(base):
    c, u, p, m, rec, puesto = base
    sala = Recurso.objects.create(nombre='Sala M02', tipo_recurso='SALA_PROCEDIMIENTO', activo=True)
    t = _turno(p, m, rec, recurso=sala)
    _llegada(p, t, puesto, F.EN_ESPERA, tipo='ESTUDIO')
    assert _pres(c, t)['estado_presentacion'] == 'CONFIRMADO'


def test_medico_ve_estado_sin_presentacion_de_paciente(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    _llegada(p, t, puesto, F.EN_ESPERA)
    cm = APIClient()
    r = cm.post('/api/movil/login/', {'username': 'M02-DOC', 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    cm.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    d = cm.get(f'/api/movil/turnos/{t.pk}/').data
    assert d['estado_presentacion'] == 'CONFIRMADO'


def test_paciente_ajeno_no_ve_el_turno(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    c2, u2 = _login('M02-AJENO')
    Paciente.objects.create(user=u2, nombre='Aj', apellido='M02', dni='M02-AJ')
    assert c2.get(f'/api/movil/turnos/{t.pk}/').status_code == 404


def test_acciones_bloqueadas_en_servidor_si_en_atencion(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=72)
    _llegada(p, t, puesto, F.EN_ESPERA)
    assert c.post(f'/api/movil/turnos/{t.pk}/asistencia/', {}, format='json').status_code == 403
    r = c.post(f'/api/movil/turnos/{t.pk}/reprogramar/', {
        'fecha_hora_inicio': (t.fecha_hora_inicio + timedelta(hours=1)).isoformat(),
        'fecha_hora_fin': (t.fecha_hora_fin + timedelta(hours=1)).isoformat(),
        'motivo': 'x',
    }, format='json')
    assert r.status_code == 403
    t.refresh_from_db()
    assert t.estado == Turno.Estado.CONFIRMADO and t.asistencia_confirmada_en is None


def _rev(c):
    r = c.get('/api/movil/turnos/revision/')
    assert r.status_code == 200
    return r.data['revision']


def test_revision_detecta_pase_y_atencion_sin_cambiar_turno(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    ll = _llegada(p, t, puesto, F.EN_ESPERA_RECEPCION)
    r0 = _rev(c)
    derivar_a_espera_clinica(ll)
    r1 = _rev(c)
    assert r1 != r0
    a = _atencion(t, Atencion.EstadoClinico.ABIERTA)
    r2 = _rev(c)
    assert r2 != r1
    # Cierre sin tocar Turno ni updated_at de la atención.
    Atencion.objects.filter(pk=a.pk).update(estado_clinico=Atencion.EstadoClinico.FINALIZADA)
    assert _rev(c) != r2
    assert _pres(c, t)['estado_presentacion'] == 'REALIZADO'


def test_revision_no_cambia_por_otro_paciente(base):
    c, u, p, m, rec, puesto = base
    _turno(p, m, rec)
    r0 = _rev(c)
    otro = Paciente.objects.create(nombre='Otro', apellido='M02', dni='M02-REV')
    t2 = _turno(otro, m, rec, horas=2)
    _llegada(otro, t2, puesto, F.EN_ESPERA)
    _atencion(t2, Atencion.EstadoClinico.ABIERTA)
    assert _rev(c) == r0


def test_revision_sin_turnos_contrato_previo_y_opaca_con_datos(base):
    c, u, p, m, rec, puesto = base
    with CaptureQueriesContext(connection) as ctx:
        assert _rev(c) == '0|0'
    assert not [q for q in ctx.captured_queries if 'recepcion_llegadarecepcion' in q['sql']]
    t = _turno(p, m, rec)
    _llegada(p, t, puesto, F.EN_ESPERA)
    _atencion(t, Atencion.EstadoClinico.EN_REVISION)
    rev = _rev(c)
    digest, total = rev.split('|')
    assert total == '1'  # se conserva el sufijo |cantidad_de_turnos
    assert len(digest) == 32 and all(ch in '0123456789abcdef' for ch in digest)
    assert 'EN_' not in rev and 'T' not in digest  # sin estados ni fechas expuestos


def test_atencion_de_otro_paciente_no_cuenta(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec)
    r0 = _rev(c)
    otro = Paciente.objects.create(nombre='Otro', apellido='M02', dni='M02-ATOTRO')
    Atencion.objects.create(turno=t, paciente=otro, medico_principal=m,
                            tipo_atencion='CONSULTORIO', estado_clinico=Atencion.EstadoClinico.ABIERTA)
    assert _pres(c, t)['estado_presentacion'] == 'CONFIRMADO'
    assert _rev(c) == r0


def test_confirmar_rechazado_sin_mutar_si_en_cola_medica(base):
    """Propuesta de secretaría pendiente + pase a cola: POST confirmar directo no muta."""
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=1, estado=Turno.Estado.RESERVADO)
    Turno.objects.filter(pk=t.pk).update(requiere_aceptacion_paciente=True)
    _llegada(p, t, puesto, F.EN_ESPERA)
    assert _pres(c, t)['estado_presentacion'] == 'EN_ATENCION'
    r = c.post(f'/api/movil/turnos/{t.pk}/confirmar/', {}, format='json')
    assert r.status_code == 403, r.data
    assert 'en curso' in str(r.data)
    t.refresh_from_db()
    assert t.estado == Turno.Estado.RESERVADO
    assert t.requiere_aceptacion_paciente is True


def test_confirmar_sin_cola_sigue_funcionando(base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=72, estado=Turno.Estado.RESERVADO)
    r = c.post(f'/api/movil/turnos/{t.pk}/confirmar/', {}, format='json')
    assert r.status_code == 200, r.data
    t.refresh_from_db()
    assert t.estado == Turno.Estado.CONFIRMADO


@pytest.fixture
def mediodia():
    """Reloj fijo al mediodía (BA) para que la ventana de «Estoy en sala» sea del mismo día."""
    from datetime import datetime
    from unittest.mock import patch
    from zoneinfo import ZoneInfo

    fijo = datetime(2027, 3, 15, 12, 0, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))
    with patch('django.utils.timezone.now', return_value=fijo):
        yield fijo


def _hoy(c):
    r = c.get('/api/movil/recepcion/hoy/')
    assert r.status_code == 200, r.data
    return r.data


def test_estoy_en_sala_rechazado_si_ya_en_atencion(mediodia, base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=0.5)  # dentro de la ventana de 1 h
    ll = _llegada(p, t, puesto, F.EN_ESPERA)
    antes = LlegadaRecepcion.objects.filter(turno=t).count()
    r = c.post('/api/movil/recepcion/estoy-en-sala/', {'turno_id': t.pk}, format='json')
    assert r.status_code == 400, r.data
    assert 'en curso' in str(r.data['detail'])
    assert 'Andá' not in str(r.data)
    ll.refresh_from_db()
    assert ll.estado_flujo == F.EN_ESPERA
    assert LlegadaRecepcion.objects.filter(turno=t).count() == antes
    d = _hoy(c)
    item = next(i for i in d['turnos_estoy_en_sala'] if i['turno_id'] == t.pk)
    assert item['puedo_estoy_en_sala'] is False and item['en_curso'] is True
    assert d['estoy_en_sala'] is None  # sin «esperá el llamado» viejo


def test_estoy_en_sala_dos_turnos_codigo_por_turno(mediodia, base):
    """A anunciado y en cola médica; B elegible: el código de A no se ofrece como de B."""
    c, u, p, m, rec, puesto = base
    m2 = Medico.objects.create(nombre='Doc', apellido='M02c', matricula='M02-M3')
    a = _turno(p, m, rec, horas=0.3)
    b = _turno(p, m2, rec, horas=0.9)
    ll = _llegada(p, a, puesto, F.EN_ESPERA_RECEPCION)
    LlegadaRecepcion.objects.filter(pk=ll.pk).update(codigo_llamado='A01')
    d = _hoy(c)
    assert d['turno_hoy_id'] == b.pk
    assert d['estoy_en_sala']['turno_id'] == a.pk  # el anuncio pertenece a A
    items = {i['turno_id']: i for i in d['turnos_estoy_en_sala']}
    assert items[a.pk]['codigo_llamado'] == 'A01'
    assert items[b.pk]['codigo_llamado'] == '' and items[b.pk]['anunciado'] is False
    derivar_a_espera_clinica(LlegadaRecepcion.objects.get(pk=ll.pk))
    d2 = _hoy(c)
    assert d2['estoy_en_sala'] is None  # A ya en atención: sin «esperá el llamado»
    assert {i['turno_id']: i for i in d2['turnos_estoy_en_sala']}[a.pk]['en_curso'] is True


def test_listado_sin_n_mas_1_de_llegadas(base):
    c, u, p, m, rec, puesto = base
    for h in (1, 3, 5):
        t = _turno(p, m, rec, horas=h)
        _llegada(p, t, puesto, F.EN_ESPERA_RECEPCION)
    with CaptureQueriesContext(connection) as ctx:
        assert c.get('/api/movil/turnos/').status_code == 200
    llegadas = [q for q in ctx.captured_queries if 'recepcion_llegadarecepcion' in q['sql']]
    assert len(llegadas) <= 1


def test_hoy_presentacion_sin_consultas_por_turno(mediodia, base):
    """GET /recepcion/hoy/: «en curso» sale del prefetch, no de una consulta por turno."""
    from unittest.mock import patch

    c, u, p, m, rec, puesto = base

    def contar(n):
        Turno.objects.filter(paciente=p).delete()
        for i in range(n):
            t = _turno(p, m, rec, horas=0.1 + i * 0.2)
            _llegada(p, t, puesto, F.EN_ESPERA)  # pase a cola médica: en curso
        # Aísla la presentación de la búsqueda de llegada propia del listado.
        with patch('movil.views_recepcion._llegada_activa_turno', return_value=None), \
                patch('movil.views_recepcion._llegada_lab_hoy', return_value=None), \
                CaptureQueriesContext(connection) as ctx:
            d = _hoy(c)
        assert len(d['turnos_estoy_en_sala']) == n
        assert all(i['en_curso'] for i in d['turnos_estoy_en_sala'])
        return len(ctx.captured_queries)

    assert contar(1) == contar(3)


@pytest.mark.parametrize('cambio', ['cancelado', 'otro_dia', 'otro_paciente', 'fuera_ventana'])
def test_estoy_en_sala_revalida_bajo_lock(mediodia, base, cambio):
    """El turno cambió entre la lectura de candidatos y el lock: respuesta controlada."""
    from unittest.mock import patch

    from movil import views_recepcion

    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=0.5)
    original = views_recepcion._turnos_hoy_consulta_estudio

    def candidatos_y_cambio(paciente):
        res = original(paciente)
        if cambio == 'cancelado':
            Turno.objects.filter(pk=t.pk).update(estado=Turno.Estado.CANCELADO)
        elif cambio == 'otro_dia':
            Turno.objects.filter(pk=t.pk).update(fecha_hora_inicio=t.fecha_hora_inicio + timedelta(days=1))
        elif cambio == 'fuera_ventana':
            Turno.objects.filter(pk=t.pk).update(fecha_hora_inicio=t.fecha_hora_inicio + timedelta(hours=3))
        else:
            otro = Paciente.objects.create(nombre='Otro', apellido='M02', dni='M02-O',
                                           obra_social=os_ref('PARTICULAR'))
            Turno.objects.filter(pk=t.pk).update(paciente=otro)
        return res

    with patch.object(views_recepcion, '_turnos_hoy_consulta_estudio', side_effect=candidatos_y_cambio):
        r = c.post('/api/movil/recepcion/estoy-en-sala/', {'turno_id': t.pk}, format='json')
    assert r.status_code == 400, r.data
    texto = str(r.data)
    assert 'llegada_id' not in texto and 'codigo_llamado' not in texto
    if cambio == 'fuera_ventana':
        assert '1 hora antes' in texto
    else:
        assert str(r.data['code']) == 'turno_no_disponible'
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


@pytest.fixture
def llegada_ajena(mediodia, base):
    """Llegada de OTRO paciente vinculada al turno de A, hoy, con código propio."""
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=0.5)
    b = Paciente.objects.create(nombre='Ajeno', apellido='M02', dni='M02-B',
                                obra_social=os_ref('PARTICULAR'))
    ll = _llegada(b, t, puesto, F.EN_ESPERA_RECEPCION)
    LlegadaRecepcion.objects.filter(pk=ll.pk).update(codigo_llamado='ABC1')
    ll.refresh_from_db()
    return c, t, ll


def _sin_ajena(data, ll):
    texto = str(data)
    assert 'ABC1' not in texto
    assert f"'llegada_id': {ll.pk}" not in texto


def test_hoy_no_expone_llegada_de_otro_paciente(llegada_ajena):
    c, t, ll = llegada_ajena
    d = _hoy(c)
    _sin_ajena(d, ll)
    item = next(i for i in d['turnos_estoy_en_sala'] if i['turno_id'] == t.pk)
    assert item['anunciado'] is False and item['codigo_llamado'] == ''
    assert d['estoy_en_sala'] is None


@pytest.mark.parametrize('con_id', [True, False])
def test_estoy_en_sala_no_reusa_llegada_de_otro_paciente(llegada_ajena, con_id):
    c, t, ll = llegada_ajena
    antes = (ll.estado_flujo, ll.codigo_llamado, ll.paciente_id, ll.updated_at)
    body = {'turno_id': t.pk} if con_id else {}
    r = c.post('/api/movil/recepcion/estoy-en-sala/', body, format='json')
    assert r.status_code == 400, r.data
    assert str(r.data['code']) == 'anuncio_no_disponible'
    assert 'recepción' in str(r.data['detail'])
    _sin_ajena(r.data, ll)
    ll.refresh_from_db()
    assert (ll.estado_flujo, ll.codigo_llamado, ll.paciente_id, ll.updated_at) == antes
    assert LlegadaRecepcion.objects.filter(turno=t).count() == 1


def test_hoy_no_ofrece_estoy_en_sala_si_llegada_ajena_bloquea(llegada_ajena):
    c, t, ll = llegada_ajena
    d = _hoy(c)
    item = next(i for i in d['turnos_estoy_en_sala'] if i['turno_id'] == t.pk)
    assert item['puedo_estoy_en_sala'] is False
    assert d['puedo_estoy_en_sala'] is False
    _sin_ajena(d, ll)
    assert set(item) == {'turno_id', 'tipo_actividad', 'en_ventana', 'puedo_estoy_en_sala',
                         'anunciado', 'en_curso', 'codigo_llamado'}  # sin motivo ni datos ajenos


def test_otro_turno_disponible_sigue_elegible_y_post_sin_id_lo_prefiere(llegada_ajena, base):
    c, t, ll = llegada_ajena
    _, u, p, m, rec, puesto = base
    m2 = Medico.objects.create(nombre='Doc', apellido='M02d', matricula='M02-M4')
    libre = _turno(p, m2, rec, horas=0.8)  # también en ventana, después del bloqueado
    with CaptureQueriesContext(connection) as ctx:
        d = _hoy(c)
    items = {i['turno_id']: i for i in d['turnos_estoy_en_sala']}
    assert items[t.pk]['puedo_estoy_en_sala'] is False
    assert items[libre.pk]['puedo_estoy_en_sala'] is True
    assert d['puedo_estoy_en_sala'] is True and d['turno_hoy_id'] == libre.pk
    # La llegada ajena se resuelve en la consulta de turnos (Exists), sin una por turno.
    ajenas = [q for q in ctx.captured_queries
              if 'recepcion_llegadarecepcion' in q['sql'] and 'EXISTS' in q['sql'].upper()]
    assert len(ajenas) == 1
    r = c.post('/api/movil/recepcion/estoy-en-sala/', {}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['turno_id'] == libre.pk
    _sin_ajena(r.data, ll)
    ll.refresh_from_db()
    assert ll.codigo_llamado == 'ABC1' and ll.turno_id == t.pk


def test_lab_hoy_no_expone_turno_de_otro_paciente(mediodia, base):
    c, u, p, m, rec, puesto = base
    b = Paciente.objects.create(nombre='Ajeno', apellido='M02', dni='M02-B3',
                                obra_social=os_ref('PARTICULAR'))
    turno_b = _turno(b, m, rec, horas=2)
    _llegada(p, turno_b, puesto, F.EN_ESPERA_RECEPCION, tipo='EXTRACCION')
    d = _hoy(c)
    assert d['lab'] is None
    assert str(turno_b.pk) not in str(d.get('lab'))


def test_lab_hoy_walkin_sin_turno_y_con_turno_propio(mediodia, base):
    c, u, p, m, rec, puesto = base
    walkin = _llegada(p, None, puesto, F.EN_ESPERA_RECEPCION, tipo='EXTRACCION')
    d = _hoy(c)
    assert d['lab']['llegada_id'] == walkin.pk and d['lab']['turno_id'] is None
    LlegadaRecepcion.objects.filter(pk=walkin.pk).update(estado_flujo=F.CANCELADO)
    propio = _turno(p, m, rec, horas=2)
    con_turno = _llegada(p, propio, puesto, F.EN_ESPERA_RECEPCION, tipo='EXTRACCION')
    d = _hoy(c)
    assert d['lab']['llegada_id'] == con_turno.pk and d['lab']['turno_id'] == propio.pk


def test_estoy_en_sala_rollback_si_servicio_devuelve_fila_ajena(mediodia, base):
    """Defensa final: si el servicio devolviera una llegada incompatible, no hay payload ni cambios."""
    from unittest.mock import patch

    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=0.5)
    b = Paciente.objects.create(nombre='Ajeno', apellido='M02', dni='M02-B2',
                                obra_social=os_ref('PARTICULAR'))
    otro = _turno(b, m, rec, horas=2)
    ajena = _llegada(b, otro, puesto, F.EN_ESPERA_RECEPCION)
    LlegadaRecepcion.objects.filter(pk=ajena.pk).update(codigo_llamado='ABC1')
    ajena.refresh_from_db()

    def servicio_incompatible(*, turno, **kw):
        Turno.objects.filter(pk=turno.pk).update(motivo_reserva='mutado')
        return LlegadaRecepcion.objects.get(pk=ajena.pk)

    with patch('movil.views_recepcion.recepcion_services.checkin_turno', side_effect=servicio_incompatible):
        r = c.post('/api/movil/recepcion/estoy-en-sala/', {'turno_id': t.pk}, format='json')
    assert r.status_code == 400, r.data
    assert str(r.data['code']) == 'anuncio_no_disponible'
    _sin_ajena(r.data, ajena)
    t.refresh_from_db()
    assert t.motivo_reserva != 'mutado'  # rollback del atomic
    assert not LlegadaRecepcion.objects.filter(turno=t).exists()


def test_estoy_en_sala_valido_sigue_funcionando(mediodia, base):
    c, u, p, m, rec, puesto = base
    t = _turno(p, m, rec, horas=0.5)
    r = c.post('/api/movil/recepcion/estoy-en-sala/', {'turno_id': t.pk}, format='json')
    assert r.status_code == 200, r.data
    assert r.data['turno_id'] == t.pk
    assert LlegadaRecepcion.objects.filter(turno=t).count() == 1
