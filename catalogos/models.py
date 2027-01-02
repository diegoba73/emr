from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import connection, models, transaction


class CatalogoCIE10Protegido(Exception):
    """Escritura ajena al comando de ediciones sobre un catálogo CIE-10 ya versionado."""

    def __init__(self):
        super().__init__(
            'El catálogo CIE-10 está versionado y es de solo lectura. '
            'Se modifica únicamente con el comando de actualización de ediciones.'
        )


def catalogo_cie10_versionado() -> bool:
    """True desde la primera aplicación de una edición, aunque después se haya revertido."""
    return EdicionCIE10.objects.exists()


@contextmanager
def escritura_catalogo_cie10():
    """
    Permite una escritura común solo mientras el catálogo no esté versionado.

    En PostgreSQL toma antes el bloqueo de tabla: si el comando de ediciones está
    corriendo, espera a que termine y recién entonces decide.
    """
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            tabla = connection.ops.quote_name(DiagnosticoCIE10._meta.db_table)
            with connection.cursor() as cursor:
                cursor.execute(f'LOCK TABLE {tabla} IN ROW EXCLUSIVE MODE')
        if catalogo_cie10_versionado():
            raise CatalogoCIE10Protegido()
        yield


class DiagnosticoCIE10QuerySet(models.QuerySet):
    """Las operaciones masivas respetan la misma protección que ``save`` y ``delete``."""

    def update(self, **kwargs):
        with escritura_catalogo_cie10():
            return super().update(**kwargs)
    update.alters_data = True

    def delete(self):
        with escritura_catalogo_cie10():
            return super().delete()
    delete.alters_data = True
    delete.queryset_only = True

    def bulk_create(self, objs, *args, **kwargs):
        with escritura_catalogo_cie10():
            return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, *args, **kwargs):
        with escritura_catalogo_cie10():
            return super().bulk_update(objs, fields, *args, **kwargs)
    bulk_update.alters_data = True


class DiagnosticoCIE10(models.Model):
    """
    Diagnósticos CIE-10 estandarizados.

    Con el catálogo versionado, el contenido de cada ficha es inmutable: una edición
    agrega filas y desactiva las reemplazadas, que los registros clínicos siguen usando.
    """
    codigo = models.CharField(max_length=10, verbose_name="Código CIE-10")
    version = models.CharField(
        max_length=20,
        blank=True,
        default='',
        editable=False,
        verbose_name="Edición",
        help_text="Edición que incorporó la ficha. Vacío: catálogo anterior al versionado.",
    )
    descripcion = models.TextField(verbose_name="Descripción")
    categoria = models.CharField(max_length=100, verbose_name="Categoría")
    # Nuevos campos del CSV
    capitulo = models.CharField(max_length=100, verbose_name="Capítulo", blank=True, null=True)
    enfermedad = models.CharField(max_length=200, verbose_name="Enfermedad", blank=True, null=True)
    tipo_enfermedad = models.CharField(max_length=200, verbose_name="Tipo de Enfermedad", blank=True, null=True)
    activo = models.BooleanField(default=True, verbose_name="Activo")

    objects = DiagnosticoCIE10QuerySet.as_manager()

    class Meta:
        verbose_name = "Diagnóstico CIE-10"
        verbose_name_plural = "Diagnósticos CIE-10"
        ordering = ['codigo']
        indexes = [
            models.Index(fields=['descripcion'], name='cie10_descripcion_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['codigo', 'version'], name='cie10_codigo_version_uniq'
            ),
            models.UniqueConstraint(
                fields=['codigo'],
                condition=models.Q(activo=True),
                name='cie10_codigo_activo_uniq',
            ),
        ]

    def __str__(self):
        return f"{self.codigo} - {self.descripcion[:50]}"

    def clean(self):
        super().clean()
        # Los formularios excluyen ``version`` y con ella esa restricción única.
        iguales = DiagnosticoCIE10.objects.filter(codigo=self.codigo, version=self.version)
        if iguales.exclude(pk=self.pk).exists():
            raise ValidationError('Ya existe un diagnóstico CIE-10 con este código.')

    def save(self, *args, **kwargs):
        with escritura_catalogo_cie10():
            return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with escritura_catalogo_cie10():
            return super().delete(*args, **kwargs)


