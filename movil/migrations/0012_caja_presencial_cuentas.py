"""TURNOS-M09a2a: caja presencial (condición de garantía, cuenta por prestación, cobros).

Aditiva: solo crea tablas nuevas vacías; no toca filas existentes ni el libro (ni los
triggers) de la 0011. En PostgreSQL agrega triggers propios:

- ``movil_cobroprestacioncaja`` inmutable (UPDATE, DELETE e INSERT ... ON CONFLICT DO
  UPDATE se rechazan), igual que el libro.
- ``movil_cuentaprestacioncaja`` con condición congelada: DELETE rechazado; UPDATE (y
  por lo tanto el upsert ON CONFLICT DO UPDATE) solo con las transiciones válidas
  (primer fijado del valor con operador y momento; garantía ACORDADA → PENDIENTE con su
  cobro vinculado; PENDIENTE → DEVUELTA/PERDIDA con su asiento de resolución). El
  paciente solo cambia por la fusión: un trigger diferido verifica al confirmar que la
  ficha anterior ya no existe. ``CondicionGarantiaCaja`` (configuración del médico) no
  se congela. TRUNCATE no se bloquea (lo usan los flush de pruebas), igual que la 0011.

Reversión: el servicio queda apagado con ``CAJA_PRESENCIAL_ENABLED=False`` (por
defecto). Revertir la migración primero quita esos triggers y luego borra estas
tablas: solo es aceptable mientras estén vacías (sin cobros reales); con datos,
desactivar y conservar (nunca borrar datos productivos).
"""
from django.db import migrations, models
import django.db.models.deletion


