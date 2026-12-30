"""Inventario de insumos de laboratorio (tubos, reactivos, medios)."""
from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

# Defaults de reposición: demora del proveedor + seguridad del producto = 14 días.
DEMORA_DIAS_DEFAULT = 7
SEGURIDAD_DIAS_DEFAULT = 7


def proveedor_display(nombre) -> str:
    """Nombre del proveedor sin espacios sobrantes (se conserva el caso)."""
    return " ".join(str(nombre or "").split())


def normalizar_proveedor(nombre) -> str:
    """Clave del proveedor: espacios colapsados y sin distinguir mayúsculas."""
    return proveedor_display(nombre).casefold()


class InsumoLab(models.Model):
    class Tipo(models.TextChoices):
        REACTIVO = "REACTIVO", "Reactivo"
        TUBO = "TUBO", "Tubo / contenedor"
        MEDIO = "MEDIO", "Medio de cultivo"
        OTRO = "OTRO", "Otro"

    class Composicion(models.TextChoices):
        SOLO_A = "SOLO_A", "Solo A"
        A_B = "A_B", "A + B (mismo cartucho)"
        OTRO = "OTRO", "Otro"

    class CanalAnalizador(models.TextChoices):
        DEDICADO = "DEDICADO", "Línea dedicada"
        ABIERTO = "ABIERTO", "Línea abierta"

    tipo = models.CharField(max_length=20, choices=Tipo.choices, default=Tipo.OTRO)
    nombre = models.CharField(max_length=200)
    codigo = models.CharField(max_length=40, unique=True)
    tipo_contenedor = models.ForeignKey(
        "laboratorio.TipoContenedor",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="insumos",
    )
    medio_cultivo = models.ForeignKey(
        "laboratorio.MedioCultivo",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="insumos",
    )
    equipo = models.ForeignKey(
        "laboratorio.EquipoAnalizador",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="insumos",
        help_text="Equipo asociado (ej. CM260) para filtros de stock.",
    )
    unidad = models.CharField(
        max_length=40,
        default="u",
        help_text="Unidad en la que contás el stock: cartucho, ml, test, etc.",
    )
    stock_min = models.PositiveIntegerField(default=0)
    proveedor = models.CharField(max_length=120, blank=True, default="")
    ref_comercial = models.CharField(
        max_length=80,
        blank=True,
        default="",
        db_index=True,
        verbose_name="REF comercial",
        help_text=(
            "Referencia del fabricante (ej. Wiener 1008149, Finecare W216). "
            "Independiente del código interno SKU. Opcional; vacío en registros legacy."
        ),
    )
    # Presentación de compra (opcional): caja con N envases de X ml.
    unidades_por_caja = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Cuántos cartuchos/envases trae una caja al comprar (ej. 10).",
    )
    volumen_por_unidad = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        help_text="Volumen de cada cartucho/pack en ml (ej. 40). Packs hematología/EC90.",
    )
    determinaciones_por_envase = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "Cuántas determinaciones rinde cada envase (ej. 200). Si está cargado, "
            "cada resultado descuenta determinaciones y no envases enteros."
        ),
    )
    composicion = models.CharField(
        max_length=20,
        choices=Composicion.choices,
        blank=True,
        default="",
        help_text="Informativo: cartucho solo A o A+B juntos (no duplica stock).",
    )
    canal_analizador = models.CharField(
        max_length=20,
        choices=CanalAnalizador.choices,
        blank=True,
        default="",
        help_text="Línea del analizador si aplica (dedicada / abierta).",
    )
    # db_default (migración 0083): el backend anterior inserta productos sin esta columna.
    seguridad_dias = models.PositiveIntegerField(
        default=SEGURIDAD_DIAS_DEFAULT,
        db_default=SEGURIDAD_DIAS_DEFAULT,
        help_text="Días de stock de seguridad que se suman a la demora del proveedor.",
    )
    activo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Insumo de laboratorio"
        verbose_name_plural = "Insumos de laboratorio"
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo} — {self.nombre}"

    @property
    def stock_actual(self) -> int:
        """Envases útiles: lotes activos no vencidos (vencen al terminar su fecha)."""
        hoy = timezone.localdate()
        return sum(
            lote.cantidad
            for lote in self.lotes.filter(activo=True)
            if lote.fecha_vencimiento is None or lote.fecha_vencimiento >= hoy
        )


