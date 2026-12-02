"""
Asegura filas ResultadoExamen faltantes cuando el catálogo del panel crece
(p. ej. HCM / VLDL / BIL_I agregados a órdenes ya abiertas).

Solo actúa si el panel está **explícitamente** en la orden. Nunca completa un
panel porque un componente suelto coincida (CREATI ≠ clearance; ionograma al
azar ≠ 24 hs; microalbuminuria al azar ≠ 24 hs).
"""
from __future__ import annotations

from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen
from laboratorio.orden_grupos_informe import PANEL_HEMOGRAMA
from laboratorio.panel_componentes_orden import PANEL_COMPONENTES_BY_CODIGO

_ESTADOS_ABIERTOS = frozenset(
    {"PENDIENTE", "EN_PROCESO", "INFORMADO_PARCIAL", "LISTO_PARA_VALIDAR"}
)

# Paneles cuyo catálogo puede crecer: se reponen componentes faltantes
# únicamente si la orden ya tiene ese panel vinculado.
_PANELES_ASEGURAR = frozenset(
    {
        "PAN_HEMO",
        "PAN_LIP",
        "PAN_HEP",
        "PAN_FERR",
        "PAN_CLEAR",
        "PAN_PROT24",
        "PAN_IONO_U",
        "PAN_IONO_U24",
        "PAN_MALB24",
        "PAN_MALB_AZ",
        "PAN_CA_U24",
        "PAN_MG_U24",
        "PAN_P_U24",
        "PAN_AU_U24",
        "PAN_UREA_U24",
        "PAN_CREA_U24",
        "PAN_ENA",
    }
)


def _asegurar_codigos_panel(solicitud: SolicitudExamen, panel_codigo: str) -> int:
    codigos_panel = list(PANEL_COMPONENTES_BY_CODIGO.get(panel_codigo) or [])
    if not codigos_panel:
        return 0

    try:
        tiene_panel = solicitud.paneles.filter(codigo=panel_codigo).exists()
    except Exception:
        tiene_panel = False

    # Sin panel explícito: no expandir por componentes compartidos.
    if not tiene_panel:
        return 0

    existentes = {
        (getattr(te, "codigo", None) or "").strip().upper()
        for te in TipoExamen.objects.filter(
            id__in=solicitud.resultados.values_list("tipo_examen_id", flat=True)
        )
    }

    faltan = [c for c in codigos_panel if c and c not in existentes]
    if not faltan:
        return 0

    from laboratorio.calculos_derivados import INSUMOS_POR_CODIGO_CALCULADO
    from laboratorio.examen_orina_micro import valor_inicial_resultado
    from laboratorio.material_pedido_orden import tipo_examen_compatible_con_material

    mat = (getattr(solicitud, "material_pedido", None) or "").strip().upper() or None
    # Insumos de calculados del panel (CREATI en PAN_CLEAR) viajan aunque el
    # material de la orden sea orina: hacen falta para calcular e informar.
    insumos_cruzados: set[str] = set()
    for calc in codigos_panel:
        for insumo in INSUMOS_POR_CODIGO_CALCULADO.get((calc or "").strip().upper(), ()):
            insumos_cruzados.add((insumo or "").strip().upper())
    for calc in existentes:
        for insumo in INSUMOS_POR_CODIGO_CALCULADO.get(calc, ()):
            insumos_cruzados.add((insumo or "").strip().upper())

    tipos = {
        te.codigo: te
        for te in TipoExamen.objects.filter(codigo__in=faltan, activo=True).select_related(
            "tipo_muestra_requerida"
        )
    }
    creados = 0
    for codigo in faltan:
        te = tipos.get(codigo)
        if te is None:
            continue
        # Panel multi-material: no expandir otro material, salvo insumos cruzados.
        if mat and not tipo_examen_compatible_con_material(te, mat):
            if (codigo or "").strip().upper() not in insumos_cruzados:
                continue
        _, was_created = ResultadoExamen.objects.get_or_create(
            solicitud=solicitud,
            tipo_examen=te,
            defaults={"valor_obtenido": valor_inicial_resultado(te)},
        )
        if was_created:
            creados += 1
            if not solicitud.tipos_examen.filter(pk=te.pk).exists():
                solicitud.tipos_examen.add(te)
    return creados


def asegurar_resultados_panel_hemograma(solicitud: SolicitudExamen) -> int:
    """Compat: asegura componentes del hemograma (incluye HCM)."""
    if getattr(solicitud, "estado", None) not in _ESTADOS_ABIERTOS:
        return 0
    return _asegurar_codigos_panel(solicitud, PANEL_HEMOGRAMA)


