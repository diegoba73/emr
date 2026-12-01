from django.db import migrations, models

import medicos.validators


class Migration(migrations.Migration):

    dependencies = [
        ('medicos', '0013_licenciamedico'),
    ]

    operations = [
        migrations.AddField(
            model_name='medico',
            name='firma',
            field=models.ImageField(
                blank=True,
                help_text='Imagen de firma/sello del médico (jpg, png o webp, máx. 2 MB).',
                null=True,
                upload_to='medicos/firmas/%Y/%m/',
                validators=[
                    medicos.validators.validar_tamanio_firma,
                    medicos.validators.validar_extension_firma,
                ],
                verbose_name='Firma digital',
            ),
        ),
    ]
