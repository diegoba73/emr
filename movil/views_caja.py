"""TURNOS-M09d: API de la caja presencial para las pantallas (app y recepción web).

Las vistas no autorizan ni calculan nada: todo lo decide ``caja_presencial``, que
revalida médico/secretaría asignada y sede dentro de cada operación. Apagada por defecto.
"""
from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import ParseError, UnsupportedMediaType
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import caja_presencial as cp
from .authentication import AutenticacionMovil, RolMovil

SIN_CACHE = {'Cache-Control': 'no-store'}
MSG_DATOS = 'Revisá los datos.'
ESTADOS = {
    'sin_permiso': 403, 'caja_apagada': 403,
    'importe_invalido': 400, 'clave_invalida': 400, 'datos_invalidos': 400,
}


class Importe(serializers.Serializer):
    importe = serializers.CharField(max_length=20)


class Clave(serializers.Serializer):
    clave = serializers.CharField(max_length=40, trim_whitespace=False)


class Cobro(Importe, Clave):
    pass


class Garantia(serializers.Serializer):
    consulta_habilitada = serializers.BooleanField()
    consulta_importe = serializers.CharField(max_length=20, required=False, allow_null=True, default=None)
    estudio_habilitada = serializers.BooleanField()
    estudio_importe = serializers.CharField(max_length=20, required=False, allow_null=True, default=None)
    version = serializers.IntegerField(min_value=0)


def _datos(clase, data) -> dict:
    s = clase(data=data)
    if not s.is_valid():
        raise cp.CajaPresencialError('datos_invalidos')
    return s.validated_data


class _Base(APIView):
    """Autenticación web por defecto; la variante móvil la reemplaza."""

    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        if isinstance(exc, cp.CajaPresencialError):
            return Response(
                {'detail': exc.message, 'code': exc.code},
                status=ESTADOS.get(exc.code, 409), headers=SIN_CACHE,
            )
        if isinstance(exc, (ParseError, UnsupportedMediaType)):
            return Response({'detail': MSG_DATOS, 'code': 'datos_invalidos'}, status=400, headers=SIN_CACHE)
        return super().handle_exception(exc)

    def ok(self, data):
        return Response(data, headers=SIN_CACHE)


class Resumen(_Base):
    def get(self, request, turno_id):
        return self.ok(cp.resumen(request.user, turno_id))


class Estado(_Base):
    """Para que las pantallas muestren la caja solo si está encendida."""

    def get(self, request):
        return self.ok({'habilitada': cp.habilitada()})


class Pendientes(_Base):
    def get(self, request):
        return self.ok({'garantias': cp.garantias_pendientes(request.user)})


class Abrir(_Base):
    def post(self, request, turno_id):
        return self.ok(cp.abrir_cuenta(request.user, turno_id))


class Valor(_Base):
    def post(self, request, turno_id):
        return self.ok(cp.fijar_valor(request.user, turno_id, _datos(Importe, request.data)['importe']))


class Cobros(_Base):
    def post(self, request, turno_id):
        d = _datos(Cobro, request.data)
        return self.ok(cp.registrar_cobro(request.user, turno_id, d['importe'], d['clave']))


class CobrarGarantia(_Base):
    def post(self, request, turno_id):
        return self.ok(cp.registrar_garantia(request.user, turno_id, _datos(Clave, request.data)['clave']))


class DevolverGarantia(_Base):
    def post(self, request, turno_id):
        return self.ok(cp.devolver_garantia(request.user, turno_id))


class CondicionGarantia(_Base):
    """La garantía propia del médico (ver y cambiar)."""

    def _dict(self, c):
        if c is None:
            return {'consulta_habilitada': False, 'consulta_importe': None,
                    'estudio_habilitada': False, 'estudio_importe': None, 'version': 0}
        return {
            'consulta_habilitada': c.consulta_habilitada,
            'consulta_importe': None if c.consulta_importe is None else str(c.consulta_importe),
            'estudio_habilitada': c.estudio_habilitada,
            'estudio_importe': None if c.estudio_importe is None else str(c.estudio_importe),
            'version': c.version,
        }

    def get(self, request):
        from .models import CondicionGarantiaCaja

        if str(getattr(request.user, 'rol', '') or '').lower() != 'medico':
            raise cp.CajaPresencialError('sin_permiso')
        return self.ok(self._dict(
            CondicionGarantiaCaja.objects.filter(medico__user_id=request.user.pk).first(),
        ))

    def put(self, request):
        return self.ok(self._dict(cp.configurar_garantia(request.user, **_datos(Garantia, request.data))))


VISTAS = (
    ('estado/', Estado),
    ('garantias-pendientes/', Pendientes),
    ('turnos/<int:turno_id>/', Resumen),
    ('turnos/<int:turno_id>/abrir/', Abrir),
    ('turnos/<int:turno_id>/valor/', Valor),
    ('turnos/<int:turno_id>/cobros/', Cobros),
    ('turnos/<int:turno_id>/garantia/', CobrarGarantia),
    ('turnos/<int:turno_id>/garantia/devolver/', DevolverGarantia),
    ('garantia-config/', CondicionGarantia),
)


def _movil(vista):
    return type(f'{vista.__name__}Movil', (vista,), {
        'authentication_classes': [AutenticacionMovil], 'permission_classes': [RolMovil],
    })


def rutas(*, movil: bool) -> list:
    from django.urls import path

    return [path(ruta, (_movil(v) if movil else v).as_view()) for ruta, v in VISTAS]
