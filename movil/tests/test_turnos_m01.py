"""TURNOS-M01: tope por especialidad, reagenda de consulta pagada y aviso (solo app)."""
from __future__ import annotations

import threading
from datetime import date, datetime, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from medicos.models import DisponibilidadMedico, Especialidad, Feriado, Medico
from movil import politicas_turno
from movil.models import PagoReservaTurno
from pacientes.models import Paciente
from pacientes.tests.os_helpers import os_ref
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

BA = ZoneInfo('America/Argentina/Buenos_Aires')

# Fechas fijas futuras (2027): lunes 15/03, viernes anterior 12/03.
LUNES = date(2027, 3, 15)
MARTES = date(2027, 3, 16)
MIERCOLES = date(2027, 3, 17)
VIERNES_ANTERIOR = date(2027, 3, 12)


def ba(d: date, h: int, m: int = 0, s: int = 0, us: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, s, us, tzinfo=BA)


# Reloj inmovilizado para todo el módulo: las fechas de marzo 2027 no dependen
# de la fecha real y las sesiones móviles (30 días) se crean con el mismo reloj.
RELOJ_BASE = ba(date(2027, 3, 1), 9)  # lunes
_reloj = {'now': RELOJ_BASE}


@pytest.fixture(autouse=True)
def reloj():
    _reloj['now'] = RELOJ_BASE
    with patch('django.utils.timezone.now', side_effect=lambda: _reloj['now']):
        yield _reloj


# --------------------------------------------------------------------------- helpers

def _login(dni: str):
    cache.clear()
    U = get_user_model()
    u = U.objects.create_user(username=dni, password='test-password', rol='paciente')
    p = Paciente.objects.create(
        user=u, nombre='M01', apellido='Test', dni=dni, obra_social=os_ref('PARTICULAR'),
    )
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': dni, 'password': 'test-password'}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c, u, p


def _medico(apellido: str, especialidad=None, *, dias=(), ubicacion='CEHTA', tipo_recurso='CONSULTORIO'):
    m = Medico.objects.create(
        nombre='Doc', apellido=apellido, matricula=f'M01-{apellido}', especialidad=especialidad,
    )
    rec = Recurso.objects.create(
        nombre=f'Rec {apellido}', ubicacion=ubicacion, tipo_recurso=tipo_recurso, activo=True,
    )
    horarios = {}
    for d in dias:
        horarios[d] = DisponibilidadMedico.objects.create(
            medico=m, dia_semana=d.weekday(), hora_inicio=time(9), hora_fin=time(13),
            tipo='ESTUDIO' if tipo_recurso != 'CONSULTORIO' else 'CONSULTA',
            recurso=rec, activo=True,
        )
    return m, rec, horarios


def _reservar(c, h, inicio):
    return c.post(
        '/api/movil/turnos/reservar-horario/',
        {'horario_id': h.pk, 'inicio': inicio.isoformat()},
        format='json',
    )


def _turno(p, m, rec, inicio, **kw):
    kw.setdefault('estado', Turno.Estado.CONFIRMADO)
    return Turno.objects.create(
        paciente=p, medico=m, recurso=rec, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), **kw,
    )


def _pagado(p, t):
    return PagoReservaTurno.objects.create(
        paciente=p, turno=t, tipo=PagoReservaTurno.Tipo.CONSULTA,
        estado=PagoReservaTurno.Estado.PAGADO,
    )


@pytest.fixture
def esp():
    return (
        Especialidad.objects.create(nombre='Cardiología M01'),
        Especialidad.objects.create(nombre='Dermatología M01'),
    )


@pytest.fixture
def dia():
    return timezone.localdate() + timedelta(days=7)


def _at(d: date, h: int, m: int = 0) -> datetime:
    return timezone.make_aware(datetime.combine(d, time(h, m)))


# ============================================================ 1. tope por especialidad

@pytest.mark.django_db
def test_misma_especialidad_otro_medico_y_sede_bloquea(esp, dia):
    c, u, p = _login('M01-A1')
    a, ra, ha = _medico('CardioA', esp[0], dias=[dia])
    b, rb, hb = _medico('CardioB', esp[0], dias=[dia], ubicacion='OTRA-SEDE')
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201
    r = _reservar(c, hb[dia], _at(dia, 11))
    assert r.status_code == 400
    assert 'Cardiología M01' in str(r.data['detail'])
    assert 'otra especialidad' in str(r.data['detail'])
    assert Turno.objects.filter(paciente=p).count() == 1


