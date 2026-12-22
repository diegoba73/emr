"""TURNOS-M05: API móvil de reserva con transferencia CBU (paciente y verificadores).

Autenticación móvil (Bearer de ``SesionMovil``) + rol. Permisos por rol y titularidad
SIEMPRE en el servidor. Respuestas sin errores técnicos y con ``no-store``.
"""
from __future__ import annotations

from datetime import date

from django.db.models import Count
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ParseError, PermissionDenied, UnsupportedMediaType
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from pacientes.services import ensure_paciente_linked_to_user

from . import reserva_online as svc
from .authentication import AutenticacionMovil, RolMovil
from .comprobantes import ComprobanteInvalido, preparar_comprobante
from .models import ComprobanteRetencion, RetencionTurnoCBU
from .pago_reserva import pago_reserva_habilitado

SIN_CACHE = {'Cache-Control': 'no-store, private', 'Pragma': 'no-cache', 'X-Content-Type-Options': 'nosniff'}
MSG_SOLO_PACIENTE = 'Esta opción es para pacientes con ficha vinculada.'
MSG_SOLO_VERIFICADOR = 'Esta opción es para el profesional o la secretaría asignada.'
MSG_DATOS = 'Revisá los datos enviados e intentá de nuevo.'


def _resp(data, status=200):
    return Response(data, status=status, headers=SIN_CACHE)


def _error(exc: svc.ReservaError):
    return _resp({**exc.extra, 'detail': exc.mensaje, 'code': exc.code}, status=exc.status)


MAX_VERSION_COMPROBANTE = 32767  # PositiveSmallIntegerField


def _version_valida(valor) -> int:
    """Entero ASCII positivo y acotado (``'²'.isdigit()`` es True: no alcanza)."""
    texto = str(valor)
    if not (1 <= len(texto) <= 5) or not all('0' <= c <= '9' for c in texto):
        raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400)
    numero = int(texto)
    if not 1 <= numero <= MAX_VERSION_COMPROBANTE:
        raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400)
    return numero


def _version_revisada(request) -> int:
    """``version_comprobante`` de la fila que el verificador revisó (TURNOS-M06b).

    Omitida equivale EXCLUSIVAMENTE a 1 (compatibilidad con tests/clientes previos);
    nunca a "la última": con v2+ cargada, la omisión se rechaza bajo cerrojo (409).
    """
    data = request.data if hasattr(request.data, 'get') else {}
    valor = data.get('version_comprobante')
    if valor is None:
        return 1
    if isinstance(valor, bool):
        raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400)
    return _version_valida(valor)


def _datos(serializer_cls, data):
    s = serializer_cls(data=data)
    if not s.is_valid():
        raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400)
    return s.validated_data


class _Base(APIView):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]

    def handle_exception(self, exc):
        if isinstance(exc, svc.ReservaError):
            return _error(exc)
        if isinstance(exc, (ParseError, UnsupportedMediaType)):
            return _resp({'detail': MSG_DATOS, 'code': 'datos_invalidos'}, status=400)
        return super().handle_exception(exc)


class _BasePaciente(_Base):
    def paciente(self, request):
        if str(getattr(request.user, 'rol', '') or '').lower() != 'paciente':
            raise PermissionDenied(MSG_SOLO_PACIENTE)
        paciente = ensure_paciente_linked_to_user(request.user)
        if paciente is None:
            raise PermissionDenied(MSG_SOLO_PACIENTE)
        return paciente


class _BaseVerificador(_Base):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not svc.es_verificador(request.user):
            raise PermissionDenied(MSG_SOLO_VERIFICADOR)


# ------------------------------------------------------------------ paciente

