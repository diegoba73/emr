"""ViewSets para la app ``pacientes``.

Reglas de negocio aplicadas:

- ``Paciente`` es la fuente de verdad de los datos personales del paciente.
- La ficha es información sensible: el listado y la búsqueda están filtrados
  por rol y nunca relajan permisos vía query params.
- DELETE físico deshabilitado (MethodNotAllowed). Los duplicados se resuelven
  con ``fusion/*`` (admin y secretaría de laboratorio): mueve todos los
  registros a la ficha conservada y borra la copia. Prevención al alta vía
  ``candidatos-duplicado``.
- Las altas y modificaciones quedan auditadas vía ``auditoria.audit_service``
  cuando el módulo está disponible (best-effort, no bloquea la operación si
  falla la auditoría; cubierto por tests en ``pacientes/tests/test_audit.py``).
"""
import logging

from django.db import transaction
from django.db.models import Case, IntegerField, Prefetch, Q, When
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .afiliaciones import sync_paciente_desde_principal
from .duplicados import clasificar_candidatos, tiene_bloqueo_dni
from .fusion import FusionPacienteError, ejecutar_fusion, grupos_sospechosos, planificar_fusion
from .models import ObraSocial, Paciente, PacienteAfiliacion, ProblemaClinico
from .problemas import (
    actualizar_problema,
    crear_problema,
    establecer_principal_desde_texto,
    problema_principal_activo,
)
from .serializers import (
    ObraSocialSerializer,
    PacienteAfiliacionSerializer,
    PacienteLightSerializer,
    PacienteSerializer,
    ProblemaClinicoSerializer,
)

logger = logging.getLogger(__name__)


try:  # Auditoría opcional: el viewset no debe romperse si el módulo falta.
    from auditoria.audit_service import log_create, log_delete, log_update
    from auditoria.snapshot import safe_model_snapshot
except Exception:  # pragma: no cover - defensa por si la app no está cargada
    log_create = None
    log_delete = None
    log_update = None

    def safe_model_snapshot(_instance):  # type: ignore[misc]
        return None


_AUDIT_AVAILABLE = log_create is not None and log_update is not None

from usuarios.roles import ROLES_FUSION_PACIENTES, ROLES_LECTURA_OPERATIVA, ROLES_SECRETARIA_EMR

_ROLES_LECTURA_GLOBAL = frozenset({"admin", "medico", "enfermeria", *ROLES_SECRETARIA_EMR})
_ROLES_ALTA_PACIENTE = frozenset({"admin", "medico", *ROLES_SECRETARIA_EMR})
# Operadores de laboratorio: corrigen datos al cargar la orden, no dan de alta.
_ROLES_EDICION_LIMITADA_PACIENTE = frozenset({"laboratorio", "bioquimico"})
_ROLES_EDICION_PACIENTE = _ROLES_ALTA_PACIENTE | _ROLES_EDICION_LIMITADA_PACIENTE
# La edición limitada cubre datos personales y de contacto, no contenido clínico ni la cuenta portal.
_CAMPOS_VEDADOS_EDICION_LIMITADA = (
    "user",
    "antecedentes_personales",
    "antecedentes_familiares",
    "observaciones",
)
# Claves del autovínculo portal (pacientes.services): en fichas sin cuenta, solo editores plenos.
_IDENTIDAD_AUTOVINCULO = {
    "dni": lambda v: (v or "").strip().upper(),
    "email": lambda v: (v or "").strip().lower(),
}
# Diagnóstico unificado: solo médico/admin (juicio clínico).
_ROLES_PROBLEMAS_CLINICOS = frozenset({"admin", "medico"})
_ACCIONES_PROBLEMAS = frozenset(
    {
        "problemas_clinicos",
        "crear_problema_clinico",
        "actualizar_problema_clinico",
        "resolver_problema_clinico",
        "establecer_problema_principal",
    }
)


def _user_rol(user) -> str:
    return (getattr(user, "rol", "") or "").lower()


def _user_tiene_lectura_global(user) -> bool:
    if getattr(user, "is_superuser", False):
        return True
    rol = _user_rol(user)
    if rol in ROLES_LECTURA_OPERATIVA:
        return True
    if getattr(user, "is_staff", False):
        return True
    return rol in _ROLES_LECTURA_GLOBAL


_AFILIACIONES_ACTIVAS = Prefetch(
    "afiliaciones",
    queryset=PacienteAfiliacion.objects.filter(activo=True).order_by(
        "-es_principal", "obra_social", "id"
    ),
)


