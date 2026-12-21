"""Serializers para la app ``pacientes``.

Mantiene a ``Paciente`` como fuente de verdad de los datos personales del
paciente. No mueve campos hacia ``User`` ni hacia ``UserProfile``.
"""
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from catalogos.models import DiagnosticoCIE10

from .models import ObraSocial, Paciente, PacienteAfiliacion, ProblemaClinico
from .texto import normalizar_texto_paciente
from .afiliaciones import sync_principal_desde_paciente_fields
from .obras_sociales import codigo_obra_social, resolve_obra_social
from .validacion_identidad import (
    dni_dudoso,
    mensaje_dni_dudoso,
    mensaje_nombre_control_invalido,
    mensaje_nombre_invalido,
    nombre_control_ambiental_valido,
    nombre_o_apellido_valido,
)

_DNI_UNIQUE_MSG = (
    "Ya existe un paciente con este DNI. Usá la ficha existente en lugar de crear otra."
)


def _flag_verdadero(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "si", "sí", "on"}


def generar_dni_control_ambiental() -> str:
    """Código interno único para el DNI de un control ambiental (``AMB-000001``)."""
    ultimo = 0
    for dni in Paciente.objects.filter(dni__startswith="AMB-").values_list("dni", flat=True):
        sufijo = dni[4:]
        if sufijo.isdigit():
            ultimo = max(ultimo, int(sufijo))
    candidato = ultimo + 1
    while Paciente.objects.filter(dni=f"AMB-{candidato:06d}").exists():
        candidato += 1
    return f"AMB-{candidato:06d}"


def _normalize_name(value):
    """Normaliza un nombre/apellido: ``strip`` + mayúsculas. Tolera ``None``."""
    return normalizar_texto_paciente(value)


class ObraSocialSerializer(serializers.ModelSerializer):
    class Meta:
        model = ObraSocial
        fields = ['id', 'codigo', 'nombre', 'activo']
        read_only_fields = fields


