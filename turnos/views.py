"""
ViewSets para la app turnos.
"""
import logging
from rest_framework import viewsets, filters, status
from rest_framework.exceptions import MethodNotAllowed, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from django.utils import timezone
from django.db import transaction
from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from django.db.models import Count, Max, Q
from datetime import datetime
from archivos_medicos.access import paciente_ids_vinculados_a_medico
from pacientes.services import ensure_paciente_linked_to_user

from medicos.models import Medico
from .models import Turno, Recurso, Atencion, ConsultaAmbulatoria, EvolucionInternacion
from . import turno_estado
from .services import AtencionService, BusinessLogicError, _detail_from_django_validation
from .serializers import (
    TurnoSerializer,
    RecursoSerializer,
    ConsultaAmbulatoriaSerializer,
    EvolucionInternacionSerializer,
    consulta_ambulatoria_tiene_contenido,
)
# Usar el AtencionSerializer completo de api.serializers que incluye documentos
from api.serializers import AtencionSerializer
from api.permissions import (
    AtencionPermission,
    IsMedicoOrEnfermeriaOrAdmin,
    emr_staff_or_admin_global,
    filter_atencion_queryset_for_user,
    get_normalized_role,
)
from auditoria.audit_service import log_create, log_delete, log_update
from auditoria.snapshot import safe_model_snapshot

logger = logging.getLogger(__name__)

from usuarios.roles import (
    ROLES_AGENDA_TURNOS_LECTURA,
    ROLES_ESTUDIO_COMPLEMENTARIO,
    ROLES_LIMS_OPERADOR,
    ROLES_SECRETARIA_EMR,
    es_secretaria_institucional,
)

_ROLES_AGENDA_GLOBAL_TURNOS = frozenset({'admin', 'enfermeria', *ROLES_SECRETARIA_EMR}) | ROLES_AGENDA_TURNOS_LECTURA
_TIPOS_RECURSO_ESTUDIO_TURNOS = ('SALA_PROCEDIMIENTO', 'SALA_HEMODINAMIA')


def _puede_ver_agenda_global_turnos(user) -> bool:
    """Agenda institucional de turnos: staff operativo, no médico estándar."""
    if emr_staff_or_admin_global(user):
        return True
    return (getattr(user, 'rol', '') or '').lower() in _ROLES_AGENDA_GLOBAL_TURNOS


def _rol_usuario(user) -> str:
    return (getattr(user, 'rol', '') or '').lower()


def _puede_gestionar_turnos_global(user) -> bool:
    """Crear/modificar turnos en agenda institucional (no incluye enfermería en C5.8.1)."""
    if emr_staff_or_admin_global(user):
        return True
    return _rol_usuario(user) == 'admin' or _rol_usuario(user) in ROLES_SECRETARIA_EMR


def _es_enfermeria(user) -> bool:
    return _rol_usuario(user) == 'enfermeria'


def _es_operador_lims(user) -> bool:
    """Técnico laboratorio o bioquímico (misma capacidad operativa LIMS)."""
    return _rol_usuario(user) in ROLES_LIMS_OPERADOR


def _es_rol_agenda_solo_lectura(user) -> bool:
    """Enfermería, operadores LIMS y profesionales de estudio: agenda sin mutación."""
    if _es_enfermeria(user) or _es_operador_lims(user):
        return True
    return _rol_usuario(user) in ROLES_ESTUDIO_COMPLEMENTARIO


def _safe_audit(callable_, *args, **kwargs):
    """Best-effort wrapper para auditoría: no debe romper el request."""
    try:
        callable_(*args, **kwargs)
    except Exception:  # pragma: no cover - auditoría no debe afectar el flujo
        logger.exception("Fallo silencioso en auditoría: %s", getattr(callable_, "__name__", "audit"))


