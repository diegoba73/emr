from __future__ import annotations

import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from usuarios.roles import ROLES_ESTUDIO_COMPLEMENTARIO, ROLES_SECRETARIA_INSTITUCIONAL

from .access import (
    usuario_puede_asignar_turno_estudio,
    usuario_puede_crear_estudio,
    usuario_puede_descargar_archivo_estudio,
    usuario_puede_descargar_pdf_informe,
    usuario_puede_escribir_estudio,
    usuario_puede_entregar_estudio,
    usuario_puede_cerrar_cirugia,
    usuario_puede_marcar_realizado,
    usuario_puede_ver_estudio,
    usuario_puede_ver_estudio_clinico,
)
from .models import (
    ArchivoEstudioComplementario,
    EstudioComplementario,
    InformeEstudioComplementario,
    TipoEstudioComplementario,
)
from .permissions import EstudioComplementarioPermission
from .serializers import (
    AgregarArchivoSerializer,
    AnularEstudioSerializer,
    AgendarTurnoEstudioDesdeAgendaSerializer,
    AsignarTurnoEstudioSerializer,
    MarcarRealizadoEstudioSerializer,
    ReprogramarTurnoEstudioSerializer,
    ArchivoEstudioComplementarioSerializer,
    CorreccionClasificacionSnapshotSerializer,
    CrearInformeSerializer,
    EstudioComplementarioDetailSerializer,
    EstudioComplementarioListSerializer,
    InformeEstudioComplementarioSerializer,
    RectificarInformeSerializer,
    SubirArchivoEstudioSerializer,
    SugerirInformeEstudioSerializer,
    QuitarArchivoEstudioSerializer,
    TipoEstudioComplementarioSerializer,
)
from . import services
from auditoria.audit_service import log_event

logger = logging.getLogger(__name__)

_DELETE_BLOCKED_DETAIL = 'La eliminación física de estudios complementarios no está permitida.'


class TipoEstudioComplementarioViewSet(viewsets.ReadOnlyModelViewSet):
    """Catálogo de tipos de estudio complementario (búsqueda desde EMR)."""

    queryset = TipoEstudioComplementario.objects.filter(activo=True)
    serializer_class = TipoEstudioComplementarioSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['nombre', 'codigo', 'descripcion']
    ordering_fields = ['nombre', 'practica']
    ordering = ['nombre']


