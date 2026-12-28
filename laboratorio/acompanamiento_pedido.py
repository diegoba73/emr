"""
Acompañamientos clínicos al armar pedidos LIMS.

Reglas que no son insumos de un calculado ni componentes de un panel, sino
prácticas que deben viajar juntas (p. ej. coagulograma + hemograma).
El EAB no usa esta regla: ionograma, Ca iónico y lactato son componentes del panel.
"""
from __future__ import annotations

from typing import Iterable

PANEL_COAGULOGRAMA = "PAN_COAG"
PANEL_HEMOGRAMA = "PAN_HEMO"
# Coagulograma → hemograma completo (plaquetas incluidas en el panel).
PANELES_ACOMPANAN_COAG: tuple[str, ...] = (PANEL_HEMOGRAMA,)
# Compat: ya no se agrega PLAQ suelto; el hemograma cubre plaquetas.
EXAMENES_ACOMPANAN_COAG_SIN_HEMO: tuple[str, ...] = ()


def paneles_acompanamiento_pedido(
    *,
    codigos_panel: Iterable[str],
) -> list[str]:
    """
    Códigos de panel a agregar según paneles ya elegidos.

    - ``PAN_COAG`` sin ``PAN_HEMO`` → ``PAN_HEMO``.
    """
    panels = {(c or "").strip().upper() for c in (codigos_panel or []) if c}
    out: list[str] = []
    if PANEL_COAGULOGRAMA in panels and PANEL_HEMOGRAMA not in panels:
        out.extend(PANELES_ACOMPANAN_COAG)
    return out


def expandir_acompanamientos_en_sets(
    *,
    tipos: set[int],
    paneles_ok: set[int],
) -> None:
    """
    Mutates ``tipos`` / ``paneles_ok`` con paneles y exámenes de acompañamiento.

    Usado al armar pedidos y al agregar a órdenes abiertas.
    """
    from laboratorio.models import PanelExamen
    from laboratorio.panel_componentes_orden import ordenar_queryset_panel

    panel_codigos = {
        (c or "").strip().upper()
        for c in PanelExamen.objects.filter(pk__in=paneles_ok).values_list(
            "codigo", flat=True
        )
    }
    for pan_code in paneles_acompanamiento_pedido(codigos_panel=panel_codigos):
        panel = PanelExamen.objects.filter(codigo=pan_code, activo=True).first()
        if panel is None:
            continue
        paneles_ok.add(panel.pk)
        for te in ordenar_queryset_panel(panel):
            tipos.add(te.id)
