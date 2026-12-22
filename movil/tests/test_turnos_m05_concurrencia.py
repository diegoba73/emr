"""TURNOS-M05/M05c: concurrencia real (solo PostgreSQL; se salta en SQLite).

Retenciones simultáneas, alta de secretaría vs retención en transacciones
independientes, verificaciones concurrentes y unicidad de la referencia por CBU.
"""
from __future__ import annotations

import threading

import pytest
from django.db import connection

from movil import reserva_online as svc
from movil.models import AccionRetencion, PagoReservaTurno, RetencionTurnoCBU
from movil.tests.test_turnos_m05 import (
    CBU_OK,
    CBU_OK_2,
    _at,
    _entorno,
    _img,
    _movil,
    _paciente,
    _reservar,
    _secretaria,
    _subir,
    _user,
)
from turnos.models import Turno

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Requiere PostgreSQL (select_for_update real).'),
]


def _en_paralelo(funciones):
    """Corre cada función en su hilo/conexión. Los errores inesperados (incluida una
    barrera rota) NO se silencian: se re-afirman en el hilo principal."""
    barrera = threading.Barrier(len(funciones))
    resultados = [None] * len(funciones)
    errores = []

    def correr(i, fn):
        from django.db import connection as conn

        try:
            barrera.wait(timeout=10)
            resultados[i] = fn()
        except svc.ReservaError as exc:
            resultados[i] = exc.code
        except BaseException as exc:  # noqa: BLE001 - se re-afirma abajo
            errores.append((i, repr(exc)))
        finally:
            conn.close()

    hilos = [threading.Thread(target=correr, args=(i, fn)) for i, fn in enumerate(funciones)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert not any(h.is_alive() for h in hilos), 'hilos colgados'
    assert errores == [], errores
    return resultados


def _en_revision(env, dni, hh=9):
    u, p = _paciente(dni)
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], hh))
    assert _subir(c, ret['id'], _img()).status_code == 201
    return p, ret['id']


def _resultado(r):
    return ('ok', r.aplicada) if isinstance(r, svc.ResultadoConfirmacion) else r


def test_alta_secretaria_y_retencion_en_transacciones_independientes(settings, monkeypatch):
    """La retención CBU de OTRA conexión se confirma (commit) mientras el alta de
    secretaría ya validó el serializer y espera ANTES del cerrojo del paciente: al
    revalidar bajo cerrojo el alta se rechaza y la retención persiste."""
    import turnos.paciente_reserva as pr
    from rest_framework.test import APIClient

    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env_a, env_b = _entorno('PGRA'), _entorno('PGRB')
    u, p = _paciente('M05-PGRC')
    sec = _user('sec-pgrc', 'secretaria')
    token = svc.cotizar(p, horario_id=env_a['horario'].pk, inicio=_at(env_a['dia'], 9))['cotizacion']
    v = svc.condiciones.VERSION
    alta_lista, retencion_lista = threading.Event(), threading.Event()
    original = pr.bloquear_paciente
    errores, resultados = [], {}

    def bloquear_con_espera(paciente):
        if threading.current_thread().name == 'alta':
            alta_lista.set()
            if not retencion_lista.wait(timeout=15):
                raise RuntimeError('la retención concurrente no terminó a tiempo')
        return original(paciente)

    monkeypatch.setattr(pr, 'bloquear_paciente', bloquear_con_espera)

    def alta():
        from django.db import connection as conn

        try:
            cli = APIClient()
            cli.force_authenticate(user=sec)
            r = cli.post('/api/turnos/', {
                'paciente_id': p.pk, 'medico_id': env_b['medico'].pk,
                'recurso_id': env_b['recurso'].pk,
                'fecha_hora_inicio': _at(env_b['dia'], 9, 20).isoformat(),
                'fecha_hora_fin': _at(env_b['dia'], 9, 40).isoformat(),
            }, format='json')
            resultados['alta'] = (r.status_code, str(getattr(r, 'data', '')))
        except BaseException as exc:  # noqa: BLE001
            errores.append(('alta', repr(exc)))
        finally:
            conn.close()

    def retencion():
        from django.db import connection as conn

        try:
            if not alta_lista.wait(timeout=15):
                raise RuntimeError('el alta no llegó al cerrojo')
            ret, creada = svc.retener(
                u, p, cotizacion=token, acepta_condiciones=True, condiciones_version=v,
            )
            resultados['retencion'] = (ret.pk, creada)
        except BaseException as exc:  # noqa: BLE001
            errores.append(('retencion', repr(exc)))
        finally:
            retencion_lista.set()  # nunca deja al alta esperando
            conn.close()

    hilos = [threading.Thread(target=alta, name='alta'), threading.Thread(target=retencion, name='ret')]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=40)
    assert not any(h.is_alive() for h in hilos), 'hilos colgados'
    assert errores == [], errores
    assert resultados['alta'][0] == 400 and 'minutos' in resultados['alta'][1], resultados
    assert not Turno.objects.filter(paciente=p).exists()
    ret_id, creada = resultados['retencion']
    assert creada is True, resultados
    # Persiste exactamente la retención creada por la otra conexión, con sus datos.
    assert list(RetencionTurnoCBU.objects.filter(paciente=p).values_list('pk', flat=True)) == [ret_id]
    ret = RetencionTurnoCBU.objects.get(pk=ret_id)
    assert ret.medico_id == env_a['medico'].pk and ret.recurso_id == env_a['recurso'].pk
    assert ret.fecha_hora_inicio == _at(env_a['dia'], 9)
    assert ret.estado == RetencionTurnoCBU.Estado.PENDIENTE_COMPROBANTE