SQL_CUENTA_PG = """
CREATE OR REPLACE FUNCTION movil_cuentaprestacioncaja_no_delete() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'movil_cuentaprestacioncaja no se borra';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION movil_cuentaprestacioncaja_condicion() RETURNS trigger AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.tipo_prestacion IS DISTINCT FROM OLD.tipo_prestacion
       OR NEW.modalidad IS DISTINCT FROM OLD.modalidad
       OR NEW.turno_raiz_id IS DISTINCT FROM OLD.turno_raiz_id
       OR NEW.sesion_id IS DISTINCT FROM OLD.sesion_id
       OR NEW.paciente_id_origen IS DISTINCT FROM OLD.paciente_id_origen
       OR NEW.medico_id IS DISTINCT FROM OLD.medico_id
       OR NEW.sede IS DISTINCT FROM OLD.sede
       OR NEW.garantia_importe IS DISTINCT FROM OLD.garantia_importe
       OR NEW.garantia_condicion_version IS DISTINCT FROM OLD.garantia_condicion_version
       OR NEW.creado_por_usuario_id IS DISTINCT FROM OLD.creado_por_usuario_id
       OR NEW.creado_en IS DISTINCT FROM OLD.creado_en THEN
        RAISE EXCEPTION 'movil_cuentaprestacioncaja: condicion congelada';
    END IF;
    IF OLD.importe_total IS NOT NULL THEN
        IF NEW.importe_total IS DISTINCT FROM OLD.importe_total
           OR NEW.valor_fijado_por_usuario_id IS DISTINCT FROM OLD.valor_fijado_por_usuario_id
           OR NEW.valor_fijado_en IS DISTINCT FROM OLD.valor_fijado_en THEN
            RAISE EXCEPTION 'movil_cuentaprestacioncaja: valor ya fijado';
        END IF;
    ELSIF NEW.importe_total IS NULL THEN
        IF NEW.valor_fijado_por_usuario_id IS DISTINCT FROM OLD.valor_fijado_por_usuario_id
           OR NEW.valor_fijado_en IS DISTINCT FROM OLD.valor_fijado_en THEN
            RAISE EXCEPTION 'movil_cuentaprestacioncaja: fijacion incompleta';
        END IF;
    ELSIF NEW.valor_fijado_por_usuario_id IS NULL OR NEW.valor_fijado_en IS NULL THEN
        RAISE EXCEPTION 'movil_cuentaprestacioncaja: fijacion incompleta';
    END IF;
    IF NEW.garantia_estado IS DISTINCT FROM OLD.garantia_estado THEN
        IF OLD.garantia_estado = 'ACORDADA' AND NEW.garantia_estado = 'PENDIENTE_RESOLUCION' THEN
            IF NOT EXISTS (
                SELECT 1 FROM movil_cobroprestacioncaja
                WHERE cuenta_id = OLD.id AND concepto = 'GARANTIA'
            ) THEN
                RAISE EXCEPTION 'movil_cuentaprestacioncaja: garantia sin cobro';
            END IF;
        ELSIF NOT (OLD.garantia_estado = 'PENDIENTE_RESOLUCION'
                   AND NEW.garantia_estado IN ('DEVUELTA', 'PERDIDA')) THEN
            RAISE EXCEPTION 'movil_cuentaprestacioncaja: transicion de garantia invalida';
        END IF;
    END IF;
    IF NEW.garantia_resolucion_id IS DISTINCT FROM OLD.garantia_resolucion_id
       AND NOT (OLD.garantia_resolucion_id IS NULL
                AND OLD.garantia_estado = 'PENDIENTE_RESOLUCION'
                AND NEW.garantia_estado IN ('DEVUELTA', 'PERDIDA')) THEN
        RAISE EXCEPTION 'movil_cuentaprestacioncaja: resolucion invalida';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION movil_cuentaprestacioncaja_fusion() RETURNS trigger AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM {tabla_paciente} WHERE id = OLD.paciente_id) THEN
        RAISE EXCEPTION 'movil_cuentaprestacioncaja: el paciente solo cambia por fusion';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER movil_cuentaprestacioncaja_no_delete BEFORE DELETE ON movil_cuentaprestacioncaja
    FOR EACH ROW EXECUTE FUNCTION movil_cuentaprestacioncaja_no_delete();
CREATE TRIGGER movil_cuentaprestacioncaja_condicion BEFORE UPDATE ON movil_cuentaprestacioncaja
    FOR EACH ROW EXECUTE FUNCTION movil_cuentaprestacioncaja_condicion();
CREATE CONSTRAINT TRIGGER movil_cuentaprestacioncaja_fusion
    AFTER UPDATE OF paciente_id ON movil_cuentaprestacioncaja
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (OLD.paciente_id IS DISTINCT FROM NEW.paciente_id)
    EXECUTE FUNCTION movil_cuentaprestacioncaja_fusion();
"""

SQL_CUENTA_PG_REVERSA = """
DROP TRIGGER IF EXISTS movil_cuentaprestacioncaja_fusion ON movil_cuentaprestacioncaja;
DROP TRIGGER IF EXISTS movil_cuentaprestacioncaja_condicion ON movil_cuentaprestacioncaja;
DROP TRIGGER IF EXISTS movil_cuentaprestacioncaja_no_delete ON movil_cuentaprestacioncaja;
DROP FUNCTION IF EXISTS movil_cuentaprestacioncaja_fusion();
DROP FUNCTION IF EXISTS movil_cuentaprestacioncaja_condicion();
DROP FUNCTION IF EXISTS movil_cuentaprestacioncaja_no_delete();
"""

SQL_TRIGGERS_PG = """
CREATE OR REPLACE FUNCTION movil_cobroprestacioncaja_inmutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'movil_cobroprestacioncaja es inmutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER movil_cobroprestacioncaja_no_update BEFORE UPDATE ON movil_cobroprestacioncaja
    FOR EACH ROW EXECUTE FUNCTION movil_cobroprestacioncaja_inmutable();
CREATE TRIGGER movil_cobroprestacioncaja_no_delete BEFORE DELETE ON movil_cobroprestacioncaja
    FOR EACH ROW EXECUTE FUNCTION movil_cobroprestacioncaja_inmutable();
"""

