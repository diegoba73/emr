from django.contrib import admin

from .models import Novedad


@admin.register(Novedad)
class NovedadAdmin(admin.ModelAdmin):
    list_display = ('titulo', 'audiencia', 'activo', 'fecha', 'orden', 'updated_at')
    list_filter = ('activo', 'audiencia')
    search_fields = ('titulo', 'cuerpo')
    ordering = ('orden', '-fecha', '-id')
