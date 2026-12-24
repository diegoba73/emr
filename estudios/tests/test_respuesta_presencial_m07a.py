"""TURNOS-M07a: «Sí, asistiré» / «No asistiré» en turnos PRESENCIAL de estudio.

«No asistiré» NO anula la indicación: el turno queda CANCELADO, el estudio sigue
CONFIRMADO con la referencia al turno, la sesión vuelve a PENDIENTE y ventanilla
puede reasignarla (historial anterior → nuevo). Datos ficticios; reloj de negocio
fijado con ``movil.politicas_turno._ahora``.
"""
from __future__ import annotations

import threading
from datetime import datetime, time, timedelta

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from estudios.models import EstudioComplementario, HistorialTurnoSesionActividad, SesionActividad
from estudios.services import (
    ACCION_AUDIT_NO_ASISTENCIA,
    MOTIVO_REASIGNACION_NO_ASISTENCIA,
    anular_estudio,
    asignar_turno_estudio,
)
from movil.politicas_turno import TZ_TURNOS
from turnos.models import Turno

TZ = TZ_TURNOS


def _dia(offset=10):
    d = timezone.localdate() + timedelta(days=offset)
    while d.weekday() != 2:
        d += timedelta(days=1)
    return d


def _ba(d, h=0, m=0, s=0):
    return datetime.combine(d, time(h, m, s), tzinfo=TZ)


def _vispera(t, h=12):
    return _ba(timezone.localtime(t.fecha_hora_inicio, TZ).date() - timedelta(days=1), h)


@pytest.fixture
def reloj(monkeypatch):
    estado = {'ahora': None}
    monkeypatch.setattr(
        'movil.politicas_turno._ahora', lambda: estado['ahora'] or timezone.now()
    )
    return lambda momento: estado.__setitem__('ahora', momento)


def _movil(paciente):
    cache.clear()
    c = APIClient()
    r = c.post(
        '/api/movil/login/', {'username': paciente.user.username, 'password': 'x'}, format='json'
    )
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c


def _responder(c, t, respuesta, inicio=None):
    return c.post(
        f'/api/movil/turnos/{t.pk}/respuesta-asistencia/',
        {
            'respuesta': respuesta,
            'inicio': (inicio or t.fecha_hora_inicio).isoformat(),
            'confirmar_liberacion': True,
        },
        format='json',
    )


def _asignar(estudio, admin_user, recurso_sala, medico, *, dia, hora=10, sesion_id=None,
             estado_turno=Turno.Estado.RESERVADO, presencial=True, cobertura='OBRA_SOCIAL'):
    ini = _ba(dia, hora)
    asignar_turno_estudio(
        estudio, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), medico=medico, sesion_id=sesion_id,
        estado_turno=estado_turno,
    )
    if sesion_id is not None:
        turno = SesionActividad.objects.get(pk=sesion_id).turno
    else:
        estudio.refresh_from_db()
        turno = estudio.turno
    if presencial:
        Turno.objects.filter(pk=turno.pk).update(
            origen=Turno.Origen.PRESENCIAL, modalidad_cobertura=cobertura
        )
    turno.refresh_from_db()
    return turno


def _multi(paciente, tipo_estudio, admin_user, medico, n=2):
    e = EstudioComplementario(
        paciente=paciente, tipo_estudio=tipo_estudio, practica=tipo_estudio.practica,
        estado=EstudioComplementario.Estado.SOLICITADO, creado_por=admin_user,
        medico_solicitante=medico, permite_multi_sesion=True,
        tipo_actividad=EstudioComplementario.TipoActividad.ESTUDIO,
    )
    e.save()
    sesiones = [
        SesionActividad.objects.create(
            estudio=e, numero_sesion=i, estado_sesion=SesionActividad.EstadoSesion.PENDIENTE
        )
        for i in range(1, n + 1)
    ]
    return e, sesiones


# ============================================================ monosesión

