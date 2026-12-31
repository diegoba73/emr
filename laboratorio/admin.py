"""
Admin panel para la app laboratorio.
"""
from django.contrib import admin
from django.utils.html import format_html

from auditoria.audit_service import log_create, log_event, log_update
from auditoria.snapshot import safe_model_snapshot
from .models import (
    TipoMuestra,
    TipoExamen,
    PanelExamen,
    SolicitudExamen,
    ResultadoExamen,
    AreaLaboratorio,
    SeccionLaboratorio,
    TipoContenedor,
    Muestra,
    EventoMuestra,
)


class AdminAuditadoMixin:
    """
    A01 (auditoría 2026-12-10): trazabilidad de altas/cambios/bajas hechos desde
    /admin/. NO bloquea ni cambia permisos (restricción de compatibilidad); deja
    AuditEvent con actor, snapshot antes/después (PHI redactada por snapshot),
    campos modificados y, para resultados, si estaba validado al editarse.
    El requisito de reapertura con motivo queda pendiente de aprobación.
    """

    def save_model(self, request, obj, form, change):
        previo = self.model._default_manager.get(pk=obj.pk) if change and obj.pk else None
        form._admin_audit_before = safe_model_snapshot(previo) if previo is not None else None
        form._admin_audit_validado_previo = bool(
            previo is not None and getattr(previo, 'validado_por_id', None)
        )
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        metadata = {
            'origen': 'django_admin',
            'campos_modificados': list(form.changed_data),
        }
        if getattr(form, '_admin_audit_validado_previo', False):
            metadata['editado_estando_validado'] = True
        kw = dict(actor=request.user, entity=form.instance, module='laboratorio', metadata=metadata)
        if change:
            log_update(before=getattr(form, '_admin_audit_before', None), **kw)
        else:
            log_create(**kw)

    def delete_model(self, request, obj):
        before, pk, label = safe_model_snapshot(obj), obj.pk, obj._meta.label
        super().delete_model(request, obj)
        log_event(action='DELETE', actor=request.user, entity_type=label, entity_id=str(pk),
                  before=before, after=None, module='laboratorio',
                  metadata={'origen': 'django_admin'})

    def delete_queryset(self, request, queryset):
        items = [(safe_model_snapshot(o), o.pk, o._meta.label) for o in queryset]
        super().delete_queryset(request, queryset)
        for before, pk, label in items:
            log_event(action='DELETE', actor=request.user, entity_type=label, entity_id=str(pk),
                      before=before, after=None, module='laboratorio',
                      metadata={'origen': 'django_admin', 'accion_masiva': True})


@admin.register(AreaLaboratorio)
class AreaLaboratorioAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "activo")
    search_fields = ("codigo", "nombre")


@admin.register(SeccionLaboratorio)
class SeccionLaboratorioAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "area", "activo")
    list_filter = ("area", "activo")
    search_fields = ("codigo", "nombre")


@admin.register(TipoContenedor)
class TipoContenedorAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "activo")
    search_fields = ("codigo", "nombre")


class EventoMuestraInline(admin.TabularInline):
    model = EventoMuestra
    extra = 0
    readonly_fields = ("accion", "estado_anterior", "estado_nuevo", "actor", "fecha", "metadata", "request_id")
    can_delete = False


@admin.register(Muestra)
class MuestraAdmin(admin.ModelAdmin):
    list_display = ("codigo_barra", "codigo_instrumento", "solicitud", "paciente", "estado", "tipo_muestra", "created_at")
    list_filter = ("estado",)
    search_fields = ("codigo_barra", "codigo_instrumento", "solicitud__numero")
    readonly_fields = ("codigo_barra", "codigo_instrumento", "created_at", "updated_at")
    inlines = [EventoMuestraInline]


@admin.register(TipoMuestra)
class TipoMuestraAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'color_tubo', 'activo')
    list_filter = ('activo',)
    search_fields = ('codigo', 'nombre')
    ordering = ('nombre',)


@admin.register(TipoExamen)
class TipoExamenAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'codigo_nbu', 'ub_nbu', 'nombre', 'abreviatura', 'tipo_muestra_requerida', 'tipo_contenedor', 'metodo', 'unidad_default', 'precio', 'activo')
    list_filter = ('activo', 'tipo_muestra_requerida', 'tipo_contenedor')
    search_fields = ('codigo', 'codigo_nbu', 'nombre', 'abreviatura')
    autocomplete_fields = ('tipo_muestra_requerida', 'tipo_contenedor')
    ordering = ('nombre',)

    def save_model(self, request, obj, form, change):
        from laboratorio.resultados_clinicos import (
            CAMPOS_REFERENCIA_TIPO_EXAMEN,
            referencias_tipo_examen_cambiaron,
            refrescar_snapshots_resultados_no_validados,
        )

        refs_antes = None
        if change and obj.pk:
            prev = TipoExamen.objects.filter(pk=obj.pk).first()
            if prev is not None:
                refs_antes = {c: getattr(prev, c, None) for c in CAMPOS_REFERENCIA_TIPO_EXAMEN}
        super().save_model(request, obj, form, change)
        if refs_antes is not None and referencias_tipo_examen_cambiaron(refs_antes, obj):
            refrescar_snapshots_resultados_no_validados(obj)


