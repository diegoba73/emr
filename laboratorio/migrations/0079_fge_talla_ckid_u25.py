# FGe: talla en orden, calculo_meta, catálogo TFG/TFG_U25 (CKiD U25 + CKD-EPI 2021)

from decimal import Decimal

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

from laboratorio.catalogo_entrada_default import ENTRADA_DEFAULTS_POR_CODIGO


def aplicar_catalogo_fge(apps, schema_editor):
    TipoExamen = apps.get_model("laboratorio", "TipoExamen")
    TipoMuestra = apps.get_model("laboratorio", "TipoMuestra")
    suero, _ = TipoMuestra.objects.get_or_create(
        codigo="SUERO",
        defaults={"nombre": "Suero", "color_tubo": "Rojo", "activo": True},
    )

    def upsert(codigo: str, defaults: dict):
        row = ENTRADA_DEFAULTS_POR_CODIGO.get(codigo)
        if row:
            modo, dec, mult, fmt = row
            defaults.setdefault("modo_entrada", modo)
            defaults.setdefault("ticket_decimales", dec)
            defaults.setdefault("multiplicador_clinico", Decimal(mult))
            defaults.setdefault("formato_informe_entrada", fmt or "")
        defaults.setdefault("requiere_muestra", False)
        defaults.setdefault("tipo_contenedor", None)
        defaults.setdefault("activo", True)
        defaults.setdefault("tipo_muestra_requerida", suero)
        defaults.setdefault("tipo_resultado", "NUMERICO")
        TipoExamen.objects.update_or_create(codigo=codigo, defaults=defaults)

    upsert(
        "TFG",
        {
            "nombre": "Filtrado glomerular estimado (FGe)",
            "abreviatura": "FGe",
            "unidad_default": "mL/min/1.73 m²",
            "metodo": "Calculado (CKD-EPI 2021 o CKiD U25 según edad a la extracción)",
            "rango_referencia_texto": "≥ 60 mL/min/1.73 m² (adultos)",
            "rango_min": Decimal("60"),
        },
    )
    upsert(
        "TFG_U25",
        {
            "nombre": "Filtrado glomerular estimado CKiD U25 (complementario)",
            "abreviatura": "FGe-U25",
            "unidad_default": "mL/min/1.73 m²",
            "metodo": "Calculado CKiD U25 (creatinina); complementario 18–25 años",
            "rango_referencia_texto": "",
            "rango_min": None,
            "rango_max": None,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("laboratorio", "0078_monto_debe_abonar"),
    ]

    operations = [
        migrations.AddField(
            model_name="solicitudexamen",
            name="talla_m",
            field=models.DecimalField(
                blank=True,
                decimal_places=3,
                help_text="Talla en metros usada para CKiD U25. Null si no aplica o no cargada.",
                max_digits=4,
                null=True,
                verbose_name="Talla (m)",
            ),
        ),
        migrations.AddField(
            model_name="solicitudexamen",
            name="talla_fecha",
            field=models.DateField(
                blank=True,
                help_text="Fecha de medición; no posterior a la extracción.",
                null=True,
                verbose_name="Fecha de la talla",
            ),
        ),
        migrations.AddField(
            model_name="solicitudexamen",
            name="talla_fuente",
            field=models.CharField(
                blank=True,
                choices=[
                    ("LAB", "Ingresada en laboratorio"),
                    ("SIGNOS_VITALES", "Signos vitales (confirmada)"),
                ],
                default="",
                max_length=24,
                verbose_name="Fuente de la talla",
            ),
        ),
        migrations.AddField(
            model_name="solicitudexamen",
            name="talla_confirmada_por",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="solicitudes_talla_confirmada",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Talla confirmada por",
            ),
        ),
        migrations.AddField(
            model_name="solicitudexamen",
            name="talla_confirmada_en",
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name="Talla confirmada en",
            ),
        ),
        migrations.AddField(
            model_name="resultadoexamen",
            name="calculo_meta",
            field=models.JSONField(
                blank=True,
                help_text=(
                    "Trazabilidad de parámetros calculados (FGe): ecuación, creatinina, "
                    "edad a extracción, sexo, talla, timestamp. No se altera tras validar."
                ),
                null=True,
                verbose_name="Meta del cálculo",
            ),
        ),
        migrations.RunPython(aplicar_catalogo_fge, migrations.RunPython.noop),
    ]
