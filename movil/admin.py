from django.contrib import admin

from .models import FavoritoLabMedico, PagoReservaTurno, PaqueteLabContexto, RetencionTurnoCBU


@admin.register(PaqueteLabContexto)
class PaqueteLabContextoAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'contexto', 'activo', 'orden')
    list_filter = ('contexto', 'activo')
    search_fields = ('codigo', 'nombre', 'descripcion')
    filter_horizontal = ('paneles', 'examenes')
    ordering = ('contexto', 'orden', 'nombre')


@admin.register(FavoritoLabMedico)
class FavoritoLabMedicoAdmin(admin.ModelAdmin):
    list_display = ('medico', 'panel', 'tipo_examen', 'orden')
    list_filter = ('medico',)
    search_fields = (
        'medico__apellido',
        'medico__nombre',
        'panel__codigo',
        'panel__nombre',
        'tipo_examen__codigo',
        'tipo_examen__nombre',
    )
    raw_id_fields = ('medico', 'panel', 'tipo_examen')


class _SoloLecturaAdmin(admin.ModelAdmin):
    """TURNOS-M05: los pagos y retenciones solo nacen/cambian por el circuito auditado."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PagoReservaTurno)
class PagoReservaTurnoAdmin(_SoloLecturaAdmin):
    list_display = ('id', 'tipo', 'estado', 'medio', 'monto', 'paciente', 'turno', 'creado_en')
    list_filter = ('tipo', 'estado', 'medio')
    search_fields = ('referencia', 'paciente__dni', 'paciente__apellido')
    raw_id_fields = ('paciente', 'turno')
    readonly_fields = ('creado_en', 'actualizado_en')


@admin.register(RetencionTurnoCBU)
class RetencionTurnoCBUAdmin(_SoloLecturaAdmin):
    # Sin CBU, titular ni imágenes en el admin.
    list_display = ('id', 'estado', 'medico', 'fecha_hora_inicio', 'creado_en', 'vence_en', 'turno')
    list_filter = ('estado',)
    exclude = ('cbu', 'cbu_titular', 'destino_hash')
    raw_id_fields = ('paciente', 'medico', 'horario', 'recurso', 'turno', 'pago', 'verificado_por')
