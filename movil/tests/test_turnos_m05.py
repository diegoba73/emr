"""TURNOS-M05: reserva desde la app con transferencia al CBU del médico (piloto).

Datos ficticios: CBU generados con verificadores válidos (no son cuentas reales),
pacientes y médicos de prueba. Sin red: los avisos se reemplazan por un mock.
"""
from __future__ import annotations

import io
from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from medicos.models import DisponibilidadMedico, Especialidad, Medico
from movil import condiciones_consulta as cond
from movil import reserva_online as svc
from movil.models import (
    AccionRetencion,
    AsignacionSecretariaMedico,
    ComprobanteRetencion,
    ConfiguracionConsultaOnline,
    PagoReservaTurno,
    RetencionTurnoCBU,
)
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db

BASE = '/api/movil/reservas-cbu'
TITULAR = 'Titular Ficticio M05'
PALABRAS_TECNICAS = ('Traceback', 'Exception', 'MOBILE_', 'ENABLED', 'IntegrityError', 'PIL', 'token')


def _cbu(prefijo7: str, cuenta13: str) -> str:
    def dv(digs, pesos):
        return str((10 - sum(int(d) * p for d, p in zip(digs, pesos)) % 10) % 10)

    return prefijo7 + dv(prefijo7, (7, 1, 3, 9, 7, 1, 3)) + cuenta13 + dv(
        cuenta13, (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3)
    )