SQL_TRIGGERS_PG_REVERSA = """
DROP TRIGGER IF EXISTS movil_cobroprestacioncaja_no_update ON movil_cobroprestacioncaja;
DROP TRIGGER IF EXISTS movil_cobroprestacioncaja_no_delete ON movil_cobroprestacioncaja;
DROP FUNCTION IF EXISTS movil_cobroprestacioncaja_inmutable();
"""


def crear_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(SQL_TRIGGERS_PG)
        tabla = schema_editor.quote_name(apps.get_model('pacientes', 'Paciente')._meta.db_table)
        schema_editor.execute(SQL_CUENTA_PG.replace('{tabla_paciente}', tabla))


def borrar_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(SQL_CUENTA_PG_REVERSA)
        schema_editor.execute(SQL_TRIGGERS_PG_REVERSA)


class Migration(migrations.Migration):

    dependencies = [
        ('estudios', '0007_sesion_actividad_a3'),
        ('medicos', '__first__'),
        ('pacientes', '__first__'),
        ('turnos', '__first__'),
        ('movil', '0011_libro_movimientos_caja'),
    ]

    operations = [
        migrations.CreateModel(
            name='CondicionGarantiaCaja',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('consulta_habilitada', models.BooleanField(default=False)),
                ('consulta_importe', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('estudio_habilitada', models.BooleanField(default=False)),
                ('estudio_importe', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('version', models.PositiveIntegerField(default=1)),
                ('actualizado_por_usuario_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('creado_en', models.DateTimeField(auto_now_add=True)),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('medico', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='condicion_garantia_caja', to='medicos.medico',
                )),
            ],
            options={
                'verbose_name': 'Condición de garantía en caja',
                'verbose_name_plural': 'Condiciones de garantía en caja',
                'constraints': [
                    models.CheckConstraint(
                        condition=models.Q(consulta_importe__isnull=True) | models.Q(consulta_importe__gt=0),
                        name='garantia_caja_consulta_positiva',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(estudio_importe__isnull=True) | models.Q(estudio_importe__gt=0),
                        name='garantia_caja_estudio_positiva',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(consulta_habilitada=False) | models.Q(consulta_importe__isnull=False),
                        name='garantia_caja_consulta_con_importe',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(estudio_habilitada=False) | models.Q(estudio_importe__isnull=False),
                        name='garantia_caja_estudio_con_importe',
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name='CuentaPrestacionCaja',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo_prestacion', models.CharField(
                    choices=[('CONSULTA', 'Consulta'), ('ESTUDIO', 'Estudio')], max_length=10,
                )),
                ('modalidad', models.CharField(
                    choices=[('PARTICULAR', 'Particular'), ('OBRA_SOCIAL', 'Obra social')], max_length=12,
                )),
                ('paciente_id_origen', models.PositiveBigIntegerField()),
                ('sede', models.CharField(max_length=10)),
                ('importe_total', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('valor_fijado_por_usuario_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('valor_fijado_en', models.DateTimeField(blank=True, null=True)),
                ('garantia_estado', models.CharField(
                    choices=[
                        ('NO_APLICA', 'Sin garantía'),
                        ('ACORDADA', 'Acordada (sin cobrar)'),
                        ('PENDIENTE_RESOLUCION', 'Cobrada, pendiente de resolución'),
                        ('DEVUELTA', 'Devuelta por asistencia'),
                        ('PERDIDA', 'Perdida por ausencia'),
                    ],
                    default='NO_APLICA', max_length=25,
                )),
                ('garantia_importe', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('garantia_condicion_version', models.PositiveIntegerField(blank=True, null=True)),
                ('creado_por_usuario_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('creado_en', models.DateTimeField()),
                ('actualizado_en', models.DateTimeField(auto_now=True)),
                ('garantia_resolucion', models.OneToOneField(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name='+', to='movil.movimientocaja',
                )),
                ('medico', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='cuentas_caja_presencial', to='medicos.medico',
                )),
                ('paciente', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='cuentas_caja_presencial', to='pacientes.paciente',
                )),
                ('sesion', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name='+', to='estudios.sesionactividad',
                )),
                ('turno_raiz', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name='+', to='turnos.turno',
                )),
            ],
            options={
                'base_manager_name': 'objects',
                'verbose_name': 'Cuenta de prestación en caja',
                'verbose_name_plural': 'Cuentas de prestación en caja',
                'constraints': [
                    models.CheckConstraint(
                        condition=(
                            models.Q(tipo_prestacion='CONSULTA', turno_raiz__isnull=False, sesion__isnull=True)
                            | models.Q(tipo_prestacion='ESTUDIO', sesion__isnull=False, turno_raiz__isnull=True)
                        ),
                        name='cuenta_caja_vinculo_por_tipo',
                    ),
                    models.UniqueConstraint(
                        fields=['turno_raiz'], condition=models.Q(turno_raiz__isnull=False),
                        name='cuenta_caja_uniq_turno_raiz',
                    ),
                    models.UniqueConstraint(
                        fields=['sesion'], condition=models.Q(sesion__isnull=False),
                        name='cuenta_caja_uniq_sesion',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(importe_total__isnull=True) | models.Q(importe_total__gt=0),
                        name='cuenta_caja_importe_positivo',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(garantia_importe__isnull=True) | models.Q(garantia_importe__gt=0),
                        name='cuenta_caja_garantia_positiva',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(modalidad='PARTICULAR', garantia_estado='NO_APLICA')
                            | models.Q(modalidad='OBRA_SOCIAL', importe_total__isnull=True)
                        ),
                        name='cuenta_caja_modalidad_coherente',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(garantia_estado='NO_APLICA', garantia_importe__isnull=True)
                            | (~models.Q(garantia_estado='NO_APLICA') & models.Q(garantia_importe__isnull=False))
                        ),
                        name='cuenta_caja_garantia_con_importe',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(
                                garantia_estado__in=('DEVUELTA', 'PERDIDA'), garantia_resolucion__isnull=False,
                            )
                            | (
                                ~models.Q(garantia_estado__in=('DEVUELTA', 'PERDIDA'))
                                & models.Q(garantia_resolucion__isnull=True)
                            )
                        ),
                        name='cuenta_caja_resolucion_vinculada',
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name='CobroPrestacionCaja',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('concepto', models.CharField(
                    choices=[
                        ('SENA', 'Seña'), ('SALDO', 'Saldo al llegar'), ('TOTAL', 'Cobro total'),
                        ('GARANTIA', 'Garantía (obra social)'),
                    ],
                    max_length=10,
                )),
                ('importe', models.DecimalField(decimal_places=2, max_digits=12)),
                ('clave_operacion', models.CharField(max_length=40, unique=True)),
                ('turno_id_origen', models.PositiveBigIntegerField()),
                ('actor_usuario_id', models.PositiveBigIntegerField()),
                ('creado_en', models.DateTimeField()),
                ('cuenta', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name='cobros',
                    to='movil.cuentaprestacioncaja',
                )),
                ('movimiento', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT, related_name='cobro_presencial',
                    to='movil.movimientocaja',
                )),
            ],
            options={
                'base_manager_name': 'objects',
                'verbose_name': 'Cobro de prestación en caja',
                'verbose_name_plural': 'Cobros de prestación en caja',
                'ordering': ['cuenta_id', 'id'],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(importe__gt=0), name='cobro_caja_importe_positivo'),
                    models.UniqueConstraint(
                        fields=['cuenta'], condition=models.Q(concepto='GARANTIA'),
                        name='cobro_caja_garantia_uniq_cuenta',
                    ),
                ],
            },
        ),
        migrations.RunPython(crear_triggers, borrar_triggers),
    ]
