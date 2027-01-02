"""
Regla única para elegir un CIE-10 en un registro clínico.

Una ficha inactiva no se puede elegir de nuevo, pero el registro que ya la tenía
puede conservarla. Las copias literales (snapshot de orden, alta de internación a
lista de problemas) no son una elección y no pasan por acá.
"""
from django import forms
from rest_framework import serializers

from .models import DiagnosticoCIE10

MENSAJE_CIE10_INACTIVO = (
    'El código CIE-10 elegido ya no está vigente. Buscalo de nuevo y elegí la ficha activa.'
)


def cie10_seleccionable(cie, actual_id=None) -> bool:
    """``actual_id``: ficha que el registro ya tiene guardada, si la hay."""
    return cie.activo or cie.pk == actual_id


class SeleccionCIE10Field(serializers.PrimaryKeyRelatedField):
    """FK a CIE-10 para serializers de registros clínicos."""

    queryset = DiagnosticoCIE10.objects.all()
    default_error_messages = {'inactivo': MENSAJE_CIE10_INACTIVO}

    def to_internal_value(self, data):
        cie = super().to_internal_value(data)
        registro = getattr(self.parent, 'instance', None)
        if not cie10_seleccionable(cie, getattr(registro, f'{self.source}_id', None)):
            self.fail('inactivo')
        return cie


class SeleccionCIE10AdminForm(forms.ModelForm):
    """Misma regla para cualquier ModelForm con una FK a CIE-10."""

    def clean(self):
        cleaned_data = super().clean()
        for campo, valor in list(self.cleaned_data.items()):
            if (
                isinstance(valor, DiagnosticoCIE10)
                and campo in self.changed_data
                and not cie10_seleccionable(valor)
            ):
                self.add_error(campo, MENSAJE_CIE10_INACTIVO)
        return cleaned_data
