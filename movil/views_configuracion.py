"""TURNOS-M04: configuración de consulta online del médico desde la app (sin cobro).

Solo el médico de la sesión configura SU cuenta: el médico sale de la sesión, nunca
del cliente. Guardado atómico con bloqueo por médico y control de versión. La
auditoría registra ids y nombres de campos cambiados, nunca CBU ni titular.
"""
from __future__ import annotations

from decimal import Decimal

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from auditoria.audit_service import log_event

from .authentication import AutenticacionMovil, RolMovil
from .configuracion_consulta import secretaria_elegible
from .models import (
    ANTICIPACION_LIMITE_TECNICO_HORAS,
    ANTICIPACION_MAX_DIAS_HABILES,
    ANTICIPACION_MIN_DIAS_HABILES,
    AsignacionSecretariaMedico,
    ConfiguracionConsultaOnline,
    ReglaCoberturaConsulta,
    dias_habiles_desde_horas_legado,
    normalizar_plan,
)

MSG_CONFLICTO = 'La configuración cambió en otro dispositivo. Recargá antes de guardar.'
MSG_CAMPOS = 'La configuración tiene datos no admitidos. Recargá e intentá de nuevo.'
MSG_CBU = 'El CBU no es válido. Revisá los 22 dígitos.'
MSG_SIN_FICHA = 'Esta configuración es solo para el médico de la cuenta.'
SEPARADORES_CBU = frozenset(' -.')
DIGITOS_ASCII = frozenset('0123456789')
# Cuenta bancaria del médico: nunca en cachés intermedias ni del dispositivo.
SIN_CACHE = {'Cache-Control': 'no-store, private', 'Pragma': 'no-cache'}
CAMPOS_PERMITIDOS = {
    'version', 'habilitada', 'todos_los_dias', 'dias_semana', 'importe_particular',
    'anticipacion_minima_horas', 'anticipacion_minima_dias_habiles', 'cbu', 'cbu_titular',
    'reglas', 'secretarias',
}
CAMPOS_CONFIG = (
    'habilitada', 'todos_los_dias', 'dias_semana', 'importe_particular',
    'anticipacion_minima_dias_habiles',
)
MSG_DIAS_HABILES = (
    'Escribí la cantidad de días hábiles como número entero, de '
    f'{ANTICIPACION_MIN_DIAS_HABILES} o más.'
)
MSG_DIAS_HABILES_MAX = 'El plazo indicado es demasiado grande.'


class Conflicto(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = MSG_CONFLICTO
    default_code = 'version_desactualizada'


def _medico_de(user):
    try:
        return user.medico
    except (ObjectDoesNotExist, AttributeError):
        return None


class MedicoConFicha(BasePermission):
    """Rol médico con ficha de Medico vinculada a la sesión (nunca por is_staff)."""

    message = MSG_SIN_FICHA

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated
            and str(getattr(user, 'rol', '') or '').lower() == 'medico'
            and _medico_de(user) is not None
        )


class _Base(APIView):
    authentication_classes = [AutenticacionMovil]
    permission_classes = [RolMovil, MedicoConFicha]


# ------------------------------------------------------------------ serializadores

class ReglaInput(serializers.Serializer):
    obra_social_id = serializers.IntegerField(min_value=1)
    plan = serializers.CharField(max_length=80, allow_blank=True, required=False, default='')
    no_atiende = serializers.BooleanField(required=False, default=False)
    precio_especial = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal('0.01'), allow_null=True, required=False,
        default=None,
    )


class SecretariaInput(serializers.Serializer):
    usuario_id = serializers.IntegerField(min_value=1)
    puede_ver_totales = serializers.BooleanField(required=False, default=False)
    puede_hacer_cierres = serializers.BooleanField(required=False, default=False)