def _asegurar_insumos_calculados(solicitud: SolicitudExamen) -> int:
    """Si hay un calculado/estimable suelto (RAC, CA_ION), crea filas de insumos."""
    from laboratorio.calculos_derivados import (
        codigos_insumos_de_calculados,
        codigos_insumos_de_overrideables,
    )
    from laboratorio.examen_orina_micro import valor_inicial_resultado

    existentes = {
        (getattr(te, "codigo", None) or "").strip().upper()
        for te in TipoExamen.objects.filter(
            id__in=solicitud.resultados.values_list("tipo_examen_id", flat=True)
        )
    }
    paneles = {
        (c or "").strip().upper()
        for c in solicitud.paneles.values_list("codigo", flat=True)
    }
    faltan = list(codigos_insumos_de_calculados(existentes))
    for code in codigos_insumos_de_overrideables(existentes, paneles=paneles):
        if code not in faltan and code not in existentes:
            faltan.append(code)
    if not faltan:
        return 0

    tipos = {
        te.codigo: te
        for te in TipoExamen.objects.filter(codigo__in=faltan, activo=True)
    }
    creados = 0
    for codigo in faltan:
        te = tipos.get(codigo)
        if te is None:
            continue
        _, was_created = ResultadoExamen.objects.get_or_create(
            solicitud=solicitud,
            tipo_examen=te,
            defaults={"valor_obtenido": valor_inicial_resultado(te)},
        )
        if was_created:
            creados += 1
            if not solicitud.tipos_examen.filter(pk=te.pk).exists():
                solicitud.tipos_examen.add(te)
    return creados


def _asegurar_legacy_ena(solicitud: SolicitudExamen) -> int:
    """Si la orden tiene ENA único (legacy), completa PAN_ENA + componentes."""
    from laboratorio.catalogo_solicitud_papel import LEGACY_EXAMEN_A_PANEL
    from laboratorio.models import PanelExamen

    panel_codigo = LEGACY_EXAMEN_A_PANEL.get("ENA")
    if not panel_codigo:
        return 0
    tiene_ena = solicitud.resultados.filter(tipo_examen__codigo="ENA").exists()
    if not tiene_ena:
        return 0
    try:
        panel = PanelExamen.objects.get(codigo=panel_codigo, activo=True)
    except PanelExamen.DoesNotExist:
        return 0
    if not solicitud.paneles.filter(pk=panel.pk).exists():
        solicitud.paneles.add(panel)
    return _asegurar_codigos_panel(solicitud, panel_codigo)


def _asegurar_acompanamientos_pedido(solicitud: SolicitudExamen) -> int:
    """Asegura acompañamientos (p. ej. hemograma con coag, iono/LACT/CA_ION con EAB)."""
    from laboratorio.acompanamiento_pedido import (
        codigos_acompanamiento_pedido,
        paneles_acompanamiento_pedido,
    )
    from laboratorio.examen_orina_micro import valor_inicial_resultado
    from laboratorio.models import PanelExamen

    try:
        panel_codigos = {
            (c or "").strip().upper()
            for c in solicitud.paneles.values_list("codigo", flat=True)
        }
    except Exception:
        return 0

    creados = 0
    for pan_code in paneles_acompanamiento_pedido(codigos_panel=panel_codigos):
        panel = PanelExamen.objects.filter(codigo=pan_code, activo=True).first()
        if panel is None:
            continue
        if not solicitud.paneles.filter(pk=panel.pk).exists():
            solicitud.paneles.add(panel)
        creados += _asegurar_codigos_panel(solicitud, pan_code)
        panel_codigos.add(pan_code)

    existentes = {
        (getattr(te, "codigo", None) or "").strip().upper()
        for te in TipoExamen.objects.filter(
            id__in=solicitud.resultados.values_list("tipo_examen_id", flat=True)
        )
    }
    faltan = codigos_acompanamiento_pedido(
        codigos_examen=existentes, codigos_panel=panel_codigos
    )
    if not faltan:
        return creados

    tipos = {
        te.codigo: te
        for te in TipoExamen.objects.filter(codigo__in=faltan, activo=True)
    }
    for codigo in faltan:
        te = tipos.get(codigo)
        if te is None:
            continue
        _, was_created = ResultadoExamen.objects.get_or_create(
            solicitud=solicitud,
            tipo_examen=te,
            defaults={"valor_obtenido": valor_inicial_resultado(te)},
        )
        if was_created:
            creados += 1
            if not solicitud.tipos_examen.filter(pk=te.pk).exists():
                solicitud.tipos_examen.add(te)
    return creados


def asegurar_resultados_paneles_derivados(solicitud: SolicitudExamen) -> int:
    """Asegura componentes faltantes de paneles pedidos y de insumos de calculados."""
    if getattr(solicitud, "estado", None) not in _ESTADOS_ABIERTOS:
        return 0
    total = 0
    total += _asegurar_legacy_ena(solicitud)
    for codigo in _PANELES_ASEGURAR:
        total += _asegurar_codigos_panel(solicitud, codigo)
    total += _asegurar_insumos_calculados(solicitud)
    total += _asegurar_acompanamientos_pedido(solicitud)
    return total
