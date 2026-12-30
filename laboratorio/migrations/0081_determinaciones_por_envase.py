"""Rendimiento por envase: el stock de reactivos descuenta por determinación.

Solo agrega columnas. Sin rendimiento cargado (NULL) el descuento no cambia.
"""
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("laboratorio", "0080_eab_iono_calcio_lactato"),
    ]

    operations = [
        migrations.AddField(
            model_name="insumolab",
            name="determinaciones_por_envase",
            field=models.PositiveIntegerField(
                blank=True,
                null=True,
                validators=[django.core.validators.MinValueValidator(1)],
                help_text=(
                    "Cuántas determinaciones rinde cada envase (ej. 200). Si está cargado, "
                    "cada resultado descuenta determinaciones y no envases enteros."
                ),
            ),
        ),
        migrations.AddField(
            model_name="loteinsumo",
            name="determinaciones_usadas",
            field=models.PositiveIntegerField(
                default=0,
                help_text=(
                    "Determinaciones ya consumidas del envase abierto. Solo aplica si el "
                    "producto tiene determinaciones_por_envase; el envase abierto sigue "
                    "contando en cantidad hasta agotarse."
                ),
            ),
        ),
        migrations.AddField(
            model_name="movimientostock",
            name="en_determinaciones",
            field=models.BooleanField(
                default=False,
                help_text="True si cantidad está en determinaciones y no en unidades de stock.",
            ),
        ),
        migrations.AlterField(
            model_name="consumoinsumoexamen",
            name="cantidad_por_determinacion",
            field=models.DecimalField(
                decimal_places=4,
                default=1,
                max_digits=12,
                help_text=(
                    "Cantidad restada por cada resultado cargado: determinaciones si el insumo "
                    "tiene determinaciones_por_envase; si no, unidades del insumo."
                ),
            ),
        ),
    ]
