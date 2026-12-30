"""Servicio de inventario LIMS (FEFO, alertas, egresos)."""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Min, Q, Sum
from django.utils import timezone

from laboratorio.models_inventario import (
    DEMORA_DIAS_DEFAULT,
    SEGURIDAD_DIAS_DEFAULT,
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
    normalizar_proveedor,
    proveedor_display,
)

logger = logging.getLogger(__name__)

# Al reponer se cubre al menos este horizonte (o demora + seguridad, si es mayor).
DIAS_COBERTURA_MIN = 30
# Ventana del promedio de consumo y aviso de vencimiento próximo.
DIAS_VENTANA_CONSUMO = 30
DIAS_AVISO_VENCIMIENTO = 30


def _strict() -> bool:
    return bool(getattr(settings, "LAB_INVENTARIO_STRICT", False))


def normalizar_unidad(unidad) -> str:
    return (unidad or "").strip().lower()


def filtro_no_vencido(hoy: date | None = None) -> Q:
    """Lote utilizable: sin vencimiento o que vence hoy o después (fecha local)."""
    hoy = hoy or timezone.localdate()
    return Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=hoy)


def lote_vencido(lote: LoteInsumo, hoy: date | None = None) -> bool:
    hoy = hoy or timezone.localdate()
    return lote.fecha_vencimiento is not None and lote.fecha_vencimiento < hoy


def lotes_utiles(insumo_id: int, hoy: date | None = None):
    """Lotes que cuentan para stock y egresos: activos y no vencidos."""
    return LoteInsumo.objects.filter(insumo_id=insumo_id, activo=True).filter(
        filtro_no_vencido(hoy)
    )


def stock_insumo(insumo: InsumoLab) -> int:
    """Envases útiles (los lotes vencidos o inactivos no cuentan)."""
    return lotes_utiles(insumo.pk).aggregate(t=Sum("cantidad"))["t"] or 0


def stock_vencido_insumo(insumo: InsumoLab) -> int:
    """Envases en lotes activos ya vencidos: se ven y alertan, pero no son stock."""
    hoy = timezone.localdate()
    return (
        LoteInsumo.objects.filter(
            insumo_id=insumo.pk, activo=True, fecha_vencimiento__lt=hoy
        ).aggregate(t=Sum("cantidad"))["t"]
        or 0
    )


def determinaciones_disponibles_lote(lote: LoteInsumo, por_envase: int) -> int:
    """Determinaciones que quedan en el lote, descontando lo usado del envase abierto."""
    # El tope cubre un rendimiento corregido a la baja: el envase abierto queda agotado
    # sin restarle a los cerrados.
    usadas = min(lote.determinaciones_usadas, por_envase)
    return max(0, lote.cantidad * por_envase - usadas)


def determinaciones_disponibles(insumo: InsumoLab) -> int | None:
    """Total en lotes útiles; None si el producto no se cuenta por determinaciones."""
    por_envase = insumo.determinaciones_por_envase
    if not por_envase:
        return None
    return sum(
        determinaciones_disponibles_lote(lote, por_envase) for lote in lotes_utiles(insumo.pk)
    )


ORDEN_FEFO = (F("fecha_vencimiento").asc(nulls_last=True), "id")


def rendimiento_vigente(insumo_id: int) -> int | None:
    """Det. / envase confirmado en BD (no el de una instancia leída antes de bloquear)."""
    return (
        InsumoLab.objects.filter(pk=insumo_id)
        .values_list("determinaciones_por_envase", flat=True)
        .first()
    ) or None


def bloquear_lotes_insumo(insumo_id: int) -> list[LoteInsumo]:
    """Bloquea los lotes del insumo en orden FEFO (el mismo que usan los egresos)."""
    return list(
        LoteInsumo.objects.select_for_update().filter(insumo_id=insumo_id).order_by(*ORDEN_FEFO)
    )


def lotes_incompatibles_con_rendimiento(insumo_id: int, por_envase: int | None):
    """Lotes cuyo envase abierto no encaja con el rendimiento propuesto.

    Sin rendimiento, cualquier uso del envase abierto quedaría huérfano; con rendimiento,
    lo usado tiene que ser menor que lo que rinde el envase.
    """
    qs = LoteInsumo.objects.filter(insumo_id=insumo_id, determinaciones_usadas__gt=0)
    if por_envase:
        qs = qs.filter(determinaciones_usadas__gte=por_envase)
    return list(qs.order_by(*ORDEN_FEFO))


def _unidades_a_egresar(cantidad: Decimal | int | float) -> int:
    """Stock es entero: redondeo hacia arriba de la receta (mín. 1 si > 0)."""
    d = Decimal(str(cantidad))
    if d <= 0:
        return 0
    return max(1, int(math.ceil(float(d))))


