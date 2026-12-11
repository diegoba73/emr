from django.db import connection, transaction
from rest_framework import serializers
from turnos.situacion_paciente import (
    SituacionPacienteConflictError,
    assert_puede_admitir_internacion,
    finalizar_atencion_por_derivacion,
)
from .models import Sector, Cama, Internacion, TipoDieta
from core.administracion import cambiar_vigencia, es_admin_sistema
from pacientes.models import Paciente
from medicos.models import Medico
from catalogos.models import DiagnosticoCIE10
from internacion.serializers_hc import MedicacionHabitualInternacionSerializer

# Clave de pg_advisory_xact_lock para la numeración INT-YYYYMMDD-NNN (Internacion.save).
_LOCK_NUMERACION_INTERNACION = 7340001


def _serializar_numeracion_internacion():
    """Serializa admisiones concurrentes hasta el commit para que no colisione numero_internacion."""
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [_LOCK_NUMERACION_INTERNACION])


class SectorSerializer(serializers.ModelSerializer):
    """Serializer para Sector con todos los campos"""
    def validate_activo(self, value):
        if not es_admin_sistema(getattr(self.context.get('request'), 'user', None)):
            raise serializers.ValidationError('Solo el administrador puede retirar o recuperar sectores.')
        return value

    def update(self, instance, validated_data):
        activo = validated_data.pop('activo', None)
        instance = super().update(instance, validated_data)
        if activo is not None:
            cambiar_vigencia(instance, activo, self.context['request'].user)
        return instance

    class Meta:
        model = Sector
        fields = '__all__'


class DiagnosticoCIESerializer(serializers.ModelSerializer):
    """Serializer anidado para DiagnosticoCIE10"""
    class Meta:
        model = DiagnosticoCIE10
        fields = ['id', 'codigo', 'descripcion', 'categoria', 'capitulo', 'enfermedad']


class TipoDietaSerializer(serializers.ModelSerializer):
    """Catálogo de tipos terapéuticos de dieta."""

    class Meta:
        model = TipoDieta
        fields = ['id', 'nombre', 'descripcion', 'activo']