class EdicionCIE10QuerySet(models.QuerySet):
    def delete(self):
        raise CatalogoCIE10Protegido()
    delete.alters_data = True
    delete.queryset_only = True


class EdicionCIE10(models.Model):
    """Registro de una edición aplicada: fuente, hashes, balance e historial."""

    ESTADO_APLICADA = 'APLICADA'
    ESTADO_REVERTIDA = 'REVERTIDA'
    ESTADO_CHOICES = [
        (ESTADO_APLICADA, 'Aplicada'),
        (ESTADO_REVERTIDA, 'Revertida'),
    ]

    version = models.CharField(max_length=20, unique=True, verbose_name="Edición")
    version_base = models.CharField(max_length=20, verbose_name="Edición base")
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, verbose_name="Estado")
    fuente_url = models.URLField(max_length=500, verbose_name="Fuente")
    fuente_version = models.CharField(max_length=20, verbose_name="Versión del documento")
    fuente_fecha = models.DateField(verbose_name="Fecha del documento")
    hoja = models.CharField(max_length=100, verbose_name="Hoja")
    archivo_sha256 = models.CharField(max_length=64, verbose_name="SHA-256 del archivo")
    base_sha256 = models.CharField(max_length=64, verbose_name="SHA-256 del archivo base")
    huella_base = models.CharField(max_length=64, verbose_name="Huella del catálogo base")
    huella_final = models.CharField(max_length=64, verbose_name="Huella del catálogo final")
    balance = models.JSONField(verbose_name="Balance")
    historial = models.JSONField(default=list, verbose_name="Historial")
    aplicada_en = models.DateTimeField(verbose_name="Última aplicación")
    revertida_en = models.DateTimeField(blank=True, null=True, verbose_name="Última reversión")

    objects = EdicionCIE10QuerySet.as_manager()

    class Meta:
        verbose_name = "Edición CIE-10"
        verbose_name_plural = "Ediciones CIE-10"
        ordering = ['-aplicada_en']

    def __str__(self):
        return f"{self.version} ({self.get_estado_display()})"

    def delete(self, *args, **kwargs):
        raise CatalogoCIE10Protegido()


class Medicamento(models.Model):
    """Catálogo de medicamentos"""
    nombre = models.CharField(max_length=200, verbose_name="Nombre del Medicamento")
    principio_activo = models.CharField(max_length=200, verbose_name="Principio Activo")
    presentacion = models.CharField(max_length=100, verbose_name="Presentación")
    concentracion = models.CharField(max_length=50, verbose_name="Concentración")
    via_administracion = models.CharField(max_length=50, verbose_name="Vía de Administración")
    codigo_atc = models.CharField(max_length=20, blank=True, null=True, verbose_name="Código ATC")
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Medicamento"
        verbose_name_plural = "Medicamentos"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.nombre} ({self.principio_activo}) {self.concentracion}"


class CentroAtencion(models.Model):
    """Centros de atención médica"""
    nombre = models.CharField(max_length=200, verbose_name="Nombre del Centro")
    tipo = models.CharField(
        max_length=20,
        choices=[
            ('HOSPITAL', 'Hospital'),
            ('CLINICA', 'Clínica'),
            ('CONSULTORIO', 'Consultorio'),
            ('CENTRO_SALUD', 'Centro de Salud'),
            ('LABORATORIO', 'Laboratorio')
        ],
        verbose_name="Tipo de Centro"
    )
    direccion = models.TextField(verbose_name="Dirección")
    telefono = models.CharField(max_length=20, verbose_name="Teléfono")
    email = models.EmailField(verbose_name="Email")
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Centro de Atención"
        verbose_name_plural = "Centros de Atención"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.nombre} ({self.get_tipo_display()})"

# NUEVO: Modelo para Centros Físicos
class CentroFisico(models.Model):
    """Centros físicos de la clínica"""
    CENTRO_CHOICES = [
        ('CEHTA', 'CEHTA - Centro de Atención Ambulatoria'),
        ('PUEBLO_DE_LUIS', 'PUEBLO DE LUIS - Instituto Cardiológico con Internación'),
    ]
    
    codigo = models.CharField(
        max_length=20,
        choices=CENTRO_CHOICES,
        unique=True,
        verbose_name="Código del Centro"
    )
    nombre = models.CharField(max_length=100, verbose_name="Nombre del Centro")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    direccion = models.TextField(blank=True, null=True, verbose_name="Dirección")
    telefono = models.CharField(max_length=20, blank=True, null=True, verbose_name="Teléfono")
    activo = models.BooleanField(default=True, verbose_name="Centro Activo")
    
    class Meta:
        verbose_name = "Centro Físico"
        verbose_name_plural = "Centros Físicos"
        ordering = ['codigo']
    
    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

