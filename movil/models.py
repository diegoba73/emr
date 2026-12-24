import contextvars

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

CONTEXTO_LAB_CHOICES = [
    ('GUARDIA', 'Guardia'),
    ('AMBULATORIO', 'Ambulatorio'),
    ('INTERNACION', 'Internación'),
]


class SesionMovil(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64, unique=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    expira_en = models.DateTimeField()
    revocada = models.BooleanField(default=False)


class DispositivoPush(models.Model):
    sesion = models.ForeignKey(SesionMovil, on_delete=models.CASCADE)
    token = models.CharField(max_length=255, unique=True)
    plataforma = models.CharField(max_length=10, choices=[('android', 'Android'), ('ios', 'iOS')])
    activo = models.BooleanField(default=True)
    actualizado_en = models.DateTimeField(auto_now=True)


class RecordatorioTurno(models.Model):
    class Tipo(models.TextChoices):
        ASISTENCIA = 'ASISTENCIA', 'Confirmar asistencia'
        ASISTENCIA_VISPERA = 'ASISTENCIA_VISPERA', 'Confirmar asistencia (día anterior)'
        CONFIRMAR_TURNO = 'CONFIRMAR_TURNO', 'Confirmar turno'
        ESTOY_EN_SALA = 'ESTOY_EN_SALA', 'Aviso estoy en sala (1 h)'

    turno = models.ForeignKey('turnos.Turno', on_delete=models.CASCADE)
    dispositivo = models.ForeignKey(DispositivoPush, on_delete=models.CASCADE)
    fecha_turno = models.DateTimeField()
    tipo = models.CharField(
        max_length=20,
        choices=Tipo.choices,
        default=Tipo.ASISTENCIA,
    )
    estado = models.CharField(max_length=15, default='PENDIENTE', choices=[
        ('PENDIENTE', 'Pendiente'), ('ACEPTADO', 'Aceptado por Expo'),
        ('ENTREGADO', 'Aceptado por FCM/APNs'), ('ERROR', 'Error'), ('OMITIDO', 'Omitido')])
    intentos = models.PositiveSmallIntegerField(default=0)
    proximo_intento = models.DateTimeField()
    ticket = models.CharField(max_length=128, blank=True)
    error_codigo = models.CharField(max_length=80, blank=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['turno', 'dispositivo', 'fecha_turno', 'tipo'],
                name='recordatorio_turno_dispositivo_fecha_tipo',
            )
        ]


class PaqueteLabContexto(models.Model):
    """Paquetes de pedidos LIMS por contexto clínico (configurables en admin)."""

    codigo = models.CharField(max_length=40, unique=True)
    nombre = models.CharField(max_length=120)
    contexto = models.CharField(max_length=20, choices=CONTEXTO_LAB_CHOICES, db_index=True)
    descripcion = models.CharField(max_length=255, blank=True)
    activo = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)
    paneles = models.ManyToManyField(
        'laboratorio.PanelExamen',
        blank=True,
        related_name='paquetes_lab_movil',
    )
    examenes = models.ManyToManyField(
        'laboratorio.TipoExamen',
        blank=True,
        related_name='paquetes_lab_movil',
    )

    class Meta:
        ordering = ['contexto', 'orden', 'nombre']
        verbose_name = 'Paquete lab móvil'
        verbose_name_plural = 'Paquetes lab móvil'

    def __str__(self):
        return f'{self.contexto}: {self.nombre}'


class FavoritoLabMedico(models.Model):
    """Favoritos de paneles/exámenes por médico para pedidos desde la app."""

    medico = models.ForeignKey(
        'medicos.Medico',
        on_delete=models.CASCADE,
        related_name='favoritos_lab_movil',
    )
    tipo_examen = models.ForeignKey(
        'laboratorio.TipoExamen',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='favoritos_lab_movil',
    )
    panel = models.ForeignKey(
        'laboratorio.PanelExamen',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='favoritos_lab_movil',
    )
    orden = models.PositiveSmallIntegerField(default=0)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['orden', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['medico', 'tipo_examen'],
                condition=models.Q(tipo_examen__isnull=False),
                name='favorito_lab_medico_examen_uniq',
            ),
            models.UniqueConstraint(
                fields=['medico', 'panel'],
                condition=models.Q(panel__isnull=False),
                name='favorito_lab_medico_panel_uniq',
            ),
        ]
        verbose_name = 'Favorito lab médico'
        verbose_name_plural = 'Favoritos lab médico'

    def clean(self):
        tiene_examen = self.tipo_examen_id is not None
        tiene_panel = self.panel_id is not None
        if tiene_examen == tiene_panel:
            raise ValidationError('Indicá exactamente un examen o un panel.')

    def __str__(self):
        dest = self.panel or self.tipo_examen
        return f'{self.medico_id}: {dest}'


class PagoReservaTurno(models.Model):
    """Andamiaje de cobro/garantía para reserva desde la app (cobro apagado por flag)."""

    class Tipo(models.TextChoices):
        CONSULTA = 'CONSULTA', 'Pago de consulta (particular)'
        GARANTIA_OS = 'GARANTIA_OS', 'Garantía de asistencia (obra social)'

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        PAGADO = 'PAGADO', 'Pagado'
        ANULADO = 'ANULADO', 'Anulado'

    class Medio(models.TextChoices):
        MERCADOPAGO = 'MERCADOPAGO', 'Mercado Pago'
        TRANSFERENCIA = 'TRANSFERENCIA', 'Transferencia'
        OTRO = 'OTRO', 'Otro'

    paciente = models.ForeignKey(
        'pacientes.Paciente',
        on_delete=models.CASCADE,
        related_name='pagos_reserva_movil',
    )
    turno = models.ForeignKey(
        'turnos.Turno',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pagos_reserva_movil',
    )
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    estado = models.CharField(
        max_length=15,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
        db_index=True,
    )
    medio = models.CharField(
        max_length=20,
        choices=Medio.choices,
        blank=True,
        default='',
    )
    monto = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    referencia = models.CharField(max_length=120, blank=True, default='')
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-creado_en', '-id']
        verbose_name = 'Pago reserva turno (móvil)'
        verbose_name_plural = 'Pagos reserva turno (móvil)'

    def __str__(self):
        return f'{self.tipo} {self.estado} paciente={self.paciente_id}'


# --------------------------------------------------------------------------- TURNOS-M04
# Configuración de consulta online del médico (app). Deshabilitada por defecto; el
# cobro global sigue apagado (MOBILE_PAGO_RESERVA_ENABLED). Nada de esto cobra.

