import os

from rest_framework import serializers
from rest_framework.validators import UniqueValidator
from usuarios.roles import ROLES_SECRETARIA_EMR
from django.contrib.auth import get_user_model
from pacientes.models import Paciente
from pacientes.serializers import PacienteLightSerializer
from medicos.models import Medico, Especialidad
from medicos.models import DisponibilidadMedico, ExcepcionMedico, Feriado, LicenciaMedico

User = get_user_model()
# from laboratorio.models import TipoExamen, PanelExamen, SolicitudExamen, ResultadoExamen
from historias_clinicas.models import HistoriaClinica, Consulta, Diagnostico, Prescripcion, Internacion
from catalogos.cie10_seleccion import SeleccionCIE10Field
from catalogos.models import DiagnosticoCIE10, Medicamento
from turnos.models import (
    Turno, Recurso, Atencion, ConsultaAmbulatoria, EvolucionInternacion,
    RegistroProcedimiento, RegistroQuirurgico,
)
from catalogos.models import (
    CirugiaAbordaje,
    CirugiaEspecialidad,
    CirugiaProcedimiento,
    EstudioDiagnostico,
    ProcedimientoCatalogo,
)
from emr.models import SignosVitales, Documento


class DiagnosticoCIE10Serializer(serializers.ModelSerializer):
    """Serializer para diagnósticos CIE-10"""
    version = serializers.CharField(read_only=True)

    class Meta:
        model = DiagnosticoCIE10
        fields = [
            'id', 'codigo', 'version', 'descripcion', 'categoria', 'capitulo', 'enfermedad',
            'tipo_enfermedad', 'activo',
        ]
        # Alta y edición manual solo existen antes del versionado: código único, como siempre.
        extra_kwargs = {
            'codigo': {'validators': [UniqueValidator(queryset=DiagnosticoCIE10.objects.all())]},
        }
        validators = []


class PacienteSerializer(serializers.ModelSerializer):
    """
    Serializer para Paciente que lee datos directamente de la tabla pacientes_paciente
    sin depender de la tabla usuarios.
    """
    class Meta:
        model = Paciente
        fields = '__all__'


class EspecialidadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Especialidad
        fields = '__all__'


class MedicoLightSerializer(serializers.ModelSerializer):
    """
    Serializer ligero para búsquedas, dropdowns y ABM `/medicos`.
    Incluye especialidad_id/email/teléfono para poder editar desde el listado.
    """
    especialidad_nombre = serializers.CharField(
        source='especialidad.nombre', read_only=True, allow_null=True, default=None
    )
    especialidad_id = serializers.IntegerField(read_only=True, allow_null=True)
    nombre_completo = serializers.ReadOnlyField()
    email = serializers.SerializerMethodField()
    telefono = serializers.SerializerMethodField()
    tiene_firma = serializers.SerializerMethodField()

    class Meta:
        model = Medico
        fields = [
            'id',
            'nombre',
            'apellido',
            'nombre_completo',
            'matricula',
            'especialidad_id',
            'especialidad_nombre',
            'ambito_atencion',
            'duracion_slot_min',
            'email',
            'telefono',
            'sedes',
            'tiene_firma',
        ]
        read_only_fields = fields

    def get_email(self, obj):
        return obj.email_display()

    def get_telefono(self, obj):
        return obj.telefono_display()

    def get_tiene_firma(self, obj):
        return bool(obj.firma)


