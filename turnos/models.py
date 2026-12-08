from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from pacientes.models import Paciente
from medicos.models import Medico
from catalogos.models import ProcedimientoCatalogo, EstudioDiagnostico


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        abstract = True


class Recurso(TimestampedModel):
    """
    Representa un recurso físico agendable (consultorio, quirófano, sala de hemodinamia).
    Define la capacidad y el tipo de atención que se puede realizar.
    """

    class Ubicacion(models.TextChoices):
        CEHTA = 'CEHTA', 'CEHTA'
        ICPL = 'ICPL', 'ICPL'

    class TipoRecurso(models.TextChoices):
        CONSULTORIO = 'CONSULTORIO', 'Consultorio Ambulatorio'
        GUARDIA = 'GUARDIA', 'Guardia'
        SALA_PROCEDIMIENTO = 'SALA_PROCEDIMIENTO', 'Sala de Procedimiento/Estudio'
        SALA_HEMODINAMIA = 'SALA_HEMODINAMIA', 'Sala de Hemodinamia'
        QUIROFANO = 'QUIROFANO', 'Quirófano'
        EXTRACCIONES = 'EXTRACCIONES', 'Extracciones / toma de muestra'

    nombre = models.CharField(max_length=100, unique=True)
    ubicacion = models.CharField(max_length=10, choices=Ubicacion.choices)
    tipo_recurso = models.CharField(max_length=30, choices=TipoRecurso.choices, db_index=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"Recurso: {self.nombre} ({self.get_ubicacion_display()}) - {self.get_tipo_recurso_display()}"


class Turno(TimestampedModel):
    """
    Representa una reserva logística de tiempo y recursos.
    """
    
    class Estado(models.TextChoices):
        DISPONIBLE = 'DISPONIBLE', 'Disponible'
        RESERVADO = 'RESERVADO', 'Reservado'
        CONFIRMADO = 'CONFIRMADO', 'Confirmado'
        CANCELADO = 'CANCELADO', 'Cancelado'
        REALIZADO = 'REALIZADO', 'Realizado'

    class Origen(models.TextChoices):
        SISTEMA = 'SISTEMA', 'Sistema / online'
        TELEFONO = 'TELEFONO', 'Teléfono'
        PRESENCIAL = 'PRESENCIAL', 'Presencial'

    class ModalidadCobertura(models.TextChoices):
        PARTICULAR = 'PARTICULAR', 'Particular'
        OBRA_SOCIAL = 'OBRA_SOCIAL', 'Obra social'

    paciente = models.ForeignKey(
        Paciente,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="turnos"
    )
    medico = models.ForeignKey(
        Medico,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="turnos"
    )
    recurso = models.ForeignKey(
        'Recurso',
        on_delete=models.CASCADE,
        related_name="turnos",
        null=True,
        blank=True
    )
    fecha_hora_inicio = models.DateTimeField(db_index=True)
    fecha_hora_fin = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(
        max_length=20,
        choices=Estado.choices,
        default=Estado.DISPONIBLE,
        db_index=True
    )
    motivo_reserva = models.CharField(max_length=255, blank=True, null=True)
    origen = models.CharField(
        max_length=20,
        choices=Origen.choices,
        default=Origen.SISTEMA,
        db_index=True,
        verbose_name='Origen de la reserva',
        help_text='Cómo se agendó el turno: sistema/online, teléfono o presencial.',
    )
    asistencia_confirmada_en = models.DateTimeField(null=True, blank=True, editable=False)
    # Tras reprogramación por secretaría/admin (consulta): el paciente debe aceptar o rechazar.
    requiere_aceptacion_paciente = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            'True cuando secretaría/admin reprogramó el turno y el paciente '
            'aún no aceptó ni rechazó el nuevo horario.'
        ),
    )
    # Sobreturno: secretaría agenda un paciente extra sobre un slot ya ocupado.
    es_sobreturno = models.BooleanField(default=False, db_index=True)
    # Reprogramaciones iniciadas por el paciente en esta cadena (máx. 1 desde la app).
    reprogramaciones_paciente = models.PositiveSmallIntegerField(
        default=0,
        help_text='Cantidad de reprogramaciones hechas por el paciente sobre esta cadena de turnos.',
    )
    # Vacío = no informado (turnos anteriores a este campo o cargados sin el dato).
    modalidad_cobertura = models.CharField(
        max_length=20,
        choices=ModalidadCobertura.choices,
        blank=True,
        default='',
        verbose_name='Modalidad de cobertura',
        help_text='Cómo se atiende el turno: particular u obra social.',
    )

    class Meta:
        ordering = ['fecha_hora_inicio']

    def clean(self):
        """
        Validación: Si fecha_hora_fin se provee, debe ser mayor a fecha_hora_inicio.
        """
        from django.core.exceptions import ValidationError
        
        if self.fecha_hora_fin and self.fecha_hora_inicio:
            if self.fecha_hora_fin <= self.fecha_hora_inicio:
                raise ValidationError({
                    'fecha_hora_fin': 'La fecha/hora de fin debe ser posterior a la fecha/hora de inicio.'
                })
    
    def save(self, *args, **kwargs):
        """
        Sobrescribe save() para ejecutar validaciones automáticamente.
        """
        if self.pk:
            campos_agenda = ('fecha_hora_inicio', 'fecha_hora_fin', 'medico_id', 'recurso_id', 'paciente_id')
            anterior = type(self).objects.filter(pk=self.pk).values(*campos_agenda).first()
            if anterior and any(anterior[k] != getattr(self, k) for k in campos_agenda):
                self.asistencia_confirmada_en = None
                if kwargs.get('update_fields') is not None:
                    kwargs['update_fields'] = set(kwargs['update_fields']) | {'asistencia_confirmada_en'}
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        paciente_str = f"{self.paciente.apellido}, {self.paciente.nombre}" if self.paciente else "Sin paciente"
        recurso_str = self.recurso.nombre if self.recurso else "Sin recurso"
        fecha_str = self.fecha_hora_inicio.strftime('%Y-%m-%d %H:%M') if self.fecha_hora_inicio else "Sin fecha"
        return f"Turno #{self.id} ({paciente_str}) - {recurso_str} - {fecha_str}"


