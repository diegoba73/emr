"""TURNOS-M06c: anticipación mínima en DÍAS HÁBILES COMPLETOS para la reserva CBU.

Decisión del 19/12/2026: al menos 2 días hábiles completos entre la fecha local
(Buenos Aires) de la solicitud y la del turno, ampliable por cada médico. Reemplaza la
anticipación en horas de M04–M06. Reloj fijo y datos ficticios (sin red).

Escenario base: solicitud el jueves 17/12/2026 sin feriados y 2 días → pasan completos
el viernes 18 y el lunes 21; se habilita desde el primer horario del martes 22.
"""
from __future__ import annotations

import importlib
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_tz
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from medicos.agenda import duracion_minutos
from medicos.models import DisponibilidadMedico, Especialidad, Feriado, Medico
from movil import politicas_turno
from movil import reserva_online as svc
from movil.configuracion_consulta import (
    MOTIVO_ANTICIPACION,
    ZONA_BA,
    evaluar_condiciones,
    fecha_minima_reserva,
)
from movil.models import (
    ANTICIPACION_MAX_DIAS_HABILES,
    ConfiguracionConsultaOnline,
    PagoReservaTurno,
    RetencionTurnoCBU,
    dias_habiles_desde_horas_legado,
)
from movil.politicas_turno import primeras_fechas_tras_dias_habiles
from movil.tests.test_turnos_m05 import (
    BASE,
    CBU_OK,
    TITULAR,
    _img,
    _movil,
    _paciente,
    _retener,
    _sin_tecnico,
    _subir,
    _user,
    avisos,  # noqa: F401  (fixture)
    flag_on,  # noqa: F401  (fixture)
)
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db

URL_CFG = '/api/movil/configuracion-consultas/'
JUEVES = date(2026, 12, 17)
VIERNES = date(2026, 12, 18)
LUNES = date(2026, 12, 21)
MARTES = date(2026, 12, 22)
MIERCOLES = date(2026, 12, 23)


def ba(d, hh=0, mm=0, ss=0):
    return datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=ZONA_BA)


@pytest.fixture
def reloj(monkeypatch):
    """Reloj único inmovilizado (``timezone.now`` lo usan la agenda y el circuito CBU)."""
    estado = {'t': ba(JUEVES, 10)}
    monkeypatch.setattr(timezone, 'now', lambda: estado['t'])
    return estado


def _feriado(d, activo=True):
    return Feriado.objects.create(fecha=d, nombre=f'Feriado ficticio {d}', activo=activo)


def _medico_cbu(tag, *, dias_habiles=2, dias_agenda=(0, 1, 2, 3, 4), dias_online=None):
    u = _user(f'doc6c-{tag}', 'medico')
    m = Medico.objects.create(
        user=u, nombre='Doc', apellido=tag, matricula=f'M06C-{tag}',
        especialidad=Especialidad.objects.create(nombre=f'Esp 6c {tag}'),
    )
    rec = Recurso.objects.create(nombre=f'Cons 6c {tag}', ubicacion='CEHTA',
                                 tipo_recurso='CONSULTORIO', activo=True)
    horarios = {
        d: DisponibilidadMedico.objects.create(
            medico=m, dia_semana=d, hora_inicio=time(9), hora_fin=time(13),
            tipo='CONSULTA', recurso=rec, activo=True,
        )
        for d in dias_agenda
    }
    cfg = ConfiguracionConsultaOnline.objects.create(
        medico=m, habilitada=True, todos_los_dias=dias_online is None,
        dias_semana=list(dias_online or []), importe_particular=Decimal('10000.00'),
        anticipacion_minima_dias_habiles=dias_habiles, cbu=CBU_OK, cbu_titular=TITULAR,
    )
    return {'user': u, 'medico': m, 'recurso': rec, 'horarios': horarios, 'cfg': cfg}


def _ultimo_inicio(env, d):
    return ba(d, 13) - timedelta(minutes=duracion_minutos(env['medico']))


def _slots(c, env, d):
    return c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={d.isoformat()}')


def _cotizar(c, env, inicio):
    h = env['horarios'][inicio.astimezone(ZONA_BA).weekday()]
    return c.post(f'{BASE}/cotizar/', {'horario_id': h.pk, 'inicio': inicio.isoformat()}, format='json')


def _item(c, env):
    data = c.get(f'{BASE}/medicos/').data
    return next(m for m in data['medicos'] if m['id'] == env['medico'].pk)