# NUEVO: Modelo para Tipos de Atención
class TipoAtencion(models.Model):
    """Tipos de atención médica disponibles"""
    TIPO_CHOICES = [
        # CEHTA
        ('AMBULATORIA', 'Atención Ambulatoria'),
        
        # ICPL
        ('GUARDIA_CARDIOLOGICA', 'Guardia Cardiológica'),
        ('INTERNACION_UCO', 'Internación UCO (Terapia Intensiva)'),
        ('INTERNACION_UCE', 'Internación UCE (Observación/Intermedia)'),
        ('CIRUGIA_AMBULATORIA', 'Cirugía Ambulatoria'),
        ('CIRUGIA_COMPLEJA', 'Cirugía Compleja con Internación'),
    ]
    
    codigo = models.CharField(
        max_length=30,
        choices=TIPO_CHOICES,
        unique=True,
        verbose_name="Código del Tipo"
    )
    nombre = models.CharField(max_length=100, verbose_name="Nombre del Tipo")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    centro_fisico = models.ForeignKey(
        CentroFisico,
        on_delete=models.CASCADE,
        related_name='tipos_atencion',
        verbose_name="Centro Físico"
    )
    requiere_internacion = models.BooleanField(default=False, verbose_name="Requiere Internación")
    es_urgencia = models.BooleanField(default=False, verbose_name="Es Urgencia/Emergencia")
    activo = models.BooleanField(default=True, verbose_name="Tipo Activo")
    
    class Meta:
        verbose_name = "Tipo de Atención"
        verbose_name_plural = "Tipos de Atención"
        ordering = ['centro_fisico', 'codigo']
    
    def __str__(self):
        return f"{self.nombre} ({self.centro_fisico.codigo})"

# NUEVO: Modelo para Áreas/Unidades de Internación
class AreaInternacion(models.Model):
    """Áreas específicas de internación"""
    AREA_CHOICES = [
        ('UCO', 'UCO - Unidad de Cuidados Intensivos'),
        ('UCE', 'UCE - Unidad de Cuidados Especiales'),
        ('PISO_GENERAL', 'Piso General'),
        ('CIRUGIA', 'Área de Cirugía'),
    ]
    
    codigo = models.CharField(
        max_length=20,
        choices=AREA_CHOICES,
        unique=True,
        verbose_name="Código del Área"
    )
    nombre = models.CharField(max_length=100, verbose_name="Nombre del Área")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    centro_fisico = models.ForeignKey(
        CentroFisico,
        on_delete=models.CASCADE,
        related_name='areas_internacion',
        verbose_name="Centro Físico"
    )
    capacidad_camas = models.PositiveIntegerField(default=0, verbose_name="Capacidad de Camas")
    activo = models.BooleanField(default=True, verbose_name="Área Activa")
    
    class Meta:
        verbose_name = "Área de Internación"
        verbose_name_plural = "Áreas de Internación"
        ordering = ['centro_fisico', 'codigo']
    
    def __str__(self):
        return f"{self.nombre} ({self.centro_fisico.codigo})"