class PacienteAfiliacionSerializer(serializers.ModelSerializer):
    obra_social = serializers.CharField(required=False, allow_blank=True)
    obra_social_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = PacienteAfiliacion
        fields = [
            "id",
            "obra_social",
            "obra_social_id",
            "numero_afiliado",
            "plan",
            "es_principal",
            "activo",
            "creado_en",
            "actualizado_en",
        ]
        read_only_fields = ["id", "creado_en", "actualizado_en"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        os = instance.obra_social
        data['obra_social'] = codigo_obra_social(os) or None
        data['obra_social_id'] = os.pk if os else None
        data['obra_social_nombre'] = (os.nombre if os else None)
        return data

    def validate_numero_afiliado(self, value):
        return normalizar_texto_paciente(value) or ""

    def validate_plan(self, value):
        return normalizar_texto_paciente(value) or ""

    def validate(self, attrs):
        attrs = super().validate(attrs)
        raw_id = attrs.pop('obra_social_id', serializers.empty)
        raw_code = attrs.pop('obra_social', serializers.empty)
        if raw_id is serializers.empty and raw_code is serializers.empty:
            if self.instance is None:
                raise serializers.ValidationError(
                    {'obra_social': 'La obra social es obligatoria.'}
                )
            return attrs
        candidate = raw_id if raw_id is not serializers.empty else raw_code
        os_obj = resolve_obra_social(candidate)
        if os_obj is None:
            raise serializers.ValidationError(
                {'obra_social': 'Obra social inválida o inactiva.'}
            )
        attrs['obra_social'] = os_obj
        return attrs


class ProblemaClinicoSerializer(serializers.ModelSerializer):
    diagnostico_cie_id = serializers.PrimaryKeyRelatedField(
        source="diagnostico_cie",
        queryset=DiagnosticoCIE10.objects.all(),
        allow_null=True,
        required=False,
    )
    diagnostico_cie_codigo = serializers.CharField(
        source="diagnostico_cie.codigo", read_only=True, allow_null=True
    )
    diagnostico_cie_descripcion = serializers.CharField(
        source="diagnostico_cie.descripcion", read_only=True, allow_null=True
    )
    display = serializers.SerializerMethodField()

    class Meta:
        model = ProblemaClinico
        fields = [
            "id",
            "texto",
            "diagnostico_cie_id",
            "diagnostico_cie_codigo",
            "diagnostico_cie_descripcion",
            "display",
            "estado",
            "es_principal",
            "notas",
            "creado_en",
            "actualizado_en",
            "resuelto_en",
        ]
        read_only_fields = [
            "id",
            "diagnostico_cie_codigo",
            "diagnostico_cie_descripcion",
            "display",
            "creado_en",
            "actualizado_en",
            "resuelto_en",
        ]

    def get_display(self, obj):
        return obj.display_texto()

    def validate_texto(self, value):
        text = " ".join((value or "").split()).strip()
        if not text:
            raise serializers.ValidationError("El diagnóstico / problema es obligatorio.")
        return text

    def validate_estado(self, value):
        if value and value not in {
            ProblemaClinico.ESTADO_ACTIVO,
            ProblemaClinico.ESTADO_RESUELTO,
        }:
            raise serializers.ValidationError("Estado inválido.")
        return value


class PacienteLightSerializer(serializers.ModelSerializer):
    """Serializer ligero para listados, búsquedas y selectores.

    Excluye campos pesados (antecedentes, observaciones) e incluye
    ``nombre_completo`` para que la UI no necesite armar la cadena a mano.
    """

    nombre_completo = serializers.ReadOnlyField()
    edad = serializers.ReadOnlyField()
    afiliaciones = PacienteAfiliacionSerializer(many=True, read_only=True)
    obra_social = serializers.SerializerMethodField()
    obra_social_id = serializers.SerializerMethodField()

    class Meta:
        model = Paciente
        fields = [
            "id",
            "nombre",
            "apellido",
            "nombre_completo",
            "dni",
            "fecha_nacimiento",
            "edad",
            "sexo",
            "telefono",
            "email",
            "direccion",
            "obra_social",
            "obra_social_id",
            "numero_afiliado",
            "plan_obra_social",
            "afiliaciones",
            "es_control_ambiental",
        ]
        read_only_fields = fields

    def get_obra_social(self, obj):
        return codigo_obra_social(obj.obra_social) or None

    def get_obra_social_id(self, obj):
        return obj.obra_social_id


class PacienteSerializer(serializers.ModelSerializer):
    """Serializer completo del modelo ``Paciente``.

    Normaliza datos demográficos (``strip`` + mayúsculas). En **creación**
    exige identidad mínima: ``dni``, ``nombre``, ``apellido`` y
    ``fecha_nacimiento``. En actualización no obliga a completar campos legacy
    vacíos. Expone ``nombre_completo`` y ``edad`` como campos derivados de
    solo lectura.
    """

    nombre_completo = serializers.ReadOnlyField()
    edad = serializers.ReadOnlyField(help_text="Edad calculada automáticamente")
    creado_por = serializers.SerializerMethodField()
    modificado_por = serializers.SerializerMethodField()
    afiliaciones = PacienteAfiliacionSerializer(many=True, read_only=True)
    # Escritura: código (`obra_social`) o PK (`obra_social_id`). Lectura: código.
    obra_social = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    obra_social_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = Paciente
        fields = [
            "id",
            "user",
            "nombre",
            "apellido",
            "nombre_completo",
            "dni",
            "fecha_nacimiento",
            "edad",
            "sexo",
            "estado_civil",
            "telefono",
            "email",
            "direccion",
            "obra_social",
            "obra_social_id",
            "numero_afiliado",
            "plan_obra_social",
            "afiliaciones",
            "familiar_nombre",
            "familiar_telefono",
            "observaciones",
            "antecedentes_personales",
            "antecedentes_familiares",
            "es_control_ambiental",
            "fecha_registro",
            "ultima_actualizacion",
            "creado_por",
            "modificado_por",
        ]
        read_only_fields = [
            "fecha_registro",
            "ultima_actualizacion",
            "edad",
            "nombre_completo",
            "creado_por",
            "modificado_por",
            "afiliaciones",
        ]
        extra_kwargs = {
            "dni": {
                "validators": [
                    UniqueValidator(
                        queryset=Paciente.objects.all(),
                        message=_DNI_UNIQUE_MSG,
                    )
                ],
                "error_messages": {"unique": _DNI_UNIQUE_MSG},
                # Controles ambientales pueden omitirlo (se genera AMB-xxxxxx);
                # para personas ``validate`` lo sigue exigiendo al crear.
                "required": False,
                "allow_blank": True,
            }
        }

    def to_representation(self, instance):
        data = super().to_representation(instance)
        os = instance.obra_social
        data['obra_social'] = codigo_obra_social(os) or None
        data['obra_social_id'] = os.pk if os else None
        data['obra_social_nombre'] = os.nombre if os else None
        return data


    def get_creado_por(self, obj):
        if obj.creado_por_id is None:
            return None
        return obj.creado_por.username

    def get_modificado_por(self, obj):
        if obj.modificado_por_id is None:
            return None
        return obj.modificado_por.username

    def _es_control_ambiental(self) -> bool:
        """Flag efectivo: el de la ficha al editar, el enviado al crear."""
        if self.instance is not None:
            return bool(getattr(self.instance, "es_control_ambiental", False))
        data = getattr(self, "initial_data", None) or {}
        return _flag_verdadero(data.get("es_control_ambiental"))

    def _validar_nombre_o_apellido(self, value, campo):
        normalized = _normalize_name(value)
        if normalized is None or (isinstance(normalized, str) and not normalized.strip()):
            return normalized
        if self._es_control_ambiental():
            if not nombre_control_ambiental_valido(normalized):
                raise serializers.ValidationError(mensaje_nombre_control_invalido(campo))
        elif not nombre_o_apellido_valido(normalized):
            raise serializers.ValidationError(mensaje_nombre_invalido(campo))
        return normalized

    def validate_nombre(self, value):
        return self._validar_nombre_o_apellido(value, "nombre")

    def validate_apellido(self, value):
        return self._validar_nombre_o_apellido(value, "apellido")

    def validate_es_control_ambiental(self, value):
        # La conversión tiene su propia acción administrativa con auditoría.
        if self.instance is not None and bool(value) != bool(self.instance.es_control_ambiental):
            raise serializers.ValidationError(
                "La edición de datos no permite cambiar el tipo de ficha."
            )
        return value

    def validate_direccion(self, value):
        return normalizar_texto_paciente(value)

    def validate_numero_afiliado(self, value):
        return normalizar_texto_paciente(value)

    def validate_dni(self, value):
        # Rechaza vacío y placeholders obvios (11111, todos iguales, muy corto).
        # No impone un único formato (DNI/pasaporte) para no romper docs reales.
        # Unicidad: UniqueValidator (mensaje ES).
        es_control = self._es_control_ambiental()
        if value is None:
            if es_control and self.instance is None:
                return ""
            raise serializers.ValidationError("El DNI es obligatorio.")
        text = str(value).strip()
        if not text:
            if es_control and self.instance is None:
                return ""
            raise serializers.ValidationError("El DNI no puede estar vacío.")
        if es_control:
            # Código interno libre (no es un documento): solo unicidad.
            return text.upper()
        if dni_dudoso(text):
            raise serializers.ValidationError(mensaje_dni_dudoso())
        return text

    def validate(self, attrs):
        attrs = super().validate(attrs)
        es_sitio = attrs.get("es_control_ambiental", getattr(self.instance, "es_control_ambiental", False))
        if es_sitio and attrs.get("user") is not None:
            raise serializers.ValidationError({"user": "Un sitio ambiental no admite una cuenta de usuario."})
        raw_id = attrs.pop('obra_social_id', serializers.empty)
        raw_code = attrs.pop('obra_social', serializers.empty)
        os_provided = raw_id is not serializers.empty or raw_code is not serializers.empty

        if os_provided:
            candidate = (
                raw_id
                if raw_id is not serializers.empty and raw_id is not None
                else raw_code
            )
            if candidate is None or (
                isinstance(candidate, str) and not str(candidate).strip()
            ):
                if self.instance is None:
                    raise serializers.ValidationError(
                        {'obra_social': 'La obra social es obligatoria al crear un paciente.'}
                    )
                attrs['obra_social'] = None
            else:
                os_obj = resolve_obra_social(candidate)
                if os_obj is None:
                    raise serializers.ValidationError(
                        {'obra_social': 'Obra social inválida o inactiva.'}
                    )
                attrs['obra_social'] = os_obj

        if self.instance is not None:
            return attrs

        if attrs.get("es_control_ambiental"):
            return self._validar_alta_control_ambiental(attrs, os_provided)

        errors = {}
        if not (attrs.get("dni") or "").strip():
            errors["dni"] = "El DNI es obligatorio."

        nombre = attrs.get("nombre")
        if nombre is None or (isinstance(nombre, str) and not nombre.strip()):
            errors["nombre"] = "El nombre es obligatorio al crear un paciente."
        elif not nombre_o_apellido_valido(nombre):
            errors["nombre"] = mensaje_nombre_invalido("nombre")

        apellido = attrs.get("apellido")
        if apellido is None or (isinstance(apellido, str) and not apellido.strip()):
            errors["apellido"] = "El apellido es obligatorio al crear un paciente."
        elif not nombre_o_apellido_valido(apellido):
            errors["apellido"] = mensaje_nombre_invalido("apellido")

        if attrs.get("fecha_nacimiento") is None:
            errors["fecha_nacimiento"] = (
                "La fecha de nacimiento es obligatoria al crear un paciente."
            )

        if not os_provided or not attrs.get('obra_social'):
            errors["obra_social"] = (
                "La obra social es obligatoria al crear un paciente."
            )

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def _validar_alta_control_ambiental(self, attrs, os_provided):
        """Alta de control ambiental: solo exige nombre; el resto se completa."""
        errors = {}
        nombre = attrs.get("nombre")
        if nombre is None or (isinstance(nombre, str) and not nombre.strip()):
            errors["nombre"] = "El nombre es obligatorio (ej. UCO 4)."
        elif not nombre_control_ambiental_valido(nombre):
            errors["nombre"] = mensaje_nombre_control_invalido("nombre")
        apellido = attrs.get("apellido")
        if apellido and not nombre_control_ambiental_valido(apellido):
            errors["apellido"] = mensaje_nombre_control_invalido("apellido")
        if errors:
            raise serializers.ValidationError(errors)

        if not (attrs.get("dni") or "").strip():
            attrs["dni"] = generar_dni_control_ambiental()
        if not os_provided or not attrs.get("obra_social"):
            particular = resolve_obra_social("PARTICULAR")
            if particular is not None:
                attrs["obra_social"] = particular
        return attrs

    def create(self, validated_data):
        instance = super().create(validated_data)
        sync_principal_desde_paciente_fields(instance)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        if (
            "obra_social" in validated_data
            or "numero_afiliado" in validated_data
            or "plan_obra_social" in validated_data
        ):
            sync_principal_desde_paciente_fields(instance)
        return instance