# ============================================================ calendario (sin agenda)

def test_calendario_jueves_sin_feriados_dos_y_tres_dias():
    assert primeras_fechas_tras_dias_habiles(JUEVES, [2, 3]) == {2: MARTES, 3: MIERCOLES}


@pytest.mark.parametrize('feriado', [VIERNES, LUNES])
def test_feriado_activo_en_el_plazo_corre_al_miercoles(feriado):
    _feriado(feriado)
    assert primeras_fechas_tras_dias_habiles(JUEVES, [2])[2] == MIERCOLES


def test_feriado_inactivo_no_cambia_la_fecha():
    _feriado(VIERNES, activo=False)
    assert primeras_fechas_tras_dias_habiles(JUEVES, [2])[2] == MARTES


def test_feriados_consecutivos_y_fines_de_semana():
    _feriado(VIERNES)
    _feriado(LUNES)
    assert primeras_fechas_tras_dias_habiles(JUEVES, [2])[2] == date(2026, 12, 24)
    Feriado.objects.all().delete()
    for pedido in (VIERNES, date(2026, 12, 19), date(2026, 12, 20)):  # viernes, sábado, domingo
        assert primeras_fechas_tras_dias_habiles(pedido, [2])[2] == MIERCOLES


def test_fin_de_anio():
    miercoles_30 = date(2026, 12, 30)
    # Sin feriados: jueves 31 y viernes 1 → primera fecha sábado 2 (la agenda decide).
    assert primeras_fechas_tras_dias_habiles(miercoles_30, [2])[2] == date(2027, 1, 2)
    _feriado(date(2027, 1, 1))
    assert primeras_fechas_tras_dias_habiles(miercoles_30, [2])[2] == date(2027, 1, 5)


def test_calculo_en_bloque_y_sin_desborde():
    _feriado(VIERNES)
    with CaptureQueriesContext(connection) as ctx:
        r = primeras_fechas_tras_dias_habiles(JUEVES, [2, 3, 10, 200])
    assert len(ctx.captured_queries) == 1
    assert r[2] == MIERCOLES and r[3] == date(2026, 12, 24)
    with CaptureQueriesContext(connection) as ctx:
        r = primeras_fechas_tras_dias_habiles(JUEVES, [ANTICIPACION_MAX_DIAS_HABILES])
    assert r[ANTICIPACION_MAX_DIAS_HABILES] > date(2040, 1, 1)
    assert len(ctx.captured_queries) <= 3
    # Cerca del final del calendario no hay fecha posible: None, nunca excepción.
    assert primeras_fechas_tras_dias_habiles(date(9999, 12, 20), [10]) == {10: None}


def test_reloj_de_la_reserva_en_hora_argentina():
    cfg = ConfiguracionConsultaOnline(anticipacion_minima_dias_habiles=2)
    assert fecha_minima_reserva(cfg, ba(JUEVES, 0, 0, 0)) == MARTES
    assert fecha_minima_reserva(cfg, ba(JUEVES, 23, 59, 59)) == MARTES
    assert fecha_minima_reserva(cfg, ba(VIERNES, 0, 0, 0)) == MIERCOLES
    # 02:30 UTC del viernes = 23:30 del jueves en Buenos Aires: cuenta el jueves.
    assert fecha_minima_reserva(cfg, datetime(2026, 12, 18, 2, 30, tzinfo=dt_tz.utc)) == MARTES
    # No es 48 h corridas: el martes 22 a las 9 está a > 48 h y se permite; el lunes no.
    m = _medico_cbu('EVAL')['medico']
    ahora = ba(JUEVES, 23, 59, 59)
    assert evaluar_condiciones(m, None, ba(LUNES, 12, 40), ahora=ahora).motivo == MOTIVO_ANTICIPACION
    assert evaluar_condiciones(m, None, ba(MARTES, 9), ahora=ahora).disponible


def test_equivalencia_conservadora_desde_horas():
    mig = importlib.import_module('movil.migrations.0009_anticipacion_dias_habiles')
    casos = {0: 2, 1: 2, 24: 2, 48: 2, 49: 3, 72: 3, 2000: 84, 2 ** 31 - 1: ANTICIPACION_MAX_DIAS_HABILES}
    for horas, dias in casos.items():
        assert dias_habiles_desde_horas_legado(horas) == dias, horas
        assert mig._dias_desde_horas(horas) == dias, horas


