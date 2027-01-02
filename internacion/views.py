import logging
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, SAFE_METHODS
from rest_framework.exceptions import ValidationError
from rest_framework.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from core.administracion import cambiar_vigencia, es_admin_sistema
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters

from .models import Sector, Cama, Internacion, TipoDieta
from .serializers import SectorSerializer, CamaSerializer, InternacionSerializer, TipoDietaSerializer
from .services import InternacionClinicalService, InternacionClinicalError
from api.permissions import (
    IsInternacionAlta,
    IsInternacionClinica,
    IsInternacionHcMedico,
    IsInternacionStaff,
)
from usuarios.roles import ROLES_INTERNACION, ROLES_SECRETARIA_EMR, normalize_rol
from api.serializers import AtencionSerializer

logger = logging.getLogger(__name__)


class SectorViewSet(viewsets.ModelViewSet):
    """ViewSet para gestionar sectores (CRUD completo)"""
    queryset = Sector.objects.all()
    serializer_class = SectorSerializer
    permission_classes = [IsAuthenticated, IsInternacionStaff]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['nombre']
    ordering_fields = ['nombre']
    ordering = ['nombre']

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != 'list' or (es_admin_sistema(self.request.user) and
                self.request.query_params.get('incluir_retiradas') == 'true'):
            return qs
        return qs.filter(Q(activo=True) | Q(camas__internaciones__activo=True)).distinct()

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), IsInternacionStaff()]
        return [IsAuthenticated(), IsInternacionClinica()]
    
    def perform_create(self, serializer):
        """Log de creación de sector"""
        sector = serializer.save()
        logger.info(
            f"Sector '{sector.nombre}' creado por usuario {self.request.user.username} "
            f"(Rol: {self.request.user.rol})"
        )
    
    def perform_destroy(self, instance):
        if not es_admin_sistema(self.request.user):
            raise PermissionDenied('Solo el administrador puede retirar sectores.')
        cambiar_vigencia(instance, False, self.request.user)


class CamaViewSet(viewsets.ModelViewSet):
    """ViewSet para gestionar camas (CRUD completo)"""
    queryset = Cama.objects.select_related('sector').prefetch_related('internaciones').all()
    serializer_class = CamaSerializer
    permission_classes = [IsAuthenticated, IsInternacionStaff]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['nombre', 'sector__nombre']
    ordering_fields = ['nombre', 'sector__nombre']
    ordering = ['sector', 'nombre']

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), IsInternacionStaff()]
        return [IsAuthenticated(), IsInternacionClinica()]
    
    def perform_create(self, serializer):
        """Log de creación de cama"""
        cama = serializer.save()
        logger.info(
            f"Cama '{cama.nombre}' creada por usuario {self.request.user.username} "
            f"(Rol: {self.request.user.rol})"
        )
    
    def perform_destroy(self, instance):
        if not es_admin_sistema(self.request.user):
            raise PermissionDenied('Solo el administrador puede retirar camas.')
        cambiar_vigencia(instance, False, self.request.user)
    
    def get_queryset(self):
        """Permitir filtrar por nombre de sector o ID"""
        queryset = super().get_queryset()
        if self.action == 'list' and not (es_admin_sistema(self.request.user) and
                self.request.query_params.get('incluir_retiradas') == 'true'):
            queryset = queryset.filter(
                Q(activo=True, sector__activo=True) | Q(internaciones__activo=True)
            ).distinct()
        sector_param = self.request.query_params.get('sector', None)
        if sector_param:
            # Intentar filtrar por nombre primero
            try:
                # Si es un número, buscar por ID
                sector_id = int(sector_param)
                queryset = queryset.filter(sector_id=sector_id)
            except ValueError:
                # Si no es un número, buscar por nombre
                queryset = queryset.filter(sector__nombre=sector_param)
        return queryset
    
    def perform_update(self, serializer):
        cama = serializer.save()
        logger.info(
            f"Cama '{cama.nombre}' actualizada por usuario {self.request.user.username} "
            f"(Rol: {self.request.user.rol})"
        )

    def update(self, request, *args, **kwargs):
        """Actualizar datos de la cama con restricciones según su estado."""
        partial = kwargs.pop('partial', False)
        instance = self.get_object()

        if instance.estado == 'OCUPADA':
            campos_permitidos = {'nombre', 'aislada'}
            if es_admin_sistema(request.user):
                campos_permitidos |= {'activo', 'sector_id'}
            campos_solicitados = set(request.data.keys())
            campos_no_permitidos = campos_solicitados - campos_permitidos
            if campos_no_permitidos:
                return Response(
                    {
                        'error': (
                            'La cama tiene una internación activa. Para liberarla, realice el alta o traslado. '
                            'El administrador también puede corregir el sector o retirarla de uso.'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)

        return Response(serializer.data)


class TipoDietaViewSet(viewsets.ModelViewSet):
    """Catálogo de tipos terapéuticos de dieta."""
    queryset = TipoDieta.objects.all()
    serializer_class = TipoDietaSerializer
    permission_classes = [IsAuthenticated, IsInternacionStaff]
    pagination_class = None
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['nombre', 'descripcion']
    ordering_fields = ['nombre']
    ordering = ['nombre']

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), IsInternacionStaff()]
        return [IsAuthenticated(), IsInternacionClinica()]

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, 'action', None) == 'list':
            todos = str(self.request.query_params.get('todos', '')).lower() in ('1', 'true', 'yes')
            if not todos:
                queryset = queryset.filter(activo=True)
        return queryset


