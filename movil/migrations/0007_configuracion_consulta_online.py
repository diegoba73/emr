"""TURNOS-M04: configuración de consulta online del médico (aditiva).

Solo crea tablas nuevas; no modifica ni borra datos existentes. Reversión en una
copia/entorno de prueba: ``python manage.py migrate movil 0006`` (elimina SOLO estas
tres tablas nuevas). En producción no revertir si ya hay configuraciones cargadas:
desactivarlas (``habilitada=False`` / ``activo=False``) para conservar el historial.
Antes de revertir en cualquier entorno con datos: backup (``scripts/backup_postgres_local.sh``
o el procedimiento de producción) y confirmación explícita.
"""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('medicos', '0014_medico_firma'),
        ('pacientes', '0015_plan_obra_social'),
        ('movil', '0006_recordatorio_asistencia_vispera'),
    ]

    operations = [
        migrations.CreateModel(
            name='ConfiguracionConsultaOnline',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('habilitada', models.BooleanField(default=False)),
                ('todos_los_dias', models.BooleanField(default=True)),
                ('dias_semana', models.JSONField(blank=True, default=list)),
                ('importe_particular', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('anticipacion_minima_horas', models.PositiveIntegerField(default=24)),
                ('cbu', models.CharField(blank=True, default='', max_length=22)),
                ('cbu_titular', models.CharField(blank=True, default='', max_length=120)),
                ('version', models.PositiveIntegerField(default=1)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('actualizado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('medico', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='configuracion_consulta_online', to='medicos.medico')),
            ],
            options={
                'verbose_name': 'Configuración de consulta online',
                'verbose_name_plural': 'Configuraciones de consulta online',
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('importe_particular__isnull', True), ('importe_particular__gt', 0), _connector='OR'), name='cfg_consulta_importe_positivo'),
                ],
            },
        ),
        migrations.CreateModel(
            name='ReglaCoberturaConsulta',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('plan', models.CharField(blank=True, default='', max_length=80)),
                ('no_atiende', models.BooleanField(default=False)),
                ('precio_especial', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('activo', models.BooleanField(default=True)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('configuracion', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reglas_cobertura', to='movil.configuracionconsultaonline')),
                ('obra_social', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='pacientes.obrasocial')),
            ],
            options={
                'ordering': ['obra_social__nombre', 'plan', 'id'],
                'constraints': [
                    models.UniqueConstraint(condition=models.Q(('activo', True)), fields=('configuracion', 'obra_social', 'plan'), name='regla_cobertura_consulta_uniq_activa'),
                    models.CheckConstraint(condition=models.Q(('precio_especial__isnull', True), ('precio_especial__gt', 0), _connector='OR'), name='regla_cobertura_precio_positivo'),
                    models.CheckConstraint(condition=models.Q(models.Q(('no_atiende', True), ('precio_especial__isnull', True)), models.Q(('no_atiende', False), ('precio_especial__isnull', False)), _connector='OR'), name='regla_cobertura_con_efecto'),
                ],
            },
        ),
        migrations.CreateModel(
            name='AsignacionSecretariaMedico',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('activo', models.BooleanField(default=True)),
                ('puede_ver_totales', models.BooleanField(default=False)),
                ('puede_hacer_cierres', models.BooleanField(default=False)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('desactivado_en', models.DateTimeField(blank=True, null=True)),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('medico', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='secretarias_consulta_online', to='medicos.medico')),
                ('secretaria', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='medicos_consulta_online', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['id'],
                'constraints': [
                    models.UniqueConstraint(condition=models.Q(('activo', True)), fields=('medico', 'secretaria'), name='asignacion_secretaria_medico_uniq_activa'),
                ],
            },
        ),
    ]