def test_migracion_preserva_preferencias():
    """La función de datos de 0009 sobre filas existentes (sin migrar la BD compartida)."""
    from django.apps import apps as django_apps

    mig = importlib.import_module('movil.migrations.0009_anticipacion_dias_habiles')
    a = _medico_cbu('MIGA')['cfg']
    b = _medico_cbu('MIGB')['cfg']
    ConfiguracionConsultaOnline.objects.filter(pk=a.pk).update(anticipacion_minima_horas=24)
    ConfiguracionConsultaOnline.objects.filter(pk=b.pk).update(anticipacion_minima_horas=100)
    mig.copiar_preferencias(django_apps, None)
    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.anticipacion_minima_dias_habiles, a.anticipacion_minima_horas) == (2, 24)
    assert (b.anticipacion_minima_dias_habiles, b.anticipacion_minima_horas) == (5, 100)


# ============================================================ configuración y permisos

def _payload(**over):
    base = {
        'version': 0, 'habilitada': True, 'todos_los_dias': True, 'dias_semana': [],
        'importe_particular': '20000.00', 'anticipacion_minima_dias_habiles': 2,
        'cbu': CBU_OK, 'cbu_titular': TITULAR, 'reglas': [], 'secretarias': [],
    }
    base.update(over)
    return base


def _medico_solo(username):
    u = _user(username, 'medico')
    m = Medico.objects.create(user=u, nombre='Doc', apellido=username, matricula=f'M06C-{username}',
                              especialidad=Especialidad.objects.create(nombre=f'Esp {username}'))
    return u, m


def test_config_inicial_ampliar_volver_al_minimo_y_auditar(django_capture_on_commit_callbacks):
    _medico_solo('cfg6c')
    c = _movil('cfg6c')
    r = c.get(URL_CFG)
    assert r.data['anticipacion_minima_dias_habiles'] == 2
    assert r.data['anticipacion_minima_dias_habiles_minimo'] == 2
    with django_capture_on_commit_callbacks(execute=True):
        r = c.put(URL_CFG, _payload(anticipacion_minima_dias_habiles=5), format='json')
    assert r.status_code == 200, r.data
    cfg = ConfiguracionConsultaOnline.objects.get()
    assert cfg.anticipacion_minima_dias_habiles == 5 and cfg.anticipacion_minima_horas == 120
    assert r.data['anticipacion_minima_dias_habiles'] == 5
    with django_capture_on_commit_callbacks(execute=True):
        r = c.put(URL_CFG, _payload(version=1, anticipacion_minima_dias_habiles=2), format='json')
    assert r.status_code == 200 and r.data['anticipacion_minima_dias_habiles'] == 2
    ev = AuditEvent.objects.filter(action='CONSULTA_ONLINE_CONFIG').order_by('-id').first()
    assert ev.before_state['anticipacion_minima_dias_habiles'] == 5
    assert ev.after_state['anticipacion_minima_dias_habiles'] == 2
    assert 'anticipacion_minima_dias_habiles' in ev.metadata['campos_modificados']
    assert CBU_OK not in str([ev.before_state, ev.after_state, ev.metadata])


@pytest.mark.parametrize('valor', [0, 1, -1, -2, 2.5, 2.0, True, False, '3', None, [], 2 ** 31,
                                   ANTICIPACION_MAX_DIAS_HABILES + 1])
def test_plazo_invalido_rechazado_sin_guardar(valor):
    _medico_solo('inv6c')
    r = _movil('inv6c').put(URL_CFG, _payload(anticipacion_minima_dias_habiles=valor), format='json')
    assert r.status_code == 400, (valor, r.data)
    assert not ConfiguracionConsultaOnline.objects.exists()
    texto = str(r.data)
    assert 'Traceback' not in texto and 'ValueError' not in texto and 'IntegrityError' not in texto


