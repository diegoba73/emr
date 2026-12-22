"""TURNOS-M09a1: libro inmutable de movimientos de caja (aditivo).

1. Crea ``MovimientoCaja`` (sin FK a Paciente ni a usuarios; importe > 0, moneda ARS,
   signo coherente con el tipo, una transferencia por retención, clave interna única,
   circuito por tipo: transferencia solo por retención/backfill, ajuste solo como
   corrección vinculada, el resto con origen ``CAJA`` sin retención ni vínculo).
2. Backfill idempotente: asienta UNA vez cada transferencia ya confirmada
   (retención ``CONFIRMADA`` + ``PagoReservaTurno`` PAGADO por transferencia, mismo
   titular e importe, pago ligado al MISMO turno original de la retención, turno del
   mismo médico y titular, ``verificado_en`` presente; ante datos incongruentes no se
   infiere ingreso y la retención queda sin asiento) con su fecha HISTÓRICA de
   confirmación (no la del mes de la migración). Sede ``INFERIDA`` por la ubicación
   actual del recurso (o ``PENDIENTE`` si no hay). ``verificado_por`` nulo se conserva
   nulo: no se inventa operador. Turno ORIGINAL de la retención aunque se haya
   reprogramado. No asienta estados no cobrados ni pagos sueltos sin retención.
   Sin efectos externos (sin avisos, push ni auditoría).
3. En PostgreSQL agrega triggers que rechazan UPDATE/DELETE de filas del libro
   (TRUNCATE no se bloquea: lo usan los flush de pruebas).

Reversión SOLO en una copia/entorno de prueba: ``python manage.py migrate movil 0010``
(borra la tabla del libro; retenciones, pagos y turnos quedan intactos y el backfill
vuelve a generar los asientos de transferencias al reaplicar). En producción no
revertir: el libro es histórico; cualquier corrección es un asiento nuevo.
"""
import hashlib
import json
from decimal import Decimal
from zoneinfo import ZoneInfo

import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone

ZONA_BA = ZoneInfo('America/Argentina/Buenos_Aires')
CENTAVO = Decimal('0.01')


def _huella(*, clave_origen, tipo, medio, importe, origen, medico_id, paciente_id_origen,
            turno_id_origen, recurso_id_origen, pago_id_origen, retencion_id, corrige_id,
            sede, sede_certeza, motivo, actor_usuario_id, fecha_operacion):
    # Misma regla que ``movil.caja.calcular_huella`` (copiada: la migración no importa
    # código de la app).
    datos = {
        'clave': clave_origen, 'tipo': tipo, 'medio': medio,
        'importe': str(Decimal(importe).quantize(CENTAVO)), 'moneda': 'ARS',
        'origen': origen, 'medico': medico_id, 'paciente': paciente_id_origen,
        'turno': turno_id_origen, 'recurso': recurso_id_origen, 'pago': pago_id_origen,
        'retencion': retencion_id, 'corrige': corrige_id, 'sede': sede,
        'sede_certeza': sede_certeza, 'motivo': motivo, 'actor': actor_usuario_id,
        'fecha': fecha_operacion.astimezone(ZONA_BA).isoformat() if fecha_operacion else None,
    }
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()


