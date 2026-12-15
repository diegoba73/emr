from datetime import date

from django.db import migrations


def seed_forward(apps, schema_editor):
    Novedad = apps.get_model('core', 'Novedad')
    if Novedad.objects.exists():
        return
    Novedad.objects.create(
        titulo='Novedades del sistema',
        cuerpo=(
            'Desde aquí verás avisos institucionales y cambios operativos. '
            'Los administradores pueden publicar o retirar novedades desde Administración → Novedades.'
        ),
        fecha=date(2026, 11, 22),
        activo=True,
        audiencia='all',
        orden=0,
    )


def seed_backward(apps, schema_editor):
    Novedad = apps.get_model('core', 'Novedad')
    Novedad.objects.filter(titulo='Novedades del sistema').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_novedades'),
    ]

    operations = [
        migrations.RunPython(seed_forward, seed_backward),
    ]
