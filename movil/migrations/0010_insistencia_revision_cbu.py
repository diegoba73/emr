"""TURNOS-M07b: tabla aditiva de control de insistencia a verificadores.

Crea ``InsistenciaRevisionCBU`` (una fila por retención; sin datos del paciente, CBU,
montos ni imágenes). No toca columnas ni filas existentes: las retenciones previas en
revisión empiezan a recibir insistencia recién cuando el comando periódico corre con
``MOBILE_PUSH_ENABLED`` activo.

Reversión en una copia/entorno de prueba: ``python manage.py migrate movil 0009`` (borra
SOLO esta tabla de control; retenciones, comprobantes e historial quedan intactos). En
producción: no revertir sin backup y confirmación explícita; perder la tabla solo
reinicia los plazos de insistencia (no libera ni descarta reservas).
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('movil', '0009_anticipacion_dias_habiles'),
    ]

    operations = [
        migrations.CreateModel(
            name='InsistenciaRevisionCBU',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('comprobante_version', models.PositiveSmallIntegerField(default=0)),
                ('ultimo_aviso_en', models.DateTimeField(blank=True, null=True)),
                ('ultimo_intento_en', models.DateTimeField(blank=True, db_index=True, null=True)),
                ('no_antes_de', models.DateTimeField(blank=True, null=True)),
                ('avisos', models.PositiveSmallIntegerField(default=0)),
                ('fallos', models.PositiveSmallIntegerField(default=0)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('retencion', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='insistencia',
                    to='movil.retencionturnocbu',
                )),
            ],
            options={
                'verbose_name': 'Insistencia de revisión (transferencia CBU)',
                'verbose_name_plural': 'Insistencias de revisión (transferencia CBU)',
            },
        ),
    ]