def backfill_transferencias(apps, schema_editor):
    Retencion = apps.get_model('movil', 'RetencionTurnoCBU')
    Pago = apps.get_model('movil', 'PagoReservaTurno')
    Movimiento = apps.get_model('movil', 'MovimientoCaja')
    Recurso = apps.get_model('turnos', 'Recurso')
    Turno = apps.get_model('turnos', 'Turno')
    db = schema_editor.connection.alias

    ya = set(
        Movimiento.objects.using(db).filter(tipo='COBRO_TRANSFERENCIA')
        .values_list('retencion_id', flat=True)
    )
    registrado_en = timezone.now()
    nuevos = []
    qs = (
        Retencion.objects.using(db)
        .filter(estado='CONFIRMADA', pago__isnull=False, turno__isnull=False, verificado_en__isnull=False)
        .order_by('pk')
    )
    for ret in qs.iterator():
        if ret.pk in ya:
            continue
        pago = Pago.objects.using(db).filter(pk=ret.pago_id).first()
        if (
            pago is None or pago.estado != 'PAGADO' or pago.medio != 'TRANSFERENCIA'
            or pago.tipo != 'CONSULTA' or pago.paciente_id != ret.paciente_id
            or pago.turno_id != ret.turno_id
            or pago.monto is None or Decimal(pago.monto) != Decimal(ret.importe)
            or not Decimal(ret.importe) > 0
        ):
            continue
        # Turno ORIGINAL ligado a la retención y al pago, del mismo médico y titular.
        # Datos incongruentes: no se infiere ingreso (queda para revisión manual).
        turno = Turno.objects.using(db).filter(pk=ret.turno_id).values('medico_id', 'paciente_id').first()
        if turno is None or turno['medico_id'] != ret.medico_id or turno['paciente_id'] != ret.paciente_id:
            continue
        sede = (
            Recurso.objects.using(db).filter(pk=ret.recurso_id).values_list('ubicacion', flat=True).first()
            or ''
        )
        certeza = 'INFERIDA' if sede else 'PENDIENTE'
        clave = f'TRF-CBU-RET-{ret.pk}'
        importe = Decimal(ret.importe).quantize(CENTAVO)
        nuevos.append(Movimiento(
            clave_origen=clave,
            huella=_huella(
                clave_origen=clave, tipo='COBRO_TRANSFERENCIA', medio='TRANSFERENCIA',
                importe=importe, origen='BACKFILL_M09A1', medico_id=ret.medico_id,
                paciente_id_origen=ret.paciente_id, turno_id_origen=ret.turno_id,
                recurso_id_origen=ret.recurso_id, pago_id_origen=ret.pago_id,
                retencion_id=ret.pk, corrige_id=None, sede=sede, sede_certeza=certeza,
                motivo='', actor_usuario_id=ret.verificado_por_id,
                fecha_operacion=ret.verificado_en,
            ),
            tipo='COBRO_TRANSFERENCIA', signo=1, medio='TRANSFERENCIA', origen='BACKFILL_M09A1',
            importe=importe, moneda='ARS', medico_id=ret.medico_id,
            paciente_id_origen=ret.paciente_id, turno_id_origen=ret.turno_id,
            recurso_id_origen=ret.recurso_id, pago_id_origen=ret.pago_id,
            actor_usuario_id=ret.verificado_por_id,
            sede=sede, sede_certeza=certeza,
            retencion_id=ret.pk, motivo='',
            fecha_operacion=ret.verificado_en,
            fecha_operacion_local=ret.verificado_en.astimezone(ZONA_BA).date(),
            registrado_en=registrado_en,
        ))
    if nuevos:
        Movimiento.objects.using(db).bulk_create(nuevos)


SQL_TRIGGERS_PG = """
CREATE OR REPLACE FUNCTION movil_movimientocaja_inmutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'movil_movimientocaja es inmutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER movil_movimientocaja_no_update BEFORE UPDATE ON movil_movimientocaja
    FOR EACH ROW EXECUTE FUNCTION movil_movimientocaja_inmutable();
CREATE TRIGGER movil_movimientocaja_no_delete BEFORE DELETE ON movil_movimientocaja
    FOR EACH ROW EXECUTE FUNCTION movil_movimientocaja_inmutable();
"""

SQL_TRIGGERS_PG_REVERSA = """
DROP TRIGGER IF EXISTS movil_movimientocaja_no_update ON movil_movimientocaja;
DROP TRIGGER IF EXISTS movil_movimientocaja_no_delete ON movil_movimientocaja;
DROP FUNCTION IF EXISTS movil_movimientocaja_inmutable();
"""


def crear_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(SQL_TRIGGERS_PG)