@pytest.mark.django_db
def test_mismo_medico_dos_veces_bloquea(esp, dia):
    c, u, p = _login('M01-A2')
    a, ra, ha = _medico('CardioC', esp[0], dias=[dia])
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201
    assert _reservar(c, ha[dia], _at(dia, 11)).status_code == 400
    assert Turno.objects.filter(paciente=p).count() == 1


@pytest.mark.django_db
def test_turno_de_secretaria_presencial_cuenta(esp, dia):
    c, u, p = _login('M01-A3')
    a, ra, ha = _medico('CardioD', esp[0], dias=[dia])
    b, rb, hb = _medico('CardioE', esp[0], dias=[dia])
    _turno(p, a, ra, _at(dia, 9), origen=Turno.Origen.PRESENCIAL,
           modalidad_cobertura=Turno.ModalidadCobertura.OBRA_SOCIAL)
    assert _reservar(c, hb[dia], _at(dia, 11)).status_code == 400


@pytest.mark.django_db
def test_otra_especialidad_permitida_simultanea(esp, dia):
    c, u, p = _login('M01-A4')
    a, ra, ha = _medico('CardioF', esp[0], dias=[dia])
    d, rd, hd = _medico('DermaA', esp[1], dias=[dia])
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201
    r = _reservar(c, hd[dia], _at(dia, 11))
    assert r.status_code == 201, r.data
    assert Turno.objects.filter(paciente=p, estado__in=['RESERVADO', 'CONFIRMADO']).count() == 2


@pytest.mark.django_db
def test_otra_especialidad_respeta_separacion_30(esp, dia):
    c, u, p = _login('M01-A5')
    a, ra, ha = _medico('CardioG', esp[0], dias=[dia])
    d, rd, hd = _medico('DermaB', esp[1], dias=[dia])
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201
    r = _reservar(c, hd[dia], _at(dia, 9, 40))  # 20 min después del fin (9:20)
    assert r.status_code == 400
    assert '30 minutos' in str(r.data)


@pytest.mark.django_db
def test_estudio_no_cuenta_para_tope(esp, dia):
    c, u, p = _login('M01-A6')
    a, ra, ha = _medico('CardioH', esp[0], dias=[dia])
    sala = Recurso.objects.create(nombre='Sala M01', tipo_recurso='SALA_PROCEDIMIENTO', activo=True)
    _turno(p, a, sala, _at(dia + timedelta(days=1), 9))
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201


@pytest.mark.django_db
@pytest.mark.parametrize('estado,delta_dias', [
    (Turno.Estado.CANCELADO, 3),
    (Turno.Estado.REALIZADO, -3),
    (Turno.Estado.CONFIRMADO, -3),  # pasado
])
def test_cancelado_realizado_o_pasado_no_cuenta(esp, dia, estado, delta_dias):
    c, u, p = _login(f'M01-A7-{estado}-{delta_dias}')
    a, ra, ha = _medico(f'CardioI{estado}{delta_dias}', esp[0], dias=[dia])
    b, rb, hb = _medico(f'CardioJ{estado}{delta_dias}', esp[0])
    _turno(p, b, rb, _at(timezone.localdate() + timedelta(days=delta_dias), 9), estado=estado)
    assert _reservar(c, ha[dia], _at(dia, 9)).status_code == 201


@pytest.mark.django_db
def test_sin_especialidad_agrupa_entre_si_sin_bloquear_conocidas(esp, dia):
    c, u, p = _login('M01-A8')
    s1, r1, h1 = _medico('SinEsp1', None, dias=[dia])
    s2, r2, h2 = _medico('SinEsp2', None, dias=[dia])
    a, ra, ha = _medico('CardioK', esp[0], dias=[dia])
    assert _reservar(c, h1[dia], _at(dia, 9)).status_code == 201
    assert _reservar(c, h2[dia], _at(dia, 11)).status_code == 400
    assert _reservar(c, ha[dia], _at(dia, 11)).status_code == 201


