import secrets
from django.conf import settings
from datetime import timedelta, date
from django.contrib.auth import authenticate
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from api.throttles import _IdentPorIpConfiable  # A02: misma IP que auditoría
from rest_framework.views import APIView
from .authentication import AutenticacionMovil, RolMovil, token_hash
from .models import SesionMovil, DispositivoPush
from .roles import ROLES_MOVIL, ROLES_MOVIL_INFORMES, ROLES_MOVIL_PEDIR_LAB, ROLES_MOVIL_TURNOS
from pacientes.services import ensure_paciente_linked_to_user
from medicos.views import MedicoViewSet
from turnos.views import TurnoViewSet, _safe_audit
from turnos.models import Turno, Atencion
from auditoria.audit_service import log_update
from auditoria.snapshot import safe_model_snapshot


def perfil(user):
    from medicos.ambito import ambito_atencion_de, contextos_lab_para_api, contextos_lab_permitidos
    from pacientes.cobertura_reserva import cobertura_completa_para_reserva, resumen_cobertura_paciente

    paciente = ensure_paciente_linked_to_user(user) if str(user.rol).lower() == 'paciente' else None
    medico = getattr(user, 'medico', None)
    rol = str(user.rol).lower()
    ambito = ambito_atencion_de(medico) if medico is not None else None
    cobertura_ok, cobertura_msg = (True, '')
    if paciente is not None:
        cobertura_ok, cobertura_msg = cobertura_completa_para_reserva(paciente)
    return {
        'id': user.pk,
        'nombre': user.get_full_name() or user.username,
        'rol': rol,
        'medico_id': getattr(medico, 'pk', None),
        'paciente_id': getattr(paciente, 'pk', None),
        'ambito_atencion': ambito,
        'contextos_lab_permitidos': list(contextos_lab_permitidos(medico)) if medico else [],
        'contextos_lab': contextos_lab_para_api(medico) if medico else [],
        'puede_turnos': rol in ROLES_MOVIL_TURNOS,
        'puede_informes': rol in ROLES_MOVIL_INFORMES,
        'puede_validar_informes': rol == 'bioquimico',
        'puede_pedir_lab': rol in ROLES_MOVIL_PEDIR_LAB and medico is not None,
        'puede_guardia': rol == 'medico' and medico is not None and ambito != 'AMBULATORIO',
        'puede_internacion': rol == 'medico' and medico is not None and ambito != 'AMBULATORIO',
        'cobertura_completa': cobertura_ok if paciente is not None else None,
        'cobertura_mensaje': cobertura_msg if paciente is not None else '',
        'cobertura': resumen_cobertura_paciente(paciente) if paciente is not None else None,
    }


class LoginThrottle(_IdentPorIpConfiable, SimpleRateThrottle):
    scope = 'movil_login'
    rate = '10/min'
    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class LoginMovil(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        class Input(serializers.Serializer):
            username = serializers.CharField(max_length=150)
            password = serializers.CharField(max_length=256, trim_whitespace=False)
        datos = Input(data=request.data); datos.is_valid(raise_exception=True)
        from usuarios.auth_login import authenticate_with_identifier

        user = authenticate_with_identifier(
            request,
            datos.validated_data['username'],
            datos.validated_data['password'],
        )
        if not user or str(user.rol).lower() not in ROLES_MOVIL:
            raise AuthenticationFailed('No se pudo iniciar sesión con esas credenciales.')
        token = secrets.token_urlsafe(48)
        expira = timezone.now() + timedelta(days=30)
        SesionMovil.objects.create(user=user, token_hash=token_hash(token), expira_en=expira)
        return Response({'token': token, 'expira_en': expira.isoformat(), 'user': perfil(user)})


class BaseMovil(APIView):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]


class MiPerfil(BaseMovil):
    def get(self, request):
        return Response(perfil(request.user))


class LogoutMovil(BaseMovil):
    def post(self, request):
        with transaction.atomic():
            request.auth.revocada = True
            request.auth.save(update_fields=['revocada'])
            DispositivoPush.objects.filter(sesion=request.auth).update(activo=False)
        return Response(status=204)


