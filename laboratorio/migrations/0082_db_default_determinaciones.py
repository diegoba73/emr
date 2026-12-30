"""DEFAULT en la BD para las dos columnas NOT NULL de 0081.

0081 ya puede estar aplicada (sin DEFAULT): esta migración lo agrega también al
actualizar esa base. Solo cambia el esquema (ALTER COLUMN ... SET DEFAULT); no toca datos.

Con el DEFAULT, un backend anterior que no conoce `determinaciones_usadas` ni
`en_determinaciones` puede seguir insertando lotes y movimientos. 0081 y 0082 deben
aplicarse juntas, sin escritores viejos entre ambas. Revertir 0082 quita los DEFAULT.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("laboratorio", "0081_determinaciones_por_envase"),
    ]

    operations = [
        migrations.AlterField(
            model_name="loteinsumo",
            name="determinaciones_usadas",
            field=models.PositiveIntegerField(
                default=0,
                db_default=0,
                help_text=(
                    "Determinaciones ya consumidas del envase abierto. Solo aplica si el "
                    "producto tiene determinaciones_por_envase; el envase abierto sigue "
                    "contando en cantidad hasta agotarse."
                ),
            ),
        ),
        migrations.AlterField(
            model_name="movimientostock",
            name="en_determinaciones",
            field=models.BooleanField(
                default=False,
                db_default=False,
                help_text="True si cantidad está en determinaciones y no en unidades de stock.",
            ),
        ),
    ]