@pytest.mark.django_db
def test_portal_web_conserva_tope_global(esp, dia):
    """Sin cambios web: el portal sigue con un turno futuro global."""
    c, u, p = _login('M01-A9')
    a, ra, ha = _medico('CardioL', esp[0], dias=[dia])
    d, rd, hd = _medico('DermaC', esp[1], dias=[dia])
    _turno(p, a, ra, _at(dia, 9))
    web = APIClient()
    web.force_authenticate(user=u)
    r = web.post('/api/turnos/reservar-horario/',
                 {'horario_id': hd[dia].pk, 'inicio': _at(dia, 11).isoformat()}, format='json')
    assert r.status_code == 400
    assert 'secretaría' in str(r.data)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_carrera_dos_reservas_misma_especialidad_postgres(esp, dia):
    if connection.vendor != 'postgresql':
        pytest.skip('Requiere PostgreSQL real (select_for_update).')
    c, u, p = _login('M01-RACE')
    a, ra, ha = _medico('CardioRaceA', esp[0], dias=[dia])
    b, rb, hb = _medico('CardioRaceB', esp[0], dias=[dia])
    token = c._credentials['HTTP_AUTHORIZATION']
    barrera = threading.Barrier(2)
    codigos = []

    def reservar(h, inicio):
        cli = APIClient()
        cli.credentials(HTTP_AUTHORIZATION=token)
        barrera.wait()
        try:
            codigos.append(_reservar(cli, h, inicio).status_code)
        finally:
            connection.close()

    hilos = [
        threading.Thread(target=reservar, args=(ha[dia], _at(dia, 9))),
        threading.Thread(target=reservar, args=(hb[dia], _at(dia, 11))),
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(codigos) == [201, 400]
    assert Turno.objects.filter(paciente=p).count() == 1


# =================================================== 2. plazo de reagenda (unidad)

@pytest.mark.django_db
def test_limite_lunes_es_viernes_14():
    assert politicas_turno.limite_reprogramacion_pagada(ba(LUNES, 10)) == ba(VIERNES_ANTERIOR, 14)


@pytest.mark.django_db
def test_limite_salta_feriados_sucesivos():
    Feriado.objects.create(fecha=LUNES, nombre='F1', activo=True)
    Feriado.objects.create(fecha=MARTES, nombre='F2', activo=True)
    assert politicas_turno.limite_reprogramacion_pagada(ba(MIERCOLES, 9)) == ba(VIERNES_ANTERIOR, 14)


@pytest.mark.django_db
def test_feriado_inactivo_no_se_descuenta():
    Feriado.objects.create(fecha=MARTES, nombre='Inactivo', activo=False)
    assert politicas_turno.limite_reprogramacion_pagada(ba(MIERCOLES, 9)) == ba(MARTES, 14)


@pytest.mark.django_db
@pytest.mark.parametrize('ahora,permitido', [
    (ba(VIERNES_ANTERIOR, 13, 59, 59), True),
    (ba(VIERNES_ANTERIOR, 14, 0, 0), True),
    (ba(VIERNES_ANTERIOR, 14, 0, 0, 900000), True),
    (ba(VIERNES_ANTERIOR, 14, 0, 1), False),
    (ba(date(2027, 3, 13), 10), False),  # sábado
])
def test_bordes_14hs(ahora, permitido):
    assert politicas_turno.dentro_de_plazo_pagada(ba(LUNES, 10), ahora) is permitido


# ===================================================== 2. reagenda por API móvil

@pytest.fixture
def pagado():
    c, u, p = _login('M01-R1')
    e = Especialidad.objects.create(nombre='Clínica M01')
    m, rec, hs = _medico('Clinico', e, dias=[LUNES, MARTES, date(2027, 3, 18)])
    t = _turno(p, m, rec, ba(LUNES, 10), origen=Turno.Origen.SISTEMA,
               modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR)
    _pagado(p, t)
    return c, u, p, m, rec, hs, t


def _reprog_horario(c, t, h, inicio):
    return c.post(
        f'/api/movil/turnos/{t.pk}/reprogramar-horario/',
        {'horario_id': h.pk, 'inicio': inicio.isoformat(), 'motivo': 'Cambio'},
        format='json',
    )


def _reprog_generico(c, t, inicio, **extra):
    return c.post(
        f'/api/movil/turnos/{t.pk}/reprogramar/',
        {'fecha_hora_inicio': inicio.isoformat(),
         'fecha_hora_fin': (inicio + timedelta(minutes=20)).isoformat(),
         'motivo': 'Cambio', **extra},
        format='json',
    )


class _congelar:
    """Mueve el reloj inmovilizado a ``dt`` dentro del bloque."""

    def __init__(self, dt):
        self.dt = dt

    def __enter__(self):
        self.prev = _reloj['now']
        _reloj['now'] = self.dt
        return self

    def __exit__(self, *exc):
        _reloj['now'] = self.prev
        return False


@pytest.mark.django_db
def test_pagada_en_limite_permitida_y_serializer(pagado):
    c, u, p, m, rec, hs, t = pagado
    with _congelar(ba(VIERNES_ANTERIOR, 14, 0, 0)):
        d = c.get(f'/api/movil/turnos/{t.pk}/').data
        assert d['puede_reprogramar'] is True
        assert d['motivo_bloqueo_reprogramar'] == ''
        assert d['reprogramar_hasta'].startswith('2027-03-12T14:00:00')
        r = _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40))
    assert r.status_code == 200, r.data
    nuevo = Turno.objects.get(pk=r.data['id'])
    assert nuevo.reprogramaciones_paciente == 1
    assert nuevo.medico_id == m.pk
    assert not nuevo.requiere_aceptacion_paciente
    # El pago queda en el turno original y se resuelve por historial.
    assert PagoReservaTurno.objects.get(paciente=p).turno_id == t.pk
    assert HistorialReprogramacionTurno.objects.filter(turno_anterior=t, turno_nuevo=nuevo).exists()
    assert politicas_turno.turno_es_consulta_pagada_app(nuevo)


