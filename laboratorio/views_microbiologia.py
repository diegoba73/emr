"""
ViewSets de microbiología base — LIMS Fase B3.1.

Endpoints expuestos bajo ``/api/lab/microbiologia/...`` y alias
``/api/laboratorio/microbiologia/...`` (mismas clases ViewSet).
"""
from __future__ import annotations

import logging

from django.db.models import Q
from django.utils import timezone
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from laboratorio.entrega_publica_http import cabeceras_entrega_publica
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from api.permissions import (
    LimsMicrobiologiaCatalogPermission,
    LimsMicrobiologiaInformePermission,
    LimsMicrobiologiaPermission,
    get_normalized_role,
    usuario_puede_operar_informe_micro,
)
from usuarios.roles import (
    ROLES_LIMS_OPERATIVA_LIMITADA,
    ROLES_LIMS_WRITE,
    ROLES_SECRETARIA_ENTREGA_INFORME,
)
from auditoria.audit_service import log_create, log_update
from auditoria.snapshot import safe_model_snapshot
from laboratorio.microbiologia_estado import (
    MicrobiologiaAccionError,
    assert_estudio_micro_operable,
    actualizar_informe_borrador,
    actualizar_resultado_antibiotico,
    aplicar_anular_informe,
    aplicar_cancelar_antibiograma,
    aplicar_cancelar_estudio,
    aplicar_completar_antibiograma,
    aplicar_descartar_aislado,
    aplicar_emitir_informe,
    aplicar_iniciar_estudio,
    aplicar_desvalidar_estudio_micro,
    aplicar_marcar_estudio_informado,
    aplicar_validar_informe_final,
    crear_aislado,
    crear_antibiograma,
    crear_estudio,
    crear_estudio_desde_pedido,
    crear_estudios_batch,
    actualizar_identificacion,
    crear_identificacion,
    crear_informe_borrador,
    crear_lectura,
    crear_resultado_antibiotico,
    crear_siembra,
    eliminar_aislado,
    eliminar_antibiograma,
    eliminar_identificacion,
    eliminar_informe,
    eliminar_lectura,
    eliminar_resultado_antibiotico,
    eliminar_siembra,
    imprimir_etiquetas_estudios,
)
from laboratorio.models_microbiologia import (
    AisladoMicrobiologico,
    Antibiograma,
    Antibiotico,
    EstudioMicrobiologia,
    FraseRapidaAsociacionAnalisis,
    FraseRapidaMicrobiologia,
    IdentificacionMicroorganismo,
    InformeMicrobiologia,
    LecturaCultivo,
    MedioCultivo,
    Microorganismo,
    ResultadoAntibiotico,
    SiembraMicrobiologia,
    TipoCultivoMicrobiologia,
    TipoMuestraMicrobiologia,
)
from laboratorio.serializers_microbiologia import (
    AisladoDescartarSerializer,
    AisladoMicrobiologicoCreateSerializer,
    AisladoMicrobiologicoPartialUpdateSerializer,
    AisladoMicrobiologicoSerializer,
    AntibiogramaCancelarSerializer,
    AntibiogramaCompletarSerializer,
    AntibiogramaCreateSerializer,
    AntibiogramaPartialUpdateSerializer,
    AntibiogramaSerializer,
    AntibioticoSerializer,
    FraseRapidaAsociacionAnalisisSerializer,
    FraseRapidaMicrobiologiaSerializer,
    EstudioCancelarSerializer,
    EstudioIniciarSerializer,
    EstudioMarcarInformadoSerializer,
    EstudioMicrobiologiaBatchCreateSerializer,
    EstudioMicrobiologiaCreateSerializer,
    EstudioMicrobiologiaPartialUpdateSerializer,
    EstudioMicrobiologiaSerializer,
    EstudioMicroImprimirEtiquetasSerializer,
    EstudioRecibirPorCodigoSerializer,
    IdentificacionMicroorganismoCreateSerializer,
    IdentificacionMicroorganismoPartialUpdateSerializer,
    IdentificacionMicroorganismoSerializer,
    InformeAnularSerializer,
    InformeMicrobiologiaCreateSerializer,
    InformeMicrobiologiaPartialUpdateSerializer,
    InformeMicrobiologiaSerializer,
    InformeValidarSerializer,
    LecturaCultivoCreateSerializer,
    LecturaCultivoPartialUpdateSerializer,
    LecturaCultivoSerializer,
    MedioCultivoSerializer,
    MicroorganismoSerializer,
    ResultadoAntibioticoCreateSerializer,
    ResultadoAntibioticoPartialUpdateSerializer,
    ResultadoAntibioticoSerializer,
    SiembraMicrobiologiaCreateSerializer,
    SiembraMicrobiologiaPartialUpdateSerializer,
    SiembraMicrobiologiaSerializer,
    TipoCultivoMicrobiologiaSerializer,
    TipoMuestraMicrobiologiaSerializer,
)

logger = logging.getLogger(__name__)


def _apply_estudio_id_query_filter(queryset, request, *, lookup: str = "estudio_id"):
    """
    Filtra por query param ``estudio_id`` después del queryset base (permisos).

    Si el parámetro está presente debe ser un entero positivo; caso contrario 400.
    IDs inexistentes o no visibles devuelven queryset vacío (200).
    """
    if "estudio_id" not in request.query_params:
        return queryset
    raw = request.query_params.get("estudio_id")
    if raw is None or str(raw).strip() == "":
        raise ValidationError({"estudio_id": "Debe ser un entero positivo."})
    try:
        estudio_id = int(raw)
    except (ValueError, TypeError):
        raise ValidationError({"estudio_id": "Debe ser un entero positivo."})
    if estudio_id <= 0:
        raise ValidationError({"estudio_id": "Debe ser un entero positivo."})
    return queryset.filter(**{lookup: estudio_id})


def _guard_estudio_micro_operable_entity(entity) -> None:
    """Bloquea PATCH técnicos si el estudio asociado está cerrado."""
    if isinstance(entity, EstudioMicrobiologia):
        estudio = entity
    elif hasattr(entity, "estudio"):
        estudio = entity.estudio
    elif hasattr(entity, "antibiograma"):
        estudio = entity.antibiograma.aislado.estudio
    elif hasattr(entity, "aislado"):
        estudio = entity.aislado.estudio
    else:
        return
    try:
        assert_estudio_micro_operable(estudio)
    except MicrobiologiaAccionError as exc:
        raise ValidationError(str(exc)) from exc


class TipoCultivoMicrobiologiaViewSet(viewsets.ReadOnlyModelViewSet):
    """Catálogo de tipos de cultivo clínico (lectura operadores LIMS)."""

    queryset = TipoCultivoMicrobiologia.objects.filter(activo=True).order_by("orden", "nombre")
    serializer_class = TipoCultivoMicrobiologiaSerializer
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["codigo", "nombre"]
    ordering_fields = ["orden", "nombre", "codigo"]
    http_method_names = ["get", "head", "options"]


