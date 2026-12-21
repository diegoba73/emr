"""Reglas de visibilidad clínica LIMS (lectura por vínculo de paciente)."""
from __future__ import annotations

from django.db.models import Q, QuerySet

# Órdenes ya informadas visibles en ficha aunque el médico no sea el solicitante
# (p. ej. historial LabWin / EXTERNO_ICPL sin medico_interno).
ESTADOS_LECTURA_HISTORIAL_MEDICO = ("FINALIZADO", "INFORMADO_PARCIAL")


def q_lectura_lims_medico(
    user,
    *,
    solicitud_path: str = "",
    paciente_id: int | None = None,
) -> Q:
    """
    Órdenes visibles para un médico en lectura:

    - propias (``medico_interno.user`` = usuario), o
    - de pacientes con vínculo clínico (turno, consulta HC o atención), o
    - si se consulta un ``paciente_id`` concreto: también las informadas
      (FINALIZADO / INFORMADO_PARCIAL) de ese paciente (historial en ficha).

    Sin ``paciente_id``, el listado global no incluye el historial de todos
    los pacientes del sistema.
    """
    def field(name: str) -> str:
        return f"{solicitud_path}__{name}" if solicitud_path else name

    own = Q(**{field("medico_interno__user"): user})
    q = own
    try:
        medico = user.medico
    except Exception:
        medico = None

    if medico is not None:
        from archivos_medicos.access import paciente_ids_vinculados_a_medico

        ids = paciente_ids_vinculados_a_medico(medico)
        if ids:
            q = q | Q(**{f"{field('paciente_id')}__in": ids})

    if paciente_id is not None:
        q = q | (
            Q(**{field("paciente_id"): paciente_id})
            & Q(**{f"{field('estado')}__in": ESTADOS_LECTURA_HISTORIAL_MEDICO})
        )

    return q


def filtrar_lectura_lims_medico(
    queryset: QuerySet,
    user,
    *,
    solicitud_path: str = "",
    paciente_id: int | None = None,
) -> QuerySet:
    """Aplica ``q_lectura_lims_medico`` al queryset."""
    return queryset.filter(
        q_lectura_lims_medico(
            user,
            solicitud_path=solicitud_path,
            paciente_id=paciente_id,
        )
    ).distinct()


def filtrar_lectura_micro_medico(
    queryset: QuerySet,
    user,
    *,
    estudio_path: str = "",
) -> QuerySet:
    """Detalle de micro para el médico: sin filtro de vínculo, solo si está informado.

    Misma regla que los resultados de lab clínico
    (``usuario_puede_ver_resultados_lims``): lee siembras, lecturas, aislados,
    antibiogramas e informes de cualquier estudio con informe PRELIMINAR emitido
    o FINAL validado. Lo cargado sin informar no se expone.
    """
    from laboratorio.models_microbiologia import EstudioMicrobiologia, InformeMicrobiologia

    con_informe = InformeMicrobiologia.objects.filter(
        Q(tipo="PRELIMINAR", estado="EMITIDO") | Q(tipo="FINAL", estado="VALIDADO")
    ).values("estudio_id")
    informados = EstudioMicrobiologia.objects.filter(
        Q(estado__in=("VALIDADO", "INFORMADO")) | Q(pk__in=con_informe)
    ).values("pk")
    campo = f"{estudio_path}__in" if estudio_path else "pk__in"
    return queryset.filter(**{campo: informados})



def medico_solicitante_para_actor(
    user,
    *,
    medico_id=None,
    medico_externo_nombre: str = "",
):
    """
    Médico solicitante cuando quien pide es un usuario con rol ``medico``.

    El médico solo puede pedir laboratorio / microbiología **a su nombre**:

    - ``medico_id`` distinto de su ficha (o cualquiera si no tiene ficha) → ``ValidationError``;
    - médico externo (``medico_externo_nombre``) → ``ValidationError``.

    Devuelve ``(es_actor_medico, medico)``:

    - ``(True, ficha)`` para rol médico (``ficha`` puede ser ``None`` si el usuario
      no tiene ficha vinculada: el pedido sigue permitido, sin solicitante interno);
    - ``(False, None)`` para otros roles (lab, bioquímico, admin, secretaría lab,
      superuser): el caller conserva su lógica y puede elegir médico interno o externo.
    """
    from rest_framework.exceptions import ValidationError

    from api.permissions import get_normalized_role

    if user is None or not getattr(user, "is_authenticated", False):
        return False, None
    if getattr(user, "is_superuser", False) or get_normalized_role(user) != "medico":
        return False, None

    from medicos.models import Medico

    medico = Medico.objects.filter(user=user).first()
    if medico_id not in (None, ""):
        try:
            mid = int(medico_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"medico_id": "Médico inexistente."}) from exc
        if medico is None or mid != medico.pk:
            raise ValidationError(
                {"medico_id": "Solo podés pedir a tu nombre (médico del usuario logueado)."}
            )
    if (medico_externo_nombre or "").strip():
        raise ValidationError(
            {
                "medico_externo_nombre": (
                    "Como médico, el pedido queda a tu nombre; no se puede cargar un médico externo."
                )
            }
        )
    return True, medico