class HistorialReprogramacionTurno(TimestampedModel):
    """Trazabilidad de reprogramaciones de consulta (turno nuevo + anterior cancelado)."""

    turno_anterior = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        related_name='reprogramaciones_como_anterior',
    )
    turno_nuevo = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        related_name='reprogramaciones_como_nuevo',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='historial_reprogramaciones_turno',
    )
    motivo = models.TextField()

    class Meta:
        verbose_name = 'Historial de reprogramación de turno'
        verbose_name_plural = 'Historiales de reprogramación de turno'
        ordering = ['-created_at', '-id']

    def __str__(self):
        return (
            f'Reprogramación #{self.pk}: '
            f'turno {self.turno_anterior_id} → {self.turno_nuevo_id}'
        )


class Atencion(TimestampedModel):
    """
    Contenedor principal para un encuentro clínico. Se crea cuando un turno
    se admite y vincula todos los registros médicos asociados.
    """

    TIPO_ATENCION_INTERNACION = 'INTERNACION'

    class ContextoAtencion(models.TextChoices):
        AMBULATORIA = 'AMBULATORIA', 'Ambulatoria'
        INTERNACION = 'INTERNACION', 'Internación'
        GUARDIA = 'GUARDIA', 'Guardia'

    class TipoIntervencion(models.TextChoices):
        CONSULTA = 'CONSULTA', 'Consulta'
        ESTUDIO = 'ESTUDIO', 'Estudio'
        PROCEDIMIENTO = 'PROCEDIMIENTO', 'Procedimiento'
        CIRUGIA = 'CIRUGIA', 'Cirugía'

    class EstadoClinico(models.TextChoices):
        ABIERTA = 'ABIERTA', 'Abierta'
        FINALIZADA = 'FINALIZADA', 'Finalizada'
        EN_REVISION = 'EN_REVISION', 'En revisión'

    TIPO_ATENCION_CHOICES = list(Recurso.TipoRecurso.choices) + [
        (TIPO_ATENCION_INTERNACION, 'Internación'),
    ]

    turno = models.OneToOneField(
        Turno,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="atencion"
    )
    paciente = models.ForeignKey(
        Paciente,
        on_delete=models.PROTECT,
        related_name="atenciones"
    )
    medico_principal = models.ForeignKey(
        Medico,
        on_delete=models.PROTECT,
        related_name="atenciones_lideradas"
    )
    fecha_admision = models.DateTimeField(auto_now_add=True, db_index=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    contexto_atencion = models.CharField(
        max_length=20,
        choices=ContextoAtencion.choices,
        default=ContextoAtencion.AMBULATORIA,
        db_index=True,
    )
    internacion = models.ForeignKey(
        'internacion.Internacion',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='atenciones',
    )
    tipo_atencion = models.CharField(max_length=30, choices=TIPO_ATENCION_CHOICES)
    tipo_intervencion = models.CharField(
        max_length=20,
        choices=TipoIntervencion.choices,
        default=TipoIntervencion.CONSULTA
    )
    estado_clinico = models.CharField(
        max_length=20,
        choices=EstadoClinico.choices,
        default=EstadoClinico.ABIERTA
    )
    observaciones_generales = models.TextField(blank=True, null=True)

    def clean(self):
        if self.contexto_atencion == self.ContextoAtencion.AMBULATORIA:
            if self.internacion_id:
                raise ValidationError({
                    'internacion': 'Una atención ambulatoria no puede vincularse a una internación.',
                })
        elif self.contexto_atencion == self.ContextoAtencion.INTERNACION:
            if not self.internacion_id:
                raise ValidationError({
                    'internacion': 'Una atención de internación requiere una internación asociada.',
                })
            if self.turno_id:
                raise ValidationError({
                    'turno': 'Una atención de internación no puede vincularse a un turno.',
                })
            if self.internacion.paciente_id != self.paciente_id:
                raise ValidationError({
                    'paciente': 'El paciente de la atención debe coincidir con el de la internación.',
                })
        elif self.contexto_atencion == self.ContextoAtencion.GUARDIA:
            if self.internacion_id:
                raise ValidationError({
                    'internacion': 'Una atención de guardia no puede vincularse a una internación.',
                })

        # Exclusividad de situación solo en altas nuevas ambulatoria/guardia.
        if (
            not self.pk
            and self.contexto_atencion
            in (self.ContextoAtencion.AMBULATORIA, self.ContextoAtencion.GUARDIA)
            and self.paciente_id
        ):
            from turnos.situacion_paciente import (
                SituacionPacienteConflictError,
                assert_puede_iniciar_atencion_ambulatoria_o_guardia,
            )
            try:
                assert_puede_iniciar_atencion_ambulatoria_o_guardia(
                    self.paciente_id,
                    self.contexto_atencion,
                )
            except SituacionPacienteConflictError as exc:
                raise ValidationError({'paciente': str(exc)}) from exc

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        paciente_str = f"{self.paciente.apellido}, {self.paciente.nombre}" if self.paciente else "Sin paciente"
        medico_str = f"Dr. {self.medico_principal.apellido}" if self.medico_principal else "Sin médico"
        fecha_str = self.fecha_admision.strftime('%Y-%m-%d') if self.fecha_admision else "Sin fecha"
        return f"Atención #{self.id} - {paciente_str} con {medico_str} - {fecha_str} ({self.get_estado_clinico_display()})"


class ConsultaAmbulatoria(TimestampedModel):
    """
    Registro específico para una consulta ambulatoria.
    """

    atencion = models.OneToOneField(Atencion, on_delete=models.CASCADE, primary_key=True, related_name="consulta_ambulatoria")
    anamnesis = models.TextField(blank=True, null=True)
    examen_fisico = models.TextField(blank=True, null=True)
    diagnostico_presuntivo = models.TextField(blank=True, null=True)
    plan_manejo = models.TextField(blank=True, null=True)
    antecedentes_relevantes = models.TextField(blank=True, null=True)
    alergias = models.TextField(blank=True, null=True)
    medicacion_actual = models.TextField(blank=True, null=True)
    diagnostico_definitivo = models.TextField(blank=True, null=True)
    observaciones_medicas = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Consulta de Atención {self.atencion_id}"


class EvolucionInternacion(TimestampedModel):
    """Registro clínico durante una internación (evolución diaria, interconsulta, etc.)."""

    class TipoEvolucion(models.TextChoices):
        EVOLUCION_DIARIA = 'EVOLUCION_DIARIA', 'Evolución diaria'
        INTERCONSULTA = 'INTERCONSULTA', 'Interconsulta'
        NOTA_ENFERMERIA = 'NOTA_ENFERMERIA', 'Nota de enfermería'

    atencion = models.OneToOneField(
        Atencion,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name='evolucion_internacion',
    )
    tipo_evolucion = models.CharField(
        max_length=30,
        choices=TipoEvolucion.choices,
        default=TipoEvolucion.EVOLUCION_DIARIA,
        db_index=True,
    )
    fecha_evolucion = models.DateTimeField(auto_now_add=True, db_index=True)
    subjetivo = models.TextField(blank=True, null=True)
    objetivo = models.TextField(blank=True, null=True)
    analisis = models.TextField(blank=True, null=True)
    plan = models.TextField(blank=True, null=True)
    signos_vitales_resumen = models.TextField(blank=True, null=True)
    diagnostico_actualizado = models.TextField(blank=True, null=True)
    plan_manejo = models.TextField(blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Evolución internación Atención {self.atencion_id}"


class RegistroProcedimiento(TimestampedModel):
    """
    Registro para estudios y procedimientos (ej. Eco Doppler, Estudios).
    """

    atencion = models.OneToOneField(Atencion, on_delete=models.CASCADE, primary_key=True, related_name="registro_procedimiento")
    descripcion_procedimiento = models.CharField(max_length=255)
    informe_medico = models.TextField(blank=True, null=True)
    hallazgos = models.TextField(blank=True, null=True)
    estudio = models.ForeignKey(
        EstudioDiagnostico,
        on_delete=models.SET_NULL,
        related_name='registros_procedimiento',
        null=True,
        blank=True
    )
    procedimiento = models.ForeignKey(
        ProcedimientoCatalogo,
        on_delete=models.SET_NULL,
        related_name='registros_procedimiento',
        null=True,
        blank=True
    )
    profesional_asistente = models.ForeignKey(
        Medico,
        on_delete=models.SET_NULL,
        related_name='procedimientos_asistente',
        null=True,
        blank=True
    )

    class TipoProcedimiento(models.TextChoices):
        DIAGNOSTICO = 'DIAGNOSTICO', 'Diagnóstico'
        TERAPEUTICO = 'TERAPEUTICO', 'Terapéutico'

    tipo_procedimiento = models.CharField(
        max_length=20,
        choices=TipoProcedimiento.choices,
        null=True,
        blank=True
    )
    complicaciones = models.TextField(blank=True, null=True)
    adjunto_resultado = models.FileField(upload_to='emr/procedimientos/', blank=True, null=True)

    def __str__(self):
        return f"Procedimiento de Atención {self.atencion_id}"


class RegistroQuirurgico(TimestampedModel):
    """
    Registro específico para intervenciones de Hemodinamia y Cirugía.
    """

    atencion = models.OneToOneField(Atencion, on_delete=models.CASCADE, primary_key=True, related_name="registro_quirurgico")
    anestesista = models.ForeignKey(Medico, on_delete=models.PROTECT, related_name="anestesias_realizadas")
    diagnostico_preoperatorio = models.TextField()
    protocolo_quirurgico = models.TextField()
    recuento_instrumental_ok = models.BooleanField(default=False)
    procedimiento = models.ForeignKey(
        ProcedimientoCatalogo,
        on_delete=models.SET_NULL,
        related_name='registros_quirurgicos',
        null=True,
        blank=True
    )
    diagnostico_postoperatorio = models.TextField(blank=True, null=True)
    hallazgos_operatorios = models.TextField(blank=True, null=True)
    complicaciones = models.TextField(blank=True, null=True)
    equipo_quirurgico = models.JSONField(default=list, blank=True)
    consentimiento_informado = models.FileField(
        upload_to='emr/consentimientos/',
        blank=True,
        null=True
    )
    documentos_adjuntos = models.ManyToManyField(
        'emr.Documento',
        related_name='registros_quirurgicos',
        blank=True
    )

    def __str__(self):
        return f"Cirugía de Atención {self.atencion_id}"