class InternacionSerializer(serializers.ModelSerializer):
    """Serializer para Internación con validaciones críticas de admisión"""
    nombre_paciente = serializers.SerializerMethodField()
    paciente_nombre = serializers.SerializerMethodField(
        help_text="Nombre del paciente (solo lectura)"
    )
    nombre_medico = serializers.SerializerMethodField()
    cama_nombre = serializers.CharField(
        source='cama.nombre',
        read_only=True,
        help_text="Nombre de la cama (solo lectura)"
    )
    dias_internacion = serializers.ReadOnlyField()
    diagnostico_cie = DiagnosticoCIESerializer(read_only=True)
    diagnostico_cie_id = serializers.PrimaryKeyRelatedField(
        queryset=DiagnosticoCIE10.objects.all(),
        source='diagnostico_cie',
        write_only=True,
        required=False,
        allow_null=True
    )
    tipo_dieta = TipoDietaSerializer(read_only=True)
    tipo_dieta_id = serializers.PrimaryKeyRelatedField(
        queryset=TipoDieta.objects.all(),
        source='tipo_dieta',
        write_only=True,
        required=False,
        allow_null=True,
    )
    dieta_texto = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=''
    )
    dieta_display = serializers.CharField(read_only=True)
    tiene_alergias = serializers.BooleanField(required=False, allow_null=True)
    paciente_cabecera = serializers.SerializerMethodField()
    medicaciones_habituales = MedicacionHabitualInternacionSerializer(many=True, read_only=True)
    estado_civil = serializers.CharField(write_only=True, required=False, allow_blank=True)
    familiar_nombre = serializers.CharField(write_only=True, required=False, allow_blank=True)
    familiar_telefono = serializers.CharField(write_only=True, required=False, allow_blank=True)
    
    class Meta:
        model = Internacion
        fields = [
            'id',
            'numero_internacion',
            'paciente',
            'cama',
            'medico',
            'atencion_origen',
            'motivo_ingreso',
            'fecha_ingreso',
            'fecha_alta',
            'diagnostico_cie',
            'diagnostico_cie_id',
            'diagnostico_ingreso',
            'diagnostico_egreso',
            'tipo_dieta',
            'tipo_dieta_id',
            'dieta_texto',
            'dieta_display',
            'alergias',
            'tiene_alergias',
            'anamnesis_ingreso',
            'examen_fisico_ingreso',
            'medicacion_habitual',
            'plan_estudio_tratamiento',
            'paciente_cabecera',
            'medicaciones_habituales',
            'estado_civil',
            'familiar_nombre',
            'familiar_telefono',
            'activo',
            'nombre_paciente',
            'paciente_nombre',
            'cama_nombre',
            'nombre_medico',
            'dias_internacion',
        ]
        read_only_fields = [
            'fecha_ingreso',
            'dias_internacion',
            'paciente_nombre',
            'cama_nombre',
            'numero_internacion',
            'dieta_display',
        ]
    
    def validate(self, data):
        """
        Validaciones de admisión/edición (en este orden):
        1. Cama disponible y en uso (creación o cambio de cama).
        2. Exclusividad de situación del paciente (solo creación).
        3. Diagnóstico: diagnostico_cie o diagnostico_ingreso.
        4. Campos de HC de ingreso: solo médico/admin/superuser al editar.
        5. Resolución dieta catálogo vs texto libre.
        """
        data = super().validate(data)
        self._validar_cama(data)
        self._validar_situacion_paciente(data)
        self._validar_diagnostico(data)
        self._validar_permiso_hc_ingreso(data)
        self._resolver_dieta(data)
        return data

    def _validar_cama(self, data):
        cama = data.get('cama')
        if cama:
            # Si es una creación (no tiene pk) o si se está cambiando la cama
            if not self.instance or (self.instance and self.instance.cama != cama):
                if not cama.activo or not cama.sector.activo:
                    raise serializers.ValidationError({'cama': 'La cama está retirada de uso.'})
                if cama.estado != 'DISPONIBLE':
                    raise serializers.ValidationError({
                        'cama': f'La cama {cama.nombre} no está disponible. Estado actual: {cama.estado}'
                    })

    def _validar_situacion_paciente(self, data):
        paciente = data.get('paciente')
        if paciente and not self.instance:  # Solo validar en creación
            atencion_origen = data.get('atencion_origen')
            atencion_origen_id = (
                atencion_origen.pk if atencion_origen is not None else None
            )
            try:
                assert_puede_admitir_internacion(
                    paciente.pk,
                    atencion_origen_id=atencion_origen_id,
                )
            except SituacionPacienteConflictError as exc:
                raise serializers.ValidationError({'paciente': str(exc)}) from exc

    def _validar_diagnostico(self, data):
        diagnostico_cie = data.get('diagnostico_cie')
        diagnostico_ingreso = data.get('diagnostico_ingreso')
        if self.instance is not None:
            if 'diagnostico_cie' not in data:
                diagnostico_cie = self.instance.diagnostico_cie
            if 'diagnostico_ingreso' not in data:
                diagnostico_ingreso = self.instance.diagnostico_ingreso

        if not diagnostico_cie and not diagnostico_ingreso:
            raise serializers.ValidationError({
                'diagnostico_cie': 'Debe proporcionar un diagnóstico CIE-10 o un diagnóstico de ingreso (texto libre).',
                'diagnostico_ingreso': 'Debe proporcionar un diagnóstico CIE-10 o un diagnóstico de ingreso (texto libre).'
            })

    def _validar_permiso_hc_ingreso(self, data):
        if self.instance is None:
            return
        hc_keys = (
            'alergias',
            'tiene_alergias',
            'anamnesis_ingreso',
            'examen_fisico_ingreso',
            'medicacion_habitual',
            'plan_estudio_tratamiento',
            'motivo_ingreso',
            'estado_civil',
            'familiar_nombre',
            'familiar_telefono',
        )
        if any(key in data for key in hc_keys):
            from api.permissions import get_normalized_role
            request = self.context.get('request')
            user = getattr(request, 'user', None)
            rol = get_normalized_role(user) if user else ''
            allowed = bool(user and (user.is_superuser or rol in ('admin', 'medico')))
            if not allowed:
                raise serializers.ValidationError(
                    'Solo el médico puede cargar o editar anamnesis, examen físico, alergias y medicación habitual.'
                )

    def _resolver_dieta(self, data):
        """
        Resuelve dieta catálogo vs texto libre (solo si el request trae alguno de los dos;
        en PATCH un campo omitido no se toca):
        - tipo_dieta (FK) no nulo: limpia dieta_texto (el display usa el catálogo).
        - dieta_texto enviado con contenido: si coincide con un tipo activo vincula el FK
          y limpia el texto; si no, guarda el texto normalizado y deja tipo_dieta en null.
        - tipo_dieta null explícito sin dieta_texto: borra solo el FK; el texto previo se conserva.
        - tipo_dieta null + dieta_texto vacío: borra ambos.
        - dieta_texto vacío sin tipo_dieta: borra solo el texto.
        """
        tiene_fk = 'tipo_dieta' in data
        tiene_texto = 'dieta_texto' in data
        if not tiene_fk and not tiene_texto:
            return

        if tiene_fk and data.get('tipo_dieta') is not None:
            data['dieta_texto'] = ''
            return

        if not tiene_texto:
            return

        texto = (data.get('dieta_texto') or '').strip()
        if texto:
            match = TipoDieta.objects.filter(activo=True, nombre__iexact=texto).first()
            if match:
                data['tipo_dieta'] = match
                data['dieta_texto'] = ''
            else:
                data['tipo_dieta'] = None
                data['dieta_texto'] = texto
        else:
            data['dieta_texto'] = ''

    def get_nombre_paciente(self, obj):
        """Retorna 'Apellido, Nombre' del paciente"""
        if obj.paciente:
            return f"{obj.paciente.apellido}, {obj.paciente.nombre}"
        return None
    
    def get_paciente_nombre(self, obj):
        """Retorna nombre completo del paciente (alias para compatibilidad)"""
        if obj.paciente:
            return f"{obj.paciente.apellido}, {obj.paciente.nombre}"
        return None
    
    def get_nombre_medico(self, obj):
        """Retorna nombre completo del médico"""
        if obj.medico:
            if obj.medico.apellido and obj.medico.nombre:
                return f"{obj.medico.apellido}, {obj.medico.nombre}"
            elif obj.medico.user:
                return f"{obj.medico.user.last_name}, {obj.medico.user.first_name}"
        return None

    def get_paciente_cabecera(self, obj):
        from pacientes.obras_sociales import codigo_obra_social

        paciente = obj.paciente
        cama = obj.cama
        sector = cama.sector.nombre if cama and cama.sector_id else None
        # obra_social es FK a ObraSocial: devolver código (str), nunca la instancia
        # (rompe JSON → 500 al abrir Gestionar Paciente / revista / pedidos).
        obra = getattr(paciente, 'obra_social', None) if paciente else None
        return {
            'paciente_id': paciente.pk if paciente else None,
            'nombre': getattr(paciente, 'nombre', '') or '',
            'apellido': getattr(paciente, 'apellido', '') or '',
            'dni': getattr(paciente, 'dni', '') or '',
            'edad': getattr(paciente, 'edad', None),
            'estado_civil': getattr(paciente, 'estado_civil', '') or '',
            'obra_social': codigo_obra_social(obra) or None,
            'numero_afiliado': getattr(paciente, 'numero_afiliado', None),
            'direccion': getattr(paciente, 'direccion', None),
            'telefono': getattr(paciente, 'telefono', None),
            'familiar_nombre': getattr(paciente, 'familiar_nombre', '') or '',
            'familiar_telefono': getattr(paciente, 'familiar_telefono', '') or '',
            'numero_internacion': obj.numero_internacion,
            'cama': cama.nombre if cama else None,
            'sector': sector,
            'fecha_ingreso': obj.fecha_ingreso.isoformat() if obj.fecha_ingreso else None,
            'fecha_alta': obj.fecha_alta.isoformat() if obj.fecha_alta else None,
        }

    def _bloquear_cama_destino(self, validated_data):
        """
        Relee la cama con bloqueo de fila y repite la validación de disponibilidad:
        dos admisiones/traslados concurrentes no pueden ocupar la misma cama.
        Debe llamarse dentro de una transacción.
        """
        cama = Cama.objects.select_for_update().get(pk=validated_data['cama'].pk)
        validated_data['cama'] = cama
        self._validar_cama(validated_data)
        return cama

    @transaction.atomic
    def update(self, instance, validated_data):
        if 'cama' in validated_data and validated_data['cama'].pk != instance.cama_id:
            # Mismo orden de bloqueo que alta/traslado: internación y luego camas por pk.
            cama_actual_id = (
                Internacion.objects.select_for_update().filter(pk=instance.pk)
                .values_list('cama_id', flat=True).first()
            )
            list(
                Cama.objects.select_for_update()
                .filter(pk__in=[cama_actual_id, validated_data['cama'].pk])
                .order_by('pk').values_list('pk', flat=True)
            )
            self._bloquear_cama_destino(validated_data)
        estado_civil = validated_data.pop('estado_civil', None)
        familiar_nombre = validated_data.pop('familiar_nombre', None)
        familiar_telefono = validated_data.pop('familiar_telefono', None)
        internacion = super().update(instance, validated_data)
        paciente = internacion.paciente
        if paciente is None:
            return internacion
        changed = []
        if estado_civil is not None:
            paciente.estado_civil = estado_civil
            changed.append('estado_civil')
        if familiar_nombre is not None:
            paciente.familiar_nombre = familiar_nombre
            changed.append('familiar_nombre')
        if familiar_telefono is not None:
            paciente.familiar_telefono = familiar_telefono
            changed.append('familiar_telefono')
        if changed:
            paciente.save(update_fields=changed)
        return internacion


    @transaction.atomic
    def create(self, validated_data):
        """
        Crea la internación y cierra la atención de origen si hubo derivación.

        Atómico: bloquea paciente y cama y repite las validaciones de admisión
        bajo bloqueo, para que un doble envío o dos admisiones simultáneas no
        generen dos episodios activos ni dos ocupaciones de la misma cama.
        """
        paciente = validated_data.get('paciente')
        if paciente is not None:
            list(Paciente.objects.select_for_update().filter(pk=paciente.pk).values_list('pk', flat=True))
        if validated_data.get('cama') is not None:
            self._bloquear_cama_destino(validated_data)
        self._validar_situacion_paciente(validated_data)
        _serializar_numeracion_internacion()
        atencion_origen = validated_data.get('atencion_origen')
        internacion = super().create(validated_data)
        if atencion_origen is not None:
            finalizar_atencion_por_derivacion(atencion_origen)
        return internacion



