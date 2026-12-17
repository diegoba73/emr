from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('movil', '0005_pagoreservaturno'),
    ]

    operations = [
        migrations.AlterField(
            model_name='recordatorioturno',
            name='tipo',
            field=models.CharField(
                choices=[
                    ('ASISTENCIA', 'Confirmar asistencia'),
                    ('ASISTENCIA_VISPERA', 'Confirmar asistencia (día anterior)'),
                    ('CONFIRMAR_TURNO', 'Confirmar turno'),
                    ('ESTOY_EN_SALA', 'Aviso estoy en sala (1 h)'),
                ],
                default='ASISTENCIA',
                max_length=20,
            ),
        ),
    ]