CBU_OK = _cbu('0000003', '1000000000001')
CBU_OK_2 = _cbu('0000007', '9000000000009')


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def flag_on(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    settings.MOBILE_PUSH_ENABLED = False
    return settings


@pytest.fixture
def avisos(monkeypatch):
    enviados = []

    def fake(user_ids, *, title, body, data):
        enviados.append({'users': list(user_ids), 'title': title, 'body': body, 'data': data})
        return len(user_ids)

    monkeypatch.setattr('movil.alertas_pagos._transporte', fake)
    return enviados


def _user(username, rol, **extra):
    return get_user_model().objects.create_user(
        username=username, password='test-password', rol=rol, **extra,
    )


def _movil(username):
    cache.clear()
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c


def _web(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _paciente(dni, *, obra='PARTICULAR', afiliado='', plan=''):
    u = _user(dni, 'paciente')
    p = Paciente.objects.create(
        user=u, nombre='Nombre' + dni[-3:], apellido='Apellido' + dni[-3:], dni=dni,
        obra_social=os_ref(obra), numero_afiliado=afiliado or None, plan_obra_social=plan or '',
    )
    return u, p


def _entorno(tag, *, especialidad=None, recurso=None, importe='10000.00', anticip=0,
             cbu=CBU_OK, ubicacion='CEHTA', dias_adelante=7):
    u = _user(f'doc-{tag}', 'medico')
    m = Medico.objects.create(
        user=u, nombre='Doc', apellido=tag, matricula=f'M05-{tag}',
        especialidad=especialidad or Especialidad.objects.create(nombre=f'Esp {tag}'),
    )
    rec = recurso or Recurso.objects.create(
        nombre=f'Cons {tag}', ubicacion=ubicacion, tipo_recurso='CONSULTORIO', activo=True,
    )
    dia = timezone.localdate() + timedelta(days=dias_adelante)
    h = DisponibilidadMedico.objects.create(
        medico=m, dia_semana=dia.weekday(), hora_inicio=time(9), hora_fin=time(13),
        tipo='CONSULTA', recurso=rec, activo=True,
    )
    cfg = ConfiguracionConsultaOnline.objects.create(
        medico=m, habilitada=True, todos_los_dias=True, importe_particular=Decimal(importe),
        anticipacion_minima_horas=anticip, cbu=cbu, cbu_titular=TITULAR,
    )
    return {'user': u, 'medico': m, 'recurso': rec, 'horario': h, 'dia': dia, 'cfg': cfg}


def _at(dia, hh, mm=0):
    return timezone.make_aware(datetime.combine(dia, time(hh, mm)))


def _cotizar(c, env, inicio):
    return c.post(f'{BASE}/cotizar/', {'horario_id': env['horario'].pk, 'inicio': inicio.isoformat()},
                  format='json')


def _retener(c, token, *, acepta=True, version=cond.VERSION):
    return c.post(f'{BASE}/retener/', {
        'cotizacion': token, 'acepta_condiciones': acepta, 'condiciones_version': version,
    }, format='json')


def _reservar(c, env, inicio):
    r = _cotizar(c, env, inicio)
    assert r.status_code == 200, r.data
    r2 = _retener(c, r.data['cotizacion'])
    assert r2.status_code == 201, r2.data
    return r2.data


def _img(fmt='PNG', size=(400, 300), color=(200, 220, 240), exif=False):
    from PIL import Image

    im = Image.new('RGB', size, color)
    buf = io.BytesIO()
    kw = {}
    if exif:
        ex = Image.Exif()
        ex[0x010F] = 'CamaraFicticiaXYZ'
        ex[0x0110] = 'ModeloSecretoXYZ'
        kw['exif'] = ex.tobytes()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def _subir(c, ret_id, data=None, name='comprobante.png', ct='image/png'):
    data = data if data is not None else _img()
    return c.post(f'{BASE}/{ret_id}/comprobante/',
                  {'archivo': SimpleUploadedFile(name, data, content_type=ct)}, format='multipart')


def _congelar(monkeypatch, momento):
    monkeypatch.setattr('movil.retenciones.ahora', lambda: momento)


def _sin_tecnico(r):
    texto = str(getattr(r, 'data', '') or '')
    for palabra in PALABRAS_TECNICAS:
        assert palabra not in texto, texto


def _secretaria(username, medico, *, sedes=None, asignar=True, rol='secretaria'):
    u = _user(username, rol, sedes=sedes or [])
    if asignar:
        AsignacionSecretariaMedico.objects.create(medico=medico, secretaria=u, activo=True)
    return u


# ============================================================ flag y perfil

def test_flag_off_sin_altas_ni_cotizaciones(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    env = _entorno('OFF')
    u, p = _paciente('M05-OFF1')
    c = _movil(u.username)
    r = c.get(f'{BASE}/medicos/')
    assert r.status_code == 200 and r.data['disponible'] is False and r.data['medicos'] == []
    r = _cotizar(c, env, _at(env['dia'], 9))
    assert r.status_code == 403 and r.data['code'] == 'reserva_no_disponible'
    assert c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}').status_code == 403
    _sin_tecnico(r)
    assert not RetencionTurnoCBU.objects.exists()


def test_perfil_indicador_aditivo_y_post_directo_sigue_cerrado(flag_on):
    env = _entorno('PERF')
    u, p = _paciente('M05-PERF')
    c = _movil(u.username)
    rc = c.get('/api/movil/me/').data['reserva_consulta']
    assert rc['disponible'] is False and rc['circuito'] == 'TRANSFERENCIA_CBU'
    assert 'secretaría' in rc['mensaje']  # apps anteriores conservan el mensaje
    r = c.post('/api/movil/turnos/reservar-horario/', {
        'horario_id': env['horario'].pk, 'inicio': _at(env['dia'], 9).isoformat(),
        'modalidad_cobertura': 'PARTICULAR',
    }, format='json')
    assert r.status_code == 400 and r.data['code'] == 'pago_no_disponible'
    assert not Turno.objects.filter(paciente=p).exists()


def test_flag_off_honra_reservas_iniciadas(flag_on, avisos, django_capture_on_commit_callbacks):
    env = _entorno('HON')
    u, p = _paciente('M05-HON')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    flag_on.MOBILE_PAGO_RESERVA_ENABLED = False
    with django_capture_on_commit_callbacks(execute=True):
        assert _subir(c, ret['id']).status_code == 201
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{ret["id"]}/confirmar/', {'referencia': 'HON-0001'}, format='json')
    assert r.status_code == 200, r.data
    assert RetencionTurnoCBU.objects.get(pk=ret['id']).estado == 'CONFIRMADA'
    assert _cotizar(c, env, _at(env['dia'], 11)).status_code == 403


# ============================================================ flujo completo

def test_flujo_completo_confirmacion(flag_on, avisos, django_capture_on_commit_callbacks):
    env = _entorno('FULL')
    u, p = _paciente('M05-FULL', obra='OSDE', afiliado='123', plan='210')
    c = _movil(u.username)

    medicos = c.get(f'{BASE}/medicos/').data
    assert medicos['disponible'] is True
    item = next(m for m in medicos['medicos'] if m['id'] == env['medico'].pk)
    assert item['importe'] == '10000.00' and CBU_OK not in str(medicos) and TITULAR not in str(medicos)

    slots = c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}').data['slots']
    inicio = _at(env['dia'], 9)
    assert inicio.isoformat() in [s['inicio'] for s in slots]

    coti = _cotizar(c, env, inicio)
    assert coti.status_code == 200, coti.data
    d = coti.data
    assert d['importe'] == '10000.00' and d['medio_pago'] == 'TRANSFERENCIA_CBU' and d['pago_total']
    assert d['factura_obra_social'] is False and 'obra social' in d['aviso_obra_social']
    assert CBU_OK not in str(d) and TITULAR not in str(d)
    clausulas = d['condiciones']['clausulas']
    assert [x['numero'] for x in clausulas] == list(range(1, 10))
    assert clausulas[2]['texto'] == (
        'El turno quedará confirmado al realizar el pago correspondiente (mediante mercado pago, '
        'transferencia o en efectivo).'
    )
    assert 'transferencia' in d['condiciones']['aviso_piloto'] and 'CBU' in d['condiciones']['aviso_piloto']

    r = _retener(c, d['cotizacion'])
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'PENDIENTE_COMPROBANTE'
    assert r.data['transferencia'] == {'cbu': CBU_OK, 'titular': TITULAR, 'importe': '10000.00', 'moneda': 'ARS'}
    ret_id = r.data['id']
    ret = RetencionTurnoCBU.objects.get(pk=ret_id)
    assert ret.vence_en - ret.creado_en == timedelta(hours=2)
    assert ret.politica_version == cond.VERSION and ret.condiciones_hash == cond.condiciones_hash()
    assert not Turno.objects.filter(paciente=p).exists()  # la retención no crea turno

    with django_capture_on_commit_callbacks(execute=True):
        r = _subir(c, ret_id, _img('JPEG', exif=True), name='foto.jpg', ct='image/jpeg')
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'EN_REVISION' and r.data['transferencia'] is None
    assert 'foto.jpg' not in str(r.data)
    assert avisos[-1]['users'] == [env['user'].pk] and 'reserva_cbu_nuevo_comprobante' == avisos[-1]['data']['tipo']
    assert 'Apellido' not in avisos[-1]['body'] and CBU_OK not in avisos[-1]['body']

    medico_c = _movil(env['user'].username)
    lista = medico_c.get(f'{BASE}/verificacion/?estado=EN_REVISION')
    assert lista.status_code == 200 and [x['id'] for x in lista.data['reservas']] == [ret_id]
    assert CBU_OK not in str(lista.data) and 'contenido' not in str(lista.data)

    desc = medico_c.get(f'{BASE}/{ret_id}/comprobante/')
    assert desc.status_code == 200
    assert desc['Content-Type'] == 'image/jpeg' and 'no-store' in desc['Cache-Control']
    assert desc['X-Content-Type-Options'] == 'nosniff' and 'foto.jpg' not in desc['Content-Disposition']
    assert b'CamaraFicticiaXYZ' not in desc.content and b'ModeloSecretoXYZ' not in desc.content
    assert AccionRetencion.objects.filter(retencion_id=ret_id, tipo='DESCARGA').count() == 1

    with django_capture_on_commit_callbacks(execute=True):
        r = medico_c.post(f'{BASE}/{ret_id}/confirmar/', {'referencia': 'op 123-456'}, format='json')
    assert r.status_code == 200, r.data
    ret.refresh_from_db()
    assert ret.estado == 'CONFIRMADA' and ret.referencia_transferencia == 'OP123-456'
    t = ret.turno
    assert t.estado == 'CONFIRMADO' and t.modalidad_cobertura == 'PARTICULAR' and t.origen == 'SISTEMA'
    assert (t.paciente_id, t.medico_id, t.recurso_id, t.fecha_hora_inicio) == (
        p.pk, env['medico'].pk, env['recurso'].pk, inicio)
    pago = ret.pago
    assert (pago.tipo, pago.estado, pago.medio, pago.monto, pago.turno_id) == (
        'CONSULTA', 'PAGADO', 'TRANSFERENCIA', Decimal('10000.00'), t.pk)
    assert avisos[-1]['users'] == [u.pk] and avisos[-1]['data']['tipo'] == 'reserva_cbu_confirmada'

    mias = c.get(f'{BASE}/').data['reservas']
    assert mias[0]['estado'] == 'CONFIRMADA' and mias[0]['turno_id'] == t.pk
    assert mias[0]['transferencia'] is None and 'fecha_servidor' in mias[0]
    # Turno confirmado visible en «Mis turnos» y política M01 de pagada por app.
    assert c.get(f'/api/movil/turnos/{t.pk}/').status_code == 200


def test_reintentos_idempotentes(flag_on, avisos, django_capture_on_commit_callbacks):
    env = _entorno('IDEM')
    u, p = _paciente('M05-IDEM')
    c = _movil(u.username)
    coti = _cotizar(c, env, _at(env['dia'], 9)).data['cotizacion']
    r1, r2 = _retener(c, coti), _retener(c, coti)
    assert r1.status_code == 201 and r2.status_code == 200 and r1.data['id'] == r2.data['id']
    assert RetencionTurnoCBU.objects.count() == 1
    img = _img()
    assert _subir(c, r1.data['id'], img).status_code == 201
    assert _subir(c, r1.data['id'], img).status_code == 200  # doble tap
    r = _subir(c, r1.data['id'], _img(color=(1, 2, 3)))
    assert r.status_code == 409 and r.data['code'] == 'en_revision'
    assert ComprobanteRetencion.objects.count() == 1
    medico_c = _movil(env['user'].username)
    a = medico_c.post(f'{BASE}/{r1.data["id"]}/confirmar/', {'referencia': 'IDEM-1'}, format='json')
    b = medico_c.post(f'{BASE}/{r1.data["id"]}/confirmar/', {'referencia': 'IDEM-1'}, format='json')
    assert a.status_code == 200 and a.data['aplicada'] is True
    assert b.status_code == 200 and b.data['aplicada'] is False
    assert Turno.objects.filter(paciente=p).count() == 1 and PagoReservaTurno.objects.count() == 1


# ============================================================ anticipación y precio

def _ultima_solicitud_para(dia, n):
    """TURNOS-M06c: último día de solicitud con N días hábiles completos antes de ``dia``
    (sin feriados en la BD de prueba)."""
    d, contados = dia, 0
    while contados < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            contados += 1
    return d - timedelta(days=1)


def test_dos_horas_ya_no_alcanzan_rigen_dias_habiles(flag_on, monkeypatch):
    # TURNOS-M06c reemplaza las 2 h corridas por 2 días hábiles completos (fecha local).
    env = _entorno('DOSH')
    u, p = _paciente('M05-DOSH')
    c = _movil(u.username)
    inicio = _at(env['dia'], 11)
    _congelar(monkeypatch, inicio - timedelta(hours=2))
    r = _cotizar(c, env, inicio)
    assert r.status_code == 400 and r.data['code'] == 'anticipacion_minima'
    assert 'días hábiles' in r.data['detail']
    slots = c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}').data['slots']
    assert inicio.isoformat() not in [s['inicio'] for s in slots]
    ultimo = _ultima_solicitud_para(env['dia'], 2)
    _congelar(monkeypatch, _at(ultimo, 23, 59))
    slots = c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}').data['slots']
    assert inicio.isoformat() in [s['inicio'] for s in slots]
    assert _cotizar(c, env, inicio).status_code == 200
    _congelar(monkeypatch, _at(ultimo + timedelta(days=1), 0))
    assert _cotizar(c, env, inicio).status_code == 400