class DiasHabilesField(serializers.Field):
    """Entero JSON estricto: sin booleanos, fracciones (tampoco ``2.0``), textos ni desbordes."""

    default_error_messages = {
        'invalid': MSG_DIAS_HABILES,
        'min_value': MSG_DIAS_HABILES,
        'max_value': MSG_DIAS_HABILES_MAX,
    }

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail('invalid')
        if data < ANTICIPACION_MIN_DIAS_HABILES:
            self.fail('min_value')
        if data > ANTICIPACION_MAX_DIAS_HABILES:
            self.fail('max_value')
        return data

    def to_representation(self, value):
        return value


class ConfigInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    habilitada = serializers.BooleanField()
    todos_los_dias = serializers.BooleanField()
    dias_semana = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6), allow_empty=True, max_length=7,
    )
    importe_particular = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal('0.01'), allow_null=True,
    )
    # TURNOS-M06c: la regla son días hábiles completos (piso 2). La app actual manda solo
    # días; las apps anteriores mandan solo horas (legado, ver ``_plazo_dias``).
    anticipacion_minima_dias_habiles = DiasHabilesField(required=False)
    anticipacion_minima_horas = serializers.IntegerField(
        required=False, min_value=0, max_value=ANTICIPACION_LIMITE_TECNICO_HORAS,
        error_messages={'max_value': 'La anticipación indicada es demasiado grande.'},
    )
    cbu = serializers.CharField(max_length=40, allow_blank=True, trim_whitespace=True)
    cbu_titular = serializers.CharField(max_length=120, allow_blank=True, trim_whitespace=True)
    reglas = serializers.ListField(child=ReglaInput(), allow_empty=True, max_length=200)
    secretarias = serializers.ListField(child=SecretariaInput(), allow_empty=True, max_length=20)

    def validate_cbu(self, value):
        """Quita solo separadores admitidos y exige dígitos ASCII (0-9); el resto
        (longitud, verificadores, bloques en cero) lo valida ``cbu_valido`` en el modelo."""
        limpio = ''.join(ch for ch in value if ch not in SEPARADORES_CBU)
        if limpio and (len(limpio) != 22 or not all(ch in DIGITOS_ASCII for ch in limpio)):
            raise serializers.ValidationError(MSG_CBU)
        return limpio


# ------------------------------------------------------------------ salida

def _nombre_usuario(u) -> str:
    return (u.get_full_name() or '').strip() or f'Secretaría #{u.pk}'


def _dec(v):
    return None if v is None else f'{v:.2f}'


def _salida(medico, config):
    from movil.pago_reserva import pago_reserva_habilitado

    reglas, asignaciones = [], []
    if config is not None:
        reglas = [
            {
                'id': r.pk,
                'obra_social_id': r.obra_social_id,
                'obra_social_nombre': r.obra_social.nombre or r.obra_social.codigo,
                'plan': r.plan,
                'no_atiende': r.no_atiende,
                'precio_especial': _dec(r.precio_especial),
            }
            for r in config.reglas_cobertura.select_related('obra_social').filter(activo=True)
        ]
    for a in AsignacionSecretariaMedico.objects.select_related('secretaria').filter(medico=medico, activo=True):
        asignaciones.append({
            'id': a.pk,
            'usuario_id': a.secretaria_id,
            'nombre': _nombre_usuario(a.secretaria),
            'puede_ver_totales': a.puede_ver_totales,
            'puede_hacer_cierres': a.puede_hacer_cierres,
            # Revalidado en cada lectura: rol/sede/estado pudieron cambiar.
            'vigente': secretaria_elegible(medico, a.secretaria),
        })
    base = config or ConfiguracionConsultaOnline(medico=medico)
    return {
        'piloto_global_activo': pago_reserva_habilitado(),
        'version': config.version if config else 0,
        'habilitada': base.habilitada,
        'todos_los_dias': base.todos_los_dias,
        'dias_semana': list(base.dias_semana or []),
        'importe_particular': _dec(base.importe_particular),
        'anticipacion_minima_dias_habiles': base.anticipacion_minima_dias_habiles,
        'anticipacion_minima_dias_habiles_minimo': ANTICIPACION_MIN_DIAS_HABILES,
        # Compatibilidad con apps anteriores: equivalente informativo (días × 24). Si una
        # app vieja lo reenvía, nunca baja el plazo en días (ver ``_plazo_dias``).
        'anticipacion_minima_horas': base.anticipacion_minima_dias_habiles * 24,
        # Solo el médico dueño llega a este endpoint (no se lista en otros).
        'cbu': base.cbu,
        'cbu_titular': base.cbu_titular,
        'reglas': reglas,
        'secretarias': asignaciones,
    }


