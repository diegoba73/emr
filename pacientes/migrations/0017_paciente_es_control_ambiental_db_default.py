from django.db import migrations, models


class Migration(migrations.Migration):
    """Default de BD para que un backend anterior (que omite la columna) siga creando personas."""

    dependencies = [
        ("pacientes", "0016_paciente_es_control_ambiental"),
    ]

    operations = [
        migrations.AlterField(
            model_name="paciente",
            name="es_control_ambiental",
            field=models.BooleanField(
                db_default=False,
                db_index=True,
                default=False,
                help_text="Ficha que no es una persona (p. ej. UCO 4 / BOX) usada para pedir cultivos ambientales. Admite números en el nombre y no exige DNI real ni fecha de nacimiento.",
                verbose_name="Control ambiental",
            ),
        ),
    ]