def test_respeta_anticipacion_mayor_del_medico(flag_on, monkeypatch):
    env = _entorno('ANT')
    env['cfg'].anticipacion_minima_dias_habiles = 3
    env['cfg'].save()
    u, p = _paciente('M05-ANT')
    c = _movil(u.username)
    inicio = _at(env['dia'], 9)
    _congelar(monkeypatch, _at(_ultima_solicitud_para(env['dia'], 2), 10))
    r = _cotizar(c, env, inicio)
    assert r.status_code == 400 and '3 días hábiles' in r.data['detail']
    _congelar(monkeypatch, _at(_ultima_solicitud_para(env['dia'], 3), 10))
    assert _cotizar(c, env, inicio).status_code == 200


@pytest.mark.parametrize('cambio', ['importe', 'cbu', 'titular'])
def test_cambio_de_precio_o_destino_exige_recotizar(flag_on, cambio):
    env = _entorno(f'REC{cambio[:3]}')
    u, p = _paciente(f'M05-REC-{cambio[:3]}')
    c = _movil(u.username)
    token = _cotizar(c, env, _at(env['dia'], 9)).data['cotizacion']
    cfg = env['cfg']
    if cambio == 'importe':
        cfg.importe_particular = Decimal('12000.00')
    elif cambio == 'cbu':
        cfg.cbu = CBU_OK_2
    else:
        cfg.cbu_titular = 'Otro Titular Ficticio'
    cfg.save()
    r = _retener(c, token)
    assert r.status_code == 409 and r.data['code'] == 'recotizar'
    assert not RetencionTurnoCBU.objects.exists()


