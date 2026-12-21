"""Listado administrativo de internaciones y alta de gestión (obra social)."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import filters, mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from api.permissions import IsInternacionAltaGestion, IsInternacionStaff
from auditoria.audit_service import log_event
from core.administracion import es_admin_sistema

from . import gestion
from .models import Internacion


# Mismo orden que el panel de camas: UCO, UCE y después cualquier otro sector.
ORDEN_SECTOR = Case(
    When(cama__sector__nombre='UCO', then=Value(0)),
    When(cama__sector__nombre='UCE', then=Value(1)),
    default=Value(2),
    output_field=IntegerField(),
)


class GestionAltaSerializer(serializers.ModelSerializer):
    """Datos administrativos; sin diagnóstico ni contenido clínico."""

    paciente_nombre = serializers.SerializerMethodField()
    paciente_dni = serializers.CharField(source='paciente.dni', read_only=True)
    obra_social = serializers.SerializerMethodField()
    numero_afiliado = serializers.CharField(source='paciente.numero_afiliado', read_only=True)
    cama_nombre = serializers.CharField(source='cama.nombre', read_only=True)
    sector_nombre = serializers.CharField(source='cama.sector.nombre', read_only=True)
    estado_gestion = serializers.SerializerMethodField()
    estado_gestion_display = serializers.SerializerMethodField()
    dias_tramite = serializers.SerializerMethodField()
    registrada_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = Internacion
        fields = [
            'id',
            'numero_internacion',
            'paciente',
            'paciente_nombre',
            'paciente_dni',
            'obra_social',
            'numero_afiliado',
            'cama_nombre',
            'sector_nombre',
            'fecha_ingreso',
            'fecha_alta',
            'fecha_alta_gestion',
            'alta_gestion_observacion',
            'alta_gestion_registrada_en',
            'registrada_por_nombre',
            'estado_gestion',
            'estado_gestion_display',
            'dias_tramite',
        ]
        read_only_fields = fields

    def get_paciente_nombre(self, obj):
        return f'{obj.paciente.apellido}, {obj.paciente.nombre}'

    def get_obra_social(self, obj):
        obra = obj.paciente.obra_social
        return obra.nombre if obra else None

    def get_estado_gestion(self, obj):
        return gestion.estado_gestion(obj)

    def get_estado_gestion_display(self, obj):
        return gestion.ESTADO_LABELS[gestion.estado_gestion(obj)]

    def get_dias_tramite(self, obj):
        return gestion.dias_tramite(obj)

    def get_registrada_por_nombre(self, obj):
        user = obj.alta_gestion_registrada_por
        return (user.get_full_name() or user.username) if user else None


class AltaGestionInputSerializer(serializers.Serializer):
    fecha_alta_gestion = serializers.DateField()
    observacion = serializers.CharField(
        max_length=255, required=False, allow_blank=True
    )


class GestionAltaViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    GET    /api/internacion/gestion-altas/?estado=&search=
    POST   /api/internacion/gestion-altas/{id}/alta-gestion/   registrar (secretarías, admin)
    PATCH  .../alta-gestion/                                   corregir (solo admin)
    DELETE .../alta-gestion/                                   anular (solo admin)
    """

    serializer_class = GestionAltaSerializer
    queryset = Internacion.objects.select_related(
        'paciente', 'paciente__obra_social', 'cama', 'cama__sector', 'alta_gestion_registrada_por',
    )
    filter_backends = [filters.SearchFilter]
    search_fields = [
        'paciente__apellido', 'paciente__nombre', 'paciente__dni',
        'numero_internacion', 'paciente__obra_social__nombre',
    ]

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), IsInternacionStaff()]
        return [IsAuthenticated(), IsInternacionAltaGestion()]

    def list(self, request, *args, **kwargs):
        estado = (request.query_params.get('estado') or '').strip().upper()
        if estado and estado not in gestion.FILTROS:
            raise ValidationError({'estado': f'Valores válidos: {", ".join(gestion.FILTROS)}.'})

        base = self.filter_queryset(self.get_queryset())
        resumen = base.order_by().aggregate(**{
            clave: Count('pk', filter=filtro) for clave, filtro in gestion.FILTROS.items()
        })
        if estado:
            queryset = base.filter(gestion.FILTROS[estado])
        else:
            # Los anteriores al circuito solo se ven pidiéndolos explícitamente.
            queryset = base.exclude(
                Q(activo=False) & Q(fecha_alta_gestion__isnull=True) & Q(seguimiento_gestion=False)
            )
        # Agrupado por sector (también entre páginas). Dentro de cada uno, en trámite
        # van primero los que más tiempo llevan esperando.
        orden = ('fecha_alta', 'pk') if estado == gestion.EN_TRAMITE else ('-fecha_ingreso', '-pk')
        pagina = self.paginate_queryset(queryset.order_by(ORDEN_SECTOR, 'cama__sector__nombre', *orden))
        response = self.get_paginated_response(self.get_serializer(pagina, many=True).data)
        response.data['resumen'] = resumen
        return response

    @action(detail=True, methods=['post'], url_path='alta-gestion')
    def alta_gestion(self, request, pk=None):
        return self._guardar(request, pk, accion='registrar')

    @alta_gestion.mapping.patch
    def corregir_alta_gestion(self, request, pk=None):
        self._exigir_admin(request)
        return self._guardar(request, pk, accion='corregir')

    @alta_gestion.mapping.delete
    def anular_alta_gestion(self, request, pk=None):
        self._exigir_admin(request)
        return self._guardar(request, pk, accion='anular')

    @staticmethod
    def _exigir_admin(request):
        if not es_admin_sistema(request.user):
            raise PermissionDenied('Solo el administrador puede corregir un alta de gestión.')

    def _guardar(self, request, pk, *, accion):
        datos = {}
        if accion != 'anular':
            entrada = AltaGestionInputSerializer(data=request.data)
            entrada.is_valid(raise_exception=True)
            datos = entrada.validated_data

        with transaction.atomic():
            # Bloqueo + relectura: dos registros simultáneos no se pisan.
            internacion = get_object_or_404(
                Internacion.objects.select_for_update(), pk=self._pk(pk)
            )
            registrada = internacion.fecha_alta_gestion is not None
            if accion == 'registrar' and registrada:
                raise ValidationError({'error': 'Esta internación ya tiene alta de gestión.'})
            if accion != 'registrar' and not registrada:
                raise ValidationError({'error': 'Esta internación no tiene alta de gestión.'})

            before = self._estado_auditable(internacion)
            if accion == 'anular':
                internacion.fecha_alta_gestion = None
                internacion.alta_gestion_observacion = ''
                internacion.alta_gestion_registrada_por = None
                internacion.alta_gestion_registrada_en = None
            else:
                self._validar_fecha(internacion, datos['fecha_alta_gestion'])
                internacion.fecha_alta_gestion = datos['fecha_alta_gestion']
                if 'observacion' in datos:
                    internacion.alta_gestion_observacion = datos['observacion']
                internacion.alta_gestion_registrada_por = request.user
                internacion.alta_gestion_registrada_en = timezone.now()
            internacion.save(update_fields=[
                'fecha_alta_gestion',
                'alta_gestion_observacion',
                'alta_gestion_registrada_por',
                'alta_gestion_registrada_en',
            ])
            log_event(
                action='UPDATE',
                actor=request.user,
                entity=internacion,
                before=before,
                after=self._estado_auditable(internacion),
                module='internacion',
                metadata={'accion': f'{accion}_alta_gestion'},
            )
        return Response(self.get_serializer(self.get_queryset().get(pk=internacion.pk)).data)

    @staticmethod
    def _estado_auditable(internacion):
        """Solo el dato administrativo: el snapshot completo arrastraría texto clínico."""
        fecha = internacion.fecha_alta_gestion
        return {
            'estado_gestion': gestion.estado_gestion(internacion),
            'fecha_alta_gestion': fecha.isoformat() if fecha else None,
            'tiene_observacion': bool(internacion.alta_gestion_observacion),
        }

    @staticmethod
    def _pk(pk):
        try:
            return int(pk)
        except (TypeError, ValueError):
            raise ValidationError({'error': 'Internación inválida.'})

    @staticmethod
    def _validar_fecha(internacion, fecha):
        if internacion.activo:
            raise ValidationError({
                'error': 'El paciente sigue internado. Primero debe registrarse el alta que libera la cama.'
            })
        if fecha > timezone.localdate():
            raise ValidationError({'fecha_alta_gestion': 'La fecha no puede ser futura.'})
        if internacion.fecha_alta and fecha < timezone.localdate(internacion.fecha_alta):
            raise ValidationError({
                'fecha_alta_gestion': 'La fecha no puede ser anterior al día en que el paciente dejó la cama.'
            })
