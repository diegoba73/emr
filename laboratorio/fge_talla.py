"""Talla para FGe (CKiD U25): captura en orden LIMS y sugerencia desde signos vitales."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from laboratorio.fge_calculos import (
    as_date,
    edad_anos_a_fecha,
    requiere_talla_para_fge,
    talla_a_metros,
)
from laboratorio.orden_cabecera import fecha_extraccion_dt


class TallaFgeError(Exception):
    def __init__(self, message: str, *, code: str = "talla_fge"):
        super().__init__(message)
        self.code = code


def sugerir_talla_desde_signos(
    paciente_id: int, *, fecha_limite: date | None
) -> dict[str, Any] | None:
    """Última talla de SignosVitales del paciente con fecha ≤ límite (extracción)."""
    from emr.models import SignosVitales

    qs = SignosVitales.objects.filter(
        atencion__paciente_id=paciente_id,
        talla__isnull=False,
    ).order_by("-fecha_registro", "-id")
    for sv in qs[:20]:
        metros = talla_a_metros(_dec(sv.talla), unidad="m")
        if metros is None:
            continue
        fr = as_date(sv.fecha_registro)
        if fecha_limite is not None and fr is not None and fr > fecha_limite:
            continue
        return {
            "talla_m": metros,
            "talla_fecha": fr,
            "talla_fuente": "SIGNOS_VITALES",
            "signos_vitales_id": sv.pk,
        }
    return None


def _dec(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _orden_pide_fge(solicitud) -> bool:
    """True si la orden incluye TFG (FGe) o TFG_U25."""
    from laboratorio.models import ResultadoExamen

    return ResultadoExamen.objects.filter(
        solicitud_id=solicitud.pk,
        tipo_examen__codigo__in=("TFG", "TFG_U25"),
    ).exists()


def contexto_fge_solicitud(solicitud) -> dict[str, Any]:
    """Flags para UI: si hace falta talla, edad a extracción, sugerencia.

    Solo pide talla cuando la orden incluye FGe y la fórmula lo requiere
    (CKiD U25 obligatorio 1–<18). Entre 18–25 ofrece talla opcional para U25.
    """
    from pacientes.models import Paciente

    paciente = None
    if getattr(solicitud, "paciente_id", None):
        paciente = Paciente.objects.filter(pk=solicitud.paciente_id).first()
    fecha_ext = as_date(fecha_extraccion_dt(solicitud)) or timezone.localdate()
    fecha_nac = getattr(paciente, "fecha_nacimiento", None) if paciente else None
    edad = edad_anos_a_fecha(fecha_nac, fecha_ext)
    pide_fge = _orden_pide_fge(solicitud)
    requiere = bool(pide_fge and requiere_talla_para_fge(edad))
    ofrece_ckid = bool(
        pide_fge and edad is not None and Decimal("18") <= edad <= Decimal("25")
    )
    sugerencia = None
    if (requiere or ofrece_ckid) and paciente:
        sugerencia = sugerir_talla_desde_signos(paciente.pk, fecha_limite=fecha_ext)
    return {
        "fge_edad_anos_extraccion": str(edad) if edad is not None else None,
        "fge_requiere_talla": requiere,
        "fge_ofrece_ckid_complementario": ofrece_ckid,
        "talla_m": solicitud.talla_m,
        "talla_fecha": solicitud.talla_fecha,
        "talla_fuente": solicitud.talla_fuente or "",
        "talla_sugerida": sugerencia,
    }


@transaction.atomic
def guardar_talla_solicitud(
    solicitud,
    *,
    talla: Decimal | float | str | None,
    unidad: str | None = "cm",
    talla_fecha: date | None = None,
    fuente: str = "LAB",
    actor=None,
    confirmar_sugerencia: bool = False,
) -> dict[str, Any]:
    """
    Persiste talla en la orden y recalcula FGe en órdenes abiertas (esta solicitud).
    Rechaza talla con fecha posterior a la extracción.
    """
    from laboratorio.calculos_derivados import aplicar_calculos_derivados_solicitud
    from laboratorio.models import SolicitudExamen

    sol = SolicitudExamen.objects.select_for_update().get(pk=solicitud.pk)
    if sol.estado in ("FINALIZADO", "CANCELADO"):
        raise TallaFgeError("No se puede modificar la talla en una orden cerrada o cancelada.")

    fecha_ext = as_date(fecha_extraccion_dt(sol))
    metros = talla_a_metros(_dec(talla), unidad=unidad or "cm")
    if metros is None:
        raise TallaFgeError(
            "Talla inválida. Indicá centímetros (p. ej. 145) o metros (p. ej. 1.45)."
        )

    tf = as_date(talla_fecha) or fecha_ext or timezone.localdate()
    if fecha_ext is not None and tf > fecha_ext:
        raise TallaFgeError(
            "La fecha de la talla no puede ser posterior a la extracción de la muestra."
        )

    fuente_n = (fuente or "LAB").strip().upper()
    if confirmar_sugerencia:
        fuente_n = "SIGNOS_VITALES"
    if fuente_n not in ("LAB", "SIGNOS_VITALES"):
        fuente_n = "LAB"

    sol.talla_m = metros
    sol.talla_fecha = tf
    sol.talla_fuente = fuente_n
    sol.talla_confirmada_por = actor if getattr(actor, "pk", None) else None
    sol.talla_confirmada_en = timezone.now()
    sol.save(
        update_fields=[
            "talla_m",
            "talla_fecha",
            "talla_fuente",
            "talla_confirmada_por",
            "talla_confirmada_en",
        ]
    )
    aplicar_calculos_derivados_solicitud(
        sol, solo_calculados=True, actor=actor, view="fge_talla"
    )
    sol.refresh_from_db()
    return contexto_fge_solicitud(sol)