def test_solo_el_medico_duenio_configura_su_plazo():
    _, m_a = _medico_solo('dueA6c')
    _, m_b = _medico_solo('dueB6c')
    ca, cb = _movil('dueA6c'), _movil('dueB6c')
    assert ca.put(URL_CFG, _payload(anticipacion_minima_dias_habiles=4), format='json').status_code == 200
    # Otro médico solo toca SU configuración; no puede elegir el médico.
    r = cb.put(URL_CFG, {**_payload(anticipacion_minima_dias_habiles=2), 'medico_id': m_a.pk}, format='json')
    assert r.status_code == 400
    assert cb.put(URL_CFG, _payload(anticipacion_minima_dias_habiles=3), format='json').status_code == 200
    assert ConfiguracionConsultaOnline.objects.get(medico=m_a).anticipacion_minima_dias_habiles == 4
    assert ConfiguracionConsultaOnline.objects.get(medico=m_b).anticipacion_minima_dias_habiles == 3
    for rol in ('paciente', 'secretaria'):
        _user(f'{rol}-6c', rol)
        r = _movil(f'{rol}-6c').put(URL_CFG, _payload(anticipacion_minima_dias_habiles=2), format='json')
        assert r.status_code == 403
    # Sesión web (no móvil): sin acceso.
    web = APIClient()
    assert web.login(username='dueA6c', password='test-password')
    assert web.put(URL_CFG, _payload(version=1), format='json').status_code in (401, 403)
    assert ConfiguracionConsultaOnline.objects.get(medico=m_a).anticipacion_minima_dias_habiles == 4


def test_cliente_viejo_en_horas_no_rebaja_el_plazo():
    _medico_solo('old6c')
    c = _movil('old6c')

    def put_viejo(version, horas):
        p = _payload(version=version, anticipacion_minima_horas=horas)
        p.pop('anticipacion_minima_dias_habiles')
        return c.put(URL_CFG, p, format='json')

    r = put_viejo(0, 24)  # 24 h NO es 24 días
    assert r.status_code == 200 and r.data['anticipacion_minima_dias_habiles'] == 2
    r = put_viejo(1, 72)  # puede ampliar (equivalente conservador)
    assert r.data['anticipacion_minima_dias_habiles'] == 3 and r.data['anticipacion_minima_horas'] == 72
    for v, horas in ((2, 0), (3, 24), (4, 48)):  # nunca rebaja ni rompe el piso
        r = put_viejo(v, horas)
        assert r.status_code == 200 and r.data['anticipacion_minima_dias_habiles'] == 3
    # La app actual sí puede volver al mínimo.
    r = c.put(URL_CFG, _payload(version=5, anticipacion_minima_dias_habiles=2), format='json')
    assert r.data['anticipacion_minima_dias_habiles'] == 2


def test_restriccion_en_la_bd():
    cfg = _medico_cbu('BD')['cfg']
    for malo in (0, 1, ANTICIPACION_MAX_DIAS_HABILES + 1):
        with pytest.raises(IntegrityError), transaction.atomic():
            ConfiguracionConsultaOnline.objects.filter(pk=cfg.pk).update(anticipacion_minima_dias_habiles=malo)
    cfg.refresh_from_db()
    assert cfg.anticipacion_minima_dias_habiles == 2


# ============================================================ API de reservas CBU

@pytest.mark.parametrize('hora', [(0, 0, 0), (23, 59, 59)])
def test_jueves_primera_y_ultima_hora_habilita_desde_el_martes(flag_on, reloj, hora):
    reloj['t'] = ba(JUEVES, *hora)
    env = _medico_cbu('JUE' + str(hora[0]))
    u, _ = _paciente(f'M06C-JUE{hora[0]}')
    c = _movil(u.username)
    item = _item(c, env)
    assert item['anticipacion_minima_dias_habiles'] == 2
    assert item['fecha_minima_reserva'] == '2026-12-22'
    for d in (VIERNES, LUNES):
        r = _slots(c, env, d)
        assert r.status_code == 200 and r.data['slots'] == []
        assert r.data['fecha_minima_reserva'] == '2026-12-22'
    r = _slots(c, env, MARTES)
    assert r.data['slots'][0]['inicio'] == ba(MARTES, 9).isoformat()
    # Ni siquiera el último horario del lunes 21.
    r = _cotizar(c, env, _ultimo_inicio(env, LUNES))
    assert r.status_code == 400 and r.data['code'] == 'anticipacion_minima'
    assert r.data['fecha_minima_reserva'] == '2026-12-22' and '22/12/2026' in r.data['detail']
    assert '2 días hábiles' in r.data['detail']
    _sin_tecnico(r)
    assert _cotizar(c, env, ba(MARTES, 9)).status_code == 200


