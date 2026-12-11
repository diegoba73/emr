"""
Modelos para el sistema LIMS (Laboratory Information Management System).
Soporta flujo mixto: Digital (EMR) y Papel (recetas externas).
"""
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.conf import settings
from pacientes.models import Paciente
from medicos.models import Medico

from .origen_solicitud import ORIGEN_CHOICES, AMBULATORIO_CEHTA as ORIGEN_DEFAULT
from .obra_social import ESTADO_OBRA_SOCIAL_CHOICES


# ============================================================================
# MODELOS DE INFRAESTRUCTURA
# ============================================================================

class TipoMuestra(models.Model):
    """
    Tipos de muestras biológicas (sangre, orina, etc.).
    """
    codigo = models.CharField(max_length=64, unique=True, verbose_name="Código")
    nombre = models.CharField(max_length=200, verbose_name="Nombre")
    color_tubo = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Color del Tubo",
        help_text="Útil para UI (ej: Rojo, Azul, Verde)"
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Tipo de Muestra"
        verbose_name_plural = "Tipos de Muestra"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


class TipoExamen(models.Model):
    """
    Análisis individual (ej: "Glucosa", "Hemoglobina").
    """
    TIPO_RESULTADO_CHOICES = [
        ("TEXTO", "Texto"),
        ("NUMERICO", "Numérico"),
        ("CUALITATIVO", "Cualitativo"),
    ]

    codigo = models.CharField(max_length=20, unique=True, verbose_name="Código")
    codigo_nbu = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        db_index=True,
        verbose_name="Código NBU",
        help_text=(
            "Código del Nomenclador Bioquímico Único (CUBRA). "
            "Es distinto del código interno/IACA del campo «código»."
        ),
    )
    ub_nbu = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="U.B. (NBU)",
        help_text=(
            "Unidades bioquímicas del nomenclador para ese código NBU. "
            "No confundir con la unidad analítica (mg/dL, g/L, etc.)."
        ),
    )
    nombre = models.CharField(max_length=200, verbose_name="Nombre")
    abreviatura = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        verbose_name="Abreviatura"
    )
    tipo_muestra_requerida = models.ForeignKey(
        TipoMuestra,
        on_delete=models.CASCADE,
        related_name='tipos_examen',
        verbose_name="Tipo de Muestra Requerida"
    )
    tipo_contenedor = models.ForeignKey(
        "laboratorio.TipoContenedor",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tipos_examen",
        verbose_name="Tipo de tubo / contenedor",
        help_text="Tubo físico requerido para la extracción (EDTA, Citrato, Heparina, Suero, etc.).",
    )
    seccion = models.ForeignKey(
        "laboratorio.SeccionLaboratorio",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tipos_examen",
        verbose_name="Sección",
    )
    equipo_analizador = models.ForeignKey(
        "laboratorio.EquipoAnalizador",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tipos_examen",
        verbose_name="Equipo analizador",
        help_text="Analizador donde se procesa esta determinación (CM260, Sysmex, etc.).",
    )
    tipo_resultado = models.CharField(
        max_length=32,
        choices=TIPO_RESULTADO_CHOICES,
        default="TEXTO",
        verbose_name="Tipo de resultado",
    )
    metodo = models.CharField(
        max_length=120,
        blank=True,
        default="",
        verbose_name="Método analítico",
        help_text="Método utilizado para el análisis (ej: 'Enzimático colorimétrico').",
    )
    unidad_default = models.CharField(
        max_length=32,
        blank=True,
        default="",
        verbose_name="Unidad por defecto",
    )
    precio = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        verbose_name="Precio"
    )
    rango_referencia_texto = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Rango de Referencia (Texto)",
        help_text="Para imprimir en informe (ej: '70-100 mg/dL')"
    )
    campos_detalle = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Campos de detalle (informe)",
        help_text=(
            "Lista ordenada de {etiqueta, valor} del catálogo para imprimir "
            "(ej. Alergeno). Vacío = no se imprime nada extra."
        ),
    )
    tabla_interpretacion = models.JSONField(
        null=True,
        blank=True,
        verbose_name="Tabla de interpretación",
        help_text=(
            "Tabla configurable {titulo?, columnas[], filas[][]} para el informe. "
            "Null/vacío = sin tabla."
        ),
    )
    rango_min = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Rango mínimo",
    )
    rango_max = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Rango máximo",
    )
    valor_critico_min = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Valor crítico mínimo",
    )
    valor_critico_max = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Valor crítico máximo",
    )
    permite_resultado_texto = models.BooleanField(
        default=True,
        verbose_name="Permite resultado textual",
    )
    requiere_muestra = models.BooleanField(
        default=False,
        verbose_name="Requiere muestra física",
        help_text=(
            "Si está activo, cargar-resultados exige muestra_id trazable "
            "para nuevas cargas/actualizaciones."
        ),
    )
    class ModoEntradaResultado(models.TextChoices):
        ESTANDAR = "ESTANDAR", "Estándar (texto o número)"
        TICKET_ENTERO = "TICKET_ENTERO", "Ticket analizador (entero sin decimal)"
        FORMULA_PORCENTAJE = "FORMULA_PORCENTAJE", "Fórmula leucocitaria (% directo, suma 100)"
        CALCULADO = "CALCULADO", "Calculado (no editable)"

    class FormatoInformeEntrada(models.TextChoices):
        DECIMAL_1 = "decimal1", "Un decimal (ej. 7.3)"
        ENTERO = "integer", "Entero directo (ej. 70)"
        ABSOLUTO = "absolute_int", "Entero absoluto (ej. 9300)"
        ABSOLUTO_MILLONES = "absolute_millions", "Millones (ej. 2.370.000)"

    modo_entrada = models.CharField(
        max_length=32,
        choices=ModoEntradaResultado.choices,
        default=ModoEntradaResultado.ESTANDAR,
        verbose_name="Modo de entrada de resultado",
        help_text="Define cómo el operador tipea el valor en carga de resultados.",
    )
    ticket_decimales = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="Decimales implícitos del ticket",
        help_text="Solo TICKET_ENTERO: cuántos decimales omite el operador (9.3 → 93 = 1).",
    )
    multiplicador_clinico = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        default=1,
        verbose_name="Multiplicador clínico",
        help_text="Valor ticket × multiplicador = valor numérico en unidad del catálogo.",
    )
    formato_informe_entrada = models.CharField(
        max_length=32,
        choices=FormatoInformeEntrada.choices,
        blank=True,
        default="",
        verbose_name="Formato en informe (entrada ticket)",
    )
    laboratorio_derivacion = models.ForeignKey(
        "laboratorio.LaboratorioDerivacion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tipos_examen",
        verbose_name="Laboratorio de derivación",
        help_text="Si está vacío, el examen se procesa en el laboratorio propio.",
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Tipo de Examen"
        verbose_name_plural = "Tipos de Examen"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

    def clean(self):
        super().clean()
        if self.rango_min is not None and self.rango_max is not None:
            if self.rango_min > self.rango_max:
                raise ValidationError(
                    {"rango_max": "rango_max debe ser mayor o igual que rango_min."}
                )
        if self.valor_critico_min is not None and self.valor_critico_max is not None:
            if self.valor_critico_min > self.valor_critico_max:
                raise ValidationError(
                    {
                        "valor_critico_max": (
                            "valor_critico_max debe ser mayor o igual que valor_critico_min."
                        )
                    }
                )
        if self.seccion_id:
            seccion = self.seccion
            if seccion and not seccion.activo:
                raise ValidationError(
                    {"seccion": "La sección de laboratorio debe estar activa."}
                )
        if self.modo_entrada in (
            self.ModoEntradaResultado.TICKET_ENTERO,
            self.ModoEntradaResultado.FORMULA_PORCENTAJE,
        ):
            if not self.formato_informe_entrada:
                raise ValidationError(
                    {
                        "formato_informe_entrada": (
                            "Obligatorio cuando el modo de entrada es ticket o fórmula."
                        )
                    }
                )
            if self.ticket_decimales > 4:
                raise ValidationError(
                    {"ticket_decimales": "Máximo 4 decimales implícitos."}
                )
        if self.modo_entrada in (
            self.ModoEntradaResultado.ESTANDAR,
            self.ModoEntradaResultado.CALCULADO,
        ):
            if self.ticket_decimales != 0:
                raise ValidationError(
                    {"ticket_decimales": "Debe ser 0 en modo estándar o calculado."}
                )


class PanelExamen(models.Model):
    """
    Perfil / panel de análisis (ej: Hemograma, Ionograma, Hepatograma).

    Se pide como una unidad; los resultados se cargan en cada ``TipoExamen``
    componente. El código NBU/U.B. del panel es el de facturación cuando se
    solicita el perfil completo (no la suma de los componentes).
    """
    codigo = models.CharField(max_length=20, unique=True, verbose_name="Código")
    nombre = models.CharField(max_length=200, verbose_name="Nombre")
    codigo_nbu = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        db_index=True,
        verbose_name="Código NBU",
        help_text=(
            "Código CUBRA del perfil (p. ej. Hemograma 660475, Ionograma sérico 660546). "
            "Distinto del código interno PAN_*."
        ),
    )
    ub_nbu = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="U.B. (NBU)",
        help_text=(
            "Unidades bioquímicas del nomenclador para el perfil. "
            "No confundir con la unidad analítica de cada componente."
        ),
    )
    tipos_examen = models.ManyToManyField(
        TipoExamen,
        related_name='paneles',
        blank=True,
        verbose_name="Tipos de Examen",
        help_text="Exámenes que componen este panel"
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        verbose_name = "Panel de Examen"
        verbose_name_plural = "Paneles de Examen"
        ordering = ['nombre']

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


# ============================================================================
# MODELOS TRANSACCIONALES (CORE DEL LAB)
# ============================================================================

class SolicitudExamen(models.Model):
    """
    La Orden de Laboratorio.
    Soporta flujo mixto: Digital (EMR) y Papel (recetas externas).
    """
    ESTADO_CHOICES = [
        ('PENDIENTE', 'Pendiente'),
        ('EN_PROCESO', 'En Proceso'),
        ('INFORMADO_PARCIAL', 'Informe parcial'),
        ('LISTO_PARA_VALIDAR', 'Listo para validar'),
        ('FINALIZADO', 'Finalizado'),
        ('CANCELADO', 'Cancelado'),
    ]

    # Identificador único generado automáticamente
    numero = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        null=True,
        verbose_name="Número de Protocolo",
        help_text="Generado automáticamente en formato LAB-YYYY-XXXXX"
    )

    # Paciente (link estricto al EMR)
    paciente = models.ForeignKey(
        Paciente,
        on_delete=models.CASCADE,
        related_name='solicitudes_examen',
        verbose_name="Paciente"
    )

    consulta_hc = models.ForeignKey(
        'historias_clinicas.Consulta',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitudes_laboratorio',
        verbose_name="Consulta asociada",
    )

    # Médico Híbrido (IMPORTANTE: soporta interno y externo)
    medico_interno = models.ForeignKey(
        Medico,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitudes_examen',
        verbose_name="Médico Interno",
        help_text="Médico del sistema EMR"
    )
    medico_externo_nombre = models.CharField(
        max_length=200,
        blank=True,
        null=True,
        verbose_name="Médico Externo",
        help_text="Nombre del médico para recetas en papel de médicos fuera de la clínica"
    )

    # Origen de la solicitud
    origen_solicitud = models.CharField(
        max_length=24,
        choices=ORIGEN_CHOICES,
        default=ORIGEN_DEFAULT,
        verbose_name="Origen clínico",
    )

    # Contenido: Exámenes y Paneles
    tipos_examen = models.ManyToManyField(
        TipoExamen,
        related_name='solicitudes',
        blank=True,
        verbose_name="Tipos de Examen"
    )
    paneles = models.ManyToManyField(
        PanelExamen,
        related_name='solicitudes',
        blank=True,
        verbose_name="Paneles de Examen"
    )

    # Estado
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_CHOICES,
        default='PENDIENTE',
        verbose_name="Estado"
    )
    estado_obra_social = models.CharField(
        max_length=24,
        choices=ESTADO_OBRA_SOCIAL_CHOICES,
        blank=True,
        default='',
        verbose_name="Estado obra social",
        help_text="Situación de cobertura: autorizado, debe orden, falta autorización o debe abonar.",
    )
    monto_debe_abonar = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Monto a abonar",
        help_text="Importe que debe abonar el paciente cuando estado_obra_social es DEBE_ABONAR.",
    )
    # Snapshot de OS al crear el pedido (nullable: órdenes previas usan ficha paciente).
    obra_social_orden = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Obra social (orden)",
        help_text="OS registrada al crear el pedido. Vacío → fallback a la ficha del paciente.",
    )
    afiliado_orden = models.CharField(
        max_length=50,
        blank=True,
        default="",
        verbose_name="N° afiliado (orden)",
        help_text="Afiliado registrado al crear el pedido. Vacío → fallback a la ficha del paciente.",
    )
    # Snapshot de diagnóstico al crear el pedido (lista de problemas / principal).
    diagnostico_orden = models.CharField(
        max_length=500,
        blank=True,
        default="",
        verbose_name="Diagnóstico (orden)",
        help_text="Dx congelado al crear el pedido. Vacío en órdenes legacy → cascada histórica.",
    )
    diagnostico_cie_orden = models.ForeignKey(
        "catalogos.DiagnosticoCIE10",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="solicitudes_examen_dx",
        verbose_name="CIE-10 (orden)",
    )

    # Fechas
    fecha_solicitud = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Fecha de Solicitud"
    )
    fecha_programada_toma = models.DateField(
        verbose_name="Fecha programada de toma",
        help_text="Día en que se debe realizar la extracción de la muestra.",
        default=timezone.localdate,
        db_index=True,
    )
    # Material de pedido (SANGRE, ORINA, LCR…). Null = orden legacy / mixta.
    material_pedido = models.CharField(
        max_length=40,
        blank=True,
        default="",
        db_index=True,
        verbose_name="Material de pedido",
        help_text=(
            "Código de material del catálogo de pedido (p. ej. SANGRE, ORINA). "
            "Vacío en órdenes históricas o mixtas previas al campo."
        ),
    )
    fecha_entrega_prometida = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de Entrega Prometida"
    )

    # Campos adicionales
    observaciones = models.TextField(
        blank=True,
        null=True,
        verbose_name="Observaciones"
    )

    fecha_informe_enviado = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha envío informe",
    )
    informe_enviado_email = models.BooleanField(
        default=False,
        verbose_name="Informe enviado por email",
    )
    informe_enviado_whatsapp = models.BooleanField(
        default=False,
        verbose_name="Informe enviado por WhatsApp",
    )
    informe_enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitudes_lims_informe_enviado',
        verbose_name="Informe enviado por",
    )
    informe_entrega_token = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        verbose_name="Token descarga informe",
    )
    informe_entrega_token_expira = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Expiración token descarga informe",
    )
    orden_grupos_informe = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Orden de grupos en informe",
        help_text="Lista de claves panel-{id} o resultado-{id} para el orden en el PDF.",
    )

    # Antropometría para FGe (CKiD U25). Solo si la ecuación lo requiere / complementario.
    TALLA_FUENTE_LAB = "LAB"
    TALLA_FUENTE_SIGNOS = "SIGNOS_VITALES"
    TALLA_FUENTE_CHOICES = [
        (TALLA_FUENTE_LAB, "Ingresada en laboratorio"),
        (TALLA_FUENTE_SIGNOS, "Signos vitales (confirmada)"),
    ]
    talla_m = models.DecimalField(
        max_digits=4,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name="Talla (m)",
        help_text="Talla en metros usada para CKiD U25. Null si no aplica o no cargada.",
    )
    talla_fecha = models.DateField(
        null=True,
        blank=True,
        verbose_name="Fecha de la talla",
        help_text="Fecha de medición; no posterior a la extracción.",
    )
    talla_fuente = models.CharField(
        max_length=24,
        choices=TALLA_FUENTE_CHOICES,
        blank=True,
        default="",
        verbose_name="Fuente de la talla",
    )
    talla_confirmada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="solicitudes_talla_confirmada",
        verbose_name="Talla confirmada por",
    )
    talla_confirmada_en = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Talla confirmada en",
    )

    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='solicitudes_examen_canceladas',
        verbose_name="Cancelado por",
    )
    fecha_cancelacion = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de cancelación",
    )
    motivo_cancelacion = models.TextField(
        blank=True,
        default="",
        verbose_name="Motivo de cancelación",
    )

    class Meta:
        verbose_name = "Solicitud de Examen"
        verbose_name_plural = "Solicitudes de Examen"
        ordering = ['numero']
        indexes = [
            models.Index(fields=['estado', 'fecha_solicitud']),
            models.Index(fields=['paciente', 'estado']),
            models.Index(
                fields=['estado', 'fecha_programada_toma'],
                name='laboratorio_estado_fpt_idx',
            ),
            models.Index(
                fields=['paciente', 'material_pedido', 'fecha_programada_toma'],
                name='laboratorio_pac_mat_fpt_idx',
            ),
        ]

    def __str__(self):
        numero_str = self.numero or f"Sin número ({self.id})"
        paciente_str = self.paciente.nombre_completo if self.paciente else "Sin paciente"
        return f"{numero_str} - {paciente_str}"

    def clean(self):
        """
        Validaciones personalizadas.
        La orden puede cancelarse aunque existan filas ResultadoExamen (p. ej. vacías al crear la orden).
        No cargar ni mutar resultados sobre solicitud cancelada: ver ResultadoExamen.clean().
        """
        if self.consulta_hc_id and self.paciente_id:
            if self.consulta_hc.historia_clinica_id != self.paciente_id:
                from django.core.exceptions import ValidationError
                raise ValidationError({
                    'consulta_hc': 'La consulta no pertenece al paciente de la orden.',
                })

    def save(self, *args, **kwargs):
        """
        Generador de Protocolo: Si no tiene número, asigna LAB-YYYY-XXXXX (secuencia compartida).

        El correlativo se consume solo tras validar y dentro de la misma transacción
        que el INSERT, para no quemar números si falla full_clean/persistencia.
        """
        from django.db import transaction
        from laboratorio.lab_codigo import next_protocolo

        with transaction.atomic():
            if not self.numero:
                self.full_clean()
                self.numero = next_protocolo()
                update_fields = kwargs.get("update_fields")
                if update_fields is not None:
                    kwargs["update_fields"] = list(set(update_fields) | {"numero"})
            else:
                self.full_clean()
            super().save(*args, **kwargs)

    @property
    def medico_display(self):
        """
        Retorna el nombre del médico (interno o externo) para display.
        Formato unificado LIMS: «Dr. Apellido, Nombre».
        """
        from laboratorio.display_names import format_medico_display

        return format_medico_display(
            self.medico_interno,
            externo_nombre=self.medico_externo_nombre,
            fallback="Sin médico asignado",
        )


