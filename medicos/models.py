from datetime import time

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from usuarios.sedes import SEDE_CHOICES

from .validators import validar_extension_firma, validar_tamanio_firma

# Modelo para las Especialidades Médicas
class Especialidad(models.Model):
    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre de la Especialidad")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")

    class Meta:
        verbose_name = "Especialidad"
        verbose_name_plural = "Especialidades"
        ordering = ['nombre'] # Ordenar por nombre de especialidad

    def __str__(self):
        return self.nombre

# Modelo para los Médicos
class Medico(models.Model):
    AMBITO_COMPLETO = 'COMPLETO'
    AMBITO_AMBULATORIO = 'AMBULATORIO'
    AMBITO_ATENCION_CHOICES = [
        (AMBITO_COMPLETO, 'Completo (ambulatorio, guardia e internación)'),
        (AMBITO_AMBULATORIO, 'Solo ambulatorio'),
    ]
    DURACIONES_SLOT_PERMITIDAS = (10, 15, 20, 30, 45, 60)

    # Relación con el usuario del sistema
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='medico',
        verbose_name="Usuario del Sistema",
        blank=True,
        null=True
    )

    # Información básica independiente del usuario
    nombre = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nombre")
    apellido = models.CharField(max_length=100, blank=True, null=True, verbose_name="Apellido")

    # Información profesional específica
    matricula = models.CharField(max_length=50, unique=True, verbose_name="Matrícula Profesional")

    # Relación con el modelo Especialidad (Un médico tiene una especialidad)
    especialidad = models.ForeignKey(
        Especialidad,
        on_delete=models.SET_NULL, # Si se borra la especialidad, el campo en Médico se pone a NULL
        null=True,
        blank=True,
        related_name='medicos', # Nombre inverso para acceder a los médicos desde la especialidad
        verbose_name="Especialidad"
    )

    ambito_atencion = models.CharField(
        max_length=20,
        choices=AMBITO_ATENCION_CHOICES,
        default=AMBITO_COMPLETO,
        db_index=True,
        verbose_name="Ámbito de atención",
        help_text="COMPLETO ve guardia e internación; AMBULATORIO solo consultorio.",
    )

    duracion_slot_min = models.PositiveIntegerField(
        default=20,
        verbose_name="Duración del turno (minutos)",
        help_text="Intervalo de cada consulta/estudio en la agenda ambulatoria del médico.",
    )

    # Contacto en ficha (médicos sin User vinculado, p.ej. import ICPL/CEHTA).
    # Si hay user, el serializer puede sincronizar; la lectura prioriza estos campos y cae al user.
    email = models.EmailField(blank=True, null=True, verbose_name="Email")
    telefono = models.CharField(max_length=50, blank=True, null=True, verbose_name="Teléfono")

    # Sedes donde atiende. Vacío = visible en todas (retrocompat).
    sedes = ArrayField(
        models.CharField(max_length=10, choices=SEDE_CHOICES),
        default=list,
        blank=True,
        verbose_name='Sedes',
        help_text='CEHTA y/o ICPL. Vacío = visible en todas las sedes.',
    )

    # Campos adicionales para futura integración con IA (ej. áreas de interés, datos de rendimiento)
    areas_interes_ia = models.TextField(blank=True, null=True, verbose_name="Áreas de Interés para IA (Ej. Patologías específicas)")
    # Podríamos añadir campos para un "perfil de rendimiento" o "experiencia en diagnósticos" si los datos están disponibles

    # Firma/sello digital reutilizable en documentos/consultas del médico (no del paciente).
    firma = models.ImageField(
        upload_to='medicos/firmas/%Y/%m/',
        blank=True,
        null=True,
        verbose_name='Firma digital',
        help_text='Imagen de firma/sello del médico (jpg, png o webp, máx. 2 MB).',
        validators=[validar_tamanio_firma, validar_extension_firma],
    )

    fecha_registro = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Registro")
    ultima_actualizacion = models.DateTimeField(auto_now=True, verbose_name="Última Actualización")

    def es_solo_ambulatorio(self) -> bool:
        return self.ambito_atencion == self.AMBITO_AMBULATORIO

    def clean(self):
        super().clean()
        if self.duracion_slot_min not in self.DURACIONES_SLOT_PERMITIDAS:
            permitidas = ', '.join(str(m) for m in self.DURACIONES_SLOT_PERMITIDAS)
            raise ValidationError({
                'duracion_slot_min': f'Debe ser una de: {permitidas} minutos.',
            })

    class Meta:
        verbose_name = "Médico"
        verbose_name_plural = "Médicos"
        ordering = ['apellido', 'nombre', 'user__last_name', 'user__first_name'] # Ordenar por apellido y luego por nombre

    def __str__(self):
        nombre = self.apellido or (self.user.last_name if self.user else '')
        nombre = nombre.strip() if nombre else ''
        nombre2 = self.nombre or (self.user.first_name if self.user else '')
        nombre2 = nombre2.strip() if nombre2 else ''
        nombre_completo = f"{nombre}, {nombre2}".strip(', ')
        if not nombre_completo:
            nombre_completo = f"Médico {self.id}"
        especialidad = self.especialidad.nombre if self.especialidad else 'Sin Especialidad'
        return f"{nombre_completo} ({especialidad})"

    def email_display(self):
        if self.email:
            return self.email
        if self.user_id and self.user and self.user.email:
            return self.user.email
        return None

    def telefono_display(self):
        if self.telefono:
            return self.telefono
        if self.user_id and self.user and getattr(self.user, 'telefono', None):
            return self.user.telefono
        return None

    @property
    def nombre_completo(self):
        primer_nombre = self.nombre or (self.user.first_name if self.user else '')
        apellido = self.apellido or (self.user.last_name if self.user else '')
        nombre_completo = f"{primer_nombre} {apellido}".strip()
        return nombre_completo or f"Médico {self.id}"