class MisReservasCBU(_BasePaciente):
    """Todas las reservas vigentes (pendiente sin vencer, en revisión, en corrección)
    SIEMPRE, aunque haya muchas terminales; el histórico va acotado."""

    def get(self, request):
        paciente = self.paciente(request)
        momento = svc.ret_mod.ahora()
        base = (
            RetencionTurnoCBU.objects.filter(paciente=paciente)
            .select_related('medico', 'especialidad')
            .annotate(n_comprobantes=Count('comprobantes'))
            .order_by('-creado_en', '-id')
        )
        filtro_vigentes = svc.ret_mod.q_vigentes(momento)
        vigentes = list(base.filter(filtro_vigentes))
        historico = list(base.exclude(filtro_vigentes)[:svc.MAX_HISTORICO_PACIENTE])
        reservas = sorted(vigentes + historico, key=lambda r: (r.creado_en, r.pk), reverse=True)
        return _resp({
            'fecha_servidor': momento.isoformat(),
            'reservas': [svc.serializar_para_paciente(r, momento) for r in reservas],
        })


class MedicosReservaCBU(_BasePaciente):
    def get(self, request):
        paciente = self.paciente(request)
        if not pago_reserva_habilitado():
            return _resp({'disponible': False, 'mensaje': svc.MSG_NO_DISPONIBLE, 'medicos': []})
        momento = svc.ret_mod.ahora()  # un reloj para todas las fechas mínimas y la app
        return _resp({
            'disponible': True, 'mensaje': '', 'fecha_servidor': momento.isoformat(),
            'medicos': svc.medicos_habilitados(paciente, momento=momento),
        })


class SlotsReservaCBU(_BasePaciente):
    def get(self, request, pk):
        self.paciente(request)
        svc._exigir_flag()
        try:
            fecha = date.fromisoformat(str(request.query_params.get('fecha') or ''))
        except ValueError:
            raise svc.ReservaError('Elegí una fecha válida.', 'fecha_invalida', 400) from None
        # TURNOS-M06c: plazo en días hábiles, fecha mínima y horarios con UNA lectura de
        # configuración y UN reloj (fecha prematura → sin horarios).
        return _resp(svc.horarios_para_paciente(pk, fecha))


class CotizarInput(serializers.Serializer):
    horario_id = serializers.IntegerField(min_value=1)
    inicio = serializers.DateTimeField()


class CotizarReservaCBU(_BasePaciente):
    def post(self, request):
        paciente = self.paciente(request)
        datos = _datos(CotizarInput, request.data)
        return _resp(svc.cotizar(paciente, horario_id=datos['horario_id'], inicio=datos['inicio']))


class RetenerInput(serializers.Serializer):
    cotizacion = serializers.CharField(max_length=4000)
    acepta_condiciones = serializers.BooleanField()
    condiciones_version = serializers.CharField(max_length=60)


class RetenerReservaCBU(_BasePaciente):
    def post(self, request):
        paciente = self.paciente(request)
        datos = _datos(RetenerInput, request.data)
        ret, creada = svc.retener(
            request.user, paciente, cotizacion=datos['cotizacion'],
            acepta_condiciones=datos['acepta_condiciones'],
            condiciones_version=datos['condiciones_version'],
        )
        ret = (
            RetencionTurnoCBU.objects.select_related('medico', 'especialidad')
            .annotate(n_comprobantes=Count('comprobantes')).get(pk=ret.pk)
        )
        return _resp(svc.serializar_para_paciente(ret), status=201 if creada else 200)


