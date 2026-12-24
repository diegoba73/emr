"""TURNOS-M06c: anticipación de la reserva CBU en días hábiles completos (aditiva).

Agrega ``ConfiguracionConsultaOnline.anticipacion_minima_dias_habiles`` (default y piso 2)
con restricción en la BD. No borra ni renombra columnas: la columna vieja
``anticipacion_minima_horas`` se CONSERVA con sus valores (queda como espejo informativo
para clientes viejos; ya no decide la reserva).

Techo técnico 3650 días hábiles (no es una regla de negocio): 3650 días hábiles
completos son ≈ 14 años calendario; el tope acota el cálculo de la fecha mínima para que
nunca desborde ``date`` ni recorra calendarios sin fin. Ningún plazo real se acerca.

Datos previos: cada configuración existente recibe el equivalente CONSERVADOR de su
anticipación en horas, ``min(3650, max(2, ceil(horas / 24)))`` días hábiles (24 h → 2,
72 h → 3, 2000 h → 84). Nunca toma 24 horas como 24 días. Dentro del techo no rebaja
una preferencia más restrictiva (N días hábiles completos siempre superan N × 24 h
corridas), lo que vale con garantía hasta 87 600 h (3650 × 24, ≈ 10 años).

Saturación de horarios heredados extremos: por encima de 87 600 h el valor queda en
3650 días hábiles. La equivalencia deja de ser exacta: hasta ≈ 14 años corridos sigue
siendo igual o más restrictiva, pero valores mayores (el campo viejo admitía hasta
2 147 483 647 h) se acotan a ≈ 14 años y NO se preservan literalmente. En la práctica
igual impiden reservar: la primera fecha permitida queda ≈ 14 años adelante. La columna
en horas conserva el valor original para consulta.

Reversión en una copia/entorno de prueba: ``python manage.py migrate movil 0008`` (quita
SOLO la columna nueva y su restricción; la columna en horas y todo lo demás quedan
intactos). En producción con configuraciones cargadas: no revertir sin backup y
confirmación explícita; si hiciera falta volver atrás, desplegar el código anterior
(que lee ``anticipacion_minima_horas``) antes de quitar la columna.
"""
import django.core.validators
from django.db import migrations, models

MIN_DIAS = 2
MAX_DIAS = 3650


def _dias_desde_horas(horas):
    h = max(int(horas or 0), 0)
    return min(max(-(-h // 24), MIN_DIAS), MAX_DIAS)


def copiar_preferencias(apps, schema_editor):
    Config = apps.get_model('movil', 'ConfiguracionConsultaOnline')
    for cfg in Config.objects.only('pk', 'anticipacion_minima_horas').iterator():
        dias = _dias_desde_horas(cfg.anticipacion_minima_horas)
        if dias != MIN_DIAS:
            Config.objects.filter(pk=cfg.pk).update(anticipacion_minima_dias_habiles=dias)


class Migration(migrations.Migration):

    dependencies = [
        ('movil', '0008_retencion_turno_cbu'),
    ]

    operations = [
        migrations.AddField(
            model_name='configuracionconsultaonline',
            name='anticipacion_minima_dias_habiles',
            field=models.PositiveIntegerField(
                default=2,
                validators=[
                    django.core.validators.MinValueValidator(2),
                    django.core.validators.MaxValueValidator(3650),
                ],
            ),
        ),
        migrations.RunPython(copiar_preferencias, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='configuracionconsultaonline',
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ('anticipacion_minima_dias_habiles__gte', 2),
                    ('anticipacion_minima_dias_habiles__lte', 3650),
                ),
                name='cfg_consulta_anticipacion_dias_rango',
            ),
        ),
    ]