class RecursoViewSet(viewsets.ModelViewSet):
    """ViewSet para gestionar Recursos.

    - Lectura: cualquier usuario autenticado.
    - Escritura (POST/PUT/PATCH): solo administradores.
    - DELETE: NO realiza borrado físico. Hace baja lógica (``activo=False``)
      para preservar la trazabilidad de turnos asociados (``Turno.recurso``
      usa ``CASCADE`` a nivel de base de datos).
    """

    queryset = Recurso.objects.filter(activo=True)
    serializer_class = RecursoSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['ubicacion', 'tipo_recurso', 'activo']
    search_fields = ['nombre']
    ordering = ['nombre']

    def get_queryset(self):
        qs = super().get_queryset()
        from usuarios.sedes import sedes_efectivas

        sedes = sedes_efectivas(self.request.user)
        if sedes is not None:
            qs = qs.filter(ubicacion__in=sedes)
        return qs

    def get_permissions(self):
        """Solo Admin puede escribir o dar de baja; el resto, sólo leer."""
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsAdminUser()]
        return super().get_permissions()

    def perform_create(self, serializer):
        with transaction.atomic():
            instance = serializer.save()
            _safe_audit(
                log_create,
                actor=self.request.user,
                entity=instance,
                module="turnos",
                metadata={"view": "RecursoViewSet.perform_create"},
            )

    def perform_update(self, serializer):
        before = safe_model_snapshot(self.get_object())
        with transaction.atomic():
            # M09a2b1: ``RecursoSerializer.update`` bloquea, relee y protege sede/tipo.
            instance = serializer.save()
            _safe_audit(
                log_update,
                actor=self.request.user,
                entity=instance,
                before=before,
                module="turnos",
                metadata={"view": "RecursoViewSet.perform_update"},
            )

    def destroy(self, request, *args, **kwargs):
        """Baja lógica del recurso para evitar la cascada destructiva.

        ``Turno.recurso`` está definido con ``on_delete=CASCADE``, por lo que
        un DELETE físico borraría todos los turnos históricos asociados y
        rompería la trazabilidad clínica/operativa. En su lugar marcamos el
        recurso como ``activo=False`` y lo registramos en auditoría como
        actualización (no como delete).
        """
        instance = self.get_object()
        before = safe_model_snapshot(instance)

        if not instance.activo:
            return Response(status=status.HTTP_204_NO_CONTENT)

        with transaction.atomic():
            instance.activo = False
            instance.save(update_fields=["activo", "updated_at"])
            _safe_audit(
                log_update,
                actor=request.user,
                entity=instance,
                before=before,
                module="turnos",
                metadata={
                    "view": "RecursoViewSet.destroy",
                    "action": "soft_delete",
                },
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class TurnoViewSet(viewsets.ModelViewSet):
    """
    ViewSet para gestionar Turnos.
    Incluye filtros por fecha, médico, paciente y estado.
    """
    queryset = (
        Turno.objects.select_related(
            'paciente',
            'medico',
            'recurso',
            'atencion',
            'atencion__consulta_ambulatoria',
            'atencion__registro_procedimiento',
            'atencion__registro_quirurgico',
            'estudio_complementario',
            'estudio_complementario__tipo_estudio',
            'estudio_complementario__medico_solicitante',
        )
        .all()
    )
    serializer_class = TurnoSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['medico', 'paciente', 'estado', 'recurso']
    search_fields = ['motivo_reserva']
    ordering_fields = ['fecha_hora_inicio', 'fecha_hora_fin', 'estado']
    ordering = ['fecha_hora_inicio']
    
    def get_queryset(self):
        """
        Filtrado por rol según reglas de negocio:
        - Admin, staff, secretaría, enfermería: agenda global (``?all=true`` ignorado)
        - Médico: solo turnos propios; ``?all=true`` no escala; sin ficha Medico: vacío
        - Paciente vinculado: solo sus turnos
        - Otros roles (p. ej. laboratorio): ninguno
        """
        queryset = super().get_queryset()
        user = self.request.user
        user_rol = (user.rol or '').lower()

        if _puede_ver_agenda_global_turnos(user):
            from usuarios.sedes import sedes_efectivas

            sedes = sedes_efectivas(user)
            if sedes is not None:
                queryset = queryset.filter(recurso__ubicacion__in=sedes)
            return queryset

        if user_rol == 'medico':
            try:
                med = user.medico
            except ObjectDoesNotExist:
                return queryset.none()
            ids_pac = paciente_ids_vinculados_a_medico(med)
            return queryset.filter(
                Q(medico=med)
                | Q(estudio_complementario__medico_solicitante=med)
                | Q(
                    medico__isnull=True,
                    recurso__tipo_recurso__in=_TIPOS_RECURSO_ESTUDIO_TURNOS,
                    paciente_id__in=ids_pac,
                )
            ).distinct()

        pac = ensure_paciente_linked_to_user(user)
        if not pac:
            return queryset.none()
        return queryset.filter(paciente=pac)

    def _deny_readonly_roles_on_write(self) -> None:
        """Enfermería y laboratorio: lectura global sin mutación (C5.8.1)."""
        user = self.request.user
        if _es_rol_agenda_solo_lectura(user):
            raise PermissionDenied('No tiene permiso para modificar turnos.')
        if not _puede_gestionar_turnos_global(user) and _rol_usuario(user) not in {
            'medico',
            'paciente',
        }:
            raise PermissionDenied('No tiene permiso para modificar turnos.')

    def update(self, request, *args, **kwargs):
        self._deny_readonly_roles_on_write()
        user = request.user
        if _rol_usuario(user) in {'paciente', 'medico'} or not _puede_gestionar_turnos_global(user):
            # Sin cambios: ``perform_update`` rechaza a estos roles.
            return super().update(request, *args, **kwargs)
        partial = kwargs.pop('partial', False)
        lookup = self.lookup_url_kwarg or self.lookup_field
        with transaction.atomic():
            # M08a: cerrojo del turno ANTES de leer la instancia y validar el serializer.
            # Así una respuesta móvil de asistencia (o cancelación) ya confirmada no se
            # pisa con una copia vieja de la fila. Orden: turno → paciente → médico → recurso.
            from movil import caja_agenda

            caja_agenda.bloquear_previos(kwargs[lookup])  # estudio → sesión antes del turno
            self._get_turno_locked_for_estado_action(kwargs[lookup])
            # Instancia fresca, con el acceso filtrado (sede) y permisos DRF del objeto.
            instance = self.get_object()
            serializer = self.get_serializer(instance, data=request.data, partial=partial)
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
        if getattr(instance, '_prefetched_objects_cache', None):
            instance._prefetched_objects_cache = {}
        return Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return self.update(request, *args, **kwargs)

    @action(detail=False, methods=['post'], url_path='reservar-horario')
    def reservar_horario(self, request):
        """Reserva del portal: paciente, recurso, duración y estado se resuelven aquí."""
        from rest_framework import serializers
        from medicos.models import DisponibilidadMedico
        from medicos.agenda import validar_reserva, duracion_de
        if _rol_usuario(request.user) != 'paciente':
            raise PermissionDenied('Esta operación corresponde al portal del paciente.')
        class ReservaInput(serializers.Serializer):
            horario_id = serializers.IntegerField(min_value=1)
            inicio = serializers.DateTimeField()
            motivo = serializers.CharField(max_length=255, required=False, allow_blank=True)
            modalidad_cobertura = serializers.ChoiceField(
                choices=Turno.ModalidadCobertura.choices, required=False
            )
        if set(request.data) - {'horario_id', 'inicio', 'motivo', 'modalidad_cobertura'}:
            raise ValidationError('La reserva solo admite horario, inicio, motivo y modalidad de cobertura.')
        datos = ReservaInput(data=request.data)
        datos.is_valid(raise_exception=True)
        with transaction.atomic():
            try:
                horario = DisponibilidadMedico.objects.select_related('medico', 'recurso').get(
                    pk=datos.validated_data['horario_id'], activo=True)
            except DisponibilidadMedico.DoesNotExist:
                raise ValidationError('El horario ya no está disponible.') from None
            if str(getattr(horario, 'tipo', '') or '').upper() == 'ESTUDIO':
                raise ValidationError(
                    'Los turnos de estudio solo los agenda secretaría '
                    '(presencial o por teléfono). Desde el portal solo podés '
                    'reservar consultas.'
                )
            paciente = ensure_paciente_linked_to_user(request.user)
            if not paciente:
                raise ValidationError('Su usuario no tiene una ficha de paciente vinculada.')
            # Cerrojo del paciente ANTES de médico/recurso (orden global): serializa con
            # las reservas CBU del mismo paciente al validar separación.
            from turnos.paciente_reserva import bloquear_paciente

            bloquear_paciente(paciente)
            from pacientes.cobertura_reserva import assert_cobertura_para_modalidad

            modalidad = datos.validated_data.get('modalidad_cobertura', '')
            # Reglas propias del canal (la app agrega franja/cobro); el portal no.
            self._validar_canal_reserva_paciente(paciente, horario, modalidad)
            assert_cobertura_para_modalidad(paciente, modalidad)
            self._validar_tope_reserva_paciente(paciente, horario.medico)
            inicio = datos.validated_data['inicio']
            slot = duracion_de(horario.medico)
            fin = inicio + slot
            validar_reserva(horario.medico, inicio, fin, horario.recurso,
                            exigir_horario=True, horario_id=horario.pk)
            from turnos.separacion_paciente import (
                SeparacionPacienteError,
                validar_separacion_paciente,
            )

            try:
                validar_separacion_paciente(
                    paciente=paciente,
                    inicio=inicio,
                    fin=fin,
                    recurso=horario.recurso,
                    estado=Turno.Estado.RESERVADO,
                )
            except SeparacionPacienteError as exc:
                raise ValidationError({'fecha_hora_inicio': exc.message}) from exc
            from turnos.paciente_reserva import estado_inicial_reserva_paciente
            estado_inicial = estado_inicial_reserva_paciente(inicio)
            turno = Turno.objects.create(
                paciente=paciente,
                medico=horario.medico,
                recurso=horario.recurso,
                fecha_hora_inicio=inicio,
                fecha_hora_fin=fin,
                estado=estado_inicial,
                motivo_reserva=datos.validated_data.get('motivo', ''),
                origen=Turno.Origen.SISTEMA,
                modalidad_cobertura=modalidad,
            )
            _safe_audit(log_create, actor=request.user, entity=turno, module='turnos',
                        metadata={'view': 'TurnoViewSet.reservar_horario'})
        return Response(self.get_serializer(turno).data, status=201)

    def _validar_canal_reserva_paciente(self, paciente, horario, modalidad) -> None:
        """Punto de extensión por canal, dentro del atomic y antes del tope.

        Portal web: sin reglas extra (cobertura, mensajes y tope de siempre, nunca
        condicionados por el cobro móvil). ``TurnosMovil`` lo sobrescribe con la
        franja CONSULTA en consultorio y el cobro de la app.
        """
        return None

    def _validar_tope_reserva_paciente(self, paciente, medico) -> None:
        """Punto de extensión del tope de reservas propias (portal: uno futuro global).

        ``TurnosMovil`` lo sobrescribe con el tope por especialidad. El canal lo
        define la ruta/clase, nunca el cliente.
        """
        from turnos.paciente_reserva import turno_activo_futuro
        if turno_activo_futuro(paciente):
            raise ValidationError(
                'Ya tenés un turno reservado. Si necesitás cambiarlo o sacar otro, '
                'comunicate con secretaría.'
            )

    def _puede_reprogramar(self, user, turno) -> bool:
        """Punto de extensión de la política de reprogramación (web: política normal)."""
        return turno_estado.puede_reprogramar_turno(user, turno)

    def _motivo_bloqueo_reprogramar(self, user, turno) -> str:
        return 'No tiene permiso para reprogramar este turno.'

    def _politica_reprogramacion_paciente(self):
        """Validación final de la política de paciente dentro de ``reprogramar_turno``.

        ``None`` = política normal (web). La app devuelve su propia función.
        """
        return None

    def _bloquear_si_consulta_en_curso(self, request, turno) -> None:
        """Gancho de acciones del paciente con el turno bloqueado.

        Web/staff: sin cambios. La app rechaza si la consulta ya está en atención
        o realizada (presentación del paciente).
        """
        return None

    def _preparar_reprogramacion(self, user, turno, nuevo_inicio) -> bool:
        """Gancho previo a ``reprogramar_turno``, con el turno ya bloqueado.

        Web/staff: sin cambios (el servicio bloquea al paciente). La app lo usa para
        rechazar el mismo horario y bloquear al paciente; devuelve ``True`` si ya lo
        bloqueó, para que el servicio no repita el cerrojo (una vez por flujo).
        """
        return False

    def _notificar_reprogramacion(self, outcome, response):
        """Avisos al paciente tras reprogramar (web/staff: push + WhatsApp existente)."""
        from .notificar_reprogramacion import notificar_reprogramacion

        turno_notif = (
            Turno.objects.select_related('paciente', 'medico')
            .filter(pk=outcome.turno.pk)
            .first()
        )
        if turno_notif is not None:
            notif = notificar_reprogramacion(turno_notif)
            data = dict(response.data)
            data['notificacion'] = notif.as_dict()
            response.data = data
        return response

    def _validar_agenda(self, serializer, instance=None):
        from medicos.agenda import validar_reserva, duracion_de, recurso_de_franja_publicada
        from medicos.models import DisponibilidadMedico
        from rest_framework.exceptions import ValidationError as AgendaValidationError

        data = serializer.validated_data
        if instance and not any(k in data and data[k] != getattr(instance, k)
                                for k in ('medico', 'recurso', 'fecha_hora_inicio', 'fecha_hora_fin')):
            return
        medico = data.get('medico', getattr(instance, 'medico', None))
        if _rol_usuario(self.request.user) == 'medico':
            medico = getattr(self.request.user, 'medico', None)
        inicio = data.get('fecha_hora_inicio', getattr(instance, 'fecha_hora_inicio', None))
        fin = data.get('fecha_hora_fin', getattr(instance, 'fecha_hora_fin', None))
        if not fin and inicio:
            fin = inicio + duracion_de(medico)
            data['fecha_hora_fin'] = fin
        es_sobreturno = data.get(
            'es_sobreturno',
            getattr(instance, 'es_sobreturno', False) if instance else False,
        )
        ya_era_sobreturno = bool(getattr(instance, 'es_sobreturno', False)) if instance else False
        # Alta/activación de sobreturno: solo secretaría institucional.
        if es_sobreturno and not ya_era_sobreturno and not es_secretaria_institucional(self.request.user):
            raise ValidationError({'es_sobreturno': 'Solo secretaría puede agendar sobreturnos.'})
        # Solapamiento solo si secretaría institucional lo autoriza en esta operación
        # (no basta con que el turno ya fuera sobreturno: admin no genera cupo extra).
        permitir_sobreturno = bool(es_sobreturno) and es_secretaria_institucional(self.request.user)
        # Consultorio/sala = el de la franja publicada (no elección libre).
        if medico and inicio and fin and DisponibilidadMedico.objects.filter(medico=medico).exists():
            try:
                data['recurso'] = recurso_de_franja_publicada(
                    medico,
                    inicio,
                    fin,
                    recurso_solicitado=data.get('recurso', getattr(instance, 'recurso', None)),
                )
            except AgendaValidationError as exc:
                raise ValidationError(exc.detail) from exc
        validar_reserva(
            medico,
            inicio,
            fin,
            data.get('recurso', getattr(instance, 'recurso', None)),
            excluir=getattr(instance, 'pk', None),
            permitir_sobreturno=permitir_sobreturno,
        )

    def _bloquear_paciente_de(self, serializer, instance=None) -> None:
        """Cerrojo del paciente efectivo (nuevo o actual) antes de médico/recurso."""
        from turnos.paciente_reserva import bloquear_paciente

        data = serializer.validated_data
        paciente = data['paciente'] if 'paciente' in data else getattr(instance, 'paciente', None)
        if paciente is not None:
            bloquear_paciente(paciente)

    def _revalidar_separacion(self, serializer, *, estado, instance=None) -> None:
        """Separación del paciente DENTRO del atomic, con el estado efectivo.

        El serializer valida antes (fuera del atomic) y con el estado enviado: un alta sin
        estado o con DISPONIBLE que se guarda CONFIRMADO, o un PATCH de paciente que
        compite con una reserva CBU, no deben eludirla. Misma regla de separación de
        siempre (incluye reservas CBU vigentes); no agrega reglas del canal móvil.
        """
        from turnos.separacion_paciente import SeparacionPacienteError, validar_separacion_paciente

        if estado not in (Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO):
            return
        data = serializer.validated_data
        campos = ('paciente', 'medico', 'recurso', 'fecha_hora_inicio', 'fecha_hora_fin')
        if instance is not None and not any(
            k in data and data[k] != getattr(instance, k) for k in campos
        ):
            return

        def valor(k):
            return data[k] if k in data else getattr(instance, k, None)

        paciente, inicio = valor('paciente'), valor('fecha_hora_inicio')
        if paciente is None or not inicio:
            return
        try:
            validar_separacion_paciente(
                paciente=paciente,
                inicio=inicio,
                fin=valor('fecha_hora_fin'),
                recurso=valor('recurso'),
                excluir_turno_id=getattr(instance, 'pk', None),
                estado=estado,
            )
        except SeparacionPacienteError as exc:
            raise ValidationError({'fecha_hora_inicio': exc.message}) from exc

    def perform_create(self, serializer):
        """
        Matriz de creación (C5.8.1): solo secretaría/admin crean turnos por API.
        El paciente reserva vía ``reservar-horario``; el médico solo inicia atención.
        Turnos creados por secretaría nacen CONFIRMADO.
        """
        user = self.request.user
        rol = _rol_usuario(user)
        if rol == 'paciente':
            raise PermissionDenied('Reserve desde los horarios disponibles del portal.')
        if rol == 'medico':
            raise PermissionDenied(
                'La gestión de turnos corresponde a secretaría. '
                'Inicie la atención clínica desde un turno confirmado.'
            )
        if not _puede_gestionar_turnos_global(user):
            raise PermissionDenied('No tiene permiso para crear turnos.')

        self._assert_recurso_en_sede(user, serializer.validated_data.get('recurso'))

        # M08a: alta de ventanilla (origen PRESENCIAL explícito) nace RESERVADO para el
        # aviso de la víspera (M07). Sin origen o con SISTEMA/TELEFONO: CONFIRMADO, como antes.
        origen = serializer.validated_data.get('origen') or Turno.Origen.SISTEMA
        es_ventanilla = origen == Turno.Origen.PRESENCIAL
        if es_ventanilla and serializer.validated_data.get('paciente') is None:
            raise ValidationError({'paciente_id': 'El turno presencial requiere paciente.'})
        estado_alta = Turno.Estado.RESERVADO if es_ventanilla else Turno.Estado.CONFIRMADO

        with transaction.atomic():
            # Orden de cerrojos: paciente → médico → recurso (validar_reserva). El estado
            # efectivo del alta lo fija el servidor, aunque el cliente omita o envíe otro.
            self._bloquear_paciente_de(serializer)
            self._validar_agenda(serializer)
            # La franja publicada puede fijar otro recurso: revalidar su sede.
            self._assert_recurso_en_sede(user, serializer.validated_data.get('recurso'))
            self._revalidar_separacion(serializer, estado=estado_alta)
            instance = serializer.save(estado=estado_alta)

            _safe_audit(
                log_create,
                actor=user,
                entity=instance,
                module="turnos",
                metadata={
                    "view": "TurnoViewSet.perform_create",
                    "origen": instance.origen,
                    "modalidad_cobertura": instance.modalidad_cobertura,
                    "estado_alta": instance.estado,
                },
            )

    @staticmethod
    def _assert_recurso_en_sede(user, recurso) -> None:
        from usuarios.sedes import sedes_efectivas

        sedes = sedes_efectivas(user)
        if sedes is not None and recurso is not None and recurso.ubicacion not in sedes:
            raise ValidationError({
                'recurso_id': f'El recurso pertenece a {recurso.ubicacion}; su usuario solo opera en {", ".join(sedes)}.',
            })

    @staticmethod
    def _sedes_personal(user):
        """Sedes que restringen al PERSONAL (``None`` = sin filtro).

        Pacientes (portal/app) no quedan alcanzados: la restricción de sede es de la
        agenda institucional, no del circuito del paciente.
        """
        from usuarios.sedes import sedes_efectivas

        if _rol_usuario(user) == 'paciente':
            return None
        return sedes_efectivas(user)

    def _validador_sede_reprogramacion(self, user):
        """Valida, dentro de la operación, la sede del recurso FINAL resuelto."""
        sedes = self._sedes_personal(user)
        if sedes is None:
            return None

        def validar(recurso) -> None:
            if recurso is None:
                return
            # Ubicación vigente en BD (no la del objeto en memoria).
            ubicacion = (
                Recurso.objects.filter(pk=recurso.pk).values_list('ubicacion', flat=True).first()
            )
            if ubicacion not in sedes:
                raise ValidationError({
                    'recurso_id': (
                        'El horario elegido corresponde a un consultorio de otra sede; '
                        f'su usuario solo opera en {", ".join(sedes)}.'
                    ),
                })

        return validar

    def _proteger_origen_y_cobertura(self, serializer, instance) -> None:
        """M08a: PATCH/PUT no recalifica el canal ni altera la cobertura de un turno pagado.

        - ``origen``: fijo desde el alta (define avisos M07 y políticas de la app).
        - ``modalidad_cobertura``: editable por el personal salvo que el turno (o su
          cadena de reprogramaciones) tenga un pago de la app.
        Reenviar el mismo valor es idempotente.
        """
        data = serializer.validated_data
        if 'origen' in data and (data['origen'] or '') != (instance.origen or ''):
            raise ValidationError({
                'origen': 'El origen de la reserva no se modifica una vez otorgado el turno.',
            })
        if 'modalidad_cobertura' in data and (data['modalidad_cobertura'] or '') != (
            instance.modalidad_cobertura or ''
        ):
            from movil.retenciones import turno_con_pago_app

            if turno_con_pago_app(instance):
                raise ValidationError({
                    'modalidad_cobertura': (
                        'Este turno tiene un pago registrado desde la app: la cobertura '
                        'no se puede cambiar. Comunicate con administración.'
                    ),
                })

    @staticmethod
    def _proteger_compromiso_agenda(serializer, instance) -> None:
        """M09a2b1: con pago de app o cuenta de caja en la cadena, la edición directa no
        cambia paciente, médico, origen, cobertura, franja, estado ni mueve el recurso
        fuera de la sede/tipo/habilitación acordados. Sin compromiso: sin cambios.

        Regla única en ``caja_agenda.proteger_edicion_turno`` (estudio → sesión → turno →
        pacientes → médicos → recursos, ordenados por pk, con relectura bajo cerrojo). Se
        invoca ANTES de ``_bloquear_paciente_de``; el recurso final que fija la franja se
        revalida en ``TurnoSerializer.update`` (misma regla) al guardar.
        """
        from movil import caja_agenda

        try:
            caja_agenda.proteger_edicion_turno(instance.pk, serializer.validated_data)
        except caja_agenda.CompromisoAgendaError as exc:
            raise ValidationError({exc.campo or 'detail': exc.message}) from None

    def _reject_direct_estado_change(self, serializer) -> None:
        """C5.9.2: ningún rol cambia estado por PATCH/PUT; usar acciones de negocio."""
        if 'estado' not in serializer.validated_data:
            return
        raise ValidationError({
            'estado': (
                'El estado del turno debe modificarse mediante acciones específicas '
                '(confirmar, cancelar, reprogramar, marcar-realizado, marcar-no-asistio).'
            ),
        })

    def perform_update(self, serializer):
        """Matriz de modificación (C5.8.1): solo secretaría/admin mutan la agenda."""
        user = self.request.user
        rol = _rol_usuario(user)
        # Personal: ``update`` ya bloqueó el turno y construyó el serializer sobre la
        # instancia fresca; se usa esa misma (no una segunda lectura).
        instance = serializer.instance if serializer.instance is not None else self.get_object()
        self._reject_direct_estado_change(serializer)
        before = safe_model_snapshot(instance)

        if rol == 'paciente':
            raise PermissionDenied(
                'Si necesitás cambiar o cancelar el turno, comunicate con secretaría.'
            )
        if rol == 'medico':
            raise PermissionDenied(
                'La gestión de turnos corresponde a secretaría. '
                'Inicie o continúe la atención clínica desde el turno.'
            )
        if not _puede_gestionar_turnos_global(user):
            raise PermissionDenied('No tiene permiso para modificar turnos.')

        with transaction.atomic():
            # Turno → paciente → médico → recurso (mismo orden que reprogramar). El turno
            # ya está bloqueado (``update``); se reafirma el cerrojo (no-op en la misma TX)
            # y el estado efectivo es el de la instancia leída bajo cerrojo.
            estado_efectivo = (
                Turno.objects.select_for_update(of=('self',)).filter(pk=instance.pk)
                .order_by('pk').values_list('estado', flat=True).first()
            ) or instance.estado
            # Sede vigente del turno (leída bajo cerrojo).
            self._assert_recurso_en_sede(user, instance.recurso)
            self._proteger_origen_y_cobertura(serializer, instance)
            # Cerrojos ordenados ANTES de ``_bloquear_paciente_de`` (nunca invertidos).
            self._proteger_compromiso_agenda(serializer, instance)
            self._bloquear_paciente_de(serializer, instance)
            self._validar_agenda(serializer, instance)
            # Sede destino: el recurso final (enviado o fijado por la franja publicada).
            self._assert_recurso_en_sede(
                user, serializer.validated_data.get('recurso', instance.recurso)
            )
            self._revalidar_separacion(serializer, instance=instance, estado=estado_efectivo)
            instance = serializer.save()

            _safe_audit(
                log_update,
                actor=user,
                entity=instance,
                before=before,
                module="turnos",
                metadata={"view": "TurnoViewSet.perform_update"},
            )


    def destroy(self, request, *args, **kwargs):
        """Bloquea el DELETE físico de turnos.

        Los turnos son registros clínico-operativos; su eliminación física
        afecta la trazabilidad. La cancelación o el cierre debe resolverse
        por estado (``CANCELADO`` / ``REALIZADO``), no por DELETE.
        """
        raise MethodNotAllowed(
            "DELETE",
            detail=(
                "El borrado físico de turnos no está permitido. "
                "Cancele o finalice el turno cambiando su estado."
            ),
        )

    def _get_turno_locked_for_estado_action(self, pk: int) -> Turno:
        """Visibilidad por ``get_queryset``; bloqueo en tabla base sin OUTER JOIN."""
        if not self.get_queryset().filter(pk=pk).exists():
            raise NotFound()
        return Turno.objects.select_for_update().get(pk=pk)

    def _estado_action_response(self, outcome: turno_estado.TurnoEstadoOutcome) -> Response:
        serializer = self.get_serializer(outcome.turno)
        payload = {
            'message': outcome.message,
            'applied': outcome.applied,
            'estado_anterior': outcome.estado_anterior,
            'estado_nuevo': outcome.estado_nuevo,
            'turno': serializer.data,
        }
        if outcome.turno_anterior_id is not None:
            payload['turno_anterior_id'] = outcome.turno_anterior_id
        return Response(payload, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='revision')
    def revision(self, request):
        """
        Stamp liviano para sync multi-cliente (fase híbrida; sin WebSocket).

        Token = ``{max(updated_at).isoformat()}|{count}`` sobre el queryset
        visible al usuario (mismo alcance que list). Vacío → ``0|0``.
        """
        qs = self.get_queryset()
        agg = qs.aggregate(max_updated=Max('updated_at'), total=Count('id'))
        max_updated = agg.get('max_updated')
        total = int(agg.get('total') or 0)
        if max_updated is None:
            token = f'0|{total}'
        else:
            token = f'{max_updated.isoformat()}|{total}'
        return Response({'revision': token})

    @action(detail=True, methods=['post'], url_path='confirmar')
    def confirmar(self, request, pk=None):
        """Confirma un turno: RESERVADO → CONFIRMADO (idempotente si ya confirmado)."""
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_confirmar_turno(request.user, turno):
                raise PermissionDenied('No tiene permiso para confirmar este turno.')
            self._bloquear_si_consulta_en_curso(request, turno)
            try:
                outcome = turno_estado.confirmar_turno(
                    turno,
                    actor=request.user,
                    view_name='TurnoViewSet.confirmar',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc

        return self._estado_action_response(outcome)

    @action(detail=True, methods=['post'], url_path='cancelar')
    def cancelar(self, request, pk=None):
        """Cancela un turno (motivo obligatorio en body). Idempotente si ya cancelado."""
        motivo = request.data.get('motivo', '')
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_cancelar_turno(request.user, turno):
                raise PermissionDenied('No tiene permiso para cancelar este turno.')
            try:
                outcome = turno_estado.cancelar_turno(
                    turno,
                    actor=request.user,
                    motivo=motivo,
                    view_name='TurnoViewSet.cancelar',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc

        return self._estado_action_response(outcome)

    @action(detail=True, methods=['get'], url_path='slots-reprogramacion')
    def slots_reprogramacion(self, request, pk=None):
        """
        Slots elegibles para reprogramar este turno.
        Paciente: médico y tipo de estudio se resuelven desde el turno (no del query).
        """
        from datetime import date as date_cls

        from medicos.agenda import slots_disponibles
        from estudios.pedido_paciente import salas_ids_para_tipo, tipo_estudio_de_turno

        turno = self.get_object()
        if not self._puede_reprogramar(request.user, turno):
            raise PermissionDenied('No puede consultar horarios de reprogramación para este turno.')
        fecha_str = request.query_params.get('fecha')
        if not fecha_str:
            raise ValidationError({'fecha': 'Indique la fecha (AAAA-MM-DD).'})
        try:
            fecha = date_cls.fromisoformat(fecha_str)
        except ValueError as exc:
            raise ValidationError({'fecha': 'Fecha inválida.'}) from exc
        if turno.medico_id is None:
            raise ValidationError({'detail': 'El turno no tiene médico asignado.'})

        tipo_estudio = tipo_estudio_de_turno(turno)
        recurso_ids = None
        detail = None
        if tipo_estudio is not None:
            recurso_ids = salas_ids_para_tipo(tipo_estudio.pk)
            if not recurso_ids:
                detail = (
                    'El tipo de estudio no tiene salas asociadas en el catálogo. '
                    'Consultá a secretaría.'
                )
                return Response(
                    {
                        'fecha': fecha.isoformat(),
                        'medico_id': turno.medico_id,
                        'tipo_estudio_id': tipo_estudio.pk,
                        'slots': [],
                        'detail': detail,
                    }
                )
        tipo_agenda = 'ESTUDIO' if tipo_estudio is not None else None
        from medicos.agenda import tipo_para_recurso

        if tipo_agenda is None:
            tipo_agenda = tipo_para_recurso(turno.recurso) or 'CONSULTA'

        # M08a: personal con sedes limitadas solo ve franjas de consultorios de su sede.
        sedes = self._sedes_personal(request.user)
        if sedes is not None:
            en_sede = set(
                Recurso.objects.filter(ubicacion__in=sedes).values_list('pk', flat=True)
            )
            recurso_ids = en_sede if recurso_ids is None else set(recurso_ids) & en_sede

        slots = list(
            slots_disponibles(
                turno.medico,
                fecha,
                tipo_agenda,
                recurso_ids=recurso_ids,
            )
        )
        return Response(
            {
                'fecha': fecha.isoformat(),
                'medico_id': turno.medico_id,
                'tipo_estudio_id': tipo_estudio.pk if tipo_estudio else None,
                'slots': slots,
                'detail': detail,
            }
        )

    @action(detail=True, methods=['post'], url_path='reprogramar')
    def reprogramar(self, request, pk=None):
        """Reprograma: turno nuevo en franja libre del médico + cancela el anterior."""
        fecha_hora_inicio = request.data.get('fecha_hora_inicio')
        fecha_hora_fin = request.data.get('fecha_hora_fin')
        motivo = request.data.get('motivo', '')
        medico_obj = None
        recurso_obj = None
        medico_id = request.data.get('medico_id')
        recurso_id = request.data.get('recurso_id')

        if medico_id is not None:
            try:
                medico_obj = Medico.objects.get(pk=medico_id)
            except (Medico.DoesNotExist, ValueError, TypeError):
                raise ValidationError({'medico_id': 'Médico no válido.'}) from None
        if recurso_id is not None:
            try:
                recurso_obj = Recurso.objects.get(pk=recurso_id)
            except (Recurso.DoesNotExist, ValueError, TypeError):
                raise ValidationError({'recurso_id': 'Recurso no válido.'}) from None
            if self._sedes_personal(request.user) is not None:
                self._assert_recurso_en_sede(request.user, recurso_obj)

        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not self._puede_reprogramar(request.user, turno):
                raise PermissionDenied(self._motivo_bloqueo_reprogramar(request.user, turno))
            # M08a: la reprogramación conserva origen y cobertura (turno_estado los copia).
            for campo, actual in (
                ('origen', turno.origen or ''),
                ('modalidad_cobertura', turno.modalidad_cobertura or ''),
            ):
                if campo in request.data and (request.data.get(campo) or '') != actual:
                    raise ValidationError({
                        campo: 'El origen y la cobertura se conservan al reprogramar.',
                    })
            paciente_bloqueado = bool(
                self._preparar_reprogramacion(request.user, turno, fecha_hora_inicio)
            )
            try:
                outcome = turno_estado.reprogramar_turno(
                    turno,
                    actor=request.user,
                    fecha_hora_inicio=fecha_hora_inicio,
                    fecha_hora_fin=fecha_hora_fin,
                    motivo=motivo,
                    medico=medico_obj,
                    recurso=recurso_obj,
                    view_name=f'{type(self).__name__}.reprogramar',
                    politica_paciente=self._politica_reprogramacion_paciente(),
                    paciente_bloqueado=paciente_bloqueado,
                    # M08a: sede del recurso FINAL (franja), con o sin recurso_id.
                    validar_recurso_final=self._validador_sede_reprogramacion(request.user),
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc

        response = self._estado_action_response(outcome)
        if outcome.applied:
            response = self._notificar_reprogramacion(outcome, response)
        return response

    @action(detail=True, methods=['post'], url_path='marcar-realizado')
    def marcar_realizado(self, request, pk=None):
        """Marca turno como REALIZADO (transiciones según rol)."""
        motivo = request.data.get('motivo')
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_marcar_realizado_turno(request.user, turno):
                raise PermissionDenied(
                    'No tiene permiso para marcar este turno como realizado.'
                )
            try:
                outcome = turno_estado.marcar_realizado_turno(
                    turno,
                    actor=request.user,
                    motivo=motivo,
                    view_name='TurnoViewSet.marcar_realizado',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc

        return self._estado_action_response(outcome)

    @action(detail=True, methods=['post'], url_path='marcar-no-asistio')
    def marcar_no_asistio(self, request, pk=None):
        """Registra no asistencia → CANCELADO con metadata ``marcar_no_asistio``."""
        motivo = request.data.get('motivo', '')
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_marcar_no_asistio_turno(request.user, turno):
                raise PermissionDenied(
                    'No tiene permiso para registrar no asistencia en este turno.'
                )
            try:
                outcome = turno_estado.marcar_no_asistio_turno(
                    turno,
                    actor=request.user,
                    motivo=motivo,
                    view_name='TurnoViewSet.marcar_no_asistio',
                )
            except turno_estado.TurnoEstadoTransitionError as exc:
                raise ValidationError({'detail': str(exc)}) from exc

        return self._estado_action_response(outcome)

    @action(detail=True, methods=['post'], url_path='iniciar-atencion')
    def iniciar_atencion(self, request, pk=None):
        """
        Inicia atención clínica desde turno (C5.10.1): crea/obtiene Atención y pasa turno a REALIZADO.
        """
        with transaction.atomic():
            turno = self._get_turno_locked_for_estado_action(pk)
            if not turno_estado.puede_iniciar_atencion_turno(request.user, turno):
                raise PermissionDenied(
                    'No tiene permiso para iniciar atención clínica en este turno.'
                )
            before_turno = safe_model_snapshot(turno)
            try:
                outcome = AtencionService.iniciar_atencion_clinica_desde_turno(turno)
            except BusinessLogicError as exc:
                raise ValidationError({'detail': str(exc)}) from exc
            except DjangoValidationError as exc:
                raise ValidationError({'detail': _detail_from_django_validation(exc)}) from exc

            if outcome.created_new:
                _safe_audit(
                    log_create,
                    actor=request.user,
                    entity=outcome.atencion,
                    module='turnos',
                    metadata={
                        'view': 'TurnoViewSet.iniciar_atencion',
                        'accion': 'iniciar_atencion_turno',
                        'turno_id': turno.pk,
                        'atencion_id': outcome.atencion.pk,
                        'created_new': True,
                    },
                )

            if outcome.turno_estado_changed:
                turno.refresh_from_db()
                _safe_audit(
                    log_update,
                    actor=request.user,
                    entity=turno,
                    before=before_turno,
                    module='turnos',
                    metadata={
                        'accion': 'iniciar_atencion_turno',
                        'turno_id': turno.pk,
                        'atencion_id': outcome.atencion.pk,
                        'estado_anterior': outcome.turno_estado_anterior,
                        'estado_nuevo': outcome.turno_estado_nuevo,
                        'view': 'TurnoViewSet.iniciar_atencion',
                    },
                )

        serializer = AtencionSerializer(
            outcome.atencion,
            context=self.get_serializer_context(),
        )
        http_status = status.HTTP_201_CREATED if outcome.created_new else status.HTTP_200_OK
        return Response(
            {
                'atencion': serializer.data,
                'created_new': outcome.created_new,
                'turno_estado': outcome.turno_estado_nuevo,
                'message': (
                    'Atención iniciada correctamente.'
                    if outcome.created_new
                    else 'Atención ya existente para este turno.'
                ),
            },
            status=http_status,
        )

    def filter_queryset(self, queryset):
        """
        Filtros adicionales por query params:
        - start: Fecha de inicio (fecha_hora_inicio >= start)
        - end: Fecha de fin (fecha_hora_inicio <= end)
        """
        queryset = super().filter_queryset(queryset)
        
        # Filtro por rango de fechas (vital para vista mensual/semanal del calendario)
        start = self.request.query_params.get('start')
        end = self.request.query_params.get('end')
        
        if start:
            try:
                # Intentar parsear como ISO datetime o date
                start_dt = datetime.fromisoformat(start.replace('Z', '+00:00'))
                queryset = queryset.filter(fecha_hora_inicio__gte=start_dt)
            except (ValueError, AttributeError):
                try:
                    # Intentar como date solamente
                    start_dt = datetime.strptime(start, '%Y-%m-%d')
                    queryset = queryset.filter(fecha_hora_inicio__date__gte=start_dt.date())
                except ValueError:
                    pass  # Ignorar si no se puede parsear
        
        if end:
            try:
                end_dt = datetime.fromisoformat(end.replace('Z', '+00:00'))
                queryset = queryset.filter(fecha_hora_inicio__lte=end_dt)
            except (ValueError, AttributeError):
                try:
                    end_dt = datetime.strptime(end, '%Y-%m-%d')
                    queryset = queryset.filter(fecha_hora_inicio__date__lte=end_dt.date())
                except ValueError:
                    pass  # Ignorar si no se puede parsear
        
        return queryset


_ATENCIONES_COMPAT_DEPRECATED_ENDPOINT = "POST /api/atenciones/"
_ATENCIONES_COMPAT_REPLACEMENT_ENDPOINT = "POST /api/turnos/{id}/iniciar-atencion/"
_ATENCIONES_COMPAT_WARNING = (
    '299 - "POST /api/atenciones/ is compatibility-only; '
    'use POST /api/turnos/{id}/iniciar-atencion/ for clinical start"'
)


def _atenciones_compat_deprecation_headers() -> dict[str, str]:
    """Headers HTTP no disruptivos para POST /api/atenciones/ (C5.10.2). Sin PHI."""
    return {
        "Deprecation": "true",
        "X-Synesis-Deprecated-Endpoint": _ATENCIONES_COMPAT_DEPRECATED_ENDPOINT,
        "X-Synesis-Replacement-Endpoint": _ATENCIONES_COMPAT_REPLACEMENT_ENDPOINT,
        "Warning": _ATENCIONES_COMPAT_WARNING,
    }


class AtencionViewSet(viewsets.ModelViewSet):
    """
    ViewSet para gestionar Atenciones.
    Permisos: AtencionPermission (QA-ROLE-01).
    """
    queryset = Atencion.objects.select_related(
        'paciente', 'medico_principal', 'turno', 'internacion', 'internacion__cama__sector'
    ).prefetch_related(
        'documentos', 'documentos__usuario_cargador',
        'consulta_ambulatoria', 'registro_procedimiento', 'registro_quirurgico',
        'evolucion_internacion', 'signos_vitales', 'signos_vitales__registrado_por',
    ).all()
    serializer_class = AtencionSerializer
    permission_classes = [AtencionPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = [
        'paciente', 'medico_principal', 'estado_clinico', 'tipo_atencion',
        'contexto_atencion', 'internacion', 'tipo_intervencion',
    ]
    search_fields = ['paciente__nombre', 'paciente__apellido', 'paciente__dni']
    ordering_fields = ['fecha_admision', 'fecha_cierre', 'estado_clinico']
    ordering = ['-fecha_admision']

    def get_queryset(self):
        """Filtrado por rol (QA-ROLE-01): ver ``filter_atencion_queryset_for_user``."""
        return filter_atencion_queryset_for_user(
            self.request.user,
            super().get_queryset(),
        )

    def destroy(self, request, *args, **kwargs):
        """Bloquea el DELETE físico de atenciones.

        Las atenciones son registros clínicos. Para "anularlas" debe usarse
        el flujo de cierre/observación, no el DELETE.
        """
        raise MethodNotAllowed(
            "DELETE",
            detail=(
                "El borrado físico de atenciones no está permitido. "
                "Use el cierre clínico o registre una observación."
            ),
        )

    def create(self, request, *args, **kwargs):
        """
        Compat/deprecated (C5.10.2): crea u obtiene Atención sin mover el turno a REALIZADO.

        Flujo clínico desde agenda: POST /api/turnos/{id}/iniciar-atencion/.
        Respuesta incluye headers Deprecation / X-Synesis-* / Warning (sin cambiar el JSON).
        """
        turno_raw = request.data.get("turno")
        if not turno_raw:
            return Response(
                {"error": "Se requiere el ID del turno para crear una atención."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        if not emr_staff_or_admin_global(user):
            try:
                medico = user.medico
            except ObjectDoesNotExist:
                medico = None
            if medico is None:
                return Response(
                    {'error': 'No tiene permisos para crear atenciones.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            try:
                turno = Turno.objects.get(pk=turno_raw)
            except (Turno.DoesNotExist, ValueError, TypeError):
                turno = None
            if turno is not None and turno.medico_id is not None and turno.medico_id != medico.id:
                return Response(
                    {'error': 'No tiene permisos para crear atenciones en este turno.'},
                    status=status.HTTP_403_FORBIDDEN,
                )

        try:
            outcome = AtencionService.iniciar_atencion_desde_turno(
                turno_raw,
                usuario_solicitante=request.user,
                observaciones_generales=request.data.get("observaciones_generales", ""),
                api_post_compat=True,
                actor=request.user,
            )
        except BusinessLogicError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        serializer = self.get_serializer(outcome.atencion)
        headers = _atenciones_compat_deprecation_headers()
        if outcome.created_new:
            return Response(
                serializer.data,
                status=status.HTTP_201_CREATED,
                headers=headers,
            )
        return Response(serializer.data, status=status.HTTP_200_OK, headers=headers)

    @action(detail=False, methods=['post'], url_path='iniciar-guardia')
    def iniciar_guardia(self, request):
        """Inicia una atención de guardia cardiológica (walk-in o desde turno)."""
        from medicos.ambito import user_medico_es_solo_ambulatorio

        if user_medico_es_solo_ambulatorio(request.user):
            return Response(
                {'error': 'Tu perfil es solo ambulatorio: no podés iniciar atenciones de guardia.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        paciente_id = request.data.get('paciente_id')
        medico_id = request.data.get('medico_id')
        if not paciente_id:
            return Response({'error': 'paciente_id es requerido.'}, status=status.HTTP_400_BAD_REQUEST)

        if not medico_id:
            try:
                medico_id = request.user.medico_id
            except Exception:
                medico_id = None
        if not medico_id:
            return Response(
                {'error': 'Debe indicar medico_id o iniciar sesión como médico.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            outcome = AtencionService.iniciar_atencion_guardia(
                paciente_id=int(paciente_id),
                medico_id=int(medico_id),
                motivo_consulta=request.data.get('motivo_consulta', ''),
                turno_id=request.data.get('turno_id'),
                observaciones_generales=request.data.get('observaciones_generales', ''),
            )
        except BusinessLogicError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        atencion = (
            self.get_queryset()
            .select_related('paciente', 'medico_principal', 'turno', 'internacion')
            .prefetch_related(
                'consulta_ambulatoria',
                'documentos',
                'evolucion_internacion',
            )
            .get(pk=outcome.atencion.pk)
        )
        serializer = self.get_serializer(atencion)
        status_code = status.HTTP_201_CREATED if outcome.created_new else status.HTTP_200_OK
        if outcome.created_new:
            log_create(
                actor=request.user,
                entity=atencion,
                module='turnos',
                metadata={'action': 'iniciar_guardia', 'view': 'AtencionViewSet.iniciar_guardia'},
            )
        return Response(serializer.data, status=status_code)

    @action(detail=True, methods=['post'], url_path='ensure-consulta-hc')
    def ensure_consulta_hc(self, request, pk=None):
        """Obtiene o crea la Consulta HC vinculada a la atención (pedidos LIMS / estudios)."""
        atencion = self.get_object()
        from historias_clinicas.services import ensure_consulta_hc_desde_atencion

        ctx = atencion.contexto_atencion
        puede = (
            atencion.tipo_intervencion == Atencion.TipoIntervencion.CONSULTA
            or ctx
            in (
                Atencion.ContextoAtencion.INTERNACION,
                Atencion.ContextoAtencion.GUARDIA,
            )
        )
        if not puede:
            return Response(
                {'error': 'Esta atención no admite pedidos clínicos vinculados a HC.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if atencion.tipo_intervencion == Atencion.TipoIntervencion.CONSULTA:
            ConsultaAmbulatoria.objects.get_or_create(atencion=atencion)

        try:
            consulta = ensure_consulta_hc_desde_atencion(atencion)
        except Exception as exc:
            logger.exception(
                'ensure_consulta_hc falló para atencion=%s usuario=%s',
                atencion.pk,
                getattr(request.user, 'username', 'anon'),
            )
            return Response(
                {'error': f'No se pudo vincular la consulta HC: {exc}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({'consulta_hc_id': consulta.pk})

    @action(detail=True, methods=['post'], url_path='cerrar')
    @transaction.atomic
    def cerrar(self, request, pk=None):
        """Cierra una atención (estado_clinico=FINALIZADA, fecha_cierre=now).

        Solo aplica si la atención está ``ABIERTA``. Operación atómica para
        que el cambio de estado y la auditoría se persistan juntas.
        """
        atencion = self.get_object()

        if atencion.estado_clinico != Atencion.EstadoClinico.ABIERTA:
            return Response(
                {'error': 'Solo se puede cerrar una atención que esté en estado ABIERTA.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before = safe_model_snapshot(atencion)
        atencion.estado_clinico = Atencion.EstadoClinico.FINALIZADA
        atencion.fecha_cierre = timezone.now()
        atencion.save(update_fields=['estado_clinico', 'fecha_cierre', 'updated_at'])

        if atencion.turno_id:
            turno = atencion.turno
            before_turno = safe_model_snapshot(turno)
            if turno.estado != Turno.Estado.REALIZADO:
                turno.estado = Turno.Estado.REALIZADO
                turno.save(update_fields=['estado', 'updated_at'])
                _safe_audit(
                    log_update,
                    actor=request.user,
                    entity=turno,
                    before=before_turno,
                    module="turnos",
                    metadata={"action": "auto_realizado_por_cierre", "view": "AtencionViewSet.cerrar"},
                )

        _safe_audit(
            log_update,
            actor=request.user,
            entity=atencion,
            before=before,
            module="turnos",
            metadata={"action": "cerrar", "view": "AtencionViewSet.cerrar"},
        )

        serializer = self.get_serializer(atencion)
        return Response(serializer.data, status=status.HTTP_200_OK)
    
    @action(detail=True, methods=['post'], url_path='registrar-consulta')
    @transaction.atomic
    def registrar_consulta(self, request, pk=None):
        """Crea o actualiza una ``ConsultaAmbulatoria`` asociada a una ``Atencion``.

        Reglas de negocio:

        - Solo el médico asignado a la atención (o un admin/staff) puede registrar.
        - Si ya existe ``ConsultaAmbulatoria`` se actualiza (PATCH semántico).
        - Si no existe, se crea (INSERT).
        - No se puede registrar sobre atenciones cerradas (``fecha_cierre`` set).
        - El tipo de intervención debe ser ``CONSULTA``.
        - Si ``estado_clinico`` se marca como ``FINALIZADA``, ``anamnesis`` es obligatoria
          (validado en el serializer).

        Notas:

        - Las excepciones inesperadas NO se atrapan en bloque genérico para
          no enmascarar 404/403/405. ``@transaction.atomic`` garantiza rollback.
        - El filtro ``get_queryset`` ya restringe por rol; un médico que no es
          el asignado recibe 404 antes de llegar acá (decisión deliberada para
          no leakear la existencia de la atención).
        """
        atencion = self.get_object()
        user = request.user

        logger.info(
            "Iniciando registro de consulta ambulatoria para Atención ID: %s, Usuario: %s, Rol: %s",
            atencion.id, user.username, getattr(user, 'rol', 'N/A')
        )

        # Verificación defensiva: aunque get_queryset/AtencionPermission ya
        # filtran, reforzamos acá. En GUARDIA cualquier médico con acceso al
        # tablero puede operar (no solo el medico_principal).
        if not emr_staff_or_admin_global(user):
            try:
                user_medico = user.medico
            except ObjectDoesNotExist:
                user_medico = None
            if user_medico is None:
                return Response(
                    {'error': 'No tiene permisos para registrar consultas.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            es_propia = atencion.medico_principal_id == user_medico.id
            es_guardia_compartida = (
                atencion.contexto_atencion == Atencion.ContextoAtencion.GUARDIA
            )
            if not es_propia and not es_guardia_compartida:
                logger.warning(
                    "Intento de registro de consulta por médico no asignado. "
                    "Atención ID: %s, Médico asignado: %s, Usuario: %s, Médico usuario: %s",
                    atencion.id, atencion.medico_principal_id, user.username, user_medico.id,
                )
                return Response(
                    {'error': 'Solo el médico asignado a esta atención puede registrar la consulta.'},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if atencion.fecha_cierre:
            return Response(
                {'error': 'No se puede editar una consulta de una atención ya cerrada.'},
                status=status.HTTP_409_CONFLICT,
            )

        if atencion.tipo_intervencion != Atencion.TipoIntervencion.CONSULTA:
            return Response(
                {'error': 'Este tipo de atención no corresponde a consulta ambulatoria.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        before_atencion = safe_model_snapshot(atencion)
        before_turno = safe_model_snapshot(atencion.turno) if atencion.turno_id else None

        nuevo_estado = request.data.get('estado_clinico')
        if nuevo_estado:
            estados_validos = [choice[0] for choice in Atencion.EstadoClinico.choices]
            if nuevo_estado not in estados_validos:
                return Response(
                    {'error': f'Estado clínico inválido. Estados válidos: {estados_validos}'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            atencion.estado_clinico = nuevo_estado

        consulta_data = request.data.copy()
        consulta_data.pop('estado_clinico', None)

        consulta_existente = None
        try:
            consulta_existente = atencion.consulta_ambulatoria
        except ConsultaAmbulatoria.DoesNotExist:
            pass

        serializer = ConsultaAmbulatoriaSerializer(
            instance=consulta_existente,
            data=consulta_data,
            context={'request': request, 'atencion': atencion},
        )
        if not serializer.is_valid():
            logger.warning(
                "Validación falló en registrar_consulta. Atención ID: %s, errors: %s",
                atencion.id, serializer.errors,
            )
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        consulta = serializer.save(atencion=atencion)

        if atencion.turno_id and consulta_ambulatoria_tiene_contenido(consulta):
            turno = atencion.turno
            if turno and turno.estado != Turno.Estado.REALIZADO:
                turno.estado = Turno.Estado.REALIZADO
                turno.save(update_fields=['estado', 'updated_at'])
                logger.info(
                    "Turno %s pasó a REALIZADO tras guardar consulta con contenido (Atención %s)",
                    turno.id, atencion.id,
                )

        if nuevo_estado:
            atencion.save(update_fields=['estado_clinico', 'updated_at'])

        _safe_audit(
            log_update,
            actor=user,
            entity=atencion,
            before=before_atencion,
            module="turnos",
            metadata={"action": "registrar_consulta", "view": "AtencionViewSet.registrar_consulta"},
        )
        if atencion.turno_id:
            _safe_audit(
                log_update,
                actor=user,
                entity=atencion.turno,
                before=before_turno,
                module="turnos",
                metadata={
                    "action": "auto_realizado_por_consulta",
                    "view": "AtencionViewSet.registrar_consulta",
                },
            )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK if consulta_existente else status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='crear_registro_ambulatorio')
    @transaction.atomic
    def crear_registro_ambulatorio(self, request, pk=None):
        """Crea o actualiza una ``ConsultaAmbulatoria`` para una atención.

        Compatibilidad con el endpoint esperado por el frontend. Si ya existe
        un registro (p. ej. shell vacío de ``ensure-consulta-hc``), se actualiza
        en lugar de devolver 400. Operación atómica.
        """
        atencion = self.get_object()

        if atencion.tipo_intervencion != Atencion.TipoIntervencion.CONSULTA:
            return Response(
                {'error': 'Este tipo de atención no corresponde a consulta ambulatoria'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if atencion.fecha_cierre:
            return Response(
                {'error': 'No se puede crear consulta sobre una atención cerrada.'},
                status=status.HTTP_409_CONFLICT,
            )

        # ensure-consulta-hc / pedidos suelen crear un shell vacío antes del guardado
        # clínico: hacer upsert para no devolver 400 "Ya existe" con datos sin persistir.
        consulta_existente = None
        try:
            consulta_existente = atencion.consulta_ambulatoria
        except ConsultaAmbulatoria.DoesNotExist:
            pass

        serializer = ConsultaAmbulatoriaSerializer(
            instance=consulta_existente,
            data=request.data,
            partial=bool(consulta_existente),
            context={'request': request, 'atencion': atencion},
        )
        serializer.is_valid(raise_exception=True)
        consulta = serializer.save(atencion=atencion)

        if consulta_existente is None:
            _safe_audit(
                log_create,
                actor=request.user,
                entity=consulta,
                module="turnos",
                metadata={
                    "action": "crear_registro_ambulatorio",
                    "view": "AtencionViewSet.crear_registro_ambulatorio",
                },
            )
            logger.info(
                "ConsultaAmbulatoria creada para Atención ID: %s, Usuario: %s",
                atencion.id, request.user.username,
            )
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        _safe_audit(
            log_update,
            actor=request.user,
            entity=consulta,
            module="turnos",
            metadata={
                "action": "crear_registro_ambulatorio_upsert",
                "view": "AtencionViewSet.crear_registro_ambulatorio",
            },
        )
        logger.info(
            "ConsultaAmbulatoria actualizada (upsert) Atención ID: %s, Usuario: %s",
            atencion.id, request.user.username,
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


class EvolucionInternacionViewSet(viewsets.ModelViewSet):
    """CRUD de evoluciones clínicas durante internación."""

    queryset = EvolucionInternacion.objects.select_related(
        'atencion',
        'atencion__internacion',
        'atencion__medico_principal',
        'atencion__paciente',
    ).all()
    serializer_class = EvolucionInternacionSerializer
    permission_classes = [AtencionPermission]
    http_method_names = ['get', 'put', 'patch', 'head', 'options']

    def get_queryset(self):
        base = super().get_queryset()
        atencion_ids = filter_atencion_queryset_for_user(
            self.request.user,
            Atencion.objects.all(),
        ).values_list('pk', flat=True)
        return base.filter(atencion_id__in=atencion_ids)

    @action(detail=True, methods=['post'], url_path='registrar')
    @transaction.atomic
    def registrar(self, request, pk=None):
        """Actualiza evolución de internación (upsert semántico)."""
        evolucion = self.get_object()
        atencion = evolucion.atencion
        if atencion.fecha_cierre:
            return Response(
                {'error': 'No se puede editar una evolución de una atención ya cerrada.'},
                status=status.HTTP_409_CONFLICT,
            )
        serializer = self.get_serializer(evolucion, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)