@pytest.mark.django_db
def test_pagada_14_00_01_bloqueada_ambos_endpoints(pagado):
    c, u, p, m, rec, hs, t = pagado
    with _congelar(ba(VIERNES_ANTERIOR, 14, 0, 1)):
        d = c.get(f'/api/movil/turnos/{t.pk}/').data
        assert d['puede_reprogramar'] is False
        assert 'venció' in d['motivo_bloqueo_reprogramar']
        assert '12/03/2027 a las 14:00' in d['motivo_bloqueo_reprogramar']
        r1 = _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40))
        r2 = _reprog_generico(c, t, ba(LUNES, 10, 40))
    assert r1.status_code == 403
    assert r2.status_code == 403
    assert 'venció' in str(r2.data)
    t.refresh_from_db()
    assert t.estado == Turno.Estado.CONFIRMADO


@pytest.mark.django_db
def test_pagada_no_aplica_48h(pagado):
    """Turno martes 9:00; lunes 13:00 faltan 20 h pero está dentro del plazo de 14 h."""
    c, u, p, m, rec, hs, t = pagado
    t.fecha_hora_inicio = ba(MARTES, 9)
    t.fecha_hora_fin = ba(MARTES, 9, 20)
    t.save(update_fields=['fecha_hora_inicio', 'fecha_hora_fin'])
    with _congelar(ba(LUNES, 13)):
        r = _reprog_generico(c, t, ba(MARTES, 11))
    assert r.status_code == 200, r.data
    assert r.data['aviso_reprogramacion'] == 'programado'  # intento, no entrega
    assert 'notificacion' not in r.data  # sin enlace WhatsApp en autogestión


@pytest.mark.django_db
def test_pagada_limite_de_una(pagado):
    c, u, p, m, rec, hs, t = pagado
    with _congelar(ba(VIERNES_ANTERIOR, 9)):
        r = _reprog_horario(c, t, hs[date(2027, 3, 18)], ba(date(2027, 3, 18), 10))
        assert r.status_code == 200, r.data
        nuevo = Turno.objects.get(pk=r.data['id'])
        d = c.get(f'/api/movil/turnos/{nuevo.pk}/').data
        assert d['puede_reprogramar'] is False
        assert 'única reprogramación' in d['motivo_bloqueo_reprogramar']
        assert _reprog_horario(c, nuevo, hs[date(2027, 3, 18)], ba(date(2027, 3, 18), 11)).status_code == 403
        assert _reprog_generico(c, nuevo, ba(date(2027, 3, 18), 11)).status_code == 403


@pytest.mark.django_db
def test_pagada_mismo_medico(pagado):
    c, u, p, m, rec, hs, t = pagado
    otro, orec, ohs = _medico('OtroClinico', m.especialidad, dias=[LUNES])
    with _congelar(ba(VIERNES_ANTERIOR, 9)):
        r = _reprog_generico(c, t, ba(LUNES, 11), medico_id=otro.pk)
        assert r.status_code == 400
        assert 'mismo médico' in str(r.data)
        r2 = _reprog_horario(c, t, ohs[LUNES], ba(LUNES, 11))
        assert r2.status_code == 400