def test_aceptacion_explicita_y_token_ajeno(flag_on):
    env = _entorno('ACEP')
    u, p = _paciente('M05-ACEP')
    u2, p2 = _paciente('M05-ACEP2')
    c, c2 = _movil(u.username), _movil(u2.username)
    token = _cotizar(c, env, _at(env['dia'], 9)).data['cotizacion']
    assert _retener(c, token, acepta=False).data['code'] == 'condiciones_no_aceptadas'
    assert _retener(c, token, version='vieja').data['code'] == 'recotizar'
    assert _retener(c2, token).data['code'] == 'cotizacion_invalida'
    assert _retener(c, token + 'x').data['code'] == 'cotizacion_invalida'
    r = c.post(f'{BASE}/retener/', {
        'cotizacion': token, 'acepta_condiciones': True, 'condiciones_version': cond.VERSION,
        'importe': '1', 'estado': 'CONFIRMADA', 'paciente_id': p2.pk,
    }, format='json')
    assert r.status_code == 201
    ret = RetencionTurnoCBU.objects.get()
    assert ret.paciente_id == p.pk and ret.importe == Decimal('10000.00') and ret.estado == 'PENDIENTE_COMPROBANTE'


def test_obra_social_no_atendida_no_bloquea_y_precio_especial(flag_on):
    from movil.models import ReglaCoberturaConsulta

    env = _entorno('OS')
    u, p = _paciente('M05-OS', obra='OSDE', afiliado='77', plan='210')
    ReglaCoberturaConsulta.objects.create(
        configuracion=env['cfg'], obra_social=os_ref('OSDE'), no_atiende=True,
    )
    c = _movil(u.username)
    d = _cotizar(c, env, _at(env['dia'], 9)).data
    assert d['importe'] == '10000.00' and d['cobertura_no_atendida'] is True
    assert 'No se factura' in d['aviso_obra_social']


# ============================================================ vencimiento y liberación

def test_vence_a_las_dos_horas_exactas_sin_cron(flag_on, monkeypatch):
    from medicos.agenda import ocupado

    env = _entorno('VENC')
    u, p = _paciente('M05-VENC')
    c = _movil(u.username)
    inicio = _at(env['dia'], 9)
    ret = _reservar(c, env, inicio)
    obj = RetencionTurnoCBU.objects.get(pk=ret['id'])
    fin = inicio + timedelta(minutes=20)
    _congelar(monkeypatch, obj.vence_en)
    assert ocupado(env['medico'], inicio, fin, env['recurso'])
    assert c.get(f'{BASE}/').data['reservas'][0]['estado'] == 'PENDIENTE_COMPROBANTE'
    _congelar(monkeypatch, obj.vence_en + timedelta(microseconds=1))
    assert not ocupado(env['medico'], inicio, fin, env['recurso'])
    mia = c.get(f'{BASE}/').data['reservas'][0]
    assert mia['estado'] == 'VENCIDA' and mia['transferencia'] is None and mia['vence_en'] is None
    r = _subir(c, ret['id'])
    assert r.status_code == 409 and r.data['code'] == 'vencida'
    assert RetencionTurnoCBU.objects.get(pk=ret['id']).estado == 'PENDIENTE_COMPROBANTE'  # sin escritura


