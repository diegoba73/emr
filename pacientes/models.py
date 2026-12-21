from django.db import models
from django.conf import settings

from pacientes.texto import aplicar_mayusculas_paciente, normalizar_texto_paciente


class ObraSocial(models.Model):
    """Catálogo formal de obras sociales (incl. PARTICULAR = sin cobertura)."""

    codigo = models.CharField(max_length=80, unique=True, verbose_name='Código')
    nombre = models.CharField(max_length=150, verbose_name='Nombre')
    activo = models.BooleanField(default=True, db_index=True, verbose_name='Activo')
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Obra social'
        verbose_name_plural = 'Obras sociales'
        ordering = ['nombre', 'codigo']

    def __str__(self):
        return self.nombre or self.codigo

    def save(self, *args, **kwargs):
        self.codigo = (self.codigo or '').strip().upper()
        self.nombre = (self.nombre or '').strip() or self.codigo
        super().save(*args, **kwargs)


class Paciente(models.Model):
    """
    Modelo para pacientes del sistema.
    Almacena TODA la información del paciente directamente en esta tabla.
    La relación con User es opcional.
    """
    # Relación con el usuario del sistema (OPCIONAL)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='paciente',
        verbose_name="Usuario del Sistema",
        blank=True,
        null=True
    )
    
    # Información personal del paciente (almacenada directamente en esta tabla)
    nombre = models.CharField(max_length=100, verbose_name="Nombre", null=True, blank=True)
    apellido = models.CharField(max_length=100, verbose_name="Apellido", null=True, blank=True)
    dni = models.CharField(max_length=20, unique=True, verbose_name="DNI / Documento")
    es_control_ambiental = models.BooleanField(
        default=False,
        db_default=False,
        db_index=True,
        verbose_name="Control ambiental",
        help_text=(
            "Ficha que no es una persona (p. ej. UCO 4 / BOX) usada para pedir "
            "cultivos ambientales. Admite números en el nombre y no exige DNI real "
            "ni fecha de nacimiento."
        ),
    )
    fecha_nacimiento = models.DateField(blank=True, null=True, verbose_name="Fecha de Nacimiento")
    sexo = models.CharField(
        max_length=1,
        choices=[('M', 'Masculino'), ('F', 'Femenino'), ('O', 'Otro')],
        blank=True,
        null=True,
        verbose_name="Sexo"
    )
    estado_civil = models.CharField(
        max_length=30,
        blank=True,
        default='',
        verbose_name="Estado civil",
    )
    telefono = models.CharField(max_length=20, blank=True, null=True, verbose_name="Teléfono")
    email = models.EmailField(blank=True, null=True, verbose_name="Email")
    direccion = models.TextField(blank=True, null=True, verbose_name="Dirección")
    
    # Información de obra social (FK al catálogo; espejo de afiliación principal)
    obra_social = models.ForeignKey(
        ObraSocial,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='pacientes',
        verbose_name='Obra Social',
    )
    numero_afiliado = models.CharField(max_length=50, blank=True, null=True, verbose_name="Número de Afiliado")
    plan_obra_social = models.CharField(
        max_length=80,
        blank=True,
        default='',
        verbose_name='Plan de obra social',
        help_text='Plan de la cobertura principal (obligatorio si no es PARTICULAR al reservar desde la app).',
    )
    familiar_nombre = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name="Familiar (nombre y apellido)",
    )
    familiar_telefono = models.CharField(
        max_length=30,
        blank=True,
        default='',
        verbose_name="Teléfono del familiar",
    )
    
    # Información médica
    observaciones = models.TextField(blank=True, null=True, verbose_name="Observaciones")
    antecedentes_personales = models.TextField(blank=True, null=True, verbose_name="Antecedentes Personales Relevantes")
    antecedentes_familiares = models.TextField(blank=True, null=True, verbose_name="Antecedentes Familiares Relevantes")
    
    # Metadatos del registro
    fecha_registro = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Registro")
    ultima_actualizacion = models.DateTimeField(auto_now=True, verbose_name="Última Actualización")

    # Trazabilidad operativa (usuario staff que creó/modificó la ficha; distinto de ``user`` portal)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pacientes_creados",
        verbose_name="Creado por",
        help_text="Usuario operador que dio de alta la ficha (no la cuenta portal del paciente).",
    )
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pacientes_modificados",
        verbose_name="Modificado por",
        help_text="Último usuario operador que modificó la ficha.",
    )

    class Meta:
        verbose_name = "Paciente"
        verbose_name_plural = "Pacientes"
        ordering = ['apellido', 'nombre']
        indexes = [
            models.Index(fields=['apellido'], name='paciente_apellido_idx'),
            models.Index(fields=['nombre'], name='paciente_nombre_idx'),
        ]

    def __str__(self):
        return f"{self.apellido}, {self.nombre} ({self.dni})"

    def save(self, *args, **kwargs):
        aplicar_mayusculas_paciente(self)
        super().save(*args, **kwargs)

    @property
    def nombre_completo(self):
        """Nombre completo del paciente. Tolera valores ``None``.

        Si ``nombre`` y ``apellido`` están vacíos, devuelve ``"Paciente {dni}"``
        para que la UI nunca muestre la cadena literal ``"None None"``.
        """
        nombre = (self.nombre or "").strip()
        apellido = (self.apellido or "").strip()
        completo = f"{nombre} {apellido}".strip()
        return completo or f"Paciente {self.dni}"

    @property
    def edad(self):
        """Calcula la edad del paciente en años cumplidos.

        Devuelve ``None`` si no hay fecha de nacimiento. Si la fecha es futura,
        el resultado puede ser ``0`` o negativo (caso borde explícito).
        """
        fecha_nac = self.fecha_nacimiento
        if not fecha_nac:
            return None
        from datetime import date

        today = date.today()
        return today.year - fecha_nac.year - (
            (today.month, today.day) < (fecha_nac.month, fecha_nac.day)
        )


