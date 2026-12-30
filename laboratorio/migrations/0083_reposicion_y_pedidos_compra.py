"""Reposición por proveedor y pedidos de compra del inventario.

Solo agrega: la columna `seguridad_dias` en productos (con DEFAULT en la BD, así el
backend anterior puede seguir insertando productos) y tres tablas nuevas (proveedores,
pedidos y sus líneas). No modifica ni borra datos existentes. Revertirla elimina la
columna y las tablas nuevas.
"""
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("laboratorio", "0082_db_default_determinaciones"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="insumolab",
            name="seguridad_dias",
            field=models.PositiveIntegerField(
                default=7,
                db_default=7,
                help_text="Días de stock de seguridad que se suman a la demora del proveedor.",
            ),
        ),
        migrations.CreateModel(
            name="ProveedorInventario",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("nombre", models.CharField(max_length=120)),
                (
                    "nombre_normalizado",
                    models.CharField(
                        help_text="Nombre sin espacios sobrantes ni distinción de mayúsculas.",
                        max_length=120,
                        unique=True,
                    ),
                ),
                (
                    "demora_dias",
                    models.PositiveIntegerField(
                        default=7, help_text="Días desde que se pide hasta que llega."
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "actualizado_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="proveedores_inventario_lab",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Proveedor de inventario",
                "verbose_name_plural": "Proveedores de inventario",
                "ordering": ["nombre_normalizado"],
            },
        ),
        migrations.CreateModel(
            name="PedidoCompra",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("numero", models.CharField(blank=True, max_length=20, null=True, unique=True)),
                (
                    "proveedor_nombre",
                    models.CharField(
                        help_text="Nombre del proveedor al registrar el pedido.", max_length=120
                    ),
                ),
                (
                    "estado",
                    models.CharField(
                        choices=[
                            ("PENDIENTE", "Pendiente"),
                            ("RECIBIDO", "Recibido"),
                            ("ANULADO", "Anulado"),
                        ],
                        db_index=True,
                        default="PENDIENTE",
                        max_length=20,
                    ),
                ),
                ("observaciones", models.CharField(blank=True, default="", max_length=255)),
                (
                    "clave_idempotencia",
                    models.CharField(
                        blank=True,
                        help_text="Clave del cliente: reenviar el mismo pedido no lo duplica.",
                        max_length=64,
                        null=True,
                        unique=True,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("recibido_at", models.DateTimeField(blank=True, null=True)),
                ("anulado_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "anulado_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="pedidos_compra_lab_anulados",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "creado_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="pedidos_compra_lab_creados",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proveedor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pedidos",
                        to="laboratorio.proveedorinventario",
                    ),
                ),
                (
                    "recibido_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="pedidos_compra_lab_recibidos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Pedido de compra de laboratorio",
                "verbose_name_plural": "Pedidos de compra de laboratorio",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="PedidoCompraLinea",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("tipo", models.CharField(max_length=20)),
                ("codigo", models.CharField(max_length=40)),
                ("ref_comercial", models.CharField(blank=True, default="", max_length=80)),
                ("nombre", models.CharField(max_length=200)),
                ("unidad", models.CharField(max_length=40)),
                ("determinaciones_por_envase", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "cantidad",
                    models.PositiveIntegerField(
                        help_text="Unidades de compra (envases).",
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "cantidad_sugerida",
                    models.PositiveIntegerField(
                        blank=True, help_text="Lo que sugería el sistema al pedir.", null=True
                    ),
                ),
                ("codigo_lote", models.CharField(blank=True, default="", max_length=80)),
                ("fecha_vencimiento", models.DateField(blank=True, null=True)),
                (
                    "insumo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lineas_pedido",
                        to="laboratorio.insumolab",
                    ),
                ),
                (
                    "lote",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lineas_pedido",
                        to="laboratorio.loteinsumo",
                    ),
                ),
                (
                    "movimiento",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="linea_pedido",
                        to="laboratorio.movimientostock",
                    ),
                ),
                (
                    "pedido",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lineas",
                        to="laboratorio.pedidocompra",
                    ),
                ),
            ],
            options={
                "verbose_name": "Línea de pedido de compra",
                "verbose_name_plural": "Líneas de pedido de compra",
                "ordering": ["pedido_id", "id"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("pedido", "insumo"), name="uniq_linea_pedido_insumo"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("cantidad__gte", 1)),
                        name="linea_pedido_cantidad_positiva",
                    ),
                ],
            },
        ),
    ]