class TipoMuestraMicrobiologiaViewSet(viewsets.ReadOnlyModelViewSet):
    """Catálogo de tipos de muestra microbiológica (lectura operadores LIMS)."""

    queryset = TipoMuestraMicrobiologia.objects.filter(activo=True).order_by("orden", "nombre")
    serializer_class = TipoMuestraMicrobiologiaSerializer
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["codigo", "nombre"]
    ordering_fields = ["orden", "nombre", "codigo"]
    http_method_names = ["get", "head", "options"]


class MedioCultivoViewSet(viewsets.ModelViewSet):
    """Catálogo de medios. Lectura amplia; escritura admin y operadores LIMS."""

    queryset = MedioCultivo.objects.all().order_by("nombre")
    serializer_class = MedioCultivoSerializer
    permission_classes = [LimsMicrobiologiaCatalogPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["codigo", "nombre", "tipo"]
    ordering_fields = ["codigo", "nombre", "created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, serializer):
        instance = serializer.save()
        log_create(
            actor=getattr(self.request, "user", None),
            entity=instance,
            module="laboratorio",
            metadata={
                "accion": "crear_medio",
                "medio_id": instance.pk,
                "medio_codigo": instance.codigo,
                "view": "MedioCultivoViewSet.create",
            },
        )

    def perform_update(self, serializer):
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_medio",
                "medio_id": instance.pk,
                "medio_codigo": instance.codigo,
                "activo_nuevo": instance.activo,
                "view": "MedioCultivoViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "No se permite eliminar medios; desactive con activo=false."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class EstudioMicrobiologiaViewSet(viewsets.ModelViewSet):
    """Estudios microbiológicos. El estado solo cambia por acciones explícitas."""

    queryset = EstudioMicrobiologia.objects.select_related(
        "solicitud",
        "solicitud__medico_interno",
        "muestra",
        "muestra__tipo_muestra",
        "paciente",
        "medico_interno",
        "tipo_cultivo",
        "tipo_muestra_micro",
        "consulta_hc",
        "responsable",
    ).prefetch_related("siembras", "lecturas", "informes")
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = [
        "numero",
        "codigo_barra",
        "solicitud__numero",
        "muestra__codigo_barra",
        "paciente__apellido",
        "paciente__nombre",
        "paciente__dni",
        "tipo_cultivo__nombre",
        "tipo_muestra_micro__nombre",
    ]
    ordering_fields = ["numero"]
    ordering = ["numero"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return EstudioMicrobiologiaCreateSerializer
        if self.action == "batch":
            return EstudioMicrobiologiaBatchCreateSerializer
        if self.action in ("partial_update", "update"):
            return EstudioMicrobiologiaPartialUpdateSerializer
        return EstudioMicrobiologiaSerializer


    def filter_queryset(self, queryset):
        """Búsqueda listado: DNI/prefijos sin OR amplio de SearchFilter."""
        search = (self.request.query_params.get("search") or "").strip()
        if search and getattr(self, "action", None) == "list":
            queryset = self._busqueda_listado_rapida(queryset, search)
            for backend_cls in self.filter_backends:
                if backend_cls is filters.SearchFilter:
                    continue
                queryset = backend_cls().filter_queryset(self.request, queryset, self)
            return queryset
        return super().filter_queryset(queryset)

    @staticmethod
    def _busqueda_listado_rapida(queryset, search: str):
        raw = (search or "").strip()
        if not raw:
            return queryset
        digits = "".join(c for c in raw if c.isdigit())
        # Mayoría dígitos: DNI o número de estudio/orden ("1612" → LAB-2026-01612).
        if digits and len(digits) >= 4 and sum(c.isdigit() for c in raw) >= max(1, len(raw) - 2):
            return queryset.filter(
                Q(paciente__dni__istartswith=digits)
                | Q(numero__icontains=raw)
                | Q(solicitud__numero__icontains=raw)
                | Q(codigo_barra__icontains=raw)
            )
        parts = raw.split()
        if len(parts) >= 2:
            a, b = parts[0], parts[1]
            return queryset.filter(
                Q(paciente__apellido__istartswith=a, paciente__nombre__istartswith=b)
                | Q(paciente__apellido__istartswith=b, paciente__nombre__istartswith=a)
                | Q(numero__icontains=raw)
                | Q(solicitud__numero__icontains=raw)
            )
        token = parts[0]
        return queryset.filter(
            Q(paciente__apellido__istartswith=token)
            | Q(paciente__nombre__istartswith=token)
            | Q(paciente__dni__istartswith=token)
            | Q(numero__icontains=token)
            | Q(solicitud__numero__icontains=token)
            | Q(codigo_barra__icontains=token)
        )

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        role = ""
        if not user.is_superuser:
            role = get_normalized_role(user)
            if (
                role in ROLES_LIMS_WRITE
                or role in ROLES_LIMS_OPERATIVA_LIMITADA
                or role in ROLES_SECRETARIA_ENTREGA_INFORME
                or role == "medico"
            ):
                # Secretaría: solo lectura + PDF/envío liberado (LimsMicrobiologiaPermission).
                pass
            else:
                return qs.none()

        paciente = (self.request.query_params.get("paciente") or "").strip()
        if paciente:
            try:
                qs = qs.filter(paciente_id=int(paciente))
            except (TypeError, ValueError):
                qs = qs.none()

        # Médico en bandeja global: solo liberados. Con ?paciente= (ficha 360)
        # o buscando (?search= / ?numero=) ve todos los estados, igual que las
        # órdenes de lab clínico y que el detalle del estudio.
        buscando = bool(
            (self.request.query_params.get("search") or "").strip()
            or (self.request.query_params.get("numero") or "").strip()
        )
        if (
            not user.is_superuser
            and get_normalized_role(user) == "medico"
            and getattr(self, "action", None) == "list"
            and not paciente
            and not buscando
        ):
            qs = qs.filter(estado__in=("VALIDADO", "INFORMADO"))

        numero = (self.request.query_params.get("numero") or "").strip()
        if numero:
            qs = qs.filter(numero__iexact=numero)

        estado = self.request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)

        cola = (self.request.query_params.get("cola") or "").strip().lower()
        if cola in ("trabajo", "pendientes_carga", "pendientes"):
            # Abiertas: sin VALIDADO/INFORMADO (equivalente a no FINALIZADO en lab).
            qs = qs.filter(
                estado__in=(
                    "RECIBIDO",
                    "SEMBRADO",
                    "LECTURA_PRELIMINAR",
                    "IDENTIFICACION",
                    "ANTIBIOGRAMA",
                    "LISTO_PARA_VALIDAR",
                )
            )
        elif cola in ("abiertas", "sin_finalizar"):
            qs = qs.exclude(estado__in=("VALIDADO", "INFORMADO", "CANCELADO"))

        anio = (self.request.query_params.get("anio") or "").strip()
        if anio:
            try:
                y = int(anio)
                if 2000 <= y <= 2100:
                    qs = qs.filter(numero__istartswith=f"LAB-{y}-")
            except ValueError:
                pass

        # Día operativo (bandeja): fecha_inicio si existe, si no created_at.
        fecha = (self.request.query_params.get("fecha") or "").strip()
        if fecha:
            qs = qs.filter(
                Q(fecha_inicio__date=fecha)
                | Q(fecha_inicio__isnull=True, created_at__date=fecha)
            )

        # Rango (p. ej. Finalizados últimos N días).
        from django.utils.dateparse import parse_date as _parse_date

        fecha_desde = _parse_date((self.request.query_params.get("fecha_desde") or "").strip() or "")
        fecha_hasta = _parse_date((self.request.query_params.get("fecha_hasta") or "").strip() or "")
        if fecha_desde:
            qs = qs.filter(
                Q(fecha_inicio__date__gte=fecha_desde)
                | Q(fecha_inicio__isnull=True, created_at__date__gte=fecha_desde)
            )
        if fecha_hasta:
            qs = qs.filter(
                Q(fecha_inicio__date__lte=fecha_hasta)
                | Q(fecha_inicio__isnull=True, created_at__date__lte=fecha_hasta)
            )

        sin_etiquetas = self.request.query_params.get("sin_etiquetas")
        if sin_etiquetas in ("1", "true", "True"):
            qs = qs.filter(estado="PENDIENTE", etiquetas_impresas_at__isnull=True)
        esperando = self.request.query_params.get("esperando_recepcion")
        if esperando in ("1", "true", "True"):
            qs = qs.filter(estado="PENDIENTE", etiquetas_impresas_at__isnull=False)

        fecha_prog = self.request.query_params.get("fecha_programada_toma")
        if fecha_prog:
            qs = qs.filter(fecha_programada_toma=fecha_prog)
        vista = (self.request.query_params.get("vista_extraccion") or "").strip().lower()
        if vista in ("hoy", "para_hoy"):
            qs = qs.filter(fecha_programada_toma__lte=timezone.localdate())
        elif vista in ("programadas", "futuras"):
            qs = qs.filter(fecha_programada_toma__gt=timezone.localdate())

        qs = _apply_estudio_id_query_filter(qs, self.request, lookup="pk")
        return qs.order_by("numero")

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        # Alta desde muestra LIMS (legado): solo operadores/admin. El médico
        # solicita por paciente+cultivo (modo pedido) o batch.
        if vd.get("_modo") == "legado":
            role = get_normalized_role(request.user)
            if not request.user.is_superuser and role not in ROLES_LIMS_WRITE:
                return Response(
                    {
                        "error": (
                            "Solo laboratorio puede iniciar un estudio microbiológico "
                            "desde una muestra LIMS ya tomada. Use el pedido por cultivo."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
        try:
            if vd.get("_modo") == "pedido":
                cultivo = vd["_tipo_cultivo"]
                muestra_micro = vd["_tipo_muestra_micro"]
                estudio = crear_estudio_desde_pedido(
                    paciente=vd["_paciente"],
                    tipo_cultivo_id=cultivo.pk,
                    tipo_muestra_micro_id=muestra_micro.pk,
                    medico_interno=vd.get("_medico"),
                    medico_externo_nombre=vd.get("medico_externo_nombre") or "",
                    observaciones=vd.get("observaciones") or "",
                    actor=request.user,
                    view="EstudioMicrobiologiaViewSet.create",
                    origen_solicitud=vd.get("_origen_solicitud") or "",
                    consulta_hc=vd.get("_consulta_hc"),
                    fecha_programada_toma=vd.get("fecha_programada_toma"),
                    material_pedido=vd.get("material_pedido") or "",
                    obra_social_orden=vd.get("_obra_social_orden") or "",
                    afiliado_orden=vd.get("_afiliado_orden") or "",
                )
            else:
                estudio = crear_estudio(
                    solicitud=vd["_solicitud"],
                    muestra=vd["_muestra"],
                    tipo_estudio=vd.get("tipo_estudio") or "UROCULTIVO",
                    observaciones=vd.get("observaciones") or "",
                    actor=request.user,
                    view="EstudioMicrobiologiaViewSet.create",
                    fecha_programada_toma=vd.get("fecha_programada_toma"),
                )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = EstudioMicrobiologiaSerializer(estudio, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="batch")
    def batch(self, request):
        ser = EstudioMicrobiologiaBatchCreateSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            estudios = crear_estudios_batch(
                paciente=vd["_paciente"],
                items=vd["items"],
                medico_interno=vd.get("_medico"),
                medico_externo_nombre=vd.get("medico_externo_nombre") or "",
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.batch",
                origen_solicitud=vd.get("_origen_solicitud") or "",
                consulta_hc=vd.get("_consulta_hc"),
                fecha_programada_toma=vd.get("fecha_programada_toma"),
                obra_social_orden=vd.get("_obra_social_orden") or "",
                afiliado_orden=vd.get("_afiliado_orden") or "",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = EstudioMicrobiologiaSerializer(
            estudios, many=True, context=self.get_serializer_context()
        )
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="imprimir-etiquetas")
    def imprimir_etiquetas(self, request, pk=None):
        """PDF legacy Code128. Preferir etiqueta-zpl / imprimir-etiqueta (ZPL 40×23)."""
        from django.http import HttpResponse

        from laboratorio.etiquetas_microbiologia import (
            generar_etiquetas_micro_pdf_bytes,
            nombre_archivo_etiquetas_micro,
        )

        try:
            estudios = imprimir_etiquetas_estudios(
                [int(pk)],
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.imprimir_etiquetas",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        try:
            pdf_bytes = generar_etiquetas_micro_pdf_bytes(estudios)
        except Exception:
            logger.exception("generar etiquetas micro estudio pk=%s", pk)
            return Response(
                {"error": "No se pudieron generar las etiquetas PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{nombre_archivo_etiquetas_micro([int(pk)])}"'
        )
        return resp

    @action(detail=True, methods=["get"], url_path="etiqueta-zpl")
    def etiqueta_zpl(self, request, pk=None):
        """Vista previa JSON+ZPL 40×23 mm (sin enviar a impresora ni mutar etiquetas)."""
        from laboratorio.services_etiqueta_microbiologia import (
            build_etiqueta_estudio_micro,
            etiqueta_micro_payload_to_dict,
        )

        estudio = self.get_object()
        payload = build_etiqueta_estudio_micro(estudio, require_printable=False)
        return Response(etiqueta_micro_payload_to_dict(payload), status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="imprimir-etiqueta")
    def imprimir_etiqueta(self, request, pk=None):
        """Prepara ZPL. Primera vez (PENDIENTE) asigna barcode; reimpresión si ya etiquetado."""
        from laboratorio.services_etiqueta_microbiologia import (
            EtiquetaMicroError,
            imprimir_etiqueta_estudio_micro,
        )

        estudio = self.get_object()
        try:
            result = imprimir_etiqueta_estudio_micro(
                estudio,
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.imprimir_etiqueta",
            )
        except EtiquetaMicroError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="imprimir-etiqueta/confirmar")
    def confirmar_impresion_etiqueta(self, request, pk=None):
        """Audita impresión local OK (agente USB). No muta el estudio."""
        from laboratorio.services_etiqueta_microbiologia import (
            confirmar_impresion_etiqueta_estudio_micro,
        )

        estudio = self.get_object()
        profile = ""
        if isinstance(request.data, dict):
            profile = (request.data.get("profile") or "").strip()
        result = confirmar_impresion_etiqueta_estudio_micro(
            estudio,
            actor=request.user,
            view="EstudioMicrobiologiaViewSet.confirmar_impresion_etiqueta",
            profile_key=profile or None,
        )
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="talon-pdf")
    def talon_pdf(self, request, pk=None):
        """Talón PDF A4 de respaldo. No muta estado ni etiquetas_impresas_at."""
        from django.http import HttpResponse

        from laboratorio.talon_pedido_pdf import (
            auditar_descarga_talon_micro,
            generar_talon_estudio_micro_pdf_bytes,
            nombre_archivo_talon_micro,
        )

        estudio = self.get_object()
        try:
            pdf_bytes = generar_talon_estudio_micro_pdf_bytes(estudio)
        except Exception:
            logger.exception("generar talon PDF micro pk=%s", pk)
            return Response(
                {"error": "No se pudo generar el talón PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        auditar_descarga_talon_micro(
            actor=request.user,
            estudio=estudio,
            view="EstudioMicrobiologiaViewSet.talon_pdf",
        )
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{nombre_archivo_talon_micro(estudio)}"'
        )
        return resp

    @action(detail=False, methods=["post"], url_path="imprimir-etiquetas")
    def imprimir_etiquetas_batch(self, request):
        from django.http import HttpResponse

        from laboratorio.etiquetas_microbiologia import (
            generar_etiquetas_micro_pdf_bytes,
            nombre_archivo_etiquetas_micro,
        )

        ser = EstudioMicroImprimirEtiquetasSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ids = ser.validated_data.get("estudio_ids") or []
        if not ids:
            return Response(
                {"error": "Indique estudio_ids."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            estudios = imprimir_etiquetas_estudios(
                ids,
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.imprimir_etiquetas_batch",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        try:
            pdf_bytes = generar_etiquetas_micro_pdf_bytes(estudios)
        except Exception:
            logger.exception("generar etiquetas micro batch")
            return Response(
                {"error": "No se pudieron generar las etiquetas PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{nombre_archivo_etiquetas_micro(ids)}"'
        )
        return resp

    @action(detail=True, methods=["patch"], url_path="estado-obra-social")
    def estado_obra_social(self, request, pk=None):
        """Carga o actualiza la situación de obra social del estudio (pendiente o no)."""
        from laboratorio.obra_social import guardar_estado_obra_social

        estudio = self.get_object()
        if "estado_obra_social" not in request.data:
            return Response(
                {"detail": "estado_obra_social es obligatorio."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        error = guardar_estado_obra_social(
            estudio,
            request.data.get("estado_obra_social", ""),
            actor=request.user,
            view_name="EstudioMicrobiologiaViewSet.estado_obra_social",
            raw_monto=request.data.get("monto_debe_abonar"),
        )
        if error is not None:
            return error
        ser = EstudioMicrobiologiaSerializer(estudio, context=self.get_serializer_context())
        return Response(ser.data, status=status.HTTP_200_OK)

    def update(self, request, *args, **kwargs):
        """PATCH/PUT: responde el estudio completo (no solo los campos editables).

        La UI reemplaza el estudio con la respuesta (tira/sedimento, examen fresco);
        con el serializer parcial perdía paciente, estado, siembras, etc.
        """
        response = super().update(request, *args, **kwargs)
        if response.status_code == status.HTTP_200_OK:
            estudio = self.get_queryset().get(pk=kwargs.get("pk"))
            response.data = EstudioMicrobiologiaSerializer(
                estudio, context=self.get_serializer_context()
            ).data
        return response

    def perform_update(self, serializer):
        _guard_estudio_micro_operable_entity(serializer.instance)
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_estudio",
                "estudio_id": instance.pk,
                "numero_estudio": instance.numero,
                "solicitud_id": instance.solicitud_id,
                "examen_orina_presente": bool(
                    isinstance(getattr(instance, "examen_orina", None), dict)
                    and any(str(v or "").strip() for v in (instance.examen_orina or {}).values())
                ),
                "examen_fresco_presente": bool(
                    isinstance(getattr(instance, "examen_fresco", None), dict)
                    and any(str(v or "").strip() for v in (instance.examen_fresco or {}).values())
                ),
                "view": "EstudioMicrobiologiaViewSet.partial_update",
            },
        )

    def _estudio_por_codigo(self, codigo: str):
        """Lookup por código de barras (MICB-…) o número de estudio (MIC-…)."""
        codigo_limpio = (codigo or "").strip()
        if not codigo_limpio:
            return None
        return (
            self.get_queryset()
            .filter(Q(codigo_barra=codigo_limpio) | Q(numero=codigo_limpio))
            .first()
        )

    @action(detail=False, methods=["get"], url_path=r"por-codigo/(?P<codigo>[^/]+)")
    def por_codigo(self, request, codigo=None):
        """Consulta de pedido micro por código de barras o número (escaneo)."""
        estudio = self._estudio_por_codigo(codigo)
        if estudio is None:
            return Response(
                {"error": "Estudio de microbiología no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        self.check_object_permissions(request, estudio)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=["post"], url_path="recibir-por-codigo")
    def recibir_por_codigo(self, request):
        """
        Escaneo de recepción micro: PENDIENTE → RECIBIDO (misma transición que iniciar).
        Acepta codigo_barra MICB-… o número MIC-….
        """
        ser = EstudioRecibirPorCodigoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        codigo = ser.validated_data["codigo_barra"]
        estudio = self._estudio_por_codigo(codigo)
        if estudio is None:
            return Response(
                {"error": "Estudio de microbiología no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        self.check_object_permissions(request, estudio)
        try:
            estudio = aplicar_iniciar_estudio(
                estudio.pk,
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.recibir_por_codigo",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(
                {"error": "Estudio de microbiología no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="iniciar")
    def iniciar(self, request, pk=None):
        EstudioIniciarSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            estudio = aplicar_iniciar_estudio(
                int(pk),
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.iniciar",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="cancelar")
    def cancelar(self, request, pk=None):
        ser = EstudioCancelarSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            estudio = aplicar_cancelar_estudio(
                int(pk),
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.cancelar",
                motivo=ser.validated_data["motivo"],
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="marcar-informado")
    def marcar_informado(self, request, pk=None):
        EstudioMarcarInformadoSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            estudio = aplicar_marcar_estudio_informado(
                int(pk),
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.marcar_informado",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get"], url_path="historial-cultivo")
    def historial_cultivo(self, request, pk=None):
        """
        Episodios previos del mismo tipo de cultivo (mismo paciente).

        No filtra por microorganismo: muestra cualquier aislado previo y si el
        cultivo fue con/sin desarrollo. Query ``n`` (default 10, máx. 50).
        """
        from laboratorio.analisis_historial_microbiologia import historial_cultivo_estudio

        estudio = self.get_object()
        raw_n = request.query_params.get("n", "10")
        try:
            n = int(raw_n)
        except (TypeError, ValueError):
            n = 10
        data = historial_cultivo_estudio(estudio, limit=n)
        return Response(data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="desvalidar")
    def desvalidar(self, request, pk=None):
        """
        Reabre un estudio VALIDADO/INFORMADO → LISTO_PARA_VALIDAR (bioquímico/admin).
        Exige motivo (≥5 chars). El informe FINAL vuelve a EMITIDO.
        """
        motivo = ""
        if hasattr(request, "data") and request.data is not None:
            motivo = str(request.data.get("motivo", "") or "")
        try:
            estudio = aplicar_desvalidar_estudio_micro(
                int(pk),
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.desvalidar",
                motivo=motivo,
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get"], url_path="informe-pdf")
    def informe_pdf(self, request, pk=None):
        """Descarga PDF del informe FINAL emitido/validado (en memoria, sin /media/)."""
        from django.http import HttpResponse

        from laboratorio.services_informes_micro_pdf import (
            InformeMicroPdfError,
            auditar_descarga_informe_micro_pdf,
            generar_informe_micro_pdf_bytes,
            nombre_archivo_pdf_micro,
        )

        estudio = self.get_object()
        try:
            pdf_bytes = generar_informe_micro_pdf_bytes(estudio)
        except InformeMicroPdfError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Error generando informe PDF micro estudio pk=%s", pk)
            return Response(
                {"error": "No se pudo generar el informe PDF."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        auditar_descarga_informe_micro_pdf(actor=request.user, estudio=estudio)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{nombre_archivo_pdf_micro(estudio.pk)}"'
        )
        return resp

    @action(detail=True, methods=["post"], url_path="enviar-informe")
    def enviar_informe(self, request, pk=None):
        """Envía el PDF micro por email y/o WhatsApp (paciente / médico)."""
        from laboratorio.serializers import EnviarInformeOrdenSerializer
        from laboratorio.services_envio_informe import (
            EnvioInformeError,
            enviar_informe_estudio_micro,
        )

        ser = EnviarInformeOrdenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        estudio = self.get_object()
        try:
            resultado = enviar_informe_estudio_micro(
                estudio,
                enviar_email=ser.validated_data.get("email", False),
                enviar_whatsapp=ser.validated_data.get("whatsapp", False),
                enviar_email_medico=ser.validated_data.get("email_medico", False),
                enviar_whatsapp_medico=ser.validated_data.get("whatsapp_medico", False),
                actor=request.user,
                view="EstudioMicrobiologiaViewSet.enviar_informe",
                public_base_url=request.build_absolute_uri("/").rstrip("/"),
            )
        except EnvioInformeError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Error enviando informe micro estudio pk=%s", pk)
            return Response(
                {"error": "Error al enviar el informe."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        data = EstudioMicrobiologiaSerializer(estudio, context={"request": request}).data
        data["envio"] = {
            "email_enviado": resultado.email_enviado,
            "email_destino": resultado.email_destino,
            "email_destinos": resultado.email_destinos,
            "email_adjunto_pdf": resultado.email_adjunto_pdf,
            "whatsapp_enviado": resultado.whatsapp_enviado,
            "whatsapp_telefono": resultado.whatsapp_telefono,
            "whatsapp_enlace": resultado.whatsapp_enlace,
            "whatsapp_enlaces": resultado.whatsapp_enlaces,
            "whatsapp_pdf_adjunto": resultado.whatsapp_pdf_adjunto,
            "informe_enlace_descarga": resultado.informe_enlace_descarga,
            "advertencias": resultado.advertencias or [],
        }
        return Response(data, status=status.HTTP_200_OK)

    @action(
        detail=False,
        methods=["get"],
        url_path="informe-entrega/(?P<token>[^/]+)",
        permission_classes=[AllowAny],
        authentication_classes=[],
    )
    def informe_entrega_por_token(self, request, token=None):
        """Descarga pública PDF micro (path, sin query: WhatsApp lo autolinkea)."""
        return cabeceras_entrega_publica(self._informe_entrega_respuesta(request))

    @action(
        detail=False,
        methods=["get"],
        url_path="informe-entrega",
        permission_classes=[AllowAny],
        authentication_classes=[],
    )
    def informe_entrega(self, request):
        """Descarga pública del PDF micro con token (path o `?t=`)."""
        return cabeceras_entrega_publica(self._informe_entrega_respuesta(request))

    def _informe_entrega_respuesta(self, request):
        from django.http import HttpResponse

        from laboratorio.informe_entrega_token import (
            InformeEntregaTokenError,
            verificar_token_entrega_informe_micro,
        )
        from laboratorio.services_informes_micro_pdf import (
            InformeMicroPdfError,
            generar_informe_micro_pdf_bytes,
            nombre_archivo_pdf_micro,
        )

        token = (getattr(self, "kwargs", {}) or {}).get("token") or (
            request.query_params.get("t") or ""
        )
        token = (token or "").strip()
        if token and ":" not in token:
            from laboratorio.informe_entrega_token import token_micro_desde_segmento

            token = token_micro_desde_segmento(token)
        if not token:
            return Response(
                {"error": "Token de entrega requerido."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            estudio_id = verificar_token_entrega_informe_micro(token)
            estudio = EstudioMicrobiologia.objects.select_related("paciente").get(
                pk=estudio_id
            )
        except InformeEntregaTokenError:
            return Response(
                {"error": "Enlace de informe inválido."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response(
                {"error": "Estudio no encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            from laboratorio.models_microbiologia import InformeMicrobiologia

            if not InformeMicrobiologia.objects.filter(
                estudio_id=estudio.pk,
                tipo="FINAL",
                estado="VALIDADO",
            ).exists():
                return Response(
                    {"error": "El informe no está disponible."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            pdf_bytes = generar_informe_micro_pdf_bytes(estudio)
        except InformeMicroPdfError:
            return Response(
                {"error": "El informe no está disponible."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception:
            logger.exception("Error generando entrega pública PDF micro")
            return Response(
                {"error": "No se pudo generar el informe."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        from laboratorio.services_informes_micro_pdf import (
            auditar_descarga_informe_micro_entrega_publico,
        )

        auditar_descarga_informe_micro_entrega_publico(estudio=estudio)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{nombre_archivo_pdf_micro(estudio.pk)}"'
        )
        return resp


class SiembraMicrobiologiaViewSet(viewsets.ModelViewSet):
    queryset = SiembraMicrobiologia.objects.select_related(
        "estudio",
        "estudio__solicitud",
        "estudio__muestra",
        "medio",
    )
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["estudio__numero", "medio__codigo"]
    ordering_fields = ["created_at", "fecha_siembra", "estado"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return SiembraMicrobiologiaCreateSerializer
        if self.action in ("partial_update", "update"):
            return SiembraMicrobiologiaPartialUpdateSerializer
        return SiembraMicrobiologiaSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs, user, estudio_path="estudio"
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            siembra = crear_siembra(
                estudio_id=vd["estudio_id"],
                medio_id=vd["medio_id"],
                fecha_siembra=vd.get("fecha_siembra"),
                condicion_incubacion=vd.get("condicion_incubacion") or "",
                temperatura_c=vd.get("temperatura_c"),
                atmosfera=vd.get("atmosfera") or "",
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="SiembraMicrobiologiaViewSet.create",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response({"error": "Estudio inexistente."}, status=status.HTTP_400_BAD_REQUEST)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = SiembraMicrobiologiaSerializer(siembra, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        _guard_estudio_micro_operable_entity(serializer.instance)
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_siembra",
                "siembra_id": instance.pk,
                "estudio_id": instance.estudio_id,
                "view": "SiembraMicrobiologiaViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_siembra(
                instance.pk,
                actor=request.user,
                view="SiembraMicrobiologiaViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class LecturaCultivoViewSet(viewsets.ModelViewSet):
    queryset = LecturaCultivo.objects.select_related(
        "siembra",
        "estudio",
        "estudio__solicitud",
        "estudio__muestra",
    )
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["estudio__numero", "siembra__medio__codigo"]
    ordering_fields = ["created_at", "fecha_lectura"]
    ordering = ["-fecha_lectura"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return LecturaCultivoCreateSerializer
        if self.action in ("partial_update", "update"):
            return LecturaCultivoPartialUpdateSerializer
        return LecturaCultivoSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs, user, estudio_path="estudio"
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            lectura = crear_lectura(
                siembra_id=vd["siembra_id"],
                fecha_lectura=vd.get("fecha_lectura"),
                horas_incubacion=vd.get("horas_incubacion"),
                crecimiento=vd.get("crecimiento") or "PENDIENTE",
                recuento_bacteriano=vd.get("recuento_bacteriano") or "",
                descripcion_colonias=vd.get("descripcion_colonias") or "",
                tincion_gram=vd.get("tincion_gram") or "",
                observaciones=vd.get("observaciones") or "",
                es_preliminar=vd.get("es_preliminar") or False,
                actor=request.user,
                view="LecturaCultivoViewSet.create",
            )
        except SiembraMicrobiologia.DoesNotExist:
            return Response({"error": "Siembra inexistente."}, status=status.HTTP_400_BAD_REQUEST)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = LecturaCultivoSerializer(lectura, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        _guard_estudio_micro_operable_entity(serializer.instance)
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_lectura",
                "lectura_id": instance.pk,
                "siembra_id": instance.siembra_id,
                "estudio_id": instance.estudio_id,
                "view": "LecturaCultivoViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_lectura(
                instance.pk,
                actor=request.user,
                view="LecturaCultivoViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# B3.2 — Microorganismos, aislados, identificaciones
# ---------------------------------------------------------------------------


class MicroorganismoViewSet(viewsets.ModelViewSet):
    """Catálogo de microorganismos (B3.2). Lectura amplia; escritura admin y operadores LIMS."""

    queryset = Microorganismo.objects.all().order_by("nombre")
    serializer_class = MicroorganismoSerializer
    permission_classes = [LimsMicrobiologiaCatalogPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["codigo", "nombre", "genero", "especie", "grupo"]
    ordering_fields = ["codigo", "nombre", "created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, serializer):
        instance = serializer.save()
        log_create(
            actor=getattr(self.request, "user", None),
            entity=instance,
            module="laboratorio",
            metadata={
                "accion": "crear_microorganismo",
                "microorganismo_id": instance.pk,
                "microorganismo_codigo": instance.codigo,
                "view": "MicroorganismoViewSet.create",
            },
        )

    def perform_update(self, serializer):
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save(editado_manualmente=True)
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_microorganismo",
                "microorganismo_id": instance.pk,
                "microorganismo_codigo": instance.codigo,
                "activo_nuevo": instance.activo,
                "view": "MicroorganismoViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "No se permite eliminar microorganismos; desactive con activo=false."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class AisladoMicrobiologicoViewSet(viewsets.ModelViewSet):
    """Aislados microbiológicos (B3.2). PATCH limitado; estado solo por servicio."""

    queryset = AisladoMicrobiologico.objects.select_related(
        "estudio",
        "estudio__solicitud",
        "estudio__muestra",
        "lectura_origen",
        "microorganismo",
    ).prefetch_related("identificaciones")
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["estudio__numero", "microorganismo__codigo"]
    ordering_fields = ["created_at", "estado"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return AisladoMicrobiologicoCreateSerializer
        if self.action in ("partial_update", "update"):
            return AisladoMicrobiologicoPartialUpdateSerializer
        return AisladoMicrobiologicoSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs, user, estudio_path="estudio"
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            aislado = crear_aislado(
                estudio_id=vd["estudio_id"],
                lectura_id=vd["lectura_id"],
                microorganismo_id=vd.get("microorganismo_id"),
                descripcion=vd.get("descripcion") or "",
                cantidad=vd.get("cantidad") or "",
                significancia=vd.get("significancia") or "NO_DEFINIDA",
                requiere_antibiograma=vd.get("requiere_antibiograma") or False,
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="AisladoMicrobiologicoViewSet.create",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response({"error": "Estudio inexistente."}, status=status.HTTP_400_BAD_REQUEST)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = AisladoMicrobiologicoSerializer(aislado, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        _guard_estudio_micro_operable_entity(serializer.instance)
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_aislado",
                "aislado_id": instance.pk,
                "estudio_id": instance.estudio_id,
                "view": "AisladoMicrobiologicoViewSet.partial_update",
            },
        )

    @action(detail=True, methods=["post"], url_path="descartar")
    def descartar(self, request, pk=None):
        ser = AisladoDescartarSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            aislado = aplicar_descartar_aislado(
                int(pk),
                actor=request.user,
                view="AisladoMicrobiologicoViewSet.descartar",
                motivo=ser.validated_data["motivo"],
            )
        except AisladoMicrobiologico.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            AisladoMicrobiologicoSerializer(aislado, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_aislado(
                instance.pk,
                actor=request.user,
                view="AisladoMicrobiologicoViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class IdentificacionMicroorganismoViewSet(viewsets.ModelViewSet):
    """Identificaciones (B3.2). PATCH de datos + DELETE hard con auditoría."""

    queryset = IdentificacionMicroorganismo.objects.select_related(
        "aislado",
        "aislado__estudio",
        "aislado__estudio__solicitud",
        "aislado__estudio__muestra",
        "microorganismo",
    )
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["aislado__estudio__numero", "microorganismo__codigo"]
    ordering_fields = ["fecha", "created_at"]
    ordering = ["-fecha"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return IdentificacionMicroorganismoCreateSerializer
        if self.action in ("partial_update", "update"):
            return IdentificacionMicroorganismoPartialUpdateSerializer
        return IdentificacionMicroorganismoSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs, user, estudio_path="aislado__estudio"
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request, lookup="aislado__estudio_id")

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            identificacion = crear_identificacion(
                aislado_id=vd["aislado_id"],
                microorganismo_id=vd["microorganismo_id"],
                metodo=vd.get("metodo") or "",
                resultado=vd.get("resultado") or "",
                confianza=vd.get("confianza"),
                fecha=vd.get("fecha"),
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="IdentificacionMicroorganismoViewSet.create",
            )
        except AisladoMicrobiologico.DoesNotExist:
            return Response({"error": "Aislado inexistente."}, status=status.HTTP_400_BAD_REQUEST)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = IdentificacionMicroorganismoSerializer(identificacion, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            identificacion = actualizar_identificacion(
                instance.pk,
                actor=request.user,
                view="IdentificacionMicroorganismoViewSet.partial_update",
                microorganismo_id=vd.get("microorganismo_id") if "microorganismo_id" in vd else None,
                metodo=vd.get("metodo") if "metodo" in vd else None,
                resultado=vd.get("resultado") if "resultado" in vd else None,
                confianza=vd.get("confianza") if "confianza" in vd else None,
                observaciones=vd.get("observaciones") if "observaciones" in vd else None,
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = IdentificacionMicroorganismoSerializer(identificacion, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_identificacion(
                instance.pk,
                actor=request.user,
                view="IdentificacionMicroorganismoViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# B3.3 — Antibióticos / Antibiogramas / Resultados de antibiótico
# ---------------------------------------------------------------------------


class AntibioticoViewSet(viewsets.ModelViewSet):
    """Catálogo de antibióticos (B3.3). Lectura amplia; escritura admin y operadores LIMS."""

    queryset = Antibiotico.objects.all().order_by("nombre")
    serializer_class = AntibioticoSerializer
    permission_classes = [LimsMicrobiologiaCatalogPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["codigo", "nombre", "familia"]
    ordering_fields = ["codigo", "nombre", "created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, serializer):
        instance = serializer.save()
        log_create(
            actor=getattr(self.request, "user", None),
            entity=instance,
            module="laboratorio",
            metadata={
                "accion": "crear_antibiotico",
                "antibiotico_id": instance.pk,
                "antibiotico_codigo": instance.codigo,
                "view": "AntibioticoViewSet.create",
            },
        )

    def perform_update(self, serializer):
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save(editado_manualmente=True)
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_antibiotico",
                "antibiotico_id": instance.pk,
                "antibiotico_codigo": instance.codigo,
                "activo_nuevo": instance.activo,
                "view": "AntibioticoViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "No se permite eliminar antibióticos; desactive con activo=false."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class AntibiogramaViewSet(viewsets.ModelViewSet):
    """Antibiogramas (B3.3). Estado solo cambia por servicios y acciones."""

    queryset = Antibiograma.objects.select_related(
        "aislado",
        "aislado__estudio",
        "aislado__estudio__solicitud",
        "aislado__estudio__muestra",
        "aislado__microorganismo",
    ).prefetch_related("resultados")
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["aislado__estudio__numero"]
    ordering_fields = ["created_at", "fecha_inicio", "estado"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return AntibiogramaCreateSerializer
        if self.action in ("partial_update", "update"):
            return AntibiogramaPartialUpdateSerializer
        return AntibiogramaSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs, user, estudio_path="aislado__estudio"
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request, lookup="aislado__estudio_id")

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            antibiograma = crear_antibiograma(
                aislado_id=vd["aislado_id"],
                metodo=vd.get("metodo") or "",
                fecha_inicio=vd.get("fecha_inicio"),
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="AntibiogramaViewSet.create",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = AntibiogramaSerializer(antibiograma, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        _guard_estudio_micro_operable_entity(serializer.instance)
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save()
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_antibiograma",
                "antibiograma_id": instance.pk,
                "aislado_id": instance.aislado_id,
                "view": "AntibiogramaViewSet.partial_update",
            },
        )

    @action(detail=True, methods=["post"], url_path="completar")
    def completar(self, request, pk=None):
        AntibiogramaCompletarSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            antibiograma = aplicar_completar_antibiograma(
                int(pk),
                actor=request.user,
                view="AntibiogramaViewSet.completar",
            )
        except Antibiograma.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            AntibiogramaSerializer(antibiograma, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="cancelar")
    def cancelar(self, request, pk=None):
        ser = AntibiogramaCancelarSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            antibiograma = aplicar_cancelar_antibiograma(
                int(pk),
                actor=request.user,
                view="AntibiogramaViewSet.cancelar",
                motivo=ser.validated_data["motivo"],
            )
        except Antibiograma.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            AntibiogramaSerializer(antibiograma, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_antibiograma(
                instance.pk,
                actor=request.user,
                view="AntibiogramaViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResultadoAntibioticoViewSet(viewsets.ModelViewSet):
    """Resultados de antibiótico (B3.3). Carga/edición bloqueada si antibiograma COMPLETO/CANCELADO."""

    queryset = ResultadoAntibiotico.objects.select_related(
        "antibiograma",
        "antibiograma__aislado",
        "antibiograma__aislado__estudio",
        "antibiograma__aislado__estudio__solicitud",
        "antibiograma__aislado__estudio__muestra",
        "antibiotico",
    )
    permission_classes = [LimsMicrobiologiaPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["antibiograma__id", "antibiotico__codigo"]
    ordering_fields = ["created_at", "interpretacion"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return ResultadoAntibioticoCreateSerializer
        if self.action in ("partial_update", "update"):
            return ResultadoAntibioticoPartialUpdateSerializer
        return ResultadoAntibioticoSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser:
            role = get_normalized_role(user)
            if role in ROLES_LIMS_WRITE:
                pass
            elif role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(
                    qs,
                    user,
                    estudio_path="antibiograma__aislado__estudio",
                )
            else:
                return qs.none()
        return _apply_estudio_id_query_filter(
            qs, self.request, lookup="antibiograma__aislado__estudio_id"
        )

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            resultado = crear_resultado_antibiotico(
                antibiograma_id=vd["antibiograma_id"],
                antibiotico_id=vd["antibiotico_id"],
                halo_mm=vd.get("halo_mm"),
                mic=vd.get("mic") or "",
                interpretacion=vd["interpretacion"],
                observaciones=vd.get("observaciones") or "",
                actor=request.user,
                view="ResultadoAntibioticoViewSet.create",
                unidad_halo=vd.get("unidad_halo") or "mm",
                unidad_mic=vd.get("unidad_mic") or "",
                metodo=vd.get("metodo") or "",
                estandar_version=vd.get("estandar_version") or "",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = ResultadoAntibioticoSerializer(resultado, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            resultado = actualizar_resultado_antibiotico(
                instance.pk,
                actor=request.user,
                view="ResultadoAntibioticoViewSet.partial_update",
                halo_mm=vd.get("halo_mm") if "halo_mm" in vd else None,
                mic=vd.get("mic") if "mic" in vd else None,
                interpretacion=vd.get("interpretacion") if "interpretacion" in vd else None,
                observaciones=vd.get("observaciones") if "observaciones" in vd else None,
                unidad_halo=vd.get("unidad_halo") if "unidad_halo" in vd else None,
                unidad_mic=vd.get("unidad_mic") if "unidad_mic" in vd else None,
                metodo=vd.get("metodo") if "metodo" in vd else None,
                estandar_version=vd.get("estandar_version") if "estandar_version" in vd else None,
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = ResultadoAntibioticoSerializer(resultado, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_resultado_antibiotico(
                instance.pk,
                actor=request.user,
                view="ResultadoAntibioticoViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class InformeMicrobiologiaViewSet(viewsets.ModelViewSet):
    """Informes preliminares y finales (B3.4). Autoría y validación: bioquímico/admin."""

    queryset = InformeMicrobiologia.objects.select_related(
        "estudio",
        "estudio__solicitud",
        "estudio__solicitud__medico_interno",
        "estudio__muestra",
        "emitido_por",
        "validado_por",
        "anulado_por",
        "reemplaza_a",
    )
    permission_classes = [LimsMicrobiologiaInformePermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["estudio__numero", "texto"]
    ordering_fields = ["created_at", "tipo", "estado"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return InformeMicrobiologiaCreateSerializer
        if self.action in ("partial_update", "update"):
            return InformeMicrobiologiaPartialUpdateSerializer
        return InformeMicrobiologiaSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            return qs.none()
        if not user.is_superuser and not usuario_puede_operar_informe_micro(user):
            from django.db.models import Q

            from api.permissions import ROLES_INFORME_PARCIAL

            role = get_normalized_role(user)
            # Liberados: FINAL VALIDADO; roles parcial también ven PRELIMINAR EMITIDO.
            if role in ROLES_INFORME_PARCIAL:
                qs = qs.filter(
                    Q(estado="VALIDADO", tipo="FINAL")
                    | Q(estado="EMITIDO", tipo="PRELIMINAR")
                )
            else:
                qs = qs.filter(estado="VALIDADO", tipo="FINAL")
            if role == "medico":
                from laboratorio.access import filtrar_lectura_micro_medico

                qs = filtrar_lectura_micro_medico(qs, user, estudio_path="estudio")
            elif role not in ("laboratorio", "enfermeria") and role not in ROLES_SECRETARIA_ENTREGA_INFORME:
                return qs.none()
        return _apply_estudio_id_query_filter(qs, self.request)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            informe = crear_informe_borrador(
                estudio_id=vd["estudio_id"],
                tipo=vd["tipo"],
                texto=vd.get("texto") or "",
                observaciones=vd.get("observaciones") or "",
                reemplaza_a_id=vd.get("reemplaza_a_id"),
                actor=request.user,
                view="InformeMicrobiologiaViewSet.create",
            )
        except EstudioMicrobiologia.DoesNotExist:
            return Response({"error": "Estudio inexistente."}, status=status.HTTP_400_BAD_REQUEST)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = InformeMicrobiologiaSerializer(informe, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        try:
            informe = actualizar_informe_borrador(
                instance.pk,
                actor=request.user,
                view="InformeMicrobiologiaViewSet.partial_update",
                texto=vd.get("texto") if "texto" in vd else None,
                observaciones=vd.get("observaciones") if "observaciones" in vd else None,
                version=vd.get("version") if "version" in vd else None,
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        out = InformeMicrobiologiaSerializer(informe, context=self.get_serializer_context())
        return Response(out.data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            eliminar_informe(
                instance.pk,
                actor=request.user,
                view="InformeMicrobiologiaViewSet.destroy",
            )
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="emitir")
    def emitir(self, request, pk=None):
        texto_kw = None
        if isinstance(request.data, dict) and "texto" in request.data:
            texto_kw = request.data.get("texto")
        try:
            informe = aplicar_emitir_informe(
                int(pk),
                actor=request.user,
                view="InformeMicrobiologiaViewSet.emitir",
                texto=texto_kw,
            )
        except InformeMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            InformeMicrobiologiaSerializer(informe, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="validar")
    def validar(self, request, pk=None):
        InformeValidarSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            informe = aplicar_validar_informe_final(
                int(pk),
                actor=request.user,
                view="InformeMicrobiologiaViewSet.validar",
            )
        except InformeMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            InformeMicrobiologiaSerializer(informe, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="anular")
    def anular(self, request, pk=None):
        ser = InformeAnularSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            informe = aplicar_anular_informe(
                int(pk),
                actor=request.user,
                view="InformeMicrobiologiaViewSet.anular",
                motivo=ser.validated_data["motivo"],
            )
        except InformeMicrobiologia.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except MicrobiologiaAccionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            InformeMicrobiologiaSerializer(informe, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Frases rápidas LabWin (NEMOTEC / NEMOESPE)
# ---------------------------------------------------------------------------


class FraseRapidaMicrobiologiaViewSet(viewsets.ModelViewSet):
    """Catálogo de frases rápidas (NEMOTEC). Lectura amplia; escritura operadores LIMS."""

    queryset = FraseRapidaMicrobiologia.objects.all().order_by("abreviatura")
    serializer_class = FraseRapidaMicrobiologiaSerializer
    permission_classes = [LimsMicrobiologiaCatalogPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["abreviatura", "texto", "categoria", "texto_original"]
    ordering_fields = ["abreviatura", "categoria", "created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, serializer):
        instance = serializer.save()
        log_create(
            actor=getattr(self.request, "user", None),
            entity=instance,
            module="laboratorio",
            metadata={
                "accion": "crear_frase_rapida_micro",
                "frase_id": instance.pk,
                "abreviatura": instance.abreviatura,
                "view": "FraseRapidaMicrobiologiaViewSet.create",
            },
        )

    def perform_update(self, serializer):
        before = safe_model_snapshot(serializer.instance)
        instance = serializer.save(editado_manualmente=True)
        log_update(
            actor=getattr(self.request, "user", None),
            entity=instance,
            before=before,
            module="laboratorio",
            metadata={
                "accion": "actualizar_frase_rapida_micro",
                "frase_id": instance.pk,
                "abreviatura": instance.abreviatura,
                "activo_nuevo": instance.activo,
                "view": "FraseRapidaMicrobiologiaViewSet.partial_update",
            },
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "No se permite eliminar frases; desactive con activo=false."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class FraseRapidaAsociacionAnalisisViewSet(viewsets.ModelViewSet):
    """Asociaciones NEMOESPE (análisis LabWin + posición + nemotécnico)."""

    queryset = FraseRapidaAsociacionAnalisis.objects.select_related("frase", "tipo_examen").all()
    serializer_class = FraseRapidaAsociacionAnalisisSerializer
    permission_classes = [LimsMicrobiologiaCatalogPermission]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["analisis_abrev_labwin", "nemotec_abrev"]
    ordering_fields = ["analisis_abrev_labwin", "posicion", "created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "No se permite eliminar asociaciones NEMOESPE."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )
