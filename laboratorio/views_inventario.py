"""ViewSets inventario LIMS."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import F, Prefetch
from django.http import HttpResponse
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.permissions import LimsInventarioPermission
from laboratorio.destroy_protected import ProtectedDestroyMixin
from laboratorio.inventario_pedidos import (
    PedidoConflicto,
    anular_pedido,
    crear_pedido,
    excel_pedido,
    guardar_demora_proveedor,
    nombre_archivo_excel,
    recibir_pedido,
)
from laboratorio.inventario_service import alertas, bloquear_lotes_insumo, registrar_ingreso
from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
    normalizar_proveedor,
)
from laboratorio.serializers_inventario import (
    ConsumoInsumoExamenSerializer,
    InsumoLabSerializer,
    LoteInsumoSerializer,
    MovimientoStockSerializer,
    PedidoCompraSerializer,
    ProveedorInventarioSerializer,
)

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _validacion_drf(exc: DjangoValidationError) -> ValidationError:
    detalle = exc.message_dict if hasattr(exc, "error_dict") else {"detail": exc.messages}
    return ValidationError(detalle)


_METODOS_EDICION = ("PUT", "PATCH")


def _pk_entero(valor) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _bloquear_insumos(*ids) -> None:
    """Bloquea productos por id ascendente (ids inválidos los rechaza luego el serializer)."""
    pks = sorted({pk for pk in map(_pk_entero, ids) if pk is not None})
    if pks:
        list(InsumoLab.objects.select_for_update().filter(pk__in=pks).order_by("pk"))


class InsumoLabViewSet(ProtectedDestroyMixin, viewsets.ModelViewSet):
    queryset = InsumoLab.objects.select_related(
        "tipo_contenedor", "medio_cultivo", "equipo"
    ).all()
    serializer_class = InsumoLabSerializer
    permission_classes = [LimsInventarioPermission]
    filterset_fields = [
        "tipo",
        "activo",
        "tipo_contenedor",
        "medio_cultivo",
        "canal_analizador",
        "composicion",
        "equipo",
    ]
    search_fields = ["codigo", "nombre", "proveedor", "ref_comercial"]
    ordering = ["codigo"]

    def get_queryset(self):
        qs = super().get_queryset()
        canal = self.request.query_params.get("canal")
        if canal:
            qs = qs.filter(canal_analizador=canal)
        if self.request.method in _METODOS_EDICION:
            qs = qs.select_for_update(of=("self",))
        return qs

    def update(self, request, *args, **kwargs):
        # El cambio de rendimiento o unidad se valida contra los envases abiertos: se
        # bloquean los lotes (orden FEFO, igual que los egresos) antes de validar.
        with transaction.atomic():
            insumo = self.get_object()
            bloquear_lotes_insumo(insumo.pk)
            return super().update(request, *args, **kwargs)

    @action(detail=False, methods=["get"])
    def alertas(self, request):
        return Response(alertas())


class LoteInsumoViewSet(ProtectedDestroyMixin, viewsets.ModelViewSet):
    queryset = LoteInsumo.objects.select_related("insumo").all()
    serializer_class = LoteInsumoSerializer
    permission_classes = [LimsInventarioPermission]
    filterset_fields = ["insumo", "activo"]
    ordering = ["fecha_vencimiento", "id"]

    def get_queryset(self):
        qs = super().get_queryset()
        insumo_id = self.request.query_params.get("insumo_id")
        if insumo_id:
            qs = qs.filter(insumo_id=insumo_id)
        canal = self.request.query_params.get("canal")
        if canal:
            qs = qs.filter(insumo__canal_analizador=canal)
        if self.request.method in _METODOS_EDICION:
            qs = qs.select_for_update(of=("self",))
        return qs

    def create(self, request, *args, **kwargs):
        # Producto destino bloqueado antes de validar: un cambio de rendimiento concurrente
        # espera (o se espera) y la validación lee el rendimiento ya confirmado.
        with transaction.atomic():
            _bloquear_insumos(request.data.get("insumo"))
            return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        # Orden de bloqueo producto → lote (el mismo del cambio de rendimiento): primero el
        # producto actual y el destino, después el lote. Un egreso concurrente espera o se
        # detecta (409 por stock leído desactualizado).
        with transaction.atomic():
            lote_id = _pk_entero(self.kwargs.get(self.lookup_url_kwarg or self.lookup_field))
            insumo_actual = (
                LoteInsumo.objects.filter(pk=lote_id).values_list("insumo_id", flat=True).first()
                if lote_id is not None
                else None
            )
            _bloquear_insumos(insumo_actual, request.data.get("insumo"))
            lote = self.get_object()
            if lote.insumo_id != insumo_actual:
                return Response(
                    {"detail": "El lote cambió de producto mientras lo editabas. Volvé a abrirlo."},
                    status=status.HTTP_409_CONFLICT,
                )
            return super().update(request, *args, **kwargs)


class MovimientoStockViewSet(viewsets.ModelViewSet):
    queryset = MovimientoStock.objects.select_related("lote", "lote__insumo").all()
    serializer_class = MovimientoStockSerializer
    permission_classes = [LimsInventarioPermission]
    http_method_names = ["get", "post", "head", "options"]
    ordering = ["-created_at"]

    def get_queryset(self):
        qs = super().get_queryset()
        lote_id = self.request.query_params.get("lote_id")
        insumo_id = self.request.query_params.get("insumo_id")
        canal = self.request.query_params.get("canal")
        if lote_id:
            qs = qs.filter(lote_id=lote_id)
        if insumo_id:
            qs = qs.filter(lote__insumo_id=insumo_id)
        if canal:
            qs = qs.filter(lote__insumo__canal_analizador=canal)
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        lote_id = data.get("lote_id") or data.get("lote")
        tipo = data.get("tipo")
        cantidad = int(data.get("cantidad") or 0)
        motivo = data.get("motivo") or ""
        # El bloqueo solo vale dentro de la transacción: fuera de ella no frena egresos.
        with transaction.atomic():
            try:
                lote = LoteInsumo.objects.select_for_update().get(pk=lote_id)
            except LoteInsumo.DoesNotExist:
                return Response(
                    {"detail": "Lote no encontrado."}, status=status.HTTP_404_NOT_FOUND
                )
            if tipo == MovimientoStock.Tipo.INGRESO:
                mov = registrar_ingreso(lote=lote, cantidad=cantidad, user=request.user, motivo=motivo)
            elif tipo in (MovimientoStock.Tipo.AJUSTE, MovimientoStock.Tipo.DESCARTE):
                if cantidad <= 0:
                    return Response({"detail": "Cantidad inválida."}, status=400)
                if lote.cantidad < cantidad and tipo == MovimientoStock.Tipo.DESCARTE:
                    return Response({"detail": "Stock insuficiente."}, status=400)
                if tipo == MovimientoStock.Tipo.DESCARTE:
                    LoteInsumo.objects.filter(pk=lote.pk).update(cantidad=F("cantidad") - cantidad)
                else:
                    LoteInsumo.objects.filter(pk=lote.pk).update(cantidad=cantidad)
                lote.refresh_from_db()
                if lote.cantidad == 0 and lote.determinaciones_usadas:
                    lote.determinaciones_usadas = 0
                    lote.save(update_fields=["determinaciones_usadas", "updated_at"])
                mov = MovimientoStock.objects.create(
                    tipo=tipo,
                    lote=lote,
                    cantidad=cantidad,
                    motivo=motivo or tipo,
                    usuario=request.user,
                )
            else:
                return Response(
                    {"detail": "Use INGRESO, AJUSTE o DESCARTE (EGRESO es operativo)."},
                    status=400,
                )
        return Response(MovimientoStockSerializer(mov).data, status=status.HTTP_201_CREATED)


class ConsumoInsumoExamenViewSet(ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Recetas examen → insumos (0..N SKUs físicos)."""

    queryset = ConsumoInsumoExamen.objects.select_related(
        "tipo_examen",
        "tipo_examen__equipo_analizador",
        "insumo",
        "insumo__equipo",
    ).all()
    serializer_class = ConsumoInsumoExamenSerializer
    permission_classes = [LimsInventarioPermission]
    filterset_fields = ["tipo_examen", "insumo", "activo"]
    ordering = ["tipo_examen_id", "id"]

    def get_queryset(self):
        qs = super().get_queryset()
        tipo_examen = self.request.query_params.get("tipo_examen_id") or self.request.query_params.get(
            "tipo_examen"
        )
        insumo = self.request.query_params.get("insumo_id") or self.request.query_params.get("insumo")
        equipo = self.request.query_params.get("equipo") or self.request.query_params.get(
            "equipo_codigo"
        )
        if tipo_examen:
            qs = qs.filter(tipo_examen_id=tipo_examen)
        if insumo:
            qs = qs.filter(insumo_id=insumo)
        if equipo:
            qs = qs.filter(tipo_examen__equipo_analizador__codigo__iexact=equipo)
        return qs


class ProveedorInventarioViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Demora de entrega por proveedor. POST crea o actualiza por nombre normalizado."""

    queryset = ProveedorInventario.objects.all()
    serializer_class = ProveedorInventarioSerializer
    permission_classes = [LimsInventarioPermission]
    http_method_names = ["get", "post", "patch", "head", "options"]
    ordering = ["nombre_normalizado"]

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            obj, creado = guardar_demora_proveedor(
                nombre=ser.validated_data["nombre"],
                demora_dias=ser.validated_data["demora_dias"],
                user=request.user,
            )
        except DjangoValidationError as exc:
            raise _validacion_drf(exc)
        return Response(
            self.get_serializer(obj).data,
            status=status.HTTP_201_CREATED if creado else status.HTTP_200_OK,
        )

    def perform_update(self, serializer):
        serializer.save(actualizado_por=self.request.user)

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            return super().update(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.method == "PATCH":
            qs = qs.select_for_update()
        return qs


class PedidoCompraViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Pedidos de compra: registrar, descargar Excel, recibir por lote o anular.

    Sin edición ni borrado: el pedido es trazabilidad (quién, cuándo, qué se pidió).
    """

    serializer_class = PedidoCompraSerializer
    permission_classes = [LimsInventarioPermission]
    http_method_names = ["get", "post", "head", "options"]
    ordering = ["-created_at", "-id"]

    def get_queryset(self):
        qs = PedidoCompra.objects.select_related(
            "proveedor", "creado_por", "recibido_por", "anulado_por"
        ).prefetch_related(
            Prefetch("lineas", queryset=PedidoCompraLinea.objects.select_related("lote"))
        )
        estado = (self.request.query_params.get("estado") or "").strip()
        if estado:
            estados = [e.strip().upper() for e in estado.split(",") if e.strip()]
            qs = qs.filter(estado__in=estados)
        proveedor = self.request.query_params.get("proveedor")
        if proveedor:
            qs = qs.filter(proveedor__nombre_normalizado=normalizar_proveedor(proveedor))
        insumo = self.request.query_params.get("insumo_id")
        if insumo and str(insumo).isdigit():
            qs = qs.filter(lineas__insumo_id=int(insumo)).distinct()
        return qs

    def _respuesta(self, pedido, codigo=status.HTTP_200_OK):
        pedido = self.get_queryset().get(pk=pedido.pk)
        return Response(self.get_serializer(pedido).data, status=codigo)

    def _ejecutar(self, fn, **kwargs):
        try:
            return fn(**kwargs)
        except DjangoValidationError as exc:
            raise _validacion_drf(exc)
        except PedidoConflicto as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

    def create(self, request, *args, **kwargs):
        data = request.data
        out = self._ejecutar(
            crear_pedido,
            proveedor=data.get("proveedor"),
            lineas=data.get("lineas"),
            observaciones=data.get("observaciones") or "",
            clave_idempotencia=data.get("clave_idempotencia"),
            user=request.user,
        )
        if isinstance(out, Response):
            return out
        pedido, creado = out
        return self._respuesta(
            pedido, status.HTTP_201_CREATED if creado else status.HTTP_200_OK
        )

    @action(detail=True, methods=["post"])
    def recibir(self, request, pk=None):
        pedido = self.get_object()
        out = self._ejecutar(
            recibir_pedido,
            pedido_id=pedido.pk,
            lineas=request.data.get("lineas"),
            user=request.user,
        )
        return out if isinstance(out, Response) else self._respuesta(out)

    @action(detail=True, methods=["post"])
    def anular(self, request, pk=None):
        pedido = self.get_object()
        out = self._ejecutar(anular_pedido, pedido_id=pedido.pk, user=request.user)
        return out if isinstance(out, Response) else self._respuesta(out)

    @action(detail=True, methods=["get"])
    def excel(self, request, pk=None):
        pedido = self.get_object()
        resp = HttpResponse(excel_pedido(pedido), content_type=XLSX_CONTENT_TYPE)
        resp["Content-Disposition"] = f'attachment; filename="{nombre_archivo_excel(pedido)}"'
        resp["Cache-Control"] = "no-store"
        return resp
