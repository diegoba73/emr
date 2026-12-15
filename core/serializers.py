from rest_framework import serializers

from .models import Novedad


class NovedadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Novedad
        fields = (
            'id',
            'titulo',
            'cuerpo',
            'fecha',
            'activo',
            'audiencia',
            'orden',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'created_at', 'updated_at')