@pytest.mark.parametrize('feriado,activo,esperada', [
    (VIERNES, True, MIERCOLES), (LUNES, True, MIERCOLES), (VIERNES, False, MARTES),
])
def test_feriados_en_la_api(flag_on, reloj, feriado, activo, esperada):
    _feriado(feriado, activo)
    env = _medico_cbu(f'FER{feriado.day}{int(activo)}')
    u, _ = _paciente(f'M06C-FER{feriado.day}{int(activo)}')
    c = _movil(u.username)
    assert _item(c, env)['fecha_minima_reserva'] == esperada.isoformat()
    r = _cotizar(c, env, ba(MARTES, 9))
    assert r.status_code == (200 if esperada == MARTES else 400)
    assert _cotizar(c, env, ba(MIERCOLES, 9)).status_code == 200


def test_tres_dias_y_dos_medicos_con_plazos_distintos(flag_on, reloj):
    a = _medico_cbu('DOSA', dias_habiles=2)
    b = _medico_cbu('DOSB', dias_habiles=3)
    d = _medico_cbu('DOSD', dias_habiles=4)
    u, _ = _paciente('M06C-DOS')
    c = _movil(u.username)
    data = {m['id']: m for m in c.get(f'{BASE}/medicos/').data['medicos']}
    assert data[a['medico'].pk]['fecha_minima_reserva'] == '2026-12-22'
    assert data[b['medico'].pk]['fecha_minima_reserva'] == '2026-12-23'
    assert data[d['medico'].pk]['fecha_minima_reserva'] == '2026-12-24'
    assert data[b['medico'].pk]['anticipacion_minima_dias_habiles'] == 3
    assert _cotizar(c, b, ba(MARTES, 9)).status_code == 400
    assert _cotizar(c, b, ba(MIERCOLES, 9)).status_code == 200
    assert _cotizar(c, a, ba(MARTES, 9)).status_code == 200


def test_dias_sin_atencion_del_medico_no_cuentan_para_el_plazo(flag_on, reloj):
    # Atiende solo viernes: el plazo cuenta días hábiles de calendario, no de atención.
    env = _medico_cbu('VIE', dias_agenda=(4,))
    u, _ = _paciente('M06C-VIE')
    c = _movil(u.username)
    assert _item(c, env)['fecha_minima_reserva'] == '2026-12-22'
    assert _slots(c, env, VIERNES).data['slots'] == []
    assert _slots(c, env, date(2026, 12, 25)).data['slots']
    # Días online del médico (solo miércoles): no cambian la fecha mínima.
    env2 = _medico_cbu('MIE', dias_online=[2])
    assert _item(c, env2)['fecha_minima_reserva'] == '2026-12-22'
    assert _slots(c, env2, MARTES).data['slots'] == []
    assert _slots(c, env2, MIERCOLES).data['slots']


def test_horarios_resueltos_en_bloque_sin_consultas_por_dia(flag_on, reloj):
    env = _medico_cbu('BLQ', dias_habiles=2)
    u, _ = _paciente('M06C-BLQ')
    c = _movil(u.username)
    lejos = date(2027, 6, 1)
    _slots(c, env, lejos)  # calienta cachés de sesión/permiso
    with CaptureQueriesContext(connection) as corto:
        _slots(c, env, lejos)
    ConfiguracionConsultaOnline.objects.filter(pk=env['cfg'].pk).update(anticipacion_minima_dias_habiles=80)
    with CaptureQueriesContext(connection) as largo:
        r = _slots(c, env, lejos)
    assert r.data['anticipacion_minima_dias_habiles'] == 80 and r.data['slots']
    assert len(largo.captured_queries) == len(corto.captured_queries)


def test_plazo_mayor_a_60_dias_informa_fecha_lejana(flag_on, reloj):
    env = _medico_cbu('LEJ', dias_habiles=70)
    u, _ = _paciente('M06C-LEJ')
    c = _movil(u.username)
    fm = date.fromisoformat(_item(c, env)['fecha_minima_reserva'])
    assert (fm - JUEVES).days > 60
    assert _slots(c, env, fm - timedelta(days=1)).data['slots'] == []
    proxima = next(fm + timedelta(days=i) for i in range(7) if (fm + timedelta(days=i)).weekday() < 5)
    assert _slots(c, env, proxima).data['slots']