@transaction.atomic
def registrar_ingreso(
    *,
    lote: LoteInsumo,
    cantidad: int,
    user=None,
    motivo: str = "",
) -> MovimientoStock:
    if cantidad <= 0:
        raise ValidationError("La cantidad debe ser positiva.")
    LoteInsumo.objects.filter(pk=lote.pk).update(cantidad=F("cantidad") + cantidad)
    lote.refresh_from_db()
    return MovimientoStock.objects.create(
        tipo=MovimientoStock.Tipo.INGRESO,
        lote=lote,
        cantidad=cantidad,
        motivo=motivo or "Ingreso de stock",
        usuario=user,
    )


@transaction.atomic
def _egresar_de_insumo(
    insumo: InsumoLab,
    cantidad: int,
    *,
    user=None,
    motivo: str = "",
    muestra_id: int | None = None,
    siembra_id: int | None = None,
    resultado_id: int | None = None,
) -> dict[str, Any]:
    """Resta `cantidad` por FEFO: determinaciones si el insumo las define, si no unidades."""
    if cantidad <= 0:
        return {"ok": True, "movimientos": [], "warning": None}

    # FEFO solo sobre lotes útiles: un lote vencido (fecha < hoy) no se consume.
    lotes = list(
        LoteInsumo.objects.select_for_update()
        .filter(insumo=insumo, activo=True, cantidad__gt=0)
        .filter(filtro_no_vencido())
        .order_by(*ORDEN_FEFO)
    )
    # Rendimiento leído con los lotes ya bloqueados: un cambio de rendimiento concurrente
    # bloquea los mismos lotes antes de validar, así que acá se ve el valor confirmado.
    por_envase = rendimiento_vigente(insumo.pk)

    def disponible_en(lote: LoteInsumo) -> int:
        if por_envase:
            return determinaciones_disponibles_lote(lote, por_envase)
        return lote.cantidad

    disponible = sum(disponible_en(l) for l in lotes)
    if disponible < cantidad:
        msg = (
            f"Stock insuficiente de {insumo.codigo}: hay {disponible}, se requieren {cantidad}"
            f"{' determinaciones' if por_envase else ''}."
        )
        if _strict():
            raise ValidationError(msg)
        logger.warning("inventario soft: %s", msg)
        return {"ok": False, "movimientos": [], "warning": msg}

    restante = cantidad
    movimientos: list[MovimientoStock] = []
    for lote in lotes:
        if restante <= 0:
            break
        en_lote = disponible_en(lote)
        take = min(en_lote, restante)
        if take <= 0:
            continue
        if por_envase:
            quedan = en_lote - take
            lote.cantidad = math.ceil(quedan / por_envase)
            lote.determinaciones_usadas = lote.cantidad * por_envase - quedan
        else:
            lote.cantidad -= take
        lote.save(update_fields=["cantidad", "determinaciones_usadas", "updated_at"])
        mov = MovimientoStock.objects.create(
            tipo=MovimientoStock.Tipo.EGRESO,
            lote=lote,
            cantidad=take,
            en_determinaciones=bool(por_envase),
            motivo=motivo or "Egreso operativo",
            usuario=user,
            muestra_id=muestra_id,
            siembra_id=siembra_id,
            resultado_id=resultado_id,
        )
        movimientos.append(mov)
        restante -= take
    return {"ok": True, "movimientos": movimientos, "warning": None}


def egresar_por_contenedor(
    tipo_contenedor_id: int,
    cantidad: int = 1,
    *,
    user=None,
    muestra_id: int | None = None,
    motivo: str = "Egreso por toma/recepción de muestra",
) -> dict[str, Any]:
    insumo = (
        InsumoLab.objects.filter(
            tipo_contenedor_id=tipo_contenedor_id,
            activo=True,
            tipo=InsumoLab.Tipo.TUBO,
        )
        .order_by("id")
        .first()
    )
    if not insumo:
        return {"ok": True, "movimientos": [], "warning": None}
    return _egresar_de_insumo(
        insumo,
        cantidad,
        user=user,
        motivo=motivo,
        muestra_id=muestra_id,
    )


def egresar_medio(
    medio_id: int,
    cantidad: int = 1,
    *,
    user=None,
    siembra_id: int | None = None,
    motivo: str = "Egreso por siembra microbiológica",
) -> dict[str, Any]:
    insumo = (
        InsumoLab.objects.filter(
            medio_cultivo_id=medio_id,
            activo=True,
            tipo=InsumoLab.Tipo.MEDIO,
        )
        .order_by("id")
        .first()
    )
    if not insumo:
        return {"ok": True, "movimientos": [], "warning": None}
    return _egresar_de_insumo(
        insumo,
        cantidad,
        user=user,
        motivo=motivo,
        siembra_id=siembra_id,
    )