class ObraSocialViewSet(viewsets.ReadOnlyModelViewSet):
    """Catálogo de obras sociales (lectura pública para registro). ``?activo=0`` incluye inactivas."""

    serializer_class = ObraSocialSerializer
    permission_classes = [AllowAny]
    pagination_class = None

    def get_queryset(self):
        qs = ObraSocial.objects.all().order_by('nombre', 'codigo')
        activo = self.request.query_params.get('activo')
        if activo is None or str(activo).lower() in ('1', 'true', 'yes'):
            qs = qs.filter(activo=True)
        elif str(activo).lower() in ('0', 'false', 'no'):
            qs = qs.filter(activo=False)
        return qs


class PacienteViewSet(viewsets.ModelViewSet):
    """CRUD de pacientes con filtros estrictos por rol.

    - Admin / staff / secretaría / enfermería / laboratorio / profesionales de estudio: ven todos.
    - Médico: listado global para localizar pacientes y agendar turnos.
      No requiere ``?all=true`` ni vínculos clínicos previos.
    - Paciente: solo su propia ficha.
    - Cualquier otro rol: queryset vacío.
    """

    queryset = Paciente.objects.select_related(
        "user", "creado_por", "modificado_por"
    ).prefetch_related(_AFILIACIONES_ACTIVAS).all()
    serializer_class = PacienteSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["nombre", "apellido", "dni"]
    ordering_fields = ["apellido", "nombre", "dni", "fecha_registro"]
    ordering = ["apellido", "nombre"]

    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action in ("list", "buscar", "candidatos_duplicado"):
            return PacienteLightSerializer
        if self.action in (
            "afiliaciones",
            "crear_afiliacion",
            "actualizar_afiliacion",
            "eliminar_afiliacion",
        ):
            return PacienteAfiliacionSerializer
        if self.action in _ACCIONES_PROBLEMAS:
            return ProblemaClinicoSerializer
        return PacienteSerializer

    def _deny_si_no_puede_gestionar_afiliaciones(self) -> None:
        """Editores demográficos + lab/bio (OS en pedidos) pueden gestionar afiliaciones."""
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return
        rol = _user_rol(user)
        if rol in _ROLES_ALTA_PACIENTE:
            return
        if rol in {"laboratorio", "bioquimico", "secretaria_lab"}:
            return
        raise PermissionDenied("No tiene permiso para gestionar afiliaciones.")

    def _deny_si_no_puede_gestionar_problemas(self) -> None:
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return
        if _user_rol(user) in _ROLES_PROBLEMAS_CLINICOS:
            return
        raise PermissionDenied("No tiene permiso para gestionar diagnósticos clínicos.")

    def _problema_del_paciente(self, paciente_pk: int, problema_pk: int) -> ProblemaClinico:
        try:
            return ProblemaClinico.objects.select_related("diagnostico_cie").get(
                pk=problema_pk, paciente_id=paciente_pk
            )
        except ProblemaClinico.DoesNotExist as exc:
            from rest_framework.exceptions import NotFound

            raise NotFound("Problema clínico no encontrado.") from exc

    def _afiliacion_del_paciente(self, paciente_pk: int, afiliacion_pk: int) -> PacienteAfiliacion:
        try:
            return PacienteAfiliacion.objects.get(pk=afiliacion_pk, paciente_id=paciente_pk)
        except PacienteAfiliacion.DoesNotExist as exc:
            from rest_framework.exceptions import NotFound

            raise NotFound("Afiliación no encontrada.") from exc

    @action(detail=True, methods=["get"], url_path="afiliaciones")
    def afiliaciones(self, request, pk=None):
        paciente = self.get_object()
        qs = (
            paciente.afiliaciones.filter(activo=True)
            .select_related("obra_social")
            .order_by("-es_principal", "obra_social__nombre", "id")
        )
        return Response(PacienteAfiliacionSerializer(qs, many=True).data)

    @action(detail=True, methods=["post"], url_path="afiliaciones/crear")
    def crear_afiliacion(self, request, pk=None):
        # Lab/bio pueden gestionar OS (como el alta de paciente); no aplica solo-lectura LIMS.
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_afiliaciones()
        paciente = self.get_object()
        ser = PacienteAfiliacionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        es_principal = bool(ser.validated_data.get("es_principal", False))
        has_principal = paciente.afiliaciones.filter(activo=True, es_principal=True).exists()
        if not has_principal:
            es_principal = True
        if es_principal:
            PacienteAfiliacion.objects.filter(
                paciente_id=paciente.pk, es_principal=True, activo=True
            ).update(es_principal=False)
        afil = PacienteAfiliacion(
            paciente=paciente,
            obra_social=ser.validated_data["obra_social"],
            numero_afiliado=ser.validated_data.get("numero_afiliado") or "",
            plan=ser.validated_data.get("plan") or "",
            es_principal=es_principal,
            activo=True,
        )
        afil.save()
        if afil.es_principal:
            sync_paciente_desde_principal(paciente)
        return Response(PacienteAfiliacionSerializer(afil).data, status=status.HTTP_201_CREATED)

    @action(
        detail=True,
        methods=["patch"],
        url_path=r"afiliaciones/(?P<afiliacion_id>[0-9]+)",
    )
    def actualizar_afiliacion(self, request, pk=None, afiliacion_id=None):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_afiliaciones()
        paciente = self.get_object()
        afil = self._afiliacion_del_paciente(paciente.pk, int(afiliacion_id))
        ser = PacienteAfiliacionSerializer(afil, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        for field in ("obra_social", "numero_afiliado", "plan", "es_principal", "activo"):
            if field in ser.validated_data:
                setattr(afil, field, ser.validated_data[field])
        if not afil.activo:
            afil.es_principal = False
        if afil.es_principal and afil.activo:
            PacienteAfiliacion.objects.filter(
                paciente_id=paciente.pk, es_principal=True, activo=True
            ).exclude(pk=afil.pk).update(es_principal=False)
        afil.save()
        # Si desactivamos/desmarcamos la única principal, promover otra o limpiar.
        if not paciente.afiliaciones.filter(activo=True, es_principal=True).exists():
            otra = paciente.afiliaciones.filter(activo=True).order_by("id").first()
            if otra is not None:
                PacienteAfiliacion.objects.filter(
                    paciente_id=paciente.pk, es_principal=True, activo=True
                ).exclude(pk=otra.pk).update(es_principal=False)
                otra.es_principal = True
                otra.save(update_fields=["es_principal", "actualizado_en"])
        sync_paciente_desde_principal(paciente)
        return Response(PacienteAfiliacionSerializer(afil).data)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"afiliaciones/(?P<afiliacion_id>[0-9]+)/eliminar",
    )
    def eliminar_afiliacion(self, request, pk=None, afiliacion_id=None):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_afiliaciones()
        paciente = self.get_object()
        afil = self._afiliacion_del_paciente(paciente.pk, int(afiliacion_id))
        afil.activo = False
        afil.es_principal = False
        afil.save(update_fields=["activo", "es_principal", "actualizado_en"])
        otra = paciente.afiliaciones.filter(activo=True).order_by("id").first()
        if otra is not None:
            PacienteAfiliacion.objects.filter(
                paciente_id=paciente.pk, es_principal=True, activo=True
            ).exclude(pk=otra.pk).update(es_principal=False)
            otra.es_principal = True
            otra.save(update_fields=["es_principal", "actualizado_en"])
        sync_paciente_desde_principal(paciente)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path="problemas-clinicos")
    def problemas_clinicos(self, request, pk=None):
        paciente = self.get_object()
        qs = (
            paciente.problemas_clinicos.select_related("diagnostico_cie")
            .all()
            .order_by("-es_principal", "-actualizado_en", "id")
        )
        estado = (request.query_params.get("estado") or "").strip().upper()
        if estado in {ProblemaClinico.ESTADO_ACTIVO, ProblemaClinico.ESTADO_RESUELTO}:
            qs = qs.filter(estado=estado)
        return Response(ProblemaClinicoSerializer(qs, many=True).data)

    @action(detail=True, methods=["post"], url_path="problemas-clinicos/establecer-principal")
    def establecer_problema_principal(self, request, pk=None):
        """Crea o actualiza el principal activo con el texto dado (sin duplicar)."""
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_problemas()
        paciente = self.get_object()
        texto = " ".join(str(request.data.get("texto") or "").split()).strip()
        notas = " ".join(str(request.data.get("notas") or "").split()).strip()
        cie_id = request.data.get("diagnostico_cie_id", None)
        cie = None
        if cie_id not in (None, ""):
            from catalogos.cie10_seleccion import MENSAJE_CIE10_INACTIVO, cie10_seleccionable
            from catalogos.models import DiagnosticoCIE10

            try:
                cie = DiagnosticoCIE10.objects.get(pk=int(cie_id))
            except (DiagnosticoCIE10.DoesNotExist, TypeError, ValueError):
                return Response(
                    {"detail": "diagnostico_cie_id inválido."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            actual = problema_principal_activo(paciente.pk)
            if not cie10_seleccionable(cie, getattr(actual, "diagnostico_cie_id", None)):
                return Response(
                    {"detail": MENSAJE_CIE10_INACTIVO},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        try:
            problema = establecer_principal_desde_texto(
                paciente,
                texto=texto,
                diagnostico_cie=cie,
                actor=request.user,
                notas=notas,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if _AUDIT_AVAILABLE:
            try:
                log_create(
                    actor=request.user,
                    entity=problema,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.establecer_problema_principal"},
                )
            except Exception:
                logger.exception("audit establecer_problema_principal")
        return Response(ProblemaClinicoSerializer(problema).data)

    @action(detail=True, methods=["post"], url_path="problemas-clinicos/crear")
    def crear_problema_clinico(self, request, pk=None):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_problemas()
        paciente = self.get_object()
        ser = ProblemaClinicoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            problema = crear_problema(
                paciente,
                texto=ser.validated_data["texto"],
                diagnostico_cie=ser.validated_data.get("diagnostico_cie"),
                es_principal=bool(ser.validated_data.get("es_principal", False)),
                notas=ser.validated_data.get("notas") or "",
                actor=request.user,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if _AUDIT_AVAILABLE:
            try:
                log_create(
                    actor=request.user,
                    entity=problema,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.crear_problema_clinico"},
                )
            except Exception:
                logger.exception("audit crear_problema_clinico")
        return Response(
            ProblemaClinicoSerializer(problema).data, status=status.HTTP_201_CREATED
        )

    @action(
        detail=True,
        methods=["patch"],
        url_path=r"problemas-clinicos/(?P<problema_id>[0-9]+)",
    )
    def actualizar_problema_clinico(self, request, pk=None, problema_id=None):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_problemas()
        paciente = self.get_object()
        problema = self._problema_del_paciente(paciente.pk, int(problema_id))
        before = safe_model_snapshot(problema) if _AUDIT_AVAILABLE else None
        ser = ProblemaClinicoSerializer(problema, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            problema = actualizar_problema(
                problema,
                texto=vd.get("texto"),
                diagnostico_cie=vd["diagnostico_cie"] if "diagnostico_cie" in vd else ...,
                es_principal=vd.get("es_principal"),
                estado=vd.get("estado"),
                notas=vd.get("notas"),
                actor=request.user,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if _AUDIT_AVAILABLE and before is not None:
            try:
                log_update(
                    actor=request.user,
                    entity=problema,
                    before=before,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.actualizar_problema_clinico"},
                )
            except Exception:
                logger.exception("audit actualizar_problema_clinico")
        return Response(ProblemaClinicoSerializer(problema).data)

    @action(
        detail=True,
        methods=["post"],
        url_path=r"problemas-clinicos/(?P<problema_id>[0-9]+)/resolver",
    )
    def resolver_problema_clinico(self, request, pk=None, problema_id=None):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_gestionar_problemas()
        paciente = self.get_object()
        problema = self._problema_del_paciente(paciente.pk, int(problema_id))
        before = safe_model_snapshot(problema) if _AUDIT_AVAILABLE else None
        problema = actualizar_problema(
            problema,
            estado=ProblemaClinico.ESTADO_RESUELTO,
            actor=request.user,
        )
        if _AUDIT_AVAILABLE and before is not None:
            try:
                log_update(
                    actor=request.user,
                    entity=problema,
                    before=before,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.resolver_problema_clinico"},
                )
            except Exception:
                logger.exception("audit resolver_problema_clinico")
        return Response(ProblemaClinicoSerializer(problema).data)

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user
        action = getattr(self, "action", None)
        # Los roles con lectura global no requieren vínculos clínicos.
        # El acceso por perfil vinculado se conserva para cuentas legacy.
        _detalle_lectura = frozenset(
            {
                "retrieve",
                "timeline",
                "portal_resumen",
                "partial_update",
                "update",
                "afiliaciones",
                "crear_afiliacion",
                "actualizar_afiliacion",
                "eliminar_afiliacion",
            }
        ) | _ACCIONES_PROBLEMAS

        if _user_tiene_lectura_global(user):
            base_queryset = queryset
        elif getattr(user, "medico", None):
            if action in _detalle_lectura:
                base_queryset = queryset
            else:
                base_queryset = self._queryset_para_medico(queryset, user)
        elif getattr(user, "paciente", None):
            base_queryset = queryset.filter(id=user.paciente.id)
        else:
            return queryset.none()

        if action in ("convertir_control_ambiental", "update", "partial_update"):
            # Serializar la edición con la conversión para que un guardado concurrente
            # no reponga el tipo anterior. Los joins de usuario son opcionales.
            base_queryset = base_queryset.select_for_update(of=("self",))

        if action in ("list", "buscar"):
            base_queryset = base_queryset.defer(
                "antecedentes_personales",
                "antecedentes_familiares",
                "observaciones",
            )

        return base_queryset

    @staticmethod
    def _queryset_para_medico(queryset, user):
        """Pacientes vinculados al médico vía turnos, atenciones o consultas.

        Imports diferidos: ``turnos`` e ``historias_clinicas`` no son
        prerequisitos a nivel de módulo y pueden estar en distintos estados de
        rescate. Si fallan, se devuelve queryset vacío en lugar de propagar.
        """
        from archivos_medicos.access import paciente_ids_vinculados_a_medico

        try:
            pacientes_ids = paciente_ids_vinculados_a_medico(user.medico)
        except Exception:
            logger.exception(
                "PacienteViewSet: no se pudieron resolver vínculos para el médico %s",
                user.id,
            )
            pacientes_ids = set()

        if not pacientes_ids:
            return queryset.none()
        return queryset.filter(id__in=pacientes_ids)

    def _queryset_busqueda_operativa(self, queryset):
        """Búsqueda por DNI/nombre para guardia, turnos y agenda (sin listado global).

        Médico/secretaría/enfermería: búsqueda y listado global (mín. 2 chars
        en ``buscar``); el portal paciente conserva su alcance propio.
        """
        user = self.request.user
        if _user_tiene_lectura_global(user):
            return queryset
        if getattr(user, "medico", None) or _user_rol(user) == "enfermeria":
            return queryset
        return self.get_queryset()

    def _deny_si_no_puede_editar_paciente(self) -> None:
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return
        rol = _user_rol(user)
        if rol in _ROLES_EDICION_PACIENTE:
            return
        raise PermissionDenied("No tiene permiso para editar datos del paciente.")


    def _deny_si_no_puede_alta_paciente(self) -> None:
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return
        rol = _user_rol(user)
        if rol in _ROLES_ALTA_PACIENTE:
            return
        raise PermissionDenied("No tiene permiso para dar de alta pacientes.")

    def _deny_operativo_solo_lectura(self) -> None:
        rol = _user_rol(self.request.user)
        if rol in ROLES_LECTURA_OPERATIVA and rol not in _ROLES_EDICION_PACIENTE:
            raise PermissionDenied('Su rol solo tiene permiso de lectura sobre pacientes.')

    def _deny_campos_vedados_edicion_limitada(self, actual, cambios) -> None:
        user = self.request.user
        if (
            getattr(user, "is_superuser", False)
            or _user_rol(user) not in _ROLES_EDICION_LIMITADA_PACIENTE
        ):
            return
        for campo in _CAMPOS_VEDADOS_EDICION_LIMITADA:
            if campo in cambios and (cambios[campo] or None) != (getattr(actual, campo) or None):
                raise PermissionDenied(
                    "Su rol no puede modificar antecedentes, observaciones ni la cuenta del paciente."
                )
        # `ensure_paciente_linked_to_user` vincula fichas sin cuenta por DNI o correo: un
        # cambio acá podría entregar la ficha a la cuenta portal de otra persona. Los sitios
        # de control ambiental no se autovinculan.
        if actual.user_id is not None or actual.es_control_ambiental:
            return
        for campo, normalizar in _IDENTIDAD_AUTOVINCULO.items():
            if campo in cambios and normalizar(cambios[campo]) != normalizar(getattr(actual, campo)):
                raise PermissionDenied(
                    "Su rol no puede cambiar el DNI ni el correo de una persona sin cuenta "
                    "del portal. Pedilo a secretaría o administración."
                )
        # Equivalentes (mayúsculas, espacios): se conserva lo guardado, no se reescribe.
        for campo in _IDENTIDAD_AUTOVINCULO:
            cambios.pop(campo, None)

    def _deny_paciente_mutations(self) -> None:
        if _user_rol(self.request.user) == 'paciente':
            raise PermissionDenied(
                'Los pacientes no pueden modificar datos demográficos.'
            )

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        self._deny_operativo_solo_lectura()
        self._deny_paciente_mutations()
        self._deny_si_no_puede_editar_paciente()
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self._deny_operativo_solo_lectura()
        self._deny_paciente_mutations()
        self._deny_si_no_puede_editar_paciente()
        return super().partial_update(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_path="convertir-control-ambiental")
    @transaction.atomic
    def convertir_control_ambiental(self, request, pk=None):
        """Reclasifica un sitio cargado como persona sin editar la ficha ni sus órdenes."""
        from auditoria.audit_service import log_event

        if _user_rol(request.user) != "admin" or not request.user.is_active:
            raise PermissionDenied("Solo el administrador puede convertir una ficha en sitio ambiental.")
        if (
            not isinstance(request.data, dict)
            or set(request.data) != {"confirmar"}
            or request.data["confirmar"] is not True
        ):
            return Response(
                {"detail": "Confirmá la conversión sin enviar otros cambios."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        paciente = self.get_object()
        if paciente.es_control_ambiental:
            return Response({"detail": "La ficha ya es un sitio ambiental."}, status=status.HTTP_409_CONFLICT)
        if paciente.user_id is not None:
            return Response(
                {"detail": "No se puede convertir una ficha vinculada a una cuenta de usuario."},
                status=status.HTTP_409_CONFLICT,
            )

        # No pasar por la edición demográfica: se conservan cobertura, sexo, fecha e historial.
        paciente.es_control_ambiental = True
        paciente.modificado_por = request.user
        paciente.save(update_fields=["es_control_ambiental", "modificado_por", "ultima_actualizacion"])
        log_event(
            action="UPDATE",
            module="pacientes",
            actor=request.user,
            entity=paciente,
            before={"es_control_ambiental": False},
            after={"es_control_ambiental": True},
            metadata={"accion": "convertir_control_ambiental"},
        )
        return Response(self.get_serializer(paciente).data)

    def perform_create(self, serializer):
        self._deny_paciente_mutations()
        self._deny_si_no_puede_alta_paciente()
        instance = serializer.save(
            creado_por=self.request.user,
            modificado_por=self.request.user,
        )
        if _AUDIT_AVAILABLE:
            try:
                log_create(
                    actor=self.request.user,
                    entity=instance,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.perform_create"},
                )
            except Exception:
                logger.exception("Audit log_create failed for Paciente %s", instance.pk)

    def perform_update(self, serializer):
        self._deny_operativo_solo_lectura()
        self._deny_paciente_mutations()
        actual = self.get_object()
        self._deny_campos_vedados_edicion_limitada(actual, serializer.validated_data)
        prev_sexo = actual.sexo
        prev_fnac = actual.fecha_nacimiento
        before = safe_model_snapshot(actual) if _AUDIT_AVAILABLE else None
        instance = serializer.save(modificado_por=self.request.user)
        if _AUDIT_AVAILABLE:
            try:
                log_update(
                    actor=self.request.user,
                    entity=instance,
                    before=before,
                    module="pacientes",
                    metadata={"view": "PacienteViewSet.perform_update"},
                )
            except Exception:
                logger.exception("Audit log_update failed for Paciente %s", instance.pk)
        if instance.sexo != prev_sexo or instance.fecha_nacimiento != prev_fnac:
            try:
                from laboratorio.calculos_derivados import (
                    recalcular_derivados_ordenes_abiertas_paciente,
                )

                recalcular_derivados_ordenes_abiertas_paciente(
                    instance,
                    actor=self.request.user,
                    view="PacienteViewSet.perform_update",
                )
            except Exception:
                logger.exception(
                    "Recálculo FGe tras demografía falló para Paciente %s",
                    instance.pk,
                )



    def destroy(self, request, *args, **kwargs):
        """DELETE físico bloqueado para todos los roles.

        El borrado de pacientes implica pérdida de datos clínicos asociados y
        debe resolverse en un bloque dedicado de soft-delete con auditoría
        explícita y verificación de relaciones (turnos, consultas, etc.).
        """
        logger.warning(
            "Intento de DELETE físico de Paciente %s por usuario %s (bloqueado)",
            kwargs.get("pk"),
            getattr(request.user, "username", "anon"),
        )
        raise MethodNotAllowed(
            method="DELETE",
            detail=(
                "El borrado físico de pacientes está deshabilitado. "
                "Esta operación requiere soft-delete con auditoría."
            ),
        )

    @action(detail=False, methods=["get"], url_path="buscar")
    def buscar(self, request):
        """Búsqueda por DNI o nombre/apellido para guardia, turnos y agenda.

        Médico/enfermería: pueden localizar cualquier paciente (mín. 2 chars).
        El listado paginado completo sigue restringido por rol vía ``get_queryset()``.
        """
        q = request.query_params.get("q", "").strip()
        if not q:
            return Response(
                {"error": 'Parámetro "q" requerido'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        logger.info(
            "Búsqueda de paciente realizada por usuario %s: término=%r",
            getattr(request.user, "username", "anon"),
            q,
        )

        queryset = self._queryset_busqueda_operativa(super().get_queryset())

        try:
            int(q)
            es_numerico = True
        except ValueError:
            es_numerico = False

        if es_numerico:
            queryset = queryset.filter(dni__icontains=q)
        else:
            queryset = queryset.filter(
                Q(apellido__icontains=q) | Q(nombre__icontains=q)
            )

        queryset = queryset.annotate(
            orden_prioridad=Case(
                When(apellido__iexact=q, then=1),
                When(nombre__iexact=q, then=1),
                When(apellido__istartswith=q, then=2),
                When(nombre__istartswith=q, then=2),
                default=3,
                output_field=IntegerField(),
            )
        ).order_by("orden_prioridad", "apellido", "nombre")

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="candidatos-duplicado")
    def candidatos_duplicado(self, request):
        """Candidatos a ficha duplicada para prevención al alta (sin fusionar).

        Query params opcionales: ``dni``, ``nombre``, ``apellido``,
        ``fecha_nacimiento``, ``exclude_id``.

        - Match ``dni``: mismo DNI (bloqueo duro de alta).
        - Match ``identidad``: mismo nombre+apellido+fecha (aviso; no bloquea API).
        """
        dni = (request.query_params.get("dni") or "").strip()
        nombre = (request.query_params.get("nombre") or "").strip()
        apellido = (request.query_params.get("apellido") or "").strip()
        fecha_nacimiento = (request.query_params.get("fecha_nacimiento") or "").strip()
        exclude_raw = (request.query_params.get("exclude_id") or "").strip()
        exclude_id = int(exclude_raw) if exclude_raw.isdigit() else None

        if not dni and not (nombre and apellido and fecha_nacimiento):
            return Response(
                {
                    "error": (
                        'Indicá "dni" o la terna "nombre", "apellido" y '
                        '"fecha_nacimiento".'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self._queryset_busqueda_operativa(super().get_queryset())
        clasificados = clasificar_candidatos(
            queryset,
            dni=dni or None,
            nombre=nombre or None,
            apellido=apellido or None,
            fecha_nacimiento=fecha_nacimiento or None,
            exclude_id=exclude_id,
            limit=10,
        )
        light = PacienteLightSerializer(
            [item["paciente"] for item in clasificados], many=True
        ).data
        resultados = []
        for item, paciente_data in zip(clasificados, light):
            resultados.append({"match": item["match"], "paciente": paciente_data})

        return Response(
            {
                "bloquea_alta": tiene_bloqueo_dni(clasificados),
                "resultados": resultados,
            }
        )

    # ── Fusión de duplicados ────────────────────────────────────────────

    def _deny_si_no_puede_fusionar(self) -> None:
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return
        if _user_rol(user) in ROLES_FUSION_PACIENTES:
            return
        raise PermissionDenied("No tiene permiso para fusionar pacientes.")

    def _par_fusion(self, data) -> tuple[Paciente, Paciente]:
        from rest_framework.exceptions import NotFound, ValidationError

        try:
            conservar_id = int(data.get("conservar_id"))
            duplicado_id = int(data.get("duplicado_id"))
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                {"detail": "Indicá conservar_id y duplicado_id."}
            ) from exc
        qs = Paciente.objects.filter(pk__in=[conservar_id, duplicado_id])
        por_id = {p.pk: p for p in qs}
        if conservar_id not in por_id or duplicado_id not in por_id:
            raise NotFound("Paciente no encontrado.")
        return por_id[conservar_id], por_id[duplicado_id]

    @action(detail=False, methods=["get"], url_path="fusion/sospechosos")
    def fusion_sospechosos(self, request):
        """Grupos de fichas con el mismo apellido y nombre (posibles duplicados)."""
        self._deny_si_no_puede_fusionar()
        grupos = grupos_sospechosos(Paciente.objects.all(), limite=100)
        return Response(
            {
                "grupos": [
                    PacienteLightSerializer(grupo, many=True).data for grupo in grupos
                ]
            }
        )

    @action(detail=False, methods=["get"], url_path="fusion/previsualizar")
    def fusion_previsualizar(self, request):
        """Qué se movería de ``duplicado_id`` a ``conservar_id`` (no escribe)."""
        self._deny_si_no_puede_fusionar()
        conservar, duplicado = self._par_fusion(request.query_params)
        plan = planificar_fusion(conservar, duplicado)
        return Response(
            {
                "conservar": PacienteLightSerializer(conservar).data,
                "duplicado": PacienteLightSerializer(duplicado).data,
                "registros": [
                    {"clave": clave, **valores} for clave, valores in plan.conteos.items()
                ],
                "campos_completables": plan.campos_completables,
                "bloqueos": plan.bloqueos,
                "avisos": plan.avisos,
                "puede_fusionar": plan.puede_fusionar,
            }
        )

    @action(detail=False, methods=["post"], url_path="fusion/ejecutar")
    def fusion_ejecutar(self, request):
        """Fusiona y borra la ficha duplicada.

        Body: ``conservar_id``, ``duplicado_id``, ``confirmar_dni_duplicado``
        (doble check), ``completar_datos`` (default true),
        ``usar_dni_duplicado`` (default false).
        """
        self._deny_si_no_puede_fusionar()
        conservar, duplicado = self._par_fusion(request.data)
        confirmar = str(request.data.get("confirmar_dni_duplicado") or "").strip()
        if confirmar != str(duplicado.dni).strip():
            return Response(
                {"detail": "El DNI de confirmación no coincide con el de la ficha duplicada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        def _bool(nombre: str, default: bool) -> bool:
            valor = request.data.get(nombre, default)
            if isinstance(valor, str):
                return valor.strip().lower() in ("1", "true", "si", "sí", "yes")
            return bool(valor)

        try:
            resultado = ejecutar_fusion(
                conservar_id=conservar.pk,
                duplicado_id=duplicado.pk,
                actor=request.user,
                completar_datos=_bool("completar_datos", True),
                usar_dni_duplicado=_bool("usar_dni_duplicado", False),
            )
        except FusionPacienteError as exc:
            return Response(
                {"detail": "No se pudo fusionar.", "bloqueos": exc.bloqueos},
                status=status.HTTP_409_CONFLICT,
            )
        logger.info(
            "Fusión de pacientes: #%s en #%s por %s",
            duplicado.pk,
            conservar.pk,
            getattr(request.user, "username", "anon"),
        )
        conservado = Paciente.objects.get(pk=conservar.pk)
        return Response(
            {**resultado, "paciente": PacienteLightSerializer(conservado).data}
        )

    @action(detail=True, methods=["get"], url_path="timeline")
    def timeline(self, request, pk=None):
        """Línea de tiempo clínica unificada (Atencion como eje + dedupe HC)."""
        paciente = self.get_object()
        from pacientes.services_timeline import build_paciente_timeline

        events = build_paciente_timeline(paciente.id, user=request.user)
        return Response({"results": events, "count": len(events)})

    @action(detail=True, methods=["get"], url_path="portal-resumen")
    def portal_resumen(self, request, pk=None):
        """Resumen para portal del paciente (solo ficha propia si rol paciente)."""
        paciente = self.get_object()
        if _user_rol(request.user) == "paciente":
            linked = getattr(request.user, "paciente", None)
            if not linked or linked.id != paciente.id:
                raise PermissionDenied("Solo puede consultar su propio resumen.")

        from django.utils import timezone as tz
        from estudios.models import EstudioComplementario
        from laboratorio.models import SolicitudExamen
        from turnos.models import Turno

        now = tz.now()
        proximos_turnos = Turno.objects.filter(
            paciente=paciente,
            fecha_hora_inicio__gte=now,
            estado__in=[Turno.Estado.RESERVADO, Turno.Estado.CONFIRMADO],
        ).count()

        resultados_listos = SolicitudExamen.objects.filter(
            paciente=paciente,
            estado__in=["FINALIZADO", "INFORMADO_PARCIAL"],
        ).count()

        try:
            from archivos_medicos.models import ArchivoMedico

            documentos_archivos = ArchivoMedico.objects.filter(
                paciente=paciente,
            ).count()
        except Exception:
            documentos_archivos = 0

        estudios_entregados = EstudioComplementario.objects.filter(
            paciente=paciente,
            estado=EstudioComplementario.Estado.ENTREGADO,
        ).count()

        return Response(
            {
                "paciente_id": paciente.id,
                "proximos_turnos": proximos_turnos,
                "resultados_laboratorio_listos": resultados_listos,
                "documentos_archivos": documentos_archivos,
                "estudios_entregados": estudios_entregados,
                "documentos_total": documentos_archivos + estudios_entregados,
            }
        )
