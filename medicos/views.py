"""
ViewSets para la app medicos.
"""
from datetime import date

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.permissions import get_normalized_role
from api.serializers import MedicoLightSerializer, MedicoSerializer
from usuarios.roles import ROLES_LIMS_OPERADOR, ROLES_SECRETARIA_EMR

from .models import Especialidad, Medico
from .serializers import EspecialidadSerializer

_ROLES_ESCRITURA_MEDICO = frozenset(
    {
        "admin",
        *ROLES_SECRETARIA_EMR,
        *ROLES_LIMS_OPERADOR,
    }
)


def _puede_gestionar_medico(user) -> bool:
    """Alta/edición de ficha y bytes de firma: admin/secretaría/lab/bio (+ staff EMR)."""
    if getattr(user, "is_superuser", False):
        return True
    role = get_normalized_role(user)
    if role in _ROLES_ESCRITURA_MEDICO:
        return True
    # Staff administrativo (no operadores LIMS que a veces tienen is_staff).
    if getattr(user, "is_staff", False) and role not in ROLES_LIMS_OPERADOR:
        return True
    return False


class CanWriteMedico(IsAuthenticated):
    """Lectura autenticada; alta/edición para admin/secretaría/lab/bio (y staff EMR)."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return _puede_gestionar_medico(request.user)


class CanDownloadFirmaMedico(IsAuthenticated):
    """
    Descarga de bytes de firma: solo operadores que gestionan médicos.

    No hereda el GET abierto de CanWriteMedico (catálogo para turnos/pedidos).
    Pacientes y roles sin gestión de ficha → 403 aunque vean el listado.
    """

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return _puede_gestionar_medico(request.user)


class MedicoViewSet(viewsets.ModelViewSet):
    """
    ViewSet para gestionar médicos.

    Permisos:
    - Lectura (list, retrieve): autenticados
    - Create/update: admin, secretaría, laboratorio, bioquímico (+ staff EMR)
    - Destroy: solo admin / superuser / staff EMR (no lab/bio)
    - Descarga de firma: mismos roles de escritura (no paciente ni GET genérico)
    """

    queryset = Medico.objects.select_related("especialidad", "user").all()
    serializer_class = MedicoSerializer
    permission_classes = [CanWriteMedico]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["especialidad"]
    search_fields = ["nombre", "apellido", "matricula"]
    ordering_fields = ["apellido", "nombre", "matricula", "fecha_registro"]
    ordering = ["apellido", "nombre"]

    @action(
        detail=True,
        methods=["post", "delete"],
        url_path="firma",
        parser_classes=[MultiPartParser, FormParser],
    )
    def firma(self, request, pk=None):
        """Subir o quitar la firma (ImageField → MEDIA_ROOT, mismo storage que ArchivoMedico)."""
        medico = self.get_object()
        if request.method == "DELETE":
            if medico.firma:
                medico.firma.delete(save=False)
                medico.firma = None
                medico.save(update_fields=["firma", "ultima_actualizacion"])
            serializer = self.get_serializer(medico)
            return Response(serializer.data)

        archivo = request.FILES.get("firma") or request.FILES.get("file")
        if not archivo:
            raise ValidationError({"firma": "Debe enviar un archivo de imagen en el campo «firma»."})
        # Persistencia vía serializer + ImageField (default FileSystemStorage / MEDIA_ROOT).
        serializer = self.get_serializer(medico, data={"firma": archivo}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["get"],
        url_path="firma/download",
        permission_classes=[CanDownloadFirmaMedico],
    )
    def firma_download(self, request, pk=None):
        """Descarga autenticada de la firma (sin exponer /media/), patrón C6.2."""
        from api.views import _clinical_file_download_response

        medico = self.get_object()
        return _clinical_file_download_response(
            medico.firma,
            default_filename="firma",
        )

    @action(detail=True, methods=["get"])
    def slots(self, request, pk=None):
        from .agenda import slots_disponibles

        medico = self.get_object()
        try:
            fecha = date.fromisoformat(request.query_params.get("fecha", ""))
        except ValueError:
            raise ValidationError("Indique una fecha válida (AAAA-MM-DD).") from None
        tipo = request.query_params.get("tipo", "CONSULTA")
        if tipo not in ("CONSULTA", "ESTUDIO"):
            raise ValidationError("Tipo de atención inválido.")
        recurso_ids = None
        tipo_estudio_raw = request.query_params.get("tipo_estudio")
        if tipo_estudio_raw:
            try:
                tipo_estudio_id = int(tipo_estudio_raw)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"tipo_estudio": "Id de tipo de estudio inválido."}) from exc
            from estudios.pedido_paciente import salas_ids_para_tipo

            recurso_ids = salas_ids_para_tipo(tipo_estudio_id)
            # Sin salas en catálogo: cero opciones (no ampliar a todas).
            if not recurso_ids:
                return Response(
                    {
                        "fecha": fecha.isoformat(),
                        "medico_id": medico.pk,
                        "tipo_estudio": tipo_estudio_id,
                        "slots": [],
                        "detail": (
                            "El tipo de estudio no tiene salas asociadas en el catálogo."
                        ),
                    }
                )
        return Response(
            {
                "fecha": fecha.isoformat(),
                "medico_id": medico.pk,
                "slots": list(slots_disponibles(medico, fecha, tipo, recurso_ids=recurso_ids)),
            }
        )

    @action(detail=True, methods=["get"], url_path="dias-disponibles")
    def dias_disponibles(self, request, pk=None):
        from .agenda import dias_disponibles as listar_dias_disponibles

        medico = self.get_object()
        try:
            desde = date.fromisoformat(request.query_params.get("desde", ""))
            hasta = date.fromisoformat(request.query_params.get("hasta", ""))
        except ValueError as exc:
            raise ValidationError("Indique desde y hasta válidos (AAAA-MM-DD).") from exc
        tipo = request.query_params.get("tipo", "CONSULTA")
        if tipo not in ("CONSULTA", "ESTUDIO"):
            raise ValidationError("Tipo de atención inválido.")
        return Response(
            {
                "medico_id": medico.pk,
                "desde": desde.isoformat(),
                "hasta": hasta.isoformat(),
                "tipo": tipo,
                "dias": listar_dias_disponibles(medico, desde, hasta, tipo),
            }
        )

    def get_serializer_class(self):
        if self.action == "list":
            return MedicoLightSerializer
        return MedicoSerializer

    def destroy(self, request, *args, **kwargs):
        user = request.user
        if getattr(user, "is_superuser", False):
            return super().destroy(request, *args, **kwargs)
        role = get_normalized_role(user)
        if role == "admin" or (
            getattr(user, "is_staff", False) and role not in ROLES_LIMS_OPERADOR
        ):
            return super().destroy(request, *args, **kwargs)
        raise PermissionDenied("No tiene permiso para eliminar médicos.")

    def get_queryset(self):
        """
        Filtrado por rol según reglas de negocio.
        - Admin / secretaría / enfermería / operadores LIMS: todos los médicos
        - Médico: solo su propio perfil (evita listar colegas en selects genéricos)
        - Paciente u otros autenticados: todos (p. ej. elegir en turnos / orden LIMS)
        """
        queryset = super().get_queryset()
        user = self.request.user
        user_rol = (getattr(user, "rol", None) or "").lower()

        roles_ven_todos = {
            "admin",
            *ROLES_SECRETARIA_EMR,
            "enfermeria",
            "laboratorio",
            "bioquimico",
        }

        medico = getattr(user, "medico", None)
        paciente = getattr(user, "paciente", None)

        if (
            user.is_superuser
            or user_rol in roles_ven_todos
            or (user.is_staff and user_rol not in {"laboratorio", "bioquimico", "medico"})
        ):
            base_queryset = queryset
        elif medico is not None:
            base_queryset = queryset.filter(id=medico.id)
        elif paciente is not None:
            base_queryset = queryset
        else:
            base_queryset = queryset

        if self.action == "list":
            base_queryset = base_queryset.defer("areas_interes_ia")

        from usuarios.sedes import filtrar_medicos_por_sedes, sedes_efectivas

        sedes = sedes_efectivas(user)
        if sedes is not None:
            base_queryset = filtrar_medicos_por_sedes(base_queryset, sedes)

        return base_queryset


class EspecialidadViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet de solo lectura para especialidades."""

    queryset = Especialidad.objects.all()
    serializer_class = EspecialidadSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["nombre", "descripcion"]
    ordering = ["nombre"]