@pytest.mark.django_db
def test_pagada_con_aceptacion_pendiente_bloqueada(pagado):
    c, u, p, m, rec, hs, t = pagado
    t.requiere_aceptacion_paciente = True
    t.estado = Turno.Estado.RESERVADO
    t.save(update_fields=['requiere_aceptacion_paciente', 'estado'])
    with _congelar(ba(VIERNES_ANTERIOR, 9)):
        d = c.get(f'/api/movil/turnos/{t.pk}/').data
        assert d['puede_reprogramar'] is False
        assert 'aceptá o rechazá' in d['motivo_bloqueo_reprogramar']
        assert d['puede_cancelar'] is True  # rechazo del horario propuesto por staff


@pytest.mark.django_db
def test_presencial_no_reagenda_por_app(esp):
    c, u, p = _login('M01-P1')
    m, rec, hs = _medico('Ventanilla', esp[0], dias=[LUNES])
    t = _turno(p, m, rec, ba(LUNES, 10), origen=Turno.Origen.PRESENCIAL)
    d = c.get(f'/api/movil/turnos/{t.pk}/').data
    assert d['puede_reprogramar'] is False
    assert 'ventanilla' in d['motivo_bloqueo_reprogramar']
    assert d['reprogramar_hasta'] is None
    assert _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40)).status_code == 403
    assert _reprog_generico(c, t, ba(LUNES, 10, 40)).status_code == 403


@pytest.mark.django_db
def test_presencial_con_pago_igual_bloqueado(esp):
    c, u, p = _login('M01-P2')
    m, rec, hs = _medico('Ventanilla2', esp[0], dias=[LUNES])
    t = _turno(p, m, rec, ba(LUNES, 10), origen=Turno.Origen.PRESENCIAL,
               modalidad_cobertura=Turno.ModalidadCobertura.PARTICULAR)
    _pagado(p, t)
    with _congelar(ba(VIERNES_ANTERIOR, 9)):
        assert _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40)).status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize('variante', ['sin_pago', 'pendiente', 'obra_social', 'pago_ajeno', 'garantia'])
def test_no_identificada_como_pagada_usa_compatibilidad(esp, variante):
    """Origen SISTEMA no implica pago: sin pago propio PAGADO/CONSULTA/PARTICULAR rige la política previa."""
    c, u, p = _login(f'M01-L-{variante}')
    m, rec, hs = _medico(f'Legacy{variante}', esp[0], dias=[LUNES])
    modalidad = (Turno.ModalidadCobertura.OBRA_SOCIAL if variante == 'obra_social'
                 else Turno.ModalidadCobertura.PARTICULAR)
    t = _turno(p, m, rec, ba(LUNES, 10), origen=Turno.Origen.SISTEMA, modalidad_cobertura=modalidad)
    if variante == 'pendiente':
        PagoReservaTurno.objects.create(paciente=p, turno=t, tipo='CONSULTA', estado='PENDIENTE')
    elif variante == 'obra_social':
        _pagado(p, t)
    elif variante == 'pago_ajeno':
        otro = Paciente.objects.create(nombre='Otro', apellido='Pac', dni=f'M01-OTRO-{variante}')
        PagoReservaTurno.objects.create(paciente=otro, turno=t, tipo='CONSULTA', estado='PAGADO')
    elif variante == 'garantia':
        PagoReservaTurno.objects.create(paciente=p, turno=t, tipo='GARANTIA_OS', estado='PAGADO')
    assert not politicas_turno.turno_es_consulta_pagada_app(t)
    # Viernes 20 h: vencido para la regla de pagadas (14 h), pero faltan 62 h (>48 h) → compatibilidad permite.
    with _congelar(ba(VIERNES_ANTERIOR, 20)):
        d = c.get(f'/api/movil/turnos/{t.pk}/').data
    assert d['puede_reprogramar'] is True
    assert d['reprogramar_hasta'] is None


# ============================================================== 3. aviso al paciente