DIAS_SEMANA_VALIDOS = (0, 1, 2, 3, 4, 5, 6)  # lunes=0 … domingo=6
# Sin tope de negocio para la anticipación (la define el médico); solo el límite
# técnico del entero positivo en la base.
ANTICIPACION_LIMITE_TECNICO_HORAS = 2_147_483_647
# TURNOS-M06c: anticipación de la reserva CBU en días hábiles completos. Piso de
# negocio 2 (decisión del 19/12/2026). El máximo es solo técnico (≈ 14 años hábiles):
# acota el cálculo de fechas para que nunca desborde ``date``.
ANTICIPACION_MIN_DIAS_HABILES = 2
ANTICIPACION_MAX_DIAS_HABILES = 3650


def dias_habiles_desde_horas_legado(horas) -> int:
    """Equivalente CONSERVADOR de la anticipación vieja en horas (compatibilidad).

    ``ceil(horas / 24)`` días hábiles completos, nunca menos que el piso: N días hábiles
    completos entre fechas siempre superan N × 24 h corridas y 24 h nunca se lee como 24
    días. La preservación tiene un tope: el resultado se satura en
    ``ANTICIPACION_MAX_DIAS_HABILES`` (3650), así que un valor heredado de más de
    87600 h queda en ese máximo técnico (no se conserva su magnitud original).
    """
    try:
        h = int(horas or 0)
    except (TypeError, ValueError):
        h = 0
    if isinstance(horas, bool) or h < 0:
        h = 0
    dias = -(-h // 24)
    return min(max(dias, ANTICIPACION_MIN_DIAS_HABILES), ANTICIPACION_MAX_DIAS_HABILES)
_DIGITOS_ASCII = frozenset('0123456789')


def cbu_valido(cbu) -> bool:
    """CBU argentino: 22 dígitos ASCII (0-9) con ambos verificadores (bloques 8 + 14).

    Rechaza dígitos no ASCII (arábigos, superíndices, etc.) y bloques completos en cero.
    Nunca lanza excepción: ante cualquier dato raro devuelve ``False``.
    """
    if not isinstance(cbu, str) or len(cbu) != 22 or not all(c in _DIGITOS_ASCII for c in cbu):
        return False
    if cbu[:8] == '0' * 8 or cbu[8:] == '0' * 14:
        return False
    d = [ord(c) - 48 for c in cbu]
    p1 = (7, 1, 3, 9, 7, 1, 3)
    if (10 - sum(a * b for a, b in zip(d[:7], p1)) % 10) % 10 != d[7]:
        return False
    p2 = (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3)
    return (10 - sum(a * b for a, b in zip(d[8:21], p2)) % 10) % 10 == d[21]


def normalizar_plan(plan) -> str:
    return ' '.join(str(plan or '').split()).upper()[:80]


class ConfiguracionConsultaOnline(models.Model):
    """Uno a uno con el médico. Solo la edita el médico dueño desde la app."""

    medico = models.OneToOneField(
        'medicos.Medico',
        on_delete=models.CASCADE,
        related_name='configuracion_consulta_online',
    )
    habilitada = models.BooleanField(default=False)
    todos_los_dias = models.BooleanField(default=True)
    dias_semana = models.JSONField(default=list, blank=True)
    importe_particular = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # TURNOS-M06c: legado (M04–M06). Ya no decide la reserva; se conserva como espejo
    # informativo (días × 24) para clientes viejos. Nunca se lee como días.
    anticipacion_minima_horas = models.PositiveIntegerField(default=24)
    # TURNOS-M06c: días hábiles COMPLETOS entre la fecha local de la solicitud y la del
    # turno (sin contar ninguno de los dos extremos). Piso 2 también en la BD.
    anticipacion_minima_dias_habiles = models.PositiveIntegerField(
        default=ANTICIPACION_MIN_DIAS_HABILES,
        validators=[
            MinValueValidator(ANTICIPACION_MIN_DIAS_HABILES),
            MaxValueValidator(ANTICIPACION_MAX_DIAS_HABILES),
        ],
    )
    cbu = models.CharField(max_length=22, blank=True, default='')
    cbu_titular = models.CharField(max_length=120, blank=True, default='')
    version = models.PositiveIntegerField(default=1)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuración de consulta online'
        verbose_name_plural = 'Configuraciones de consulta online'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(importe_particular__isnull=True) | models.Q(importe_particular__gt=0),
                name='cfg_consulta_importe_positivo',
            ),
            models.CheckConstraint(
                condition=models.Q(
                    anticipacion_minima_dias_habiles__gte=ANTICIPACION_MIN_DIAS_HABILES,
                    anticipacion_minima_dias_habiles__lte=ANTICIPACION_MAX_DIAS_HABILES,
                ),
                name='cfg_consulta_anticipacion_dias_rango',
            ),
        ]

    def __str__(self):  # sin datos bancarios
        return f'Consulta online médico={self.medico_id}'

    def dias_efectivos(self) -> tuple[int, ...]:
        if self.todos_los_dias:
            return DIAS_SEMANA_VALIDOS
        return tuple(sorted({int(d) for d in (self.dias_semana or [])}))

    def clean(self):
        errores = {}
        dias = self.dias_semana or []
        if not isinstance(dias, list) or any(
            isinstance(d, bool) or not isinstance(d, int) or d not in DIAS_SEMANA_VALIDOS for d in dias
        ) or len(set(dias)) != len(dias):
            errores['dias_semana'] = 'Elegí días de la semana válidos, sin repetir.'
        elif not self.todos_los_dias and not dias:
            errores['dias_semana'] = 'Elegí al menos un día o marcá todos los días.'
        if self.importe_particular is not None and self.importe_particular <= 0:
            errores['importe_particular'] = 'El importe debe ser mayor a cero.'
        if self.cbu and not cbu_valido(self.cbu):
            errores['cbu'] = 'El CBU no es válido. Revisá los 22 dígitos.'
        if self.cbu and not (self.cbu_titular or '').strip():
            errores['cbu_titular'] = 'Indicá el titular de la cuenta.'
        if self.habilitada:
            if self.importe_particular is None:
                errores.setdefault('importe_particular', 'Para habilitar, indicá el importe de la consulta.')
            if not self.cbu:
                errores.setdefault('cbu', 'Para habilitar, indicá el CBU de la cuenta.')
        if errores:
            raise ValidationError(errores)