class LoteInsumo(models.Model):
    insumo = models.ForeignKey(InsumoLab, on_delete=models.CASCADE, related_name="lotes")
    codigo_lote = models.CharField(max_length=80)
    cantidad = models.PositiveIntegerField(default=0)
    # db_default (migración 0082): el código previo a 0081 inserta lotes sin esta columna.
    determinaciones_usadas = models.PositiveIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "Determinaciones ya consumidas del envase abierto. Solo aplica si el "
            "producto tiene determinaciones_por_envase; el envase abierto sigue "
            "contando en cantidad hasta agotarse."
        ),
    )
    fecha_vencimiento = models.DateField(null=True, blank=True)
    ubicacion = models.CharField(max_length=120, blank=True, default="")
    activo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Lote de insumo"
        verbose_name_plural = "Lotes de insumos"
        ordering = ["fecha_vencimiento", "id"]
        unique_together = [("insumo", "codigo_lote")]

    def __str__(self):
        return f"{self.insumo.codigo}/{self.codigo_lote}"


class ConsumoInsumoExamen(models.Model):
    """Receta: cuánto de cada SKU físico consume una determinación."""

    tipo_examen = models.ForeignKey(
        "laboratorio.TipoExamen",
        on_delete=models.CASCADE,
        related_name="consumos_insumo",
    )
    insumo = models.ForeignKey(
        InsumoLab,
        on_delete=models.CASCADE,
        related_name="consumos_examen",
    )
    cantidad_por_determinacion = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        default=1,
        help_text=(
            "Cantidad restada por cada resultado cargado: determinaciones si el insumo "
            "tiene determinaciones_por_envase; si no, unidades del insumo."
        ),
    )
    rol = models.CharField(
        max_length=40,
        blank=True,
        default="",
        help_text="Etiqueta UI opcional (CARTUCHO, DILUYENTE, etc.).",
    )
    activo = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Consumo de insumo por examen"
        verbose_name_plural = "Consumos de insumos por examen"
        ordering = ["tipo_examen_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tipo_examen", "insumo"],
                name="uniq_consumo_insumo_examen",
            )
        ]

    def clean(self):
        super().clean()
        if self.cantidad_por_determinacion is not None and self.cantidad_por_determinacion <= 0:
            raise ValidationError(
                {
                    "cantidad_por_determinacion": (
                        "cantidad_por_determinacion debe ser mayor que 0."
                    )
                }
            )
        if self.insumo_id and self.insumo.tipo != InsumoLab.Tipo.REACTIVO:
            raise ValidationError(
                {
                    "insumo": (
                        "Solo se pueden vincular insumos de tipo REACTIVO "
                        "al consumo por examen."
                    )
                }
            )

    def __str__(self):
        return (
            f"{self.tipo_examen_id}→{self.insumo_id} "
            f"x{self.cantidad_por_determinacion}"
        )


class MovimientoStock(models.Model):
    class Tipo(models.TextChoices):
        INGRESO = "INGRESO", "Ingreso"
        EGRESO = "EGRESO", "Egreso"
        AJUSTE = "AJUSTE", "Ajuste"
        DESCARTE = "DESCARTE", "Descarte"

    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    lote = models.ForeignKey(LoteInsumo, on_delete=models.PROTECT, related_name="movimientos")
    cantidad = models.PositiveIntegerField()
    # db_default (migración 0082): el código previo a 0081 inserta movimientos sin esta columna.
    en_determinaciones = models.BooleanField(
        default=False,
        db_default=False,
        help_text="True si cantidad está en determinaciones y no en unidades de stock.",
    )
    motivo = models.CharField(max_length=255, blank=True, default="")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movimientos_stock_lab",
    )
    muestra_id = models.IntegerField(null=True, blank=True)
    siembra_id = models.IntegerField(null=True, blank=True)
    resultado_id = models.IntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text="ResultadoExamen que originó el egreso (idempotencia).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Movimiento de stock"
        verbose_name_plural = "Movimientos de stock"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tipo} {self.cantidad} lote={self.lote_id}"