@pytest.mark.django_db
@pytest.mark.parametrize('endpoint', ['horario', 'generico'])
def test_aviso_push_una_vez_tras_commit_sin_whatsapp(pagado, endpoint, django_capture_on_commit_callbacks):
    c, u, p, m, rec, hs, t = pagado
    with patch('turnos.notificar_reprogramacion._enviar_push_lote', return_value=1) as push, \
            patch('turnos.notificar_reprogramacion._intentar_twilio_whatsapp') as wa, \
            _congelar(ba(VIERNES_ANTERIOR, 9)):
        with django_capture_on_commit_callbacks(execute=False) as cbs:
            if endpoint == 'horario':
                r = _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40))
            else:
                r = _reprog_generico(c, t, ba(LUNES, 10, 40))
            assert r.status_code == 200, r.data
            push.assert_not_called()  # todavía no hubo commit
        for cb in cbs:
            cb()
    assert push.call_count == 1
    enviado = push.call_args.args[0]
    assert enviado.pk != t.pk  # aviso sobre el turno nuevo
    body = push.call_args.kwargs['body']
    assert 'reprogramado' in body and '15/03/2027 10:40' in body
    assert m.apellido not in body
    wa.assert_not_called()


@pytest.mark.django_db
def test_sin_aviso_si_reprogramacion_falla(pagado, django_capture_on_commit_callbacks):
    c, u, p, m, rec, hs, t = pagado
    with patch('turnos.notificar_reprogramacion._enviar_push_lote', return_value=1) as push, \
            _congelar(ba(VIERNES_ANTERIOR, 14, 0, 1)):
        with django_capture_on_commit_callbacks(execute=True) as cbs:
            assert _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40)).status_code == 403
            assert _reprog_generico(c, t, ba(LUNES, 10, 40)).status_code == 403
    assert cbs == []
    push.assert_not_called()


@pytest.mark.django_db
def test_sin_aviso_en_rollback(pagado, django_capture_on_commit_callbacks):
    from movil.views import TurnosMovil

    c, u, p, m, rec, hs, t = pagado
    vista = TurnosMovil()
    with patch('turnos.notificar_reprogramacion._enviar_push_lote', return_value=1) as push:
        with django_capture_on_commit_callbacks(execute=True) as cbs:
            with pytest.raises(RuntimeError):
                with transaction.atomic():
                    vista._programar_aviso_reprogramacion(u, t.pk)
                    raise RuntimeError('rollback')
    assert cbs == []
    push.assert_not_called()


@pytest.mark.django_db
def test_fallo_del_aviso_post_commit_no_vuelve_error_el_cambio(pagado, django_capture_on_commit_callbacks):
    c, u, p, m, rec, hs, t = pagado
    with patch('turnos.notificar_reprogramacion.avisar_reprogramacion_autogestion',
               side_effect=RuntimeError('canal caído')), _congelar(ba(VIERNES_ANTERIOR, 9)):
        with django_capture_on_commit_callbacks(execute=True) as cbs:
            r = _reprog_horario(c, t, hs[LUNES], ba(LUNES, 10, 40))
    assert r.status_code == 200, r.data
    assert [cb.__name__ for cb in cbs].count('_enviar') == 1
    t.refresh_from_db()
    assert t.estado == Turno.Estado.CANCELADO


@pytest.mark.django_db
def test_fallo_de_push_no_rompe(pagado):
    from turnos.notificar_reprogramacion import avisar_reprogramacion_autogestion

    *_, t = pagado
    with patch('turnos.notificar_reprogramacion._enviar_push_lote', side_effect=RuntimeError('x')):
        assert avisar_reprogramacion_autogestion(t) == 0


# ============================================ correcciones: mismo horario, lote push, carrera

@pytest.mark.django_db
@pytest.mark.parametrize('endpoint', ['horario', 'generico'])
@pytest.mark.parametrize('utc', [False, True])
def test_mismo_instante_rechazado_sin_mutar(pagado, endpoint, utc, django_capture_on_commit_callbacks):
    c, u, p, m, rec, hs, t = pagado
    inicio = ba(LUNES, 10)
    if utc:
        inicio = inicio.astimezone(ZoneInfo('UTC'))  # mismo instante, otro texto (13:00Z)
    with patch('turnos.notificar_reprogramacion._enviar_push_lote', return_value=1) as push, \
            _congelar(ba(VIERNES_ANTERIOR, 9)):
        with django_capture_on_commit_callbacks(execute=True) as cbs:
            if endpoint == 'horario':
                r = _reprog_horario(c, t, hs[LUNES], inicio)
            else:
                r = _reprog_generico(c, t, inicio)
    assert r.status_code == 400, r.data
    assert 'horario distinto' in str(r.data['detail'])
    t.refresh_from_db()
    assert t.estado == Turno.Estado.CONFIRMADO
    assert t.reprogramaciones_paciente == 0
    assert t.fecha_hora_inicio == ba(LUNES, 10)
    assert Turno.objects.filter(paciente=p).count() == 1
    assert not HistorialReprogramacionTurno.objects.filter(turno_anterior=t).exists()
    assert [cb.__name__ for cb in cbs].count('_enviar') == 0
    push.assert_not_called()


