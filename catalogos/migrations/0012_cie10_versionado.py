from django.db import migrations, models


def impedir_reversa_con_ediciones(apps, schema_editor):
    """El esquema anterior no admite dos fichas con el mismo código."""
    Edicion = apps.get_model('catalogos', 'EdicionCIE10')
    Diagnostico = apps.get_model('catalogos', 'DiagnosticoCIE10')
    if Edicion.objects.exists() or Diagnostico.objects.exclude(version='').exists():
        raise RuntimeError(
            'No se puede deshacer catalogos.0012: ya hay una edición CIE-10 registrada. '
            'Para volver al catálogo anterior usar '
            '"actualizar_cie10_es2026 --revertir"; el esquema queda en su lugar.'
        )


class Migration(migrations.Migration):
    """Solo esquema del catálogo: no modifica filas ni tablas clínicas."""

    dependencies = [
        ('catalogos', '0011_cirugia_catalogo_jerarquico'),
    ]

    operations = [
        migrations.AddField(
            model_name='diagnosticocie10',
            name='version',
            field=models.CharField(
                blank=True,
                default='',
                editable=False,
                help_text='Edición que incorporó la ficha. Vacío: catálogo anterior al versionado.',
                max_length=20,
                verbose_name='Edición',
            ),
        ),
        migrations.AlterField(
            model_name='diagnosticocie10',
            name='codigo',
            field=models.CharField(max_length=10, verbose_name='Código CIE-10'),
        ),
        migrations.AddConstraint(
            model_name='diagnosticocie10',
            constraint=models.UniqueConstraint(
                fields=('codigo', 'version'), name='cie10_codigo_version_uniq'
            ),
        ),
        migrations.AddConstraint(
            model_name='diagnosticocie10',
            constraint=models.UniqueConstraint(
                condition=models.Q(('activo', True)),
                fields=('codigo',),
                name='cie10_codigo_activo_uniq',
            ),
        ),
        migrations.CreateModel(
            name='EdicionCIE10',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('version', models.CharField(max_length=20, unique=True, verbose_name='Edición')),
                ('version_base', models.CharField(max_length=20, verbose_name='Edición base')),
                ('estado', models.CharField(
                    choices=[('APLICADA', 'Aplicada'), ('REVERTIDA', 'Revertida')],
                    max_length=10,
                    verbose_name='Estado',
                )),
                ('fuente_url', models.URLField(max_length=500, verbose_name='Fuente')),
                ('fuente_version', models.CharField(max_length=20, verbose_name='Versión del documento')),
                ('fuente_fecha', models.DateField(verbose_name='Fecha del documento')),
                ('hoja', models.CharField(max_length=100, verbose_name='Hoja')),
                ('archivo_sha256', models.CharField(max_length=64, verbose_name='SHA-256 del archivo')),
                ('base_sha256', models.CharField(max_length=64, verbose_name='SHA-256 del archivo base')),
                ('huella_base', models.CharField(max_length=64, verbose_name='Huella del catálogo base')),
                ('huella_final', models.CharField(max_length=64, verbose_name='Huella del catálogo final')),
                ('balance', models.JSONField(verbose_name='Balance')),
                ('historial', models.JSONField(default=list, verbose_name='Historial')),
                ('aplicada_en', models.DateTimeField(verbose_name='Última aplicación')),
                ('revertida_en', models.DateTimeField(blank=True, null=True, verbose_name='Última reversión')),
            ],
            options={
                'verbose_name': 'Edición CIE-10',
                'verbose_name_plural': 'Ediciones CIE-10',
                'ordering': ['-aplicada_en'],
            },
        ),
        # Última operación: al deshacer es la primera en ejecutarse.
        migrations.RunPython(migrations.RunPython.noop, impedir_reversa_con_ediciones),
    ]