@pytest.mark.parametrize('refs', [('COMP-1', 'comp 1'), ('COMP-1', 'COMP-2')])
def test_dos_verificaciones_concurrentes_una_sola_confirmacion(settings, refs):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env = _entorno(f'PGV{refs[1][-1]}')
    sec = _secretaria(f'sec-pgv{refs[1][-1]}', env['medico'], sedes=['CEHTA'])
    p, rid = _en_revision(env, f'M05-PGV{refs[1][-1]}')
    res = _en_paralelo([
        lambda: svc.confirmar(env['user'], rid, refs[0]),
        lambda: svc.confirmar(sec, rid, refs[1]),
    ])
    res = sorted(map(_resultado, res), key=str)
    if refs[1] == 'comp 1':  # misma clave: la segunda es un reintento idempotente
        assert res == [('ok', False), ('ok', True)], res
    else:
        assert res == [('ok', True), 'estado_invalido'], res
    obj = RetencionTurnoCBU.objects.get(pk=rid)
    assert obj.estado == 'CONFIRMADA'
    assert PagoReservaTurno.objects.filter(paciente=p).count() == 1
    assert Turno.objects.filter(paciente=p).count() == 1
    assert AccionRetencion.objects.filter(retencion=obj, tipo='CONFIRMACION').count() == 1


def test_misma_clave_en_dos_retenciones_concurrentes_misma_cuenta(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env_a, env_b = _entorno('PGKA', cbu=CBU_OK), _entorno('PGKB', cbu=CBU_OK)
    env_c = _entorno('PGKC', cbu=CBU_OK_2)
    _, ra = _en_revision(env_a, 'M05-PGKA')
    _, rb = _en_revision(env_b, 'M05-PGKB')
    _, rc = _en_revision(env_c, 'M05-PGKC')
    res = _en_paralelo([
        lambda: svc.confirmar(env_a['user'], ra, 'REF-9X'),
        lambda: svc.confirmar(env_b['user'], rb, 'ref 9x'),
        lambda: svc.confirmar(env_c['user'], rc, 'REF-9X'),  # otra cuenta: vale
    ])
    res = list(map(_resultado, res))
    assert res[2] == ('ok', True), res
    assert sorted(res[:2], key=str) == [('ok', True), 'referencia_usada'], res
    assert RetencionTurnoCBU.objects.filter(cbu=CBU_OK, referencia_clave='REF9X').count() == 1
    assert PagoReservaTurno.objects.count() == 2


def test_dos_pacientes_mismo_horario_una_sola_retencion(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env = _entorno('PG1')
    (u1, p1), (u2, p2) = _paciente('M05-PG1'), _paciente('M05-PG2')
    inicio = _at(env['dia'], 9)
    t1 = svc.cotizar(p1, horario_id=env['horario'].pk, inicio=inicio)['cotizacion']
    t2 = svc.cotizar(p2, horario_id=env['horario'].pk, inicio=inicio)['cotizacion']
    v = svc.condiciones.VERSION
    _en_paralelo([
        lambda: svc.retener(u1, p1, cotizacion=t1, acepta_condiciones=True, condiciones_version=v),
        lambda: svc.retener(u2, p2, cotizacion=t2, acepta_condiciones=True, condiciones_version=v),
    ])
    assert RetencionTurnoCBU.objects.filter(fecha_hora_inicio=inicio).count() == 1


def test_doble_tap_concurrente_misma_cotizacion(settings):
    settings.MOBILE_PAGO_RESERVA_ENABLED = True
    env = _entorno('PG2')
    u, p = _paciente('M05-PG3')
    token = svc.cotizar(p, horario_id=env['horario'].pk, inicio=_at(env['dia'], 9))['cotizacion']
    v = svc.condiciones.VERSION
    fn = lambda: svc.retener(u, p, cotizacion=token, acepta_condiciones=True, condiciones_version=v)  # noqa: E731
    _en_paralelo([fn, fn, fn])
    assert RetencionTurnoCBU.objects.filter(paciente=p).count() == 1