def egresar_por_resultado(resultado, *, user=None) -> dict[str, Any]:
    """Descuenta recetas activas del tipo_examen (FEFO). Soft si falta stock.

    Idempotente: no vuelve a egresar el mismo (resultado_id, insumo).
    """
    tipo_examen_id = getattr(resultado, "tipo_examen_id", None)
    resultado_id = getattr(resultado, "pk", None)
    if not tipo_examen_id or not resultado_id:
        return {"ok": True, "movimientos": [], "warnings": [], "skipped": True}

    recetas = list(
        ConsumoInsumoExamen.objects.filter(
            tipo_examen_id=tipo_examen_id,
            activo=True,
            insumo__activo=True,
        ).select_related("insumo")
    )
    if not recetas:
        return {"ok": True, "movimientos": [], "warnings": [], "skipped": True}

    movimientos: list[MovimientoStock] = []
    warnings: list[str] = []
    codigo_ex = getattr(getattr(resultado, "tipo_examen", None), "codigo", None) or tipo_examen_id

    for receta in recetas:
        ya = MovimientoStock.objects.filter(
            tipo=MovimientoStock.Tipo.EGRESO,
            resultado_id=resultado_id,
            lote__insumo_id=receta.insumo_id,
        ).exists()
        if ya:
            continue
        qty = _unidades_a_egresar(receta.cantidad_por_determinacion)
        if qty <= 0:
            continue
        motivo = f"Consumo determinación {codigo_ex}"
        if receta.rol:
            motivo = f"{motivo} ({receta.rol})"
        result = _egresar_de_insumo(
            receta.insumo,
            qty,
            user=user,
            motivo=motivo,
            resultado_id=resultado_id,
        )
        movimientos.extend(result.get("movimientos") or [])
        if result.get("warning"):
            warnings.append(result["warning"])

    return {
        "ok": not warnings,
        "movimientos": movimientos,
        "warnings": warnings,
        "skipped": False,
    }


def cuando(fecha: date, hoy: date) -> str:
    """'hoy', 'mañana' o 'el dd/mm' (fecha local)."""
    dias = (fecha - hoy).days
    if dias == 0:
        return "hoy"
    if dias == 1:
        return "mañana"
    return f"el {fecha:%d/%m}"


def _inicio_dia_local(dia: date) -> datetime:
    return timezone.make_aware(datetime.combine(dia, time.min))


