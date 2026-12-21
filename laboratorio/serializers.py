"""
Serializers para la app laboratorio (LIMS).
"""
import logging
from decimal import Decimal

from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from .models import (
    TipoMuestra,
    TipoExamen,
    PanelExamen,
    SolicitudExamen,
    ResultadoExamen,
)
from .models_catalog import TipoContenedor
from pacientes.models import Paciente
from medicos.models import Medico
from historias_clinicas.models import Consulta
from laboratorio.panel_componentes_orden import ordenar_ids_por_panel, ordenar_queryset_panel
from laboratorio.display_names import format_apellido_nombre, format_medico_display
from laboratorio.interpretacion_catalogo import (
    normalize_campos_detalle,
    normalize_tabla_interpretacion,
)
from laboratorio.procedencia_display import resolver_procedencia_solicitud
from laboratorio.origen_solicitud import (
    es_origen_ambulatorio_externo,
    inferir_origen_solicitud,
    label_origen_solicitud,
    normalizar_origen_solicitud,
)

logger = logging.getLogger(__name__)


def normalize_codigo_nbu(value):
    """Valida código CUBRA de 6 dígitos; vacío → None."""
    if value in (None, ''):
        return None
    codigo_nbu = str(value).strip()
    if not codigo_nbu:
        return None
    if not codigo_nbu.isdigit() or len(codigo_nbu) != 6:
        raise serializers.ValidationError(
            'El código NBU debe tener 6 dígitos (nomenclador CUBRA).'
        )
    return codigo_nbu


def fill_ub_nbu_from_catalog(attrs):
    """Si viene codigo_nbu y no ub_nbu, completa U.B. desde el CSV NBU."""
    if 'codigo_nbu' not in attrs:
        return
    if not attrs.get('codigo_nbu'):
        attrs['ub_nbu'] = None
        return
    if attrs.get('ub_nbu') not in (None, ''):
        return
    from laboratorio.nbu_match import ub_map
    try:
        raw = ub_map().get(attrs['codigo_nbu'])
    except OSError:
        raw = None
    if raw:
        attrs['ub_nbu'] = Decimal(str(raw).replace(',', '.'))


# ============================================================================
# SERIALIZERS DE INFRAESTRUCTURA
# ============================================================================

class TipoMuestraSerializer(serializers.ModelSerializer):
    """Serializer para TipoMuestra."""

    class Meta:
        model = TipoMuestra
        fields = [
            'id',
            'codigo',
            'nombre',
            'color_tubo',
            'activo',
        ]
        read_only_fields = ['id']

    def validate_codigo(self, value):
        codigo = (value or '').strip().upper()
        if not codigo:
            raise serializers.ValidationError('El código es obligatorio.')
        if len(codigo) > 64:
            raise serializers.ValidationError('Máximo 64 caracteres.')
        qs = TipoMuestra.objects.filter(codigo__iexact=codigo)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Ya existe un tipo de muestra con ese código.')
        return codigo

    def validate_nombre(self, value):
        nombre = (value or '').strip()
        if not nombre:
            raise serializers.ValidationError('El nombre es obligatorio.')
        return nombre


class NullableDecimalField(serializers.DecimalField):
    """DecimalField que trata '' como null (PATCH parcial desde UI)."""

    def to_internal_value(self, data):
        if data in ('', None):
            return None
        return super().to_internal_value(data)


