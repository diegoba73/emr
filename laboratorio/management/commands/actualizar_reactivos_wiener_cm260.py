"""Actualiza el catálogo de reactivos Wiener del CM260 (rendimiento por cartucho).

Por defecto solo simula. Con --apply crea o actualiza InsumoLab; nunca toca lotes,
movimientos, vínculos de consumo ni QC. Lo que no puede cambiarse sin reinterpretar
stock o pedidos queda como conflicto y no se escribe.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from laboratorio.inventario_service import (
    bloquear_lotes_insumo,
    lotes_incompatibles_con_rendimiento,
    normalizar_unidad,
    stock_insumo,
)
from laboratorio.models_inventario import (
    InsumoLab,
    PedidoCompra,
    PedidoCompraLinea,
    normalizar_proveedor,
)
from laboratorio.models_qc import EquipoAnalizador
from laboratorio.reactivos_wiener_cm260 import (
    EQUIPO_CODIGO,
    FICHAS_PRESERVADAS,
    PROVEEDOR,
    REACTIVOS_WIENER_CM260,
    UNIDAD,
    ReactivoWiener,
)


def _bloquear_productos() -> None:
    """Todos los productos por id antes que cualquier lote, como la recepción de pedidos."""
    refs = [i.ref for i in REACTIVOS_WIENER_CM260]
    skus = [i.sku for i in REACTIVOS_WIENER_CM260]
    list(
        InsumoLab.objects.select_for_update()
        .filter(Q(ref_comercial__in=refs) | Q(codigo__in=skus))
        .order_by("pk")
    )


def _buscar(item: ReactivoWiener) -> tuple[InsumoLab | None, str | None]:
    """Producto existente por SKU o REF, y el motivo si no se lo puede identificar."""
    por_sku = InsumoLab.objects.filter(codigo=item.sku).first()
    por_ref = list(
        InsumoLab.objects.filter(
            tipo=InsumoLab.Tipo.REACTIVO, ref_comercial=item.ref
        ).order_by("id")
    )
    if por_sku and por_sku.ref_comercial.strip() not in ("", item.ref):
        return None, (
            f"el código {item.sku} ya se usa para la REF {por_sku.ref_comercial} "
            "(otra presentación): no se crea"
        )
    if por_sku and item.sku_alternativo and not por_sku.ref_comercial.strip():
        return None, f"el código {item.sku} ya existe sin REF: revisar la ficha a mano"
    candidatos = {i.pk: i for i in [*por_ref, *([por_sku] if por_sku else [])]}
    if len(candidatos) > 1:
        codigos = ", ".join(sorted(i.codigo for i in candidatos.values()))
        return None, f"la REF está en más de un producto: {codigos}"
    return next(iter(candidatos.values()), None), None


def _preservada(insumo: InsumoLab) -> bool:
    return FICHAS_PRESERVADAS.get(insumo.codigo) == insumo.ref_comercial.strip()


def _sin_existencia(insumo: InsumoLab) -> bool:
    """Sin lotes ni pedidos: cambiar la unidad no reinterpreta ninguna cantidad."""
    return not insumo.lotes.exists() and not insumo.lineas_pedido.exists()


def _conflicto(insumo: InsumoLab, item: ReactivoWiener, equipo: EquipoAnalizador) -> str | None:
    if insumo.tipo != InsumoLab.Tipo.REACTIVO:
        return f"no es un reactivo ({insumo.tipo})"
    if insumo.equipo_id not in (None, equipo.pk):
        return "está asignado a otro equipo"
    if normalizar_unidad(insumo.unidad) != UNIDAD and not _sin_existencia(insumo):
        return (
            f"se cuenta en «{insumo.unidad}» y tiene lotes o pedidos: recontar en "
            f"{UNIDAD} y cambiar a mano"
        )
    if insumo.determinaciones_por_envase == item.det_por_cartucho:
        return None
    lotes = lotes_incompatibles_con_rendimiento(insumo.pk, item.det_por_cartucho)
    if lotes:
        codigos = ", ".join(lote.codigo_lote for lote in lotes)
        return f"envase abierto con más uso que el rendimiento nuevo (lotes {codigos}): conciliar"
    # Una línea pendiente con otro rendimiento ya no se podría recibir.
    pedidos = (
        PedidoCompraLinea.objects.filter(
            insumo=insumo, pedido__estado=PedidoCompra.Estado.PENDIENTE
        )
        .exclude(determinaciones_por_envase=item.det_por_cartucho)
        .values_list("pedido_id", flat=True)
    )
    if pedidos:
        ids = ", ".join(str(i) for i in sorted(set(pedidos)))
        return f"tiene pedidos pendientes (id {ids}): recibirlos o anularlos antes"
    return None


def _cambios(insumo: InsumoLab, item: ReactivoWiener, equipo: EquipoAnalizador) -> dict:
    deseado = {
        "unidad": UNIDAD,
        "determinaciones_por_envase": item.det_por_cartucho,
        "unidades_por_caja": item.juegos,
        "composicion": item.composicion,
        "canal_analizador": item.canal,
        "ref_comercial": item.ref,
        "equipo_id": equipo.pk,
    }
    if not insumo.proveedor.strip():
        deseado["proveedor"] = PROVEEDOR
    cambios = {k: v for k, v in deseado.items() if getattr(insumo, k) != v}
    if normalizar_unidad(insumo.unidad) == UNIDAD:
        cambios.pop("unidad", None)  # «Cartucho» o « cartucho » ya es la misma unidad
    return cambios


def _uso(insumo: InsumoLab) -> str:
    vinculos = insumo.consumos_examen.filter(activo=True).select_related("tipo_examen")
    ensayos = ", ".join(sorted(str(v.tipo_examen.codigo) for v in vinculos)) or "ninguno"
    estado = "" if insumo.activo else " · INACTIVO"
    return f"stock {stock_insumo(insumo)} · ensayos vinculados: {ensayos}{estado}"


class Command(BaseCommand):
    help = (
        "Actualiza reactivos Wiener CM260 (rendimiento por cartucho). Sin --apply solo "
        "simula. No toca lotes, movimientos, vínculos de consumo ni QC."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Escribe los cambios.")

    @transaction.atomic
    def handle(self, *args, **options):
        aplicar = options["apply"]
        equipo = EquipoAnalizador.objects.filter(codigo=EQUIPO_CODIGO, activo=True).first()
        if equipo is None:
            raise CommandError(f"Equipo {EQUIPO_CODIGO} ausente o inactivo.")

        self.stdout.write("=== APLICAR ===" if aplicar else "=== SIMULACIÓN (no escribe) ===")
        _bloquear_productos()
        totales = {"nuevos": 0, "actualizados": 0, "sin cambios": 0, "conflictos": 0}
        for item in REACTIVOS_WIENER_CM260:
            resultado = self._procesar(item, equipo, aplicar)
            totales[resultado] += 1
            if item.nota:
                self.stdout.write(f"      nota: {item.nota}")

        self._informar_fuera_de_planilla(equipo)
        self.stdout.write("\n" + " · ".join(f"{k}: {v}" for k, v in totales.items()))
        if not aplicar:
            self.stdout.write(self.style.WARNING("Simulación: cero escrituras."))

    def _procesar(self, item: ReactivoWiener, equipo: EquipoAnalizador, aplicar: bool) -> str:
        insumo, problema = _buscar(item)
        if insumo is not None and _preservada(insumo):
            difiere = ", ".join(_cambios(insumo, item, equipo))
            detalle = f" (difiere de la planilla en: {difiere})" if difiere else ""
            self.stdout.write(f"  = {insumo.codigo} {insumo.nombre}: ficha preservada{detalle}")
            return "sin cambios"
        if insumo is not None:
            bloquear_lotes_insumo(insumo.pk)
            problema = _conflicto(insumo, item, equipo)
        if problema:
            self.stdout.write(self.style.ERROR(f"  ! {item.ref} {item.nombre}: {problema}"))
            return "conflictos"

        if insumo is None:
            self.stdout.write(
                f"  + {item.sku} {item.nombre}: {item.det_por_cartucho} det./cartucho, "
                f"{item.juegos} por caja"
            )
            if aplicar:
                InsumoLab.objects.create(
                    codigo=item.sku,
                    nombre=item.nombre,
                    tipo=InsumoLab.Tipo.REACTIVO,
                    unidad=UNIDAD,
                    proveedor=PROVEEDOR,
                    ref_comercial=item.ref,
                    equipo=equipo,
                    determinaciones_por_envase=item.det_por_cartucho,
                    unidades_por_caja=item.juegos,
                    composicion=item.composicion,
                    canal_analizador=item.canal,
                )
            return "nuevos"

        cambios = _cambios(insumo, item, equipo)
        if not cambios:
            self.stdout.write(f"  = {insumo.codigo} {insumo.nombre}: sin cambios")
            return "sin cambios"
        detalle = ", ".join(f"{k}: {getattr(insumo, k) or '∅'} → {v}" for k, v in cambios.items())
        self.stdout.write(f"  ~ {insumo.codigo} {insumo.nombre}: {detalle}")
        self.stdout.write(f"      {_uso(insumo)}")
        if aplicar:
            for campo, valor in cambios.items():
                setattr(insumo, campo, valor)
            insumo.save(update_fields=[*cambios, "updated_at"])
        return "actualizados"

    def _informar_fuera_de_planilla(self, equipo: EquipoAnalizador) -> None:
        refs = {i.ref for i in REACTIVOS_WIENER_CM260}
        skus = {i.sku for i in REACTIVOS_WIENER_CM260}
        otros = [
            i
            for i in InsumoLab.objects.filter(
                equipo=equipo, tipo=InsumoLab.Tipo.REACTIVO
            ).order_by("codigo")
            if normalizar_proveedor(i.proveedor).startswith(normalizar_proveedor(PROVEEDOR))
            and i.ref_comercial.strip() not in refs
            and i.codigo not in skus
        ]
        if not otros:
            return
        self.stdout.write("\nWiener CM260 fuera de la planilla (no se tocan):")
        for insumo in otros:
            self.stdout.write(f"  ? {insumo.codigo} {insumo.nombre}: {_uso(insumo)}")