class ResultadoExamen(models.Model):
    """
    Resultado de un examen individual dentro de una solicitud.
    """
    solicitud = models.ForeignKey(
        SolicitudExamen,
        on_delete=models.CASCADE,
        related_name='resultados',
        verbose_name="Solicitud"
    )
    tipo_examen = models.ForeignKey(
        TipoExamen,
        on_delete=models.PROTECT,  # Integridad histórica: no borrar exámenes con resultados
        related_name='resultados',
        verbose_name="Tipo de Examen"
    )
    valor_obtenido = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name="Valor Obtenido",
        help_text="Puede ser número o texto (ej: 'Positivo', 'Negativo', '120.5'). Vacío hasta cargar resultado.",
    )
    es_patologico = models.BooleanField(
        default=False,
        verbose_name="Fuera de rango de referencia",
        help_text="Indica desviación respecto al rango de referencia; no implica diagnóstico clínico.",
    )
    valor_numerico = models.DecimalField(
        max_digits=14,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Valor numérico",
    )
    unidad = models.CharField(
        max_length=32,
        blank=True,
        default="",
        verbose_name="Unidad",
    )
    rango_referencia_snapshot = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Rango referencia (snapshot)",
    )
    campos_detalle_snapshot = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Campos de detalle (snapshot)",
    )
    tabla_interpretacion_snapshot = models.JSONField(
        null=True,
        blank=True,
        verbose_name="Tabla de interpretación (snapshot)",
    )
    rango_min_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Rango mínimo (snapshot)",
    )
    rango_max_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Rango máximo (snapshot)",
    )
    es_critico = models.BooleanField(
        default=False,
        verbose_name="Es crítico",
    )
    valor_critico_min_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Crítico mínimo (snapshot)",
    )
    valor_critico_max_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Crítico máximo (snapshot)",
    )
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='resultados_validados',
        verbose_name="Validado por"
    )
    fecha_validacion = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de Validación"
    )
    observaciones = models.TextField(
        blank=True,
        null=True,
        verbose_name="Observaciones"
    )
    muestra = models.ForeignKey(
        "laboratorio.Muestra",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resultados",
        verbose_name="Muestra",
        help_text="Muestra física asociada (opcional; compatibilidad con resultados históricos sin muestra).",
    )
    laboratorio_derivacion = models.ForeignKey(
        "laboratorio.LaboratorioDerivacion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resultados",
        verbose_name="Laboratorio de derivación",
    )
    estado_derivacion = models.CharField(
        max_length=24,
        choices=[
            ("LOCAL", "Local (lab propio)"),
            ("PENDIENTE_ENVIO", "Pendiente de envío"),
            ("ENVIADO", "Enviado a lab externo"),
            ("RESULTADO_RECIBIDO", "Resultado externo cargado"),
        ],
        default="LOCAL",
        verbose_name="Estado de derivación",
    )
    fecha_envio_derivacion = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Fecha de envío a lab externo",
    )
    observaciones_derivacion = models.TextField(
        blank=True,
        default="",
        verbose_name="Observaciones de derivación",
    )
    calculo_meta = models.JSONField(
        null=True,
        blank=True,
        verbose_name="Meta del cálculo",
        help_text=(
            "Trazabilidad de parámetros calculados (FGe): ecuación, creatinina, "
            "edad a extracción, sexo, talla, timestamp. No se altera tras validar."
        ),
    )

    class Meta:
        verbose_name = "Resultado de Examen"
        verbose_name_plural = "Resultados de Examen"
        ordering = ['tipo_examen__nombre']
        unique_together = ['solicitud', 'tipo_examen']  # Un resultado por tipo de examen por solicitud
        indexes = [
            models.Index(fields=['muestra']),
            models.Index(fields=['solicitud', 'muestra']),
        ]

    def __str__(self):
        return f"{self.solicitud.numero} - {self.tipo_examen.nombre}: {self.valor_obtenido}"

    def clean(self):
        """
        Validación: Un resultado no puede cargarse si la solicitud está cancelada.
        Si hay muestra: misma solicitud, mismo paciente, no estados terminales inválidos.
        """
        if self.solicitud.estado in ('FINALIZADO', 'CANCELADO') and not self.pk:
            raise ValidationError({
                'solicitud': 'No se pueden agregar resultados a una solicitud finalizada o cancelada.'
            })
        if self.pk:
            prev = (
                ResultadoExamen.objects.filter(pk=self.pk)
                .values("muestra_id", "validado_por_id")
                .first()
            )
            if prev and prev.get("validado_por_id"):
                if prev.get("muestra_id") != self.muestra_id:
                    raise ValidationError(
                        {"muestra": "No se puede cambiar la muestra de un resultado validado."}
                    )
        if self.muestra_id:
            from laboratorio.resultado_muestra_validacion import (
                validate_muestra_integridad_resultado,
            )

            validate_muestra_integridad_resultado(
                solicitud_id=self.solicitud_id,
                paciente_solicitud_id=self.solicitud.paciente_id,
                muestra=self.muestra,
            )
        if self.valor_obtenido == "" and self.valor_numerico is not None:
            raise ValidationError(
                {
                    "valor_obtenido": (
                        "El resultado sigue pendiente si valor_obtenido está vacío, "
                        "aunque exista valor_numerico."
                    )
                }
            )

    def save(self, *args, **kwargs):
        """
        Validar antes de guardar.
        """
        self.full_clean()
        super().save(*args, **kwargs)