class TipoExamenSerializer(serializers.ModelSerializer):
    """Serializer para TipoExamen (catálogo LIMS)."""
    tipo_muestra_nombre = serializers.CharField(
        source='tipo_muestra_requerida.nombre',
        read_only=True
    )
    tipo_muestra_codigo = serializers.CharField(
        source='tipo_muestra_requerida.codigo',
        read_only=True
    )
    tipo_contenedor_codigo = serializers.CharField(
        source='tipo_contenedor.codigo',
        read_only=True,
        allow_null=True,
    )
    tipo_contenedor_nombre = serializers.CharField(
        source='tipo_contenedor.nombre',
        read_only=True,
        allow_null=True,
    )
    tipo_muestra_requerida = serializers.PrimaryKeyRelatedField(
        queryset=TipoMuestra.objects.all(),
        help_text="ID del tipo de muestra requerida"
    )
    tipo_contenedor = serializers.PrimaryKeyRelatedField(
        queryset=TipoContenedor.objects.all(),
        required=False,
        allow_null=True,
        help_text="ID del tipo de tubo / contenedor",
    )
    metodo = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    unidad_default = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    abreviatura = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    formato_informe_entrada = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    multiplicador_clinico = NullableDecimalField(
        max_digits=16,
        decimal_places=6,
        required=False,
        allow_null=True,
    )
    laboratorio_derivacion_codigo = serializers.CharField(
        source='laboratorio_derivacion.codigo',
        read_only=True,
        allow_null=True,
    )
    laboratorio_derivacion_nombre = serializers.CharField(
        source='laboratorio_derivacion.nombre',
        read_only=True,
        allow_null=True,
    )
    panel_equivalente = serializers.SerializerMethodField()
    equipo_analizador_codigo = serializers.CharField(
        source='equipo_analizador.codigo',
        read_only=True,
        allow_null=True,
    )
    equipo_analizador_nombre = serializers.CharField(
        source='equipo_analizador.nombre',
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = TipoExamen
        fields = [
            'id',
            'codigo',
            'codigo_nbu',
            'ub_nbu',
            'nombre',
            'abreviatura',
            'tipo_muestra_requerida',
            'tipo_muestra_nombre',
            'tipo_muestra_codigo',
            'tipo_contenedor',
            'tipo_contenedor_codigo',
            'tipo_contenedor_nombre',
            'seccion',
            'equipo_analizador',
            'equipo_analizador_codigo',
            'equipo_analizador_nombre',
            'tipo_resultado',
            'metodo',
            'unidad_default',
            'precio',
            'rango_referencia_texto',
            'campos_detalle',
            'tabla_interpretacion',
            'rango_min',
            'rango_max',
            'valor_critico_min',
            'valor_critico_max',
            'permite_resultado_texto',
            'requiere_muestra',
            'modo_entrada',
            'ticket_decimales',
            'multiplicador_clinico',
            'formato_informe_entrada',
            'laboratorio_derivacion',
            'laboratorio_derivacion_codigo',
            'laboratorio_derivacion_nombre',
            'panel_equivalente',
            'activo',
        ]
        read_only_fields = [
            'id',
            'panel_equivalente',
            'tipo_muestra_nombre',
            'tipo_muestra_codigo',
            'tipo_contenedor_codigo',
            'tipo_contenedor_nombre',
            'equipo_analizador_codigo',
            'equipo_analizador_nombre',
            'laboratorio_derivacion_codigo',
            'laboratorio_derivacion_nombre',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields['codigo'].read_only = True

    def validate_codigo(self, value):
        codigo = (value or '').strip().upper()
        if not codigo:
            raise serializers.ValidationError('El código es obligatorio.')
        return codigo

    def get_panel_equivalente(self, obj):
        """Código PAN_* si este TipoExamen es un producto IACA compuesto (inactivo)."""
        from laboratorio.iaca_compat import IACA_PRODUCTO_A_PANEL
        return IACA_PRODUCTO_A_PANEL.get(obj.codigo)

    def validate_codigo_nbu(self, value):
        return normalize_codigo_nbu(value)

    def validate_ub_nbu(self, value):
        if value in (None, ''):
            return None
        return value

    def validate_nombre(self, value):
        nombre = (value or '').strip()
        if not nombre:
            raise serializers.ValidationError('El nombre es obligatorio.')
        return nombre

    def validate_metodo(self, value):
        if value is None:
            return ''
        return (value or '').strip()

    def validate_unidad_default(self, value):
        if value is None:
            return ''
        return (value or '').strip()

    def validate_campos_detalle(self, value):
        try:
            return normalize_campos_detalle(value)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc

    def validate_tabla_interpretacion(self, value):
        try:
            return normalize_tabla_interpretacion(value)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc

    def validate_multiplicador_clinico(self, value):
        if value in (None, ''):
            return Decimal('1')
        return value

    def validate(self, attrs):
        for field in ('formato_informe_entrada', 'abreviatura', 'rango_referencia_texto'):
            if field in attrs and attrs[field] is None:
                attrs[field] = ''

        fill_ub_nbu_from_catalog(attrs)

        modo = attrs.get(
            'modo_entrada',
            getattr(self.instance, 'modo_entrada', TipoExamen.ModoEntradaResultado.ESTANDAR),
        )
        if modo in (
            TipoExamen.ModoEntradaResultado.ESTANDAR,
            TipoExamen.ModoEntradaResultado.CALCULADO,
        ):
            attrs['ticket_decimales'] = 0
            attrs['multiplicador_clinico'] = Decimal('1')
            attrs['formato_informe_entrada'] = ''

        ticket_dec = attrs.get(
            'ticket_decimales',
            getattr(self.instance, 'ticket_decimales', 0),
        )
        formato = attrs.get(
            'formato_informe_entrada',
            getattr(self.instance, 'formato_informe_entrada', ''),
        )
        if modo in (
            TipoExamen.ModoEntradaResultado.TICKET_ENTERO,
            TipoExamen.ModoEntradaResultado.FORMULA_PORCENTAJE,
        ):
            if not (formato or '').strip():
                raise serializers.ValidationError(
                    {
                        'formato_informe_entrada': (
                            'Obligatorio cuando el modo de entrada es ticket o fórmula.'
                        )
                    }
                )
            if ticket_dec > 4:
                raise serializers.ValidationError(
                    {'ticket_decimales': 'Máximo 4 decimales implícitos.'}
                )
        elif modo == TipoExamen.ModoEntradaResultado.ESTANDAR and ticket_dec != 0:
            raise serializers.ValidationError(
                {'ticket_decimales': 'Debe ser 0 en modo estándar.'}
            )
        return attrs


class PanelExamenSerializer(serializers.ModelSerializer):
    """Serializer para PanelExamen."""
    tipos_examen_nombres = serializers.SerializerMethodField()
    tipos_examen_detalle = serializers.SerializerMethodField()
    tipos_examen_ids = serializers.PrimaryKeyRelatedField(
        queryset=TipoExamen.objects.all(),
        many=True,
        write_only=True,
        required=False,
        source='tipos_examen'
    )

    class Meta:
        model = PanelExamen
        fields = [
            'id',
            'codigo',
            'nombre',
            'codigo_nbu',
            'ub_nbu',
            'tipos_examen',
            'tipos_examen_ids',
            'tipos_examen_nombres',
            'tipos_examen_detalle',
            'activo',
        ]
        read_only_fields = ['id', 'tipos_examen_nombres', 'tipos_examen_detalle']

    def validate_codigo_nbu(self, value):
        return normalize_codigo_nbu(value)

    def validate_ub_nbu(self, value):
        if value in (None, ''):
            return None
        return value

    def validate(self, attrs):
        fill_ub_nbu_from_catalog(attrs)
        return attrs

    def get_tipos_examen_nombres(self, obj):
        """Retorna los nombres de los tipos de examen del panel (orden clínico)."""
        return [te.nombre for te in ordenar_queryset_panel(obj)]

    def get_tipos_examen_detalle(self, obj):
        """Componentes ordenados con id/código/nombre para UI de catálogo."""
        return [
            {"id": te.id, "codigo": te.codigo, "nombre": te.nombre}
            for te in ordenar_queryset_panel(obj)
        ]

    def validate_codigo(self, value):
        codigo = (value or "").strip().upper()
        if not codigo:
            raise serializers.ValidationError("El código es obligatorio.")
        qs = PanelExamen.objects.filter(codigo__iexact=codigo)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Ya existe un panel con ese código.")
        return codigo


# ============================================================================
# SERIALIZERS DE RESULTADOS
# ============================================================================

class ResultadoExamenSerializer(serializers.ModelSerializer):
    """
    Serializer para ResultadoExamen.
    Lectura: Incluye datos del tipo_examen (nested).
    Escritura: Campos valor_obtenido, es_patologico, observaciones.
    """
    tipo_examen_nombre = serializers.CharField(
        source='tipo_examen.nombre',
        read_only=True
    )
    tipo_examen_codigo = serializers.CharField(
        source='tipo_examen.codigo',
        read_only=True
    )
    tipo_examen_rango_referencia = serializers.CharField(
        source='tipo_examen.rango_referencia_texto',
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    validado_por_nombre = serializers.CharField(
        source='validado_por.username',
        read_only=True,
        allow_null=True,
        required=False,
        default=None,
    )
    muestra_id = serializers.IntegerField(read_only=True, allow_null=True)
    muestra_estado = serializers.CharField(
        source="muestra.estado",
        read_only=True,
        allow_null=True,
        default=None,
    )
    muestra_fecha_toma = serializers.DateTimeField(
        source="muestra.fecha_toma",
        read_only=True,
        allow_null=True,
        default=None,
    )
    tipo_muestra_nombre = serializers.CharField(
        source="muestra.tipo_muestra.nombre",
        read_only=True,
        allow_null=True,
        default=None,
    )
    tipo_examen_muestra_codigo = serializers.CharField(
        source="tipo_examen.tipo_muestra_requerida.codigo",
        read_only=True,
        allow_null=True,
        default=None,
    )
    laboratorio_derivacion = serializers.PrimaryKeyRelatedField(read_only=True, allow_null=True)
    laboratorio_derivacion_codigo = serializers.CharField(
        source="laboratorio_derivacion.codigo",
        read_only=True,
        allow_null=True,
    )
    laboratorio_derivacion_nombre = serializers.CharField(
        source="laboratorio_derivacion.nombre",
        read_only=True,
        allow_null=True,
    )
    laboratorio_derivacion_ciudad = serializers.CharField(
        source="laboratorio_derivacion.ciudad",
        read_only=True,
        allow_null=True,
    )
    estado_derivacion = serializers.CharField(read_only=True)
    fecha_envio_derivacion = serializers.DateTimeField(read_only=True, allow_null=True)
    observaciones_derivacion = serializers.CharField(read_only=True)

    class Meta:
        model = ResultadoExamen
        fields = [
            'id',
            'solicitud',
            'tipo_examen',
            'tipo_examen_nombre',
            'tipo_examen_codigo',
            'tipo_examen_rango_referencia',
            'valor_obtenido',
            'valor_numerico',
            'unidad',
            'rango_referencia_snapshot',
            'campos_detalle_snapshot',
            'tabla_interpretacion_snapshot',
            'rango_min_snapshot',
            'rango_max_snapshot',
            'es_patologico',
            'es_critico',
            'valor_critico_min_snapshot',
            'valor_critico_max_snapshot',
            'validado_por',
            'validado_por_nombre',
            'fecha_validacion',
            'observaciones',
            'muestra_id',
            'muestra_estado',
            'muestra_fecha_toma',
            'tipo_muestra_nombre',
            'tipo_examen_muestra_codigo',
            'laboratorio_derivacion',
            'laboratorio_derivacion_codigo',
            'laboratorio_derivacion_nombre',
            'laboratorio_derivacion_ciudad',
            'estado_derivacion',
            'fecha_envio_derivacion',
            'observaciones_derivacion',
            'calculo_meta',
        ]
        read_only_fields = [
            'id',
            'solicitud',
            'tipo_examen',
            'tipo_examen_nombre',
            'tipo_examen_codigo',
            'tipo_examen_rango_referencia',
            'campos_detalle_snapshot',
            'tabla_interpretacion_snapshot',
            'calculo_meta',
            'validado_por_nombre',
            'fecha_validacion',
            'muestra_id',
            'muestra_estado',
            'muestra_fecha_toma',
            'tipo_muestra_nombre',
            'tipo_examen_muestra_codigo',
            'laboratorio_derivacion',
            'laboratorio_derivacion_codigo',
            'laboratorio_derivacion_nombre',
            'laboratorio_derivacion_ciudad',
            'estado_derivacion',
            'fecha_envio_derivacion',
            'observaciones_derivacion',
        ]


def _ocultar_detalle_clinico_secretaria(data, user):
    """Secretaría no recibe observaciones ni detalle técnico de la orden."""
    from api.permissions import es_secretaria_entrega_lab

    if not es_secretaria_entrega_lab(user):
        return data
    data['observaciones'] = ''
    data['orden_grupos_informe'] = []
    data['tubos_pendientes_extraccion'] = []
    data['tubos_pendientes_recepcion'] = []
    data['derivaciones_resumen'] = []
    data['resultados'] = []
    data['resultados_visibles'] = False
    return data


# ============================================================================
# SERIALIZERS DE SOLICITUDES
# ============================================================================

class SolicitudExamenSerializer(serializers.ModelSerializer):
    """
    Serializer de lectura para SolicitudExamen.
    Incluye paciente (nombre, dni), medico (lógica híbrida), y resultados (nested many=True).
    """
    paciente_nombre = serializers.SerializerMethodField()
    tipo_ultimo_informe_enviado = serializers.SerializerMethodField()
    paciente_dni = serializers.CharField(
        source='paciente.dni',
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    paciente_email = serializers.EmailField(
        source='paciente.email',
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    paciente_telefono = serializers.CharField(
        source='paciente.telefono',
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    paciente_sexo = serializers.CharField(
        source='paciente.sexo',
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    paciente_edad = serializers.SerializerMethodField()
    paciente_fecha_nacimiento = serializers.DateField(
        source='paciente.fecha_nacimiento',
        read_only=True,
        allow_null=True,
        required=False,
    )
    talla_m = serializers.DecimalField(
        max_digits=4, decimal_places=3, read_only=True, allow_null=True
    )
    talla_fecha = serializers.DateField(read_only=True, allow_null=True)
    talla_fuente = serializers.CharField(read_only=True, allow_blank=True)
    fge_requiere_talla = serializers.SerializerMethodField()
    fge_ofrece_ckid_complementario = serializers.SerializerMethodField()
    fge_edad_anos_extraccion = serializers.SerializerMethodField()
    talla_sugerida = serializers.SerializerMethodField()
    medico_display = serializers.CharField(read_only=True)
    medico_interno_nombre = serializers.SerializerMethodField()
    medico_email = serializers.SerializerMethodField()
    medico_telefono = serializers.SerializerMethodField()
    resultados = ResultadoExamenSerializer(many=True, read_only=True)
    tipos_examen_nombres = serializers.SerializerMethodField()
    paneles_nombres = serializers.SerializerMethodField()
    paneles_resumen = serializers.SerializerMethodField()
    procedencia_tipo = serializers.SerializerMethodField()
    procedencia_display = serializers.SerializerMethodField()
    origen_solicitud_display = serializers.SerializerMethodField()
    fecha_toma_muestra = serializers.SerializerMethodField()
    fecha_recepcion_muestra = serializers.SerializerMethodField()
    diagnostico = serializers.SerializerMethodField()
    extraccion_completa = serializers.SerializerMethodField()
    tubos_pendientes_extraccion = serializers.SerializerMethodField()
    tubos_pendientes_recepcion = serializers.SerializerMethodField()
    tipos_muestra_display = serializers.SerializerMethodField()
    orden_abierta = serializers.SerializerMethodField()
    esperando_recepcion = serializers.SerializerMethodField()
    puede_agregar_examenes = serializers.SerializerMethodField()
    puede_quitar_examenes = serializers.SerializerMethodField()
    pedido_adicional = serializers.SerializerMethodField()
    merged = serializers.SerializerMethodField()
    derivaciones_resumen = serializers.SerializerMethodField()
    estado_obra_social_display = serializers.SerializerMethodField()
    requiere_autorizacion_obra_social = serializers.SerializerMethodField()
    obra_social_permite_validar = serializers.SerializerMethodField()
    obra_social_efectiva = serializers.SerializerMethodField()
    afiliado_efectivo = serializers.SerializerMethodField()
    crea_u_dilucion_activa = serializers.SerializerMethodField()
    
    class Meta:
        model = SolicitudExamen
        fields = [
            'id',
            'numero',
            'paciente',
            'paciente_nombre',
            'paciente_dni',
            'paciente_email',
            'paciente_telefono',
            'paciente_sexo',
            'paciente_edad',
            'paciente_fecha_nacimiento',
            'talla_m',
            'talla_fecha',
            'talla_fuente',
            'fge_requiere_talla',
            'fge_ofrece_ckid_complementario',
            'fge_edad_anos_extraccion',
            'talla_sugerida',
            'medico_interno',
            'medico_interno_nombre',
            'medico_externo_nombre',
            'medico_display',
            'medico_email',
            'medico_telefono',
            'origen_solicitud',
            'origen_solicitud_display',
            'tipos_examen',
            'tipos_examen_nombres',
            'paneles',
            'paneles_nombres',
            'paneles_resumen',
            'procedencia_tipo',
            'procedencia_display',
            'estado',
            'estado_obra_social',
            'estado_obra_social_display',
            'monto_debe_abonar',
            'requiere_autorizacion_obra_social',
            'obra_social_permite_validar',
            'obra_social_orden',
            'afiliado_orden',
            'obra_social_efectiva',
            'afiliado_efectivo',
            'fecha_solicitud',
            'crea_u_dilucion_activa',
            'fecha_programada_toma',
            'material_pedido',
            'fecha_toma_muestra',
            'fecha_recepcion_muestra',
            'diagnostico',
            'fecha_entrega_prometida',
            'observaciones',
            'fecha_informe_enviado',
            'tipo_ultimo_informe_enviado',
            'informe_enviado_email',
            'informe_enviado_whatsapp',
            'fecha_cancelacion',
            'motivo_cancelacion',
            'cancelado_por',
            'consulta_hc',
            'resultados',
            'orden_grupos_informe',
            'extraccion_completa',
            'tubos_pendientes_extraccion',
            'tubos_pendientes_recepcion',
            'tipos_muestra_display',
            'orden_abierta',
            'esperando_recepcion',
            'puede_agregar_examenes',
            'puede_quitar_examenes',
            'pedido_adicional',
            'merged',
            'derivaciones_resumen',
        ]
        read_only_fields = [
            'id',
            'numero',
            'fecha_solicitud',
            'crea_u_dilucion_activa',
            'fecha_toma_muestra',
            'diagnostico',
            'estado',
            'estado_obra_social',
            'estado_obra_social_display',
            'monto_debe_abonar',
            'requiere_autorizacion_obra_social',
            'obra_social_permite_validar',
            'obra_social_orden',
            'afiliado_orden',
            'obra_social_efectiva',
            'afiliado_efectivo',
            'fecha_cancelacion',
            'motivo_cancelacion',
            'cancelado_por',
            'paciente_nombre',
            'paciente_dni',
            'paciente_email',
            'paciente_telefono',
            'paciente_sexo',
            'paciente_edad',
            'paciente_fecha_nacimiento',
            'talla_m',
            'talla_fecha',
            'talla_fuente',
            'fge_requiere_talla',
            'fge_ofrece_ckid_complementario',
            'fge_edad_anos_extraccion',
            'talla_sugerida',
            'medico_display',
            'medico_interno_nombre',
            'medico_email',
            'medico_telefono',
            'tipos_examen_nombres',
            'paneles_nombres',
            'extraccion_completa',
            'tubos_pendientes_extraccion',
            'tubos_pendientes_recepcion',
            'orden_abierta',
            'esperando_recepcion',
            'puede_agregar_examenes',
            'puede_quitar_examenes',
            'pedido_adicional',
            'merged',
            'derivaciones_resumen',
        ]

    def get_fields(self):
        fields = super().get_fields()
        view = self.context.get('view')
        # Listado: omitir nested resultados (performance / payload).
        # No usar pop+restore en to_representation: re-bind del mismo Field
        # dispara AssertionError en DRF ("redundant source='resultados'").
        es_listado = getattr(view, 'action', None) == 'list' or getattr(self, 'parent', None)
        if es_listado:
            fields.pop('resultados', None)
            fields.pop('tipo_ultimo_informe_enviado', None)
            fields.pop('derivaciones_resumen', None)
            fields.pop('paneles_resumen', None)
            fields.pop('orden_grupos_informe', None)
        return fields

    def get_tipo_ultimo_informe_enviado(self, obj):
        # La orden puede haberse validado o reabierto desde el último envío.
        # Para envíos históricos sin evidencia específica devolvemos null.
        if not obj.fecha_informe_enviado:
            return None
        from auditoria.models import AuditEvent

        tipo = AuditEvent.objects.filter(
            module='laboratorio', action='UPDATE', success=True,
            entity_type=SolicitudExamen._meta.label, entity_id=str(obj.pk),
            metadata__accion='enviar_informe',
            metadata__fecha_envio=obj.fecha_informe_enviado.isoformat(),
        ).filter(
            Q(metadata__email=True) | Q(metadata__whatsapp=True)
        ).values_list('metadata__tipo_informe', flat=True).first()
        return tipo if tipo in ('PARCIAL', 'DEFINITIVO') else None

    def validate(self, attrs):
        if 'fecha_programada_toma' in attrs and self.instance is not None:
            if getattr(self.instance, 'estado', None) != 'PENDIENTE':
                raise serializers.ValidationError(
                    {
                        'fecha_programada_toma': (
                            'Solo se puede cambiar la fecha de extracción mientras la orden está pendiente.'
                        )
                    }
                )
            if attrs.get('fecha_programada_toma') is None:
                raise serializers.ValidationError(
                    {'fecha_programada_toma': 'La fecha de extracción es obligatoria.'}
                )
            # Revalidar anti-dup en la fecha destino.
            nueva = attrs['fecha_programada_toma']
            if nueva != getattr(self.instance, 'fecha_programada_toma', None):
                from laboratorio.material_pedido_orden import (
                    buscar_conflictos_materiales_clinicos,
                    inferir_materiales_de_solicitud,
                )

                inf = inferir_materiales_de_solicitud(self.instance)
                mats = set(inf.materiales)
                if mats:
                    conflictos = buscar_conflictos_materiales_clinicos(
                        self.instance.paciente_id,
                        nueva,
                        mats,
                        exclude_solicitud_id=self.instance.pk,
                    )
                    if conflictos:
                        raise serializers.ValidationError(
                            {'fecha_programada_toma': conflictos[0].mensaje}
                        )
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        view = self.context.get('view')
        is_list = getattr(view, 'action', None) == 'list'

        request = self.context.get('request')
        user = getattr(request, 'user', None) if request else None
        from api.permissions import usuario_puede_ver_resultados_lims

        if is_list:
            data['resultados'] = []
            data['resultados_visibles'] = False
            return _ocultar_detalle_clinico_secretaria(data, user)

        if user is not None and getattr(user, 'is_authenticated', False):
            if not usuario_puede_ver_resultados_lims(user, instance):
                data['resultados'] = []
                data['resultados_visibles'] = False
                # Ahí se escribe la conclusión del laboratorio, aún sin informar.
                data['observaciones'] = ''
            else:
                data['resultados_visibles'] = True
        else:
            data['resultados'] = []
            data['resultados_visibles'] = False
        return _ocultar_detalle_clinico_secretaria(data, user)

    def get_paciente_edad(self, obj):
        paciente = getattr(obj, "paciente", None)
        if paciente is None:
            return None
        return getattr(paciente, "edad", None)

    def _fge_ctx(self, obj):
        cache = getattr(self, "_fge_ctx_cache", None)
        if cache is None:
            cache = {}
            setattr(self, "_fge_ctx_cache", cache)
        key = getattr(obj, "pk", id(obj))
        if key not in cache:
            from laboratorio.fge_talla import contexto_fge_solicitud

            cache[key] = contexto_fge_solicitud(obj)
        return cache[key]

    def get_fge_requiere_talla(self, obj):
        return bool(self._fge_ctx(obj).get("fge_requiere_talla"))

    def get_fge_ofrece_ckid_complementario(self, obj):
        return bool(self._fge_ctx(obj).get("fge_ofrece_ckid_complementario"))

    def get_fge_edad_anos_extraccion(self, obj):
        return self._fge_ctx(obj).get("fge_edad_anos_extraccion")

    def get_talla_sugerida(self, obj):
        return self._fge_ctx(obj).get("talla_sugerida")

    def get_paciente_nombre(self, obj):
        return format_apellido_nombre(getattr(obj, 'paciente', None))

    def get_medico_interno_nombre(self, obj):
        mi = getattr(obj, 'medico_interno', None)
        if not mi:
            return None
        return format_medico_display(mi, fallback=None)

    def get_medico_email(self, obj):
        medico = getattr(obj, 'medico_interno', None)
        if not medico:
            return None
        if callable(getattr(medico, 'email_display', None)):
            return medico.email_display()
        return (getattr(medico, 'email', None) or '').strip() or None

    def get_medico_telefono(self, obj):
        medico = getattr(obj, 'medico_interno', None)
        if not medico:
            return None
        if callable(getattr(medico, 'telefono_display', None)):
            return medico.telefono_display()
        return (getattr(medico, 'telefono', None) or '').strip() or None

    def get_tipos_examen_nombres(self, obj):
        """Retorna los nombres de los tipos de examen."""
        return [te.nombre for te in obj.tipos_examen.all()]
    
    def get_paneles_nombres(self, obj):
        """Retorna los nombres de los paneles."""
        return [p.nombre for p in obj.paneles.all()]

    def get_paneles_resumen(self, obj):
        """Paneles de la orden con ids de exámenes componentes (agrupación en UI)."""
        out = []
        for p in obj.paneles.all():
            pares = list(p.tipos_examen.values_list("id", "codigo"))
            out.append(
                {
                    "id": p.id,
                    "codigo": p.codigo,
                    "nombre": p.nombre,
                    "tipos_examen_ids": ordenar_ids_por_panel(p.codigo, pares),
                }
            )
        return out

    def _procedencia(self, obj):
        cached = getattr(obj, "_cached_procedencia", None)
        if cached is None:
            cached = resolver_procedencia_solicitud(obj)
            obj._cached_procedencia = cached
        return cached

    def get_procedencia_tipo(self, obj):
        try:
            return self._procedencia(obj).get("procedencia_tipo")
        except Exception:
            logger.exception("procedencia_tipo solicitud=%s", getattr(obj, "pk", None))
            return None

    def get_procedencia_display(self, obj):
        try:
            return self._procedencia(obj).get("procedencia_display")
        except Exception:
            logger.exception("procedencia_display solicitud=%s", getattr(obj, "pk", None))
            return "—"

    def get_origen_solicitud_display(self, obj):
        return label_origen_solicitud(getattr(obj, 'origen_solicitud', None))

    def _muestras_prefetched(self, obj):
        muestras = getattr(obj, 'muestras', None)
        if muestras is None:
            return []
        return list(muestras.all()) if hasattr(muestras, 'all') else list(muestras)

    def get_fecha_toma_muestra(self, obj):
        fechas = [
            getattr(m, "fecha_toma", None)
            for m in self._muestras_prefetched(obj)
            if getattr(m, "fecha_toma", None)
        ]
        return max(fechas) if fechas else None

    def get_fecha_recepcion_muestra(self, obj):
        """Última recepción real en lab (no confundir con fecha programada)."""
        fechas = [
            getattr(m, "fecha_recepcion", None)
            for m in self._muestras_prefetched(obj)
            if getattr(m, "fecha_recepcion", None)
        ]
        return max(fechas) if fechas else None

    def get_diagnostico(self, obj):
        from laboratorio.orden_cabecera import diagnostico_orden_display

        try:
            return diagnostico_orden_display(obj)
        except Exception:
            logger.exception("diagnostico solicitud=%s", getattr(obj, "pk", None))
            return "—"

    def get_extraccion_completa(self, obj):
        terminales = {'RECHAZADA', 'DESCARTADA', 'CANCELADA'}
        activas = [
            m for m in self._muestras_prefetched(obj)
            if getattr(m, 'estado', None) not in terminales
        ]
        if not activas:
            return False
        return all(getattr(m, 'estado', None) != 'PENDIENTE_TOMA' for m in activas)

    def get_tubos_pendientes_extraccion(self, obj):
        out = []
        for p in self._muestras_prefetched(obj):
            if getattr(p, 'estado', None) != 'PENDIENTE_TOMA':
                continue
            tc = getattr(p, 'tipo_contenedor', None)
            out.append(
                {
                    'id': p.pk,
                    'codigo_barra': p.codigo_barra,
                    'tipo_contenedor_codigo': getattr(tc, 'codigo', None) if p.tipo_contenedor_id else None,
                    'tipo_contenedor_nombre': getattr(tc, 'nombre', None) if p.tipo_contenedor_id else None,
                    'estado': p.estado,
                }
            )
        return out

    def get_tubos_pendientes_recepcion(self, obj):
        """Tubos PENDIENTE_TOMA/TOMADA que bloquean pasar a LISTO_PARA_VALIDAR."""
        out = []
        for p in self._muestras_prefetched(obj):
            if getattr(p, 'estado', None) not in ('PENDIENTE_TOMA', 'TOMADA'):
                continue
            tc = getattr(p, 'tipo_contenedor', None)
            tm = getattr(p, 'tipo_muestra', None)
            out.append(
                {
                    'id': p.pk,
                    'codigo_barra': p.codigo_barra,
                    'tipo_contenedor_codigo': getattr(tc, 'codigo', None) if p.tipo_contenedor_id else None,
                    'tipo_contenedor_nombre': getattr(tc, 'nombre', None) if p.tipo_contenedor_id else None,
                    'tipo_muestra_codigo': getattr(tm, 'codigo', None) if p.tipo_muestra_id else None,
                    'tipo_muestra_nombre': getattr(tm, 'nombre', None) if p.tipo_muestra_id else None,
                    'estado': p.estado,
                }
            )
        return out

    def get_tipos_muestra_display(self, obj):
        """Nombres de material clínicos de la orden (para listado, como micro)."""
        nombres: list[str] = []
        seen: set[str] = set()

        def _add(nom: str | None) -> None:
            n = (nom or "").strip()
            if n and n not in seen:
                seen.add(n)
                nombres.append(n)

        for m in self._muestras_prefetched(obj):
            tm = getattr(m, "tipo_muestra", None)
            _add(getattr(tm, "nombre", None))

        if not nombres:
            for te in obj.tipos_examen.all():
                tm = getattr(te, "tipo_muestra_requerida", None)
                _add(getattr(tm, "nombre", None))
            for panel in obj.paneles.all():
                for te in panel.tipos_examen.all():
                    tm = getattr(te, "tipo_muestra_requerida", None)
                    _add(getattr(tm, "nombre", None))

        return " · ".join(nombres) if nombres else None

    def get_orden_abierta(self, obj):
        from laboratorio.solicitud_orden_abierta import orden_esta_abierta

        return orden_esta_abierta(obj)

    def get_esperando_recepcion(self, obj):
        from laboratorio.solicitud_orden_abierta import orden_esperando_recepcion

        return orden_esperando_recepcion(obj)

    def get_puede_agregar_examenes(self, obj):
        from laboratorio.solicitud_orden_abierta import orden_permite_intentar_agregar_examenes

        return orden_permite_intentar_agregar_examenes(obj)

    def get_puede_quitar_examenes(self, obj):
        from laboratorio.solicitud_orden_abierta import orden_permite_quitar_examenes
        from usuarios.roles import puede_escribir_lims

        if not orden_permite_quitar_examenes(obj):
            return False
        request = self.context.get('request')
        user = getattr(request, 'user', None) if request else None
        if user is None or not getattr(user, 'is_authenticated', False):
            return False
        if getattr(user, 'is_superuser', False):
            return True
        return puede_escribir_lims(user)

    def get_pedido_adicional(self, obj):
        """
        Orden PENDIENTE editable creada mientras el paciente ya tiene otra
        orden en curso (EN_PROCESO / parcial / a validar).
        """
        from laboratorio.solicitud_orden_abierta import (
            orden_esta_abierta,
            paciente_tiene_orden_bloqueada,
        )

        cache = self.context.get("pedido_adicional_by_id")
        if isinstance(cache, dict) and obj.pk in cache:
            return bool(cache[obj.pk])

        if not orden_esta_abierta(obj):
            return False
        return paciente_tiene_orden_bloqueada(
            obj.paciente_id, exclude_solicitud_id=obj.pk
        )

    def get_merged(self, obj):
        return bool(getattr(obj, "_orden_merged", False))

    def get_derivaciones_resumen(self, obj):
        out = []
        for r in obj.resultados.all():
            if getattr(r, "estado_derivacion", "LOCAL") == "LOCAL" and not r.laboratorio_derivacion_id:
                continue
            out.append(
                {
                    "resultado_id": r.id,
                    "tipo_examen_codigo": r.tipo_examen.codigo if r.tipo_examen_id else None,
                    "tipo_examen_nombre": r.tipo_examen.nombre if r.tipo_examen_id else None,
                    "laboratorio_codigo": (
                        r.laboratorio_derivacion.codigo if r.laboratorio_derivacion_id else None
                    ),
                    "laboratorio_nombre": (
                        r.laboratorio_derivacion.nombre if r.laboratorio_derivacion_id else None
                    ),
                    "estado_derivacion": r.estado_derivacion,
                }
            )
        return out

    def get_estado_obra_social_display(self, obj):
        return obj.get_estado_obra_social_display() or ''

    def get_requiere_autorizacion_obra_social(self, obj):
        from laboratorio.obra_social import origen_requiere_autorizacion_obra_social

        return origen_requiere_autorizacion_obra_social(getattr(obj, 'origen_solicitud', None))

    def get_obra_social_permite_validar(self, obj):
        from laboratorio.obra_social import obra_social_permite_liberar

        return obra_social_permite_liberar(obj)

    def get_obra_social_efectiva(self, obj):
        from laboratorio.obra_social import obra_social_efectiva

        return obra_social_efectiva(obj)[0]

    def get_afiliado_efectivo(self, obj):
        from laboratorio.obra_social import obra_social_efectiva

        return obra_social_efectiva(obj)[1]

    def get_crea_u_dilucion_activa(self, obj):
        from laboratorio.creatinuria_dilucion import aplica_dilucion_creatinuria

        return aplica_dilucion_creatinuria(obj)


class _SolicitudExamenSafeListSerializer(serializers.ListSerializer):
    """Una fila inválida no debe tumbar el listado completo (500 en /solicitudes)."""

    def to_representation(self, data):
        iterable = list(data.all() if hasattr(data, "all") else data)
        try:
            from laboratorio.listado_bandeja_prefetch import warm_listado_bandeja_context

            warm_listado_bandeja_context(iterable, self.child.context)
        except Exception:
            logger.exception("warm_listado_bandeja_context falló; listado sin prefetch batch")
        out = []
        for item in iterable:
            try:
                out.append(self.child.to_representation(item))
            except Exception:
                logger.exception(
                    "No se pudo serializar SolicitudExamen id=%s",
                    getattr(item, "pk", None),
                )
        return out


class SolicitudExamenListSerializer(serializers.ModelSerializer):
    """Listado de bandeja: sin resultados, paneles ni JSON de informe.

    Subclass de SolicitudExamenSerializer reintroducía campos declared
    (resultados, orden_grupos_informe) y el prefetch de resultados tumbaba
    GET ?estado=FINALIZADO y el listado sin filtro (Todos).
    """

    paciente_nombre = serializers.SerializerMethodField()
    paciente_dni = serializers.CharField(
        source="paciente.dni",
        read_only=True,
        allow_null=True,
        required=False,
        allow_blank=True,
    )
    medico_display = serializers.CharField(read_only=True)
    medico_interno_nombre = serializers.SerializerMethodField()
    origen_solicitud_display = serializers.SerializerMethodField()
    procedencia_display = serializers.SerializerMethodField()
    fecha_toma_muestra = serializers.SerializerMethodField()
    fecha_recepcion_muestra = serializers.SerializerMethodField()
    orden_abierta = serializers.SerializerMethodField()
    esperando_recepcion = serializers.SerializerMethodField()
    puede_agregar_examenes = serializers.SerializerMethodField()
    puede_quitar_examenes = serializers.SerializerMethodField()
    pedido_adicional = serializers.SerializerMethodField()
    tubos_pendientes_extraccion = serializers.SerializerMethodField()
    tubos_pendientes_recepcion = serializers.SerializerMethodField()
    tipos_muestra_display = serializers.SerializerMethodField()
    estado_obra_social_display = serializers.SerializerMethodField()
    obra_social_efectiva = serializers.SerializerMethodField()
    afiliado_efectivo = serializers.SerializerMethodField()
    class Meta:
        model = SolicitudExamen
        list_serializer_class = _SolicitudExamenSafeListSerializer
        fields = (
            "id",
            "numero",
            "paciente",
            "paciente_nombre",
            "paciente_dni",
            "medico_interno",
            "medico_interno_nombre",
            "medico_externo_nombre",
            "medico_display",
            "origen_solicitud",
            "origen_solicitud_display",
            "procedencia_display",
            "estado",
            "estado_obra_social",
            "estado_obra_social_display",
            "monto_debe_abonar",
            "obra_social_orden",
            "afiliado_orden",
            "obra_social_efectiva",
            "afiliado_efectivo",
            "fecha_solicitud",
            "fecha_programada_toma",
            "fecha_toma_muestra",
            "fecha_recepcion_muestra",
            "orden_abierta",
            "esperando_recepcion",
            "puede_agregar_examenes",
            "puede_quitar_examenes",
            "pedido_adicional",
            "tubos_pendientes_extraccion",
            "tubos_pendientes_recepcion",
            "tipos_muestra_display",
        )
        read_only_fields = fields

    _procedencia = SolicitudExamenSerializer._procedencia
    _muestras_prefetched = SolicitudExamenSerializer._muestras_prefetched
    get_paciente_nombre = SolicitudExamenSerializer.get_paciente_nombre
    get_medico_interno_nombre = SolicitudExamenSerializer.get_medico_interno_nombre
    get_origen_solicitud_display = SolicitudExamenSerializer.get_origen_solicitud_display
    get_procedencia_display = SolicitudExamenSerializer.get_procedencia_display
    get_orden_abierta = SolicitudExamenSerializer.get_orden_abierta
    get_esperando_recepcion = SolicitudExamenSerializer.get_esperando_recepcion
    get_tipos_muestra_display = SolicitudExamenSerializer.get_tipos_muestra_display
    get_fecha_recepcion_muestra = SolicitudExamenSerializer.get_fecha_recepcion_muestra
    get_puede_agregar_examenes = SolicitudExamenSerializer.get_puede_agregar_examenes
    get_puede_quitar_examenes = SolicitudExamenSerializer.get_puede_quitar_examenes
    get_pedido_adicional = SolicitudExamenSerializer.get_pedido_adicional
    get_tubos_pendientes_extraccion = SolicitudExamenSerializer.get_tubos_pendientes_extraccion
    get_tubos_pendientes_recepcion = SolicitudExamenSerializer.get_tubos_pendientes_recepcion
    get_estado_obra_social_display = SolicitudExamenSerializer.get_estado_obra_social_display
    get_obra_social_efectiva = SolicitudExamenSerializer.get_obra_social_efectiva
    get_afiliado_efectivo = SolicitudExamenSerializer.get_afiliado_efectivo

    def get_fecha_toma_muestra(self, obj):
        fechas = [
            getattr(m, "fecha_toma", None)
            for m in self._muestras_prefetched(obj)
            if getattr(m, "fecha_toma", None)
        ]
        return max(fechas) if fechas else None

    def to_representation(self, instance):
        try:
            data = super().to_representation(instance)
        except Exception:
            logger.exception(
                "to_representation SolicitudExamen id=%s",
                getattr(instance, "pk", None),
            )
            return {
                "id": getattr(instance, "pk", None),
                "numero": getattr(instance, "numero", None),
                "paciente": getattr(instance, "paciente_id", None),
                "paciente_nombre": None,
                "paciente_dni": None,
                "medico_display": None,
                "origen_solicitud": getattr(instance, "origen_solicitud", None),
                "origen_solicitud_display": None,
                "procedencia_display": None,
                "estado": getattr(instance, "estado", None),
                "fecha_solicitud": getattr(instance, "fecha_solicitud", None),
                "fecha_toma_muestra": None,
                "resultados": [],
                "resultados_visibles": False,
            }
        data["resultados"] = []
        data["resultados_visibles"] = False
        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        return _ocultar_detalle_clinico_secretaria(data, user)


class SolicitudExamenCreateSerializer(serializers.ModelSerializer):
    """
    Serializer de escritura para SolicitudExamen.
    Campos: paciente_id, medico_id (opcional), medico_externo_nombre (opcional),
    origen_solicitud, examenes_ids (ListField de ints), paneles_ids (ListField de ints).
    Método create: Crea la Solicitud y los ResultadoExamen asociados en estado PENDIENTE.
    """
    paciente_id = serializers.PrimaryKeyRelatedField(
        queryset=Paciente.objects.all(),
        source='paciente',
        write_only=True,
        help_text="ID del paciente"
    )
    medico_id = serializers.PrimaryKeyRelatedField(
        queryset=Medico.objects.all(),
        source='medico_interno',
        write_only=True,
        required=False,
        allow_null=True,
        help_text="ID del médico interno (opcional)"
    )
    examenes_ids = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=True
    )
    paneles_ids = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=True
    )
    consulta_hc_id = serializers.PrimaryKeyRelatedField(
        queryset=Consulta.objects.all(),
        source='consulta_hc',
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Segunda orden el mismo día: solo ensayos ya informados de un INFORMADO_PARCIAL.
    repeticion_control = serializers.BooleanField(
        write_only=True,
        required=False,
        default=False,
    )
    # Uso interno / lab: crear orden nueva sin merge (no salta anti-dup por material).
    forzar_nueva_orden = serializers.BooleanField(
        write_only=True,
        required=False,
        default=False,
        help_text=(
            "Si true, omite merge a orden abierta. No salta el anti-duplicado "
            "paciente+material+fecha_programada_toma."
        ),
    )
    material_pedido = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Código de material (SANGRE, ORINA…). Obligatorio en altas nuevas.",
    )
    # Snapshot OS del pedido (opcional; vacío → fallback ficha paciente en lectura).
    obra_social = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        default="",
        help_text="Obra social a registrar en esta orden (y upsert en afiliaciones del paciente).",
    )
    numero_afiliado = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        default="",
        help_text="N° de afiliado a registrar en esta orden.",
    )
    afiliacion_id = serializers.IntegerField(
        write_only=True,
        required=False,
        allow_null=True,
        default=None,
        help_text="Afiliación existente del paciente (opcional; prioridad sobre texto).",
    )
    
    class Meta:
        model = SolicitudExamen
        fields = [
            'id',
            'paciente_id',
            'medico_id',
            'medico_externo_nombre',
            'origen_solicitud',
            'examenes_ids',
            'paneles_ids',
            'consulta_hc_id',
            'fecha_programada_toma',
            'material_pedido',
            'fecha_entrega_prometida',
            'observaciones',
            'repeticion_control',
            'forzar_nueva_orden',
            'obra_social',
            'numero_afiliado',
            'afiliacion_id',
        ]
        read_only_fields = ['id']
        extra_kwargs = {
            'fecha_programada_toma': {'required': True},
        }
    
    def validate_origen_solicitud(self, value):
        normalizado = normalizar_origen_solicitud(value)
        if value and not normalizado:
            raise serializers.ValidationError('Origen clínico no válido.')
        return normalizado or value

    def validate_fecha_programada_toma(self, value):
        if value is None:
            raise serializers.ValidationError('La fecha de extracción es obligatoria.')
        return value

    def validate(self, attrs):
        origen = normalizar_origen_solicitud(attrs.get('origen_solicitud')) or attrs.get('origen_solicitud')
        consulta = attrs.get('consulta_hc')
        medico_ext = (attrs.get('medico_externo_nombre') or '').strip()
        medico_int = attrs.get('medico_interno')

        if consulta and es_origen_ambulatorio_externo(origen):
            raise serializers.ValidationError(
                {'origen_solicitud': 'Una orden vinculada a consulta no puede ser ambulatorio externo.'}
            )
        if es_origen_ambulatorio_externo(origen) and not medico_ext and not medico_int:
            raise serializers.ValidationError(
                {'medico_externo_nombre': 'Indique el médico solicitante de la receta externa.'}
            )
        if es_origen_ambulatorio_externo(origen):
            attrs['medico_interno'] = None
        if not attrs.get('fecha_programada_toma'):
            raise serializers.ValidationError(
                {'fecha_programada_toma': 'Indicá el día de la extracción.'}
            )

        request = self.context.get('request')
        user = getattr(request, 'user', None) if request is not None else None
        if user is not None:
            from medicos.ambito import (
                medico_de_user,
                origen_lims_permitido_para_medico,
                user_medico_es_solo_ambulatorio,
            )
            if user_medico_es_solo_ambulatorio(user):
                origen_check = origen
                medico_actor = medico_de_user(user)
                # Si no vino origen explícito pero el médico interno es el actor, igual restringimos.
                if not origen_lims_permitido_para_medico(medico_actor, origen_check):
                    raise serializers.ValidationError(
                        {
                            'origen_solicitud': (
                                'Tu perfil es solo ambulatorio: no podés crear órdenes de '
                                'guardia ni internación.'
                            )
                        }
                    )
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        """
        Create granular (lab/bio/admin). Médico/secretaría: pedidos-completos.

        Anti-dup: paciente + material_pedido + fecha_programada_toma.
        Paneles: solo componentes del material de la orden.
        forzar_nueva_orden no salta anti-dup.
        """
        from laboratorio.material_pedido_orden import (
            MATERIALES_UNIFICABLES_AMBULATORIO,
            adquirir_locks_materiales,
            buscar_conflictos_materiales_clinicos,
            componentes_panel_por_material,
            material_pedido_valido,
            muestra_codigo_a_material,
            normalizar_material_pedido,
            tipo_examen_compatible_con_material,
        )
        from laboratorio.origen_solicitud import es_origen_ambulatorio
        from laboratorio.restricciones_frecuencia import (
            RestriccionFrecuenciaError,
            assert_puede_agregar_ensayos,
        )
        from laboratorio.solicitud_orden_abierta import (
            RepeticionControlError,
            _resolver_tipo_examen_ids,
            assert_repeticion_control_valida,
        )

        examenes_ids = validated_data.pop('examenes_ids', [])
        paneles_ids = validated_data.pop('paneles_ids', [])
        repeticion_control = bool(validated_data.pop('repeticion_control', False))
        validated_data.pop('forzar_nueva_orden', False)  # no salta anti-dup
        origen_explicito = validated_data.pop('origen_solicitud', None)
        obra_social_in = validated_data.pop('obra_social', None)
        numero_afiliado_in = validated_data.pop('numero_afiliado', None)
        afiliacion_id = validated_data.pop('afiliacion_id', None)
        paciente = validated_data.get('paciente')
        consulta_hc = validated_data.get('consulta_hc')
        fecha_toma = validated_data.get('fecha_programada_toma')
        request = self.context.get('request')
        user = getattr(request, 'user', None) if request is not None else None
        validated_data['origen_solicitud'] = inferir_origen_solicitud(
            paciente_id=paciente.pk,
            consulta_hc=consulta_hc,
            origen_explicito=origen_explicito,
        )
        if user is not None:
            from medicos.ambito import (
                medico_de_user,
                origen_lims_permitido_para_medico,
                user_medico_es_solo_ambulatorio,
            )
            if user_medico_es_solo_ambulatorio(user) and not origen_lims_permitido_para_medico(
                medico_de_user(user), validated_data['origen_solicitud']
            ):
                raise serializers.ValidationError(
                    {
                        'origen_solicitud': (
                            'Tu perfil es solo ambulatorio: no podés crear órdenes de '
                            'guardia ni internación.'
                        )
                    }
                )

        # Inferir / validar material_pedido.
        mat = normalizar_material_pedido(validated_data.get('material_pedido'))
        mats_inf: set[str] = set()
        unificado_ambulatorio = False
        if not mat:
            for tid in examenes_ids or []:
                te = TipoExamen.objects.filter(pk=tid).select_related(
                    "tipo_muestra_requerida"
                ).first()
                if te:
                    tm = getattr(te.tipo_muestra_requerida, "codigo", None) if te.tipo_muestra_requerida_id else None
                    m = muestra_codigo_a_material(tm)
                    if m:
                        mats_inf.add(m)
            for pid in paneles_ids or []:
                panel = PanelExamen.objects.filter(pk=pid).first()
                if panel:
                    for m, _ids in componentes_panel_por_material(panel).items():
                        mats_inf.add(m)
            if len(mats_inf) == 1:
                mat = next(iter(mats_inf))
            elif len(mats_inf) > 1:
                origen_v = (
                    normalizar_origen_solicitud(validated_data.get('origen_solicitud'))
                    or validated_data.get('origen_solicitud')
                    or ''
                )
                if (
                    es_origen_ambulatorio(origen_v)
                    and mats_inf.issubset(MATERIALES_UNIFICABLES_AMBULATORIO)
                ):
                    # Una orden ambulatoria con sangre/orina/MF: material vacío.
                    mat = ""
                    unificado_ambulatorio = True
                else:
                    raise serializers.ValidationError(
                        {
                            'material_pedido': (
                                'Indicá material_pedido: la selección incluye varios materiales. '
                                'Preferí POST /lab/pedidos-completos/.'
                            )
                        }
                    )
        if (
            not material_pedido_valido(mat)
            and not repeticion_control
            and not unificado_ambulatorio
        ):
            raise serializers.ValidationError(
                {'material_pedido': 'material_pedido es obligatorio en altas nuevas.'}
            )
        validated_data['material_pedido'] = mat or ""

        if repeticion_control:
            try:
                origen_parcial = assert_repeticion_control_valida(
                    paciente_id=paciente.pk,
                    fecha_programada_toma=fecha_toma,
                    examenes_ids=examenes_ids,
                    paneles_ids=paneles_ids,
                )
            except RepeticionControlError as exc:
                raise serializers.ValidationError(str(exc)) from exc
            obs = (validated_data.get('observaciones') or '').strip()
            ref = origen_parcial.numero or f'#{origen_parcial.pk}'
            prefijo = f'Repetición/control de orden {ref}.'
            validated_data['observaciones'] = f'{prefijo} {obs}'.strip() if obs else prefijo
            if not mat:
                validated_data['material_pedido'] = (
                    getattr(origen_parcial, 'material_pedido', None) or ""
                )
                mat = validated_data['material_pedido']
        elif (mat or unificado_ambulatorio) and fecha_toma is not None:
            mats_lock = {mat} if mat else set(mats_inf)
            adquirir_locks_materiales(paciente.pk, mats_lock, fecha_toma)
            conflictos = buscar_conflictos_materiales_clinicos(
                paciente.pk, fecha_toma, mats_lock
            )
            if conflictos:
                raise serializers.ValidationError(conflictos[0].mensaje)

        # Tipos: paneles repartidos por material (sin expansión total).
        tipos_resueltos: set[int] = set()
        paneles_vincular: set[int] = set()
        if unificado_ambulatorio:
            from laboratorio.pedidos_completos import _resolver_tipos_materiales_permitidos

            tipos_resueltos, paneles_vincular, errores = _resolver_tipos_materiales_permitidos(
                list(examenes_ids or []), list(paneles_ids or []), mats_inf
            )
            if errores:
                raise serializers.ValidationError(errores[0])
        elif mat:
            from laboratorio.pedidos_completos import _resolver_tipos_para_material

            tipos_resueltos, paneles_vincular, errores = _resolver_tipos_para_material(
                list(examenes_ids or []), list(paneles_ids or []), mat
            )
            if errores:
                raise serializers.ValidationError(errores[0])
        else:
            tipos_resueltos, paneles_vincular = _resolver_tipo_examen_ids(
                examenes_ids, paneles_ids
            )

        try:
            assert_puede_agregar_ensayos(
                user,
                paciente.pk,
                tipos_resueltos,
                origen_solicitud=validated_data.get("origen_solicitud"),
            )
        except RestriccionFrecuenciaError as exc:
            raise serializers.ValidationError(str(exc)) from exc

        from laboratorio.restricciones_guardia_catalogo import (
            GuardiaCatalogoError,
            assert_examenes_permitidos_en_guardia,
        )

        try:
            assert_examenes_permitidos_en_guardia(
                origen_solicitud=validated_data.get("origen_solicitud"),
                examenes_ids=examenes_ids,
                paneles_ids=paneles_ids,
            )
        except GuardiaCatalogoError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc

        from pacientes.afiliaciones import (
            normalizar_snapshot_os,
            upsert_afiliacion,
        )
        from pacientes.models import PacienteAfiliacion

        snap_os, snap_afil = "", ""
        if afiliacion_id is not None:
            try:
                afil = PacienteAfiliacion.objects.get(
                    pk=afiliacion_id, paciente_id=paciente.pk, activo=True
                )
            except PacienteAfiliacion.DoesNotExist as exc:
                raise serializers.ValidationError(
                    {"afiliacion_id": "Afiliación inexistente para este paciente."}
                ) from exc
            # afil.obra_social es FK ObraSocial; snapshot LIMS exige str (label).
            snap_os, snap_afil = normalizar_snapshot_os(
                afil.obra_social, afil.numero_afiliado or ""
            )
            upsert_afiliacion(
                paciente,
                obra_social=snap_os,
                numero_afiliado=snap_afil,
                marcar_principal=True,
            )
        elif obra_social_in is not None or numero_afiliado_in is not None:
            snap_os, snap_afil = normalizar_snapshot_os(
                obra_social_in, numero_afiliado_in
            )
            if snap_os:
                upsert_afiliacion(
                    paciente,
                    obra_social=snap_os,
                    numero_afiliado=snap_afil,
                    marcar_principal=True,
                )

        if snap_os:
            validated_data["obra_social_orden"] = snap_os
            validated_data["afiliado_orden"] = snap_afil

        # Snapshot de diagnóstico vigente (lista de problemas / principal).
        if not (validated_data.get("diagnostico_orden") or "").strip():
            from pacientes.problemas import diagnostico_vigente_snapshot

            dx_txt, dx_cie_id = diagnostico_vigente_snapshot(paciente.pk)
            if dx_txt:
                validated_data["diagnostico_orden"] = dx_txt
            if dx_cie_id and not validated_data.get("diagnostico_cie_orden_id"):
                validated_data["diagnostico_cie_orden_id"] = dx_cie_id

        solicitud = SolicitudExamen.objects.create(**validated_data)
        solicitud._orden_merged = False

        if paneles_vincular:
            solicitud.paneles.set(list(paneles_vincular))

        tipos_examen_creados = set()
        from laboratorio.derivacion_service import defaults_derivacion_para_tipo
        from laboratorio.examen_orina_micro import valor_inicial_resultado

        for tipo_examen_id in sorted(tipos_resueltos):
            try:
                tipo_examen = TipoExamen.objects.select_related(
                    "laboratorio_derivacion", "tipo_muestra_requerida"
                ).get(id=tipo_examen_id)
                # tipos_resueltos ya incluye insumos cruzados (CREATI en clearance).
                ResultadoExamen.objects.create(
                    solicitud=solicitud,
                    tipo_examen=tipo_examen,
                    valor_obtenido=valor_inicial_resultado(tipo_examen),
                    es_patologico=False,
                    **defaults_derivacion_para_tipo(tipo_examen),
                )
                tipos_examen_creados.add(tipo_examen_id)
            except TipoExamen.DoesNotExist:
                logger.warning(f"TipoExamen con ID {tipo_examen_id} no existe")

        if tipos_examen_creados:
            solicitud.tipos_examen.set(list(tipos_examen_creados))

        return solicitud


class SolicitudExamenUpdateSerializer(serializers.ModelSerializer):
    """
    Edición de cabecera de orden LIMS (lab/bio/admin).
    Permitido mientras la orden no esté FINALIZADO. ``paciente_id`` solo se
    acepta si no cambia: el cambio de paciente va por ``cambiar-paciente``.
    """

    paciente_id = serializers.PrimaryKeyRelatedField(
        queryset=Paciente.objects.all(),
        source="paciente",
        required=False,
    )
    medico_id = serializers.PrimaryKeyRelatedField(
        queryset=Medico.objects.all(),
        source="medico_interno",
        required=False,
        allow_null=True,
    )
    obra_social = serializers.CharField(
        required=False, allow_blank=True, write_only=True
    )
    numero_afiliado = serializers.CharField(
        required=False, allow_blank=True, write_only=True
    )
    afiliacion_id = serializers.IntegerField(
        required=False, allow_null=True, write_only=True
    )

    class Meta:
        model = SolicitudExamen
        fields = [
            "paciente_id",
            "medico_id",
            "medico_externo_nombre",
            "origen_solicitud",
            "fecha_programada_toma",
            "fecha_entrega_prometida",
            "observaciones",
            "obra_social",
            "numero_afiliado",
            "afiliacion_id",
        ]

    def validate_origen_solicitud(self, value):
        normalizado = normalizar_origen_solicitud(value)
        if value and not normalizado:
            raise serializers.ValidationError("Origen clínico no válido.")
        return normalizado or value

    def validate(self, attrs):
        instance = self.instance
        if instance is not None and getattr(instance, "estado", None) == "FINALIZADO":
            raise serializers.ValidationError(
                "No se puede editar una orden finalizada."
            )
        nuevo_paciente = attrs.get("paciente")
        if (
            instance is not None
            and nuevo_paciente is not None
            and nuevo_paciente.pk != instance.paciente_id
        ):
            # Cambiar paciente mueve también tubos/micro: acción explícita.
            raise serializers.ValidationError(
                {
                    "paciente_id": (
                        "Para cambiar el paciente usá la acción Cambiar paciente "
                        "(POST …/cambiar-paciente/)."
                    )
                }
            )

        origen = attrs.get("origen_solicitud", getattr(instance, "origen_solicitud", None))
        origen = normalizar_origen_solicitud(origen) or origen
        consulta = getattr(instance, "consulta_hc", None) if instance else None
        if "medico_externo_nombre" in attrs:
            medico_ext = (attrs.get("medico_externo_nombre") or "").strip()
        else:
            medico_ext = (getattr(instance, "medico_externo_nombre", None) or "").strip()
        if "medico_interno" in attrs:
            medico_int = attrs.get("medico_interno")
        else:
            medico_int = getattr(instance, "medico_interno", None) if instance else None

        if consulta and es_origen_ambulatorio_externo(origen):
            raise serializers.ValidationError(
                {
                    "origen_solicitud": (
                        "Una orden vinculada a consulta no puede ser ambulatorio externo."
                    )
                }
            )
        if es_origen_ambulatorio_externo(origen) and not medico_ext and not medico_int:
            raise serializers.ValidationError(
                {
                    "medico_externo_nombre": (
                        "Indique el médico solicitante de la receta externa."
                    )
                }
            )
        if es_origen_ambulatorio_externo(origen):
            attrs["medico_interno"] = None
            if "medico_externo_nombre" in attrs:
                attrs["medico_externo_nombre"] = medico_ext

        if "fecha_programada_toma" in attrs and attrs.get("fecha_programada_toma") is None:
            raise serializers.ValidationError(
                {"fecha_programada_toma": "La fecha de extracción es obligatoria."}
            )
        if (
            instance is not None
            and "fecha_programada_toma" in attrs
            and getattr(instance, "estado", None) == "PENDIENTE"
        ):
            nueva = attrs["fecha_programada_toma"]
            if nueva != getattr(instance, "fecha_programada_toma", None):
                from laboratorio.material_pedido_orden import (
                    buscar_conflictos_materiales_clinicos,
                    inferir_materiales_de_solicitud,
                )

                inf = inferir_materiales_de_solicitud(instance)
                mats = set(inf.materiales)
                if mats:
                    conflictos = buscar_conflictos_materiales_clinicos(
                        instance.paciente_id,
                        nueva,
                        mats,
                        exclude_solicitud_id=instance.pk,
                    )
                    if conflictos:
                        raise serializers.ValidationError(
                            {"fecha_programada_toma": conflictos[0].mensaje}
                        )

        from pacientes.afiliaciones import normalizar_snapshot_os, upsert_afiliacion
        from pacientes.models import PacienteAfiliacion

        afiliacion_id = attrs.pop("afiliacion_id", serializers.empty)
        obra_social_in = attrs.pop("obra_social", serializers.empty)
        numero_afiliado_in = attrs.pop("numero_afiliado", serializers.empty)
        if (
            afiliacion_id is not serializers.empty
            or obra_social_in is not serializers.empty
            or numero_afiliado_in is not serializers.empty
        ):
            paciente = attrs.get("paciente") or (
                getattr(instance, "paciente", None) if instance else None
            )
            if paciente is None:
                raise serializers.ValidationError(
                    {"paciente_id": "Paciente requerido para actualizar obra social."}
                )
            snap_os, snap_afil = "", ""
            if afiliacion_id is not serializers.empty and afiliacion_id is not None:
                try:
                    afil = PacienteAfiliacion.objects.get(
                        pk=afiliacion_id, paciente_id=paciente.pk, activo=True
                    )
                except PacienteAfiliacion.DoesNotExist as exc:
                    raise serializers.ValidationError(
                        {"afiliacion_id": "Afiliación inexistente para este paciente."}
                    ) from exc
                snap_os, snap_afil = normalizar_snapshot_os(
                    afil.obra_social, afil.numero_afiliado or ""
                )
                upsert_afiliacion(
                    paciente,
                    obra_social=snap_os,
                    numero_afiliado=snap_afil,
                    marcar_principal=True,
                )
            else:
                os_raw = (
                    ""
                    if obra_social_in is serializers.empty
                    else obra_social_in
                )
                afil_raw = (
                    ""
                    if numero_afiliado_in is serializers.empty
                    else numero_afiliado_in
                )
                snap_os, snap_afil = normalizar_snapshot_os(os_raw, afil_raw)
                if snap_os:
                    upsert_afiliacion(
                        paciente,
                        obra_social=snap_os,
                        numero_afiliado=snap_afil,
                        marcar_principal=True,
                    )
            attrs["obra_social_orden"] = snap_os
            attrs["afiliado_orden"] = snap_afil

        return attrs


class TomarMuestraItemSerializer(serializers.Serializer):
    """Ítem de toma física al marcar la orden en etapa de muestra."""

    tipo_muestra_id = serializers.IntegerField()
    tipo_contenedor_id = serializers.IntegerField(required=False, allow_null=True)
    observaciones = serializers.CharField(required=False, allow_blank=True, default="")


class TomarMuestraOrdenSerializer(serializers.Serializer):
    """Payload opcional para POST …/tomar-muestra/ (crear tubos/etiquetas; toma por escaneo)."""

    muestras = TomarMuestraItemSerializer(many=True, required=False, allow_empty=True)


class EnviarInformeOrdenSerializer(serializers.Serializer):
    """POST …/enviar-informe/ — canales de entrega al paciente y/o médico solicitante."""

    email = serializers.BooleanField(required=False, default=False)
    whatsapp = serializers.BooleanField(required=False, default=False)
    email_medico = serializers.BooleanField(required=False, default=False)
    whatsapp_medico = serializers.BooleanField(required=False, default=False)
    estado_esperado = serializers.ChoiceField(
        choices=('INFORMADO_PARCIAL', 'FINALIZADO'), required=False,
    )

    def validate(self, attrs):
        if not (
            attrs.get("email")
            or attrs.get("whatsapp")
            or attrs.get("email_medico")
            or attrs.get("whatsapp_medico")
        ):
            raise serializers.ValidationError(
                "Indique al menos un canal: email o whatsapp (paciente y/o médico)."
            )
        return attrs

