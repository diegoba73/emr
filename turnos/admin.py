from django.contrib import admin
from django import forms
from .models import (
    Turno,
    HistorialReprogramacionTurno,
    Recurso,
    Atencion,
    ConsultaAmbulatoria,
    RegistroProcedimiento,
    RegistroQuirurgico,
)

def _widget_fecha_hora():
    return forms.SplitDateTimeWidget(date_attrs={'type': 'date'}, time_attrs={'type': 'time'})


class TurnoForm(forms.ModelForm):
    # Campo dividido compatible con el widget (un DateTimeField simple recibiría la
    # lista [fecha, hora] y fallaría). Fin opcional, como en el modelo.
    fecha_hora_inicio = forms.SplitDateTimeField(
        label='Fecha y hora de inicio', widget=_widget_fecha_hora(),
    )
    fecha_hora_fin = forms.SplitDateTimeField(
        label='Fecha y hora de fin', widget=_widget_fecha_hora(), required=False,
    )

    class Meta:
        model = Turno
        fields = '__all__'

    ESTADOS_INACTIVOS = ('CANCELADO', 'DISPONIBLE')

    def clean(self):
        """TURNOS-M05: el admin no ocupa un horario retenido ni traslada un pago de la app.

        Se revisa al crear, al cambiar la franja y también al ACTIVAR un turno
        (CANCELADO/DISPONIBLE → otro estado) aunque no cambie la franja. Sin fin, se
        deriva de la duración del médico. El admin valida dentro de su transacción: los
        cerrojos (paciente → médico → recurso) se sostienen hasta guardar.
        """
        data = super().clean()
        inst = self.instance if self.instance and self.instance.pk else None
        # Valores PERSISTIDOS (no los de la instancia en memoria, que ``_post_clean``
        # pudo haber modificado en un intento previo inválido).
        orig = None
        if inst is not None:
            self._bloquear_turno(inst.pk)  # estudio → sesión → turno antes de releer
            orig = Turno.objects.filter(pk=inst.pk).values(
                'estado', 'paciente_id', 'medico_id', 'recurso_id',
                'fecha_hora_inicio', 'fecha_hora_fin', 'origen', 'modalidad_cobertura',
            ).first()
            if orig is None:
                inst = None
        estado = data.get('estado')
        medico, recurso = data.get('medico'), data.get('recurso')
        inicio, fin = data.get('fecha_hora_inicio'), data.get('fecha_hora_fin')

        def _pk(obj):
            return getattr(obj, 'pk', None)

        if inst is not None and (
            _pk(data.get('paciente')) != orig['paciente_id'] or _pk(medico) != orig['medico_id']
        ):
            from movil.retenciones import MSG_PAGO_NO_TRASLADABLE, turno_con_pago_app

            if turno_con_pago_app(inst):
                raise forms.ValidationError(MSG_PAGO_NO_TRASLADABLE)
        if inst is not None:
            self._proteger_compromiso(inst, orig, data)
        if inicio and not fin and medico is not None:
            from medicos.agenda import duracion_de

            fin = inicio + duracion_de(medico)
            data['fecha_hora_fin'] = fin
        cambia_horario = inst is None or (
            _pk(medico) != orig['medico_id']
            or _pk(recurso) != orig['recurso_id']
            or inicio != orig['fecha_hora_inicio']
            or fin != orig['fecha_hora_fin']
        )
        activa = inst is not None and orig['estado'] in self.ESTADOS_INACTIVOS
        if (
            (cambia_horario or activa) and inicio and fin
            and estado not in self.ESTADOS_INACTIVOS
        ):
            self._bloquear(data.get('paciente'), medico, recurso)
            from medicos.agenda import retencion_bloquea

            if retencion_bloquea(medico, inicio, fin, recurso):
                raise forms.ValidationError('El horario ya está ocupado. Seleccione otro.')
        return data

    @staticmethod
    def _bloquear_turno(turno_id) -> None:
        from django.db import transaction

        if not transaction.get_connection().in_atomic_block:
            return
        from movil import caja_agenda

        caja_agenda.bloquear_turno(turno_id)

    @staticmethod
    def _proteger_compromiso(inst, orig, data) -> None:
        """M09a2b1: con pago de app o cuenta de caja en la cadena, el admin no cambia
        paciente, médico, origen, cobertura, franja, estado ni el recurso fuera de lo
        acordado (usar las acciones del turno). Sin compromiso: sin cambios."""
        from movil import caja_agenda

        propuesto = {
            k: v for k, v in data.items()
            # Fechas vacías = sin dato (el fin se deriva después): no son un cambio.
            if k in caja_agenda.CAMPOS_EDICION and not (k.startswith('fecha_hora') and not v)
        }
        try:
            # Regla única con cerrojos ordenados (pacientes → médicos → recursos, por pk).
            caja_agenda.proteger_edicion_turno(inst.pk, propuesto)
        except caja_agenda.CompromisoAgendaError as exc:
            raise forms.ValidationError(exc.message) from None

    @staticmethod
    def _bloquear(paciente, medico, recurso) -> None:
        from django.db import transaction

        if not transaction.get_connection().in_atomic_block:
            return  # fuera de una transacción no hay cerrojo que sostener
        from medicos.models import Medico
        from movil.retenciones import bloquear_fila
        from turnos.paciente_reserva import bloquear_paciente

        bloquear_paciente(paciente)
        bloquear_fila(Medico, getattr(medico, 'pk', None))
        bloquear_fila(Recurso, getattr(recurso, 'pk', None))