class CamaSerializer(serializers.ModelSerializer):
    """Serializer para Cama con representación anidada del sector"""
    def validate_activo(self, value):
        if not es_admin_sistema(getattr(self.context.get('request'), 'user', None)):
            raise serializers.ValidationError('Solo el administrador puede retirar o recuperar camas.')
        return value

    def update(self, instance, validated_data):
        activo = validated_data.pop('activo', None)
        instance = super().update(instance, validated_data)
        if activo is not None:
            cambiar_vigencia(instance, activo, self.context['request'].user)
        return instance

    sector = SectorSerializer(read_only=True)
    sector_nombre = serializers.CharField(
        source='sector.nombre',
        read_only=True,
        help_text="Nombre del sector (solo lectura)"
    )
    sector_id = serializers.PrimaryKeyRelatedField(
        queryset=Sector.objects.all(),
        source='sector',
        write_only=True,
        help_text="ID del sector"
    )
    internacion_actual = serializers.SerializerMethodField()
    
    class Meta:
        model = Cama
        fields = '__all__'
        read_only_fields = ['internacion_actual', 'sector_nombre']
    
    def get_internacion_actual(self, obj):
        """Retorna la internación activa si la cama está ocupada"""
        if obj.estado == 'OCUPADA':
            try:
                internacion = Internacion.objects.filter(
                    cama=obj,
                    activo=True
                ).select_related('paciente', 'medico', 'diagnostico_cie', 'tipo_dieta').first()
                
                if internacion:
                    from datetime import datetime
                    from django.utils import timezone
                    
                    # Calcular días de internación
                    if internacion.fecha_alta:
                        dias = (internacion.fecha_alta - internacion.fecha_ingreso).days
                    else:
                        dias = (timezone.now() - internacion.fecha_ingreso).days
                    
                    diagnostico_display = None
                    if internacion.diagnostico_cie:
                        diagnostico_display = f"{internacion.diagnostico_cie.codigo} - {internacion.diagnostico_cie.descripcion}"
                    elif internacion.diagnostico_ingreso:
                        diagnostico_display = internacion.diagnostico_ingreso[:100] + '...' if len(internacion.diagnostico_ingreso) > 100 else internacion.diagnostico_ingreso
                    
                    return {
                        'id_internacion': internacion.id,
                        'nombre_paciente': f"{internacion.paciente.apellido}, {internacion.paciente.nombre}",
                        'nombre_medico': self._get_nombre_medico(internacion.medico) if internacion.medico else None,
                        'diagnostico': diagnostico_display,
                        'fecha_ingreso': internacion.fecha_ingreso,
                        'dias_internacion': dias,
                        'tipo_dieta': internacion.dieta_display or None,
                    }
            except Exception:
                pass
        
        return None
    
    def _get_nombre_medico(self, medico):
        """Helper para obtener nombre del médico"""
        if medico.apellido and medico.nombre:
            return f"{medico.apellido}, {medico.nombre}"
        elif medico.user:
            return f"{medico.user.last_name}, {medico.user.first_name}"
        return None