class PushMovil(BaseMovil):
    def post(self, request):
        class Input(serializers.Serializer):
            token = serializers.RegexField(r'^(ExponentPushToken|ExpoPushToken)\[[A-Za-z0-9_-]+\]$', max_length=255)
            plataforma = serializers.ChoiceField(choices=['android', 'ios'])
        datos = Input(data=request.data); datos.is_valid(raise_exception=True)
        with transaction.atomic():
            DispositivoPush.objects.update_or_create(token=datos.validated_data['token'], defaults={
                'sesion': request.auth, 'plataforma': datos.validated_data['plataforma'], 'activo': True})
        return Response({'activo': True, 'servicio_activo': settings.MOBILE_PUSH_ENABLED})

    def delete(self, request):
        DispositivoPush.objects.filter(sesion=request.auth).update(activo=False)
        return Response(status=204)


class LlamadoActivoMovil(BaseMovil):
    """
    Polling LAN para aviso de llamado (TV/médico) sin depender de Expo Push.
    Útil en Expo Go / redes locales: la app vibra al detectar estado LLAMADO.
    POST: «Ya voy» → EN_ATENCION (sale del destacado en TV).
    """

    def _llegada_llamado_hoy(self, request):
        from recepcion.models import LlegadaRecepcion

        if str(request.user.rol).lower() != 'paciente':
            return None, None
        paciente = ensure_paciente_linked_to_user(request.user)
        if not paciente:
            return None, None
        hoy = timezone.localdate()
        llegada = (
            LlegadaRecepcion.objects.filter(
                paciente_id=paciente.pk,
                fecha=hoy,
                estado_flujo=LlegadaRecepcion.EstadoFlujo.LLAMADO,
            )
            .select_related('destino_recurso')
            .order_by('-llamado_en', '-id')
            .first()
        )
        return paciente, llegada

    def get(self, request):
        from recepcion.services import nombre_publico_paciente

        paciente, llegada = self._llegada_llamado_hoy(request)
        if not llegada:
            return Response({'activo': False})
        destino = llegada.destino_label or (
            llegada.destino_recurso.nombre if llegada.destino_recurso_id else 'consultorio'
        )
        return Response(
            {
                'activo': True,
                'llegada_id': llegada.pk,
                'destino': destino,
                'llamado_en': llegada.llamado_en,
                'numero_orden_dia': llegada.numero_orden_dia,
                'codigo_llamado': llegada.codigo_llamado or '',
                'paciente': nombre_publico_paciente(paciente),
                'tipo': 'llamado_medico',
            }
        )

    def post(self, request):
        """Paciente confirma el llamado («Ya voy»)."""
        from recepcion import services as recepcion_services

        _paciente, llegada = self._llegada_llamado_hoy(request)
        if not llegada:
            return Response({'ok': True, 'activo': False})
        llegada = recepcion_services.paciente_ya_voy(llegada)
        return Response(
            {
                'ok': True,
                'activo': False,
                'estado_flujo': llegada.estado_flujo,
                'codigo_llamado': llegada.codigo_llamado or '',
            }
        )


