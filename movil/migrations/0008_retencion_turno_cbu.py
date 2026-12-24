"""TURNOS-M05: retención de turno con transferencia al CBU del médico (aditiva).

Solo crea tres tablas nuevas (retención, comprobantes, acciones); no modifica ni borra
datos existentes ni toca ``PagoReservaTurno``/``Turno``.

Unicidad de la referencia bancaria: (CBU congelado, ``referencia_clave``) con clave no
vacía, independiente del titular, del médico y de la clave de firma. La clave es la
referencia canónica solo [A-Z0-9] (sin espacios ni guiones); ``referencia_transferencia``
conserva la forma de presentación/conciliación (mayúsculas, con guiones).

Orden de despliegue: esta migración DEBE aplicarse antes de publicar el código que la
usa (``medicos.agenda``, ``turnos.separacion_paciente`` y ``turnos.paciente_reserva``
consultan la tabla de retenciones en todos los canales; sin la tabla fallan de forma
visible, no se silencia el error).

Reversión en una copia/entorno de prueba sin datos reales: ``python manage.py migrate
movil 0007`` (elimina SOLO estas tablas). En producción NO revertir si ya hay
retenciones: apagar ``MOBILE_PAGO_RESERVA_ENABLED`` (no se crean nuevas y se honran las
iniciadas) y conservar el historial. Antes de revertir en cualquier entorno con datos:
backup y confirmación explícita.
"""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('medicos', '0014_medico_firma'),
        ('pacientes', '0015_plan_obra_social'),
        ('turnos', '0018_turno_modalidad_cobertura'),
        ('movil', '0007_configuracion_consulta_online'),
    ]

    operations = [
        migrations.CreateModel(
            name='RetencionTurnoCBU',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha_hora_inicio', models.DateTimeField(db_index=True)),
                ('fecha_hora_fin', models.DateTimeField()),
                ('importe', models.DecimalField(decimal_places=2, max_digits=12)),
                ('origen_precio', models.CharField(max_length=20)),
                ('cobertura_no_atendida', models.BooleanField(default=False)),
                ('cbu', models.CharField(max_length=22)),
                ('cbu_titular', models.CharField(max_length=120)),
                ('destino_hash', models.CharField(max_length=64)),
                ('politica_version', models.CharField(max_length=40)),
                ('condiciones_hash', models.CharField(max_length=64)),
                ('condiciones_aceptadas_en', models.DateTimeField()),
                ('cotizacion_hash', models.CharField(max_length=64, unique=True)),
                ('estado', models.CharField(choices=[('PENDIENTE_COMPROBANTE', 'Pendiente de comprobante'), ('EN_REVISION', 'Comprobante en revisión'), ('CORRECCION', 'Corrección solicitada'), ('CONFIRMADA', 'Confirmada'), ('DESCARTADA', 'Descartada')], db_index=True, default='PENDIENTE_COMPROBANTE', max_length=25)),
                ('creado_en', models.DateTimeField()),
                ('vence_en', models.DateTimeField()),
                ('referencia_transferencia', models.CharField(blank=True, default='', max_length=40)),
                ('referencia_clave', models.CharField(blank=True, default='', max_length=40)),
                ('verificado_en', models.DateTimeField(blank=True, null=True)),
                ('motivo', models.CharField(blank=True, default='', max_length=500)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('especialidad', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='medicos.especialidad')),
                ('horario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='medicos.disponibilidadmedico')),
                ('medico', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='retenciones_cbu', to='medicos.medico')),
                ('paciente', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='retenciones_cbu', to='pacientes.paciente')),
                ('pago', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='retencion_cbu', to='movil.pagoreservaturno')),
                ('recurso', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='turnos.recurso')),
                ('turno', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='retencion_cbu', to='turnos.turno')),
                ('verificado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Retención de turno (transferencia CBU)',
                'verbose_name_plural': 'Retenciones de turno (transferencia CBU)',
                'ordering': ['-creado_en', '-id'],
                'indexes': [
                    models.Index(fields=['medico', 'estado', 'fecha_hora_inicio'], name='ret_cbu_med_est_ini'),
                    models.Index(fields=['recurso', 'estado', 'fecha_hora_inicio'], name='ret_cbu_rec_est_ini'),
                    models.Index(fields=['paciente', 'estado'], name='ret_cbu_pac_est'),
                ],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('importe__gt', 0)), name='ret_cbu_importe_positivo'),
                    models.CheckConstraint(condition=models.Q(('fecha_hora_fin__gt', models.F('fecha_hora_inicio'))), name='ret_cbu_fin_posterior'),
                    models.UniqueConstraint(condition=models.Q(('referencia_clave', ''), _negated=True), fields=('cbu', 'referencia_clave'), name='ret_cbu_referencia_uniq_cbu'),
                    models.CheckConstraint(condition=models.Q(models.Q(('estado', 'CONFIRMADA'), _negated=True), models.Q(('pago__isnull', False), ('turno__isnull', False)), _connector='OR'), name='ret_cbu_confirmada_con_turno_y_pago'),
                ],
            },
        ),
        migrations.CreateModel(
            name='ComprobanteRetencion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('version', models.PositiveSmallIntegerField()),
                ('contenido', models.BinaryField(editable=False)),
                ('formato', models.CharField(choices=[('JPEG', 'JPEG'), ('PNG', 'PNG')], max_length=4)),
                ('ancho', models.PositiveIntegerField()),
                ('alto', models.PositiveIntegerField()),
                ('tamano', models.PositiveIntegerField()),
                ('sha256', models.CharField(max_length=64)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('retencion', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='comprobantes', to='movil.retencionturnocbu')),
                ('subido_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['retencion_id', 'version'],
                'constraints': [
                    models.UniqueConstraint(fields=('retencion', 'version'), name='comprobante_ret_version_uniq'),
                    models.CheckConstraint(condition=models.Q(('tamano__lte', 4194304)), name='comprobante_ret_tamano'),
                ],
            },
        ),
        migrations.CreateModel(
            name='AccionRetencion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('CREADA', 'Creada'), ('COMPROBANTE', 'Comprobante cargado'), ('CORRECCION', 'Corrección solicitada'), ('DESCARTE', 'Descartada'), ('CONFIRMACION', 'Confirmada'), ('CONFLICTO', 'Conflicto al confirmar'), ('DESCARGA', 'Descarga de comprobante')], max_length=15)),
                ('estado_anterior', models.CharField(blank=True, default='', max_length=25)),
                ('estado_nuevo', models.CharField(blank=True, default='', max_length=25)),
                ('motivo', models.CharField(blank=True, default='', max_length=500)),
                ('comprobante_version', models.PositiveSmallIntegerField(blank=True, null=True)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('retencion', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='acciones', to='movil.retencionturnocbu')),
            ],
            options={
                'ordering': ['retencion_id', 'id'],
            },
        ),
    ]
