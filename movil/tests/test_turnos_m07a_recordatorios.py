"""TURNOS-M07a: recordatorios push por tipo de aviso (transporte simulado, sin red).

PRESENCIAL y PAGADO_APP: sin aviso de 48 hs ni «confirmalo»; un solo aviso de la
víspera desde las 12:00 (Buenos Aires), revalidado en cada envío/reintento con el
reloj leído tras el cerrojo; TTL acotado a la medianoche y, si ofrece reagendar, al
límite M01-M03. «Estoy en sala» sin cambios.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, time, timedelta
from unittest.mock import Mock, patch

import pytest
from django.utils import timezone

from medicos.models import Feriado, Medico
from movil.authentication import token_hash
from movil.models import DispositivoPush, PagoReservaTurno, RecordatorioTurno, SesionMovil
from movil.politicas_turno import TZ_TURNOS
from movil.recordatorios import (
    enviar_pendientes,
    preparar_recordatorios,
    preparar_recordatorios_asistencia_vispera,
    preparar_recordatorios_estoy_en_sala,
)
from pacientes.models import Paciente
from turnos.models import Recurso, Turno
from usuarios.models import User

pytestmark = pytest.mark.django_db


def _uid():
    return uuid.uuid4().hex[:8]


def _ba(d, h=0, m=0, s=0):
    return datetime.combine(d, time(h, m, s), tzinfo=TZ_TURNOS)


def _proximo(weekday, desde=10):
    d = timezone.localdate() + timedelta(days=desde)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


@pytest.fixture(autouse=True)
def push_on(settings):
    settings.MOBILE_PUSH_ENABLED = True
    return settings


def _paciente_con_push():
    u = User.objects.create_user(username=f'r7_{_uid()}', password='x', rol='paciente')
    p = Paciente.objects.create(user=u, nombre='R', apellido='M07a', dni=f'R{_uid()}')
    s = SesionMovil.objects.create(
        user=u, token_hash=token_hash(secrets.token_urlsafe(16)),
        expira_en=timezone.now() + timedelta(days=60),
    )
    DispositivoPush.objects.create(sesion=s, token=f'ExpoPushToken[{_uid()}]', plataforma='android')
    return u, p


def _turno(dia, *, origen=Turno.Origen.PRESENCIAL, estado=Turno.Estado.RESERVADO,
           pagado=False, hora=10):
    _u, p = _paciente_con_push()
    m = Medico.objects.create(nombre='M', apellido='R7', matricula=f'R7-{_uid()}')
    rec = Recurso.objects.create(
        nombre=f'C {_uid()}', ubicacion='CEHTA', tipo_recurso='CONSULTORIO', activo=True
    )
    inicio = _ba(dia, hora)
    t = Turno.objects.create(
        paciente=p, medico=m, recurso=rec, fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado=estado, origen=origen,
        modalidad_cobertura='PARTICULAR' if pagado else '',
    )
    if pagado:
        PagoReservaTurno.objects.create(
            paciente=p, turno=t, tipo=PagoReservaTurno.Tipo.CONSULTA,
            estado=PagoReservaTurno.Estado.PAGADO,
        )
    return t


def _ok():
    return patch(
        'movil.recordatorios.requests.post',
        return_value=Mock(json=lambda: {'data': {'status': 'ok', 'id': f't-{_uid()}'}}),
    )


def _enviado(send):
    assert send.call_count == 1
    return send.call_args.kwargs['json']


def _pagado(dia):
    return _turno(dia, origen=Turno.Origen.SISTEMA, estado=Turno.Estado.CONFIRMADO, pagado=True)


# ============================================================ preparación

@pytest.mark.parametrize('tipo', ['presencial', 'pagado'])
def test_sin_48h_ni_confirmar_solo_vispera(tipo):
    dia = _proximo(2)
    t = _turno(dia) if tipo == 'presencial' else _pagado(dia)
    # 48 hs antes y días antes: nada de ASISTENCIA ni CONFIRMAR_TURNO.
    for momento in (_ba(dia - timedelta(days=2), 10), _ba(dia - timedelta(days=5), 11)):
        preparar_recordatorios(now=momento)
    assert not RecordatorioTurno.objects.filter(turno=t).exclude(
        tipo=RecordatorioTurno.Tipo.ASISTENCIA_VISPERA
    ).exists()
    vispera = dia - timedelta(days=1)
    # Franja de envío abierta (10:00) pero antes de las 12:00: no.
    assert preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 11, 59, 59)) == 0
    assert preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 12)) == 1
    # Sin duplicados.
    assert preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 15)) == 0
    assert RecordatorioTurno.objects.filter(turno=t).count() == 1


def test_presencial_ya_respondido_o_con_propuesta_no_recibe_vispera():
    dia = _proximo(2)
    t1 = _turno(dia)
    Turno.objects.filter(pk=t1.pk).update(asistencia_confirmada_en=timezone.now())
    t2 = _turno(dia, hora=11)
    Turno.objects.filter(pk=t2.pk).update(requiere_aceptacion_paciente=True)
    assert preparar_recordatorios_asistencia_vispera(now=_ba(dia - timedelta(days=1), 13)) == 0


def test_estoy_en_sala_se_conserva_para_presencial():
    dia = _proximo(2)
    t = _turno(dia)
    assert preparar_recordatorios_estoy_en_sala(now=t.fecha_hora_inicio - timedelta(minutes=30)) == 1
    with _ok() as send:
        assert enviar_pendientes(now=t.fecha_hora_inicio - timedelta(minutes=30)) == 1
    assert _enviado(send)['data']['tipo'] == 'estoy_en_sala'


# ============================================================ envío y reintento

def test_presencial_cuerpo_y_ttl_hasta_medianoche():
    dia = _proximo(2)
    t = _turno(dia)
    vispera = dia - timedelta(days=1)
    assert preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 12)) == 1
    with _ok() as send:
        assert enviar_pendientes(now=_ba(vispera, 12)) == 1
    payload = _enviado(send)
    assert 'Mañana a las 10:00' in payload['body']
    assert 'asistir' in payload['body']
    assert 'reagend' not in payload['body'].lower()
    assert payload['data']['tipo'] == 'asistencia_presencial'
    assert payload['ttl'] == 12 * 3600  # 12:00 → 00:00, nunca hasta el turno
    assert str(t.paciente.dni) not in str(payload)


def test_pagado_ofrece_reagendar_antes_del_limite_con_ttl_al_limite():
    dia = _proximo(2)  # miércoles; límite: martes 14:00:00
    _pagado(dia)
    vispera = dia - timedelta(days=1)
    preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 12))
    with _ok() as send:
        assert enviar_pendientes(now=_ba(vispera, 12)) == 1
    payload = _enviado(send)
    assert payload['data'] == {**payload['data'], 'tipo': 'recordatorio_turno', 'puede_reagendar': True}
    assert 'reagendarlo' in payload['body'] and '14:00' in payload['body']
    assert 'asistir' not in payload['body'] and 'confirm' not in payload['body'].lower()
    assert payload['ttl'] == 2 * 3600 + 1  # hasta 14:00:00 inclusive


def test_pagado_reintento_tras_el_limite_no_ofrece_reagendar():
    dia = _proximo(2)
    _pagado(dia)
    vispera = dia - timedelta(days=1)
    preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 12))
    falla = Mock(side_effect=__import__('requests').ConnectionError('sin red'))
    with patch('movil.recordatorios.requests.post', falla):
        assert enviar_pendientes(now=_ba(vispera, 12)) == 0
    r = RecordatorioTurno.objects.get()
    assert r.estado == 'PENDIENTE'
    with _ok() as send:
        assert enviar_pendientes(now=_ba(vispera, 14, 0, 1)) == 1
    payload = _enviado(send)
    assert payload['data']['puede_reagendar'] is False
    assert 'reagend' not in payload['body'].lower()
    assert payload['ttl'] == int((_ba(dia) - _ba(vispera, 14, 0, 1)).total_seconds())


@pytest.mark.parametrize('tipo', ['presencial', 'pagado'])
def test_reintento_pasada_la_medianoche_se_omite(tipo):
    dia = _proximo(2)
    _turno(dia) if tipo == 'presencial' else _pagado(dia)
    vispera = dia - timedelta(days=1)
    preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 20))
    with _ok() as send:
        assert enviar_pendientes(now=_ba(dia, 0, 0, 1)) == 0
    assert send.call_count == 0
    assert RecordatorioTurno.objects.get().estado == 'OMITIDO'


def test_pagado_turno_lunes_limite_viernes_vispera_domingo_sin_reagendar():
    lunes = _proximo(0)
    _pagado(lunes)
    domingo = lunes - timedelta(days=1)
    assert preparar_recordatorios_asistencia_vispera(now=_ba(domingo, 12)) == 1
    with _ok() as send:
        assert enviar_pendientes(now=_ba(domingo, 12)) == 1
    payload = _enviado(send)
    assert payload['data']['puede_reagendar'] is False  # venció el viernes 14:00
    assert 'Mañana' in payload['body'] and 'reagend' not in payload['body'].lower()


def test_pagado_feriado_en_la_vispera_corre_el_limite_al_habil_anterior():
    miercoles = _proximo(2)
    martes = miercoles - timedelta(days=1)
    Feriado.objects.create(fecha=martes, nombre='Feriado ficticio', activo=True)
    _pagado(miercoles)
    preparar_recordatorios_asistencia_vispera(now=_ba(martes, 12))
    with _ok() as send:
        assert enviar_pendientes(now=_ba(martes, 12)) == 1
    assert _enviado(send)['data']['puede_reagendar'] is False  # límite: lunes 14:00


def test_presencial_respondido_antes_del_envio_se_omite():
    dia = _proximo(2)
    t = _turno(dia)
    vispera = dia - timedelta(days=1)
    preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 12))
    Turno.objects.filter(pk=t.pk).update(
        estado=Turno.Estado.CONFIRMADO, asistencia_confirmada_en=timezone.now()
    )
    with _ok() as send:
        assert enviar_pendientes(now=_ba(vispera, 12, 5)) == 0
    assert send.call_count == 0
    assert RecordatorioTurno.objects.get().estado == 'OMITIDO'


def test_reloj_se_relee_despues_del_cerrojo():
    """Sin reloj explícito, la vigencia usa la hora leída tras bloquear (no la del lote)."""
    dia = _proximo(2)
    _turno(dia)
    vispera = dia - timedelta(days=1)
    assert preparar_recordatorios_asistencia_vispera(now=_ba(vispera, 20, 59)) == 1
    import movil.recordatorios as rec

    lecturas = iter([_ba(vispera, 23, 59, 59), _ba(dia, 0, 0, 5)])

    class Reloj:
        def __getattr__(self, nombre):
            return getattr(timezone, nombre)

        @staticmethod
        def now():
            return next(lecturas)

    with patch.object(rec, 'timezone', Reloj()), _ok() as send:
        assert rec.enviar_pendientes() == 0
    assert send.call_count == 0
    assert RecordatorioTurno.objects.get().estado == 'OMITIDO'


def test_legacy_sin_cambios_48h_y_vispera():
    from movil.recordatorios import preparar_recordatorios_asistencia

    dia = _proximo(2)
    t = _turno(dia, origen=Turno.Origen.SISTEMA, estado=Turno.Estado.CONFIRMADO)
    assert preparar_recordatorios_asistencia(now=t.fecha_hora_inicio - timedelta(hours=47)) == 1
    with _ok() as send:
        assert enviar_pendientes(now=t.fecha_hora_inicio - timedelta(hours=47)) == 1
    assert _enviado(send)['data']['tipo'] == 'asistencia'