class ProveedorInventario(models.Model):
    """Demora de entrega por proveedor (los productos lo referencian por nombre)."""

    nombre = models.CharField(max_length=120)
    nombre_normalizado = models.CharField(
        max_length=120,
        unique=True,
        help_text="Nombre sin espacios sobrantes ni distinción de mayúsculas.",
    )
    demora_dias = models.PositiveIntegerField(
        default=DEMORA_DIAS_DEFAULT,
        help_text="Días desde que se pide hasta que llega.",
    )
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="proveedores_inventario_lab",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Proveedor de inventario"
        verbose_name_plural = "Proveedores de inventario"
        ordering = ["nombre_normalizado"]

    def save(self, *args, **kwargs):
        self.nombre = proveedor_display(self.nombre)
        self.nombre_normalizado = normalizar_proveedor(self.nombre)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre


class PedidoCompra(models.Model):
    """Orden de compra a un proveedor. Se registra y se descarga; no se envía."""

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        RECIBIDO = "RECIBIDO", "Recibido"
        ANULADO = "ANULADO", "Anulado"

    numero = models.CharField(max_length=20, unique=True, null=True, blank=True)
    proveedor = models.ForeignKey(
        ProveedorInventario, on_delete=models.PROTECT, related_name="pedidos"
    )
    proveedor_nombre = models.CharField(
        max_length=120, help_text="Nombre del proveedor al registrar el pedido."
    )
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True
    )
    observaciones = models.CharField(max_length=255, blank=True, default="")
    clave_idempotencia = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        help_text="Clave del cliente: reenviar el mismo pedido no lo duplica.",
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pedidos_compra_lab_creados",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    recibido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pedidos_compra_lab_recibidos",
    )
    recibido_at = models.DateTimeField(null=True, blank=True)
    anulado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pedidos_compra_lab_anulados",
    )
    anulado_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pedido de compra de laboratorio"
        verbose_name_plural = "Pedidos de compra de laboratorio"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.numero or f"Pedido {self.pk}"


class PedidoCompraLinea(models.Model):
    """Producto pedido (copia de sus datos al pedir) y su recepción por lote."""

    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name="lineas")
    insumo = models.ForeignKey(
        InsumoLab, on_delete=models.PROTECT, related_name="lineas_pedido"
    )
    tipo = models.CharField(max_length=20)
    codigo = models.CharField(max_length=40)
    ref_comercial = models.CharField(max_length=80, blank=True, default="")
    nombre = models.CharField(max_length=200)
    unidad = models.CharField(max_length=40)
    determinaciones_por_envase = models.PositiveIntegerField(null=True, blank=True)
    cantidad = models.PositiveIntegerField(
        validators=[MinValueValidator(1)], help_text="Unidades de compra (envases)."
    )
    cantidad_sugerida = models.PositiveIntegerField(
        null=True, blank=True, help_text="Lo que sugería el sistema al pedir."
    )
    codigo_lote = models.CharField(max_length=80, blank=True, default="")
    fecha_vencimiento = models.DateField(null=True, blank=True)
    lote = models.ForeignKey(
        LoteInsumo,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="lineas_pedido",
    )
    movimiento = models.OneToOneField(
        MovimientoStock,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="linea_pedido",
    )

    class Meta:
        verbose_name = "Línea de pedido de compra"
        verbose_name_plural = "Líneas de pedido de compra"
        ordering = ["pedido_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["pedido", "insumo"], name="uniq_linea_pedido_insumo"
            ),
            models.CheckConstraint(
                condition=models.Q(cantidad__gte=1), name="linea_pedido_cantidad_positiva"
            ),
        ]

    def __str__(self):
        return f"{self.pedido_id}: {self.codigo} x{self.cantidad}"
