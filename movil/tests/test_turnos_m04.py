"""TURNOS-M04: configuración de consulta online del médico (app + API, sin cobro).

Datos ficticios: CBU generados con dígitos verificadores válidos, no corresponden a
cuentas reales.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from datetime import timezone as dt_tz
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from medicos.models import Especialidad, Medico
from movil.configuracion_consulta import (
    MOTIVO_ANTICIPACION,
    MOTIVO_DESHABILITADA,
    MOTIVO_DIA,
    MOTIVO_FECHA_INVALIDA,
    MOTIVO_NO_CONFIGURADA,
    ORIGEN_PARTICULAR,
    ORIGEN_REGLA_OBRA,
    ORIGEN_REGLA_PLAN,
    ZONA_BA,
    evaluar_condiciones,
    resolver_precio,
    secretarias_destinatarias,
)
from movil.models import (
    AsignacionSecretariaMedico,
    ConfiguracionConsultaOnline,
    ReglaCoberturaConsulta,
    cbu_valido,
)
from pacientes.models import ObraSocial, Paciente, PacienteAfiliacion
from pacientes.tests.os_helpers import os_ref

pytestmark = pytest.mark.django_db

URL = '/api/movil/configuracion-consultas/'
URL_OPC = '/api/movil/configuracion-consultas/opciones/'
TITULAR = 'Titular Ficticio Prueba'


def _cbu(prefijo7: str, cuenta13: str) -> str:
    """CBU ficticio con verificadores correctos."""
    def dv(digs, pesos):
        return str((10 - sum(int(d) * p for d, p in zip(digs, pesos)) % 10) % 10)

    b1 = prefijo7 + dv(prefijo7, (7, 1, 3, 9, 7, 1, 3))
    b2 = cuenta13 + dv(cuenta13, (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3))
    return b1 + b2


CBU_OK = _cbu('0000003', '1000000000001')
CBU_OK_2 = _cbu('0000007', '9000000000009')


def _cbu_malo(cbu):
    return cbu[:-1] + str((int(cbu[-1]) + 1) % 10)


# ------------------------------------------------------------------ fixtures

def _user(username, rol, **extra):
    return get_user_model().objects.create_user(
        username=username, password='test-password', rol=rol, **extra,
    )


def _medico(username, *, sedes=None):
    u = _user(username, 'medico')
    m = Medico.objects.create(
        user=u, nombre='Doc', apellido=username, matricula=f'M04-{username}',
        especialidad=Especialidad.objects.create(nombre=f'Esp {username}'), sedes=sedes or [],
    )
    return u, m


def _movil(username):
    cache.clear()
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': username, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c


def _paciente(dni, *, obra='PARTICULAR', afiliado='', plan=''):
    u = _user(dni, 'paciente')
    p = Paciente.objects.create(
        user=u, nombre='M04', apellido='Test', dni=dni, obra_social=os_ref(obra),
        numero_afiliado=afiliado or None, plan_obra_social=plan or '',
    )
    return u, p


def _payload(**over):
    base = {
        'version': 0,
        'habilitada': False,
        'todos_los_dias': True,
        'dias_semana': [],
        'importe_particular': '20000.00',
        # TURNOS-M06c: la app actual manda días hábiles (las horas quedan como legado).
        'anticipacion_minima_dias_habiles': 2,
        'cbu': CBU_OK,
        'cbu_titular': TITULAR,
        'reglas': [],
        'secretarias': [],
    }
    base.update(over)
    return base


def _put(c, **over):
    return c.put(URL, _payload(**over), format='json')


def _texto(r):
    return json.dumps(r.data, default=str)


# ------------------------------------------------------------------ CBU / modelo

def test_cbu_ficticio_valida_verificadores():
    assert cbu_valido(CBU_OK)
    assert cbu_valido(CBU_OK_2)
    assert not cbu_valido(_cbu_malo(CBU_OK))
    assert not cbu_valido(CBU_OK[:-1])
    assert not cbu_valido('a' * 22)
    assert not cbu_valido('')


@pytest.mark.parametrize('raro', [
    '0' * 22,                      # todo en cero (verificadores «cuadran»)
    '٠' * 22,                 # cero arábigo-índico
    '²' * 22,                 # superíndice ² (antes lanzaba ValueError)
    '０' * 22,                 # cero de ancho completo
    None, 12345, b'0' * 22,
])
def test_cbu_valido_rechaza_no_ascii_y_ceros_sin_excepcion(raro):
    assert cbu_valido(raro) is False


def test_cbu_valido_rechaza_bloque_completo_en_cero():
    bloque2 = CBU_OK[8:]
    assert cbu_valido('0' * 8 + bloque2) is False      # bloque 1 (banco/sucursal) en cero
    assert cbu_valido(CBU_OK[:8] + '0' * 14) is False  # bloque 2 (cuenta) en cero
    # Los CBU ficticios de los tests tienen bloques no nulos y siguen siendo válidos.
    assert CBU_OK[:8] != '0' * 8 and CBU_OK[8:] != '0' * 14
    assert cbu_valido(CBU_OK) and cbu_valido(CBU_OK_2)


def test_modelo_deshabilitado_por_defecto_y_validaciones():
    _, m = _medico('mod1')
    cfg = ConfiguracionConsultaOnline.objects.create(medico=m)
    assert cfg.habilitada is False
    assert cfg.todos_los_dias is True
    assert set(cfg.dias_efectivos()) == {0, 1, 2, 3, 4, 5, 6}
    assert CBU_OK not in str(cfg)

    cfg.habilitada = True
    with pytest.raises(ValidationError):
        cfg.full_clean()  # sin importe ni cuenta
    cfg.importe_particular = Decimal('1000')
    cfg.cbu = CBU_OK
    with pytest.raises(ValidationError):
        cfg.full_clean()  # CBU sin titular
    cfg.cbu_titular = TITULAR
    cfg.full_clean()
    cfg.todos_los_dias = False
    cfg.dias_semana = []
    with pytest.raises(ValidationError):
        cfg.full_clean()
    cfg.dias_semana = [1, 1]
    with pytest.raises(ValidationError):
        cfg.full_clean()
    cfg.dias_semana = [7]
    with pytest.raises(ValidationError):
        cfg.full_clean()
    cfg.dias_semana = [0, 2]
    cfg.full_clean()
    assert set(cfg.dias_efectivos()) == {0, 2}


# ------------------------------------------------------------------ roles y acceso

def test_sin_autenticacion_rechazado():
    assert APIClient().get(URL).status_code in (401, 403)
    assert APIClient().put(URL, _payload(), format='json').status_code in (401, 403)


@pytest.mark.parametrize('rol', ['paciente', 'secretaria', 'secretaria_lab', 'laboratorio'])
def test_roles_no_medico_rechazados(rol):
    if rol == 'paciente':
        _paciente('M04R-PAC')
        username = 'M04R-PAC'
    else:
        username = f'm04r-{rol}'
        _user(username, rol, is_staff=True)
    c = _movil(username)
    for r in (c.get(URL), c.get(URL_OPC), _put(c)):
        assert r.status_code == 403, r.data
    assert not ConfiguracionConsultaOnline.objects.exists()


def test_medico_sin_ficha_rechazado():
    _user('medsinficha', 'medico')
    c = _movil('medsinficha')
    assert c.get(URL).status_code == 403
    assert _put(c).status_code == 403


def test_sesion_web_no_sirve_para_api_movil():
    _medico('webonly')
    c = APIClient()
    assert c.login(username='webonly', password='test-password')
    # AutenticacionMovil exclusiva: la sesión web no autentica este endpoint.
    assert c.get(URL).status_code in (401, 403)
    assert c.put(URL, _payload(), format='json').status_code in (401, 403)
    assert not ConfiguracionConsultaOnline.objects.exists()


def test_get_sin_configuracion_devuelve_valores_por_defecto():
    _medico('get0')
    r = _movil('get0').get(URL)
    assert r.status_code == 200
    assert r.data['version'] == 0
    assert r.data['habilitada'] is False
    assert r.data['piloto_global_activo'] is False
    assert r.data['reglas'] == [] and r.data['secretarias'] == []


def test_no_acepta_medico_del_cliente():
    _, m1 = _medico('own1')
    _, m2 = _medico('own2')
    c = _movil('own1')
    r = c.put(URL, {**_payload(), 'medico_id': m2.pk}, format='json')
    assert r.status_code == 400
    assert not ConfiguracionConsultaOnline.objects.exists()
    # Sin la clave extra se guarda solo para el médico de la sesión.
    r = _put(c)
    assert r.status_code == 200, r.data
    assert ConfiguracionConsultaOnline.objects.filter(medico=m1).exists()
    assert not ConfiguracionConsultaOnline.objects.filter(medico=m2).exists()


def test_medico_ajeno_no_ve_cuenta_de_otro():
    _medico('dueno')
    _medico('ajeno')
    assert _put(_movil('dueno')).status_code == 200
    r = _movil('ajeno').get(URL)
    assert r.status_code == 200
    assert r.data['version'] == 0
    assert CBU_OK not in _texto(r) and TITULAR not in _texto(r)


# ------------------------------------------------------------------ validaciones / atomicidad

@pytest.mark.parametrize('over', [
    {'cbu': _cbu_malo(CBU_OK)},
    {'cbu': CBU_OK[:21]},
    {'cbu': 'ABC'},
    {'cbu': '0' * 22},
    {'cbu': '٠' * 22},
    {'cbu': '²' * 22},
    {'cbu': '0' * 8 + CBU_OK[8:]},
    {'cbu': CBU_OK, 'cbu_titular': ''},
    {'importe_particular': '0'},
    {'importe_particular': '-5'},
    {'anticipacion_minima_horas': -1},
    {'anticipacion_minima_horas': 2 ** 31},
    {'anticipacion_minima_dias_habiles': 1},
    {'anticipacion_minima_dias_habiles': 2 ** 31},
    {'todos_los_dias': False, 'dias_semana': []},
    {'todos_los_dias': False, 'dias_semana': [8]},
    {'todos_los_dias': False, 'dias_semana': [1, 1]},
    {'habilitada': True, 'importe_particular': None},
    {'habilitada': True, 'cbu': '', 'cbu_titular': ''},
])
def test_validaciones_rechazan_sin_guardar(over):
    _medico('val')
    c = _movil('val')
    r = _put(c, **over)
    assert r.status_code == 400, r.data
    assert not ConfiguracionConsultaOnline.objects.exists()
    texto = _texto(r)
    assert 'Traceback' not in texto and 'IntegrityError' not in texto
    assert 'ValueError' not in texto


def test_anticipacion_amplia_la_define_el_medico():
    # TURNOS-M06c: días hábiles (piso 2); solo un máximo técnico, sin tope de negocio corto.
    _medico('antic')
    r = _put(_movil('antic'), anticipacion_minima_dias_habiles=90)  # > 60 días
    assert r.status_code == 200, r.data
    assert ConfiguracionConsultaOnline.objects.get().anticipacion_minima_dias_habiles == 90


def test_respuestas_no_se_cachean():
    _medico('nocache')
    c = _movil('nocache')
    for r in (c.get(URL), _put(c), _put(c, version=0), c.get(URL_OPC)):
        assert 'no-store' in r['Cache-Control'], r.status_code


def test_ficha_reasignada_tras_permiso_no_guarda(monkeypatch):
    """Revalidación bajo atomic con el user_id autenticado: si la ficha deja de ser del
    usuario después del chequeo de permisos, no se guarda en el médico reasignado."""
    from movil import views_configuracion as vc

    u1, m = _medico('reasig1')
    u2 = _user('reasig2', 'medico')
    c = _movil('reasig1')
    m.user = u2
    m.save()
    monkeypatch.setattr(vc.MedicoConFicha, 'has_permission', lambda self, request, view: True)
    r = _put(c)
    assert r.status_code == 403
    assert not ConfiguracionConsultaOnline.objects.exists()
    assert CBU_OK not in _texto(r)


def test_multisesion_no_pisa_datos_mas_nuevos():
    _medico('multi')
    a, b = _movil('multi'), APIClient()
    r = a.post('/api/movil/login/', {'username': 'multi', 'password': 'test-password'}, format='json')
    b.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    assert a.get(URL).data['version'] == 0 and b.get(URL).data['version'] == 0
    assert _put(a, anticipacion_minima_dias_habiles=4).status_code == 200
    # La otra sesión todavía tiene la versión 0: no pisa lo guardado.
    r = _put(b, anticipacion_minima_dias_habiles=2)
    assert r.status_code == 409
    assert 'Recargá' in str(r.data['detail'])
    assert ConfiguracionConsultaOnline.objects.get().anticipacion_minima_dias_habiles == 4


def test_cbu_con_separadores_se_normaliza():
    _medico('sep')
    cbu_fmt = f'{CBU_OK[:8]} {CBU_OK[8:]}'
    r = _put(_movil('sep'), cbu=cbu_fmt)
    assert r.status_code == 200, r.data
    assert ConfiguracionConsultaOnline.objects.get().cbu == CBU_OK


def test_regla_invalida_no_guarda_nada_atomico():
    _, m = _medico('atom')
    osde = os_ref('OSDE')
    sec = _user('sec-atom', 'secretaria')
    c = _movil('atom')
    r = _put(c, reglas=[
        {'obra_social_id': osde.pk, 'plan': '', 'precio_especial': '30000.00'},  # > importe
    ], secretarias=[{'usuario_id': sec.pk}])
    assert r.status_code == 400
    assert 'reglas' in r.data
    assert not ConfiguracionConsultaOnline.objects.exists()
    assert not AsignacionSecretariaMedico.objects.exists()
    assert not ReglaCoberturaConsulta.objects.exists()


@pytest.mark.parametrize('regla', [
    {'plan': '', 'no_atiende': False, 'precio_especial': None},  # ni precio ni no_atiende
    {'plan': '', 'no_atiende': True, 'precio_especial': '100.00'},  # excluyentes
])
def test_regla_requiere_precio_o_no_atiende(regla):
    _medico('reg1')
    r = _put(_movil('reg1'), reglas=[{'obra_social_id': os_ref('OSDE').pk, **regla}])
    assert r.status_code == 400


def test_regla_particular_inactiva_o_duplicada_rechazada():
    _medico('reg2')
    c = _movil('reg2')
    part = os_ref('PARTICULAR')
    assert _put(c, reglas=[{'obra_social_id': part.pk, 'no_atiende': True}]).status_code == 400
    inactiva = ObraSocial.objects.create(codigo='M04INACT', nombre='Inactiva M04', activo=False)
    assert _put(c, reglas=[{'obra_social_id': inactiva.pk, 'no_atiende': True}]).status_code == 400
    osde = os_ref('OSDE')
    dup = [
        {'obra_social_id': osde.pk, 'plan': 'plan  210', 'no_atiende': True},
        {'obra_social_id': osde.pk, 'plan': 'PLAN 210', 'precio_especial': '100.00'},
    ]
    assert _put(c, reglas=dup).status_code == 400
    assert not ConfiguracionConsultaOnline.objects.exists()


def test_conflicto_de_version():
    _medico('ver')
    c = _movil('ver')
    r = _put(c)
    assert r.status_code == 200 and r.data['version'] == 1
    r = _put(c, version=1, anticipacion_minima_dias_habiles=4)
    assert r.status_code == 200 and r.data['version'] == 2
    r = _put(c, version=1, anticipacion_minima_dias_habiles=2)  # versión vieja
    assert r.status_code == 409
    assert ConfiguracionConsultaOnline.objects.get().anticipacion_minima_dias_habiles == 4
    r = _put(c, version=0)  # "crear" cuando ya existe
    assert r.status_code == 409


# ------------------------------------------------------------------ activación, día y anticipación

def _aware_ba(fecha, hh):
    return datetime(fecha.year, fecha.month, fecha.day, hh, 0, tzinfo=ZONA_BA)


def test_activacion_dias_y_anticipacion_por_el_medico():
    _, m = _medico('act')
    _, pac = _paciente('M04-ACT')
    ahora = datetime(2026, 12, 14, 10, 0, tzinfo=ZONA_BA)  # lunes
    martes = _aware_ba(ahora.date() + timedelta(days=1), 10)
    jueves = _aware_ba(ahora.date() + timedelta(days=3), 10)
    viernes = _aware_ba(ahora.date() + timedelta(days=4), 10)

    assert evaluar_condiciones(m, pac, jueves, ahora=ahora).motivo == MOTIVO_NO_CONFIGURADA
    c = _movil('act')
    assert _put(c).status_code == 200
    assert evaluar_condiciones(m, pac, jueves, ahora=ahora).motivo == MOTIVO_DESHABILITADA

    # TURNOS-M06c: 2 días hábiles completos (martes y miércoles) → desde el jueves.
    r = _put(c, version=1, habilitada=True, todos_los_dias=False, dias_semana=[3],
             anticipacion_minima_dias_habiles=2)
    assert r.status_code == 200, r.data
    assert r.data['dias_semana'] == [3]
    assert evaluar_condiciones(m, pac, viernes, ahora=ahora).motivo == MOTIVO_DIA
    ok = evaluar_condiciones(m, pac, jueves, ahora=ahora)
    assert ok.disponible and ok.precio.importe == Decimal('20000.00')
    assert ok.precio.modalidad == 'PARTICULAR'

    r = _put(c, version=2, habilitada=True, todos_los_dias=False, dias_semana=[3],
             anticipacion_minima_dias_habiles=3)
    assert r.status_code == 200
    assert evaluar_condiciones(m, pac, jueves, ahora=ahora).motivo == MOTIVO_ANTICIPACION

    r = _put(c, version=3, habilitada=True, todos_los_dias=True, dias_semana=[],
             anticipacion_minima_dias_habiles=2)
    assert r.status_code == 200
    assert evaluar_condiciones(m, pac, jueves, ahora=ahora).disponible
    assert evaluar_condiciones(m, pac, martes, ahora=ahora).motivo == MOTIVO_ANTICIPACION
    naive = datetime(2026, 12, 15, 10, 0)
    assert evaluar_condiciones(m, pac, naive, ahora=ahora).motivo == MOTIVO_FECHA_INVALIDA


def test_dia_se_evalua_en_hora_de_buenos_aires():
    _, m = _medico('tz')
    ConfiguracionConsultaOnline.objects.create(
        medico=m, habilitada=True, todos_los_dias=False, dias_semana=[1],  # martes
        importe_particular=Decimal('100'), anticipacion_minima_horas=0, cbu=CBU_OK, cbu_titular=TITULAR,
    )
    # Martes 22/12 23:30 en BA = miércoles 02:30 UTC (fuera del plazo de 2 días hábiles).
    inicio_utc = datetime(2026, 12, 23, 2, 30, tzinfo=dt_tz.utc)
    ahora = datetime(2026, 12, 14, 10, 0, tzinfo=ZONA_BA)
    assert evaluar_condiciones(m, None, inicio_utc, ahora=ahora).disponible


# ------------------------------------------------------------------ precio por cobertura

@pytest.fixture
def cfg_precios():
    _, m = _medico('precio')
    cfg = ConfiguracionConsultaOnline.objects.create(
        medico=m, habilitada=True, importe_particular=Decimal('20000.00'),
        anticipacion_minima_horas=0, cbu=CBU_OK, cbu_titular=TITULAR,
    )
    osde = os_ref('OSDE')
    ReglaCoberturaConsulta.objects.create(configuracion=cfg, obra_social=osde, plan='210',
                                          precio_especial=Decimal('12000.00'))
    ReglaCoberturaConsulta.objects.create(configuracion=cfg, obra_social=osde, plan='',
                                          precio_especial=Decimal('15000.00'))
    return cfg, osde


def test_precio_plan_exacto(cfg_precios):
    cfg, _ = cfg_precios
    _, p = _paciente('M04-P1', obra='OSDE', afiliado='111', plan=' 210 ')
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen, pr.modalidad) == (Decimal('12000.00'), ORIGEN_REGLA_PLAN, 'PARTICULAR')
    assert pr.cobertura_no_atendida is False


def test_precio_regla_general_de_la_obra(cfg_precios):
    cfg, _ = cfg_precios
    _, p = _paciente('M04-P2', obra='OSDE', afiliado='111', plan='310')
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen) == (Decimal('15000.00'), ORIGEN_REGLA_OBRA)
    assert pr.cobertura_no_atendida is False


@pytest.mark.parametrize('kwargs', [
    {},  # PARTICULAR
    {'obra': 'OSDE', 'afiliado': '', 'plan': '210'},  # sin afiliado válido
])
def test_precio_sin_afiliacion_valida_es_particular(cfg_precios, kwargs):
    cfg, _ = cfg_precios
    _, p = _paciente('M04-P3', **kwargs)
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen) == (Decimal('20000.00'), ORIGEN_PARTICULAR)


def test_precio_usa_afiliacion_principal_sobre_ficha(cfg_precios):
    cfg, osde = cfg_precios
    _, p = _paciente('M04-P4')  # ficha PARTICULAR
    PacienteAfiliacion.objects.create(paciente=p, obra_social=osde, numero_afiliado='9',
                                      plan='210', es_principal=True)
    assert resolver_precio(cfg, p).origen == ORIGEN_REGLA_PLAN
    # Afiliaciones activas sin principal: no se infiere cobertura.
    PacienteAfiliacion.objects.filter(paciente=p).update(es_principal=False)
    assert resolver_precio(cfg, p).origen == ORIGEN_PARTICULAR


def test_afiliaciones_solo_inactivas_no_usan_espejo_de_ficha(cfg_precios):
    """Con afiliaciones históricas inactivas no hay precio especial aunque la ficha
    (espejo) diga OSDE: el espejo solo cuenta si jamás hubo afiliaciones."""
    cfg, osde = cfg_precios
    _, p = _paciente('M04-P4B', obra='OSDE', afiliado='77', plan='210')
    assert resolver_precio(cfg, p).origen == ORIGEN_REGLA_PLAN  # sin afiliaciones: espejo
    PacienteAfiliacion.objects.create(paciente=p, obra_social=osde, numero_afiliado='77',
                                      plan='210', es_principal=True, activo=False)
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen) == (Decimal('20000.00'), ORIGEN_PARTICULAR)


def test_precio_obra_inactiva_es_particular(cfg_precios):
    cfg, osde = cfg_precios
    _, p = _paciente('M04-P5', obra='OSDE', afiliado='1', plan='210')
    ObraSocial.objects.filter(pk=osde.pk).update(activo=False)
    p.refresh_from_db()
    assert resolver_precio(cfg, p).origen == ORIGEN_PARTICULAR


def test_precio_especial_mayor_al_general_vigente_usa_particular(cfg_precios):
    cfg, _ = cfg_precios
    cfg.importe_particular = Decimal('10000.00')
    cfg.save()
    _, p = _paciente('M04-P6', obra='OSDE', afiliado='1', plan='210')
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen) == (Decimal('10000.00'), ORIGEN_PARTICULAR)


def test_no_atiende_sin_precio_es_particular():
    _, m = _medico('noat')
    cfg = ConfiguracionConsultaOnline.objects.create(medico=m, importe_particular=Decimal('5000'))
    osde = os_ref('OSDE')
    ReglaCoberturaConsulta.objects.create(configuracion=cfg, obra_social=osde, no_atiende=True)
    _, p = _paciente('M04-P7', obra='OSDE', afiliado='1', plan='x')
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen, pr.cobertura_no_atendida) == (Decimal('5000'), ORIGEN_PARTICULAR, True)


def test_no_atiende_plan_permite_particular_sin_descuento(cfg_precios):
    """No atiende el plan: se permite igual a tarifa particular, aunque la obra tenga
    precio especial general (sin descuento automático; no se factura a la obra)."""
    cfg, osde = cfg_precios
    ReglaCoberturaConsulta.objects.create(configuracion=cfg, obra_social=osde, plan='410', no_atiende=True)
    _, p = _paciente('M04-P7B', obra='OSDE', afiliado='1', plan='410')
    pr = resolver_precio(cfg, p)
    assert (pr.importe, pr.origen, pr.cobertura_no_atendida) == (Decimal('20000.00'), ORIGEN_PARTICULAR, True)
    assert pr.modalidad == 'PARTICULAR'


def test_db_impide_no_atiende_con_precio():
    from django.db import IntegrityError, transaction

    _, m = _medico('noatdb')
    cfg = ConfiguracionConsultaOnline.objects.create(medico=m, importe_particular=Decimal('5000'))
    with pytest.raises(IntegrityError), transaction.atomic():
        ReglaCoberturaConsulta.objects.create(configuracion=cfg, obra_social=os_ref('OSDE'),
                                              no_atiende=True, precio_especial=Decimal('100'))


def test_resolver_precio_no_modifica_paciente(cfg_precios):
    cfg, _ = cfg_precios
    _, p = _paciente('M04-P8', obra='OSDE', afiliado='1', plan='210')
    antes = Paciente.objects.filter(pk=p.pk).values().get()
    resolver_precio(cfg, p)
    assert Paciente.objects.filter(pk=p.pk).values().get() == antes


def test_reglas_por_api_alta_cambio_y_baja_logica():
    _medico('rapi')
    c = _movil('rapi')
    osde = os_ref('OSDE')
    r = _put(c, reglas=[
        {'obra_social_id': osde.pk, 'plan': 'plan 210', 'precio_especial': '12000'},
        {'obra_social_id': osde.pk, 'plan': '', 'no_atiende': True},
    ])
    assert r.status_code == 200, r.data
    assert {x['plan'] for x in r.data['reglas']} == {'PLAN 210', ''}
    r = _put(c, version=1, reglas=[
        {'obra_social_id': osde.pk, 'plan': 'PLAN 210', 'precio_especial': '11000'},
    ])
    assert r.status_code == 200
    assert len(r.data['reglas']) == 1 and r.data['reglas'][0]['precio_especial'] == '11000.00'
    assert ReglaCoberturaConsulta.objects.count() == 2
    assert ReglaCoberturaConsulta.objects.filter(activo=False, plan='').count() == 1


# ------------------------------------------------------------------ secretarías

def test_secretarias_elegibles_sedes_y_permisos_apagados():
    _, m = _medico('secm', sedes=['CEHTA'])
    ok = _user('sec-ok', 'secretaria', sedes=['CEHTA'], first_name='Ana', last_name='Prueba')
    sin_sede = _user('sec-all', 'secretaria', sedes=[])
    otra_sede = _user('sec-icpl', 'secretaria', sedes=['ICPL'])
    lab = _user('sec-lab', 'secretaria_lab', sedes=['CEHTA'], is_staff=True)
    staff = _user('staff', 'laboratorio', is_staff=True)
    inactiva = _user('sec-off', 'secretaria', is_active=False)
    c = _movil('secm')

    opc = c.get(URL_OPC)
    assert opc.status_code == 200
    ids = {s['id'] for s in opc.data['secretarias']}
    assert ids == {ok.pk, sin_sede.pk}
    for s in opc.data['secretarias']:
        assert set(s) == {'id', 'nombre'}
    for o in opc.data['obras_sociales']:
        assert set(o) == {'id', 'nombre'}
    assert os_ref('PARTICULAR').pk not in {o['id'] for o in opc.data['obras_sociales']}

    for u in (otra_sede, lab, staff, inactiva):
        r = _put(c, secretarias=[{'usuario_id': u.pk}])
        assert r.status_code == 400, u.username
    assert not ConfiguracionConsultaOnline.objects.exists()

    r = _put(c, secretarias=[{'usuario_id': ok.pk}])
    assert r.status_code == 200, r.data
    a = AsignacionSecretariaMedico.objects.get()
    assert (a.puede_ver_totales, a.puede_hacer_cierres) == (False, False)
    assert r.data['secretarias'][0]['vigente'] is True
    assert secretarias_destinatarias(m, permiso='ver_totales') == []
    assert secretarias_destinatarias(m, permiso='hacer_cierres') == []
    assert [x.secretaria_id for x in secretarias_destinatarias(m)] == [ok.pk]


def test_secretaria_permisos_separados_baja_conserva_historial_y_revalida():
    _, m = _medico('sech')
    s1 = _user('sec-h1', 'secretaria')
    s2 = _user('sec-h2', 'secretaria')
    c = _movil('sech')
    r = _put(c, secretarias=[{'usuario_id': s1.pk, 'puede_ver_totales': True},
                             {'usuario_id': s2.pk, 'puede_hacer_cierres': True}])
    assert r.status_code == 200, r.data
    assert [a.secretaria_id for a in secretarias_destinatarias(m, permiso='ver_totales')] == [s1.pk]
    assert [a.secretaria_id for a in secretarias_destinatarias(m, permiso='hacer_cierres')] == [s2.pk]

    r = _put(c, version=1, secretarias=[{'usuario_id': s2.pk, 'puede_hacer_cierres': True}])
    assert r.status_code == 200
    baja = AsignacionSecretariaMedico.objects.get(secretaria=s1)
    assert baja.activo is False and baja.desactivado_en is not None

    # Reasignar crea un vínculo nuevo; el histórico sigue.
    r = _put(c, version=2, secretarias=[{'usuario_id': s1.pk}, {'usuario_id': s2.pk}])
    assert r.status_code == 200
    assert AsignacionSecretariaMedico.objects.filter(secretaria=s1).count() == 2

    # Cambio de rol: deja de ser destinataria y se marca no vigente.
    s2.rol = 'secretaria_lab'
    s2.save()
    assert s2.pk not in [a.secretaria_id for a in secretarias_destinatarias(m)]
    r = c.get(URL)
    vig = {s['usuario_id']: s['vigente'] for s in r.data['secretarias']}
    assert vig == {s1.pk: True, s2.pk: False}


def test_secretaria_no_puede_configurar_al_medico():
    _medico('secno')
    _user('sec-no', 'secretaria')
    c = _movil('sec-no')
    assert _put(c).status_code == 403
    assert not ConfiguracionConsultaOnline.objects.exists()


# ------------------------------------------------------------------ auditoría

def test_auditoria_sin_cbu_ni_titular_en_claro(django_capture_on_commit_callbacks):
    _, m = _medico('aud')
    c = _movil('aud')
    with django_capture_on_commit_callbacks(execute=True):
        r = _put(c)
    assert r.status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        r = _put(c, version=1, cbu=CBU_OK_2, cbu_titular='Otro Titular Ficticio', habilitada=True)
    assert r.status_code == 200, r.data
    eventos = AuditEvent.objects.filter(action='CONSULTA_ONLINE_CONFIG').order_by('id')
    assert eventos.count() == 2
    for ev in eventos:
        volcado = json.dumps([ev.before_state, ev.after_state, ev.metadata, ev.entity_repr], default=str)
        for secreto in (CBU_OK, CBU_OK_2, TITULAR, 'Otro Titular Ficticio'):
            assert secreto not in volcado
    ultimo = eventos.last()
    assert ultimo.metadata['medico_id'] == m.pk
    assert ultimo.metadata['cuenta_modificada'] is True
    assert ultimo.metadata['titular_modificado'] is True
    assert 'habilitada' in ultimo.metadata['campos_modificados']
    assert ultimo.after_state['cuenta_cargada'] is True


def test_rechazo_no_audita(django_capture_on_commit_callbacks):
    _medico('aud2')
    with django_capture_on_commit_callbacks(execute=True):
        r = _put(_movil('aud2'), cbu=_cbu_malo(CBU_OK))
    assert r.status_code == 400
    assert not AuditEvent.objects.filter(action='CONSULTA_ONLINE_CONFIG').exists()