def test_mismo_instante_normalizado():
    actual = ba(LUNES, 10)
    assert politicas_turno.mismo_instante('2027-03-15T13:00:00Z', actual)
    assert politicas_turno.mismo_instante('2027-03-15T10:00:00.400-03:00', actual)
    assert politicas_turno.mismo_instante(actual.astimezone(ZoneInfo('UTC')), actual)
    assert not politicas_turno.mismo_instante('2027-03-15T10:20:00-03:00', actual)
    assert not politicas_turno.mismo_instante('no-es-fecha', actual)
    assert not politicas_turno.mismo_instante('', actual)


class _RespExpo:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return {'data': self._data}


def _dispositivos(u, tokens):
    from movil.models import DispositivoPush, SesionMovil

    sesion = SesionMovil.objects.filter(user=u).first()
    return [
        DispositivoPush.objects.create(sesion=sesion, token=tk, plataforma='android')
        for tk in tokens
    ]


@pytest.mark.django_db
def test_push_autogestion_un_solo_lote_con_tiempo_acotado(pagado, settings, caplog):
    from movil.models import DispositivoPush
    from turnos import notificar_reprogramacion as nr

    settings.MOBILE_PUSH_ENABLED = True
    c, u, p, m, rec, hs, t = pagado
    _dispositivos(u, ['ExpoPushToken[a1]', 'ExpoPushToken[b2]', 'ExponentPushToken[c3]', 'basura'])
    tickets = [
        {'status': 'ok'},
        {'status': 'error', 'details': {'error': 'DeviceNotRegistered'}},
        {'status': 'error', 'details': {'error': 'MessageRateExceeded'}},
    ]
    with patch('turnos.notificar_reprogramacion.requests.post',
               return_value=_RespExpo(tickets)) as post:
        aceptados = nr.avisar_reprogramacion_autogestion(t)
    assert post.call_count == 1  # un solo POST por operación
    kwargs = post.call_args.kwargs
    assert sum(kwargs['timeout']) < 15  # por debajo del timeout del cliente
    lote = kwargs['json']
    assert isinstance(lote, list) and len(lote) == 3  # sin el token inválido
    assert len({msg['to'] for msg in lote}) == 3  # sin repetir tokens
    assert m.apellido not in lote[0]['body']
    assert aceptados == 1  # aceptado por Expo, no "entregado"
    assert not DispositivoPush.objects.get(token=lote[1]['to']).activo
    assert DispositivoPush.objects.get(token=lote[2]['to']).activo
    for rec_log in caplog.records:
        assert 'ExpoPushToken' not in rec_log.getMessage()


@pytest.mark.django_db
def test_push_autogestion_fallo_o_desactivado_no_cuenta(pagado, settings, caplog):
    import requests as rq

    from turnos import notificar_reprogramacion as nr

    c, u, p, m, rec, hs, t = pagado
    _dispositivos(u, ['ExpoPushToken[z9]'])
    settings.MOBILE_PUSH_ENABLED = False
    with patch('turnos.notificar_reprogramacion.requests.post') as post:
        assert nr.avisar_reprogramacion_autogestion(t) == 0
    post.assert_not_called()
    settings.MOBILE_PUSH_ENABLED = True
    with patch('turnos.notificar_reprogramacion.requests.post',
               side_effect=rq.Timeout('lento ExpoPushToken[z9]')) as post:
        assert nr.avisar_reprogramacion_autogestion(t) == 0
    assert post.call_count == 1  # sin reintentos que alarguen la respuesta
    for rec_log in caplog.records:
        assert 'ExpoPushToken' not in rec_log.getMessage()