@pytest.mark.django_db
def test_mono_si_asistire_conserva_estudio_y_sesion(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    t = _asignar(estudio_solicitado, admin_user, recurso_sala, medico, dia=_dia())
    reloj(_vispera(t))
    r = _responder(_movil(estudio_solicitado.paciente), t, 'ASISTIRE')
    assert r.status_code == 200, r.data
    assert r.data['applied'] is True
    t.refresh_from_db()
    estudio_solicitado.refresh_from_db()
    sesion = SesionActividad.objects.get(estudio=estudio_solicitado, numero_sesion=1)
    assert t.estado == 'CONFIRMADO' and t.asistencia_confirmada_en is not None
    assert estudio_solicitado.estado == 'CONFIRMADO' and estudio_solicitado.turno_id == t.pk
    assert sesion.estado_sesion == 'PROGRAMADA' and sesion.turno_id == t.pk


@pytest.mark.django_db
def test_mono_no_asistire_no_anula_y_permite_reasignar(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    e = estudio_solicitado
    t = _asignar(e, admin_user, recurso_sala, medico, dia=_dia())
    c = _movil(e.paciente)
    reloj(_vispera(t, 15))
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 200, r.data
    assert r.data['applied'] is True and r.data['estado'] == 'CANCELADO'

    t.refresh_from_db()
    e.refresh_from_db()
    sesion = SesionActividad.objects.get(estudio=e, numero_sesion=1)
    assert t.estado == 'CANCELADO'
    assert e.estado == 'CONFIRMADO'  # indicación intacta (sin anular_estudio)
    assert e.turno_id == t.pk  # conserva la referencia al turno cancelado
    assert sesion.estado_sesion == 'PENDIENTE' and sesion.turno_id == t.pk
    ev = AuditEvent.objects.get(
        entity_type='estudios.EstudioComplementario', entity_id=str(e.pk),
        metadata__accion=ACCION_AUDIT_NO_ASISTENCIA,
    )
    assert ev.metadata['turno_id'] == t.pk and ev.metadata['sesion_id'] == sesion.pk
    assert e.paciente.dni not in str(ev.metadata)

    # Idempotente.
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 200 and r.data['applied'] is False
    # Opuesta tras liberar: conflicto.
    r = _responder(c, t, 'ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'

    # Ventanilla reasigna esa sesión pendiente (sin estado_turno explícito).
    ini = _ba(_dia(), 12)
    asignar_turno_estudio(
        e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), medico=medico,
    )
    e.refresh_from_db()
    sesion.refresh_from_db()
    nuevo = sesion.turno
    assert nuevo.pk != t.pk and e.turno_id == nuevo.pk
    assert sesion.estado_sesion == 'PROGRAMADA'
    # Conserva PRESENCIAL y cobertura; vuelve a RESERVADO (segundo aviso).
    assert nuevo.origen == 'PRESENCIAL' and nuevo.modalidad_cobertura == 'OBRA_SOCIAL'
    assert nuevo.estado == 'RESERVADO'
    h = HistorialTurnoSesionActividad.objects.get(sesion=sesion)
    assert h.turno_anterior_id == t.pk and h.turno_nuevo_id == nuevo.pk
    assert h.motivo == MOTIVO_REASIGNACION_NO_ASISTENCIA

    # El turno anterior ya no admite respuesta; el nuevo recibe su propio aviso.
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'horario_cambiado'
    reloj(_vispera(nuevo, 13))
    aviso = c.get(f'/api/movil/turnos/{nuevo.pk}/').data['aviso_asistencia']
    assert aviso['tipo'] == 'PRESENCIAL' and aviso['elegible'] is True

    # Una sola reasignación por ese vínculo.
    with pytest.raises(DjangoValidationError):
        asignar_turno_estudio(
            e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini + timedelta(hours=2),
            fecha_hora_fin=ini + timedelta(hours=2, minutes=20), medico=medico,
        )


@pytest.mark.django_db
def test_mono_estudio_anulado_por_staff_es_conflicto(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    e = estudio_solicitado
    t = _asignar(e, admin_user, recurso_sala, medico, dia=_dia())
    anular_estudio(e, user=admin_user, motivo='Indicación suspendida')
    t.refresh_from_db()
    assert t.estado == 'CANCELADO'
    reloj(_vispera(t, 13))
    r = _responder(_movil(e.paciente), t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] in ('no_vigente', 'horario_cambiado')
    assert not AuditEvent.objects.filter(metadata__accion=ACCION_AUDIT_NO_ASISTENCIA).exists()


@pytest.mark.django_db
def test_turno_cancelado_sin_evidencia_no_se_reasigna_ni_se_atribuye(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    """Sesión PENDIENTE + turno CANCELADO sin la respuesta del paciente: ni el
    paciente lo ve como reintento ni ventanilla puede usar la excepción M07a."""
    e = estudio_solicitado
    t = _asignar(e, admin_user, recurso_sala, medico, dia=_dia())
    Turno.objects.filter(pk=t.pk).update(estado=Turno.Estado.CANCELADO)
    SesionActividad.objects.filter(estudio=e).update(
        estado_sesion=SesionActividad.EstadoSesion.PENDIENTE
    )
    reloj(_vispera(t, 13))
    r = _responder(_movil(e.paciente), t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'
    ini = _ba(_dia(), 12)
    with pytest.raises(DjangoValidationError):
        asignar_turno_estudio(
            e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
            fecha_hora_fin=ini + timedelta(minutes=20), medico=medico,
        )
    assert not HistorialTurnoSesionActividad.objects.exists()


@pytest.mark.django_db
def test_mono_horario_movido_y_sesion_modificada(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    e = estudio_solicitado
    t = _asignar(e, admin_user, recurso_sala, medico, dia=_dia())
    c = _movil(e.paciente)
    visto = t.fecha_hora_inicio
    reloj(_vispera(t, 13))
    Turno.objects.filter(pk=t.pk).update(
        fecha_hora_inicio=visto + timedelta(hours=1),
        fecha_hora_fin=visto + timedelta(hours=1, minutes=20),
    )
    r = _responder(c, t, 'NO_ASISTIRE', inicio=visto)
    assert r.status_code == 409 and r.data['code'] == 'horario_cambiado'

    # Estado de sesión modificado (p. ej. ya realizada): conflicto controlado, no 500.
    t.refresh_from_db()
    SesionActividad.objects.filter(estudio=e).update(
        estado_sesion=SesionActividad.EstadoSesion.REALIZADA
    )
    r = _responder(c, t, 'NO_ASISTIRE')
    assert r.status_code == 409 and r.data['code'] == 'no_vigente'
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'


@pytest.mark.django_db
def test_estudio_otro_paciente_404_y_sin_cambios(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico, otro_paciente
):
    t = _asignar(estudio_solicitado, admin_user, recurso_sala, medico, dia=_dia())
    reloj(_vispera(t, 13))
    r = _responder(_movil(otro_paciente), t, 'NO_ASISTIRE')
    assert r.status_code == 404
    t.refresh_from_db()
    assert t.estado == 'RESERVADO'


# ============================================================ multisesión

@pytest.mark.django_db
def test_multi_no_asistire_solo_libera_esa_sesion_y_reasigna(
    reloj, paciente, tipo_estudio, admin_user, recurso_sala, medico
):
    e, (s1, s2) = _multi(paciente, tipo_estudio, admin_user, medico)
    t1 = _asignar(e, admin_user, recurso_sala, medico, dia=_dia(), hora=9, sesion_id=s1.pk)
    t2 = _asignar(e, admin_user, recurso_sala, medico, dia=_dia(17), hora=9, sesion_id=s2.pk)
    c = _movil(paciente)
    reloj(_vispera(t1, 12))
    r = _responder(c, t1, 'NO_ASISTIRE')
    assert r.status_code == 200, r.data
    s1.refresh_from_db()
    s2.refresh_from_db()
    e.refresh_from_db()
    t2.refresh_from_db()
    assert s1.estado_sesion == 'PENDIENTE' and s1.turno_id == t1.pk
    assert s2.estado_sesion == 'PROGRAMADA' and s2.turno_id == t2.pk and t2.estado == 'RESERVADO'
    assert e.estado == 'CONFIRMADO'
    assert e.turno_id == t2.pk  # espejo D5: un solo turno vigente

    # «Sí, asistiré» en la otra sesión, más adelante.
    reloj(_vispera(t2, 12))
    r = _responder(c, t2, 'ASISTIRE')
    assert r.status_code == 200 and r.data['applied'] is True
    t2.refresh_from_db()
    assert t2.estado == 'CONFIRMADO'

    # Reasignación en ventanilla de la sesión pendiente.
    ini = _ba(_dia(), 15)
    asignar_turno_estudio(
        e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), medico=medico, sesion_id=s1.pk,
    )
    s1.refresh_from_db()
    assert s1.turno_id != t1.pk and s1.estado_sesion == 'PROGRAMADA'
    assert s1.turno.origen == 'PRESENCIAL' and s1.turno.estado == 'RESERVADO'
    h = HistorialTurnoSesionActividad.objects.get(sesion=s1)
    assert (h.turno_anterior_id, h.turno_nuevo_id) == (t1.pk, s1.turno_id)
    # La otra sesión no se tocó.
    s2.refresh_from_db()
    assert s2.turno_id == t2.pk and not HistorialTurnoSesionActividad.objects.filter(sesion=s2).exists()


@pytest.mark.django_db
def test_multi_sesion_con_turno_vigente_no_se_pisa(
    paciente, tipo_estudio, admin_user, recurso_sala, medico
):
    e, (s1, _s2) = _multi(paciente, tipo_estudio, admin_user, medico)
    _asignar(e, admin_user, recurso_sala, medico, dia=_dia(), hora=9, sesion_id=s1.pk)
    ini = _ba(_dia(), 15)
    with pytest.raises(DjangoValidationError):
        asignar_turno_estudio(
            e, user=admin_user, recurso=recurso_sala, fecha_hora_inicio=ini,
            fecha_hora_fin=ini + timedelta(minutes=20), medico=medico, sesion_id=s1.pk,
        )


# ============================================================ concurrencia (PostgreSQL)

@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(
    connection.vendor != 'postgresql', reason='Requiere PostgreSQL (select_for_update real).'
)
def test_concurrente_respuestas_opuestas_un_solo_efecto(
    reloj, estudio_solicitado, admin_user, recurso_sala, medico
):
    e = estudio_solicitado
    t = _asignar(e, admin_user, recurso_sala, medico, dia=_dia())
    reloj(_vispera(t, 13))
    clientes = [_movil(e.paciente), _movil(e.paciente)]
    barrera = threading.Barrier(2)
    resultados, errores = [None, None], []

    def correr(i, respuesta):
        from django.db import connection as conn

        try:
            barrera.wait(timeout=10)
            r = _responder(clientes[i], t, respuesta)
            resultados[i] = (r.status_code, (r.data or {}).get('code'))
        except BaseException as exc:  # noqa: BLE001 - se re-afirma abajo
            errores.append(repr(exc))
        finally:
            conn.close()

    hilos = [
        threading.Thread(target=correr, args=(0, 'ASISTIRE')),
        threading.Thread(target=correr, args=(1, 'NO_ASISTIRE')),
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert not errores, errores
    codigos = sorted(r[0] for r in resultados)
    assert codigos == [200, 409], resultados
    t.refresh_from_db()
    assert t.estado in ('CONFIRMADO', 'CANCELADO')
    assert AuditEvent.objects.filter(metadata__accion='respuesta_asistencia_paciente').count() == 1