def borrar_triggers(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute(SQL_TRIGGERS_PG_REVERSA)


class Migration(migrations.Migration):

    dependencies = [
        ('medicos', '__first__'),
        ('turnos', '__first__'),
        ('movil', '0010_insistencia_revision_cbu'),
    ]

    operations = [
        migrations.CreateModel(
            name='MovimientoCaja',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('clave_origen', models.CharField(max_length=80, unique=True)),
                ('huella', models.CharField(max_length=64)),
                ('tipo', models.CharField(choices=[
                    ('COBRO_CAJA', 'Cobro en caja'),
                    ('COBRO_TRANSFERENCIA', 'Cobro por transferencia verificada'),
                    ('GARANTIA_COBRADA', 'Garantía cobrada'),
                    ('DEVOLUCION_COBRO', 'Devolución de cobro'),
                    ('DEVOLUCION_GARANTIA', 'Devolución de garantía'),
                    ('PERDIDA', 'Pérdida'),
                    ('AJUSTE_POSITIVO', 'Ajuste positivo'),
                    ('AJUSTE_NEGATIVO', 'Ajuste negativo'),
                ], max_length=25)),
                ('signo', models.SmallIntegerField()),
                ('medio', models.CharField(choices=[
                    ('TRANSFERENCIA', 'Transferencia'), ('EFECTIVO', 'Efectivo'), ('OTRO', 'Otro'),
                ], max_length=15)),
                ('origen', models.CharField(choices=[
                    ('RETENCION_CBU', 'Confirmación de transferencia CBU'),
                    ('BACKFILL_M09A1', 'Registro histórico (migración)'),
                    ('CORRECCION', 'Corrección'),
                    ('CAJA', 'Registro de caja'),
                ], max_length=20)),
                ('importe', models.DecimalField(decimal_places=2, max_digits=12)),
                ('moneda', models.CharField(default='ARS', max_length=3)),
                ('paciente_id_origen', models.PositiveBigIntegerField(blank=True, null=True)),
                ('turno_id_origen', models.PositiveBigIntegerField(blank=True, null=True)),
                ('recurso_id_origen', models.PositiveBigIntegerField(blank=True, null=True)),
                ('pago_id_origen', models.PositiveBigIntegerField(blank=True, null=True)),
                ('actor_usuario_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('sede', models.CharField(blank=True, default='', max_length=10)),
                ('sede_certeza', models.CharField(choices=[
                    ('CONFIRMADA', 'Registrada al confirmar'),
                    ('INFERIDA', 'Inferida (ubicación actual del recurso)'),
                    ('PENDIENTE', 'Pendiente (sin evidencia)'),
                ], max_length=12)),
                ('motivo', models.CharField(blank=True, default='', max_length=500)),
                ('fecha_operacion', models.DateTimeField()),
                ('fecha_operacion_local', models.DateField()),
                ('registrado_en', models.DateTimeField()),
                ('corrige', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name='correcciones', to='movil.movimientocaja',
                )),
                ('medico', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name='movimientos_caja',
                    to='medicos.medico',
                )),
                ('retencion', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name='movimientos_caja', to='movil.retencionturnocbu',
                )),
            ],
            options={
                'verbose_name': 'Movimiento de caja',
                'verbose_name_plural': 'Movimientos de caja',
                'ordering': ['fecha_operacion', 'id'],
                'base_manager_name': 'objects',
                'indexes': [
                    models.Index(fields=['medico', 'fecha_operacion_local'], name='mov_caja_med_fecha'),
                    models.Index(fields=['sede', 'fecha_operacion_local'], name='mov_caja_sede_fecha'),
                ],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(importe__gt=0), name='mov_caja_importe_positivo'),
                    models.CheckConstraint(condition=models.Q(moneda='ARS'), name='mov_caja_moneda_ars'),
                    models.CheckConstraint(
                        condition=(
                            models.Q(signo=1, tipo__in=(
                                'COBRO_CAJA', 'COBRO_TRANSFERENCIA', 'GARANTIA_COBRADA', 'AJUSTE_POSITIVO',
                            ))
                            | models.Q(signo=-1, tipo__in=(
                                'DEVOLUCION_COBRO', 'DEVOLUCION_GARANTIA', 'PERDIDA', 'AJUSTE_NEGATIVO',
                            ))
                        ),
                        name='mov_caja_signo_por_tipo',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(corrige__isnull=True) | ~models.Q(motivo=''),
                        name='mov_caja_correccion_motivada',
                    ),
                    models.CheckConstraint(
                        condition=(
                            ~models.Q(tipo__in=('AJUSTE_POSITIVO', 'AJUSTE_NEGATIVO'))
                            | models.Q(corrige__isnull=False)
                        ),
                        name='mov_caja_ajuste_vinculado',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(sede_certeza='PENDIENTE', sede='')
                            | (models.Q(sede_certeza__in=('CONFIRMADA', 'INFERIDA')) & ~models.Q(sede=''))
                        ),
                        name='mov_caja_sede_coherente',
                    ),
                    models.CheckConstraint(
                        condition=(
                            ~models.Q(tipo='COBRO_TRANSFERENCIA')
                            | models.Q(retencion__isnull=False, medio='TRANSFERENCIA')
                        ),
                        name='mov_caja_transferencia_con_retencion',
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(
                                tipo='COBRO_TRANSFERENCIA', origen__in=('RETENCION_CBU', 'BACKFILL_M09A1'),
                                corrige__isnull=True,
                            )
                            | models.Q(
                                tipo__in=('AJUSTE_POSITIVO', 'AJUSTE_NEGATIVO'), origen='CORRECCION',
                                corrige__isnull=False,
                            )
                            | models.Q(
                                tipo__in=(
                                    'COBRO_CAJA', 'GARANTIA_COBRADA', 'DEVOLUCION_COBRO',
                                    'DEVOLUCION_GARANTIA', 'PERDIDA',
                                ),
                                origen='CAJA', corrige__isnull=True, retencion__isnull=True,
                            )
                        ),
                        name='mov_caja_origen_por_tipo',
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(tipo='COBRO_TRANSFERENCIA'), fields=('retencion',),
                        name='mov_caja_transferencia_uniq_ret',
                    ),
                ],
            },
        ),
        migrations.RunPython(backfill_transferencias, migrations.RunPython.noop),
        migrations.RunPython(crear_triggers, borrar_triggers),
    ]
