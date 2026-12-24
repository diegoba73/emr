"""TURNOS-M09c: API móvil del panel económico y los cierres."""
from __future__ import annotations

from datetime import date

from rest_framework import serializers

from . import finanzas
from . import reserva_online as svc
from .views_reservas import MSG_DATOS, _BaseVerificador, _datos, _resp


class PeriodoInput(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=finanzas.PERIODOS)
    fecha = serializers.DateField()


class CierreInput(PeriodoInput):
    version = serializers.CharField(max_length=64)


class MedicosPanel(_BaseVerificador):
    def get(self, request):
        return _resp({'medicos': finanzas.medicos_disponibles(request.user)})


class ResumenPanel(_BaseVerificador):
    def get(self, request, medico_id):
        datos = _datos(PeriodoInput, request.query_params)
        return _resp(finanzas.resumen(request.user, medico_id, datos['tipo'], datos['fecha']))


class CierresPanel(_BaseVerificador):
    def get(self, request, medico_id):
        return _resp({'cierres': finanzas.cierres(request.user, medico_id)})

    def post(self, request, medico_id):
        datos = _datos(CierreInput, request.data)
        cierre, creado = finanzas.cerrar(
            request.user, medico_id, datos['tipo'], datos['fecha'], datos['version'],
        )
        return _resp(cierre, status=201 if creado else 200)