# NUEVO: Modelo para Camas de Internación
class CamaInternacion(models.Model):
    """Camas específicas en áreas de internación"""
    ESTADO_CHOICES = [
        ('DISPONIBLE', 'Disponible'),
        ('OCUPADA', 'Ocupada'),
        ('MANTENIMIENTO', 'En Mantenimiento'),
        ('RESERVADA', 'Reservada'),
    ]
    
    numero = models.CharField(max_length=20, verbose_name="Número de Cama")
    area = models.ForeignKey(
        AreaInternacion,
        on_delete=models.CASCADE,
        related_name='camas',
        verbose_name="Área"
    )
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_CHOICES,
        default='DISPONIBLE',
        verbose_name="Estado de la Cama"
    )
    tipo_cama = models.CharField(
        max_length=50,
        choices=[
            ('ESTANDAR', 'Cama Estándar'),
            ('UCI', 'Cama UCI'),
            ('UCE', 'Cama UCE'),
            ('POST_QUIRURGICA', 'Cama Post-Quirúrgica'),
        ],
        default='ESTANDAR',
        verbose_name="Tipo de Cama"
    )
    activa = models.BooleanField(default=True, verbose_name="Cama Activa")
    
    class Meta:
        verbose_name = "Cama de Internación"
        verbose_name_plural = "Camas de Internación"
        ordering = ['area', 'numero']
        unique_together = ['area', 'numero']
    
    def __str__(self):
        return f"Cama {self.numero} - {self.area.nombre} ({self.area.centro_fisico.codigo})"


class EstudioDiagnostico(models.Model):
    """Catálogo simplificado de estudios/diagnósticos disponibles."""

    nombre = models.CharField(max_length=255, unique=True, verbose_name="Nombre del Estudio")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Estudio Diagnóstico"
        verbose_name_plural = "Estudios Diagnóstico"
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class ProcedimientoCatalogo(models.Model):
    """Listado simplificado de procedimientos (no quirúrgicos / legacy)."""

    class ClasificacionQuirurgica(models.TextChoices):
        SIN_ASIGNAR = "SIN_ASIGNAR", "Sin asignar"
        NO_QUIRURGICO = "NO_QUIRURGICO", "No quirúrgico"
        QUIRURGICO = "QUIRURGICO", "Quirúrgico"

    nombre = models.CharField(max_length=255, unique=True, verbose_name="Nombre del Procedimiento")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    # Históricos / ítems sin revisión: SIN_ASIGNAR. Altas nuevas de solicitudes
    # PROCEDIMIENTO/CIRUGIA (Etapa A2+) exigirán clasificación explícita.
    clasificacion_quirurgica = models.CharField(
        max_length=20,
        choices=ClasificacionQuirurgica.choices,
        default=ClasificacionQuirurgica.SIN_ASIGNAR,
        db_index=True,
        verbose_name="Clasificación quirúrgica",
    )

    class Meta:
        verbose_name = "Procedimiento"
        verbose_name_plural = "Procedimientos"
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class CirugiaEspecialidad(models.Model):
    """Especialidad del catálogo quirúrgico (CIRUGIA). Independiente de medicos.Especialidad."""

    nombre = models.CharField(max_length=200, unique=True)
    activo = models.BooleanField(default=True, db_index=True)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Especialidad quirúrgica"
        verbose_name_plural = "Especialidades quirúrgicas"
        ordering = ['orden', 'nombre']

    def __str__(self):
        return self.nombre


class CirugiaProcedimiento(models.Model):
    """Procedimiento quirúrgico bajo una especialidad del catálogo CIRUGIA."""

    especialidad = models.ForeignKey(
        CirugiaEspecialidad,
        on_delete=models.PROTECT,
        related_name='procedimientos',
    )
    nombre = models.CharField(max_length=255)
    activo = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Procedimiento quirúrgico"
        verbose_name_plural = "Procedimientos quirúrgicos"
        ordering = ['nombre']
        constraints = [
            models.UniqueConstraint(
                fields=['especialidad', 'nombre'],
                name='uniq_cirugia_proc_esp_nombre',
            ),
        ]

    def __str__(self):
        return f'{self.especialidad.nombre} — {self.nombre}'


class CirugiaAbordaje(models.Model):
    """Abordaje opcional de un procedimiento quirúrgico (p. ej. Laparoscópica)."""

    procedimiento = models.ForeignKey(
        CirugiaProcedimiento,
        on_delete=models.CASCADE,
        related_name='abordajes',
    )
    nombre = models.CharField(max_length=200)
    activo = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Abordaje quirúrgico"
        verbose_name_plural = "Abordajes quirúrgicos"
        ordering = ['nombre']
        constraints = [
            models.UniqueConstraint(
                fields=['procedimiento', 'nombre'],
                name='uniq_cirugia_abr_proc_nombre',
            ),
        ]

    def __str__(self):
        return f'{self.procedimiento.nombre} — {self.nombre}'