class ComprobanteReservaCBU(_Base):
    """POST: el paciente dueño sube el comprobante. GET: descarga del verificador."""

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk):
        if str(getattr(request.user, 'rol', '') or '').lower() != 'paciente':
            raise PermissionDenied(MSG_SOLO_PACIENTE)
        paciente = ensure_paciente_linked_to_user(request.user)
        if paciente is None or not RetencionTurnoCBU.objects.filter(pk=pk, paciente=paciente).exists():
            raise svc.ReservaError('No encontramos esa reserva.', 'no_encontrada', 404)
        try:
            # Decodificación y reencode FUERA de la transacción y de los cerrojos.
            imagen = preparar_comprobante(request.FILES.get('archivo'))
        except ComprobanteInvalido as exc:
            raise svc.ReservaError(exc.mensaje, 'comprobante_invalido', 400) from None
        ret, creado = svc.cargar_comprobante(request.user, paciente, pk, imagen)
        ret = (
            RetencionTurnoCBU.objects.select_related('medico', 'especialidad')
            .annotate(n_comprobantes=Count('comprobantes')).get(pk=ret.pk)
        )
        return _resp(svc.serializar_para_paciente(ret), status=201 if creado else 200)

    def get(self, request, pk):
        if not svc.es_verificador(request.user):
            raise PermissionDenied(MSG_SOLO_VERIFICADOR)
        ret = RetencionTurnoCBU.objects.select_related('medico', 'recurso').filter(pk=pk).first()
        if ret is None or not svc.puede_descargar_comprobante(request.user, ret):
            raise svc.ReservaError('No encontramos esa reserva.', 'no_encontrada', 404)
        qs = ComprobanteRetencion.objects.filter(retencion=ret)
        version = request.query_params.get('version')
        if version is not None:
            qs = qs.filter(version=_version_valida(version))
        comp = qs.order_by('-version').first()
        if comp is None:
            raise svc.ReservaError('Esta reserva no tiene comprobante cargado.', 'sin_comprobante', 404)
        svc.registrar_descarga(request.user, ret, comp.version)
        extension = 'png' if comp.formato == 'PNG' else 'jpg'
        response = HttpResponse(
            bytes(comp.contenido), content_type='image/png' if comp.formato == 'PNG' else 'image/jpeg',
        )
        for k, v in SIN_CACHE.items():
            response[k] = v
        response['Content-Disposition'] = f'inline; filename="comprobante-{ret.pk}-v{comp.version}.{extension}"'
        response['Content-Security-Policy'] = "default-src 'none'"
        return response


# ------------------------------------------------------------------ verificadores

class VerificacionReservasCBU(_BaseVerificador):
    def get(self, request):
        estado = request.query_params.get('estado') or None
        # Solo la cola operativa: el histórico no se consulta desde la bandeja.
        if estado and estado not in svc.ESTADOS_COLA_VERIFICACION:
            raise svc.ReservaError(MSG_DATOS, 'datos_invalidos', 400)
        momento = svc.ret_mod.ahora()
        return _resp({
            'fecha_servidor': momento.isoformat(),
            'reservas': [
                svc.serializar_para_verificador(r, momento)
                for r in svc.retenciones_verificables(request.user, estado=estado)
            ],
        })


class MotivoInput(serializers.Serializer):
    motivo = serializers.CharField(max_length=600, allow_blank=True)


class ReferenciaInput(serializers.Serializer):
    referencia = serializers.CharField(max_length=80, allow_blank=True)


def _verificador_resp(ret):
    ret = (
        RetencionTurnoCBU.objects.select_related('medico', 'recurso', 'paciente')
        .get(pk=ret.pk)
    )
    return svc.serializar_para_verificador(ret)


class CorregirReservaCBU(_BaseVerificador):
    def post(self, request, pk):
        datos = _datos(MotivoInput, request.data)
        version = _version_revisada(request)
        return _resp(_verificador_resp(svc.solicitar_correccion(request.user, pk, datos['motivo'], version)))


class DescartarReservaCBU(_BaseVerificador):
    def post(self, request, pk):
        datos = _datos(MotivoInput, request.data)
        version = _version_revisada(request)
        return _resp(_verificador_resp(svc.descartar(request.user, pk, datos['motivo'], version)))


class ConfirmarReservaCBU(_BaseVerificador):
    def post(self, request, pk):
        datos = _datos(ReferenciaInput, request.data)
        version = _version_revisada(request)
        resultado = svc.confirmar(request.user, pk, datos['referencia'], version)
        if resultado.conflicto:
            # Error mínimo, sin datos personales ni bancarios: la reserva sigue EN_REVISION.
            return _resp({
                'id': resultado.retencion.pk,
                'estado': resultado.retencion.estado,
                'detail': resultado.mensaje or svc.MSG_CONFLICTO,
                'code': resultado.code or 'conflicto_agenda',
            }, status=409)
        data = _verificador_resp(resultado.retencion)
        return _resp({**data, 'aplicada': resultado.aplicada})
