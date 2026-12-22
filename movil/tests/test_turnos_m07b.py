"""TURNOS-M07b: payload de avisos de pago e insistencia a verificadores.

Datos ficticios (CBU generado con verificadores válidos, no es una cuenta real).
Relojes controlados y transporte simulado: ninguna prueba sale a red (``requests``
queda bloqueado por un fixture autouse).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction

from medicos.models import Especialidad, Medico
from movil import alertas_pagos as ap
from movil.models import (
    AccionRetencion,
    AsignacionSecretariaMedico,
    ComprobanteRetencion,
    ConfiguracionConsultaOnline,
    DispositivoPush,
    InsistenciaRevisionCBU,
    PagoReservaTurno,
    RetencionTurnoCBU,
    SesionMovil,
)
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db

TZ = ZoneInfo('America/Argentina/Buenos_Aires')
TITULAR = 'Titular Ficticio M07b'
MOTIVO = 'Motivo reservado XYZ'
IMPORTE = Decimal('12345.67')
EN_REVISION = RetencionTurnoCBU.Estado.EN_REVISION
CLAVES = {'institucion', 'tipo', 'reserva_id'}


def _cbu(prefijo7: str, cuenta13: str) -> str:
    def dv(digs, pesos):
        return str((10 - sum(int(d) * p for d, p in zip(digs, pesos)) % 10) % 10)

    return prefijo7 + dv(prefijo7, (7, 1, 3, 9, 7, 1, 3)) + cuenta13 + dv(
        cuenta13, (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3)
    )


CBU = _cbu('0000003', '1000000000077')
_SEQ = {'n': 0, 'dni': 0}


def _t(dia, hh, mm=0, ss=0):
    return datetime(2026, 12, dia, hh, mm, ss, tzinfo=TZ)


# ------------------------------------------------------------------ fixtures

@pytest.fixture(autouse=True)
def sin_red(monkeypatch, settings):
    def prohibido(*a, **k):
        raise AssertionError('Salida a red prohibida en pruebas M07b')

    monkeypatch.setattr(requests, 'post', prohibido)
    monkeypatch.setattr(requests, 'get', prohibido)
    monkeypatch.setattr(requests.Session, 'request', prohibido)
    settings.MOBILE_INSTITUTION_CODE = 'ICPL'
    settings.MOBILE_PUSH_ENABLED = False


class _Enviados(list):
    estado: dict


@pytest.fixture
def canal(monkeypatch):
    enviados = _Enviados()
    estado = {'fallar': False}

    def fake(user_ids, *, title, body, data):
        if estado['fallar']:
            raise requests.ConnectionError('canal caído')
        enviados.append({'users': sorted(user_ids), 'title': title, 'body': body, 'data': data})
        return len(user_ids)

    monkeypatch.setattr(ap, '_transporte', fake)
    enviados.estado = estado
    return enviados


def _user(username, rol, **extra):
    return get_user_model().objects.create_user(
        username=username, password='test-password', rol=rol, **extra,
    )


def _entorno(tag, *, ubicacion='CEHTA', config=True):
    u = _user(f'doc7b-{tag}', 'medico')
    m = Medico.objects.create(
        user=u, nombre='Doc', apellido=tag, matricula=f'M07B-{tag}',
        especialidad=Especialidad.objects.create(nombre=f'Esp 7b {tag}'),
    )
    rec = Recurso.objects.create(
        nombre=f'Cons 7b {tag}', ubicacion=ubicacion, tipo_recurso='CONSULTORIO', activo=True,
    )
    pu = _user(f'pac7b-{tag}', 'paciente')
    _SEQ['dni'] += 1
    p = Paciente.objects.create(
        user=pu, nombre='Pacientenombre', apellido='Pacienteapellido', dni=f'47{_SEQ["dni"]:06d}',
        obra_social=os_ref('PARTICULAR'),
    )
    if config:
        ConfiguracionConsultaOnline.objects.create(
            medico=m, habilitada=True, todos_los_dias=True, importe_particular=IMPORTE,
            cbu=CBU, cbu_titular=TITULAR,
        )
    return {'user': u, 'medico': m, 'recurso': rec, 'pac_user': pu, 'paciente': p}


def _retencion(env, *, estado=EN_REVISION):
    _SEQ['n'] += 1
    n = _SEQ['n']
    inicio = _t(30, 9) + timedelta(minutes=20 * n)
    return RetencionTurnoCBU.objects.create(
        paciente=env['paciente'], medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=inicio, fecha_hora_fin=inicio + timedelta(minutes=20),
        importe=IMPORTE, origen_precio='PARTICULAR', cbu=CBU, cbu_titular=TITULAR,
        destino_hash='d' * 64, politica_version='M07b-test', condiciones_hash='c' * 64,
        condiciones_aceptadas_en=_t(21, 8), cotizacion_hash=f'{n:064d}', estado=estado,
        creado_en=_t(21, 8), vence_en=_t(21, 10), motivo=MOTIVO,
    )


def _cargar(ret, momento):
    v = (ComprobanteRetencion.objects.filter(retencion=ret).count()) + 1
    c = ComprobanteRetencion.objects.create(
        retencion=ret, version=v, contenido=b'img', formato='PNG', ancho=1, alto=1,
        tamano=3, sha256='0' * 64,
    )
    ComprobanteRetencion.objects.filter(pk=c.pk).update(creado_en=momento)
    return v


def _secretaria(username, medico, *, sedes=None, rol='secretaria', asignar=True, activa=True):
    u = _user(username, rol, sedes=sedes or [])
    if asignar:
        AsignacionSecretariaMedico.objects.create(medico=medico, secretaria=u, activo=activa)
    return u


def _insistir(ahora, **kw):
    return ap.insistir_revisiones_pendientes(ahora=ahora, **kw)


def _sin_sensibles(avisos, env, ret):
    texto = repr(avisos)
    for dato in (
        env['paciente'].nombre, env['paciente'].apellido, env['paciente'].dni,
        CBU, TITULAR, '12345', '12.345', MOTIVO, 'img', 'PNG', 'sha',
    ):
        assert dato not in texto, dato


# ============================================================ payload

def test_payload_minimo_en_todos_los_avisos_de_pago(canal, django_capture_on_commit_callbacks):
    env = _entorno('PAY')
    sec = _secretaria('sec7b-pay', env['medico'])
    ret = _retencion(env)
    _cargar(ret, _t(21, 9))

    with django_capture_on_commit_callbacks(execute=True):
        ap.programar_aviso_verificadores(ret.pk)
    for estado, tipo in (('CORRECCION', 'correccion'), ('DESCARTADA', 'descartada')):
        RetencionTurnoCBU.objects.filter(pk=ret.pk).update(estado=estado)
        with django_capture_on_commit_callbacks(execute=True):
            ap.programar_aviso_paciente(ret.pk, tipo)

    ret2 = _retencion(env)
    _confirmar(env, ret2)
    with django_capture_on_commit_callbacks(execute=True):
        ap.programar_aviso_paciente(ret2.pk, 'confirmada')

    ret3 = _retencion(env)
    _cargar(ret3, _t(21, 9))
    assert _insistir(_t(21, 13)) == 1

    tipos = [a['data']['tipo'] for a in canal]
    assert tipos == [
        'reserva_cbu_nuevo_comprobante', 'reserva_cbu_correccion', 'reserva_cbu_descartada',
        'reserva_cbu_confirmada', 'reserva_cbu_revision_pendiente',
    ]
    for aviso in canal:
        assert set(aviso['data']) == CLAVES
        assert aviso['data']['institucion'] == 'ICPL'
    assert canal[0]['data']['reserva_id'] == ret.pk
    assert canal[3]['data']['reserva_id'] == ret2.pk
    assert canal[4] == {
        'users': sorted([env['user'].pk, sec.pk]),
        'title': 'SYNESIS · comprobante pendiente',
        'body': 'Hay un comprobante de transferencia esperando revisión en la app.',
        'data': {'institucion': 'ICPL', 'tipo': 'reserva_cbu_revision_pendiente', 'reserva_id': ret3.pk},
    }
    assert canal[1]['users'] == [env['pac_user'].pk]
    _sin_sensibles(canal, env, ret)


def _confirmar(env, ret):
    turno = Turno.objects.create(
        paciente=env['paciente'], medico=env['medico'], recurso=env['recurso'],
        fecha_hora_inicio=ret.fecha_hora_inicio, fecha_hora_fin=ret.fecha_hora_fin,
    )
    pago = PagoReservaTurno.objects.create(
        paciente=env['paciente'], turno=turno, tipo=PagoReservaTurno.Tipo.CONSULTA,
        estado=PagoReservaTurno.Estado.PAGADO,
    )
    RetencionTurnoCBU.objects.filter(pk=ret.pk).update(
        estado='CONFIRMADA', turno=turno, pago=pago,
    )


def test_rollback_no_produce_avisos(canal, django_capture_on_commit_callbacks):
    env = _entorno('RB')
    ret = _retencion(env)
    _cargar(ret, _t(21, 9))
    with django_capture_on_commit_callbacks(execute=True):
        try:
            with transaction.atomic():
                ap.programar_aviso_verificadores(ret.pk)
                ap.programar_aviso_paciente(ret.pk, 'correccion')
                raise RuntimeError('rollback')
        except RuntimeError:
            pass
    assert canal == []


# ============================================================ plazos

def test_intervalo_cuatro_horas_desde_carga_y_entre_avisos(canal):
    env = _entorno('INT')
    ret = _retencion(env)
    _cargar(ret, _t(21, 9))

    assert _insistir(_t(21, 12, 59)) == 0
    assert _insistir(_t(21, 13)) == 1
    assert _insistir(_t(21, 13)) == 0           # repetida con el mismo reloj
    assert _insistir(_t(21, 13, 5)) == 0
    assert _insistir(_t(21, 16, 59)) == 0
    assert _insistir(_t(21, 17)) == 1
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    assert ins.avisos == 2 and ins.comprobante_version == 1 and ins.fallos == 0
    assert len(canal) == 2


def test_solo_horario_diurno_argentino(canal):
    env = _entorno('DIA')
    assert ap.en_horario_insistencia(_t(21, 8)) and ap.en_horario_insistencia(_t(21, 19, 59))
    assert not ap.en_horario_insistencia(_t(21, 7, 59)) and not ap.en_horario_insistencia(_t(21, 20))
    ret = _retencion(env)
    _cargar(ret, _t(21, 17))                      # vence 21:00, fuera de horario
    assert _insistir(_t(21, 21)) == 0
    assert _insistir(_t(22, 3)) == 0
    assert _insistir(_t(22, 7, 59)) == 0
    assert not InsistenciaRevisionCBU.objects.exists()
    assert _insistir(_t(22, 8)) == 1
    assert [a['data']['reserva_id'] for a in canal] == [ret.pk]
    # El reloj del servidor en UTC no cambia la ventana: 11:00 UTC = 08:00 ART.
    assert ap.en_horario_insistencia(datetime(2026, 12, 22, 11, 0, tzinfo=ZoneInfo('UTC')))
    assert not ap.en_horario_insistencia(datetime(2026, 12, 22, 10, 59, tzinfo=ZoneInfo('UTC')))


def test_carga_nueva_reinicia_el_plazo(canal):
    env = _entorno('NEW')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    assert _insistir(_t(21, 12)) == 1
    _cargar(ret, _t(21, 13))                      # el paciente recarga (versión 2)
    assert _insistir(_t(21, 16)) == 0             # 4 h desde el aviso, pero no desde la carga
    assert _insistir(_t(21, 16, 59)) == 0
    assert _insistir(_t(21, 17)) == 1
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    assert ins.comprobante_version == 2 and ins.avisos == 1


@pytest.mark.parametrize('estado', ['CORRECCION', 'CONFIRMADA', 'DESCARTADA', 'PENDIENTE_COMPROBANTE'])
def test_se_detiene_fuera_de_revision(canal, estado):
    env = _entorno(f'ST{estado[:4]}')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    assert _insistir(_t(21, 12)) == 1
    if estado == 'CONFIRMADA':
        _confirmar(env, ret)
    else:
        RetencionTurnoCBU.objects.filter(pk=ret.pk).update(estado=estado)
    for dia in (21, 22, 23):
        for hh in (8, 12, 16, 19):
            _insistir(_t(dia, hh))
    assert len(canal) == 1
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).estado == estado


def test_resuelta_entre_preparar_y_enviar_no_sale(canal, monkeypatch):
    env = _entorno('RACE')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    real = ap.verificadores_user_ids

    def resolver_en_el_medio(retencion):
        RetencionTurnoCBU.objects.filter(pk=retencion.pk).update(estado='DESCARTADA')
        return real(retencion)

    monkeypatch.setattr(ap, 'verificadores_user_ids', resolver_en_el_medio)
    assert _insistir(_t(21, 12)) == 0
    assert canal == []


def test_carga_entre_preparar_y_enviar_no_sale(canal, monkeypatch):
    env = _entorno('RACE2')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    real = ap.verificadores_user_ids

    def recargar_en_el_medio(retencion):
        _cargar(retencion, _t(21, 11, 59))
        return real(retencion)

    monkeypatch.setattr(ap, 'verificadores_user_ids', recargar_en_el_medio)
    assert _insistir(_t(21, 12)) == 0
    monkeypatch.setattr(ap, 'verificadores_user_ids', real)
    assert _insistir(_t(21, 15, 58)) == 0
    assert _insistir(_t(21, 15, 59)) == 1         # 4 h desde la recarga


# ============================================================ destinatarios

def test_destinatarios_releidos_rol_sede_y_asignacion(canal):
    env = _entorno('DEST', ubicacion='CEHTA')
    ok = _secretaria('sec7b-ok', env['medico'], sedes=['CEHTA'])
    _secretaria('sec7b-otra-sede', env['medico'], sedes=['ICPL'])
    _secretaria('sec7b-sin-asig', env['medico'], asignar=False)
    _secretaria('sec7b-baja', env['medico'], activa=False)
    _secretaria('sec7b-lab', env['medico'], rol='secretaria_lab')
    inactiva = _secretaria('sec7b-inact', env['medico'])
    get_user_model().objects.filter(pk=inactiva.pk).update(is_active=False)
    otro = _entorno('DEST2')
    _secretaria('sec7b-otro-med', otro['medico'])
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))

    assert _insistir(_t(21, 12)) == 1
    assert canal[-1]['users'] == sorted([env['user'].pk, ok.pk])

    # Pierden elegibilidad: médico inactivo y asignación dada de baja.
    get_user_model().objects.filter(pk=env['user'].pk).update(is_active=False)
    AsignacionSecretariaMedico.objects.filter(secretaria=ok).update(activo=False)
    assert _insistir(_t(21, 16)) == 0
    assert len(canal) == 1
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    assert ins.avisos == 1 and ins.no_antes_de == _t(21, 20)
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).estado == EN_REVISION


def test_transporte_real_solo_dispositivos_con_sesion_vigente_y_sin_tokens_en_logs(
    monkeypatch, settings, caplog,
):
    from django.utils import timezone

    settings.MOBILE_PUSH_ENABLED = True
    env = _entorno('TOK')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    u = env['user']
    futuro = timezone.now() + timedelta(days=5)
    pasado = timezone.now() - timedelta(minutes=1)
    s_ok = SesionMovil.objects.create(user=u, token_hash='h1' * 32, expira_en=futuro)
    s_rev = SesionMovil.objects.create(user=u, token_hash='h2' * 32, expira_en=futuro, revocada=True)
    s_venc = SesionMovil.objects.create(user=u, token_hash='h3' * 32, expira_en=pasado)
    DispositivoPush.objects.create(sesion=s_ok, token='ExponentPushToken[ok-7b]', plataforma='android')
    DispositivoPush.objects.create(sesion=s_ok, token='ExponentPushToken[off-7b]', plataforma='ios', activo=False)
    DispositivoPush.objects.create(sesion=s_rev, token='ExponentPushToken[rev-7b]', plataforma='android')
    DispositivoPush.objects.create(sesion=s_venc, token='ExponentPushToken[venc-7b]', plataforma='android')
    pac_s = SesionMovil.objects.create(user=env['pac_user'], token_hash='h4' * 32, expira_en=futuro)
    DispositivoPush.objects.create(sesion=pac_s, token='ExponentPushToken[pac-7b]', plataforma='android')

    llamadas = []

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {'data': [{'status': 'ok'}]}

    def fake_post(url, json=None, timeout=None, headers=None, **kw):
        llamadas.append({'url': url, 'json': json, 'timeout': timeout, 'headers': headers})
        return Resp()

    settings.EXPO_ACCESS_TOKEN = ''
    monkeypatch.setattr(requests, 'post', fake_post)
    with caplog.at_level(logging.DEBUG):
        assert _insistir(_t(21, 12)) == 1
    assert len(llamadas) == 1 and llamadas[0]['timeout'] == 8
    assert llamadas[0]['headers'] == {'Content-Type': 'application/json', 'Accept': 'application/json'}
    mensajes = llamadas[0]['json']
    assert [m['to'] for m in mensajes] == ['ExponentPushToken[ok-7b]']
    assert mensajes[0]['data'] == {
        'institucion': 'ICPL', 'tipo': 'reserva_cbu_revision_pendiente', 'reserva_id': ret.pk,
    }

    # Revocación: sin sesión vigente no hay destinatario efectivo y no cuenta como aviso.
    SesionMovil.objects.filter(pk=s_ok.pk).update(revocada=True)
    monkeypatch.setattr(requests, 'post', lambda *a, **k: (_ for _ in ()).throw(AssertionError('red')))
    assert _insistir(_t(21, 16)) == 0
    assert InsistenciaRevisionCBU.objects.get(retencion=ret).avisos == 1
    assert 'ExponentPushToken' not in caplog.text


def _transporte_capturado(monkeypatch, settings):
    """Dispositivo vigente + POST simulado que registra url y cabeceras."""
    from django.utils import timezone

    settings.MOBILE_PUSH_ENABLED = True
    env = _entorno('HDR')
    s = SesionMovil.objects.create(
        user=env['user'], token_hash='h5' * 32, expira_en=timezone.now() + timedelta(days=5),
    )
    DispositivoPush.objects.create(sesion=s, token='ExponentPushToken[hdr-7b]', plataforma='android')
    llamadas = []

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {'data': [{'status': 'ok'}]}

    def fake_post(url, json=None, timeout=None, headers=None, **kw):
        llamadas.append({'url': url, 'headers': headers, 'timeout': timeout})
        return Resp()

    monkeypatch.setattr(requests, 'post', fake_post)
    return env, llamadas


EXPO_TOKEN_FICTICIO = 'expo-token-ficticio-m07c'


def test_transporte_usa_token_expo_opcional_sin_exponerlo(monkeypatch, settings, caplog):
    settings.EXPO_ACCESS_TOKEN = EXPO_TOKEN_FICTICIO
    env, llamadas = _transporte_capturado(monkeypatch, settings)
    with caplog.at_level(logging.DEBUG):
        n = ap._transporte([env['user'].pk], title='t', body='b', data=ap._data('revision_pendiente', 1))
    assert n == 1 and len(llamadas) == 1
    assert llamadas[0]['url'] == ap.EXPO_SEND and llamadas[0]['timeout'] == 8
    assert llamadas[0]['headers'] == {
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'Authorization': f'Bearer {EXPO_TOKEN_FICTICIO}',
    }
    assert EXPO_TOKEN_FICTICIO not in caplog.text


def test_transporte_sin_token_expo_no_manda_authorization(monkeypatch, settings):
    settings.EXPO_ACCESS_TOKEN = ''
    env, llamadas = _transporte_capturado(monkeypatch, settings)
    assert ap._transporte([env['user'].pk], title='t', body='b', data=ap._data('revision_pendiente', 1)) == 1
    assert len(llamadas) == 1 and 'Authorization' not in llamadas[0]['headers']


def test_transporte_con_flag_apagado_no_sale_aunque_haya_token(monkeypatch, settings):
    settings.EXPO_ACCESS_TOKEN = EXPO_TOKEN_FICTICIO
    env, llamadas = _transporte_capturado(monkeypatch, settings)
    settings.MOBILE_PUSH_ENABLED = False
    assert ap._transporte([env['user'].pk], title='t', body='b', data={}) == 0
    assert llamadas == []


def test_fallo_con_token_expo_no_lo_registra(monkeypatch, settings, caplog):
    settings.EXPO_ACCESS_TOKEN = EXPO_TOKEN_FICTICIO
    env, _ = _transporte_capturado(monkeypatch, settings)

    def roto(url, headers=None, **kw):
        raise RuntimeError(f'fallo {headers}')

    monkeypatch.setattr(requests, 'post', roto)
    with caplog.at_level(logging.DEBUG):
        ap._enviar_seguro([env['user'].pk], title='t', body='b', data=ap._data('revision_pendiente', 1))
    assert 'RuntimeError' in caplog.text
    assert EXPO_TOKEN_FICTICIO not in caplog.text


# ============================================================ reintentos y lote

def test_fallo_del_canal_reintenta_con_espera_sin_datos_en_logs(canal, caplog):
    env = _entorno('FAIL')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    canal.estado['fallar'] = True
    with caplog.at_level(logging.WARNING):
        assert _insistir(_t(21, 12)) == 0
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    assert ins.fallos == 1 and ins.no_antes_de == _t(21, 12, 30) and ins.avisos == 0
    assert _insistir(_t(21, 12, 29)) == 0
    assert _insistir(_t(21, 12, 30)) == 0
    ins.refresh_from_db()
    assert ins.fallos == 2 and ins.no_antes_de == _t(21, 13, 30)
    canal.estado['fallar'] = False
    assert _insistir(_t(21, 13, 30)) == 1
    ins.refresh_from_db()
    assert ins.fallos == 0 and ins.avisos == 1 and ins.ultimo_aviso_en == _t(21, 13, 30)
    assert CBU not in caplog.text and env['paciente'].apellido not in caplog.text
    assert 'canal caído' not in caplog.text


def test_espera_de_reintento_acotada_sin_desborde():
    minutos = [ap.espera_reintento(n) / timedelta(minutes=1) for n in (1, 2, 3, 4, 5, 37, 32767, 10**9)]
    assert minutos == [30, 60, 120, 240, 240, 240, 240, 240]


@pytest.mark.parametrize('previos', [36, 32766, 32767])
def test_fallos_acumulados_saturan_y_luego_se_recupera(canal, previos):
    env = _entorno(f'SAT{previos}')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    InsistenciaRevisionCBU.objects.create(
        retencion=ret, comprobante_version=1, fallos=previos, avisos=32767,
    )
    canal.estado['fallar'] = True
    assert _insistir(_t(21, 12)) == 0
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    # Reintento a 240 min (no al reclamo de 15 min por una excepción interna).
    assert ins.fallos == min(previos + 1, 32767) and ins.no_antes_de == _t(21, 16)
    canal.estado['fallar'] = False
    assert _insistir(_t(21, 15, 59)) == 0
    assert _insistir(_t(21, 16)) == 1
    ins.refresh_from_db()
    assert ins.fallos == 0 and ins.avisos == 32767 and ins.ultimo_aviso_en == _t(21, 16)
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).estado == EN_REVISION


def test_lote_lento_no_envia_pasadas_las_20(canal, monkeypatch):
    env = _entorno('LATE')
    rets = [_retencion(env) for _ in range(3)]
    for i, r in enumerate(rets):
        _cargar(r, _t(21, 15, i))
    reloj = {'ahora': _t(21, 19, 59, 59)}
    monkeypatch.setattr(ap.timezone, 'now', lambda: reloj['ahora'])
    real = ap._transporte

    def lento(user_ids, **kw):
        reloj['ahora'] = reloj['ahora'] + timedelta(seconds=1)  # cada envío tarda 1 s
        return real(user_ids, **kw)

    monkeypatch.setattr(ap, '_transporte', lento)
    assert ap.insistir_revisiones_pendientes() == 1
    assert [a['data']['reserva_id'] for a in canal] == [rets[0].pk]
    assert not InsistenciaRevisionCBU.objects.filter(retencion__in=rets[1:]).exists()
    assert set(RetencionTurnoCBU.objects.filter(pk__in=[r.pk for r in rets])
               .values_list('estado', flat=True)) == {EN_REVISION}


def test_fallo_de_aviso_registra_solo_el_tipo_de_excepcion(monkeypatch, caplog,
                                                          django_capture_on_commit_callbacks):
    env = _entorno('LOGX')
    ret = _retencion(env)
    _cargar(ret, _t(21, 9))
    secreto = 'ExponentPushToken[secreto-7b] Bearer abc123-credencial'

    def roto(user_ids, *, title, body, data):
        raise requests.HTTPError(secreto)

    monkeypatch.setattr(ap, '_transporte', roto)
    with caplog.at_level(logging.DEBUG, logger='movil.alertas_pagos'):
        with django_capture_on_commit_callbacks(execute=True):
            ap.programar_aviso_verificadores(ret.pk)
    assert 'HTTPError' in caplog.text and 'reserva_cbu_nuevo_comprobante' in caplog.text
    assert 'secreto' not in caplog.text and 'Bearer' not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


def test_lote_acotado_y_rotativo_sin_postergar_siempre_las_mismas(canal):
    env = _entorno('LOTE')
    rets = [_retencion(env) for _ in range(5)]
    for i, r in enumerate(rets):
        _cargar(r, _t(21, 8, i))
    assert _insistir(_t(21, 12, 10), limite=2) == 2
    assert _insistir(_t(21, 12, 15), limite=2) == 2
    assert _insistir(_t(21, 12, 20), limite=2) == 1
    ids = [a['data']['reserva_id'] for a in canal]
    assert sorted(ids) == sorted(r.pk for r in rets) and len(set(ids)) == 5
    # Sin destinatarios tampoco bloquea el lote: pasa al final y espera el intervalo.
    otro = _entorno('LOTE2')
    AsignacionSecretariaMedico.objects.filter(medico=otro['medico']).delete()
    get_user_model().objects.filter(pk=otro['user'].pk).update(is_active=False)
    huerfana = _retencion(otro)
    _cargar(huerfana, _t(21, 8))
    assert _insistir(_t(21, 12, 25), limite=1) == 0
    assert InsistenciaRevisionCBU.objects.get(retencion=huerfana).no_antes_de == _t(21, 16, 25)


def test_nunca_libera_ni_descarta_y_sigue_con_reservas_apagadas(canal, settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = False
    env = _entorno('KEEP')
    ConfiguracionConsultaOnline.objects.filter(medico=env['medico']).update(habilitada=False)
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    antes = RetencionTurnoCBU.objects.filter(pk=ret.pk).values().get()
    acciones = AccionRetencion.objects.filter(retencion=ret).count()
    for dia in range(21, 29):
        for hh in range(0, 24):
            _insistir(_t(dia, hh))
    despues = RetencionTurnoCBU.objects.filter(pk=ret.pk).values().get()
    assert despues == antes
    assert AccionRetencion.objects.filter(retencion=ret).count() == acciones
    # Por día: 12, 16 (20 queda fuera) y al otro día 08 → 3 avisos diarios, nunca de noche.
    ins = InsistenciaRevisionCBU.objects.get(retencion=ret)
    assert len(canal) == ins.avisos == 3 * 8 - 1   # el día 21 arranca a las 12
    assert RetencionTurnoCBU.objects.get(pk=ret.pk).estado == EN_REVISION


# ============================================================ comando

def test_comando_respeta_flag_y_no_sale_a_red(canal, settings, monkeypatch):
    env = _entorno('CMD')
    ret = _retencion(env)
    _cargar(ret, _t(21, 8))
    from movil.management.commands import recordatorios_turnos as cmd

    real = ap.insistir_revisiones_pendientes
    monkeypatch.setattr(cmd, 'insistir_revisiones_pendientes', lambda: real(ahora=_t(21, 12)))

    settings.MOBILE_PUSH_ENABLED = False
    call_command('recordatorios_turnos')
    assert canal == [] and not InsistenciaRevisionCBU.objects.exists()

    settings.MOBILE_PUSH_ENABLED = True
    monkeypatch.setattr(cmd, 'preparar_recordatorios', lambda: 0)
    monkeypatch.setattr(cmd, 'enviar_pendientes', lambda: 0)
    monkeypatch.setattr(cmd, 'consultar_recibos', lambda: 0)
    call_command('recordatorios_turnos')
    call_command('recordatorios_turnos')          # ejecución repetida: sin duplicar
    assert len(canal) == 1 and canal[0]['data']['reserva_id'] == ret.pk
