"""
Acompañamientos clínicos al armar pedidos LIMS.

Reglas que no son insumos de un calculado ni componentes de un panel, sino
prácticas que deben viajar juntas (p. ej. coagulograma + hemograma,
EAB estándar + ionograma/lactato/Ca iónico).
"""
from __future__ import annotations

from typing import Iterable

PANEL_COAGULOGRAMA = "PAN_COAG"
PANEL_HEMOGRAMA = "PAN_HEMO"
PANELES_EAB = frozenset({"PAN_EAB_ART", "PAN_EAB_VEN"})
PANELES_EAB_QUIROFANO = frozenset({"PAN_EAB_Q_ART", "PAN_EAB_Q_VEN"})
# Coagulograma → hemograma completo (plaquetas incluidas en el panel).
PANELES_ACOMPANAN_COAG: tuple[str, ...] = (PANEL_HEMOGRAMA,)
# Compat: ya no se agrega PLAQ suelto; el hemograma cubre plaquetas.
EXAMENES_ACOMPANAN_COAG_SIN_HEMO: tuple[str, ...] = ()
# EAB estándar (internación/guardia): iono Na/K/Cl + Ca iónico + lactato.
# HTO y GLU van solo en paneles de quirófano (como componentes del panel).
EXAMENES_ACOMPANAN_EAB: tuple[str, ...] = ("NA", "K", "CL", "CA_ION", "LACT")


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


def codigos_acompanamiento_pedido(
    *,
    codigos_examen: Iterable[str],
    codigos_panel: Iterable[str],
) -> list[str]:
    """
    Códigos de examen a agregar según paneles ya elegidos.

    - Coagulograma: el hemograma se agrega como panel (ver
      ``paneles_acompanamiento_pedido``); no se agrega PLAQ suelto.
    - EAB art/ven estándar → Na/K/Cl + CA_ION + LACT si faltan.
    - EAB quirófano: sin acompañamiento (todo va en componentes del panel).
    """
    exams = {(c or "").strip().upper() for c in (codigos_examen or []) if c}
    panels = {(c or "").strip().upper() for c in (codigos_panel or []) if c}
    out: list[str] = []
    # Solo EAB estándar; quirófano ya trae el paquete en el panel.
    if panels & PANELES_EAB and not (panels & PANELES_EAB_QUIROFANO):
        for code in EXAMENES_ACOMPANAN_EAB:
            if code not in exams:
                out.append(code)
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
    from laboratorio.models import PanelExamen, TipoExamen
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
        panel_codigos.add(pan_code)
        for te in ordenar_queryset_panel(panel):
            tipos.add(te.id)

    codigos = {
        (c or "").strip().upper()
        for c in TipoExamen.objects.filter(pk__in=tipos).values_list("codigo", flat=True)
    }
    for code in codigos_acompanamiento_pedido(
        codigos_examen=codigos, codigos_panel=panel_codigos
    ):
        te = TipoExamen.objects.filter(codigo=code, activo=True).first()
        if te:
            tipos.add(te.id)
            codigos.add(code)
