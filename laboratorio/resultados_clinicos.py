"""
B4.1 — Resultados clínicos estructurados: unidades, rangos, críticos y snapshots.

Reglas básicas (sin edad/sexo ni Westgard):
- ``valor_obtenido`` sigue siendo el valor principal compatible (pendiente si vacío).
- ``valor_numerico`` opcional para interpretación estructurada.
- Snapshots copian referencia del catálogo al momento de la carga; si después se edita el
  catálogo se refrescan solo en resultados sin validar.
- ``es_patologico`` / ``es_critico`` se calculan si hay datos suficientes; si no, respeta payload explícito.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from laboratorio.entrada_resultados import (
    aplicar_valor_ticket_si_corresponde,
    quantize_valor_numerico,
)
from laboratorio.interpretacion_catalogo import (
    snapshot_campos_detalle,
    snapshot_tabla_interpretacion,
)
from laboratorio.sysmex_hemograma import get_sysmex_unidad


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return quantize_valor_numerico(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"Valor numérico inválido: {value!r}")


def calcular_es_patologico(
    valor_numerico: Decimal | None,
    rango_min: Decimal | None,
    rango_max: Decimal | None,
) -> bool | None:
    """Fuera de rango estructurado. None si no hay datos para calcular."""
    if valor_numerico is None:
        return None
    if rango_min is None and rango_max is None:
        return None
    if rango_min is not None and valor_numerico < rango_min:
        return True
    if rango_max is not None and valor_numerico > rango_max:
        return True
    if rango_min is not None or rango_max is not None:
        return False
    return None


def calcular_es_critico(
    valor_numerico: Decimal | None,
    critico_min: Decimal | None,
    critico_max: Decimal | None,
) -> bool | None:
    """Fuera de umbral crítico. None si no hay umbrales para calcular."""
    if valor_numerico is None:
        return None
    if critico_min is None and critico_max is None:
        return None
    if critico_min is not None and valor_numerico <= critico_min:
        return True
    if critico_max is not None and valor_numerico >= critico_max:
        return True
    return False


def _rango_referencia_snapshot_texto(tipo_examen) -> str:
    texto = (tipo_examen.rango_referencia_texto or "").strip()
    if texto:
        return texto
    parts = []
    if tipo_examen.rango_min is not None:
        parts.append(str(tipo_examen.rango_min))
    if tipo_examen.rango_max is not None:
        if parts:
            parts.append("-")
        parts.append(str(tipo_examen.rango_max))
    unidad = (tipo_examen.unidad_default or "").strip()
    base = "".join(parts) if parts else ""
    if base and unidad:
        return f"{base} {unidad}"
    return base


def aplicar_snapshots_desde_tipo_examen(resultado, tipo_examen) -> None:
    """Copia unidad/rangos/críticos/detalle del catálogo al resultado (momento de carga)."""
    resultado.rango_referencia_snapshot = _rango_referencia_snapshot_texto(tipo_examen)
    resultado.rango_min_snapshot = tipo_examen.rango_min
    resultado.rango_max_snapshot = tipo_examen.rango_max
    resultado.valor_critico_min_snapshot = tipo_examen.valor_critico_min
    resultado.valor_critico_max_snapshot = tipo_examen.valor_critico_max
    resultado.campos_detalle_snapshot = snapshot_campos_detalle(tipo_examen)
    resultado.tabla_interpretacion_snapshot = snapshot_tabla_interpretacion(
        tipo_examen
    )


def aplicar_carga_estructurada(resultado, tipo_examen, item: dict[str, Any]) -> dict[str, Any]:
    """
    Aplica campos estructurados desde un ítem de ``cargar-resultados``.

    Retorna metadata de auditoría con valores anterior/nuevo (sin PHI).
    """
    valor_anterior = (resultado.valor_obtenido or "").strip()
    valor_numerico_anterior = resultado.valor_numerico
    audit: dict[str, Any] = {
        "tipo_examen_id": tipo_examen.pk,
        "valor_anterior_presente": bool(valor_anterior),
        "valor_nuevo_presente": None,
        "valor_numerico_anterior_presente": valor_numerico_anterior is not None,
        "valor_numerico_nuevo_presente": None,
        "es_patologico_anterior": resultado.es_patologico,
        "es_patologico_nuevo": None,
        "es_critico_anterior": resultado.es_critico,
        "es_critico_nuevo": None,
    }

    ticket_aplicado = aplicar_valor_ticket_si_corresponde(resultado, tipo_examen, item)

    if ticket_aplicado:
        valor_informe = item.get("valor_obtenido") or item.get("valor")
        if valor_informe is not None:
            resultado.valor_obtenido = str(valor_informe)
        vn_raw = item.get("valor_numerico")
        if vn_raw is not None and vn_raw != "":
            resultado.valor_numerico = _to_decimal(vn_raw)
        valor_numerico = resultado.valor_numerico
    else:
        from laboratorio.creatinuria_dilucion import aplicar_dilucion_creatinuria_en_item

        aplicar_dilucion_creatinuria_en_item(
            tipo_examen, item, getattr(resultado, "solicitud", None)
        )

        valor_texto = item.get("valor")
        if valor_texto is None:
            valor_texto = item.get("valor_obtenido")
        if valor_texto is not None:
            resultado.valor_obtenido = str(valor_texto)

        valor_numerico_raw = item.get("valor_numerico")
        valor_numerico: Decimal | None = None
        if valor_numerico_raw is not None and valor_numerico_raw != "":
            valor_numerico = _to_decimal(valor_numerico_raw)
            resultado.valor_numerico = valor_numerico
            if not (resultado.valor_obtenido or "").strip():
                resultado.valor_obtenido = str(valor_numerico)
        elif "valor_numerico" in item and valor_numerico_raw in (None, ""):
            resultado.valor_numerico = None
            valor_numerico = None
        elif valor_texto is not None and str(valor_texto).strip() != valor_anterior:
            # El payload histórico puede corregir solo el texto. El número
            # anterior ya no representa ese resultado ni debe alimentar derivados.
            resultado.valor_numerico = None

        # Inferir número desde "<0.1" / ">20" si quedó vacío (FE viejo o solo texto).
        # No toca "Positivo"/texto libre; no reescribe filas que no pasan por carga.
        if resultado.valor_numerico is None:
            from laboratorio.valor_operador import parse_valor_con_operador

            parsed = parse_valor_con_operador(resultado.valor_obtenido)
            if parsed.operador is not None and parsed.numero is not None:
                resultado.valor_numerico = quantize_valor_numerico(parsed.numero)

        valor_numerico = resultado.valor_numerico

    unidad_payload = item.get("unidad")
    if unidad_payload is not None and str(unidad_payload).strip():
        resultado.unidad = str(unidad_payload).strip()
    elif not (resultado.unidad or "").strip():
        codigo = getattr(tipo_examen, "codigo", None) or ""
        sysmex_u = get_sysmex_unidad(codigo)
        if sysmex_u:
            resultado.unidad = sysmex_u
        elif (tipo_examen.unidad_default or "").strip():
            resultado.unidad = tipo_examen.unidad_default.strip()

    aplicar_snapshots_desde_tipo_examen(resultado, tipo_examen)

    rango_min = resultado.rango_min_snapshot
    rango_max = resultado.rango_max_snapshot
    crit_min = resultado.valor_critico_min_snapshot
    crit_max = resultado.valor_critico_max_snapshot

    pat_calc = calcular_es_patologico(valor_numerico, rango_min, rango_max)
    crit_calc = calcular_es_critico(valor_numerico, crit_min, crit_max)

    if pat_calc is not None:
        resultado.es_patologico = pat_calc
    else:
        resultado.es_patologico = bool(item.get("es_patologico", False))

    if crit_calc is not None:
        resultado.es_critico = crit_calc
    else:
        resultado.es_critico = bool(item.get("es_critico", False))

    if item.get("observaciones"):
        resultado.observaciones = item["observaciones"]

    audit["valor_nuevo_presente"] = bool((resultado.valor_obtenido or "").strip())
    audit["valor_numerico_nuevo_presente"] = resultado.valor_numerico is not None
    audit["es_patologico_nuevo"] = resultado.es_patologico
    audit["es_critico_nuevo"] = resultado.es_critico
    return audit


CAMPOS_REFERENCIA_TIPO_EXAMEN = (
    "rango_referencia_texto",
    "rango_min",
    "rango_max",
    "valor_critico_min",
    "valor_critico_max",
    "campos_detalle",
    "tabla_interpretacion",
)

_CAMPOS_SNAPSHOT_RESULTADO = (
    "rango_referencia_snapshot",
    "rango_min_snapshot",
    "rango_max_snapshot",
    "valor_critico_min_snapshot",
    "valor_critico_max_snapshot",
    "campos_detalle_snapshot",
    "tabla_interpretacion_snapshot",
    "es_patologico",
    "es_critico",
)


def referencias_tipo_examen_cambiaron(before: dict[str, Any], tipo_examen) -> bool:
    """True si cambió algún campo del catálogo que se copia al resultado."""
    for campo in CAMPOS_REFERENCIA_TIPO_EXAMEN:
        if before.get(campo) != getattr(tipo_examen, campo, None):
            return True
    return False


def _unidad_compatible(resultado, tipo_examen) -> bool:
    """False si el resultado se cargó en otra unidad que la vigente del catálogo."""
    def norm(u) -> str:
        return "".join((u or "").split()).lower()

    unidad = norm(resultado.unidad)
    if not unidad:
        return True
    vigentes = {norm(tipo_examen.unidad_default), norm(get_sysmex_unidad(tipo_examen.codigo))}
    vigentes.discard("")
    return not vigentes or unidad in vigentes


def _recalcular_bandera(actual: bool, antes: bool | None, ahora: bool | None) -> bool:
    """Bandera con el rango nuevo; sin rango nuevo se quita solo si la había puesto el anterior."""
    if ahora is not None:
        return ahora
    return False if antes is not None else actual


def refrescar_snapshots_resultados_no_validados(tipo_examen) -> int:
    """
    Re-copia rangos/críticos/detalle del catálogo a los resultados con valor
    cargado que todavía no fueron validados, y recalcula fuera de rango/crítico.

    Los resultados validados (o de órdenes finalizadas/canceladas) conservan el
    rango con el que se informaron. Los resultados sin valor no tienen snapshot
    y ya muestran el catálogo vigente. Los cargados en otra unidad tampoco se
    tocan: su valor no es comparable con el rango nuevo (no hay conversión).

    Retorna la cantidad de resultados actualizados.
    """
    from laboratorio.models import ResultadoExamen

    actualizados = []
    with transaction.atomic():
        # Bloqueados hasta guardar: una carga o validación simultánea no se pisa.
        qs = (
            ResultadoExamen.objects.select_for_update(of=("self",))
            .filter(
                tipo_examen=tipo_examen,
                validado_por__isnull=True,
                fecha_validacion__isnull=True,
            )
            .exclude(valor_obtenido="")
            .exclude(solicitud__estado__in=("FINALIZADO", "CANCELADO"))
            .order_by("pk")
        )
        for resultado in qs:
            if not _unidad_compatible(resultado, tipo_examen):
                continue
            pat_antes, crit_antes = _banderas_calculadas(resultado)
            aplicar_snapshots_desde_tipo_examen(resultado, tipo_examen)
            pat, crit = _banderas_calculadas(resultado)
            resultado.es_patologico = _recalcular_bandera(resultado.es_patologico, pat_antes, pat)
            resultado.es_critico = _recalcular_bandera(resultado.es_critico, crit_antes, crit)
            actualizados.append(resultado)
        if actualizados:
            ResultadoExamen.objects.bulk_update(
                actualizados, list(_CAMPOS_SNAPSHOT_RESULTADO), batch_size=500
            )
    return len(actualizados)


def _banderas_calculadas(resultado) -> tuple[bool | None, bool | None]:
    """(fuera de rango, crítico) según los snapshots actuales del resultado."""
    return (
        calcular_es_patologico(
            resultado.valor_numerico, resultado.rango_min_snapshot, resultado.rango_max_snapshot
        ),
        calcular_es_critico(
            resultado.valor_numerico,
            resultado.valor_critico_min_snapshot,
            resultado.valor_critico_max_snapshot,
        ),
    )