class TurnoMovilSerializer(serializers.ModelSerializer):
    paciente_nombre = serializers.CharField(source='paciente.nombre_completo', default='')
    medico_nombre = serializers.CharField(source='medico.nombre_completo', default='')
    medico_id = serializers.IntegerField(read_only=True)
    tipo = serializers.SerializerMethodField()
    viene_de_pedido_estudio = serializers.SerializerMethodField()
    estudio_nombre = serializers.SerializerMethodField()
    estudio_complementario = serializers.SerializerMethodField()
    puede_cancelar = serializers.SerializerMethodField()
    puede_reprogramar = serializers.SerializerMethodField()
    motivo_bloqueo_reprogramar = serializers.SerializerMethodField()

    def get_tipo(self, obj):
        from medicos.agenda import tipo_para_recurso
        return tipo_para_recurso(obj.recurso)

    def get_viene_de_pedido_estudio(self, obj):
        from estudios.pedido_paciente import turno_viene_de_pedido_paciente
        return turno_viene_de_pedido_paciente(obj)

    def _actor(self):
        request = self.context.get('request')
        return getattr(request, 'user', None) if request else None

    def get_puede_cancelar(self, obj):
        from turnos import turno_estado

        user = self._actor()
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        return turno_estado.puede_cancelar_turno(user, obj)

    def get_puede_reprogramar(self, obj):
        from turnos import turno_estado

        user = self._actor()
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        return turno_estado.puede_reprogramar_turno(user, obj)

    def get_motivo_bloqueo_reprogramar(self, obj):
        from turnos import turno_estado

        user = self._actor()
        if not user or str(getattr(user, 'rol', '') or '').lower() != 'paciente':
            return ''
        if turno_estado.puede_reprogramar_turno(user, obj):
            return ''
        return turno_estado.motivo_bloqueo_reprogramacion_paciente(obj)

    def get_estudio_complementario(self, obj):
        try:
            ec = obj.estudio_complementario
        except Exception:
            return None
        if ec is None:
            return None
        tipo_nombre = None
        if ec.tipo_estudio_id:
            tipo_nombre = getattr(ec.tipo_estudio, 'nombre', None)
        return {
            'id': ec.id,
            'tipo_estudio_id': ec.tipo_estudio_id,
            'tipo_estudio_nombre': tipo_nombre,
        }

    def get_estudio_nombre(self, obj):
        """Nombre visible del estudio (misma prioridad que el calendario web)."""
        try:
            ec = obj.estudio_complementario
        except Exception:
            ec = None
        if ec is not None and ec.tipo_estudio_id:
            nombre = getattr(ec.tipo_estudio, 'nombre', None)
            if nombre:
                return nombre
        motivo = (obj.motivo_reserva or '').strip()
        if motivo:
            import re
            limpio = re.sub(r'^(Estudio|Procedimiento)\s*:\s*', '', motivo, flags=re.I).strip()
            if limpio:
                return limpio
        return 'Estudio' if self.get_tipo(obj) == 'ESTUDIO' else ''

    class Meta:
        model = Turno
        fields = [
            'id',
            'medico_id',
            'medico_nombre',
            'paciente_nombre',
            'fecha_hora_inicio',
            'fecha_hora_fin',
            'estado',
            'asistencia_confirmada_en',
            'requiere_aceptacion_paciente',
            'reprogramaciones_paciente',
            'motivo_reserva',
            'modalidad_cobertura',
            'tipo',
            'viene_de_pedido_estudio',
            'estudio_nombre',
            'estudio_complementario',
            'puede_cancelar',
            'puede_reprogramar',
            'motivo_bloqueo_reprogramar',
        ]
        read_only_fields = fields