class ReglaCoberturaConsulta(models.Model):
    """Regla del médico por obra social (y plan opcional): «no atiende» O precio especial.

    Son excluyentes: si no la atiende, la consulta se permite igual como particular a
    tarifa particular (no se factura a la obra social y no hay descuento automático).
    """

    configuracion = models.ForeignKey(
        ConfiguracionConsultaOnline, on_delete=models.CASCADE, related_name='reglas_cobertura',
    )
    obra_social = models.ForeignKey(
        'pacientes.ObraSocial', on_delete=models.PROTECT, related_name='+',
    )
    plan = models.CharField(max_length=80, blank=True, default='')
    no_atiende = models.BooleanField(default=False)
    precio_especial = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['obra_social__nombre', 'plan', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['configuracion', 'obra_social', 'plan'],
                condition=models.Q(activo=True),
                name='regla_cobertura_consulta_uniq_activa',
            ),
            models.CheckConstraint(
                condition=models.Q(precio_especial__isnull=True) | models.Q(precio_especial__gt=0),
                name='regla_cobertura_precio_positivo',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(no_atiende=True, precio_especial__isnull=True)
                    | models.Q(no_atiende=False, precio_especial__isnull=False)
                ),
                name='regla_cobertura_con_efecto',
            ),
        ]

    def save(self, *args, **kwargs):
        self.plan = normalizar_plan(self.plan)
        super().save(*args, **kwargs)


class AsignacionSecretariaMedico(models.Model):
    """Secretaría institucional asignada al médico (revisión de pagos/cobros futura)."""

    medico = models.ForeignKey(
        'medicos.Medico', on_delete=models.CASCADE, related_name='secretarias_consulta_online',
    )
    secretaria = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='medicos_consulta_online',
    )
    activo = models.BooleanField(default=True)
    puede_ver_totales = models.BooleanField(default=False)
    puede_hacer_cierres = models.BooleanField(default=False)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    desactivado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['medico', 'secretaria'],
                condition=models.Q(activo=True),
                name='asignacion_secretaria_medico_uniq_activa',
            ),
        ]


# --------------------------------------------------------------------------- TURNOS-M05
# Reserva de consulta desde la app con transferencia al CBU del médico (piloto).
# La retención ocupa el horario sin crear Turno; el Turno CONFIRMADO y el
# PagoReservaTurno PAGADO nacen juntos recién cuando un verificador confirma.

PLAZO_COMPROBANTE_HORAS = 2