def _ceil_fraccion(x: Fraction) -> int:
    return -((-x.numerator) // x.denominator)


def proyectar_lotes(
    lotes: list[tuple[int, date | None]], diario: Fraction | None, hoy: date
) -> list[dict[str, Any]]:
    """Cuánto de cada lote útil se llega a consumir antes de vencer (FEFO).

    `lotes`: (disponible en unidad de consumo, vencimiento). Se recorren por vencimiento
    (sin fecha al final, nunca vencen). Un lote que vence el día F se usa hasta F inclusive:
    lo consumible es la demanda acumulada hasta F menos lo que ya cubrieron los lotes
    anteriores, así la capacidad no se reutiliza entre lotes (lotes con la misma fecha la
    comparten). El resto es merma. Sin redondeo por lote: fracciones exactas.
    """
    ritmo = diario or Fraction(0)
    orden = sorted(lotes, key=lambda l: (l[1] is None, l[1] or date.max))
    consumido = Fraction(0)
    out = []
    for disp, fecha in orden:
        disp = Fraction(max(0, disp))
        if fecha is None:
            usable = disp
        else:
            limite = ritmo * ((fecha - hoy).days + 1)
            usable = max(Fraction(0), min(disp, limite - consumido))
        consumido += usable
        out.append({"fecha": fecha, "disponible": disp, "usable": usable, "merma": disp - usable})
    return out


def _merma_en(proyeccion, hoy: date, dias: int) -> Fraction:
    """Merma de los lotes que vencen dentro de los próximos `dias` (hoy = día 1)."""
    return sum(
        (p["merma"] for p in proyeccion if p["fecha"] is not None and (p["fecha"] - hoy).days < dias),
        Fraction(0),
    )


def _envases_en_riesgo(proyeccion, hoy: date, dias: int, por_unidad: int) -> int:
    """Envases (o unidades sueltas) que se pierden por vencer dentro de `dias`.

    El mínimo cuenta envases físicos, incluido el abierto: de cada lote con merma se
    cuenta su merma exacta ÷ rendimiento redondeada hacia arriba (lo que queda del abierto
    es un envase entero). Sin consumo la merma es todo el lote: cuenta todos sus envases.
    La demanda sigue en fracciones (`proyectar_lotes`); esto solo afecta al mínimo.
    """
    return sum(
        _ceil_fraccion(p["merma"] / por_unidad)
        for p in proyeccion
        if p["merma"] > 0 and p["fecha"] is not None and (p["fecha"] - hoy).days < dias
    )


def _fecha_mas_dias(hoy: date, dias: int) -> date | None:
    """hoy + dias, o None si se sale del rango de fechas (autonomías enormes)."""
    if dias > (date.max - hoy).days:
        return None
    return hoy + timedelta(days=dias)


def evaluar_reposicion(
    *,
    stock_util: int,
    disponible: int,
    por_envase: int | None,
    stock_min: int,
    consumo_30d: int,
    dias_consumo: int | None,
    pendiente: int,
    demora_dias: int,
    seguridad_dias: int,
    lotes: list[tuple[int, date | None]] | None = None,
    hoy: date | None = None,
) -> dict[str, Any]:
    """Decide si reponer y cuánto (en envases / unidades de compra).

    - `disponible`: lo útil HOY en la unidad de consumo (determinaciones si hay rendimiento,
      incluido lo que queda del envase abierto; si no, unidades de stock). No cambia por la
      proyección: el lote que vence hoy sigue sirviendo hoy.
    - `lotes`: los lotes útiles (disponible en unidad de consumo, vencimiento) para proyectar
      vencimientos. Sin `lotes` se toma `disponible` como un lote sin vencimiento.
    - `consumo_30d` / `dias_consumo`: egresos de los últimos 30 días en esa unidad y días
      contados desde el primer egreso registrado en ella (1..30). `dias_consumo` None =
      sin historial: no hay estimación de consumo (lo que vence se pierde entero).

    Para comprar se proyecta qué parte de cada lote se va a perder por vencimiento. Se repone
    si hoy está bajo el mínimo, si la autonomía proyectada no supera demora + seguridad, si
    está agotado con consumo, o si por lo que vence dentro de ese plazo el stock queda debajo
    del mínimo. El objetivo cubre al menos 30 días desde hoy (o el plazo, si es mayor),
    contando las mermas de ese horizonte, y nunca queda debajo del mínimo; se restan los
    pendientes una vez y se redondea hacia arriba en envases. Aritmética entera/racional.
    """
    hoy = hoy or timezone.localdate()
    plazo = demora_dias + seguridad_dias
    objetivo_dias = max(DIAS_COBERTURA_MIN, plazo)
    con_estimacion = dias_consumo is not None
    diario = Fraction(consumo_30d, dias_consumo) if con_estimacion else None
    por_unidad = por_envase or 1
    proyeccion = proyectar_lotes(lotes if lotes is not None else [(disponible, None)], diario, hoy)
    usable_total = sum((p["usable"] for p in proyeccion), Fraction(0))
    autonomia = usable_total / diario if diario else None
    merma_demora = _merma_en(proyeccion, hoy, demora_dias)
    merma_plazo = _merma_en(proyeccion, hoy, plazo)
    merma_objetivo = _merma_en(proyeccion, hoy, objetivo_dias)
    merma_aviso = _merma_en(proyeccion, hoy, DIAS_AVISO_VENCIMIENTO)
    # Envases que se pierden por vencer (cada lote con merma cuenta su abierto entero).
    envases_demora = _envases_en_riesgo(proyeccion, hoy, demora_dias, por_unidad)
    envases_plazo = _envases_en_riesgo(proyeccion, hoy, plazo, por_unidad)
    envases_objetivo = _envases_en_riesgo(proyeccion, hoy, objetivo_dias, por_unidad)
    stock_proyectado_plazo = stock_util - envases_plazo

    bajo_minimo = stock_util < stock_min
    agotado = disponible <= 0
    agotado_con_demanda = agotado and consumo_30d > 0
    por_autonomia = autonomia is not None and autonomia <= plazo
    vence_bajo_minimo = merma_plazo > 0 and stock_proyectado_plazo < stock_min
    necesita = bajo_minimo or por_autonomia or agotado_con_demanda or vence_bajo_minimo

    sugerido = 0
    if necesita:
        # Mínimo en envases, descontando lo que vence sin usarse dentro del objetivo.
        falta_min = stock_min - stock_util + envases_objetivo
        falta_consumo = 0
        if diario:
            # Lo aprovechable dentro del objetivo: lo que vence antes solo cuenta lo usable.
            efectivo = sum(
                (
                    p["usable"]
                    if p["fecha"] is not None and (p["fecha"] - hoy).days < objetivo_dias
                    else p["disponible"]
                    for p in proyeccion
                ),
                Fraction(0),
            )
            faltante = diario * objetivo_dias - efectivo
            if faltante > 0:
                falta_consumo = _ceil_fraccion(faltante / por_unidad)
        # Mínimo y demanda no se suman: manda el mayor. Sin faltante no se inventa un pedido.
        sugerido = max(0, max(falta_min, falta_consumo) - pendiente)

    # Primer lote dentro del plazo que se pierde (en parte) por vencer sin usarse.
    primera_merma_plazo = next(
        (
            p["fecha"]
            for p in proyeccion
            if p["merma"] > 0 and p["fecha"] is not None and (p["fecha"] - hoy).days < plazo
        ),
        None,
    )
    critico = (
        agotado
        or (autonomia is not None and autonomia <= demora_dias)
        or (merma_demora > 0 and stock_util - envases_demora < stock_min)
    )
    if not necesita:
        if merma_aviso > 0:
            # No se anticipa la compra, pero no se muestra verde: algo se va a perder.
            nivel, texto = "AVISO", "Vigilar vencimiento"
        elif agotado:
            nivel, texto = "OK", "Sin stock · sin consumo ni mínimo"
        else:
            nivel = "OK"
            texto = "OK" if con_estimacion else "OK · sin historial de consumo"
    elif sugerido == 0 and pendiente > 0:
        nivel, texto = "EN_CURSO", "Pedido en curso"
    elif sugerido == 0:
        # Autonomía justo en el plazo, pero alcanza para el objetivo: aviso sin pedido.
        nivel, texto = "REPONER", "Al límite · alcanza para el objetivo"
    elif critico:
        if agotado:
            texto = "Agotado · pedir ya"
        elif primera_merma_plazo is not None:
            texto = f"Vence {cuando(primera_merma_plazo, hoy)} · pedir ya"
        else:
            texto = "Pedir ya"
        nivel = "CRITICO"
    elif primera_merma_plazo is not None:
        nivel, texto = "REPONER", f"Vence {cuando(primera_merma_plazo, hoy)} · reponer"
    else:
        nivel, texto = "REPONER", "Reponer"

    # Último día con stock según la proyección (hoy si no llega a mañana).
    agota_fecha = None
    if autonomia is not None and autonomia > 0:
        # Fuera de rango (p. ej. 3 millones de días) queda None; la autonomía numérica sigue.
        agota_fecha = _fecha_mas_dias(hoy, _ceil_fraccion(autonomia) - 1)

    # Autonomía con un decimal, redondeada hacia el lado de la decisión: si dispara nunca se
    # muestra mayor que el plazo y si no dispara nunca igual o menor (14,05 → 14,1, no "14").
    autonomia_mostrada = None
    if autonomia is not None:
        decimos = autonomia * 10
        decimos = math.floor(decimos) if por_autonomia else math.ceil(decimos)
        autonomia_mostrada = decimos / 10

    return {
        "plazo_reposicion_dias": plazo,
        "objetivo_dias": objetivo_dias,
        "con_estimacion": con_estimacion,
        "consumo_diario": round(float(diario), 2) if diario is not None else None,
        "autonomia_dias": autonomia_mostrada,
        # Días enteros (hacia abajo), contrato previo de `dias_restantes_stock`.
        "autonomia_dias_enteros": math.floor(autonomia) if autonomia is not None else None,
        "agota_fecha": agota_fecha.isoformat() if agota_fecha else None,
        "bajo_minimo": bajo_minimo,
        "agotado": agotado,
        "agotado_con_demanda": agotado_con_demanda,
        "por_autonomia": por_autonomia,
        "vence_bajo_minimo": vence_bajo_minimo,
        "stock_proyectado_plazo": round(float(stock_proyectado_plazo), 2),
        "merma_vencimiento_plazo": round(float(merma_plazo), 2),
        "merma_vencimiento": round(float(merma_objetivo), 2),
        "merma_vencimiento_aviso": round(float(merma_aviso), 2),
        "necesita_reposicion": necesita,
        "cantidad_sugerida": sugerido,
        "nivel": nivel,
        "estado_texto": texto,
    }


def _motivos(producto: dict[str, Any]) -> list[str]:
    unidad = producto["unidad"] or "u"
    motivos: list[str] = []
    if producto["agotado_con_demanda"]:
        motivos.append("Agotado con consumo registrado")
    elif producto["agotado"] and producto["bajo_minimo"]:
        motivos.append("Agotado")
    if producto["bajo_minimo"]:
        motivos.append(
            f"Bajo mínimo: {producto['stock_actual']} de {producto['stock_min']} {unidad}"
        )
    hoy = date.fromisoformat(producto["hoy"])
    unidad_consumo = producto["unidad_consumo"]
    if producto["por_autonomia"] and not producto["agotado"]:
        hasta = producto["agota_fecha"]
        hasta_txt = f" (alcanza hasta {cuando(date.fromisoformat(hasta), hoy)})" if hasta else ""
        motivos.append(
            f"Autonomía {_dias_txt(producto['autonomia_dias'])}{hasta_txt} ≤ demora "
            f"{producto['demora_dias']} d + seguridad {producto['seguridad_dias']} d"
        )
    if producto["vence_bajo_minimo"]:
        motivos.append(
            f"Por vencimiento quedarían {producto['stock_proyectado_plazo']:g} de mínimo "
            f"{producto['stock_min']} {unidad} dentro del plazo"
        )
    if not producto["con_estimacion"]:
        motivos.append("Sin historial de consumo: se respeta el mínimo")
    if producto["pendiente"]:
        motivos.append(f"Pedido pendiente: {producto['pendiente']} {unidad}")
    if producto["stock_vencido"]:
        motivos.append(f"Vencido (no cuenta): {producto['stock_vencido']} {unidad}")
    if producto["proximo_vencimiento"]:
        fecha = date.fromisoformat(producto["proximo_vencimiento"])
        texto = f"Vence {cuando(fecha, hoy)}"
        if producto["proximo_vencimiento_lote"]:
            texto += f": lote {producto['proximo_vencimiento_lote']}"
        merma = producto["merma_vencimiento_aviso"]
        texto += (
            f" · en 30 d se perderían ~{merma:g} {unidad_consumo} sin usar"
            if merma
            else " · se usa a tiempo"
        )
        motivos.append(texto)
    return motivos


def _dias_txt(dias) -> str:
    """Autonomía legible: nunca «0 d» para lo que todavía alcanza hoy."""
    if dias is None:
        return "—"
    if dias < 1:
        return "menos de 1 d"
    return f"{dias:g} d"


def incompatibilidad_linea_pedido(linea, insumo, proveedor_clave: str) -> str | None:
    """Motivo por el que una línea pendiente ya no es la presentación vigente del producto.

    Si cambió el proveedor, el tipo, la unidad o las determinaciones por envase, lo pedido
    no equivale a lo que hoy se cuenta: no reduce la sugerencia ni se puede recibir.
    """
    if normalizar_proveedor(insumo.proveedor) != proveedor_clave:
        return "el producto cambió de proveedor"
    if insumo.tipo != linea.tipo:
        return "el producto cambió de tipo"
    if normalizar_unidad(insumo.unidad) != normalizar_unidad(linea.unidad):
        return f"se pidió en {linea.unidad} y ahora se cuenta en {insumo.unidad}"
    if (insumo.determinaciones_por_envase or None) != (linea.determinaciones_por_envase or None):
        return "cambiaron las determinaciones por envase"
    return None


def pendientes_por_insumo(insumo_ids=None) -> dict[int, int]:
    """Envases en pedidos PENDIENTE compatibles con la presentación vigente del producto."""
    qs = PedidoCompraLinea.objects.filter(pedido__estado=PedidoCompra.Estado.PENDIENTE)
    if insumo_ids is not None:
        qs = qs.filter(insumo_id__in=list(insumo_ids))
    out: dict[int, int] = {}
    for linea in qs.select_related("insumo", "pedido__proveedor"):
        if incompatibilidad_linea_pedido(
            linea, linea.insumo, linea.pedido.proveedor.nombre_normalizado
        ):
            continue
        out[linea.insumo_id] = out.get(linea.insumo_id, 0) + linea.cantidad
    return out


def demoras_por_proveedor() -> dict[str, ProveedorInventario]:
    return {p.nombre_normalizado: p for p in ProveedorInventario.objects.all()}


def reposicion_productos(insumos, *, hoy: date | None = None) -> list[dict[str, Any]]:
    """Estado de stock y reposición de cada producto (todas las consultas en bloque)."""
    insumos = list(insumos)
    hoy = hoy or timezone.localdate()
    ids = [i.id for i in insumos]
    if not ids:
        return []
    limite_venc = hoy + timedelta(days=DIAS_AVISO_VENCIMIENTO)
    desde_30 = _inicio_dia_local(hoy - timedelta(days=DIAS_VENTANA_CONSUMO - 1))
    desde_7 = timezone.now() - timedelta(days=7)

    lotes_por_insumo: dict[int, list[LoteInsumo]] = {}
    for lote in LoteInsumo.objects.filter(insumo_id__in=ids, activo=True):
        lotes_por_insumo.setdefault(lote.insumo_id, []).append(lote)

    egresos = MovimientoStock.objects.filter(
        tipo=MovimientoStock.Tipo.EGRESO, lote__insumo_id__in=ids
    )

    def suma(qs) -> dict[tuple[int, bool], int]:
        return {
            (r["lote__insumo_id"], r["en_determinaciones"]): r["t"] or 0
            for r in qs.values("lote__insumo_id", "en_determinaciones").annotate(
                t=Sum("cantidad")
            )
        }

    cons_30 = suma(egresos.filter(created_at__gte=desde_30))
    cons_7 = suma(egresos.filter(created_at__gte=desde_7))
    primeros = {
        (r["lote__insumo_id"], r["en_determinaciones"]): r["p"]
        for r in egresos.values("lote__insumo_id", "en_determinaciones").annotate(
            p=Min("created_at")
        )
    }
    pendientes = pendientes_por_insumo(ids)
    proveedores = demoras_por_proveedor()

    out = []
    for insumo in insumos:
        por_envase = insumo.determinaciones_por_envase or None
        utiles = [l for l in lotes_por_insumo.get(insumo.id, []) if not lote_vencido(l, hoy)]
        vencidos = [
            l for l in lotes_por_insumo.get(insumo.id, []) if lote_vencido(l, hoy) and l.cantidad
        ]
        stock_util = sum(l.cantidad for l in utiles)
        disp_det = (
            sum(determinaciones_disponibles_lote(l, por_envase) for l in utiles)
            if por_envase
            else None
        )
        proximos = sorted(
            (
                l
                for l in utiles
                if l.cantidad and l.fecha_vencimiento and l.fecha_vencimiento <= limite_venc
            ),
            key=lambda l: (l.fecha_vencimiento, l.id),
        )
        # Lotes útiles en la unidad de consumo (incluye el envase abierto) para proyectar.
        lotes_consumo = [
            (
                determinaciones_disponibles_lote(l, por_envase) if por_envase else l.cantidad,
                l.fecha_vencimiento,
            )
            for l in utiles
        ]
        # No se mezclan unidades: solo cuentan egresos en la unidad vigente.
        clave_mov = (insumo.id, bool(por_envase))
        primero = primeros.get(clave_mov)
        dias_consumo = None
        if primero is not None:
            dias = (hoy - timezone.localdate(primero)).days + 1
            dias_consumo = min(DIAS_VENTANA_CONSUMO, max(1, dias))
        clave_prov = normalizar_proveedor(insumo.proveedor)
        prov = proveedores.get(clave_prov) if clave_prov else None
        demora = prov.demora_dias if prov else DEMORA_DIAS_DEFAULT
        seguridad = (
            insumo.seguridad_dias if insumo.seguridad_dias is not None else SEGURIDAD_DIAS_DEFAULT
        )
        evaluacion = evaluar_reposicion(
            stock_util=stock_util,
            disponible=disp_det if por_envase else stock_util,
            por_envase=por_envase,
            stock_min=insumo.stock_min,
            consumo_30d=cons_30.get(clave_mov, 0),
            dias_consumo=dias_consumo,
            pendiente=pendientes.get(insumo.id, 0),
            demora_dias=demora,
            seguridad_dias=seguridad,
            lotes=lotes_consumo,
            hoy=hoy,
        )
        producto = {
            "hoy": hoy.isoformat(),
            "insumo_id": insumo.id,
            "codigo": insumo.codigo,
            "ref_comercial": insumo.ref_comercial or "",
            "nombre": insumo.nombre,
            "tipo": insumo.tipo,
            "unidad": insumo.unidad,
            "proveedor": (prov.nombre if prov else proveedor_display(insumo.proveedor)),
            "proveedor_clave": clave_prov,
            "proveedor_id": prov.id if prov else None,
            "canal_analizador": insumo.canal_analizador or "",
            "composicion": insumo.composicion or "",
            "equipo_codigo": insumo.equipo.codigo if insumo.equipo_id else None,
            "stock_actual": stock_util,
            "stock_vencido": sum(l.cantidad for l in vencidos),
            "lotes_vencidos": len(vencidos),
            "determinaciones_por_envase": por_envase,
            "determinaciones_disponibles": disp_det,
            "stock_min": insumo.stock_min,
            "unidad_consumo": "det." if por_envase else (insumo.unidad or "u"),
            "consumo_7d": cons_7.get(clave_mov, 0),
            "consumo_30d": cons_30.get(clave_mov, 0),
            "dias_consumo": dias_consumo,
            "demora_dias": demora,
            "seguridad_dias": seguridad,
            "pendiente": pendientes.get(insumo.id, 0),
            "proximo_vencimiento": proximos[0].fecha_vencimiento.isoformat() if proximos else None,
            "proximo_vencimiento_dias": (
                (proximos[0].fecha_vencimiento - hoy).days if proximos else None
            ),
            "proximo_vencimiento_lote": proximos[0].codigo_lote if proximos else None,
            "proximo_vencimiento_cantidad": proximos[0].cantidad if proximos else None,
            **evaluacion,
        }
        # Compatibilidad con el contrato previo de `pedidos`.
        producto["dias_restantes_stock"] = producto.pop("autonomia_dias_enteros")
        producto["ritmo_alto"] = producto["por_autonomia"]
        producto["motivos"] = _motivos(producto)
        producto["motivo"] = " · ".join(producto["motivos"])
        out.append(producto)
    return out


def alertas(*, dias_vencimiento: int = DIAS_AVISO_VENCIMIENTO) -> dict[str, Any]:
    """Pedidos / alertas: todos los productos activos con su estado de reposición.

    Claves previas (`pedidos`, `bajo_minimo`, `por_vencer`) conservan sus campos; se
    agregan `productos` (también los OK), `vencidos`, `proveedores` y `parametros`.
    """
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=dias_vencimiento)
    productos = reposicion_productos(
        InsumoLab.objects.filter(activo=True).select_related("equipo").order_by("nombre", "id"),
        hoy=hoy,
    )

    pedidos = [p for p in productos if p["necesita_reposicion"] and p["cantidad_sugerida"] > 0]
    bajo_minimo = [
        {
            k: p[k]
            for k in (
                "insumo_id",
                "codigo",
                "nombre",
                "stock_actual",
                "stock_min",
                "unidad",
                "proveedor",
                "canal_analizador",
                "consumo_30d",
                "cantidad_sugerida",
            )
        }
        for p in productos
        if p["bajo_minimo"]
    ]

    por_vencer = []
    vencidos = []
    for lote in (
        LoteInsumo.objects.filter(
            activo=True,
            insumo__activo=True,
            cantidad__gt=0,
            fecha_vencimiento__isnull=False,
            fecha_vencimiento__lte=limite,
        )
        .select_related("insumo")
        .order_by("fecha_vencimiento", "id")
    ):
        fv: date = lote.fecha_vencimiento
        item = {
            "lote_id": lote.id,
            "insumo_id": lote.insumo_id,
            "codigo_lote": lote.codigo_lote,
            "insumo_codigo": lote.insumo.codigo,
            "insumo_nombre": lote.insumo.nombre,
            "cantidad": lote.cantidad,
            "unidad": lote.insumo.unidad,
            "fecha_vencimiento": fv.isoformat(),
            "dias_restantes": (fv - hoy).days,
            "canal_analizador": lote.insumo.canal_analizador or "",
            "proveedor": proveedor_display(lote.insumo.proveedor),
        }
        (vencidos if fv < hoy else por_vencer).append(item)

    grupos: dict[str, dict[str, Any]] = {}
    for p in productos:
        g = grupos.setdefault(
            p["proveedor_clave"],
            {
                "clave": p["proveedor_clave"],
                "nombre": p["proveedor"],
                "proveedor_id": p["proveedor_id"],
                "demora_dias": p["demora_dias"],
                "configurado": p["proveedor_id"] is not None,
                "productos": 0,
                "a_reponer": 0,
            },
        )
        g["productos"] += 1
        g["a_reponer"] += 1 if p["cantidad_sugerida"] > 0 else 0
    proveedores = sorted(
        grupos.values(), key=lambda g: (g["clave"] == "", g["clave"])
    )

    return {
        "bajo_minimo": bajo_minimo,
        "por_vencer": por_vencer,
        "vencidos": vencidos,
        "pedidos": pedidos,
        "productos": productos,
        "proveedores": proveedores,
        "parametros": {
            "hoy": hoy.isoformat(),
            "demora_dias_default": DEMORA_DIAS_DEFAULT,
            "seguridad_dias_default": SEGURIDAD_DIAS_DEFAULT,
            "dias_cobertura_min": DIAS_COBERTURA_MIN,
            "dias_ventana_consumo": DIAS_VENTANA_CONSUMO,
            "dias_aviso_vencimiento": dias_vencimiento,
        },
    }