def test_medianoche_entre_cotizar_y_retener(flag_on, reloj, monkeypatch):
    env = _medico_cbu('MED')
    u, _ = _paciente('M06C-MED')
    reloj['t'] = ba(JUEVES, 23, 59, 59)
    c = _movil(u.username)
    coti = _cotizar(c, env, ba(MARTES, 9))
    assert coti.status_code == 200, coti.data
    original = svc._bloquear

    def bloquear_y_pasar_medianoche(*a, **k):
        res = original(*a, **k)
        reloj['t'] = ba(VIERNES, 0, 0, 0)  # el reloj se lee DESPUÉS de los cerrojos
        return res

    monkeypatch.setattr(svc, '_bloquear', bloquear_y_pasar_medianoche)
    r = _retener(c, coti.data['cotizacion'])
    assert r.status_code == 400 and r.data['code'] == 'anticipacion_minima'
    assert r.data['fecha_minima_reserva'] == '2026-12-23'
    assert not RetencionTurnoCBU.objects.exists()


def test_plazo_ampliado_entre_cotizar_y_retener(flag_on, reloj):
    env = _medico_cbu('AMP')
    u, _ = _paciente('M06C-AMP')
    c = _movil(u.username)
    coti = _cotizar(c, env, ba(MARTES, 9)).data['cotizacion']
    ConfiguracionConsultaOnline.objects.filter(pk=env['cfg'].pk).update(anticipacion_minima_dias_habiles=3)
    r = _retener(c, coti)
    assert r.status_code == 400 and r.data['code'] == 'anticipacion_minima'
    assert r.data['anticipacion_minima_dias_habiles'] == 3
    assert not RetencionTurnoCBU.objects.exists()


def test_retencion_vigente_comprobante_y_reagenda_no_reaplican_el_plazo(
    flag_on, reloj, avisos, django_capture_on_commit_callbacks,  # noqa: F811
):
    env = _medico_cbu('RET')
    u, p = _paciente('M06C-RET')
    c = _movil(u.username)
    coti = _cotizar(c, env, ba(MARTES, 9)).data['cotizacion']
    r = _retener(c, coti)
    assert r.status_code == 201, r.data
    rid = r.data['id']
    ret = RetencionTurnoCBU.objects.get(pk=rid)
    assert ret.vence_en - ret.creado_en == timedelta(hours=2)  # plazo del comprobante intacto
    # El médico amplía su plazo: la retención ya creada se respeta (reintento idempotente).
    ConfiguracionConsultaOnline.objects.filter(pk=env['cfg'].pk).update(anticipacion_minima_dias_habiles=10)
    r = _retener(c, coti)
    assert r.status_code == 200 and r.data['id'] == rid
    # Comprobante, pedido de corrección y nueva carga: sin volver a aplicar la anticipación.
    reloj['t'] = ba(JUEVES, 11)
    with django_capture_on_commit_callbacks(execute=True):
        assert _subir(c, rid).status_code == 201
    medico_c = _movil(env['user'].username)
    with django_capture_on_commit_callbacks(execute=True):
        r = medico_c.post(f'{BASE}/{rid}/corregir/', {'motivo': 'No se lee el importe'}, format='json')
    assert r.status_code == 200, r.data
    reloj['t'] = ba(LUNES, 10)  # en revisión no vence; ya está dentro del plazo de 2 días
    with django_capture_on_commit_callbacks(execute=True):
        assert _subir(c, rid, _img(color=(9, 9, 9))).status_code == 201
    with django_capture_on_commit_callbacks(execute=True):
        r = medico_c.post(f'{BASE}/{rid}/confirmar/', {'referencia': 'M06C-0001', 'version_comprobante': 2},
                          format='json')
    assert r.status_code == 200, r.data
    t = RetencionTurnoCBU.objects.get(pk=rid).turno
    assert t.estado == 'CONFIRMADO' and PagoReservaTurno.objects.filter(turno=t, estado='PAGADO').exists()
    # Reagenda de la consulta pagada: rige solo el límite de las 14 h del día hábil anterior
    # (lunes 21 a las 14:00), no otros 2 días hábiles: puede pasar al mismo martes 22.
    c = _movil(u.username)
    r = c.post(f'/api/movil/turnos/{t.pk}/reprogramar-horario/', {
        'horario_id': env['horarios'][1].pk, 'inicio': ba(MARTES, 11).isoformat(), 'motivo': 'Cambio',
    }, format='json')
    assert r.status_code == 200, r.data
    nuevo = Turno.objects.get(pk=r.data['id'])
    assert nuevo.fecha_hora_inicio == ba(MARTES, 11)
    assert politicas_turno.turno_es_consulta_pagada_app(nuevo)