class TurnosMovil(TurnoViewSet):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]
    serializer_class = TurnoMovilSerializer

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if str(request.user.rol).lower() not in ROLES_MOVIL_TURNOS:
            raise PermissionDenied('Tu rol no gestiona turnos desde la app.')

    def get_queryset(self):
        # El rol médico conserva únicamente su propia agenda incluso con is_staff.
        qs = Turno.objects.select_related(
            'medico',
            'paciente',
            'recurso',
            'estudio_complementario',
            'estudio_complementario__tipo_estudio',
        )
        if str(self.request.user.rol).lower() == 'medico':
            qs = qs.filter(medico__user=self.request.user)
        else:
            paciente = ensure_paciente_linked_to_user(self.request.user)
            qs = qs.filter(paciente=paciente) if paciente else qs.none()
        fecha = self.request.query_params.get('fecha')
        if fecha:
            try:
                qs = qs.filter(fecha_hora_inicio__date=date.fromisoformat(fecha))
            except ValueError:
                raise ValidationError('Fecha inválida.') from None
        return qs.order_by('fecha_hora_inicio')

    def confirmar_asistencia(self, request, pk=None):
        if str(request.user.rol).lower() != 'paciente':
            raise PermissionDenied('La asistencia la confirma el propio paciente.')
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if turno.estado not in ('RESERVADO', 'CONFIRMADO') or turno.fecha_hora_inicio <= timezone.now():
                raise ValidationError('Este turno ya no admite confirmación de asistencia.')
            if Atencion.objects.filter(turno=turno).exists():
                raise ValidationError('La atención de este turno ya comenzó.')
            if turno.asistencia_confirmada_en is None:
                before = safe_model_snapshot(turno)
                turno.asistencia_confirmada_en = timezone.now()
                turno.save(update_fields=['asistencia_confirmada_en', 'updated_at'])
                _safe_audit(log_update, actor=request.user, entity=turno, before=before,
                    module='turnos', metadata={'accion': 'confirmar_asistencia_paciente'})
        return Response(self.get_serializer(turno).data)

    def cancelar(self, request, pk=None):
        """Cancela el turno (paciente: solo rechazo de reprogramación staff)."""
        from turnos import turno_estado

        motivo = ''
        try:
            motivo = request.data.get('motivo', '')
        except Exception:
            motivo = ''
        if str(request.user.rol).lower() == 'paciente' and not str(motivo or '').strip():
            motivo = 'Paciente rechazó el horario reprogramado desde la app'
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_cancelar_turno(request.user, turno):
                raise PermissionDenied(
                    'No podés cancelar turnos desde la app. Contactá a secretaría. '
                    'Solo podés rechazar un horario que secretaría te haya propuesto.'
                )
            try:
                outcome = turno_estado.cancelar_turno(
                    turno,
                    actor=request.user,
                    motivo=motivo,
                    view_name='TurnosMovil.cancelar',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc
        return self._estado_action_response(outcome)

    def reprogramar_horario(self, request, pk=None):
        from medicos.models import DisponibilidadMedico
        from medicos.agenda import validar_reserva, duracion_de
        from turnos import turno_estado
        class Input(serializers.Serializer):
            horario_id = serializers.IntegerField(min_value=1)
            inicio = serializers.DateTimeField()
            motivo = serializers.CharField(max_length=255, allow_blank=False)
        datos = Input(data=request.data); datos.is_valid(raise_exception=True)
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_reprogramar_turno(request.user, turno):
                msg = (
                    turno_estado.motivo_bloqueo_reprogramacion_paciente(turno)
                    if str(request.user.rol).lower() == 'paciente'
                    else 'No puede reprogramar este turno.'
                )
                raise PermissionDenied(msg)
            try:
                horario = DisponibilidadMedico.objects.select_related('medico', 'recurso').get(
                    pk=datos.validated_data['horario_id'], medico_id=turno.medico_id, activo=True)
            except DisponibilidadMedico.DoesNotExist:
                raise ValidationError('Seleccione un horario del mismo médico.') from None
            from medicos.agenda import tipo_para_recurso
            if horario.tipo != tipo_para_recurso(turno.recurso):
                raise ValidationError('Seleccione el mismo tipo de atención.')
            inicio = datos.validated_data['inicio']
            slot = duracion_de(horario.medico)
            validar_reserva(horario.medico, inicio, inicio+slot, horario.recurso,
                            excluir=turno.pk, exigir_horario=True, horario_id=horario.pk)
            try:
                resultado = turno_estado.reprogramar_turno(turno, actor=request.user,
                    fecha_hora_inicio=inicio, fecha_hora_fin=inicio+slot,
                    motivo=datos.validated_data['motivo'], recurso=horario.recurso)
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError(str(exc)) from exc
        return Response(self.get_serializer(resultado.turno).data)


class MedicosMovil(MedicoViewSet):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]


class InstitucionMovil(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        if not settings.MOBILE_INSTITUTION_CODE or not settings.MOBILE_INSTITUTION_NAME:
            return Response({'detail': 'Institución móvil no configurada.'}, status=503)
        from recepcion.kiosco_origen import resolver_origen_espera_kiosco

        from recepcion.kiosco_origen import url_anuncio_kiosco

        origen = resolver_origen_espera_kiosco(request).get('espera_origin') or ''
        kiosco_anuncio_url = url_anuncio_kiosco(origen)
        return Response(
            {
                'code': settings.MOBILE_INSTITUTION_CODE,
                'name': settings.MOBILE_INSTITUTION_NAME,
                # Mismo anuncio que el QR impreso; la app lo abre en el navegador del celular.
                'kiosco_anuncio_url': kiosco_anuncio_url,
            }
        )