class PacienteAfiliacion(models.Model):
    """Afiliación a obra social de un paciente (FK al catálogo).

    ``Paciente.obra_social`` / ``numero_afiliado`` siguen siendo el espejo de la
    afiliación principal para compatibilidad (SEROS, serializers livianos, PDF
    de órdenes sin snapshot).
    """

    paciente = models.ForeignKey(
        Paciente,
        on_delete=models.CASCADE,
        related_name="afiliaciones",
        verbose_name="Paciente",
    )
    obra_social = models.ForeignKey(
        ObraSocial,
        on_delete=models.PROTECT,
        related_name='afiliaciones',
        verbose_name='Obra Social',
    )
    numero_afiliado = models.CharField(
        max_length=50,
        blank=True,
        default="",
        verbose_name="Número de Afiliado",
    )
    plan = models.CharField(
        max_length=80,
        blank=True,
        default='',
        verbose_name='Plan',
        help_text='Plan de la obra social (obligatorio para coberturas no PARTICULAR en reserva app).',
    )
    es_principal = models.BooleanField(default=False, verbose_name="Principal")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    creado_en = models.DateTimeField(auto_now_add=True, verbose_name="Creado en")
    actualizado_en = models.DateTimeField(auto_now=True, verbose_name="Actualizado en")

    class Meta:
        verbose_name = "Afiliación de paciente"
        verbose_name_plural = "Afiliaciones de paciente"
        ordering = ["-es_principal", "obra_social__nombre", "id"]
        indexes = [
            models.Index(fields=["paciente", "activo"], name="pac_afil_pac_act_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["paciente"],
                condition=models.Q(es_principal=True, activo=True),
                name="pac_afil_una_principal_activa",
            ),
        ]

    def __str__(self):
        marca = " *" if self.es_principal else ""
        os_label = self.obra_social.nombre if self.obra_social_id else '?'
        return f"{os_label} ({self.numero_afiliado or 's/n'}){marca}"

    def save(self, *args, **kwargs):
        self.numero_afiliado = normalizar_texto_paciente(self.numero_afiliado) or ""
        self.plan = normalizar_texto_paciente(self.plan) or ""
        super().save(*args, **kwargs)


class ProblemaClinico(models.Model):
    """Problema / diagnóstico clínico del paciente (lista de problemas).

    A lo sumo un problema ``ACTIVO`` con ``es_principal=True`` por paciente.
    Ese principal alimenta el snapshot de diagnóstico en órdenes LIMS nuevas.
    La evolución A→B es opcional: puede permanecer en A indefinidamente.
    """

    ESTADO_ACTIVO = "ACTIVO"
    ESTADO_RESUELTO = "RESUELTO"
    ESTADO_CHOICES = [
        (ESTADO_ACTIVO, "Activo"),
        (ESTADO_RESUELTO, "Resuelto"),
    ]

    paciente = models.ForeignKey(
        Paciente,
        on_delete=models.CASCADE,
        related_name="problemas_clinicos",
        verbose_name="Paciente",
    )
    texto = models.CharField(max_length=500, verbose_name="Diagnóstico / problema")
    diagnostico_cie = models.ForeignKey(
        "catalogos.DiagnosticoCIE10",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="problemas_clinicos",
        verbose_name="CIE-10",
    )
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_CHOICES,
        default=ESTADO_ACTIVO,
        verbose_name="Estado",
    )
    es_principal = models.BooleanField(default=False, verbose_name="Principal")
    notas = models.TextField(blank=True, default="", verbose_name="Notas")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="problemas_clinicos_creados",
        verbose_name="Creado por",
    )
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="problemas_clinicos_modificados",
        verbose_name="Modificado por",
    )
    creado_en = models.DateTimeField(auto_now_add=True, verbose_name="Creado en")
    actualizado_en = models.DateTimeField(auto_now=True, verbose_name="Actualizado en")
    resuelto_en = models.DateTimeField(null=True, blank=True, verbose_name="Resuelto en")

    class Meta:
        verbose_name = "Problema clínico"
        verbose_name_plural = "Problemas clínicos"
        ordering = ["-es_principal", "-actualizado_en", "id"]
        indexes = [
            models.Index(
                fields=["paciente", "estado"],
                name="pac_prob_pac_est_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["paciente"],
                condition=models.Q(es_principal=True, estado="ACTIVO"),
                name="pac_prob_una_principal_activa",
            ),
        ]

    def __str__(self):
        marca = " *" if self.es_principal else ""
        return f"{self.texto[:60]}{marca} ({self.estado})"

    def display_texto(self) -> str:
        cie = self.diagnostico_cie
        if cie is not None:
            codigo = (cie.codigo or "").strip()
            desc = (cie.descripcion or "").strip()
            if codigo and desc:
                return f"{codigo} - {desc}"
            if codigo:
                return codigo
            if desc:
                return desc
        return (self.texto or "").strip()