@pytest.mark.django_db
def test_push_secretaria_sin_cambios(pagado, settings):
    """El flujo de secretaría conserva su envío previo (no usa el lote de autogestión)."""
    from turnos import notificar_reprogramacion as nr

    c, u, p, m, rec, hs, t = pagado
    with patch('turnos.notificar_reprogramacion._enviar_push', return_value=0) as push, \
            patch('turnos.notificar_reprogramacion._enviar_push_lote') as lote:
        nr.notificar_reprogramacion(t)
    push.assert_called_once_with(t)
    lote.assert_not_called()


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('modo', ['reprog_reprog', 'reserva_reprog'])
def test_carrera_paciente_dos_especialidades_postgres(modo):
    """Dos consultas de especialidades distintas compiten por horarios incompatibles
    (separación de 30 min) con médicos y consultorios distintos: prospera una sola."""
    if connection.vendor != 'postgresql':
        pytest.skip('Requiere PostgreSQL real (select_for_update).')
    from turnos import paciente_reserva

    # Paciente.dni es varchar(20): DNI ficticio corto y distinto por caso.
    c, u, p = _login({'reprog_reprog': 'M01R2-RR', 'reserva_reprog': 'M01R2-RS'}[modo])
    e1 = Especialidad.objects.create(nombre=f'Cardio race {modo}')
    e2 = Especialidad.objects.create(nombre=f'Derma race {modo}')
    a, ra, ha = _medico(f'RaceA{modo}', e1, dias=[LUNES, MARTES])
    b, rb, hb = _medico(f'RaceB{modo}', e2, dias=[LUNES, MARTES])
    ta = _turno(p, a, ra, ba(MARTES, 9))
    tb = None
    if modo == 'reprog_reprog':
        tb = _turno(p, b, rb, ba(MARTES, 12))
    token = c._credentials['HTTP_AUTHORIZATION']
    # Barrera justo antes del cerrojo del paciente: sin él, ambas validarían a la vez.
    barrera = threading.Barrier(2, timeout=10)
    original = paciente_reserva.bloquear_paciente

    def bloquear_con_barrera(paciente):
        # Sin tragar BrokenBarrierError: si la barrera se rompe, el hilo lo registra.
        barrera.wait()
        return original(paciente)

    resultados = {}
    errores = []

    def correr(nombre, fn):
        cli = APIClient()
        cli.credentials(HTTP_AUTHORIZATION=token)
        try:
            r = fn(cli)
            resultados[nombre] = (r.status_code, str(getattr(r, 'data', '')))
        except BaseException as exc:  # noqa: BLE001 - se re-afirma en el hilo principal
            errores.append((nombre, repr(exc)))
        finally:
            connection.close()

    def mover_a(cli):  # A: martes 9:00 → lunes 10:00
        return _reprog_horario(cli, ta, ha[LUNES], ba(LUNES, 10))

    def segunda(cli):  # B a lunes 10:40 (fin A 10:20 + 20 min < 30): incompatible
        if modo == 'reprog_reprog':
            return _reprog_horario(cli, tb, hb[LUNES], ba(LUNES, 10, 40))
        return _reservar(cli, hb[LUNES], ba(LUNES, 10, 40))

    with patch.object(paciente_reserva, 'bloquear_paciente', side_effect=bloquear_con_barrera):
        hilos = [threading.Thread(target=correr, args=('a', mover_a)),
                 threading.Thread(target=correr, args=('b', segunda))]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(timeout=30)
    assert not any(h.is_alive() for h in hilos), 'hilos colgados'
    assert errores == [], errores
    assert set(resultados) == {'a', 'b'}, resultados
    codigos = sorted(v[0] for v in resultados.values())
    assert codigos in ([200, 400], [201, 400]), resultados
    exitos = [k for k, v in resultados.items() if v[0] in (200, 201)]
    perdedor = next(v for v in resultados.values() if v[0] == 400)
    assert '30 minutos' in perdedor[1], resultados
    activos = Turno.objects.filter(paciente=p, estado__in=['RESERVADO', 'CONFIRMADO'])
    if exitos == ['b']:
        ta.refresh_from_db()
        assert ta.estado == Turno.Estado.CONFIRMADO and ta.fecha_hora_inicio == ba(MARTES, 9)
    elif tb is not None:
        tb.refresh_from_db()
        assert tb.estado == Turno.Estado.CONFIRMADO and tb.fecha_hora_inicio == ba(MARTES, 12)
    assert activos.count() == (2 if modo == 'reprog_reprog' else (2 if exitos == ['b'] else 1))
