"""TURNOS-M04: reglas de la consulta online del médico (servicio testeable, sin cobro).

- Consulta siempre PARTICULAR; la obra social solo puede dar un precio final especial
  configurado por el médico (descuento) o marcar que no la atiende: en ese caso la
  consulta se permite igual a tarifa particular, sin descuento y sin facturar a la obra.
- Pago solo por transferencia al CBU de cada médico (sin cobro en esta etapa).
- El precio se resuelve en el servidor, nunca con datos del cliente.
- Habilitación, día y anticipación se evalúan en hora de Buenos Aires. No reemplazan
  la validación de agenda (franjas, feriados, solapamientos), que sigue igual.
- TURNOS-M06c: la anticipación es en DÍAS HÁBILES COMPLETOS (piso 2, ampliable por el
  médico) entre la fecha local de la solicitud y la del turno, sin contar los extremos,
  fines de semana ni feriados activos. Reemplaza la anticipación en horas de M04–M06.
- No cobra, no reserva y no modifica el perfil del paciente.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from .models import (
    ANTICIPACION_MAX_DIAS_HABILES,
    ANTICIPACION_MIN_DIAS_HABILES,
    AsignacionSecretariaMedico,
    ConfiguracionConsultaOnline,
    ReglaCoberturaConsulta,
    normalizar_plan,
)

ZONA_BA = ZoneInfo('America/Argentina/Buenos_Aires')

ORIGEN_PARTICULAR = 'PARTICULAR'
ORIGEN_REGLA_PLAN = 'REGLA_PLAN'
ORIGEN_REGLA_OBRA = 'REGLA_OBRA'

MOTIVO_NO_CONFIGURADA = 'no_configurada'
MOTIVO_DESHABILITADA = 'deshabilitada'
MOTIVO_DIA = 'dia_no_habilitado'
MOTIVO_ANTICIPACION = 'anticipacion'
MOTIVO_FECHA_INVALIDA = 'fecha_invalida'


@dataclass(frozen=True)
class PrecioConsulta:
    importe: Decimal | None
    origen: str
    cobertura_no_atendida: bool = False
    modalidad: str = 'PARTICULAR'


@dataclass(frozen=True)
class CondicionesConsulta:
    disponible: bool
    motivo: str = ''
    precio: PrecioConsulta | None = None


# ----------------------------------------------------------------- cobertura del paciente

def _afiliacion_vigente(paciente):
    """(obra_social, plan normalizado) de la afiliación principal activa con afiliado.

    El espejo de la ficha (`Paciente.obra_social`) solo se usa si el paciente JAMÁS tuvo
    afiliaciones cargadas: con afiliaciones solo inactivas (o activas sin principal) no
    hay precio especial. PARTICULAR, obra inactiva o afiliado vacío → ``(None, '')``.
    """
    from pacientes.models import PacienteAfiliacion

    principal = (
        PacienteAfiliacion.objects.select_related('obra_social')
        .filter(paciente_id=paciente.pk, activo=True, es_principal=True)
        .first()
    )
    if principal is not None:
        os_obj, afiliado, plan = principal.obra_social, principal.numero_afiliado, principal.plan
    elif not PacienteAfiliacion.objects.filter(paciente_id=paciente.pk).exists():
        os_obj = getattr(paciente, 'obra_social', None)
        afiliado = getattr(paciente, 'numero_afiliado', '')
        plan = getattr(paciente, 'plan_obra_social', '')
    else:
        return None, ''
    if (
        os_obj is None
        or not os_obj.activo
        or (os_obj.codigo or '').upper() == 'PARTICULAR'
        or not str(afiliado or '').strip()
    ):
        return None, ''
    return os_obj, normalizar_plan(plan)


def resolver_precio(config: ConfiguracionConsultaOnline, paciente, *, afiliacion=None) -> PrecioConsulta:
    """Precio final del paciente: regla de plan exacto > regla general de la obra > particular.

    ``afiliacion``: ``(obra_social, plan)`` ya resuelta (listados de varios médicos).
    """
    general = config.importe_particular
    if afiliacion is not None:
        os_obj, plan = afiliacion
    else:
        os_obj, plan = _afiliacion_vigente(paciente) if paciente is not None else (None, '')
    if os_obj is None:
        return PrecioConsulta(general, ORIGEN_PARTICULAR)
    reglas = {
        r.plan: r
        for r in ReglaCoberturaConsulta.objects.filter(
            configuracion=config, obra_social=os_obj, activo=True
        )
    }
    regla, origen = None, ORIGEN_PARTICULAR
    if plan and plan in reglas:
        regla, origen = reglas[plan], ORIGEN_REGLA_PLAN
    elif '' in reglas:
        regla, origen = reglas[''], ORIGEN_REGLA_OBRA
    if regla is None:
        return PrecioConsulta(general, ORIGEN_PARTICULAR)
    if regla.no_atiende:
        # Se permite igual como consulta particular, a tarifa particular y sin descuento:
        # no se factura a la obra social (la app lo aclara al paciente).
        return PrecioConsulta(general, ORIGEN_PARTICULAR, cobertura_no_atendida=True)
    # Precio especial mayor al general vigente (o sin general): tarifa particular normal.
    if regla.precio_especial is not None and general is not None and regla.precio_especial <= general:
        return PrecioConsulta(regla.precio_especial, origen)
    return PrecioConsulta(general, ORIGEN_PARTICULAR)


def afiliacion_vigente(paciente):
    """Pública para resolver una sola vez la cobertura en listados."""
    return _afiliacion_vigente(paciente) if paciente is not None else (None, '')


# ----------------------------------------------------------------- condiciones de reserva

def configuracion_de(medico) -> ConfiguracionConsultaOnline | None:
    return ConfiguracionConsultaOnline.objects.filter(medico=medico).first()


# ----------------------------------------------------------------- anticipación (M06c)

def plazo_dias_habiles(config) -> int:
    """Días hábiles completos que exige el médico, nunca menos que el piso (2)."""
    valor = getattr(config, 'anticipacion_minima_dias_habiles', None)
    if isinstance(valor, bool) or not isinstance(valor, int):
        return ANTICIPACION_MIN_DIAS_HABILES
    return min(max(valor, ANTICIPACION_MIN_DIAS_HABILES), ANTICIPACION_MAX_DIAS_HABILES)


def fecha_local(momento: datetime) -> date:
    """Fecha en Buenos Aires del instante (nunca la del dispositivo ni la del servidor)."""
    return momento.astimezone(ZONA_BA).date()


def fechas_minimas_reserva(plazos, ahora: datetime) -> dict[int, date | None]:
    """Primera fecha local de turno para cada plazo, resueltos juntos (un reloj, un bloque)."""
    from .politicas_turno import primeras_fechas_tras_dias_habiles

    return primeras_fechas_tras_dias_habiles(fecha_local(ahora), plazos)


def fecha_minima_reserva(config, ahora: datetime) -> date | None:
    plazo = plazo_dias_habiles(config)
    return fechas_minimas_reserva([plazo], ahora)[plazo]


def cumple_anticipacion(inicio: datetime, fecha_minima: date | None) -> bool:
    """El turno es de la fecha mínima o posterior (en hora de Buenos Aires)."""
    return fecha_minima is not None and fecha_local(inicio) >= fecha_minima


def evaluar_condiciones(
    medico, paciente, inicio: datetime, *, ahora: datetime | None = None,
    config: ConfiguracionConsultaOnline | None = None, fecha_minima: date | None = None,
) -> CondicionesConsulta:
    """Habilitación, día de semana y anticipación mínima en días hábiles (hora Buenos Aires).

    ``config`` / ``fecha_minima``: ya leídas por el llamador (una sola lectura de
    configuración y reloj por solicitud).
    """
    if config is None:
        config = configuracion_de(medico)
    if config is None:
        return CondicionesConsulta(False, MOTIVO_NO_CONFIGURADA)
    if not config.habilitada:
        return CondicionesConsulta(False, MOTIVO_DESHABILITADA)
    if not isinstance(inicio, datetime) or timezone.is_naive(inicio):
        return CondicionesConsulta(False, MOTIVO_FECHA_INVALIDA)
    local = inicio.astimezone(ZONA_BA)
    if local.weekday() not in config.dias_efectivos():
        return CondicionesConsulta(False, MOTIVO_DIA)
    if fecha_minima is None:
        fecha_minima = fecha_minima_reserva(config, ahora or timezone.now())
    if not cumple_anticipacion(inicio, fecha_minima):
        return CondicionesConsulta(False, MOTIVO_ANTICIPACION)
    return CondicionesConsulta(True, '', resolver_precio(config, paciente))


# ----------------------------------------------------------------- secretarías

def sedes_compatibles(medico, secretaria) -> bool:
    """Vacío en cualquiera de los dos = sin restricción (retrocompat); si no, deben cruzarse."""
    from usuarios.sedes import normalize_sedes

    sm = set(normalize_sedes(getattr(medico, 'sedes', None)))
    ss = set(normalize_sedes(getattr(secretaria, 'sedes', None)))
    return not sm or not ss or bool(sm & ss)


def secretaria_elegible(medico, user) -> bool:
    """Usuario activo con rol secretaría institucional (nunca secretaría de laboratorio
    ni por ``is_staff``) y sede compatible con el médico."""
    from usuarios.roles import es_secretaria_institucional, es_secretaria_lab

    return bool(
        user is not None
        and user.is_active
        and es_secretaria_institucional(user)
        and not es_secretaria_lab(user)
        and sedes_compatibles(medico, user)
    )


def secretarias_destinatarias(medico, *, permiso: str | None = None):
    """Asignaciones activas cuyo usuario sigue siendo elegible (revalidado en cada uso).

    ``permiso``: ``'ver_totales'`` o ``'hacer_cierres'`` (apagados por defecto).
    """
    qs = AsignacionSecretariaMedico.objects.select_related('secretaria').filter(medico=medico, activo=True)
    if permiso == 'ver_totales':
        qs = qs.filter(puede_ver_totales=True)
    elif permiso == 'hacer_cierres':
        qs = qs.filter(puede_hacer_cierres=True)
    elif permiso is not None:
        return []
    return [a for a in qs if secretaria_elegible(medico, a.secretaria)]
