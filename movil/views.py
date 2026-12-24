import secrets
from django.conf import settings
from datetime import timedelta, date
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError as DjangoValidationError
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
    from movil.pago_reserva import reserva_consulta_movil
    from movil.reserva_online import puede_verificar_transferencias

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
        # Aditivo: modo de reserva de consultas en la app (no afecta lectura ni reagenda).
        'reserva_consulta': (
            reserva_consulta_movil() if paciente is not None and rol in ROLES_MOVIL_TURNOS else None
        ),
        # TURNOS-M06 (aditivo): solo decide si la app muestra la bandeja de transferencias;
        # la API revalida rol, titularidad, asignación y sede en cada petición.
        'puede_verificar_transferencias': puede_verificar_transferencias(user),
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

    MSG_LLAMADO_INVALIDO = 'No pudimos confirmar el llamado. Abrí de nuevo el aviso.'
    MSG_LLAMADO_NO_VIGENTE = 'Ese llamado ya no está vigente.'
    CLAVES_ESTRICTAS = ('llegada_id', 'llamado_en', 'institucion')

    def _paciente(self, request):
        if str(request.user.rol).lower() != 'paciente':
            return None
        return ensure_paciente_linked_to_user(request.user)

    def get(self, request):
        from recepcion.services import llamado_vigente_paciente, nombre_publico_paciente

        from .views_recepcion import bloquear_titular_movil

        paciente = self._paciente(request)
        llegada = None
        if paciente:
            # M08b: misma elección que el POST (titular bajo bloqueo, hoy con zona,
            # vigente, turno propio, no futuro).
            with transaction.atomic():
                if bloquear_titular_movil(request, paciente.pk):
                    llegada = llamado_vigente_paciente(paciente.pk)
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
                # M08b (aditivo): la app descarta avisos de otra institución.
                'institucion': settings.MOBILE_INSTITUTION_CODE or '',
            }
        )

    # PK de Postgres (``integer``): fuera de rango → inválido, sin consultar la base.
    MAX_ID = 2_147_483_647

    @classmethod
    def _parse_id(cls, raw):
        """Entero positivo estricto: int JSON (no bool ni float) o texto de dígitos."""
        if isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            val = raw
        elif isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 10:
            val = int(raw)
        else:
            return None
        return val if 0 < val <= cls.MAX_ID else None

    def _parse_estricto(self, data):
        """``(llegada_id, llamado_en)`` válidos o ``None`` (nunca cae al modo compatible)."""
        from django.utils.dateparse import parse_datetime

        if set(data.keys()) - set(self.CLAVES_ESTRICTAS):
            return None  # claves desconocidas: no se adivina la intención
        llegada_id = self._parse_id(data.get('llegada_id'))
        if llegada_id is None:
            return None
        raw = data.get('llamado_en')
        if not isinstance(raw, str) or not raw or len(raw) > 64:
            return None
        try:
            llamado_en = parse_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if llamado_en is None or timezone.is_naive(llamado_en):
            return None
        if llamado_en > timezone.now():
            return None  # un llamado futuro no existe
        if 'institucion' in data:
            inst = data.get('institucion')
            codigo = settings.MOBILE_INSTITUTION_CODE or ''
            if not isinstance(inst, str) or not codigo or inst.strip().upper() != codigo.upper():
                return None
        return llegada_id, llamado_en

    @staticmethod
    def _cuerpo_vacio(data) -> bool:
        """Solo un cuerpo realmente vacío o ``{}`` habilita el modo compatible.

        DRF entrega ``{}`` para un cuerpo sin contenido y para ``{}``; ``null``, ``[]``,
        números o texto llegan como no-objeto y un JSON roto levanta ``ParseError``.
        """
        return hasattr(data, 'keys') and len(data.keys()) == 0

    def post(self, request):
        """
        Paciente confirma el llamado («Ya voy»).

        M08b: la app actual envía ``llegada_id`` + ``llamado_en`` (y opcional ``institucion``)
        tal como los entregó el GET o el push: solo se confirma ese llamado exacto si sigue
        siendo el vigente del titular. Cuerpo vacío o ``{}`` (apps anteriores) → modo
        compatible: confirma el llamado vigente elegido igual que el GET. Cualquier otro
        cuerpo (JSON no objeto, claves desconocidas, valores parciales, ajenos, viejos o
        futuros) se rechaza sin efectos y nunca usa el modo compatible.
        """
        from recepcion import services as recepcion_services

        from .views_recepcion import bloquear_titular_movil, titular_movil_vigente

        invalido = Response(
            {'ok': False, 'activo': False, 'code': 'llamado_invalido', 'detail': self.MSG_LLAMADO_INVALIDO},
            status=status.HTTP_400_BAD_REQUEST,
        )
        try:
            data = request.data
        except Exception:  # cuerpo ilegible (JSON roto, tipo no soportado): nunca compatible
            return invalido
        compatible = self._cuerpo_vacio(data)
        parsed = None
        if not compatible:
            if not hasattr(data, 'keys'):
                return invalido
            parsed = self._parse_estricto(data)
            if parsed is None:
                return invalido
        estricto = not compatible
        paciente = self._paciente(request)
        llegada = None
        if paciente:
            def revalidar():
                # M08b (revisión): al concluir la espera del bloqueo de la llegada.
                return titular_movil_vigente(request, paciente.pk)

            with transaction.atomic():
                # Titularidad y cuenta desde la base, bajo bloqueo, antes de elegir
                # (orden paciente → llegada; el «Ya voy» no bloquea el turno).
                if bloquear_titular_movil(request, paciente.pk):
                    if estricto:
                        llegada = recepcion_services.confirmar_ya_voy_paciente(
                            paciente_id=paciente.pk, llegada_id=parsed[0], llamado_en=parsed[1],
                            revalidar=revalidar,
                        )
                    else:
                        llegada = recepcion_services.confirmar_ya_voy_paciente(
                            paciente_id=paciente.pk, revalidar=revalidar
                        )
        if not llegada:
            if estricto:
                return Response(
                    {'ok': False, 'activo': False, 'code': 'llamado_no_vigente', 'detail': self.MSG_LLAMADO_NO_VIGENTE},
                    status=status.HTTP_409_CONFLICT,
                )
            return Response({'ok': True, 'activo': False})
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
    reprogramar_hasta = serializers.SerializerMethodField()
    medico_especialidad_id = serializers.SerializerMethodField()
    estado_presentacion = serializers.SerializerMethodField()
    aviso_asistencia = serializers.SerializerMethodField()

    def get_aviso_asistencia(self, obj):
        """TURNOS-M07a (aditivo): aviso por origen para el paciente dueño; ``None`` si no aplica."""
        if not self._es_paciente():
            return None
        from movil.avisos_turno import evaluar_aviso_turno

        aviso = evaluar_aviso_turno(
            self._actor(), obj, puede_reagendar=lambda: self._evaluacion(obj).puede
        )
        return aviso.as_dict() if aviso is not None else None

    def get_tipo(self, obj):
        from medicos.agenda import tipo_para_recurso
        return tipo_para_recurso(obj.recurso)

    def get_viene_de_pedido_estudio(self, obj):
        from estudios.pedido_paciente import turno_viene_de_pedido_paciente
        return turno_viene_de_pedido_paciente(obj)

    def _actor(self):
        request = self.context.get('request')
        return getattr(request, 'user', None) if request else None

    def _es_paciente(self) -> bool:
        user = self._actor()
        return bool(user) and str(getattr(user, 'rol', '') or '').lower() == 'paciente'

    def _cache(self, clave: str, obj, calcular):
        """Memo por turno dentro de esta serialización (lista o detalle)."""
        cache = self.__dict__.setdefault('_memo_turnos_movil', {})
        key = (clave, obj.pk)
        if key not in cache:
            cache[key] = calcular()
        return cache[key]

    def _evaluacion(self, obj):
        from movil.politicas_turno import evaluar_reprogramacion_app

        return self._cache('reprog', obj, lambda: evaluar_reprogramacion_app(self._actor(), obj))

    def _presentacion(self, obj) -> str:
        from movil.politicas_turno import estado_presentacion_paciente

        if not self._es_paciente():
            return obj.estado
        return self._cache('present', obj, lambda: estado_presentacion_paciente(obj))

    def get_estado_presentacion(self, obj):
        return self._presentacion(obj)

    def get_puede_cancelar(self, obj):
        from turnos import turno_estado
        from movil.politicas_turno import ESTADOS_PRESENTACION_CERRADA

        user = self._actor()
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        if self._presentacion(obj) in ESTADOS_PRESENTACION_CERRADA:
            return False
        return turno_estado.puede_cancelar_turno(user, obj)

    def get_puede_reprogramar(self, obj):
        user = self._actor()
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        return self._evaluacion(obj).puede

    def get_motivo_bloqueo_reprogramar(self, obj):
        if not self._es_paciente():
            return ''
        return self._evaluacion(obj).motivo_bloqueo or ''

    def get_reprogramar_hasta(self, obj):
        if not self._es_paciente():
            return None
        return self._evaluacion(obj).reprogramar_hasta

    def get_medico_especialidad_id(self, obj):
        medico = getattr(obj, 'medico', None)
        return getattr(medico, 'especialidad_id', None) if medico else None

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
            'reprogramar_hasta',
            'medico_especialidad_id',
            'estado_presentacion',
            'aviso_asistencia',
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
        from movil.politicas_turno import prefetch_presentacion

        qs = Turno.objects.select_related(
            'medico',
            'paciente',
            'recurso',
            'estudio_complementario',
            'estudio_complementario__tipo_estudio',
            'atencion',
        ).prefetch_related(prefetch_presentacion())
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

    def revision(self, request):
        """Stamp de sync de la app: ``{digest}|{cantidad_de_turnos}``; sin turnos ``0|0``.

        El digest cubre turnos + llegadas del mismo turno/paciente + atención del
        mismo paciente: detecta pase a cola clínica, llamado y apertura/cierre de la
        atención aunque ``Turno.updated_at`` no cambie. Es opaco (no expone conteos
        ni estados clínicos). Agregados en consultas fijas (sin N+1) y solo sobre
        los turnos visibles al usuario.
        """
        import hashlib

        from django.db.models import Count, F, Max, Q
        from recepcion.models import LlegadaRecepcion
        from turnos.models import Atencion

        turnos = Turno.objects.filter(
            pk__in=self.get_queryset().prefetch_related(None).values('pk')
        )
        t = turnos.aggregate(m=Max('updated_at'), n=Count('id'))
        total = int(t['n'] or 0)
        if total == 0:
            return Response({'revision': '0|0'})  # contrato previo, sin más consultas
        llegadas = LlegadaRecepcion.objects.filter(
            turno__in=turnos, paciente_id=F('turno__paciente_id')
        ).exclude(tipo_actividad=LlegadaRecepcion.TipoActividad.EXTRACCION)
        ll = llegadas.aggregate(
            m=Max('updated_at'),
            n=Count('id'),
            cola=Count('id', filter=Q(estado_flujo__in=['EN_ESPERA', 'LLAMADO', 'EN_ATENCION'])),
            med=Count('id', filter=Q(zona_llamado='MEDICO')),
        )
        at = Atencion.objects.filter(
            turno__in=turnos, paciente_id=F('turno__paciente_id')
        ).aggregate(
            m=Max('updated_at'),
            n=Count('id'),
            fin=Count('id', filter=Q(estado_clinico=Atencion.EstadoClinico.FINALIZADA)),
            rev=Count('id', filter=Q(estado_clinico=Atencion.EstadoClinico.EN_REVISION)),
        )

        def iso(v):
            return v.isoformat() if v else '0'

        interno = '|'.join([
            iso(t['m']), str(total),
            iso(ll['m']), str(ll['n'] or 0), str(ll['cola'] or 0), str(ll['med'] or 0),
            iso(at['m']), str(at['n'] or 0), str(at['fin'] or 0), str(at['rev'] or 0),
        ])
        digest = hashlib.sha256(interno.encode()).hexdigest()[:32]
        return Response({'revision': f'{digest}|{total}'})

    def _bloquear_si_consulta_en_curso(self, request, turno) -> None:
        if str(getattr(request.user, 'rol', '') or '').lower() != 'paciente':
            return
        from movil.politicas_turno import MSG_EN_CURSO, presentacion_cerrada

        if presentacion_cerrada(turno):
            raise PermissionDenied(MSG_EN_CURSO)

    # --- Puntos de extensión de TurnoViewSet (solo canal app) -----------------

    def _validar_canal_reserva_paciente(self, paciente, horario, modalidad) -> None:
        """App: solo franjas CONSULTA en consultorio y, con el cobro móvil
        encendido, solo consulta PARTICULAR con pago efectivo (ninguna alta por este
        POST: el cobro va por la retención CBU de ``movil.reserva_online``). Flag
        apagado: reserva actual sin cobro."""
        from movil.pago_reserva import assert_reserva_pago_ok, validar_franja_consulta_movil

        validar_franja_consulta_movil(horario)
        assert_reserva_pago_ok(paciente=paciente, modalidad=modalidad, tipo='CONSULTA')

    def _validar_tope_reserva_paciente(self, paciente, medico) -> None:
        """App: una consulta futura por paciente y especialidad (no tope global).

        La fila del paciente ya quedó bloqueada (una sola vez) por ``reservar_horario``
        dentro de su atomic, antes de este control y de los cerrojos de médico/recurso.
        """
        from turnos.paciente_reserva import (
            TopeEspecialidadError,
            validar_tope_consulta_por_especialidad,
        )

        try:
            validar_tope_consulta_por_especialidad(paciente, medico)
        except TopeEspecialidadError as exc:
            raise ValidationError({'detail': exc.message, 'code': 'tope_especialidad'}) from exc

    def _puede_reprogramar(self, user, turno) -> bool:
        from movil.politicas_turno import puede_reprogramar_turno_app

        return puede_reprogramar_turno_app(user, turno)

    def _motivo_bloqueo_reprogramar(self, user, turno) -> str:
        from movil.politicas_turno import motivo_bloqueo_reprogramacion_app

        return motivo_bloqueo_reprogramacion_app(user, turno) or 'No puede reprogramar este turno.'

    def _politica_reprogramacion_paciente(self):
        from movil.politicas_turno import motivo_bloqueo_reprogramacion_app

        return motivo_bloqueo_reprogramacion_app

    def _preparar_reprogramacion(self, user, turno, nuevo_inicio) -> bool:
        """Con el turno ya bloqueado y antes de mutar nada.

        1. Paciente: rechaza el mismo instante del turno (comparado normalizado, no
           como texto) sin consumir la reprogramación, sin historial ni aviso, y antes
           de tomar cerrojos.
        2. Cualquier rol: bloquea la fila del paciente UNA vez por flujo, antes de
           validar disponibilidad/separación y antes de los cerrojos de médico/
           consultorio (``validar_reserva`` de la vista). Devuelve ``True`` para que
           ``reprogramar_turno`` no lo repita.
        """
        if str(getattr(user, 'rol', '') or '').lower() == 'paciente':
            from movil.politicas_turno import MSG_MISMO_HORARIO, mismo_instante

            if mismo_instante(nuevo_inicio, turno.fecha_hora_inicio):
                raise ValidationError({'detail': MSG_MISMO_HORARIO, 'code': 'mismo_horario'})
        if not turno.paciente_id:
            return False
        from turnos.paciente_reserva import bloquear_paciente

        bloquear_paciente(turno.paciente)
        return True

    def _programar_aviso_reprogramacion(self, actor, turno_id: int) -> None:
        """Aviso al paciente después del commit (una vez; nada si hay rollback)."""
        es_paciente = str(getattr(actor, 'rol', '') or '').lower() == 'paciente'

        def _enviar():
            # El cambio ya está confirmado: ningún fallo del aviso debe volverlo error.
            try:
                from turnos.notificar_reprogramacion import (
                    avisar_reprogramacion_autogestion,
                    notificar_reprogramacion,
                )

                turno = (
                    Turno.objects.select_related('paciente', 'medico')
                    .filter(pk=turno_id)
                    .first()
                )
                if turno is None:
                    return
                if es_paciente:
                    # Autogestión: solo push; sin WhatsApp adicional.
                    avisar_reprogramacion_autogestion(turno)
                else:
                    notificar_reprogramacion(turno)
            except Exception:
                import logging

                logging.getLogger(__name__).exception(
                    'Fallo del aviso post-commit de reprogramación turno_id=%s', turno_id
                )

        transaction.on_commit(_enviar)

    def _notificar_reprogramacion(self, outcome, response):
        self._programar_aviso_reprogramacion(self.request.user, outcome.turno.pk)
        data = dict(response.data)
        # Solo se programó el intento post-commit: no implica entrega.
        data['aviso_reprogramacion'] = 'programado'
        response.data = data
        return response

    def confirmar_asistencia(self, request, pk=None):
        if str(request.user.rol).lower() != 'paciente':
            raise PermissionDenied('La asistencia la confirma el propio paciente.')
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            self._bloquear_canal_heredado_m07(turno, accion='asistencia')
            if turno.estado not in ('RESERVADO', 'CONFIRMADO') or turno.fecha_hora_inicio <= timezone.now():
                raise ValidationError('Este turno ya no admite confirmación de asistencia.')
            if Atencion.objects.filter(turno=turno).exists():
                raise ValidationError('La atención de este turno ya comenzó.')
            self._bloquear_si_consulta_en_curso(request, turno)
            if turno.asistencia_confirmada_en is None:
                before = safe_model_snapshot(turno)
                turno.asistencia_confirmada_en = timezone.now()
                turno.save(update_fields=['asistencia_confirmada_en', 'updated_at'])
                _safe_audit(log_update, actor=request.user, entity=turno, before=before,
                    module='turnos', metadata={'accion': 'confirmar_asistencia_paciente'})
        return Response(self.get_serializer(turno).data)

    # --- TURNOS-M07a: respuesta de asistencia y atajos heredados ---------------

    def _bloquear_canal_heredado_m07(self, turno, *, accion: str) -> None:
        """Paciente: turnos PRESENCIAL/PAGADO_APP no se confirman por /asistencia/ ni
        /confirmar/ (salvo aceptar una propuesta de staff). Legacy y otros roles: igual."""
        if str(getattr(self.request.user, 'rol', '') or '').lower() != 'paciente':
            return
        from movil.avisos_turno import motivo_bloqueo_canal_heredado

        motivo = motivo_bloqueo_canal_heredado(turno, accion=accion)
        if motivo:
            raise PermissionDenied({'detail': motivo, 'code': 'canal_no_admitido'})

    def confirmar(self, request, pk=None):
        """Igual que ``TurnoViewSet.confirmar`` + cierre del atajo M07 (solo canal app).

        Aceptar una propuesta de staff (``requiere_aceptacion_paciente``) no cambia.
        """
        from turnos import turno_estado

        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_confirmar_turno(request.user, turno):
                raise PermissionDenied('No tiene permiso para confirmar este turno.')
            self._bloquear_si_consulta_en_curso(request, turno)
            self._bloquear_canal_heredado_m07(turno, accion='confirmar')
            try:
                outcome = turno_estado.confirmar_turno(
                    turno,
                    actor=request.user,
                    view_name='TurnoViewSet.confirmar',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc
        return self._estado_action_response(outcome)

    def respuesta_asistencia(self, request, pk=None):
        """POST ``turnos/<pk>/respuesta-asistencia/`` — «Sí, asistiré» / «No asistiré».

        Solo paciente titular y turnos PRESENCIAL. Transaccional e idempotente; todo
        se revalida con cerrojos. Estudios «No asistiré»: servicio de estudios con
        cerrojos estudio → sesión → turno (la vista no bloquea antes el turno).
        """
        from movil import avisos_turno as av

        if str(request.user.rol).lower() != 'paciente':
            raise PermissionDenied('La asistencia la responde el propio paciente.')

        class Input(serializers.Serializer):
            respuesta = serializers.ChoiceField(choices=av.RESPUESTAS)
            inicio = serializers.DateTimeField()
            confirmar_liberacion = serializers.BooleanField(required=False, default=False)

        datos = Input(data=request.data)
        if not datos.is_valid():
            raise ValidationError({'detail': 'Revisá la respuesta enviada.', 'code': 'datos_invalidos'})
        respuesta = datos.validated_data['respuesta']
        inicio = datos.validated_data['inicio']
        if respuesta == av.RESPUESTA_NO_ASISTIRE and not datos.validated_data['confirmar_liberacion']:
            raise ValidationError({'detail': av.MSG_CONFIRMAR_LIBERACION, 'code': 'confirmar_liberacion'})
        # Visibilidad (titularidad) sin bloquear: 404 genérico para turnos ajenos.
        if not self.get_queryset().filter(pk=pk).exists():
            from rest_framework.exceptions import NotFound

            raise NotFound()

        estado_previo: dict = {}

        def validar(turno) -> bool:
            ya_aplicada = av.validar_respuesta(request.user, turno, respuesta, inicio)
            estado_previo['estado'] = turno.estado
            return ya_aplicada

        from turnos import turno_estado

        try:
            with transaction.atomic():
                if respuesta == av.RESPUESTA_NO_ASISTIRE:
                    turno, applied = self._no_asistire(request, int(pk), validar)
                else:
                    turno, applied = self._asistire(request, int(pk), validar)
                if applied:
                    # Evidencia atómica (misma TX): si falla, no queda el cambio.
                    av.registrar_respuesta_auditada(
                        request.user,
                        turno,
                        respuesta=respuesta,
                        estado_anterior=estado_previo.get('estado', ''),
                    )
        except av.RespuestaAsistenciaError as exc:
            return Response({'detail': exc.message, 'code': exc.code}, status=exc.status)
        except (turno_estado.TurnoEstadoTransitionError, DjangoValidationError):
            # Rechazo controlado del estado del turno/sesión: nunca 500 ni texto técnico.
            return Response({'detail': av.MSG_NO_VIGENTE, 'code': 'no_vigente'}, status=409)
        visible = self.get_queryset().filter(pk=turno.pk).first()
        return Response(
            {
                'respuesta': respuesta,
                'applied': applied,
                'estado': turno.estado,
                'turno': self.get_serializer(visible).data if visible is not None else None,
            }
        )

    def _turno_bloqueado_o_404(self, pk: int):
        from movil import avisos_turno as av

        turno = Turno.objects.select_for_update().filter(pk=pk).first()
        if turno is None:
            raise av.RespuestaAsistenciaError('No encontrado.', 'no_encontrado', 404)
        return turno

    def _asistire(self, request, pk: int, validar):
        """RESERVADO → CONFIRMADO (si hace falta) + asistencia confirmada, una sola TX."""
        from turnos import turno_estado

        turno = self._turno_bloqueado_o_404(pk)
        if validar(turno):
            return turno, False
        if turno.estado == Turno.Estado.RESERVADO:
            turno_estado.confirmar_turno(
                turno, actor=request.user, view_name='TurnosMovil.respuesta_asistencia'
            )
        turno.asistencia_confirmada_en = timezone.now()
        turno.save(update_fields=['asistencia_confirmada_en', 'updated_at'])
        return turno, True

    def _no_asistire(self, request, pk: int, validar):
        """Libera el horario. Consulta: ``turno_estado.cancelar_turno``. Estudio: servicio
        de estudios (no anula la indicación; la sesión queda PENDIENTE)."""
        from estudios import services as estudios_services
        from movil import avisos_turno as av
        from turnos import turno_estado

        ubicacion = estudios_services.ubicar_sesion_de_turno(pk)
        if ubicacion is not None:
            try:
                return estudios_services.registrar_no_asistencia_turno_estudio(
                    turno_id=pk, user=request.user, validar=validar, ubicacion=ubicacion
                )
            except estudios_services.RespuestaEstudioConflicto as exc:
                raise av.RespuestaAsistenciaError(exc.message, exc.code, 409) from exc
            except (DjangoValidationError, turno_estado.TurnoEstadoTransitionError) as exc:
                raise av.RespuestaAsistenciaError(av.MSG_NO_VIGENTE, 'no_vigente', 409) from exc

        turno = self._turno_bloqueado_o_404(pk)
        if validar(turno):
            return turno, False
        try:
            turno_estado.cancelar_turno(
                turno,
                actor=request.user,
                motivo=av.MOTIVO_NO_ASISTIRE,
                view_name='TurnosMovil.respuesta_asistencia',
                extra_metadata={'respuesta_paciente': 'NO_ASISTIRE', 'canal': 'app_movil'},
            )
        except turno_estado.TurnoEstadoTransitionError as exc:
            raise av.RespuestaAsistenciaError(av.MSG_NO_VIGENTE, 'no_vigente', 409) from exc
        return turno, True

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
            self._bloquear_si_consulta_en_curso(request, turno)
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
            if not self._puede_reprogramar(request.user, turno):
                raise PermissionDenied(self._motivo_bloqueo_reprogramar(request.user, turno))
            # Antes de los cerrojos de médico/consultorio (orden turno → paciente → médico).
            paciente_bloqueado = self._preparar_reprogramacion(
                request.user, turno, datos.validated_data['inicio'])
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
                    motivo=datos.validated_data['motivo'], recurso=horario.recurso,
                    view_name='TurnosMovil.reprogramar_horario',
                    politica_paciente=self._politica_reprogramacion_paciente(),
                    paciente_bloqueado=paciente_bloqueado)
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError(str(exc)) from exc
            if resultado.applied:
                self._programar_aviso_reprogramacion(request.user, resultado.turno.pk)
        return Response(self.get_serializer(resultado.turno).data)


class MedicosMovil(MedicoViewSet):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil]

    def slots(self, request, pk=None):
        """Paciente: solo horarios de consulta (la app no reserva estudios).

        Los turnos de estudio ya otorgados se siguen viendo en ``/turnos/``;
        el rol médico conserva la consulta completa.
        """
        if str(getattr(request.user, 'rol', '') or '').lower() == 'paciente':
            from movil.pago_reserva import MSG_SOLO_CONSULTA

            tipo = request.query_params.get('tipo', 'CONSULTA')
            if tipo != 'CONSULTA' or request.query_params.get('tipo_estudio'):
                raise ValidationError({'detail': MSG_SOLO_CONSULTA, 'code': 'solo_consulta'})
        return super().slots(request, pk=pk)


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