def _resumen_auditable(config) -> dict:
    """Sin CBU ni titular: solo si están cargados."""
    return {
        'habilitada': config.habilitada,
        'todos_los_dias': config.todos_los_dias,
        'dias_semana': sorted(config.dias_semana or []),
        'importe_particular': _dec(config.importe_particular),
        'anticipacion_minima_dias_habiles': config.anticipacion_minima_dias_habiles,
        'cuenta_cargada': bool(config.cbu),
    }


def _plazo_dias(config, datos, nueva: bool) -> int:
    """Plazo en días hábiles a guardar (TURNOS-M06c).

    - App actual: manda ``anticipacion_minima_dias_habiles`` (ya validado, ≥ 2): se guarda
      tal cual, incluso para volver al mínimo.
    - App anterior: manda solo ``anticipacion_minima_horas``. Se traduce de forma
      conservadora (``ceil(h / 24)``, piso 2) y NUNCA baja el plazo vigente: un cliente
      viejo puede ampliarlo pero no rebajarlo (ni romper el piso).
    - Ninguno: se conserva el vigente (o el piso en una configuración nueva).
    """
    actual = ANTICIPACION_MIN_DIAS_HABILES if nueva else config.anticipacion_minima_dias_habiles
    if 'anticipacion_minima_dias_habiles' in datos:
        return datos['anticipacion_minima_dias_habiles']
    if 'anticipacion_minima_horas' in datos:
        return max(actual, dias_habiles_desde_horas_legado(datos['anticipacion_minima_horas']))
    return actual


# ------------------------------------------------------------------ vistas

class ConfiguracionConsultasMovil(_Base):
    def finalize_response(self, request, response, *args, **kwargs):
        # También en errores (400/403/409): nada de esta pantalla se cachea.
        response = super().finalize_response(request, response, *args, **kwargs)
        for k, v in SIN_CACHE.items():
            response[k] = v
        return response

    def get(self, request):
        medico = _medico_de(request.user)
        config = ConfiguracionConsultaOnline.objects.filter(medico=medico).first()
        return Response(_salida(medico, config))

    def put(self, request):
        from medicos.models import Medico

        if not isinstance(request.data, dict) or set(request.data) - CAMPOS_PERMITIDOS:
            raise ValidationError({'detail': MSG_CAMPOS})
        entrada = ConfigInput(data=request.data)
        entrada.is_valid(raise_exception=True)
        datos = entrada.validated_data
        try:
            with transaction.atomic():
                # Revalidar bajo bloqueo con el usuario AUTENTICADO (no con el médico leído
                # antes): si la ficha se reasignó o desvinculó entre medio, no se guarda.
                medico = (
                    Medico.objects.select_for_update()
                    .filter(user_id=request.user.pk)
                    .first()
                )
                if medico is None:
                    raise PermissionDenied(MSG_SIN_FICHA)
                config, meta = _guardar(request.user, medico, datos)
        except IntegrityError:
            # Carrera residual contra las restricciones únicas: mismo efecto que versión vieja.
            raise Conflicto() from None
        log_event(
            action='CONSULTA_ONLINE_CONFIG',
            actor=request.user,
            entity_type='movil.ConfiguracionConsultaOnline',
            entity_id=config.pk,
            entity_repr=f'Consulta online médico={medico.pk}',
            before=meta.pop('antes'),
            after=meta.pop('despues'),
            metadata=meta,
            module='movil',
        )
        return Response(_salida(medico, config))