class _Inmutable(models.Model):
    """Historial append-only: no se edita ni se borra desde el ORM de instancia."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None and type(self).objects.filter(pk=self.pk).exists():
            raise ValueError('Registro histórico inmutable.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Registro histórico inmutable.')


class RetencionTurnoCBU(models.Model):
    """Retención de horario a la espera de la transferencia del paciente.

    Vigencia (sin depender de cron): ``PENDIENTE_COMPROBANTE`` bloquea hasta
    ``vence_en`` inclusive (creado + 2 h exactas); ``EN_REVISION`` y ``CORRECCION``
    bloquean siempre; ``CONFIRMADA`` y ``DESCARTADA`` son terminales (la confirmada
    bloquea a través de su Turno).
    """

    class Estado(models.TextChoices):
        PENDIENTE_COMPROBANTE = 'PENDIENTE_COMPROBANTE', 'Pendiente de comprobante'
        EN_REVISION = 'EN_REVISION', 'Comprobante en revisión'
        CORRECCION = 'CORRECCION', 'Corrección solicitada'
        CONFIRMADA = 'CONFIRMADA', 'Confirmada'
        DESCARTADA = 'DESCARTADA', 'Descartada'

    CAMPOS_INMUTABLES = (
        'paciente_id', 'medico_id', 'especialidad_id', 'horario_id', 'recurso_id',
        'fecha_hora_inicio', 'fecha_hora_fin', 'importe', 'origen_precio',
        'cobertura_no_atendida', 'cbu', 'cbu_titular', 'destino_hash',
        'politica_version', 'condiciones_hash', 'condiciones_aceptadas_en',
        'cotizacion_hash', 'creado_en', 'vence_en',
    )

    paciente = models.ForeignKey(
        'pacientes.Paciente', on_delete=models.PROTECT, related_name='retenciones_cbu',
    )
    medico = models.ForeignKey(
        'medicos.Medico', on_delete=models.PROTECT, related_name='retenciones_cbu',
    )
    especialidad = models.ForeignKey(
        'medicos.Especialidad', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    horario = models.ForeignKey(
        'medicos.DisponibilidadMedico', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )
    recurso = models.ForeignKey('turnos.Recurso', on_delete=models.PROTECT, related_name='+')
    fecha_hora_inicio = models.DateTimeField(db_index=True)
    fecha_hora_fin = models.DateTimeField()
    importe = models.DecimalField(max_digits=12, decimal_places=2)
    origen_precio = models.CharField(max_length=20)
    cobertura_no_atendida = models.BooleanField(default=False)
    # Destino congelado al retener (nunca se expone en listados del staff ni en tokens).
    cbu = models.CharField(max_length=22)
    cbu_titular = models.CharField(max_length=120)
    destino_hash = models.CharField(max_length=64)
    politica_version = models.CharField(max_length=40)
    condiciones_hash = models.CharField(max_length=64)
    condiciones_aceptadas_en = models.DateTimeField()
    cotizacion_hash = models.CharField(max_length=64, unique=True)
    estado = models.CharField(
        max_length=25, choices=Estado.choices, default=Estado.PENDIENTE_COMPROBANTE, db_index=True,
    )
    creado_en = models.DateTimeField()
    vence_en = models.DateTimeField()
    # Presentación/conciliación (mayúsculas, sin espacios, conserva guiones: "OP123-456").
    referencia_transferencia = models.CharField(max_length=40, blank=True, default='')
    # Clave canónica de unicidad: solo [A-Z0-9] ("COMP-777" y "comp 777" → "COMP777").
    referencia_clave = models.CharField(max_length=40, blank=True, default='')
    verificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    verificado_en = models.DateTimeField(null=True, blank=True)
    motivo = models.CharField(max_length=500, blank=True, default='')
    pago = models.OneToOneField(
        PagoReservaTurno, on_delete=models.PROTECT, null=True, blank=True,
        related_name='retencion_cbu',
    )
    turno = models.OneToOneField(
        'turnos.Turno', on_delete=models.PROTECT, null=True, blank=True,
        related_name='retencion_cbu',
    )
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-creado_en', '-id']
        verbose_name = 'Retención de turno (transferencia CBU)'
        verbose_name_plural = 'Retenciones de turno (transferencia CBU)'
        indexes = [
            models.Index(fields=['medico', 'estado', 'fecha_hora_inicio'], name='ret_cbu_med_est_ini'),
            models.Index(fields=['recurso', 'estado', 'fecha_hora_inicio'], name='ret_cbu_rec_est_ini'),
            models.Index(fields=['paciente', 'estado'], name='ret_cbu_pac_est'),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(importe__gt=0), name='ret_cbu_importe_positivo'),
            models.CheckConstraint(
                condition=models.Q(fecha_hora_fin__gt=models.F('fecha_hora_inicio')),
                name='ret_cbu_fin_posterior',
            ),
            # Una referencia bancaria no se reutiliza en la misma cuenta destino: CBU
            # congelado (22 dígitos ASCII validados) + clave canónica de la referencia (sin
            # espacios ni guiones), sin importar titular, médico ni clave de firma (dos
            # profesionales pueden compartir cuenta).
            models.UniqueConstraint(
                fields=['cbu', 'referencia_clave'],
                condition=~models.Q(referencia_clave=''),
                name='ret_cbu_referencia_uniq_cbu',
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(estado='CONFIRMADA')
                    | models.Q(turno__isnull=False, pago__isnull=False)
                ),
                name='ret_cbu_confirmada_con_turno_y_pago',
            ),
        ]

    def __str__(self):  # sin datos bancarios ni del paciente
        return f'Retención {self.pk} médico={self.medico_id} {self.estado}'

    def save(self, *args, **kwargs):
        if self.pk is not None:
            original = (
                type(self).objects.filter(pk=self.pk).values(*self.CAMPOS_INMUTABLES).first()
            )
            if original is not None and any(
                original[c] != getattr(self, c) for c in self.CAMPOS_INMUTABLES
            ):
                raise ValueError('Los datos congelados de la retención no se modifican.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Las retenciones no se borran: se descartan con motivo.')


class ComprobanteRetencion(_Inmutable):
    """Imagen reencodeada (sin metadatos) en tabla privada separada. Sin URL pública."""

    retencion = models.ForeignKey(
        RetencionTurnoCBU, on_delete=models.PROTECT, related_name='comprobantes',
    )
    version = models.PositiveSmallIntegerField()
    contenido = models.BinaryField(editable=False)
    formato = models.CharField(max_length=4, choices=[('JPEG', 'JPEG'), ('PNG', 'PNG')])
    ancho = models.PositiveIntegerField()
    alto = models.PositiveIntegerField()
    tamano = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['retencion_id', 'version']
        constraints = [
            models.UniqueConstraint(fields=['retencion', 'version'], name='comprobante_ret_version_uniq'),
            models.CheckConstraint(condition=models.Q(tamano__lte=4 * 1024 * 1024), name='comprobante_ret_tamano'),
        ]

    def __str__(self):
        return f'Comprobante v{self.version} retención={self.retencion_id}'


class AccionRetencion(_Inmutable):
    """Historial inmutable de la retención (sin montos, CBU ni datos del paciente)."""

    class Tipo(models.TextChoices):
        CREADA = 'CREADA', 'Creada'
        COMPROBANTE = 'COMPROBANTE', 'Comprobante cargado'
        CORRECCION = 'CORRECCION', 'Corrección solicitada'
        DESCARTE = 'DESCARTE', 'Descartada'
        CONFIRMACION = 'CONFIRMACION', 'Confirmada'
        CONFLICTO = 'CONFLICTO', 'Conflicto al confirmar'
        DESCARGA = 'DESCARGA', 'Descarga de comprobante'

    retencion = models.ForeignKey(
        RetencionTurnoCBU, on_delete=models.PROTECT, related_name='acciones',
    )
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    estado_anterior = models.CharField(max_length=25, blank=True, default='')
    estado_nuevo = models.CharField(max_length=25, blank=True, default='')
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    motivo = models.CharField(max_length=500, blank=True, default='')
    comprobante_version = models.PositiveSmallIntegerField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['retencion_id', 'id']

    def __str__(self):
        return f'{self.tipo} retención={self.retencion_id}'


class InsistenciaRevisionCBU(models.Model):
    """TURNOS-M07b: control de la insistencia a verificadores (sin datos sensibles).

    Una fila por retención. ``comprobante_version`` es la carga a la que se refiere el
    conteo: una carga nueva reinicia ``ultimo_aviso_en``/``avisos``. ``no_antes_de`` es
    a la vez el cerrojo del lote (reclamo atómico) y el plazo de reintento. Nunca libera
    ni descarta la retención: solo registra avisos.
    """

    retencion = models.OneToOneField(
        RetencionTurnoCBU, on_delete=models.PROTECT, related_name='insistencia',
    )
    comprobante_version = models.PositiveSmallIntegerField(default=0)
    ultimo_aviso_en = models.DateTimeField(null=True, blank=True)
    ultimo_intento_en = models.DateTimeField(null=True, blank=True, db_index=True)
    no_antes_de = models.DateTimeField(null=True, blank=True)
    avisos = models.PositiveSmallIntegerField(default=0)
    fallos = models.PositiveSmallIntegerField(default=0)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Insistencia de revisión (transferencia CBU)'
        verbose_name_plural = 'Insistencias de revisión (transferencia CBU)'

    def __str__(self):
        return f'Insistencia retención={self.retencion_id} avisos={self.avisos}'


# --------------------------------------------------------------------------- TURNOS-M09a1
# Libro inmutable de movimientos de caja por profesional. Es un registro LOCAL de la
# aplicación: no transfiere dinero ni toca cuentas. Separado de PagoReservaTurno para no
# activar la política de pago móvil. Sin FK a Paciente (la fusión de pacientes reescribe
# toda relación inversa) ni a usuarios (su baja no debe borrar ni alterar el histórico).


class LibroInmutableError(ValueError):
    """Intento de modificar o borrar un asiento del libro."""


class _LibroQuerySet(models.QuerySet):
    """Solo inserción: update/delete/bulk_update/upsert quedan bloqueados en el ORM.

    Aplica a ``objects``, ``_base_manager`` (mismo manager), ``_default_manager`` y
    managers relacionados. En PostgreSQL los triggers de la 0011 cubren el SQL directo.
    """

    def _bloqueado(self, *args, **kwargs):
        raise LibroInmutableError('Los movimientos de caja no se modifican ni se borran.')

    update = _bloqueado
    _update = _bloqueado
    delete = _bloqueado
    _raw_delete = _bloqueado
    bulk_update = _bloqueado
    update_or_create = _bloqueado

    def bulk_create(self, objs, batch_size=None, ignore_conflicts=False, update_conflicts=False,
                    update_fields=None, unique_fields=None):
        # ``update_conflicts`` reescribiría asientos existentes (por pk, clave_origen u
        # otro campo único): se rechaza siempre, antes de tocar la base.
        if update_conflicts or update_fields:
            self._bloqueado()
        return super().bulk_create(objs, batch_size=batch_size, ignore_conflicts=ignore_conflicts)

    def _insert(self, *args, on_conflict=None, **kwargs):
        from django.db.models.constants import OnConflict

        if on_conflict is not None and on_conflict != OnConflict.IGNORE:
            self._bloqueado()
        return super()._insert(*args, on_conflict=on_conflict, **kwargs)

    _insert.queryset_only = False


class MovimientoCaja(models.Model):
    """Asiento inmutable. El importe es SIEMPRE positivo; el signo lo fija el tipo.

    Las correcciones son asientos nuevos vinculados (``corrige``) y motivados: el
    original nunca se reescribe. ``clave_origen`` es la referencia interna unívoca
    (idempotencia); ``huella`` detecta la reutilización de la clave con datos distintos.
    """

    class Tipo(models.TextChoices):
        COBRO_CAJA = 'COBRO_CAJA', 'Cobro en caja'
        COBRO_TRANSFERENCIA = 'COBRO_TRANSFERENCIA', 'Cobro por transferencia verificada'
        GARANTIA_COBRADA = 'GARANTIA_COBRADA', 'Garantía cobrada'
        DEVOLUCION_COBRO = 'DEVOLUCION_COBRO', 'Devolución de cobro'
        DEVOLUCION_GARANTIA = 'DEVOLUCION_GARANTIA', 'Devolución de garantía'
        PERDIDA = 'PERDIDA', 'Pérdida'
        AJUSTE_POSITIVO = 'AJUSTE_POSITIVO', 'Ajuste positivo'
        AJUSTE_NEGATIVO = 'AJUSTE_NEGATIVO', 'Ajuste negativo'

    TIPOS_INGRESO = ('COBRO_CAJA', 'COBRO_TRANSFERENCIA', 'GARANTIA_COBRADA', 'AJUSTE_POSITIVO')
    TIPOS_EGRESO = ('DEVOLUCION_COBRO', 'DEVOLUCION_GARANTIA', 'PERDIDA', 'AJUSTE_NEGATIVO')
    TIPOS_AJUSTE = ('AJUSTE_POSITIVO', 'AJUSTE_NEGATIVO')
    # Registrables por caja (origen CAJA); transferencias y ajustes tienen circuito propio.
    TIPOS_CAJA = ('COBRO_CAJA', 'GARANTIA_COBRADA', 'DEVOLUCION_COBRO', 'DEVOLUCION_GARANTIA', 'PERDIDA')

    class Medio(models.TextChoices):
        TRANSFERENCIA = 'TRANSFERENCIA', 'Transferencia'
        EFECTIVO = 'EFECTIVO', 'Efectivo'
        OTRO = 'OTRO', 'Otro'

    class Origen(models.TextChoices):
        RETENCION_CBU = 'RETENCION_CBU', 'Confirmación de transferencia CBU'
        BACKFILL_M09A1 = 'BACKFILL_M09A1', 'Registro histórico (migración)'
        CORRECCION = 'CORRECCION', 'Corrección'
        CAJA = 'CAJA', 'Registro de caja'
        DEVOLUCION_CBU = 'DEVOLUCION_CBU', 'Devolución de transferencia CBU'

    class CertezaSede(models.TextChoices):
        CONFIRMADA = 'CONFIRMADA', 'Registrada al confirmar'
        INFERIDA = 'INFERIDA', 'Inferida (ubicación actual del recurso)'
        PENDIENTE = 'PENDIENTE', 'Pendiente (sin evidencia)'

    clave_origen = models.CharField(max_length=80, unique=True)
    huella = models.CharField(max_length=64)
    tipo = models.CharField(max_length=25, choices=Tipo.choices)
    signo = models.SmallIntegerField()
    medio = models.CharField(max_length=15, choices=Medio.choices)
    origen = models.CharField(max_length=20, choices=Origen.choices)
    importe = models.DecimalField(max_digits=12, decimal_places=2)
    moneda = models.CharField(max_length=3, default='ARS')
    medico = models.ForeignKey(
        'medicos.Medico', on_delete=models.PROTECT, related_name='movimientos_caja',
    )
    # Datos históricos inmutables (sin FK): el titular actual se resuelve por el vínculo
    # validado de la retención/turno, nunca se autoriza por este id.
    paciente_id_origen = models.PositiveBigIntegerField(null=True, blank=True)
    turno_id_origen = models.PositiveBigIntegerField(null=True, blank=True)
    recurso_id_origen = models.PositiveBigIntegerField(null=True, blank=True)
    pago_id_origen = models.PositiveBigIntegerField(null=True, blank=True)
    actor_usuario_id = models.PositiveBigIntegerField(null=True, blank=True)
    sede = models.CharField(max_length=10, blank=True, default='')
    sede_certeza = models.CharField(max_length=12, choices=CertezaSede.choices)
    retencion = models.ForeignKey(
        RetencionTurnoCBU, on_delete=models.PROTECT, null=True, blank=True,
        related_name='movimientos_caja',
    )
    corrige = models.ForeignKey(
        'self', on_delete=models.PROTECT, null=True, blank=True, related_name='correcciones',
    )
    motivo = models.CharField(max_length=500, blank=True, default='')
    fecha_operacion = models.DateTimeField()
    fecha_operacion_local = models.DateField()
    registrado_en = models.DateTimeField()

    objects = _LibroQuerySet.as_manager()

    class Meta:
        base_manager_name = 'objects'
        ordering = ['fecha_operacion', 'id']
        verbose_name = 'Movimiento de caja'
        verbose_name_plural = 'Movimientos de caja'
        indexes = [
            models.Index(fields=['medico', 'fecha_operacion_local'], name='mov_caja_med_fecha'),
            models.Index(fields=['sede', 'fecha_operacion_local'], name='mov_caja_sede_fecha'),
        ]
        constraints = [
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
            # Circuito por tipo: transferencia solo por retención/backfill; ajuste solo
            # como corrección vinculada; el resto solo por caja, sin retención ni vínculo.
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
                    # M09b: devolución confirmada de una transferencia de la app.
                    | models.Q(
                        tipo='DEVOLUCION_COBRO', origen='DEVOLUCION_CBU', medio='TRANSFERENCIA',
                        corrige__isnull=True, retencion__isnull=False,
                    )
                ),
                name='mov_caja_origen_por_tipo',
            ),
            # Una transferencia verificada se asienta UNA sola vez por retención.
            models.UniqueConstraint(
                fields=['retencion'], condition=models.Q(tipo='COBRO_TRANSFERENCIA'),
                name='mov_caja_transferencia_uniq_ret',
            ),
            models.UniqueConstraint(
                fields=['retencion'], condition=models.Q(origen='DEVOLUCION_CBU'),
                name='mov_caja_devolucion_uniq_ret',
            ),
        ]

    def __str__(self):  # sin importes, datos bancarios ni del paciente
        return f'Movimiento {self.pk} médico={self.medico_id} {self.tipo}'

    def save(self, *args, **kwargs):
        if not self._state.adding or (
            self.pk is not None and type(self)._base_manager.filter(pk=self.pk).exists()
        ):
            raise LibroInmutableError('Los movimientos de caja no se modifican ni se borran.')
        kwargs['force_insert'] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LibroInmutableError('Los movimientos de caja no se modifican ni se borran.')


# --------------------------------------------------------------------------- TURNOS-M09a2a
# Caja PRESENCIAL (servicio interno, apagado por defecto con CAJA_PRESENCIAL_ENABLED):
# valor particular, seña/cobro total en efectivo y garantía de obra social. Sin API ni
# pantallas en esta entrega. Usuarios guardados como id (su baja no altera el histórico).


class CondicionGarantiaCaja(models.Model):
    """Garantía presencial de obra social que define SOLO el médico titular.

    Apagada por defecto. Se congela en cada cuenta al abrirla: cambiarla después no
    afecta a las prestaciones ya tomadas.
    """

    medico = models.OneToOneField(
        'medicos.Medico', on_delete=models.PROTECT, related_name='condicion_garantia_caja',
    )
    consulta_habilitada = models.BooleanField(default=False)
    consulta_importe = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    estudio_habilitada = models.BooleanField(default=False)
    estudio_importe = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    actualizado_por_usuario_id = models.PositiveBigIntegerField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Condición de garantía en caja'
        verbose_name_plural = 'Condiciones de garantía en caja'
        constraints = [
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
        ]

    def __str__(self):  # sin importes
        return f'Garantía en caja médico={self.medico_id}'


class CuentaCajaCongeladaError(LibroInmutableError):
    """Intento de alterar, borrar o sustituir la condición congelada de una cuenta de caja."""


# Condición original: nunca cambia tras abrir la cuenta.
CUENTA_CAJA_CONGELADOS = (
    'tipo_prestacion', 'modalidad', 'turno_raiz_id', 'sesion_id', 'paciente_id',
    'paciente_id_origen', 'medico_id', 'sede', 'garantia_importe', 'garantia_condicion_version',
    'creado_por_usuario_id', 'creado_en',
)
# Valor particular: se fija UNA vez (los tres juntos) y desde ahí queda congelado.
CUENTA_CAJA_VALOR = ('importe_total', 'valor_fijado_por_usuario_id', 'valor_fijado_en')
# Única escritura masiva admitida: la fusión de pacientes reapunta la FK (pacientes/fusion.py).
CUENTA_CAJA_CAMPOS_FUSION = frozenset({'paciente', 'paciente_id'})
_guarda_save_cuenta = contextvars.ContextVar('guarda_save_cuenta_caja', default=False)


def _cuenta_transicion_valida(pk, antes: dict, despues: dict) -> bool:
    """Transición permitida de una cuenta (mismas reglas que el trigger PostgreSQL de la 0012).

    - Condición original congelada (``CUENTA_CAJA_CONGELADOS``; el paciente solo cambia
      por la fusión, vía ``_base_manager.update``, nunca por ``save``).
    - Valor: NULL → (importe, operador, momento) una sola vez; luego, inmutable.
    - Garantía: ACORDADA → PENDIENTE_RESOLUCION (con su cobro GARANTIA ya vinculado);
      PENDIENTE_RESOLUCION → DEVUELTA/PERDIDA con su asiento de resolución (M09a2b).
      Cualquier otro cambio de estado o de resolución se rechaza.
    """
    E = CuentaPrestacionCaja.EstadoGarantia
    if any(antes[c] != despues[c] for c in CUENTA_CAJA_CONGELADOS):
        return False
    if antes['importe_total'] is not None:
        if any(antes[c] != despues[c] for c in CUENTA_CAJA_VALOR):
            return False
    elif despues['importe_total'] is None:
        if any(antes[c] != despues[c] for c in CUENTA_CAJA_VALOR[1:]):
            return False
    elif (
        despues['valor_fijado_por_usuario_id'] is None or despues['valor_fijado_en'] is None
        or antes['modalidad'] != CuentaPrestacionCaja.Modalidad.PARTICULAR
    ):
        return False
    ea, ed = antes['garantia_estado'], despues['garantia_estado']
    resuelve = ea == E.PENDIENTE_RESOLUCION and ed in (E.DEVUELTA, E.PERDIDA)
    if ea != ed:
        if (ea, ed) == (E.ACORDADA, E.PENDIENTE_RESOLUCION):
            if not CobroPrestacionCaja.objects.filter(
                cuenta_id=pk, concepto=CobroPrestacionCaja.Concepto.GARANTIA,
            ).exists():
                return False
        elif not resuelve:
            return False
    if antes['garantia_resolucion_id'] != despues['garantia_resolucion_id']:
        if not (antes['garantia_resolucion_id'] is None and resuelve):
            return False
    return True


class _CuentaCajaQuerySet(_LibroQuerySet):
    """Cuenta de caja: sin borrado, sustitución ni upsert; ``update`` solo para la fusión.

    Cubre ``objects``, ``_base_manager`` (mismo manager), ``_default_manager`` y los
    managers relacionados (``medico.cuentas_caja_presencial``, ...). Las transiciones
    válidas (primer fijado del valor, cobro y resolución de la garantía) pasan por
    ``save`` validado. En PostgreSQL los triggers de la 0012 cubren el SQL directo.
    """

    def _bloqueado(self, *args, **kwargs):
        raise CuentaCajaCongeladaError('La condición de la cuenta de caja no se modifica ni se borra.')

    delete = _raw_delete = bulk_update = update_or_create = _bloqueado

    def update(self, **kwargs):
        if not kwargs or set(kwargs) - CUENTA_CAJA_CAMPOS_FUSION:
            self._bloqueado()
        return models.QuerySet.update(self, **kwargs)  # el padre (libro) lo bloquea siempre

    def _update(self, values, *args, **kwargs):
        # Solo ``save`` (ya validado) o la reasignación de paciente de la fusión.
        if not _guarda_save_cuenta.get() and {f.name for f, _, _ in values} - {'paciente'}:
            self._bloqueado()
        return models.QuerySet._update(self, values, *args, **kwargs)

    _update.queryset_only = False


class CuentaPrestacionCaja(models.Model):
    """Cuenta única por cadena de consulta (turno raíz) o por sesión real de estudio.

    Fija médico, paciente, sede, modalidad, valor particular y acuerdo de garantía: si
    la agenda se mueve, importe y deuda se conservan. El paciente es FK para que la
    fusión de pacientes lo reapunte a la ficha conservada; ``paciente_id_origen`` queda
    como dato histórico (no autoriza). La condición queda congelada (ORM y triggers
    PostgreSQL de la 0012); solo se admiten las transiciones de ``_cuenta_transicion_valida``.
    """

    class TipoPrestacion(models.TextChoices):
        CONSULTA = 'CONSULTA', 'Consulta'
        ESTUDIO = 'ESTUDIO', 'Estudio'

    class Modalidad(models.TextChoices):
        PARTICULAR = 'PARTICULAR', 'Particular'
        OBRA_SOCIAL = 'OBRA_SOCIAL', 'Obra social'

    class EstadoGarantia(models.TextChoices):
        NO_APLICA = 'NO_APLICA', 'Sin garantía'
        ACORDADA = 'ACORDADA', 'Acordada (sin cobrar)'
        PENDIENTE_RESOLUCION = 'PENDIENTE_RESOLUCION', 'Cobrada, pendiente de resolución'
        # Resoluciones preparadas para M09a2b (no se ejecutan en M09a2a).
        DEVUELTA = 'DEVUELTA', 'Devuelta por asistencia'
        PERDIDA = 'PERDIDA', 'Perdida por ausencia'

    tipo_prestacion = models.CharField(max_length=10, choices=TipoPrestacion.choices)
    modalidad = models.CharField(max_length=12, choices=Modalidad.choices)
    turno_raiz = models.ForeignKey(
        'turnos.Turno', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    sesion = models.ForeignKey(
        'estudios.SesionActividad', on_delete=models.PROTECT, null=True, blank=True,
        related_name='+',
    )
    paciente = models.ForeignKey(
        'pacientes.Paciente', on_delete=models.PROTECT, related_name='cuentas_caja_presencial',
    )
    paciente_id_origen = models.PositiveBigIntegerField()
    medico = models.ForeignKey(
        'medicos.Medico', on_delete=models.PROTECT, related_name='cuentas_caja_presencial',
    )
    sede = models.CharField(max_length=10)
    importe_total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    valor_fijado_por_usuario_id = models.PositiveBigIntegerField(null=True, blank=True)
    valor_fijado_en = models.DateTimeField(null=True, blank=True)
    garantia_estado = models.CharField(
        max_length=25, choices=EstadoGarantia.choices, default=EstadoGarantia.NO_APLICA,
    )
    garantia_importe = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    garantia_condicion_version = models.PositiveIntegerField(null=True, blank=True)
    # Vínculo preparado para la devolución/pérdida de M09a2b (vacío en M09a2a).
    garantia_resolucion = models.OneToOneField(
        MovimientoCaja, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    creado_por_usuario_id = models.PositiveBigIntegerField(null=True, blank=True)
    creado_en = models.DateTimeField()
    actualizado_en = models.DateTimeField(auto_now=True)

    objects = _CuentaCajaQuerySet.as_manager()

    class Meta:
        base_manager_name = 'objects'
        verbose_name = 'Cuenta de prestación en caja'
        verbose_name_plural = 'Cuentas de prestación en caja'
        constraints = [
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
                    models.Q(garantia_estado__in=('DEVUELTA', 'PERDIDA'), garantia_resolucion__isnull=False)
                    | (
                        ~models.Q(garantia_estado__in=('DEVUELTA', 'PERDIDA'))
                        & models.Q(garantia_resolucion__isnull=True)
                    )
                ),
                name='cuenta_caja_resolucion_vinculada',
            ),
        ]

    def __str__(self):  # sin importes ni datos del paciente
        return f'Cuenta caja {self.pk} médico={self.medico_id} {self.tipo_prestacion}'

    def save(self, *args, **kwargs):
        """Alta libre; sobre una fila existente solo transiciones válidas (nunca sustitución)."""
        campos = [f for f in self._meta.concrete_fields if not f.primary_key]
        if self.pk is not None:
            nombres = [f.attname for f in campos]
            actual = type(self)._base_manager.filter(pk=self.pk).values(*nombres).first()
            if actual is not None:
                if kwargs.get('force_insert'):
                    raise CuentaCajaCongeladaError('La cuenta de caja no se sustituye.')
                escritos = campos
                if kwargs.get('update_fields') is not None:
                    pedidos = set(kwargs['update_fields'])
                    escritos = [f for f in campos if f.name in pedidos or f.attname in pedidos]
                antes = {f.attname: f.to_python(actual[f.attname]) for f in campos}
                despues = dict(antes)
                for f in escritos:
                    despues[f.attname] = f.to_python(getattr(self, f.attname))
                if not _cuenta_transicion_valida(self.pk, antes, despues):
                    raise CuentaCajaCongeladaError('La condición de la cuenta de caja no se modifica.')
        token = _guarda_save_cuenta.set(True)
        try:
            super().save(*args, **kwargs)
        finally:
            _guarda_save_cuenta.reset(token)

    def delete(self, *args, **kwargs):
        raise CuentaCajaCongeladaError('La cuenta de caja no se borra.')


class VinculoCobroInmutableError(LibroInmutableError):
    """Intento de modificar o borrar un vínculo cuenta ↔ asiento de la caja presencial."""


class _VinculoCobroQuerySet(_LibroQuerySet):
    """Igual que el libro: solo inserción (update/delete/bulk_update/upsert bloqueados).

    Cubre ``objects``, ``_base_manager`` (mismo manager), ``_default_manager`` y el
    manager relacionado ``cuenta.cobros``. En PostgreSQL los triggers de la 0012 cubren
    el SQL directo (UPDATE, DELETE e INSERT ... ON CONFLICT DO UPDATE).
    """

    def _bloqueado(self, *args, **kwargs):
        raise VinculoCobroInmutableError('Los cobros de caja no se modifican ni se borran.')

    update = _update = delete = _raw_delete = bulk_update = update_or_create = _bloqueado


class CobroPrestacionCaja(models.Model):
    """Vínculo inmutable cuenta ↔ asiento del libro (un cobro o la garantía).

    ``clave_operacion`` es la referencia estable del operador: repetirla con la misma
    operación devuelve este vínculo; con otra, se rechaza. Una sola garantía por cuenta.
    El importe es una copia: saldo y cobros se derivan SIEMPRE del asiento real
    (``caja_presencial`` valida el enlace completo antes de informar u operar).
    """

    class Concepto(models.TextChoices):
        SENA = 'SENA', 'Seña'
        SALDO = 'SALDO', 'Saldo al llegar'
        TOTAL = 'TOTAL', 'Cobro total'
        GARANTIA = 'GARANTIA', 'Garantía (obra social)'

    cuenta = models.ForeignKey(
        CuentaPrestacionCaja, on_delete=models.PROTECT, related_name='cobros',
    )
    movimiento = models.OneToOneField(
        MovimientoCaja, on_delete=models.PROTECT, related_name='cobro_presencial',
    )
    concepto = models.CharField(max_length=10, choices=Concepto.choices)
    importe = models.DecimalField(max_digits=12, decimal_places=2)
    clave_operacion = models.CharField(max_length=40, unique=True)
    turno_id_origen = models.PositiveBigIntegerField()
    actor_usuario_id = models.PositiveBigIntegerField()
    creado_en = models.DateTimeField()

    objects = _VinculoCobroQuerySet.as_manager()

    class Meta:
        base_manager_name = 'objects'
        ordering = ['cuenta_id', 'id']
        verbose_name = 'Cobro de prestación en caja'
        verbose_name_plural = 'Cobros de prestación en caja'
        constraints = [
            models.CheckConstraint(condition=models.Q(importe__gt=0), name='cobro_caja_importe_positivo'),
            models.UniqueConstraint(
                fields=['cuenta'], condition=models.Q(concepto='GARANTIA'),
                name='cobro_caja_garantia_uniq_cuenta',
            ),
        ]

    def __str__(self):  # sin importes
        return f'Cobro caja {self.pk} cuenta={self.cuenta_id} {self.concepto}'

    def save(self, *args, **kwargs):
        # Nunca sobrescribe por pk (ni instancia nueva con pk existente).
        if not self._state.adding or (
            self.pk is not None and type(self)._base_manager.filter(pk=self.pk).exists()
        ):
            raise VinculoCobroInmutableError('Los cobros de caja no se modifican ni se borran.')
        kwargs['force_insert'] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise VinculoCobroInmutableError('Los cobros de caja no se modifican ni se borran.')


# --------------------------------------------------------------------------- TURNOS-M09b


class CompensacionTurno(models.Model):
    """El profesional canceló un turno pagado por la app: el titular elige reubicarlo o
    pedir la devolución. Titular, médico e importe salen SIEMPRE de la retención (así la
    fusión de fichas no necesita tocar esta tabla)."""

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Esperando la elección del paciente'
        DEVOLUCION_SOLICITADA = 'DEVOLUCION_SOLICITADA', 'Devolución pedida'
        DEVUELTA = 'DEVUELTA', 'Devolución confirmada'
        REUBICADA = 'REUBICADA', 'Turno reubicado'

    ESTADOS_ABIERTOS = ('PENDIENTE', 'DEVOLUCION_SOLICITADA')

    retencion = models.ForeignKey(
        RetencionTurnoCBU, on_delete=models.PROTECT, related_name='compensaciones',
    )
    turno_cancelado = models.OneToOneField(
        'turnos.Turno', on_delete=models.PROTECT, related_name='compensacion',
    )
    estado = models.CharField(max_length=25, choices=Estado.choices, default=Estado.PENDIENTE)
    turno_nuevo = models.ForeignKey(
        'turnos.Turno', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    movimiento = models.OneToOneField(
        MovimientoCaja, on_delete=models.PROTECT, null=True, blank=True, related_name='compensacion',
    )
    referencia_clave = models.CharField(max_length=40, blank=True, default='')
    cancelado_por_id = models.PositiveBigIntegerField(null=True, blank=True)
    resuelta_por_id = models.PositiveBigIntegerField(null=True, blank=True)
    creada_en = models.DateTimeField()
    elegida_en = models.DateTimeField(null=True, blank=True)
    resuelta_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creada_en', '-id']
        verbose_name = 'Compensación de turno'
        verbose_name_plural = 'Compensaciones de turnos'
        constraints = [
            models.UniqueConstraint(
                fields=['retencion'],
                condition=models.Q(estado__in=('PENDIENTE', 'DEVOLUCION_SOLICITADA', 'DEVUELTA')),
                name='comp_turno_abierta_uniq_ret',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(estado='DEVUELTA', movimiento__isnull=False)
                    | (~models.Q(estado='DEVUELTA') & models.Q(movimiento__isnull=True))
                ),
                name='comp_turno_devuelta_con_asiento',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(estado='REUBICADA', turno_nuevo__isnull=False)
                    | (~models.Q(estado='REUBICADA') & models.Q(turno_nuevo__isnull=True))
                ),
                name='comp_turno_reubicada_con_turno',
            ),
        ]

    def __str__(self):  # sin importes ni datos del paciente
        return f'Compensación {self.pk} {self.estado}'


# --------------------------------------------------------------------------- TURNOS-M09c


class CierreCaja(models.Model):
    """Foto inmutable de un período cerrado de un profesional. Lo que llegue después se
    muestra aparte; la foto nunca se reescribe."""

    class Tipo(models.TextChoices):
        DIA = 'DIA', 'Diario'
        MES = 'MES', 'Mensual'

    medico = models.ForeignKey('medicos.Medico', on_delete=models.PROTECT, related_name='cierres_caja')
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    desde = models.DateField()
    hasta = models.DateField()
    version = models.CharField(max_length=64)
    totales = models.JSONField()
    movimiento_ids = models.JSONField()
    sedes = models.JSONField()
    cerrado_por_id = models.PositiveBigIntegerField()
    cerrado_en = models.DateTimeField()

    objects = _LibroQuerySet.as_manager()

    class Meta:
        base_manager_name = 'objects'
        ordering = ['-desde', 'tipo', 'id']
        verbose_name = 'Cierre de caja'
        verbose_name_plural = 'Cierres de caja'
        constraints = [
            models.UniqueConstraint(fields=['medico', 'tipo', 'desde'], name='cierre_caja_uniq_periodo'),
            models.CheckConstraint(condition=models.Q(hasta__gte=models.F('desde')), name='cierre_caja_rango'),
        ]

    def __str__(self):  # sin importes
        return f'Cierre {self.pk} médico={self.medico_id} {self.tipo} {self.desde}'

    def save(self, *args, **kwargs):
        if not self._state.adding or (
            self.pk is not None and type(self)._base_manager.filter(pk=self.pk).exists()
        ):
            raise LibroInmutableError('Los cierres de caja no se modifican ni se borran.')
        kwargs['force_insert'] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LibroInmutableError('Los cierres de caja no se modifican ni se borran.')
