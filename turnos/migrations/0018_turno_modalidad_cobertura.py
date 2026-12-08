from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('turnos', '0017_turno_reprogramaciones_paciente'),
    ]

    operations = [
        migrations.AddField(
            model_name='turno',
            name='modalidad_cobertura',
            field=models.CharField(
                blank=True,
                choices=[('PARTICULAR', 'Particular'), ('OBRA_SOCIAL', 'Obra social')],
                default='',
                help_text='Cómo se atiende el turno: particular u obra social.',
                max_length=20,
                verbose_name='Modalidad de cobertura',
            ),
        ),
    ]