# Disponibilidad semanal del médico
class DisponibilidadMedico(models.Model):
    DIAS_SEMANA = [
        (0, 'Lunes'), (1, 'Martes'), (2, 'Miércoles'), (3, 'Jueves'), (4, 'Viernes'), (5, 'Sábado'), (6, 'Domingo')
    ]

    medico = models.ForeignKey(Medico, on_delete=models.CASCADE, related_name='disponibilidades')
    dia_semana = models.IntegerField(choices=DIAS_SEMANA)
    hora_inicio = models.TimeField(default=time(8, 0))
    hora_fin = models.TimeField(default=time(17, 0))
    duracion_slot_min = models.PositiveIntegerField(default=20)
    tipo = models.CharField(max_length=10, choices=[('CONSULTA', 'Consulta'), ('ESTUDIO', 'Estudio')], default='CONSULTA')
    recurso = models.ForeignKey('turnos.Recurso', null=True, blank=True, on_delete=models.PROTECT, related_name='horarios_medicos')
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Disponibilidad de Médico'
        verbose_name_plural = 'Disponibilidades de Médico'
        ordering = ['medico', 'dia_semana', 'hora_inicio']
        unique_together = ('medico', 'dia_semana', 'hora_inicio', 'hora_fin')

    def __str__(self):
        return f"{self.medico} - {self.get_dia_semana_display()} {self.hora_inicio}-{self.hora_fin} ({self.duracion_slot_min}m)"


# Excepciones puntuales (bloqueos o cambios de horario por fecha)
class ExcepcionMedico(models.Model):
    TIPO = [
        ('BLOQUEO', 'No atiende'),
        ('AJUSTE', 'Ajuste horario'),
    ]

    medico = models.ForeignKey(Medico, on_delete=models.CASCADE, related_name='excepciones')
    fecha = models.DateField()
    tipo = models.CharField(max_length=10, choices=TIPO, default='BLOQUEO')
    hora_inicio = models.TimeField(null=True, blank=True)
    hora_fin = models.TimeField(null=True, blank=True)
    motivo = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = 'Excepción de Médico'
        verbose_name_plural = 'Excepciones de Médico'
        ordering = ['medico', '-fecha']
        unique_together = ('medico', 'fecha', 'tipo', 'hora_inicio', 'hora_fin')

    def __str__(self):
        rango = f" {self.hora_inicio}-{self.hora_fin}" if self.hora_inicio and self.hora_fin else ''
        return f"{self.medico} - {self.fecha} {self.tipo}{rango}"


class Feriado(models.Model):
    """Día no laborable institucional: cierra la agenda de turnos para todos los médicos."""

    fecha = models.DateField(unique=True)
    nombre = models.CharField(max_length=200)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Feriado'
        verbose_name_plural = 'Feriados'
        ordering = ['-fecha']

    def __str__(self):
        estado = '' if self.activo else ' (inactivo)'
        return f"{self.fecha} — {self.nombre}{estado}"


class LicenciaMedico(models.Model):
    """Ausencia de un médico: cierra su agenda de turnos en el rango de fechas."""

    class Motivo(models.TextChoices):
        LICENCIA_MEDICA = 'LICENCIA_MEDICA', 'Licencia médica'
        CONGRESO = 'CONGRESO', 'Congreso'
        ESTUDIO = 'ESTUDIO', 'Estudio'
        PERSONAL = 'PERSONAL', 'Asuntos personales'
        OTRO = 'OTRO', 'Otro'

    medico = models.ForeignKey(
        Medico,
        on_delete=models.CASCADE,
        related_name='licencias',
        verbose_name='Médico / profesional',
    )
    fecha_inicio = models.DateField(verbose_name='Fecha inicio')
    fecha_fin = models.DateField(verbose_name='Fecha fin')
    motivo = models.CharField(
        max_length=30,
        choices=Motivo.choices,
        verbose_name='Motivo',
    )
    detalle = models.CharField(
        max_length=200,
        blank=True,
        verbose_name='Detalle',
        help_text='Opcional (p. ej. nombre del congreso).',
    )
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Licencia de médico'
        verbose_name_plural = 'Licencias de médicos'
        ordering = ['-fecha_inicio', '-id']
        indexes = [
            # Nombres explícitos = los creados por 0013 (evita un RenameIndex espurio).
            models.Index(
                fields=['medico', 'fecha_inicio', 'fecha_fin'],
                name='medicos_lic_medico__a1b2c3_idx',
            ),
            models.Index(
                fields=['activo', 'fecha_inicio', 'fecha_fin'],
                name='medicos_lic_activo__d4e5f6_idx',
            ),
        ]

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({
                'fecha_fin': 'La fecha fin no puede ser anterior a la fecha inicio.',
            })

    def __str__(self):
        estado = '' if self.activo else ' (inactiva)'
        return (
            f"{self.medico_id} {self.fecha_inicio}→{self.fecha_fin} "
            f"{self.get_motivo_display()}{estado}"
        )