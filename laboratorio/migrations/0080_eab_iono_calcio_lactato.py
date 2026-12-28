# EAB arterial/venoso: ionograma, calcio iónico y lactato pasan a ser componentes del panel.

from django.db import migrations

PANELES = ("PAN_EAB_ART", "PAN_EAB_VEN")
CODIGOS = ("NA", "K", "CL", "CA_ION", "LACT")


def agregar(apps, schema_editor):
    PanelExamen = apps.get_model("laboratorio", "PanelExamen")
    TipoExamen = apps.get_model("laboratorio", "TipoExamen")
    tipos = list(TipoExamen.objects.filter(codigo__in=CODIGOS))
    for panel in PanelExamen.objects.filter(codigo__in=PANELES):
        panel.tipos_examen.add(*tipos)


def quitar(apps, schema_editor):
    PanelExamen = apps.get_model("laboratorio", "PanelExamen")
    TipoExamen = apps.get_model("laboratorio", "TipoExamen")
    tipos = list(TipoExamen.objects.filter(codigo__in=CODIGOS))
    for panel in PanelExamen.objects.filter(codigo__in=PANELES):
        panel.tipos_examen.remove(*tipos)


class Migration(migrations.Migration):

    dependencies = [
        ("laboratorio", "0079_fge_talla_ckid_u25"),
    ]

    operations = [
        migrations.RunPython(agregar, quitar),
    ]