# Catálogos B0 y muestras B1 (evita ciclos de import: FK string en Muestra hacia SolicitudExamen)
from laboratorio.models_catalog import (  # noqa: E402,F401
    AreaLaboratorio,
    EventoMuestra,
    LabProtocoloCounter,
    Muestra,
    SeccionLaboratorio,
    TipoContenedor,
)
# Microbiología B3.1 + B3.2 + B3.3 + LabWin catálogos (registro Django; FK string a SolicitudExamen / Muestra).
from laboratorio.models_microbiologia import (  # noqa: E402,F401
    AisladoMicrobiologico,
    Antibiograma,
    Antibiotico,
    EstudioMicrobiologia,
    FraseRapidaAsociacionAnalisis,
    FraseRapidaMicrobiologia,
    IdentificacionMicroorganismo,
    InformeMicrobiologia,
    LabwinMicroCatalogImportBatch,
    LecturaCultivo,
    MedioCultivo,
    Microorganismo,
    ResultadoAntibiotico,
    SiembraMicrobiologia,
    TipoCultivoMicrobiologia,
    TipoMuestraMicrobiologia,
)
from laboratorio.models_inventario import (  # noqa: E402,F401
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
)
from laboratorio.models_qc import (  # noqa: E402,F401
    Calibracion,
    CorridaQC,
    EquipoAnalizador,
    LoteControl,
    LoteProductoControl,
    MaterialControl,
    ProductoControl,
    PuntoQC,
    TargetLoteControl,
)
from laboratorio.models_instrumentos import (  # noqa: E402,F401
    InterfazInstrumento,
    MapeoAnalitoInstrumento,
    MensajeInstrumento,
)
from laboratorio.models_derivacion import (  # noqa: E402,F401
    EstadoDerivacion,
    LaboratorioDerivacion,
)
from laboratorio.models_pedido_idempotencia import (  # noqa: E402,F401
    PedidoCompletoIdempotencia,
)