@admin.register(Turno)
class TurnoAdmin(admin.ModelAdmin):
    form = TurnoForm
    list_display = (
        'id',
        'recurso',
        'paciente',
        'medico',
        'fecha_hora_inicio',
        'fecha_hora_fin',
        'estado',
        'origen',
    )
    list_filter = (
        'estado',
        'origen',
        'medico',
        'recurso__tipo_recurso',
        'recurso__ubicacion',
    )
    search_fields = (
        'paciente__nombre',
        'paciente__apellido',
        'medico__nombre',
        'medico__apellido',
        'motivo_reserva',
        'recurso__nombre',
    )
    date_hierarchy = 'fecha_hora_inicio'
    autocomplete_fields = ('paciente', 'medico', 'recurso')

    # M09a2b1: un turno de una cadena con pagos o cuentas de caja no se borra (ni suelto,
    # ni por lote, ni en cascada desde la ficha). Se relee bajo cerrojo en la misma
    # transacción del borrado.
    def has_delete_permission(self, request, obj=None):
        if obj is not None:
            from movil import caja_agenda

            if caja_agenda.tiene_compromiso(obj.pk):
                return False
        return super().has_delete_permission(request, obj)

    def delete_model(self, request, obj):
        from django.contrib import messages
        from django.db import transaction

        from movil import caja_agenda

        with transaction.atomic():
            _bloquear_turnos_ordenados([obj.pk])
            if caja_agenda.tiene_compromiso(obj.pk):
                self.message_user(request, _MSG_TURNOS, messages.ERROR)
                return
            super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        from django.contrib import messages
        from django.db import transaction

        from movil import caja_agenda

        with transaction.atomic():
            ids = _bloquear_turnos_ordenados(list(queryset.values_list('pk', flat=True)))
            if caja_agenda.turnos_protegidos(ids):
                self.message_user(request, _MSG_TURNOS, messages.ERROR)
                return
            super().delete_queryset(request, queryset)


_MSG_ESLABONES = 'Hay eslabones de cadenas con pagos o cuentas de caja: no se borran.'
_MSG_TURNOS = 'Hay turnos con pagos o cuentas de caja asociadas: no se borran.'