@admin.register(PanelExamen)
class PanelExamenAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'codigo_nbu', 'ub_nbu', 'nombre', 'get_tipos_examen_count', 'activo')
    list_filter = ('activo',)
    search_fields = ('codigo', 'codigo_nbu', 'nombre')
    filter_horizontal = ('tipos_examen',)
    ordering = ('nombre',)

    def get_tipos_examen_count(self, obj):
        """Muestra la cantidad de tipos de examen en el panel"""
        return obj.tipos_examen.count()
    get_tipos_examen_count.short_description = 'Cantidad de Exámenes'


@admin.register(SolicitudExamen)
class SolicitudExamenAdmin(AdminAuditadoMixin, admin.ModelAdmin):
    list_display = (
        'numero',
        'paciente',
        'medico_display',
        'origen_solicitud',
        'estado',
        'estado_obra_social',
        'fecha_solicitud',
        'fecha_programada_toma',
        'fecha_entrega_prometida',
    )
    list_filter = ('estado', 'estado_obra_social', 'origen_solicitud', 'fecha_solicitud', 'fecha_programada_toma')
    search_fields = (
        'numero',
        'paciente__nombre',
        'paciente__apellido',
        'paciente__dni',
        'medico_interno__nombre',
        'medico_interno__apellido',
        'medico_externo_nombre',
    )
    readonly_fields = ('numero', 'fecha_solicitud')
    filter_horizontal = ('tipos_examen', 'paneles')
    date_hierarchy = 'fecha_solicitud'

    fieldsets = (
        ('Información Básica', {
            'fields': (
                'numero',
                'paciente',
                'origen_solicitud',
                'estado',
                'estado_obra_social',
                'monto_debe_abonar',
            )
        }),
        ('Médico (Híbrido)', {
            'fields': (
                'medico_interno',
                'medico_externo_nombre',
            ),
            'description': 'Médico interno (del EMR) o externo (papel)'
        }),
        ('Exámenes Solicitados', {
            'fields': (
                'tipos_examen',
                'paneles',
            )
        }),
        ('Fechas', {
            'fields': (
                'fecha_solicitud',
                'fecha_programada_toma',
                'fecha_entrega_prometida',
            )
        }),
        ('Observaciones', {
            'fields': ('observaciones',),
            'classes': ('collapse',)
        }),
    )

    def medico_display(self, obj):
        """
        Muestra claramente si es médico interno o externo.
        """
        if obj.medico_interno:
            return format_html(
                '<span style="color: green;">✓ Interno:</span> {}',
                obj.medico_interno.nombre_completo
            )
        elif obj.medico_externo_nombre:
            return format_html(
                '<span style="color: orange;">📄 Externo:</span> {}',
                obj.medico_externo_nombre
            )
        return format_html('<span style="color: red;">Sin médico</span>')
    medico_display.short_description = 'Médico'


@admin.register(ResultadoExamen)
class ResultadoExamenAdmin(AdminAuditadoMixin, admin.ModelAdmin):
    list_display = (
        'solicitud',
        'tipo_examen',
        'valor_obtenido',
        'es_patologico',
        'validado_por',
        'fecha_validacion',
    )
    list_filter = ('es_patologico', 'fecha_validacion', 'tipo_examen')
    search_fields = (
        'solicitud__numero',
        'solicitud__paciente__nombre',
        'solicitud__paciente__apellido',
        'tipo_examen__nombre',
        'valor_obtenido',
    )
    readonly_fields = ('fecha_validacion',)
    autocomplete_fields = ('solicitud', 'tipo_examen', 'validado_por')

    fieldsets = (
        ('Información Básica', {
            'fields': (
                'solicitud',
                'tipo_examen',
            )
        }),
        ('Resultado', {
            'fields': (
                'valor_obtenido',
                'es_patologico',
            )
        }),
        ('Validación', {
            'fields': (
                'validado_por',
                'fecha_validacion',
            )
        }),
        ('Observaciones', {
            'fields': ('observaciones',),
            'classes': ('collapse',)
        }),
    )


from .models_instrumentos import InterfazInstrumento, MapeoAnalitoInstrumento, MensajeInstrumento


@admin.register(InterfazInstrumento)
class InterfazInstrumentoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "driver", "equipo", "transporte", "activo", "ultimo_contacto")
    list_filter = ("driver", "activo", "transporte")
    search_fields = ("nombre", "equipo__codigo")


@admin.register(MapeoAnalitoInstrumento)
class MapeoAnalitoInstrumentoAdmin(admin.ModelAdmin):
    list_display = ("interfaz", "codigo_instrumento", "tipo_examen", "activo")
    list_filter = ("interfaz", "activo")
    search_fields = ("codigo_instrumento", "tipo_examen__codigo")


@admin.register(MensajeInstrumento)
class MensajeInstrumentoAdmin(admin.ModelAdmin):
    list_display = ("created_at", "interfaz", "direccion", "estado", "sample_id", "detalle")
    list_filter = ("estado", "direccion", "interfaz")
    search_fields = ("sample_id", "detalle")
    readonly_fields = ("created_at", "crudo")

