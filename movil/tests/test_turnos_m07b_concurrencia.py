"""TURNOS-M07b: corridas simultáneas del comando no duplican insistencias (PostgreSQL).

En SQLite en memoria los hilos no comparten base: se omite. Codex la ejecuta sobre
una base efímera de PostgreSQL. Transporte simulado; sin red.
"""
from __future__ import annotations

import threading

import pytest
from django.db import connection, connections

from movil import alertas_pagos as ap
from movil.models import InsistenciaRevisionCBU, RetencionTurnoCBU
from movil.tests.test_turnos_m07b import _cargar, _entorno, _retencion, _secretaria, _t

pytestmark = pytest.mark.django_db(transaction=True)

HILOS = 6


@pytest.fixture(autouse=True)
def solo_postgres():
    if connection.vendor != 'postgresql':
        pytest.skip('Concurrencia real solo en PostgreSQL')


def test_corridas_simultaneas_sin_duplicar_ni_liberar(monkeypatch, settings):
    settings.MOBILE_INSTITUTION_CODE = 'ICPL'
    env = _entorno('CONC')
    _secretaria('sec7b-conc', env['medico'])
    rets = [_retencion(env) for _ in range(4)]
    for r in rets:
        _cargar(r, _t(21, 8))

    enviados = []
    candado = threading.Lock()
    en_transaccion = []

    def fake(user_ids, *, title, body, data):
        en_transaccion.append(connections['default'].in_atomic_block)
        with candado:
            enviados.append(data['reserva_id'])
        return len(user_ids)

    monkeypatch.setattr(ap, '_transporte', fake)
    barrera = threading.Barrier(HILOS)
    errores = []

    def correr():
        try:
            barrera.wait(timeout=30)
            ap.insistir_revisiones_pendientes(ahora=_t(21, 12))
        except Exception as exc:  # pragma: no cover - se reporta abajo
            errores.append(repr(exc))
        finally:
            connections.close_all()

    hilos = [threading.Thread(target=correr) for _ in range(HILOS)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=60)

    assert errores == []
    assert sorted(enviados) == sorted(r.pk for r in rets)
    assert not any(en_transaccion)            # la red nunca dentro de un bloque atómico
    assert InsistenciaRevisionCBU.objects.count() == 4
    assert set(InsistenciaRevisionCBU.objects.values_list('avisos', flat=True)) == {1}
    assert set(RetencionTurnoCBU.objects.values_list('estado', flat=True)) == {'EN_REVISION'}