def _bloquear_turnos_ordenados(turnos) -> list:
    """Bloquea (estudio → sesión → turno) cada turno, en orden de pk; devuelve la lista."""
    from movil import caja_agenda
    from movil.retenciones import bloquear_fila

    lista = sorted({t for t in turnos if t})
    for t in lista:
        caja_agenda.bloquear_previos(t)  # estudios/sesiones antes de CUALQUIER turno
    for t in lista:
        bloquear_fila(Turno, t)
    return lista


class HistorialReprogramacionForm(forms.ModelForm):
    class Meta:
        model = HistorialReprogramacionTurno
        fields = '__all__'

    def clean(self):
        """M09a2b1: alta/edición de eslabones solo si ninguno de los turnos (los nuevos ni
        los persistidos) está en una cadena con pagos o cuentas de caja. Se bloquea
        estudio → sesión → turno en orden y se relee antes de decidir."""
        from django.db import transaction

        data = super().clean()
        candidatos = {getattr(data.get('turno_anterior'), 'pk', None), getattr(data.get('turno_nuevo'), 'pk', None)}
        if self.instance and self.instance.pk:
            candidatos |= set(
                HistorialReprogramacionTurno.objects.filter(pk=self.instance.pk)
                .values_list('turno_anterior_id', 'turno_nuevo_id').first() or ()
            )
        candidatos.discard(None)
        from movil import caja_agenda

        if transaction.get_connection().in_atomic_block:
            for t in sorted(candidatos):
                caja_agenda.bloquear_turno(t)
        if any(caja_agenda.tiene_compromiso(t) for t in candidatos):
            raise forms.ValidationError(caja_agenda.MSG['historial'])
        return data


class RecursoForm(forms.ModelForm):
    class Meta:
        model = Recurso
        fields = '__all__'

    def clean(self):
        """M09a2b1: sede y tipo fijos si hay turnos en cadenas con dinero (nombre y baja
        lógica siguen editables)."""
        from django.db import transaction

        data = super().clean()
        if self.instance and self.instance.pk:
            from movil import caja_agenda
            from movil.retenciones import bloquear_fila

            if transaction.get_connection().in_atomic_block:
                bloquear_fila(Recurso, self.instance.pk)
            actual = Recurso.objects.filter(pk=self.instance.pk).values('ubicacion', 'tipo_recurso').first() or {}
            if (
                any(k in data and data[k] != actual.get(k) for k in ('ubicacion', 'tipo_recurso'))
                and caja_agenda.recurso_comprometido(self.instance.pk)
            ):
                raise forms.ValidationError(caja_agenda.MSG['recurso_en_uso'])
        return data


@admin.register(HistorialReprogramacionTurno)
class HistorialReprogramacionTurnoAdmin(admin.ModelAdmin):
    list_display = ('id', 'turno_anterior', 'turno_nuevo', 'actor', 'created_at')
    search_fields = ('motivo', 'turno_anterior__id', 'turno_nuevo__id')
    autocomplete_fields = ('turno_anterior', 'turno_nuevo', 'actor')
    readonly_fields = ('created_at', 'updated_at')

    # M09a2b1: los eslabones de cadenas con pagos o cuentas de caja no se tocan a mano
    # (alta, edición o borrado, incluidas las acciones masivas y la cascada).
    @staticmethod
    def _protegida(turnos) -> bool:
        from movil import caja_agenda

        return any(caja_agenda.tiene_compromiso(t) for t in turnos if t)

    def has_change_permission(self, request, obj=None):
        if obj is not None and self._protegida((obj.turno_anterior_id, obj.turno_nuevo_id)):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and self._protegida((obj.turno_anterior_id, obj.turno_nuevo_id)):
            return False
        return super().has_delete_permission(request, obj)

    def delete_model(self, request, obj):
        from django.contrib import messages
        from django.db import transaction

        with transaction.atomic():
            turnos = _bloquear_turnos_ordenados((obj.turno_anterior_id, obj.turno_nuevo_id))
            if self._protegida(turnos):  # releído bajo cerrojo (puede haber un pago sobrevenido)
                self.message_user(request, _MSG_ESLABONES, messages.ERROR)
                return
            super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        # Acción masiva: TODO en una transacción; se bloquean los turnos de los eslabones
        # (ordenados) y se releen antes de borrar; un solo eslabón protegido frena el lote.
        from django.contrib import messages
        from django.db import transaction

        with transaction.atomic():
            pares = list(queryset.values_list('turno_anterior_id', 'turno_nuevo_id'))
            turnos = _bloquear_turnos_ordenados([t for par in pares for t in par])
            if self._protegida(turnos):
                self.message_user(request, _MSG_ESLABONES, messages.ERROR)
                return
            super().delete_queryset(request, queryset)

    form = HistorialReprogramacionForm