def _guardar(actor, medico, datos):
    from pacientes.models import ObraSocial

    config = (
        ConfiguracionConsultaOnline.objects.select_for_update().filter(medico=medico).first()
    )
    if datos['version'] != (config.version if config else 0):
        raise Conflicto()
    nueva = config is None
    if nueva:
        config = ConfiguracionConsultaOnline(medico=medico, version=0)
    antes = _resumen_auditable(config)
    cbu_antes, titular_antes = config.cbu, config.cbu_titular

    config.habilitada = datos['habilitada']
    config.todos_los_dias = datos['todos_los_dias']
    config.dias_semana = list(datos['dias_semana'])  # repetidos los rechaza full_clean
    config.importe_particular = datos['importe_particular']
    config.anticipacion_minima_dias_habiles = _plazo_dias(config, datos, nueva)
    # Columna legada: espejo informativo (nunca decide la reserva).
    config.anticipacion_minima_horas = config.anticipacion_minima_dias_habiles * 24
    config.cbu = datos['cbu']
    config.cbu_titular = datos['cbu_titular']
    try:
        config.full_clean(exclude=['medico', 'actualizado_por', 'version'])
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from None
    config.dias_semana = sorted(config.dias_semana)

    # --- reglas por obra social / plan
    errores_reglas = []
    deseadas = {}
    for i, r in enumerate(datos['reglas']):
        plan = normalizar_plan(r.get('plan', ''))
        clave = (r['obra_social_id'], plan)
        os_obj = ObraSocial.objects.filter(pk=r['obra_social_id'], activo=True).first()
        if os_obj is None or (os_obj.codigo or '').upper() == 'PARTICULAR':
            errores_reglas.append({'indice': i, 'detail': 'Elegí una obra social activa del catálogo.'})
            continue
        if clave in deseadas:
            errores_reglas.append({'indice': i, 'detail': 'Esa obra social y plan ya tienen una regla.'})
            continue
        precio = r.get('precio_especial')
        if not r.get('no_atiende') and precio is None:
            errores_reglas.append({'indice': i, 'detail': 'Indicá un precio especial o marcá que no la atendés.'})
            continue
        if r.get('no_atiende') and precio is not None:
            errores_reglas.append({
                'indice': i,
                'detail': 'Si no la atendés, se cobra la tarifa particular: dejá el precio especial vacío.',
            })
            continue
        if precio is not None and (config.importe_particular is None or precio > config.importe_particular):
            errores_reglas.append({
                'indice': i, 'detail': 'El precio especial no puede superar el valor de la consulta.',
            })
            continue
        deseadas[clave] = {'no_atiende': bool(r.get('no_atiende')), 'precio_especial': precio}

    # --- secretarías
    from django.contrib.auth import get_user_model

    errores_sec = []
    sec_deseadas = {}
    for i, s in enumerate(datos['secretarias']):
        uid = s['usuario_id']
        user = get_user_model().objects.filter(pk=uid).first()
        if uid in sec_deseadas:
            errores_sec.append({'indice': i, 'detail': 'Esa secretaría ya está asignada.'})
        elif not secretaria_elegible(medico, user):
            errores_sec.append({'indice': i, 'detail': 'Elegí una secretaría disponible para tus sedes.'})
        else:
            sec_deseadas[uid] = s
    if errores_reglas or errores_sec:
        # Textos simples («Regla 2: …») para que la app los muestre tal cual.
        err = {}
        if errores_reglas:
            err['reglas'] = [f"Regla {e['indice'] + 1}: {e['detail']}" for e in errores_reglas]
        if errores_sec:
            err['secretarias'] = [f"Secretaría {e['indice'] + 1}: {e['detail']}" for e in errores_sec]
        raise ValidationError(err)

    config.version += 1
    config.actualizado_por = actor
    config.save()

    # Reglas: alta, cambio y baja lógica (historial conservado).
    altas_r = bajas_r = cambios_r = 0
    actuales = {(r.obra_social_id, r.plan): r for r in config.reglas_cobertura.filter(activo=True)}
    for clave, r in actuales.items():
        if clave not in deseadas:
            r.activo = False
            r.save(update_fields=['activo', 'actualizado_en'])
            bajas_r += 1
    for clave, d in deseadas.items():
        r = actuales.get(clave)
        if r is None:
            ReglaCoberturaConsulta.objects.create(
                configuracion=config, obra_social_id=clave[0], plan=clave[1], **d,
            )
            altas_r += 1
        elif (r.no_atiende, r.precio_especial) != (d['no_atiende'], d['precio_especial']):
            r.no_atiende, r.precio_especial = d['no_atiende'], d['precio_especial']
            r.save(update_fields=['no_atiende', 'precio_especial', 'actualizado_en'])
            cambios_r += 1

    # Secretarías: desactivar al quitar, nunca borrar.
    altas_s, bajas_s, permisos_s = [], [], []
    vigentes = {
        a.secretaria_id: a
        for a in AsignacionSecretariaMedico.objects.select_for_update().filter(medico=medico, activo=True)
    }
    ahora = timezone.now()
    for uid, a in vigentes.items():
        if uid not in sec_deseadas:
            a.activo, a.desactivado_en = False, ahora
            a.save(update_fields=['activo', 'desactivado_en', 'actualizado_en'])
            bajas_s.append(uid)
    for uid, s in sec_deseadas.items():
        a = vigentes.get(uid)
        flags = (bool(s.get('puede_ver_totales')), bool(s.get('puede_hacer_cierres')))
        if a is None:
            AsignacionSecretariaMedico.objects.create(
                medico=medico, secretaria_id=uid, creado_por=actor,
                puede_ver_totales=flags[0], puede_hacer_cierres=flags[1],
            )
            altas_s.append(uid)
        elif (a.puede_ver_totales, a.puede_hacer_cierres) != flags:
            a.puede_ver_totales, a.puede_hacer_cierres = flags
            a.save(update_fields=['puede_ver_totales', 'puede_hacer_cierres', 'actualizado_en'])
            permisos_s.append(uid)

    despues = _resumen_auditable(config)
    meta = {
        'antes': antes,
        'despues': despues,
        'medico_id': medico.pk,
        'version': config.version,
        'alta_configuracion': nueva,
        'campos_modificados': sorted(k for k in CAMPOS_CONFIG if antes.get(k) != despues.get(k)),
        'cuenta_modificada': config.cbu != cbu_antes,
        'titular_modificado': config.cbu_titular != titular_antes,
        'reglas': {'altas': altas_r, 'bajas': bajas_r, 'cambios': cambios_r},
        'secretarias': {'altas': altas_s, 'bajas': bajas_s, 'permisos_cambiados': permisos_s},
    }
    return config, meta


class OpcionesConfiguracionMovil(_Base):
    """Opciones mínimas para el formulario: obras sociales activas y secretarías elegibles."""

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        for k, v in SIN_CACHE.items():
            response[k] = v
        return response

    def get(self, request):
        from django.contrib.auth import get_user_model
        from pacientes.models import ObraSocial

        medico = _medico_de(request.user)
        obras = [
            {'id': o.pk, 'nombre': o.nombre or o.codigo}
            for o in ObraSocial.objects.filter(activo=True).exclude(codigo__iexact='PARTICULAR').order_by('nombre')
        ]
        candidatas = get_user_model().objects.filter(is_active=True, rol__iexact='secretaria').order_by(
            'last_name', 'first_name', 'id'
        )
        secretarias = [
            {'id': u.pk, 'nombre': _nombre_usuario(u)}
            for u in candidatas
            if secretaria_elegible(medico, u)
        ]
        return Response({'obras_sociales': obras, 'secretarias': secretarias})