class MedicoSerializer(serializers.ModelSerializer):
    especialidad = EspecialidadSerializer(read_only=True)
    especialidad_id = serializers.PrimaryKeyRelatedField(
        queryset=Especialidad.objects.all(),
        source='especialidad',
        write_only=True,
        required=False,
        allow_null=True,
    )
    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=False,
        allow_null=True,
    )
    nombre_completo = serializers.ReadOnlyField()
    email = serializers.EmailField(required=False, allow_blank=True, allow_null=True)
    telefono = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    # Upload write-only; lectura vía download autenticado (C6.2).
    firma = serializers.ImageField(write_only=True, required=False, allow_null=True)
    tiene_firma = serializers.SerializerMethodField()
    firma_nombre = serializers.SerializerMethodField()
    firma_size = serializers.SerializerMethodField()
    firma_download_url = serializers.SerializerMethodField()

    class Meta:
        model = Medico
        fields = [
            'id',
            'nombre',
            'apellido',
            'nombre_completo',
            'matricula',
            'especialidad',
            'especialidad_id',
            'user',
            'ambito_atencion',
            'duracion_slot_min',
            'areas_interes_ia',
            'email',
            'telefono',
            'sedes',
            'firma',
            'tiene_firma',
            'firma_nombre',
            'firma_size',
            'firma_download_url',
            'fecha_registro',
            'ultima_actualizacion',
        ]
        read_only_fields = (
            'id',
            'especialidad',
            'nombre_completo',
            'tiene_firma',
            'firma_nombre',
            'firma_size',
            'firma_download_url',
            'fecha_registro',
            'ultima_actualizacion',
        )

    def get_tiene_firma(self, obj):
        return bool(obj.firma)

    def get_firma_nombre(self, obj):
        if not obj.firma:
            return None
        return os.path.basename(obj.firma.name)

    def get_firma_size(self, obj):
        try:
            return obj.firma.size if obj.firma else None
        except (OSError, ValueError):
            return None

    def get_firma_download_url(self, obj):
        request = self.context.get('request')
        if not request or not obj.pk or not obj.firma:
            return None
        return request.build_absolute_uri(f'/api/medicos/{obj.pk}/firma/download/')

    def validate_firma(self, value):
        """Misma idea que ArchivoMedico.validate_archivo: validar antes de persistir."""
        if not value:
            return value
        from django.core.exceptions import ValidationError as DjangoValidationError
        from medicos.validators import validar_extension_firma, validar_tamanio_firma

        try:
            validar_tamanio_firma(value)
            validar_extension_firma(value)
        except DjangoValidationError as exc:
            messages = getattr(exc, 'messages', None)
            if messages:
                raise serializers.ValidationError(messages) from exc
            raise serializers.ValidationError(str(exc)) from exc
        return value

    @staticmethod
    def _clean_name(value):
        if value is None:
            return None
        value = value.strip()
        return value or None

    @staticmethod
    def _clean_contact(value):
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    @staticmethod
    def _reemplazar_firma(instance, nueva_firma):
        """Borra el archivo anterior en MEDIA_ROOT (mismo patrón FileField clínico)."""
        if not instance.firma:
            return
        if nueva_firma is not None and instance.firma.name and getattr(nueva_firma, 'name', None) == instance.firma.name:
            return
        instance.firma.delete(save=False)

    def validate_duracion_slot_min(self, value):
        if value not in Medico.DURACIONES_SLOT_PERMITIDAS:
            permitidas = ', '.join(str(m) for m in Medico.DURACIONES_SLOT_PERMITIDAS)
            raise serializers.ValidationError(
                f'La duración del turno debe ser una de: {permitidas} minutos.'
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        nombre = attrs.get('nombre') or (self.instance.nombre if self.instance else '')
        apellido = attrs.get('apellido') or (self.instance.apellido if self.instance else '')
        user = attrs.get('user') or (self.instance.user if self.instance else None)

        if not (apellido or (user and user.last_name)):
            raise serializers.ValidationError(
                "Debe indicar un apellido o asociar un usuario con apellido cargado."
            )
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Lectura: ficha propia, con fallback a User vinculado.
        data['email'] = instance.email_display()
        data['telefono'] = instance.telefono_display()
        return data

    def _sync_user_contact(self, instance, email, telefono, *, email_set: bool, telefono_set: bool):
        user = instance.user
        if not user:
            return
        dirty = []
        if email_set and email is not None and user.email != email:
            user.email = email or ''
            dirty.append('email')
        if telefono_set and hasattr(user, 'telefono') and telefono is not None and user.telefono != telefono:
            user.telefono = telefono or ''
            dirty.append('telefono')
        if dirty:
            user.save(update_fields=dirty)

    def create(self, validated_data):
        validated_data['nombre'] = self._clean_name(validated_data.get('nombre'))
        validated_data['apellido'] = self._clean_name(validated_data.get('apellido'))
        if 'email' in validated_data:
            validated_data['email'] = self._clean_contact(validated_data.get('email'))
        if 'telefono' in validated_data:
            validated_data['telefono'] = self._clean_contact(validated_data.get('telefono'))
        email_set = 'email' in validated_data
        telefono_set = 'telefono' in validated_data
        email = validated_data.get('email')
        telefono = validated_data.get('telefono')
        # ImageField + default storage → MEDIA_ROOT/medicos/firmas/%Y/%m/ (como otros uploads).
        instance = super().create(validated_data)
        self._sync_user_contact(
            instance, email, telefono, email_set=email_set, telefono_set=telefono_set
        )
        return instance

    def update(self, instance, validated_data):
        if 'nombre' in validated_data:
            validated_data['nombre'] = self._clean_name(validated_data.get('nombre'))
        if 'apellido' in validated_data:
            validated_data['apellido'] = self._clean_name(validated_data.get('apellido'))
        email_set = 'email' in validated_data
        telefono_set = 'telefono' in validated_data
        if email_set:
            validated_data['email'] = self._clean_contact(validated_data.get('email'))
        if telefono_set:
            validated_data['telefono'] = self._clean_contact(validated_data.get('telefono'))
        email = validated_data.get('email')
        telefono = validated_data.get('telefono')
        if 'firma' in validated_data:
            self._reemplazar_firma(instance, validated_data.get('firma'))
        instance = super().update(instance, validated_data)
        self._sync_user_contact(
            instance, email, telefono, email_set=email_set, telefono_set=telefono_set
        )
        return instance


class DisponibilidadMedicoSerializer(serializers.ModelSerializer):
    medico_detalle = MedicoSerializer(source='medico', read_only=True)

    def validate(self, attrs):
        request = self.context['request']
        medico = attrs.get('medico', getattr(self.instance, 'medico', None))
        rol = str(getattr(request.user, 'rol', '')).strip().lower()
        if not request.user.is_superuser and rol != 'admin' and rol not in ROLES_SECRETARIA_EMR:
            raise serializers.ValidationError('Solo secretaría o administración puede configurar la agenda.')
        inicio = attrs.get('hora_inicio', getattr(self.instance, 'hora_inicio', None))
        fin = attrs.get('hora_fin', getattr(self.instance, 'hora_fin', None))
        if not inicio or not fin or fin <= inicio:
            raise serializers.ValidationError('La hora de fin debe ser posterior al inicio.')
        from medicos.agenda import duracion_minutos
        slot = duracion_minutos(medico)
        if inicio.second or fin.second or inicio.minute % slot or fin.minute % slot:
            raise serializers.ValidationError(
                f'Use horarios alineados a bloques de {slot} minutos.'
            )
        # Duración denormalizada desde el médico (fuente de verdad).
        attrs['duracion_slot_min'] = slot
        tipo = attrs.get('tipo', getattr(self.instance, 'tipo', 'CONSULTA'))
        recurso = attrs.get('recurso', getattr(self.instance, 'recurso', None))
        from medicos.agenda import tipo_para_recurso
        if not recurso:
            raise serializers.ValidationError(
                'Seleccione la sala para la agenda de estudios.'
                if tipo == 'ESTUDIO'
                else 'Seleccione el consultorio para la agenda de consultas.'
            )
        if not recurso.activo or tipo_para_recurso(recurso) != tipo:
            raise serializers.ValidationError('El recurso no corresponde al tipo de atención.')
        dia = attrs.get('dia_semana', getattr(self.instance, 'dia_semana', None))
        activo = attrs.get('activo', getattr(self.instance, 'activo', True))
        qs = DisponibilidadMedico.objects.filter(medico=medico, dia_semana=dia, activo=True,
                                                hora_inicio__lt=fin, hora_fin__gt=inicio)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if activo and qs.exists():
            raise serializers.ValidationError('La franja se superpone con otro horario del médico.')
        return attrs

    class Meta:
        model = DisponibilidadMedico
        fields = '__all__'


class ExcepcionMedicoSerializer(serializers.ModelSerializer):
    medico_detalle = MedicoSerializer(source='medico', read_only=True)

    def validate(self, attrs):
        user = self.context['request'].user
        medico = attrs.get('medico', getattr(self.instance, 'medico', None))
        if not user.is_superuser and str(user.rol).strip().lower() != 'admin' and str(user.rol).strip().lower() not in ROLES_SECRETARIA_EMR:
            raise serializers.ValidationError('Solo secretaría o administración puede configurar la agenda.')
        inicio = attrs.get('hora_inicio', getattr(self.instance, 'hora_inicio', None))
        fin = attrs.get('hora_fin', getattr(self.instance, 'hora_fin', None))
        tipo = attrs.get('tipo', getattr(self.instance, 'tipo', 'BLOQUEO'))
        if (bool(inicio) != bool(fin)) or (inicio and fin and fin <= inicio) or (tipo == 'AJUSTE' and not inicio):
            raise serializers.ValidationError('Indique un rango horario válido.')
        return attrs

    class Meta:
        model = ExcepcionMedico
        fields = '__all__'


class FeriadoSerializer(serializers.ModelSerializer):
    pendientes_count = serializers.SerializerMethodField()

    def get_pendientes_count(self, obj):
        if not obj.activo:
            return 0
        from medicos.agenda import turnos_pendientes_feriado
        return turnos_pendientes_feriado(obj.fecha).count()

    def validate_nombre(self, value):
        nombre = (value or '').strip()
        if not nombre:
            raise serializers.ValidationError('Indique el nombre del feriado.')
        return nombre

    class Meta:
        model = Feriado
        fields = (
            'id', 'fecha', 'nombre', 'activo',
            'creado_en', 'actualizado_en', 'pendientes_count',
        )
        read_only_fields = ('creado_en', 'actualizado_en', 'pendientes_count')


class LicenciaMedicoSerializer(serializers.ModelSerializer):
    pendientes_count = serializers.SerializerMethodField()
    medico_nombre = serializers.SerializerMethodField()
    motivo_display = serializers.CharField(source='get_motivo_display', read_only=True)

    def get_pendientes_count(self, obj):
        if not obj.activo:
            return 0
        from medicos.agenda import turnos_pendientes_licencia
        return turnos_pendientes_licencia(obj).count()

    def get_medico_nombre(self, obj):
        med = obj.medico
        if not med:
            return None
        return f'{med.apellido}, {med.nombre}'.strip(', ')

    def validate(self, attrs):
        inicio = attrs.get('fecha_inicio', getattr(self.instance, 'fecha_inicio', None))
        fin = attrs.get('fecha_fin', getattr(self.instance, 'fecha_fin', None))
        if inicio and fin and fin < inicio:
            raise serializers.ValidationError({
                'fecha_fin': 'La fecha fin no puede ser anterior a la fecha inicio.',
            })
        return attrs

    class Meta:
        model = LicenciaMedico
        fields = (
            'id',
            'medico',
            'medico_nombre',
            'fecha_inicio',
            'fecha_fin',
            'motivo',
            'motivo_display',
            'detalle',
            'activo',
            'creado_en',
            'actualizado_en',
            'pendientes_count',
        )
        read_only_fields = (
            'creado_en',
            'actualizado_en',
            'pendientes_count',
            'medico_nombre',
            'motivo_display',
        )


# class TipoExamenSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = TipoExamen
#         fields = '__all__'


# class PanelExamenSerializer(serializers.ModelSerializer):
#     examenes = TipoExamenSerializer(many=True, read_only=True)
#     
#     class Meta:
#         model = PanelExamen
#         fields = '__all__'


class HistoriaClinicaSerializer(serializers.ModelSerializer):
    paciente = PacienteSerializer(read_only=True)
    
    class Meta:
        model = HistoriaClinica
        fields = '__all__'


class ConsultaSerializer(serializers.ModelSerializer):
    """
    Serializer optimizado para consultas con relaciones eficientes.
    Incluye paciente resumido y médico completo para evitar N+1 queries.
    """
    # Paciente resumido (solo campos esenciales para display)
    paciente_nombre = serializers.CharField(source='historia_clinica.paciente.nombre', read_only=True)
    paciente_apellido = serializers.CharField(source='historia_clinica.paciente.apellido', read_only=True)
    paciente_dni = serializers.CharField(source='historia_clinica.paciente.dni', read_only=True)
    paciente_id = serializers.IntegerField(source='historia_clinica.paciente.id', read_only=True)
    
    # Historia clínica completa (para compatibilidad)
    historia_clinica = HistoriaClinicaSerializer(read_only=True)
    
    # Médico completo
    medico = MedicoSerializer(read_only=True)
    
    class Meta:
        model = Consulta
        fields = '__all__'





class DiagnosticoSerializer(serializers.ModelSerializer):
    diagnostico_cie = SeleccionCIE10Field(required=False, allow_null=True)
    
    class Meta:
        model = Diagnostico
        fields = '__all__'


class MedicamentoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medicamento
        fields = '__all__'


class PrescripcionSerializer(serializers.ModelSerializer):
    medicamento = MedicamentoSerializer(read_only=True)
    
    class Meta:
        model = Prescripcion
        fields = '__all__'


# class SolicitudExamenSerializer(serializers.ModelSerializer):
#     paciente = PacienteSerializer(read_only=True)
#     medico = MedicoSerializer(read_only=True)
#     consulta = ConsultaSerializer(read_only=True)
#     examenes_individuales = TipoExamenSerializer(many=True, read_only=True)
#     paneles = PanelExamenSerializer(many=True, read_only=True)
#     
#     class Meta:
#         model = SolicitudExamen
#         fields = '__all__'


# class ResultadoExamenSerializer(serializers.ModelSerializer):
#     solicitud = SolicitudExamenSerializer(read_only=True)
#     tipo_examen = TipoExamenSerializer(read_only=True)
#     validado_por = MedicoSerializer(read_only=True)
#     
#     class Meta:
#         model = ResultadoExamen
#         fields = '__all__'


# Serializers para Turnos
class RecursoSerializer(serializers.ModelSerializer):
    """Serializer para recursos físicos agendables"""
    tipo_recurso_display = serializers.CharField(source='get_tipo_recurso_display', read_only=True)
    ubicacion_display = serializers.CharField(source='get_ubicacion_display', read_only=True)
    
    class Meta:
        model = Recurso
        fields = ['id', 'nombre', 'ubicacion', 'ubicacion_display', 'tipo_recurso', 'tipo_recurso_display', 'activo']


class TurnoAtencionNestedSerializer(serializers.ModelSerializer):
    """Turno embebido en ``AtencionSerializer`` sin PHI ni trazabilidad en ``paciente``.

    No incluye ``atencion`` anidada (evita redundancia/ciclos). Para turnos completos
    usar ``/api/turnos/`` (``turnos.serializers.TurnoSerializer``).
    """
    paciente = PacienteLightSerializer(read_only=True, allow_null=True)
    paciente_id = serializers.IntegerField(read_only=True, allow_null=True)
    medico = MedicoLightSerializer(read_only=True, allow_null=True)
    medico_id = serializers.IntegerField(read_only=True, allow_null=True)
    recurso = RecursoSerializer(read_only=True, allow_null=True)
    recurso_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Turno
        fields = [
            'id',
            'paciente',
            'paciente_id',
            'medico',
            'medico_id',
            'recurso',
            'recurso_id',
            'fecha_hora_inicio',
            'fecha_hora_fin',
            'estado',
            'motivo_reserva',
            'origen',
        ]


class TurnoSerializer(serializers.ModelSerializer):
    paciente = PacienteSerializer(read_only=True, allow_null=True)
    paciente_id = serializers.IntegerField(read_only=True, allow_null=True)
    medico = MedicoSerializer(read_only=True, allow_null=True)
    medico_id = serializers.IntegerField(read_only=True, allow_null=True)
    recurso = RecursoSerializer(read_only=True, allow_null=True)
    recurso_id = serializers.IntegerField(read_only=True, allow_null=True)
    atencion = serializers.SerializerMethodField()
    
    class Meta:
        model = Turno
        fields = ['id', 'paciente', 'paciente_id', 'medico', 'medico_id', 'recurso', 'recurso_id',
                  'fecha_hora_inicio', 'fecha_hora_fin', 'estado', 'motivo_reserva', 'origen', 'atencion']
    
    def to_representation(self, instance):
        """Sobrescribir para asegurar que los objetos relacionados se serialicen correctamente"""
        data = super().to_representation(instance)
        
        # Si los objetos relacionados no están cargados pero tenemos IDs, intentar cargarlos
        # Esto es solo para asegurar que los datos se serialicen correctamente
        if instance:
            # Si paciente_id existe pero paciente no está serializado, intentar cargarlo
            if instance.paciente_id and not data.get('paciente'):
                try:
                    from pacientes.models import Paciente
                    paciente = Paciente.objects.get(pk=instance.paciente_id)
                    data['paciente'] = PacienteSerializer(paciente).data
                except Exception:
                    pass
            
            # Si medico_id existe pero medico no está serializado, intentar cargarlo
            if instance.medico_id and not data.get('medico'):
                try:
                    from medicos.models import Medico
                    medico = Medico.objects.get(pk=instance.medico_id)
                    data['medico'] = MedicoSerializer(medico).data
                except Exception:
                    pass
            
            # Si recurso_id existe pero recurso no está serializado, intentar cargarlo
            if instance.recurso_id and not data.get('recurso'):
                try:
                    from turnos.models import Recurso
                    recurso = Recurso.objects.get(pk=instance.recurso_id)
                    data['recurso'] = RecursoSerializer(recurso).data
                except Exception:
                    pass
        
        return data
    
    
    def get_atencion(self, obj):
        """Retorna información básica de la atención si existe, incluyendo registros"""
        if not obj:
            return None
        try:
            # Usar hasattr para verificar si existe la relación sin causar una consulta adicional
            if hasattr(obj, 'atencion') and obj.atencion:
                atencion = obj.atencion
                result = {
                    'id': atencion.id,
                    'fecha_admision': atencion.fecha_admision,
                    'tipo_atencion': atencion.tipo_atencion,
                    'tipo_intervencion': atencion.tipo_intervencion,
                    'estado_clinico': atencion.estado_clinico,
                }
                
                # Incluir información sobre los registros si existen
                # Esto ayuda al frontend a determinar si debe mostrar "Crear" o "Editar"
                try:
                    if hasattr(atencion, 'consulta_ambulatoria') and atencion.consulta_ambulatoria:
                        result['consulta_ambulatoria'] = {'id': atencion.consulta_ambulatoria.id}
                except (AttributeError, TypeError):
                    pass
                
                try:
                    if hasattr(atencion, 'registro_procedimiento') and atencion.registro_procedimiento:
                        result['registro_procedimiento'] = {'id': atencion.registro_procedimiento.id}
                except (AttributeError, TypeError):
                    pass
                
                try:
                    if hasattr(atencion, 'registro_quirurgico') and atencion.registro_quirurgico:
                        result['registro_quirurgico'] = {'id': atencion.registro_quirurgico.id}
                except (AttributeError, TypeError):
                    pass
                
                return result
        except (Atencion.DoesNotExist, AttributeError, TypeError):
            pass
        return None


class ConsultaCreateSerializer(serializers.ModelSerializer):
    # Campos para escritura (IDs)
    historia_clinica_id = serializers.IntegerField(write_only=True)
    medico_id = serializers.IntegerField(write_only=True)
    turno_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    
    # Campos para lectura (objetos completos)
    historia_clinica = HistoriaClinicaSerializer(read_only=True)
    medico = MedicoSerializer(read_only=True)
    turno = TurnoSerializer(read_only=True)
    
    class Meta:
        model = Consulta
        fields = '__all__'
        extra_kwargs = {
            # Estos campos se proveen vía *_id en create(), por eso no se exigen como input directo
            'historia_clinica': {'required': False, 'read_only': True},
            'medico': {'required': False, 'read_only': True},
            'turno': {'required': False, 'allow_null': True, 'read_only': True},
            'fecha_hora_consulta': {'required': True},
            'motivo_consulta_detalle': {'required': True},
            'anamnesis': {'required': False, 'allow_blank': True},
            'examen_fisico': {'required': False, 'allow_blank': True},
            'diagnostico_presuntivo': {'required': False, 'allow_blank': True},
            'plan_manejo': {'required': False, 'allow_blank': True},
            'notas_medicas': {'required': False, 'allow_blank': True},
        }

    def create(self, validated_data):
        # Mapear IDs write_only a campos reales del modelo
        historia_clinica_id = validated_data.pop('historia_clinica_id')
        medico_id = validated_data.pop('medico_id')
        turno_id = validated_data.pop('turno_id', None)
        validated_data['historia_clinica_id'] = historia_clinica_id
        validated_data['medico_id'] = medico_id
        if turno_id is not None:
            validated_data['turno_id'] = turno_id
        return super().create(validated_data)


class TurnoCreateUpdateSerializer(serializers.ModelSerializer):
    # Campos para escritura (IDs)
    paciente_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    medico_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    recurso_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    
    # Campos para lectura (objetos completos)
    paciente = PacienteSerializer(read_only=True)
    medico = MedicoSerializer(read_only=True)
    recurso = RecursoSerializer(read_only=True)
    
    class Meta:
        model = Turno
        fields = ['id', 'paciente', 'paciente_id', 'medico', 'medico_id', 'recurso', 'recurso_id',
                  'fecha_hora_inicio', 'fecha_hora_fin', 'estado', 'motivo_reserva', 'origen']
        extra_kwargs = {
            'fecha_hora_inicio': {'required': True},
            'fecha_hora_fin': {'required': False, 'allow_null': True},
            'motivo_reserva': {'required': False, 'allow_null': True},
            'origen': {'required': False},
            'estado': {'required': False},
        }
    
    def create(self, validated_data):
        # Extraer los IDs de los campos write_only
        paciente_id = validated_data.pop('paciente_id', None)
        medico_id = validated_data.pop('medico_id', None)
        recurso_id = validated_data.pop('recurso_id', None)
        
        # Crear la instancia primero
        instance = super().create(validated_data)
        
        # Asignar los IDs directamente a la instancia después de crearla
        if paciente_id is not None:
            instance.paciente_id = paciente_id
        if medico_id is not None:
            instance.medico_id = medico_id
        if recurso_id is not None:
            instance.recurso_id = recurso_id
        
        # Guardar la instancia con los IDs actualizados
        if paciente_id is not None or medico_id is not None or recurso_id is not None:
            instance.save()
        
        return instance
    
    def update(self, instance, validated_data):
        # Extraer los IDs de los campos write_only
        paciente_id = validated_data.pop('paciente_id', None)
        medico_id = validated_data.pop('medico_id', None)
        recurso_id = validated_data.pop('recurso_id', None)
        
        # Asignar los IDs a los campos del modelo
        if paciente_id is not None:
            validated_data['paciente_id'] = paciente_id
        if medico_id is not None:
            validated_data['medico_id'] = medico_id
        if recurso_id is not None:
            validated_data['recurso_id'] = recurso_id
        
        return super().update(instance, validated_data)


# Serializers para Atencion y modelos relacionados
class EstudioDiagnosticoSerializer(serializers.ModelSerializer):
    """Serializer para catálogo de estudios diagnósticos"""
    class Meta:
        model = EstudioDiagnostico
        fields = ['id', 'nombre', 'descripcion', 'activo']


class ProcedimientoCatalogoSerializer(serializers.ModelSerializer):
    """Serializer para catálogo de procedimientos"""
    class Meta:
        model = ProcedimientoCatalogo
        fields = [
            'id',
            'nombre',
            'descripcion',
            'activo',
            'clasificacion_quirurgica',
        ]


class CirugiaEspecialidadSerializer(serializers.ModelSerializer):
    class Meta:
        model = CirugiaEspecialidad
        fields = ['id', 'nombre', 'activo', 'orden']


class CirugiaProcedimientoSerializer(serializers.ModelSerializer):
    especialidad_nombre = serializers.CharField(source='especialidad.nombre', read_only=True)

    class Meta:
        model = CirugiaProcedimiento
        fields = ['id', 'especialidad', 'especialidad_nombre', 'nombre', 'activo']


class CirugiaAbordajeSerializer(serializers.ModelSerializer):
    procedimiento_nombre = serializers.CharField(source='procedimiento.nombre', read_only=True)

    class Meta:
        model = CirugiaAbordaje
        fields = ['id', 'procedimiento', 'procedimiento_nombre', 'nombre', 'activo']


class DocumentoSerializer(serializers.ModelSerializer):
    """Documentos clínicos: sin URL /media/; descarga vía endpoint autenticado."""
    atencion_id = serializers.PrimaryKeyRelatedField(
        source='atencion',
        queryset=Atencion.objects.none(),
        write_only=True,
    )
    usuario_cargador_id = serializers.IntegerField(source='usuario_cargador.id', read_only=True)
    usuario_cargador_nombre = serializers.SerializerMethodField()
    archivo = serializers.FileField(write_only=True)
    archivo_nombre = serializers.SerializerMethodField()
    archivo_size = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = Documento
        fields = [
            'id',
            'atencion_id',
            'tipo_documento',
            'archivo',
            'archivo_nombre',
            'archivo_size',
            'download_url',
            'descripcion',
            'fecha_subida',
            'usuario_cargador_id',
            'usuario_cargador_nombre',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'fecha_subida',
            'usuario_cargador_id',
            'usuario_cargador_nombre',
            'created_at',
            'updated_at',
            'archivo_nombre',
            'archivo_size',
            'download_url',
        ]

    def get_archivo_nombre(self, obj):
        if not obj.archivo:
            return None
        return os.path.basename(obj.archivo.name)

    def get_archivo_size(self, obj):
        try:
            return obj.archivo.size if obj.archivo else None
        except (OSError, ValueError):
            return None

    def get_download_url(self, obj):
        request = self.context.get('request')
        if not request or not obj.pk:
            return None
        return request.build_absolute_uri(f'/api/documentos/{obj.pk}/download/')

    def get_usuario_cargador_nombre(self, obj):
        if obj.usuario_cargador:
            full_name = obj.usuario_cargador.get_full_name()
            return full_name or obj.usuario_cargador.username
        return None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get('request')
        if not request or 'atencion_id' not in self.fields:
            return
        user = request.user
        role = str(getattr(user, 'rol', '') or '').lower()
        qs = Atencion.objects.all()
        if user.is_superuser or role == 'admin':
            pass
        elif role == 'medico':
            try:
                qs = qs.filter(medico_principal=user.medico)
            except Exception:
                qs = Atencion.objects.none()
        else:
            qs = Atencion.objects.none()
        self.fields['atencion_id'].queryset = qs

    def validate(self, attrs):
        atencion = attrs.get('atencion')
        if atencion is None:
            if self.instance and 'atencion' not in attrs:
                return attrs
            if not self.instance:
                raise serializers.ValidationError(
                    {'atencion_id': 'Este campo es obligatorio.'}
                )
            return attrs

        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError(
                {'atencion_id': 'Se requiere autenticación.'}
            )
        user = request.user
        role = str(getattr(user, 'rol', '') or '').lower()
        if user.is_superuser or role == 'admin':
            return attrs
        if role == 'medico':
            try:
                from turnos.models import Atencion as AtencionModel

                propia = atencion.medico_principal_id == user.medico.id
                guardia = (
                    getattr(atencion, 'contexto_atencion', None)
                    == AtencionModel.ContextoAtencion.GUARDIA
                )
                if not propia and not guardia:
                    raise serializers.ValidationError(
                        {'atencion_id': 'No puede adjuntar documentos a atenciones ajenas.'}
                    )
            except serializers.ValidationError:
                raise
            except Exception as exc:
                from archivos_medicos.access import get_medico_perfil

                if get_medico_perfil(user) is None:
                    raise serializers.ValidationError(
                        {
                            'atencion_id': (
                                'Médico no vinculado. Tu usuario no tiene perfil de médico asociado.'
                            )
                        }
                    ) from exc
                raise serializers.ValidationError(
                    {'atencion_id': 'No puede adjuntar documentos a atenciones ajenas.'}
                ) from exc
            return attrs
        raise serializers.ValidationError(
            {'atencion_id': 'No tiene permiso para modificar esta atención.'}
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['atencion_id'] = instance.atencion_id
        data.pop('archivo', None)
        return data


class SignosVitalesSerializer(serializers.ModelSerializer):
    """
    Serializer para registros de signos vitales con validaciones clínicas y normalización.
    Usa EXCLUSIVAMENTE 'atencion_id' para escritura y lectura (sin atencion_id_write).
    """
    # Campo atencion_id: acepta ID en escritura, devuelve ID en lectura
    atencion_id = serializers.PrimaryKeyRelatedField(
        queryset=Atencion.objects.all(),
        source='atencion',
        write_only=True,
        required=True,
        error_messages={
            'required': 'El campo atencion_id es obligatorio.',
            'does_not_exist': 'La atención especificada no existe.',
            'incorrect_type': 'El campo atencion_id debe ser un número entero válido.'
        }
    )
    registrado_por_id = serializers.IntegerField(source='registrado_por.id', read_only=True)
    registrado_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = SignosVitales
        fields = [
            'id',
            'atencion_id',  # Escritura: acepta ID, Lectura: devuelve ID (via to_representation)
            'rol_registrador',
            'fecha_registro',
            'tension_arterial',
            'frecuencia_cardiaca',
            'frecuencia_respiratoria',
            'temperatura',
            'saturacion_oxigeno',
            'indice_masa_corporal',
            'peso',
            'talla',
            'registrado_por_id',
            'registrado_por_nombre',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['registrado_por_id', 'registrado_por_nombre', 'created_at', 'updated_at']

    def get_registrado_por_nombre(self, obj):
        if obj.registrado_por:
            full_name = obj.registrado_por.get_full_name()
            return full_name or obj.registrado_por.username
        return None

    def validate_indice_masa_corporal(self, value):
        if value is None:
            return value
        from decimal import Decimal, ROUND_HALF_UP
        value = Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if value < 10 or value > 80:
            raise serializers.ValidationError('IMC fuera de rango fisiológico (10–80).')
        return value

    def validate_temperatura(self, value):
        if value is None:
            return value
        from decimal import Decimal, ROUND_HALF_UP
        value = Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        if value < 30 or value > 45:
            raise serializers.ValidationError('Temperatura fuera de rango (30–45 °C).')
        return value

    def validate_saturacion_oxigeno(self, value):
        if value is None:
            return value
        from decimal import Decimal, ROUND_HALF_UP
        value = Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)
        if value < 50 or value > 100:
            raise serializers.ValidationError('SpO₂ fuera de rango (50–100 %).')
        return value

    def validate_peso(self, value):
        if value is None:
            return value
        from decimal import Decimal, ROUND_HALF_UP
        value = Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if value <= 0 or value > 500:
            raise serializers.ValidationError('Peso fuera de rango (0–500 kg).')
        return value

    def validate_talla(self, value):
        if value is None:
            return value
        from decimal import Decimal, ROUND_HALF_UP
        value = Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if value <= 0 or value > 3:
            raise serializers.ValidationError('Talla fuera de rango (0–3 m).')
        return value

    def validate_frecuencia_cardiaca(self, value):
        if value is None:
            return value
        if value < 30 or value > 220:
            raise serializers.ValidationError('Frecuencia cardíaca fuera de rango (30–220 bpm).')
        return value

    def validate_frecuencia_respiratoria(self, value):
        if value is None:
            return value
        if value < 5 or value > 60:
            raise serializers.ValidationError('Frecuencia respiratoria fuera de rango (5–60 rpm).')
        return value

    def validate(self, data):
        atencion = data.get('atencion') or getattr(self.instance, 'atencion', None)
        request = self.context.get('request')
        role = ''
        if request and getattr(request.user, 'is_authenticated', False):
            role = (getattr(request.user, 'rol', '') or '').lower()
            if getattr(request.user, 'is_superuser', False):
                role = 'admin'
        if atencion is not None:
            cerrada = (
                atencion.estado_clinico == 'FINALIZADA'
                or atencion.fecha_cierre is not None
            )
            if cerrada and role != 'admin':
                raise serializers.ValidationError(
                    {'atencion_id': 'No se pueden registrar signos vitales en una atención finalizada.'}
                )
        measures = (
            data.get('tension_arterial'),
            data.get('frecuencia_cardiaca'),
            data.get('frecuencia_respiratoria'),
            data.get('temperatura'),
            data.get('saturacion_oxigeno'),
            data.get('peso'),
            data.get('talla'),
            data.get('indice_masa_corporal'),
        )
        if self.instance is None and not any(m is not None and m != '' for m in measures):
            raise serializers.ValidationError('Debe indicar al menos un signo vital.')
        return data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['atencion_id'] = instance.atencion_id if hasattr(instance, 'atencion_id') else None
        return data


class ConsultaAmbulatoriaSerializer(serializers.ModelSerializer):
    """Serializer para consultas ambulatorias"""
    atencion_id = serializers.IntegerField(source='atencion.id', read_only=True)
    id = serializers.IntegerField(source='atencion_id', read_only=True)  # Campo calculado para compatibilidad
    
    class Meta:
        model = ConsultaAmbulatoria
        fields = [
            'id',
            'atencion_id',
            'anamnesis',
            'examen_fisico',
            'diagnostico_presuntivo',
            'plan_manejo',
            'antecedentes_relevantes',
            'alergias',
            'medicacion_actual',
            'diagnostico_definitivo',
            'observaciones_medicas',
        ]

    def save(self, **kwargs):
        from historias_clinicas.services import (
            proyeccion_previa_ambulatoria,
            sync_consulta_hc_desde_ambulatoria,
        )
        previo = proyeccion_previa_ambulatoria(self.instance)
        instance = super().save(**kwargs)
        sync_consulta_hc_desde_ambulatoria(instance, previo)
        return instance


class EvolucionInternacionSerializer(serializers.ModelSerializer):
    """Serializer para evoluciones clínicas durante internación."""

    atencion_id = serializers.IntegerField(source='atencion.id', read_only=True)
    id = serializers.IntegerField(source='atencion_id', read_only=True)
    tipo_evolucion_display = serializers.CharField(
        source='get_tipo_evolucion_display',
        read_only=True,
    )

    class Meta:
        model = EvolucionInternacion
        fields = [
            'id',
            'atencion_id',
            'tipo_evolucion',
            'tipo_evolucion_display',
            'fecha_evolucion',
            'subjetivo',
            'objetivo',
            'analisis',
            'plan',
            'signos_vitales_resumen',
            'diagnostico_actualizado',
            'plan_manejo',
            'observaciones',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['fecha_evolucion', 'created_at', 'updated_at']


class RegistroProcedimientoSerializer(serializers.ModelSerializer):
    """Serializer para registros de procedimientos/estudios"""
    atencion_id = serializers.IntegerField(source='atencion.id', read_only=True)
    id = serializers.IntegerField(source='atencion_id', read_only=True)  # Campo calculado para compatibilidad
    estudio = EstudioDiagnosticoSerializer(read_only=True)
    estudio_id = serializers.PrimaryKeyRelatedField(
        source='estudio',
        queryset=EstudioDiagnostico.objects.filter(activo=True),
        write_only=True,
        required=False,
        allow_null=True
    )
    procedimiento = ProcedimientoCatalogoSerializer(read_only=True)
    procedimiento_id = serializers.PrimaryKeyRelatedField(
        source='procedimiento',
        queryset=ProcedimientoCatalogo.objects.filter(activo=True),
        write_only=True,
        required=False,
        allow_null=True
    )
    profesional_asistente = MedicoSerializer(read_only=True)
    profesional_asistente_id = serializers.PrimaryKeyRelatedField(
        source='profesional_asistente',
        queryset=Medico.objects.all(),
        write_only=True,
        required=False,
        allow_null=True
    )
    tipo_procedimiento = serializers.ChoiceField(
        choices=RegistroProcedimiento.TipoProcedimiento.choices,
        required=False,
        allow_null=True
    )
    adjunto_resultado = serializers.FileField(required=False, allow_null=True, write_only=True)
    adjunto_resultado_nombre = serializers.SerializerMethodField()
    adjunto_resultado_download_url = serializers.SerializerMethodField()

    class Meta:
        model = RegistroProcedimiento
        fields = [
            'id',
            'atencion_id',
            'estudio',
            'estudio_id',
            'procedimiento',
            'procedimiento_id',
            'descripcion_procedimiento',
            'tipo_procedimiento',
            'informe_medico',
            'hallazgos',
            'profesional_asistente',
            'profesional_asistente_id',
            'complicaciones',
            'adjunto_resultado',
            'adjunto_resultado_nombre',
            'adjunto_resultado_download_url',
        ]
        read_only_fields = [
            'adjunto_resultado_nombre',
            'adjunto_resultado_download_url',
        ]

    def get_adjunto_resultado_nombre(self, obj):
        if not obj.adjunto_resultado:
            return None
        return os.path.basename(obj.adjunto_resultado.name)

    def get_adjunto_resultado_download_url(self, obj):
        request = self.context.get('request')
        if not request or not obj.pk or not obj.adjunto_resultado:
            return None
        return request.build_absolute_uri(
            f'/api/registros-procedimientos/{obj.pk}/download-adjunto-resultado/'
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['atencion_id'] = instance.atencion_id
        return data


class RegistroQuirurgicoSerializer(serializers.ModelSerializer):
    """Serializer para registros quirúrgicos"""
    atencion_id = serializers.IntegerField(source='atencion.id', read_only=True)
    id = serializers.IntegerField(source='atencion_id', read_only=True)  # Campo calculado para compatibilidad
    anestesista = MedicoSerializer(read_only=True)
    anestesista_id = serializers.IntegerField(write_only=True, required=True)
    procedimiento = ProcedimientoCatalogoSerializer(read_only=True)
    procedimiento_id = serializers.PrimaryKeyRelatedField(
        source='procedimiento',
        queryset=ProcedimientoCatalogo.objects.filter(activo=True),
        write_only=True,
        required=False,
        allow_null=True
    )
    documentos_adjuntos = DocumentoSerializer(many=True, read_only=True)
    documentos_adjuntos_ids = serializers.PrimaryKeyRelatedField(
        source='documentos_adjuntos',
        queryset=Documento.objects.all(),
        many=True,
        required=False
    )
    equipo_quirurgico = serializers.JSONField(required=False)
    consentimiento_informado = serializers.FileField(required=False, allow_null=True, write_only=True)
    consentimiento_informado_nombre = serializers.SerializerMethodField()
    consentimiento_informado_download_url = serializers.SerializerMethodField()
    protocolo_protegido_por_modulo = serializers.SerializerMethodField()

    class Meta:
        model = RegistroQuirurgico
        fields = [
            'id',
            'atencion_id',
            'anestesista',
            'anestesista_id',
            'procedimiento',
            'procedimiento_id',
            'diagnostico_preoperatorio',
            'diagnostico_postoperatorio',
            'protocolo_quirurgico',
            'hallazgos_operatorios',
            'complicaciones',
            'recuento_instrumental_ok',
            'equipo_quirurgico',
            'consentimiento_informado',
            'consentimiento_informado_nombre',
            'consentimiento_informado_download_url',
            'protocolo_protegido_por_modulo',
            'documentos_adjuntos',
            'documentos_adjuntos_ids',
        ]
        read_only_fields = [
            'consentimiento_informado_nombre',
            'consentimiento_informado_download_url',
            'protocolo_protegido_por_modulo',
        ]

    def get_consentimiento_informado_nombre(self, obj):
        if not obj.consentimiento_informado:
            return None
        return os.path.basename(obj.consentimiento_informado.name)

    def get_consentimiento_informado_download_url(self, obj):
        request = self.context.get('request')
        if not request or not obj.pk or not obj.consentimiento_informado:
            return None
        return request.build_absolute_uri(
            f'/api/registros-quirurgicos/{obj.pk}/download-consentimiento-informado/'
        )
    

    def get_protocolo_protegido_por_modulo(self, obj):
        try:
            from estudios.cirugia_realizacion import registro_quirurgico_vinculado_a_circuito_modulo
            return registro_quirurgico_vinculado_a_circuito_modulo(obj)
        except Exception:
            return False

    def _assert_protocolo_no_editable_si_protegido(self, instance, validated_data, initial_data):
        from estudios.cirugia_realizacion import registro_quirurgico_vinculado_a_circuito_modulo
        if instance is None:
            return
        if not registro_quirurgico_vinculado_a_circuito_modulo(instance):
            return
        if 'protocolo_quirurgico' in validated_data or 'protocolo_quirurgico' in (initial_data or {}):
            raise serializers.ValidationError({
                'protocolo_quirurgico': (
                    'El protocolo canónico se edita solo desde el módulo de '
                    'estudios/cirugía (informe versionado). No se admite edición '
                    'directa de la proyección en RegistroQuirurgico.'
                )
            })
        validated_data.pop('protocolo_quirurgico', None)

    def create(self, validated_data):
        anestesista_id = validated_data.pop('anestesista_id')
        documentos = validated_data.pop('documentos_adjuntos', [])
        validated_data['anestesista_id'] = anestesista_id
        instance = super().create(validated_data)
        if documentos:
            instance.documentos_adjuntos.set(documentos)
        return instance
    
    def update(self, instance, validated_data):
        self._assert_protocolo_no_editable_si_protegido(
            instance, validated_data, getattr(self, 'initial_data', {}) or {},
        )
        anestesista_id = validated_data.pop('anestesista_id', None)
        if anestesista_id is not None:
            validated_data['anestesista_id'] = anestesista_id
        documentos = validated_data.pop('documentos_adjuntos', None)
        instance = super().update(instance, validated_data)
        if documentos is not None:
            instance.documentos_adjuntos.set(documentos)
        return instance

    def validate_documentos_adjuntos_ids(self, value):
        if self.instance:
            atencion_id = self.instance.atencion_id
        else:
            atencion = self.context.get('atencion')
            if isinstance(atencion, Atencion):
                atencion_id = atencion.id
            else:
                atencion_id = self.initial_data.get('atencion_id') or None
        expected_id = int(atencion_id) if atencion_id is not None else None
        for documento in value:
            if expected_id is not None and documento.atencion_id != expected_id:
                raise serializers.ValidationError(
                    f'El documento {documento.id} no pertenece a la atención especificada.'
                )
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Asegurar que id esté presente (calculado desde atencion_id)
        data['id'] = instance.atencion_id
        data['atencion_id'] = instance.atencion_id
        # Incluir anestesista_id y procedimiento_id para que el frontend pueda usarlos
        # Estos campos están marcados como write_only, pero el frontend los necesita para prellenar el formulario
        data['anestesista_id'] = getattr(instance, 'anestesista_id', None)
        data['procedimiento_id'] = getattr(instance, 'procedimiento_id', None)
        return data


class AtencionSerializer(serializers.ModelSerializer):
    """Serializer completo para Atencion con sus registros relacionados.

    SIEMPRE devuelve IDs explícitos junto con objetos anidados.
    El paciente embebido (directo y vía ``turno.paciente``) usa
    ``PacienteLightSerializer``; la ficha completa queda en ``/api/pacientes/{id}/``.
    """
    paciente = PacienteLightSerializer(read_only=True)
    paciente_id = serializers.IntegerField(read_only=True)
    medico_principal = MedicoSerializer(read_only=True)
    medico_principal_id = serializers.IntegerField(read_only=True)
    turno = TurnoAtencionNestedSerializer(read_only=True, allow_null=True)
    turno_id = serializers.IntegerField(read_only=True, allow_null=True)
    contexto_atencion = serializers.CharField(read_only=True)
    contexto_atencion_display = serializers.CharField(
        source='get_contexto_atencion_display',
        read_only=True,
    )
    internacion_id = serializers.IntegerField(read_only=True, allow_null=True)
    derivada_a_internacion = serializers.SerializerMethodField()
    consulta_ambulatoria = ConsultaAmbulatoriaSerializer(read_only=True, allow_null=True)
    evolucion_internacion = EvolucionInternacionSerializer(read_only=True, allow_null=True)
    consulta_hc_id = serializers.SerializerMethodField()
    pedidos_lab_pendientes = serializers.SerializerMethodField()
    pedidos_estudios_pendientes = serializers.SerializerMethodField()
    registro_procedimiento = RegistroProcedimientoSerializer(read_only=True, allow_null=True)
    registro_quirurgico = RegistroQuirurgicoSerializer(read_only=True, allow_null=True)
    tipo_atencion_display = serializers.CharField(source='get_tipo_atencion_display', read_only=True)
    documentos = DocumentoSerializer(many=True, read_only=True)
    signos_vitales = SignosVitalesSerializer(many=True, read_only=True)
    ultimo_signo_vital = serializers.SerializerMethodField()
    documentos_count = serializers.SerializerMethodField()

    def get_ultimo_signo_vital(self, instance):
        qs = getattr(instance, 'signos_vitales', None)
        if qs is None:
            return None
        latest = qs.all()[:1]
        if not latest:
            return None
        return SignosVitalesSerializer(latest[0], context=self.context).data

    def get_documentos_count(self, instance):
        docs = getattr(instance, 'documentos', None)
        if docs is None:
            return 0
        try:
            return docs.count()
        except TypeError:
            return len(docs)

    def get_consulta_hc_id(self, instance):
        from historias_clinicas.services import consulta_hc_id_para_atencion, ensure_consulta_hc_desde_atencion
        cid = consulta_hc_id_para_atencion(instance)
        if cid:
            return cid
        ctx = getattr(instance, 'contexto_atencion', None)
        puede_vincular_hc = (
            instance.tipo_intervencion == 'CONSULTA'
            or ctx in (
                Atencion.ContextoAtencion.INTERNACION,
                Atencion.ContextoAtencion.GUARDIA,
            )
        )
        if puede_vincular_hc:
            try:
                return ensure_consulta_hc_desde_atencion(instance).pk
            except Exception:
                import logging
                logging.getLogger(__name__).exception(
                    'get_consulta_hc_id: ensure falló para atencion=%s contexto=%s',
                    instance.pk,
                    ctx,
                )
                return None
        return None

    def get_pedidos_lab_pendientes(self, instance):
        """Órdenes LIMS de la consulta HC de esta atención aún no FINALIZADO."""
        from historias_clinicas.services import consulta_hc_id_para_atencion
        from laboratorio.models import SolicitudExamen

        cid = consulta_hc_id_para_atencion(instance)
        if not cid:
            return 0
        return (
            SolicitudExamen.objects.filter(consulta_hc_id=cid)
            .exclude(estado='FINALIZADO')
            .count()
        )

    def get_pedidos_estudios_pendientes(self, instance):
        """Estudios complementarios aún no informados/cerrados de esta atención."""
        from django.db.models import Q

        from estudios.models import EstudioComplementario
        from historias_clinicas.services import consulta_hc_id_para_atencion

        estados_completos = (
            EstudioComplementario.Estado.INFORMADO,
            EstudioComplementario.Estado.VALIDADO,
            EstudioComplementario.Estado.ENTREGADO,
            EstudioComplementario.Estado.ANULADO,
        )
        cid = consulta_hc_id_para_atencion(instance)
        q = Q(atencion_id=instance.pk)
        if cid:
            q |= Q(consulta_hc_id=cid)
        return (
            EstudioComplementario.objects.filter(q)
            .exclude(estado__in=estados_completos)
            .distinct()
            .count()
        )

    def get_derivada_a_internacion(self, instance):
        """Guardia no usa Atencion.internacion; la derivación es Internacion.atencion_origen."""
        from internacion.models import Internacion

        return Internacion.objects.filter(atencion_origen_id=instance.pk).exists()
    
    def to_representation(self, instance):
        """Sobrescribir para asegurar que los IDs siempre estén presentes"""
        if not instance:
            return {'error': 'Instancia de atención no válida'}
        
        # Serializar normalmente
        data = super().to_representation(instance)
        
        # Asegurar que los IDs siempre estén presentes
        if 'paciente_id' not in data or data['paciente_id'] is None:
            data['paciente_id'] = getattr(instance, 'paciente_id', None)
        
        if 'medico_principal_id' not in data or data['medico_principal_id'] is None:
            data['medico_principal_id'] = getattr(instance, 'medico_principal_id', None)
        
        if 'turno_id' not in data or data['turno_id'] is None:
            data['turno_id'] = getattr(instance, 'turno_id', None)
        
        return data
    
    class Meta:
        model = Atencion
        fields = [
            'id',
            'turno',
            'turno_id',
            'paciente',
            'paciente_id',
            'medico_principal',
            'medico_principal_id',
            'fecha_admision',
            'fecha_cierre',
            'contexto_atencion',
            'contexto_atencion_display',
            'internacion_id',
            'derivada_a_internacion',
            'tipo_atencion',
            'tipo_atencion_display',
            'tipo_intervencion',
            'estado_clinico',
            'observaciones_generales',
            'consulta_ambulatoria',
            'evolucion_internacion',
            'consulta_hc_id',
            'pedidos_lab_pendientes',
            'pedidos_estudios_pendientes',
            'registro_procedimiento',
            'registro_quirurgico',
            'documentos',
            'documentos_count',
            'signos_vitales',
            'ultimo_signo_vital',
            'created_at',
            'updated_at',
        ]


class AtencionUpdateSerializer(serializers.ModelSerializer):
    """Serializer para actualizar estados y notas de la atención"""

    class Meta:
        model = Atencion
        fields = ['tipo_intervencion', 'estado_clinico', 'observaciones_generales', 'fecha_cierre']


class AtencionCreateSerializer(serializers.ModelSerializer):
    """Serializer para crear Atencion desde un turno"""
    turno_id = serializers.PrimaryKeyRelatedField(
        queryset=Turno.objects.all(),
        source='turno',
        write_only=True,
        required=True
    )
    paciente_id = serializers.PrimaryKeyRelatedField(
        queryset=Paciente.objects.all(),
        source='paciente',
        write_only=True,
        required=True
    )
    medico_principal_id = serializers.PrimaryKeyRelatedField(
        queryset=Medico.objects.all(),
        source='medico_principal',
        write_only=True,
        required=True
    )
    
    class Meta:
        model = Atencion
        fields = [
            'turno_id',
            'paciente_id',
            'medico_principal_id',
            'tipo_atencion',
            'tipo_intervencion',
            'estado_clinico',
            'observaciones_generales',
            'fecha_cierre',
        ]
        extra_kwargs = {
            'paciente': {'required': False, 'read_only': True},
            'medico_principal': {'required': False, 'read_only': True},
            'turno': {'required': False, 'read_only': True},
        }
    
    def to_internal_value(self, data):
        """Sobrescribir para excluir los campos del modelo que no queremos validar"""
        if isinstance(data, dict):
            data = data.copy()
            data.pop('paciente', None)
            data.pop('medico_principal', None)
            data.pop('turno', None)
        return super().to_internal_value(data)
    
    
    def create(self, validated_data):
        return super().create(validated_data)


# Serializers para estadísticas del panel
class DashboardStatsSerializer(serializers.Serializer):
    total_pacientes = serializers.IntegerField()
    consultas_hoy = serializers.IntegerField()
    solicitudes_pendientes = serializers.IntegerField()
    resultados_listos = serializers.IntegerField()
    consultas_por_especialidad = serializers.DictField()
    solicitudes_por_estado = serializers.DictField()


# Serializers para búsquedas
class PacienteSearchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Paciente
        fields = ['id', 'nombre', 'apellido', 'dni', 'fecha_nacimiento', 'sexo', 'email', 'telefono', 'direccion', 'obra_social']


class MedicoSearchSerializer(serializers.ModelSerializer):
    especialidad = EspecialidadSerializer(read_only=True)
    email = serializers.SerializerMethodField()
    telefono = serializers.SerializerMethodField()

    class Meta:
        model = Medico
        fields = ['id', 'nombre', 'apellido', 'matricula', 'especialidad', 'email', 'telefono']
    
    def get_email(self, obj):
        return obj.email_display()

    def get_telefono(self, obj):
        return obj.telefono_display()


class ConsultaSearchSerializer(serializers.ModelSerializer):
    paciente_nombre = serializers.CharField(source='historia_clinica.paciente.nombre', read_only=True)
    paciente_apellido = serializers.CharField(source='historia_clinica.paciente.apellido', read_only=True)
    medico_nombre = serializers.CharField(source='medico.nombre', read_only=True)
    medico_apellido = serializers.CharField(source='medico.apellido', read_only=True)
    
    class Meta:
        model = Consulta
        fields = ['id', 'fecha_hora_consulta', 'motivo_consulta_detalle', 
                 'paciente_nombre', 'paciente_apellido', 'medico_nombre', 'medico_apellido'] 


# NUEVO: Serializer para Internaciones
class InternacionSerializer(serializers.ModelSerializer):
    """Internación legacy (``historias_clinicas.Internacion``).

    El paciente embebido usa ``PacienteLightSerializer``; ficha completa en
    ``/api/pacientes/{id}/``.
    """
    paciente = PacienteLightSerializer(read_only=True)
    medico_responsable = MedicoSerializer(read_only=True)
    duracion_dias = serializers.ReadOnlyField()

    class Meta:
        model = Internacion
        fields = '__all__' 