class InternacionViewSet(viewsets.ModelViewSet):
    """ViewSet para gestionar internaciones"""
    queryset = Internacion.objects.select_related(
        'paciente',
        'paciente__obra_social',
        'cama',
        'medico',
        'cama__sector',
        'diagnostico_cie',
        'tipo_dieta',
    ).prefetch_related('medicaciones_habituales').filter(activo=True)
    serializer_class = InternacionSerializer
    permission_classes = [IsAuthenticated, IsInternacionStaff]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['activo', 'cama__sector', 'medico', 'paciente']
    search_fields = ['paciente__nombre', 'paciente__apellido', 'diagnostico_ingreso']
    ordering_fields = ['fecha_ingreso', 'fecha_alta']
    ordering = ['-fecha_ingreso']
    
    def get_permissions(self):
        action = getattr(self, 'action', None)
        # Excepción acotada: secretaría solo puede corregir la dieta por PATCH
        # (requiere escritura de sede; CEHTA es solo lectura).
        if (action == 'partial_update'
                and str(getattr(self.request.user, 'rol', '')).strip().lower() in ROLES_SECRETARIA_EMR
                and set(self.request.data).issubset({'tipo_dieta_id', 'dieta_texto'})
                and set(self.request.data)):
            from usuarios.sedes import usuario_tiene_capacidad
            if usuario_tiene_capacidad(self.request.user, 'internacion_escritura'):
                return [IsAuthenticated(), IsInternacionStaff()]
        if action == 'alta':
            return [IsAuthenticated(), IsInternacionAlta()]
        if action == 'iniciar_evolucion':
            return [IsAuthenticated(), IsInternacionHcMedico()]
        if action == 'iniciar_nota':
            return [IsAuthenticated(), IsInternacionClinica()]
        if action in ('evoluciones', 'contexto_revista'):
            if self.request.method in SAFE_METHODS:
                return [IsAuthenticated(), IsInternacionStaff()]
            return [IsAuthenticated(), IsInternacionClinica()]
        if action in ('list', 'retrieve') or self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), IsInternacionStaff()]
        return [IsAuthenticated(), IsInternacionClinica()]

    def update(self, request, *args, **kwargs):
        if str(getattr(request.user, 'rol', '')).strip().lower() in ROLES_SECRETARIA_EMR:
            keys = set(request.data)
            if request.method != 'PATCH' or not keys or not keys.issubset({'tipo_dieta_id', 'dieta_texto'}):
                raise PermissionDenied('Secretaría solo puede editar el tipo de dieta.')
            internacion = self.get_object()
            if not internacion.activo or internacion.fecha_alta:
                raise ValidationError('No se puede modificar la dieta de una internación finalizada.')
        return super().update(request, *args, **kwargs)

    def get_queryset(self):
        """Filtrar por usuario según rol y por defecto solo activas"""
        user = self.request.user
        paciente_param = self.request.query_params.get('paciente')
        incluir_historico = self.request.query_params.get('historico', '').lower() in ('1', 'true', 'yes')
        related = (
            'paciente',
            'paciente__obra_social',
            'cama',
            'medico',
            'cama__sector',
            'diagnostico_cie',
            'tipo_dieta',
        )

        if paciente_param or incluir_historico:
            queryset = Internacion.objects.select_related(*related).prefetch_related(
                'medicaciones_habituales'
            ).all()
            if paciente_param:
                queryset = queryset.filter(paciente_id=paciente_param)
            if not incluir_historico and not paciente_param:
                queryset = queryset.filter(activo=True)
        else:
            queryset = super().get_queryset()
        
        # Misma audiencia que IsInternacionStaff / ROLES_INTERNACION
        # (incluye laboratorio, bioquímico y secretaria_lab). Antes el else
        # devolvía none y la revista de sala quedaba vacía para LIMS.
        if user.is_superuser:
            return queryset
        role = normalize_rol(user)
        if role in ROLES_INTERNACION:
            if role != 'admin' and not (paciente_param or incluir_historico):
                queryset = queryset.filter(activo=True)
            return queryset
        return queryset.none()
    
    def perform_create(self, serializer):
        """
        Crear internación con logging de quién realizó el ingreso
        """
        internacion = serializer.save()
        paciente = internacion.paciente
        cama = internacion.cama
        
        logger.info(
            f"Paciente '{paciente.apellido}, {paciente.nombre}' (ID: {paciente.id}) ingresado a "
            f"cama '{cama.nombre}' (Sector: {cama.sector.nombre}) por usuario "
            f"{self.request.user.username} (Rol: {self.request.user.rol})"
        )
    
    def get_object(self):
        """
        Override para permitir actualizar internaciones incluso si no están en el queryset filtrado
        (pero solo si el usuario tiene permisos).
        """
        from rest_framework.exceptions import NotFound

        pk = self.kwargs.get('pk')
        user = self.request.user
        role = normalize_rol(user) if getattr(user, 'is_authenticated', False) else ''

        if user.is_superuser or role == 'admin':
            try:
                return Internacion.objects.get(pk=pk)
            except Internacion.DoesNotExist as exc:
                raise NotFound('No Internacion matches the given query.') from exc

        # Lectura de activas: misma audiencia que ROLES_INTERNACION (LIMS incluido).
        if role in ROLES_INTERNACION:
            try:
                internacion = Internacion.objects.get(pk=pk)
            except Internacion.DoesNotExist as exc:
                raise NotFound('No Internacion matches the given query.') from exc
            if internacion.activo:
                return internacion
            raise PermissionDenied('No puede acceder a internaciones inactivas.')

        try:
            return super().get_object()
        except Exception as exc:
            raise NotFound('No Internacion matches the given query.') from exc
    
    @action(detail=False, methods=['post'], url_path='ingresar')
    def ingresar(self, request):
        """
        Acción personalizada para ingresar un paciente.
        POST /api/internaciones/ingresar/
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        # Validar que la cama esté disponible
        cama_id = serializer.validated_data.get('cama').id
        cama = Cama.objects.get(id=cama_id)
        
        if cama.estado != 'DISPONIBLE':
            return Response(
                {'error': f'La cama {cama.nombre} no está disponible. Estado actual: {cama.estado}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Crear la internación (el save() del modelo actualizará el estado de la cama)
        internacion = serializer.save()
        
        return Response(
            InternacionSerializer(internacion).data,
            status=status.HTTP_201_CREATED
        )
    
    @action(detail=True, methods=['post'], url_path='alta')
    def alta(self, request, pk=None):
        """
        Acción personalizada para dar de alta a un paciente.
        POST /api/internaciones/{id}/alta/
        Body opcional: fecha_alta, diagnostico_egreso (obligatorio si no hay ingreso/CIE).
        """
        internacion = self.get_object()

        # Obtener fecha de alta del request o usar ahora
        from django.utils import timezone
        fecha_alta = request.data.get('fecha_alta')
        if not fecha_alta:
            fecha_alta = timezone.now()

        with transaction.atomic():
            # Bloqueo + relectura: dos altas simultáneas no se aplican dos veces.
            internacion = Internacion.objects.select_for_update().get(pk=internacion.pk)
            if not internacion.activo:
                return Response(
                    {'error': 'Esta internación ya fue dada de alta'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            dx_egreso = " ".join(
                str(request.data.get("diagnostico_egreso") or "").split()
            ).strip()
            if not dx_egreso:
                dx_egreso = (internacion.diagnostico_ingreso or "").strip()
            if not dx_egreso and internacion.diagnostico_cie_id:
                cie = internacion.diagnostico_cie
                if cie is not None:
                    codigo = (cie.codigo or "").strip()
                    desc = (cie.descripcion or "").strip()
                    dx_egreso = f"{codigo} - {desc}".strip(" -")
            if not dx_egreso:
                return Response(
                    {
                        "error": "Indique el diagnóstico de egreso (texto) para dar el alta.",
                        "diagnostico_egreso": "Requerido.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            internacion.diagnostico_egreso = dx_egreso
            internacion.fecha_alta = fecha_alta
            internacion.save()

        # Continuar ambulatorio post-alta con el dx de egreso como principal.
        # La FK a CIE-10 es copia literal de la internación, no una elección nueva: se
        # conserva aunque la ficha haya quedado inactiva y no se cambia por otra edición.
        try:
            from pacientes.problemas import establecer_principal_desde_texto

            establecer_principal_desde_texto(
                internacion.paciente,
                texto=dx_egreso,
                diagnostico_cie=internacion.diagnostico_cie,
                actor=request.user,
                notas="Desde alta de internación",
            )
        except Exception:
            # No bloquear el alta si falla el sync de problemas; queda el egreso en internación.
            import logging

            logging.getLogger(__name__).exception(
                "No se pudo actualizar problema principal al alta internacion=%s",
                internacion.pk,
            )
        
        serializer = self.get_serializer(internacion)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'], url_path='mover-cama')
    def mover_cama(self, request, pk=None):
        """
        Acción personalizada para mover un paciente a otra cama.
        POST /api/internaciones/{id}/mover-cama/
        Body: {"cama_id": <id_cama_destino>}
        """
        internacion = self.get_object()
        
        if not internacion.activo:
            return Response(
                {'error': 'No se puede mover una internación inactiva'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        cama_destino_id = request.data.get('cama_id')
        if not cama_destino_id:
            return Response(
                {'error': 'Debe proporcionar el ID de la cama destino'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            cama_destino_id = Cama._meta.pk.to_python(cama_destino_id)
        except DjangoValidationError:
            return Response(
                {'error': 'La cama destino no existe'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Si el ocupante de la cama destino cambia entre la lectura y el bloqueo, se reintenta.
        for _ in range(3):
            with transaction.atomic():
                respuesta = self._mover_cama_bloqueado(internacion.pk, cama_destino_id)
            if respuesta is not None:
                return respuesta
        return Response(
            {'error': 'La cama destino cambió mientras se procesaba el traslado. Reintente.'},
            status=status.HTTP_409_CONFLICT
        )

    def _mover_cama_bloqueado(self, internacion_id, cama_destino_id):
        """
        Traslado/intercambio bajo bloqueo. Orden común con alta, admisión y edición:
        primero internaciones (por pk), después camas (por pk). Devuelve ``None`` si
        el ocupante de la cama destino cambió antes de bloquearlo.
        """
        ocupante_id = (
            Internacion.objects.filter(cama_id=cama_destino_id, activo=True)
            .values_list('pk', flat=True).first()
        )
        bloqueadas = {
            i.pk: i
            for i in Internacion.objects.select_for_update()
            .filter(pk__in={internacion_id, ocupante_id} - {None})
            .order_by('pk')
        }
        internacion = bloqueadas[internacion_id]
        if not internacion.activo:
            return Response(
                {'error': 'No se puede mover una internación inactiva'},
                status=status.HTTP_400_BAD_REQUEST
            )
        camas = {
            cama.pk: cama
            for cama in Cama.objects.select_for_update()
            .filter(pk__in=[internacion.cama_id, cama_destino_id])
            .order_by('pk')
        }
        cama_destino = camas.get(cama_destino_id)
        if cama_destino is None:
            return Response(
                {'error': 'La cama destino no existe'},
                status=status.HTTP_404_NOT_FOUND
            )
        internacion.cama = camas[internacion.cama_id]
        # Con la cama destino bloqueada nadie puede ingresar en ella; si el ocupante
        # ya no es el bloqueado (alta o traslado concurrente), se reintenta.
        ocupante_actual = (
            Internacion.objects.filter(cama=cama_destino, activo=True)
            .values_list('pk', flat=True).first()
        )
        if ocupante_actual != ocupante_id:
            return None

        # Si la cama destino está ocupada, intercambiar pacientes
        if not cama_destino.activo or not cama_destino.sector.activo:
            return Response({'error': 'La cama destino está retirada de uso.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if cama_destino.estado == 'OCUPADA':
            if not internacion.cama.activo or not internacion.cama.sector.activo:
                return Response(
                    {'error': 'La cama de origen está retirada. Traslade a una cama disponible; no puede intercambiar pacientes.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            # Internación de la cama destino, ya bloqueada
            internacion_destino = bloqueadas.get(ocupante_id)

            if not internacion_destino:
                return Response(
                    {'error': 'La cama destino está marcada como ocupada pero no tiene internación activa'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            # Intercambiar camas
            cama_origen = internacion.cama
            
            # IMPORTANTE: Usar update para evitar que save() modifique estados incorrectamente
            # Primero actualizar las camas sin trigger de save()
            with transaction.atomic():
                # Actualizar internaciones directamente en la BD. Nunca hay dos activas en la
                # misma cama, ni siquiera dentro de la transacción: los índices únicos parciales
                # de scripts/internacion/apply_unicidad_internacion.sql no son diferibles.
                Internacion.objects.filter(pk=internacion_destino.pk).update(activo=False)
                Internacion.objects.filter(pk=internacion.pk).update(cama=cama_destino)
                Internacion.objects.filter(pk=internacion_destino.pk).update(cama=cama_origen, activo=True)
                
                # Actualizar estados de camas manualmente
                cama_origen.estado = 'OCUPADA'
                cama_origen.save()
                cama_destino.estado = 'OCUPADA'
                cama_destino.save()
                
                # Refrescar objetos desde la BD
                internacion.refresh_from_db()
                internacion_destino.refresh_from_db()
            
            serializer = self.get_serializer(internacion)
            serializer_destino = self.get_serializer(internacion_destino)
            
            return Response({
                'internacion_origen': serializer.data,
                'internacion_destino': serializer_destino.data,
                'mensaje': 'Pacientes intercambiados exitosamente'
            })
        
        # Si la cama destino está disponible, solo mover
        elif cama_destino.estado == 'DISPONIBLE':
            # Mover paciente a cama destino
            internacion.cama = cama_destino
            internacion.save()
            
            serializer = self.get_serializer(internacion)
            return Response({
                'internacion': serializer.data,
                'mensaje': 'Paciente movido exitosamente'
            })
        else:
            return Response(
                {'error': f'La cama destino no está disponible. Estado: {cama_destino.estado}'},
                status=status.HTTP_400_BAD_REQUEST
            )

    def _resolve_medico_from_request(self, request, internacion):
        medico_id = request.data.get('medico_id')
        if medico_id:
            from medicos.models import Medico
            try:
                return Medico.objects.get(pk=medico_id)
            except Medico.DoesNotExist:
                raise ValidationError({'medico_id': 'Médico no encontrado.'})
        try:
            return request.user.medico
        except Exception:
            return internacion.medico

    @action(detail=True, methods=['get'], url_path='evoluciones')
    def evoluciones(self, request, pk=None):
        """Lista atenciones clínicas del episodio de internación."""
        internacion = self.get_object()
        from turnos.models import Atencion
        atenciones = (
            Atencion.objects.filter(internacion=internacion)
            .select_related('medico_principal', 'paciente')
            .prefetch_related('evolucion_internacion')
            .order_by('-fecha_admision')
        )
        serializer = AtencionSerializer(atenciones, many=True, context={'request': request})
        return Response({
            'internacion_id': internacion.pk,
            'evolucion_diaria_hoy': InternacionClinicalService.tiene_evolucion_diaria_hoy(internacion.pk),
            'atenciones': serializer.data,
        })

    @action(detail=True, methods=['get'], url_path='contexto-revista')
    def contexto_revista(self, request, pk=None):
        """Insumos para revista de sala: evoluciones SOAP, laboratorio y estudios."""
        internacion = self.get_object()
        internacion = Internacion.objects.select_related(
            'paciente',
            'medico',
            'cama',
            'cama__sector',
            'diagnostico_cie',
            'tipo_dieta',
            'atencion_origen',
        ).get(pk=internacion.pk)
        return Response(InternacionClinicalService.construir_contexto_revista(internacion, user=request.user))

    @action(detail=True, methods=['post'], url_path='iniciar-evolucion')
    def iniciar_evolucion(self, request, pk=None):
        """Inicia o reabre la evolución diaria de internación de hoy."""
        internacion = self.get_object()
        try:
            medico = self._resolve_medico_from_request(request, internacion)
            outcome = InternacionClinicalService.iniciar_evolucion_internacion(
                internacion,
                medico=medico,
                tipo_evolucion='EVOLUCION_DIARIA',
                observaciones_generales=request.data.get('observaciones_generales', ''),
            )
        except InternacionClinicalError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        serializer = AtencionSerializer(outcome.atencion, context={'request': request})
        http_status = (
            status.HTTP_201_CREATED if outcome.created_new else status.HTTP_200_OK
        )
        return Response(serializer.data, status=http_status)

    @action(detail=True, methods=['post'], url_path='iniciar-nota')
    def iniciar_nota(self, request, pk=None):
        """Inicia interconsulta o nota adicional durante internación."""
        internacion = self.get_object()
        tipo = request.data.get('tipo_evolucion', 'INTERCONSULTA')
        valid_types = {'INTERCONSULTA', 'NOTA_ENFERMERIA'}
        if tipo not in valid_types:
            return Response(
                {'error': f'tipo_evolucion inválido. Valores: {sorted(valid_types)}'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            medico = self._resolve_medico_from_request(request, internacion)
            outcome = InternacionClinicalService.iniciar_evolucion_internacion(
                internacion,
                medico=medico,
                tipo_evolucion=tipo,
                observaciones_generales=request.data.get('observaciones_generales', ''),
            )
        except InternacionClinicalError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        serializer = AtencionSerializer(outcome.atencion, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)