def test_subida_en_el_limite_exacto(flag_on, monkeypatch):
    env = _entorno('LIM')
    u, p = _paciente('M05-LIM')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    _congelar(monkeypatch, RetencionTurnoCBU.objects.get(pk=ret['id']).vence_en)
    assert _subir(c, ret['id']).status_code == 201


def test_con_comprobante_o_correccion_nunca_libera_por_plazo(flag_on, monkeypatch, avisos,
                                                              django_capture_on_commit_callbacks):
    from medicos.agenda import ocupado

    env = _entorno('NOLIB')
    u, p = _paciente('M05-NOLIB')
    c = _movil(u.username)
    inicio = _at(env['dia'], 9)
    fin = inicio + timedelta(minutes=20)
    ret = _reservar(c, env, inicio)
    assert _subir(c, ret['id']).status_code == 201
    obj = RetencionTurnoCBU.objects.get(pk=ret['id'])
    _congelar(monkeypatch, obj.vence_en + timedelta(days=3))
    assert ocupado(env['medico'], inicio, fin, env['recurso'])
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{ret["id"]}/corregir/', {'motivo': ''}, format='json')
    assert r.status_code == 400 and r.data['code'] == 'motivo_requerido'
    with django_capture_on_commit_callbacks(execute=True):
        r = medico_c.post(f'{BASE}/{ret["id"]}/corregir/', {'motivo': 'No se lee el importe'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'CORRECCION'
    assert avisos[-1]['users'] == [u.pk] and 'importe' not in avisos[-1]['body']
    _congelar(monkeypatch, obj.vence_en + timedelta(days=4))
    assert ocupado(env['medico'], inicio, fin, env['recurso'])
    mia = c.get(f'{BASE}/').data['reservas'][0]
    assert mia['estado'] == 'CORRECCION' and mia['motivo'] == 'No se lee el importe'
    assert mia['transferencia'] is None and mia['puede_cargar_comprobante'] is True
    assert _subir(c, ret['id'], _img(color=(9, 9, 9))).status_code == 201  # sin plazo
    assert ComprobanteRetencion.objects.filter(retencion_id=ret['id']).count() == 2
    r = medico_c.post(f'{BASE}/{ret["id"]}/descartar/', {'motivo': 'abc'}, format='json')
    assert r.status_code == 400
    # TURNOS-M06b: con v2 cargada, la decisión exige la versión revisada (omitir = v1).
    r = medico_c.post(f'{BASE}/{ret["id"]}/descartar/', {'motivo': 'Transferencia inexistente'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'version_obsoleta'
    r = medico_c.post(
        f'{BASE}/{ret["id"]}/descartar/',
        {'motivo': 'Transferencia inexistente', 'version_comprobante': 2}, format='json',
    )
    assert r.status_code == 200 and r.data['estado'] == 'DESCARTADA'
    assert not ocupado(env['medico'], inicio, fin, env['recurso'])  # solo el descarte libera
    mia = c.get(f'{BASE}/').data['reservas'][0]
    assert mia['estado'] == 'DESCARTADA' and mia['motivo'] == 'Transferencia inexistente'


# ============================================================ confirmación

def test_confirmar_requiere_comprobante_y_referencia_unica(flag_on):
    env = _entorno('REF')
    u, p = _paciente('M05-REF')
    u2, p2 = _paciente('M05-REF2')
    c, c2 = _movil(u.username), _movil(u2.username)
    a = _reservar(c, env, _at(env['dia'], 9))
    b = _reservar(c2, env, _at(env['dia'], 11))
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{a["id"]}/confirmar/', {'referencia': 'REF-1'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'estado_invalido'  # sin comprobante
    _subir(c, a['id'])
    _subir(c2, b['id'], _img(color=(5, 5, 5)))
    for mala in ('', 'ab', 'ref con ñ', 'x' * 41):
        r = medico_c.post(f'{BASE}/{a["id"]}/confirmar/', {'referencia': mala}, format='json')
        assert r.status_code == 400 and r.data['code'] == 'referencia_invalida'
    assert medico_c.post(f'{BASE}/{a["id"]}/confirmar/', {'referencia': 'REF-1'}, format='json').status_code == 200
    r = medico_c.post(f'{BASE}/{b["id"]}/confirmar/', {'referencia': 'ref-1'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'referencia_usada'
    assert RetencionTurnoCBU.objects.get(pk=b['id']).estado == 'EN_REVISION'


def test_conflicto_al_confirmar_conserva_revision(flag_on):
    env = _entorno('CONF')
    u, p = _paciente('M05-CONF')
    c = _movil(u.username)
    inicio = _at(env['dia'], 9)
    ret = _reservar(c, env, inicio)
    _subir(c, ret['id'])
    _, otro = _paciente('M05-CONF-O')
    # Alta directa por ORM (fuera de los canales validados) para forzar el conflicto.
    Turno.objects.create(paciente=otro, medico=env['medico'], recurso=env['recurso'],
                         fecha_hora_inicio=inicio, fecha_hora_fin=inicio + timedelta(minutes=20),
                         estado='CONFIRMADO')
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{ret["id"]}/confirmar/', {'referencia': 'CONF-1'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'conflicto_agenda'
    obj = RetencionTurnoCBU.objects.get(pk=ret['id'])
    assert obj.estado == 'EN_REVISION' and obj.turno_id is None and obj.pago_id is None
    assert obj.comprobantes.count() == 1 and not PagoReservaTurno.objects.exists()
    assert AccionRetencion.objects.filter(retencion=obj, tipo='CONFLICTO').exists()


# ============================================================ roles cruzados

def test_roles_cruzados_y_sede(flag_on):
    env = _entorno('ROL', ubicacion='CEHTA')
    otro_env = _entorno('ROL2')
    u, p = _paciente('M05-ROL')
    u2, _ = _paciente('M05-ROL2')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    _subir(c, ret['id'])
    rid = ret['id']

    ok = _secretaria('sec-ok', env['medico'], sedes=['CEHTA'])
    sin_vinculo = _secretaria('sec-sin', env['medico'], asignar=False)
    otra_sede = _secretaria('sec-icpl', env['medico'], sedes=['ICPL'])
    baja = _secretaria('sec-baja', env['medico'])
    AsignacionSecretariaMedico.objects.filter(secretaria=baja).update(activo=False)
    lab = _secretaria('sec-lab', env['medico'], rol='secretaria_lab')
    _user('lab-1', 'laboratorio')

    for nombre in ('sec-sin', 'sec-icpl', 'sec-baja', otro_env['user'].username):
        cli = _movil(nombre)
        assert cli.get(f'{BASE}/verificacion/').data['reservas'] == []
        assert cli.get(f'{BASE}/{rid}/comprobante/').status_code == 404
        r = cli.post(f'{BASE}/{rid}/corregir/', {'motivo': 'Intento ajeno'}, format='json')
        assert r.status_code == 404
        assert cli.post(f'{BASE}/{rid}/confirmar/', {'referencia': 'AJENO-1'}, format='json').status_code == 404
    for nombre in ('sec-lab', 'lab-1', u.username, u2.username):
        cli = _movil(nombre)
        assert cli.get(f'{BASE}/verificacion/').status_code == 403
        assert cli.post(f'{BASE}/{rid}/confirmar/', {'referencia': 'AJENO-1'}, format='json').status_code == 403
    # Paciente ajeno: no ve ni sube.
    c2 = _movil(u2.username)
    assert c2.get(f'{BASE}/').data['reservas'] == []
    assert _subir(c2, rid).status_code == 404
    # Médico no puede subir comprobante (solo el paciente dueño).
    assert _subir(_movil(env['user'].username), rid).status_code == 403

    cli = _movil(ok.username)
    assert [x['id'] for x in cli.get(f'{BASE}/verificacion/').data['reservas']] == [rid]
    assert cli.get(f'{BASE}/{rid}/comprobante/').status_code == 200
    assert cli.post(f'{BASE}/{rid}/corregir/', {'motivo': 'Falta fecha'}, format='json').status_code == 200
    assert RetencionTurnoCBU.objects.get(pk=rid).estado == 'CORRECCION'
    assert not RetencionTurnoCBU.objects.filter(pk=rid, estado='CONFIRMADA').exists()


def test_baja_de_asignacion_revalidada_al_escribir(flag_on, monkeypatch):
    env = _entorno('BAJA')
    u, p = _paciente('M05-BAJA')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    _subir(c, ret['id'])
    sec = _secretaria('sec-rev', env['medico'])
    cli = _movil(sec.username)
    original = svc._bloquear

    def bloquear_y_dar_de_baja(*args, **kwargs):
        AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)
        return original(*args, **kwargs)

    monkeypatch.setattr(svc, '_bloquear', bloquear_y_dar_de_baja)
    r = cli.post(f'{BASE}/{ret["id"]}/confirmar/', {'referencia': 'BAJA-1'}, format='json')
    assert r.status_code == 403 and r.data['code'] == 'sin_acceso'
    assert RetencionTurnoCBU.objects.get(pk=ret['id']).estado == 'EN_REVISION'


def test_autenticacion_movil_requerida(flag_on):
    env = _entorno('AUTH')
    u, p = _paciente('M05-AUTH')
    assert APIClient().get(f'{BASE}/').status_code == 401
    for user in (u, env['user']):
        web = APIClient()
        assert web.login(username=user.username, password='test-password')
        # La sesión web no autentica la API móvil.
        assert web.get(f'{BASE}/').status_code in (401, 403)
        assert web.get(f'{BASE}/verificacion/').status_code in (401, 403)
        assert web.post(f'{BASE}/cotizar/', {}, format='json').status_code in (401, 403)


# ============================================================ agenda en otros canales

def test_conflicto_de_recurso_cruzado_y_secretaria(flag_on):
    esp = Especialidad.objects.create(nombre='Esp compartida M05')
    env = _entorno('RA', especialidad=esp)
    env_b = _entorno('RB', recurso=env['recurso'])  # otro médico, MISMO consultorio
    u, p = _paciente('M05-RX')
    c = _movil(u.username)
    inicio = _at(env['dia'], 9)
    _reservar(c, env, inicio)
    # Otro médico en el mismo recurso: no se ofrece el slot ni se cotiza.
    from medicos.agenda import slots_disponibles

    libres = [s['inicio'] for s in slots_disponibles(env_b['medico'], env['dia'], 'CONSULTA')]
    assert inicio.isoformat() not in libres
    u2, p2 = _paciente('M05-RX2')
    r = _cotizar(_movil(u2.username), env_b, inicio)
    assert r.status_code == 409 and r.data['code'] == 'horario_no_disponible'
    # Secretaría (web): alta sin estado efectivo y sobreturno, ambos bloqueados sin revelar datos.
    sec = _user('sec-web', 'secretaria')
    _, p3 = _paciente('M05-RX3')
    base = {
        'paciente_id': p3.pk, 'medico_id': env_b['medico'].pk, 'recurso_id': env['recurso'].pk,
        'fecha_hora_inicio': inicio.isoformat(),
        'fecha_hora_fin': (inicio + timedelta(minutes=20)).isoformat(),
    }
    r = _web(sec).post('/api/turnos/', base, format='json')
    assert r.status_code == 400 and 'Apellido' not in str(r.data)
    r = _web(sec).post('/api/turnos/', {**base, 'es_sobreturno': True}, format='json')
    assert r.status_code == 400
    assert not Turno.objects.filter(paciente=p3).exists()


def test_mismo_paciente_otra_especialidad_separacion_y_tope(flag_on):
    env_a = _entorno('EA')
    env_b = _entorno('EB')
    env_a2 = _entorno('EA2', especialidad=env_a['medico'].especialidad)
    u, p = _paciente('M05-ESP')
    c = _movil(u.username)
    _reservar(c, env_a, _at(env_a['dia'], 9))
    r = _cotizar(c, env_b, _at(env_b['dia'], 9, 20))
    assert r.status_code == 400 and r.data['code'] == 'separacion'
    r = _cotizar(c, env_a2, _at(env_a2['dia'], 12))
    assert r.status_code == 400 and r.data['code'] == 'tope_especialidad'
    assert _cotizar(c, env_b, _at(env_b['dia'], 11)).status_code == 200
    # Secretaría: separación 30 min con la reserva pendiente, aun sin estado en el alta.
    sec = _user('sec-sep', 'secretaria')
    r = _web(sec).post('/api/turnos/', {
        'paciente_id': p.pk, 'medico_id': env_b['medico'].pk, 'recurso_id': env_b['recurso'].pk,
        'fecha_hora_inicio': _at(env_b['dia'], 9, 20).isoformat(),
        'fecha_hora_fin': _at(env_b['dia'], 9, 40).isoformat(),
    }, format='json')
    assert r.status_code == 400 and 'minutos' in str(r.data)


def test_pago_no_se_traslada_por_patch_ni_reprogramacion_staff(flag_on):
    from turnos import turno_estado

    env = _entorno('TRAS')
    env_b = _entorno('TRAS2')
    u, p = _paciente('M05-TRAS')
    _, otro = _paciente('M05-TRAS-O')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    _subir(c, ret['id'])
    _movil(env['user'].username).post(f'{BASE}/{ret["id"]}/confirmar/', {'referencia': 'TRAS-1'}, format='json')
    turno = RetencionTurnoCBU.objects.get(pk=ret['id']).turno
    sec = _user('sec-tras', 'secretaria')
    r = _web(sec).patch(f'/api/turnos/{turno.pk}/', {'paciente_id': otro.pk}, format='json')
    assert r.status_code == 400 and 'pago' in str(r.data)
    with pytest.raises(turno_estado.TurnoEstadoTransitionError):
        turno_estado.reprogramar_turno(
            turno, actor=sec, fecha_hora_inicio=_at(env_b['dia'], 10),
            fecha_hora_fin=_at(env_b['dia'], 10, 20), motivo='Cambio', medico=env_b['medico'],
        )
    turno.refresh_from_db()
    assert turno.paciente_id == p.pk and turno.medico_id == env['medico'].pk


def test_slots_sin_n_mas_1_por_retenciones(flag_on):
    from medicos.agenda import slots_disponibles

    env = _entorno('NQ')
    with CaptureQueriesContext(connection) as sin:
        list(slots_disponibles(env['medico'], env['dia'], 'CONSULTA'))
    for i, hh in enumerate((9, 10, 11)):
        u, _ = _paciente(f'M05-NQ{i}')
        _reservar(_movil(u.username), env, _at(env['dia'], hh))
    with CaptureQueriesContext(connection) as con:
        libres = list(slots_disponibles(env['medico'], env['dia'], 'CONSULTA'))
    assert len(con.captured_queries) <= len(sin.captured_queries)
    assert _at(env['dia'], 10).isoformat() not in [s['inicio'] for s in libres]


# ============================================================ comprobantes

@pytest.mark.parametrize('data,name,ct', [
    (b'no soy una imagen', 'x.jpg', 'image/jpeg'),
    (b'%PDF-1.4 ficticio', 'x.pdf', 'application/pdf'),
    ('GIF', 'x.gif', 'image/gif'),
    ('CHICA', 'x.png', 'image/png'),
    ('ANCHA', 'x.png', 'image/png'),
    ('TRUNCA', 'x.png', 'image/png'),
])
def test_imagenes_invalidas_rechazadas_sin_error_tecnico(flag_on, data, name, ct):
    if data == 'GIF':
        data = _img('GIF')
    elif data == 'CHICA':
        data = _img(size=(50, 50))
    elif data == 'ANCHA':
        data = _img(size=(12000, 10))
    elif data == 'TRUNCA':
        data = _img()[:120]
    env = _entorno(f'IMG{name[-3:]}{len(data) % 97}')
    u, p = _paciente(f'M05-IMG-{name[-3:]}{len(data) % 97}')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    r = _subir(c, ret['id'], data, name=name, ct=ct)
    assert r.status_code == 400 and r.data['code'] == 'comprobante_invalido', r.data
    _sin_tecnico(r)
    assert not ComprobanteRetencion.objects.exists()
    assert c.post(f'{BASE}/{ret["id"]}/comprobante/', {'archivo': 'x'}, format='json').status_code == 400


def test_png_reencodeado_sin_metadatos_y_acotado(flag_on):
    from PIL import Image

    env = _entorno('PNG')
    u, p = _paciente('M05-PNG')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    im = Image.new('RGB', (3000, 2000), (10, 20, 30))
    buf = io.BytesIO()
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text('Comment', 'TextoOcultoXYZ')
    im.save(buf, 'PNG', pnginfo=info)
    assert _subir(c, ret['id'], buf.getvalue()).status_code == 201
    comp = ComprobanteRetencion.objects.get()
    assert b'TextoOcultoXYZ' not in bytes(comp.contenido)
    assert max(comp.ancho, comp.alto) <= 2400 and comp.tamano == len(bytes(comp.contenido))


# ============================================================ auditoría e inmutabilidad

def test_auditoria_sin_phi_ni_datos_bancarios(flag_on, avisos, django_capture_on_commit_callbacks):
    env = _entorno('AUD')
    u, p = _paciente('M05-AUD')
    c = _movil(u.username)
    with django_capture_on_commit_callbacks(execute=True):  # la auditoría persiste post-commit
        ret = _reservar(c, env, _at(env['dia'], 9))
        _subir(c, ret['id'])
        _movil(env['user'].username).post(
            f'{BASE}/{ret["id"]}/confirmar/', {'referencia': 'AUD-1'}, format='json',
        )
    eventos = AuditEvent.objects.filter(action__startswith='RESERVA_CBU_')
    assert {e.action for e in eventos} >= {
        'RESERVA_CBU_CREADA', 'RESERVA_CBU_COMPROBANTE', 'RESERVA_CBU_CONFIRMADA',
    }
    texto = ' '.join(
        f'{e.entity_repr} {e.metadata} {e.before_state} {e.after_state}' for e in eventos
    )
    for sensible in (CBU_OK, TITULAR, p.dni, p.apellido, p.nombre, 'AUD-1'):
        assert sensible not in texto
    acciones = list(AccionRetencion.objects.filter(retencion_id=ret['id']).values_list('tipo', flat=True))
    assert acciones == ['CREADA', 'COMPROBANTE', 'CONFIRMACION']


def test_historial_inmutable_y_datos_congelados(flag_on):
    env = _entorno('INM')
    u, p = _paciente('M05-INM')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    _subir(c, ret['id'])
    accion = AccionRetencion.objects.filter(retencion_id=ret['id']).first()
    accion.motivo = 'editado'
    with pytest.raises(ValueError):
        accion.save()
    with pytest.raises(ValueError):
        accion.delete()
    with pytest.raises(ValueError):
        ComprobanteRetencion.objects.get().delete()
    obj = RetencionTurnoCBU.objects.get(pk=ret['id'])
    obj.importe = Decimal('1.00')
    with pytest.raises(ValueError):
        obj.save()
    with pytest.raises(ValueError):
        RetencionTurnoCBU.objects.get(pk=ret['id']).delete()


def test_admin_de_pagos_y_retenciones_solo_lectura():
    from django.contrib import admin
    from django.test import RequestFactory

    req = RequestFactory().get('/')
    req.user = get_user_model().objects.create_superuser('root-m05', 'r@example.invalid', 'x')
    for modelo in (PagoReservaTurno, RetencionTurnoCBU):
        ma = admin.site._registry[modelo]
        assert not ma.has_add_permission(req) and not ma.has_change_permission(req)
        assert not ma.has_delete_permission(req)