@admin.register(Recurso)
class RecursoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'ubicacion', 'tipo_recurso', 'activo')
    list_filter = ('ubicacion', 'tipo_recurso', 'activo')
    search_fields = ('nombre',)

    form = RecursoForm

    def has_delete_permission(self, request, obj=None):
        from movil import caja_agenda

        if obj is not None and caja_agenda.recurso_comprometido(obj.pk, incluir_historicos=True):
            return False
        return super().has_delete_permission(request, obj)

    def delete_model(self, request, obj):
        from django.contrib import messages
        from django.db import transaction

        from movil import caja_agenda
        from movil.retenciones import bloquear_fila

        with transaction.atomic():
            bloquear_fila(Recurso, obj.pk)
            if caja_agenda.recurso_comprometido(obj.pk, incluir_historicos=True):
                self.message_user(request, caja_agenda.MSG['recurso_en_uso'], messages.ERROR)
                return
            super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        from django.contrib import messages
        from django.db import transaction

        from movil import caja_agenda
        from movil.retenciones import bloquear_fila

        with transaction.atomic():
            pks = sorted(queryset.values_list('pk', flat=True))
            for pk in pks:
                bloquear_fila(Recurso, pk)
            if any(caja_agenda.recurso_comprometido(pk, incluir_historicos=True) for pk in pks):
                self.message_user(request, caja_agenda.MSG['recurso_en_uso'], messages.ERROR)
                return
            super().delete_queryset(request, queryset)


@admin.register(Atencion)
class AtencionAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'paciente',
        'medico_principal',
        'tipo_atencion',
        'estado_clinico',
        'fecha_admision',
        'fecha_cierre',
    )
    list_filter = ('estado_clinico', 'tipo_atencion', 'fecha_admision', 'fecha_cierre')
    search_fields = (
        'paciente__nombre',
        'paciente__apellido',
        'medico_principal__nombre',
        'medico_principal__apellido',
    )
    autocomplete_fields = ('paciente', 'medico_principal', 'turno')


@admin.register(ConsultaAmbulatoria)
class ConsultaAmbulatoriaAdmin(admin.ModelAdmin):
    list_display = ('atencion',)
    search_fields = (
        'atencion__paciente__nombre',
        'atencion__paciente__apellido',
        'atencion__medico_principal__nombre',
        'atencion__medico_principal__apellido',
    )
    autocomplete_fields = ('atencion',)


@admin.register(RegistroProcedimiento)
class RegistroProcedimientoAdmin(admin.ModelAdmin):
    list_display = ('atencion', 'descripcion_procedimiento')
    search_fields = (
        'atencion__paciente__nombre',
        'atencion__paciente__apellido',
        'descripcion_procedimiento',
    )
    autocomplete_fields = ('atencion',)


@admin.register(RegistroQuirurgico)
class RegistroQuirurgicoAdmin(admin.ModelAdmin):
    list_display = ('atencion', 'anestesista', 'recuento_instrumental_ok')
    list_filter = ('recuento_instrumental_ok',)
    search_fields = (
        'atencion__paciente__nombre',
        'atencion__paciente__apellido',
        'anestesista__nombre',
        'anestesista__apellido',
    )
    autocomplete_fields = ('atencion', 'anestesista')