class EstudioComplementarioViewSet(viewsets.ModelViewSet):
    queryset = EstudioComplementario.objects.select_related(
        'paciente',
        'tipo_estudio',
        'procedimiento_catalogo',
        'atencion',
        'consulta_hc',
        'medico_solicitante',
        'anestesista_previsto',
        'realizado_por',
        'turno',
        'turno__recurso',
    ).all()
    permission_classes = [IsAuthenticated, EstudioComplementarioPermission]
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = [
        'paciente',
        'estado',
        'practica',
        'atencion',
        'consulta_hc',
        'tipo_actividad',
    ]
    search_fields = [
        'paciente__nombre',
        'paciente__apellido',
        'paciente__dni',
        'tipo_estudio__nombre',
        'procedimiento_catalogo__nombre',
    ]
    ordering_fields = ['created_at', 'fecha_solicitud', 'fecha_realizacion']
    ordering = ['-created_at']
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        rol = str(getattr(user, 'rol', '') or '').lower()

        paciente_id = self.request.query_params.get('paciente_id')
        if paciente_id:
            try:
                qs = qs.filter(paciente_id=int(paciente_id))
            except (ValueError, TypeError):
                pass

        if user.is_superuser or rol == 'admin':
            return qs

        if rol in ROLES_ESTUDIO_COMPLEMENTARIO:
            return qs

        if rol == 'medico' or rol in ROLES_SECRETARIA_INSTITUCIONAL:
            # Médico: misma cola institucional que secretaría (cargar/operar cualquier estudio).
            return qs

        if rol == 'enfermeria':
            return qs

        if rol == 'laboratorio':
            return qs.none()

        if rol == 'paciente':
            try:
                return qs.filter(
                    paciente_id=user.paciente.id,
                    estado=EstudioComplementario.Estado.ENTREGADO,
                )
            except Exception:
                return qs.none()

        return qs.none()

    def filter_queryset(self, queryset):
        """Aplica search/filters, rango de fechas y, en list, bandeja (A5)."""
        from estudios.bandejas import aplicar_bandeja, filtrar_por_rango_fechas

        qs = super().filter_queryset(queryset)
        qs = filtrar_por_rango_fechas(
            qs,
            self.request.query_params.get('fecha_desde'),
            self.request.query_params.get('fecha_hasta'),
        )
        if getattr(self, 'action', None) == 'list':
            qs = aplicar_bandeja(qs, self.request.query_params.get('bandeja'))
        return qs

    def get_serializer_class(self):
        if self.action == 'list':
            return EstudioComplementarioListSerializer
        return EstudioComplementarioDetailSerializer

    @action(detail=False, methods=['get'], url_path='bandejas-resumen')
    def bandejas_resumen(self, request):
        """Conteos por bandeja con los mismos permisos/search/práctica (sin filtro bandeja)."""
        from estudios.bandejas import conteos_bandejas

        qs = self.filter_queryset(self.get_queryset())
        return Response(conteos_bandejas(qs))

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        paciente = serializer.validated_data['paciente']
        if not usuario_puede_crear_estudio(request.user, paciente):
            raise PermissionDenied('No tiene permiso para crear estudios de este paciente.')
        estudio = services.crear_estudio(serializer.validated_data, user=request.user)
        out = EstudioComplementarioDetailSerializer(estudio, context={'request': request})
        return Response(out.data, status=status.HTTP_201_CREATED)

    def _reject_estado_patch(self, request):
        if 'estado' in request.data:
            return Response(
                {'estado': 'El estado no se modifica por PATCH; use las acciones dedicadas.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    def update(self, request, *args, **kwargs):
        blocked = self._reject_estado_patch(request)
        if blocked:
            return blocked
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        estudio = services.actualizar_estudio(
            instance,
            serializer.validated_data,
            user=request.user,
        )
        return Response(self.get_serializer(estudio).data)

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        return Response(
            {'detail': _DELETE_BLOCKED_DETAIL},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def _validation_error_response(self, exc):
        if hasattr(exc, 'message_dict'):
            return Response(exc.message_dict, status=status.HTTP_400_BAD_REQUEST)
        return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='agendar-turno')
    def agendar_turno(self, request):
        """Turnera: crea estudio (p. ej. externo) y/o asigna turno de sala."""
        if not usuario_puede_asignar_turno_estudio(request.user):
            raise PermissionDenied('No tiene permiso para agendar turnos de estudio.')
        ser = AgendarTurnoEstudioDesdeAgendaSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.assert_recurso_en_sedes_usuario(request.user, ser.validated_data['recurso'])
            estudio = services.agendar_turno_estudio_desde_agenda(
                user=request.user,
                **ser.validated_data,
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        estudio.refresh_from_db()
        return Response(
            EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='asignar-turno')
    def asignar_turno(self, request, pk=None):
        estudio = self.get_object()
        if not usuario_puede_asignar_turno_estudio(request.user):
            raise PermissionDenied('No tiene permiso para asignar turnos a estudios.')
        if not usuario_puede_ver_estudio_clinico(request.user, estudio):
            raise PermissionDenied()
        ser = AsignarTurnoEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            services.assert_recurso_en_sedes_usuario(request.user, ser.validated_data['recurso'])
            services.asignar_turno_estudio(estudio, user=request.user, **ser.validated_data)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        estudio.refresh_from_db()
        return Response(EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='reprogramar-turno')
    def reprogramar_turno(self, request, pk=None):
        """B: reprogramar reserva desde Estudios y procedimientos."""
        estudio = self.get_object()
        if not usuario_puede_asignar_turno_estudio(request.user):
            raise PermissionDenied('No tiene permiso para reprogramar turnos de estudio.')
        if not usuario_puede_ver_estudio_clinico(request.user, estudio):
            raise PermissionDenied()
        ser = ReprogramarTurnoEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            # Chequeo temprano del destino; el servicio revalida bajo cerrojo la sede del
            # turno REAL de la sesión (no el espejo) y la del recurso destino.
            services.assert_recurso_en_sedes_usuario(request.user, ser.validated_data['recurso'])
            services.reprogramar_turno_estudio(estudio, user=request.user, **ser.validated_data)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        estudio.refresh_from_db()
        return Response(EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='corregir-clasificacion-snapshot')
    def corregir_clasificacion_snapshot(self, request, pk=None):
        """A2b: admin corrige snapshot compatible; TX + auditoría atómicas."""
        estudio = self.get_object()
        ser = CorreccionClasificacionSnapshotSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            estudio = services.corregir_clasificacion_snapshot(
                estudio,
                clasificacion_quirurgica_snapshot=ser.validated_data[
                    'clasificacion_quirurgica_snapshot'
                ],
                motivo=ser.validated_data['motivo'],
                user=request.user,
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        out = EstudioComplementarioDetailSerializer(estudio, context={'request': request})
        return Response(out.data)

    @action(detail=True, methods=['post'], url_path='marcar-realizado')
    def marcar_realizado(self, request, pk=None):
        estudio = self.get_object()
        if not usuario_puede_marcar_realizado(request.user):
            raise PermissionDenied()
        ser = MarcarRealizadoEstudioSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        try:
            services.marcar_realizado(
                estudio,
                user=request.user,
                **ser.validated_data,
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        except PermissionDenied:
            raise
        estudio.refresh_from_db()
        return Response(
            EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='anular')
    def anular(self, request, pk=None):
        estudio = self.get_object()
        ser = AnularEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            estudio = services.anular_estudio(
                estudio,
                user=request.user,
                motivo=ser.validated_data['motivo_anulacion'],
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        # Usar instancia retornada por el service (select_for_update rebind);
        # sin esto la respuesta quedaba con estado/turno stale.
        return Response(
            EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='entregar')
    def entregar(self, request, pk=None):
        estudio = self.get_object()
        if not usuario_puede_entregar_estudio(request.user, estudio):
            raise PermissionDenied('No tiene permiso para entregar este estudio.')
        try:
            services.entregar_estudio(estudio, user=request.user)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        estudio.refresh_from_db()
        return Response(
            EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='cerrar')
    def cerrar(self, request, pk=None):
        """D: cierre administrativo de CIRUGIA (gate protocolo validado en TX)."""
        estudio = self.get_object()
        if not usuario_puede_cerrar_cirugia(request.user, estudio):
            raise PermissionDenied('No tiene permiso para cerrar esta cirugía.')
        try:
            services.cerrar_cirugia(estudio, user=request.user)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        except PermissionDenied:
            raise
        estudio.refresh_from_db()
        return Response(
            EstudioComplementarioDetailSerializer(estudio, context={'request': request}).data
        )

    @action(detail=True, methods=['post'], url_path='sugerir-informe')
    def sugerir_informe(self, request, pk=None):
        """
        Borrador de informe (plantilla y/o MedGemma). No persiste:
        el médico debe crear el borrador explícitamente.
        """
        from .sugerir_informe import sugerir_informe_estudio

        estudio = self.get_object()
        if estudio.estado not in (
            EstudioComplementario.Estado.REALIZADO,
            EstudioComplementario.Estado.INFORMADO,
        ):
            return Response(
                {
                    'detail': (
                        'Solo se puede sugerir informe cuando el estudio está '
                        'REALIZADO o INFORMADO.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        ser = SugerirInformeEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = sugerir_informe_estudio(
            estudio,
            notas_medico=ser.validated_data.get('notas_medico') or '',
            prefer_medgemma=ser.validated_data.get('prefer_medgemma', True),
        )
        log_event(
            action='IA_SUGGESTION_CREATED',
            actor=request.user,
            entity=estudio,
            module='estudios',
            metadata={
                'view': 'EstudioComplementarioViewSet.sugerir_informe',
                'accion': 'estudio_informe_sugerir',
                'fuente': data.get('fuente'),
                'marcado_sugerencia': True,
                'modelo': data.get('modelo'),
                'texto_len': len(data.get('texto') or ''),
                'estudio_id': estudio.pk,
            },
        )
        return Response(data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='agregar-archivo')
    def agregar_archivo(self, request, pk=None):
        estudio = self.get_object()
        ser = AgregarArchivoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            vinculo = services.asociar_archivo(
                estudio,
                user=request.user,
                **ser.validated_data,
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(
            ArchivoEstudioComplementarioSerializer(vinculo, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='subir-archivo')
    def subir_archivo(self, request, pk=None):
        estudio = self.get_object()
        ser = SubirArchivoEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            vinculo = services.subir_archivo_estudio(
                estudio,
                user=request.user,
                **ser.validated_data,
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(
            ArchivoEstudioComplementarioSerializer(vinculo, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path='quitar-archivo')
    def quitar_archivo(self, request, pk=None):
        estudio = self.get_object()
        ser = QuitarArchivoEstudioSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            result = services.quitar_archivo_estudio(
                estudio,
                user=request.user,
                archivo_estudio_id=ser.validated_data['archivo_estudio_id'],
            )
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='archivos')
    def archivos(self, request, pk=None):
        estudio = self.get_object()
        qs = estudio.archivos_estudio.select_related('archivo_medico').all()
        data = ArchivoEstudioComplementarioSerializer(
            qs, many=True, context={'request': request}
        ).data
        return Response(data)

    @action(
        detail=True,
        methods=['get'],
        url_path=r'archivos/(?P<archivo_id>[^/.]+)/download',
    )
    def download_archivo(self, request, pk=None, archivo_id=None):
        estudio = EstudioComplementario.objects.filter(pk=pk).select_related('paciente').first()
        if not estudio:
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
        rol = str(getattr(request.user, 'rol', '') or '').lower()
        if rol == 'paciente':
            try:
                if estudio.paciente_id != request.user.paciente.id:
                    return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
            except Exception:
                return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
        elif not usuario_puede_ver_estudio_clinico(request.user, estudio):
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)

        if not usuario_puede_descargar_archivo_estudio(request.user, estudio):
            return Response(
                {'detail': 'No tiene permiso para descargar este archivo.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            vinculo = estudio.archivos_estudio.select_related('archivo_medico').get(pk=archivo_id)
        except ArchivoEstudioComplementario.DoesNotExist:
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            return services.servir_descarga_archivo_estudio(vinculo, user=request.user)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)

    @action(detail=True, methods=['get', 'post'], url_path='informes')
    def informes(self, request, pk=None):
        estudio = self.get_object()
        if request.method == 'GET':
            qs = estudio.informes.all()
            return Response(
                InformeEstudioComplementarioSerializer(
                    qs, many=True, context={'request': request}
                ).data
            )
        if not usuario_puede_escribir_estudio(request.user):
            raise PermissionDenied()
        ser = CrearInformeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            informe = services.crear_informe(estudio, user=request.user, **ser.validated_data)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(
            InformeEstudioComplementarioSerializer(
                informe, context={'request': request}
            ).data,
            status=status.HTTP_201_CREATED,
        )

    def _get_informe(self, estudio, informe_id):
        try:
            return estudio.informes.get(pk=informe_id)
        except InformeEstudioComplementario.DoesNotExist:
            raise ValidationError({'detail': 'Informe no encontrado.'})

    @action(
        detail=True,
        methods=['post'],
        url_path=r'informes/(?P<informe_id>[^/.]+)/emitir',
    )
    def emitir_informe(self, request, pk=None, informe_id=None):
        estudio = self.get_object()
        informe = self._get_informe(estudio, informe_id)
        medico = getattr(request.user, 'medico', None)
        try:
            services.emitir_informe(informe, user=request.user, medico=medico)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(InformeEstudioComplementarioSerializer(informe).data)

    @action(
        detail=True,
        methods=['post'],
        url_path=r'informes/(?P<informe_id>[^/.]+)/validar',
    )
    def validar_informe(self, request, pk=None, informe_id=None):
        estudio = self.get_object()
        informe = self._get_informe(estudio, informe_id)
        try:
            services.validar_informe(informe, user=request.user)
        except PermissionDenied:
            raise
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(InformeEstudioComplementarioSerializer(informe).data)

    @action(
        detail=True,
        methods=['post'],
        url_path=r'informes/(?P<informe_id>[^/.]+)/rectificar',
    )
    def rectificar_informe(self, request, pk=None, informe_id=None):
        estudio = self.get_object()
        informe = self._get_informe(estudio, informe_id)
        ser = RectificarInformeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            nuevo = services.rectificar_informe(informe, user=request.user, **ser.validated_data)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response(
            InformeEstudioComplementarioSerializer(
                nuevo, context={'request': request}
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'], url_path=r'informes/(?P<informe_id>[^/.]+)/enviar')
    def enviar_informe(self, request, pk=None, informe_id=None):
        estudio = self.get_object()
        informe = get_object_or_404(estudio.informes.all(), pk=informe_id)
        try:
            services.enviar_pdf_informe_estudio(informe, user=request.user)
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
        return Response({'detail': 'Informe enviado al correo registrado del paciente.'})

    @action(
        detail=True,
        methods=['get'],
        url_path=r'informes/(?P<informe_id>[^/.]+)/download-pdf',
    )
    def download_pdf_informe(self, request, pk=None, informe_id=None):
        estudio = EstudioComplementario.objects.filter(pk=pk).select_related('paciente').first()
        if not estudio:
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
        rol = str(getattr(request.user, 'rol', '') or '').lower()
        if rol == 'paciente':
            try:
                if estudio.paciente_id != request.user.paciente.id:
                    return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
            except Exception:
                return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)
        elif not usuario_puede_ver_estudio_clinico(request.user, estudio) and rol != 'paciente':
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)

        try:
            informe = estudio.informes.get(pk=informe_id)
        except InformeEstudioComplementario.DoesNotExist:
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)

        if informe.estudio_id != estudio.pk:
            return Response({'detail': 'No encontrado.'}, status=status.HTTP_404_NOT_FOUND)

        if not usuario_puede_descargar_pdf_informe(request.user, estudio, informe):
            return Response(
                {'detail': 'No tiene permiso para descargar este informe.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            return services.servir_descarga_informe_pdf(informe, user=request.user)
        except PermissionDenied:
            raise
        except DjangoValidationError as exc:
            return self._validation_error_response(exc)
