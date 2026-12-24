"""TURNOS-M09b: API móvil de cancelaciones de turnos pagados (paciente y verificadores)."""
from __future__ import annotations

from datetime import date

from rest_framework import serializers

from . import devoluciones as dev
from . import reserva_online as svc
from .views_reservas import MSG_DATOS, _BasePaciente, _BaseVerificador, _datos, _resp


def _fecha(request) -> date:
    try:
        return date.fromisoformat(str(request.query_params.get('fecha') or ''))
    except ValueError:
        raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400) from None


def _propia(comp):
    return _resp(dev.serializar(dev._base().get(pk=comp.pk)))


class MisCompensaciones(_BasePaciente):
    def get(self, request):
        return _resp({'compensaciones': dev.del_paciente(self.paciente(request))})


class HorariosCompensacion(_BasePaciente):
    def get(self, request, pk):
        paciente = self.paciente(request)
        fecha = _fecha(request)
        return _resp({'fecha': fecha.isoformat(), 'slots': dev.horarios(paciente, pk, fecha)})


class PedirDevolucion(_BasePaciente):
    def post(self, request, pk):
        return _propia(dev.pedir_devolucion(request.user, self.paciente(request), pk))


class ReubicarInput(serializers.Serializer):
    horario_id = serializers.IntegerField(min_value=1)
    inicio = serializers.DateTimeField()


class ReubicarTurno(_BasePaciente):
    def post(self, request, pk):
        paciente = self.paciente(request)
        datos = _datos(ReubicarInput, request.data)
        return _propia(dev.reubicar(
            request.user, paciente, pk, horario_id=datos['horario_id'], inicio=datos['inicio'],
        ))


class CompensacionesVerificacion(_BaseVerificador):
    def get(self, request):
        return _resp({'compensaciones': dev.para_verificar(request.user)})


class ConfirmarDevolucion(_BaseVerificador):
    def post(self, request, pk):
        data = request.data if hasattr(request.data, 'get') else {}
        comp = dev.confirmar_devolucion(request.user, pk, data.get('referencia'))
        return _resp(dev.serializar(dev._base().get(pk=comp.pk), verificador=True))
