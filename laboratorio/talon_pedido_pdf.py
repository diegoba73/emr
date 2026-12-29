"""
Talón PDF de respaldo (hoja común) para pedidos LIMS clínico y microbiología.

Formato físico: un talón por ORDEN (no por tubo). Lista completa de paneles
y exámenes sueltos (sin expandir los componentes de cada perfil).

El contenido de la orden queda en la **mitad superior** de la hoja A4. Los
exámenes van en columnas: si no caben en la altura disponible hasta la mitad,
siguen en la columna siguiente (y en otra página si se agotan las columnas).
No muta estado ni FSM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from auditoria.audit_service import log_event
from laboratorio.models import SolicitudExamen
from laboratorio.models_catalog import Muestra
from laboratorio.models_microbiologia import EstudioMicrobiologia

PAGE_W, PAGE_H = A4
MARGIN_X = 12 * mm
MARGIN_Y = 10 * mm
# El talón no baja de la mitad de la hoja.
HALF_PAGE_Y = PAGE_H / 2
# Pie con fecha de generación (zona inferior; no invade el talón).
FOOTER_RESERVE = 10 * mm
# Fallback / tests del splitter (el dibujo usa filas según altura real).
MAX_EXAMENES_POR_COLUMNA = 15
# En A4 caben hasta 3 columnas legibles; el resto sigue en la página siguiente.
MAX_COLUMNAS_POR_PAGINA = 3
# Exámenes: 50% más grandes que el tamaño histórico (8 pt → 12 pt).
EXAMEN_FONT_SIZE = 12
EXAMEN_LINE_H = 4.6 * mm * 0.92 * 1.5


def nombre_archivo_talon_solicitud(solicitud: SolicitudExamen) -> str:
    ref = (solicitud.numero or str(solicitud.pk)).replace("/", "-")
    safe = re.sub(r"[^\w.\-]+", "_", ref)[:80]
    return f"talon-orden-{safe}.pdf"


def nombre_archivo_talon_micro(estudio: EstudioMicrobiologia) -> str:
    ref = (estudio.numero or estudio.codigo_barra or str(estudio.pk)).replace("/", "-")
    safe = re.sub(r"[^\w.\-]+", "_", ref)[:80]
    return f"talon-micro-{safe}.pdf"


def _texto(val: Any, default: str = "—") -> str:
    s = (str(val).strip() if val is not None else "") or ""
    return s if s else default


def _trunc(text: str, max_len: int) -> str:
    t = (text or "").strip()
    if len(t) <= max_len:
        return t
    return t[: max_len - 1] + "…"


def _fmt_paciente(paciente) -> tuple[str, str]:
    if paciente is None:
        return "—", "—"
    apellido = (getattr(paciente, "apellido", None) or "").strip()
    nombre = (getattr(paciente, "nombre", None) or "").strip()
    if apellido and nombre:
        nombre_completo = f"{apellido}, {nombre}"
    else:
        nombre_completo = apellido or nombre or getattr(paciente, "nombre_completo", None) or "—"
    dni = _texto(getattr(paciente, "dni", None))
    return nombre_completo, dni


def _fmt_medico(medico, externo: str = "") -> str:
    if medico is not None:
        apellido = (getattr(medico, "apellido", None) or "").strip()
        nombre = (getattr(medico, "nombre", None) or "").strip()
        if apellido and nombre:
            name = f"{apellido}, {nombre}"
        else:
            name = apellido or nombre or "—"
        mat = (getattr(medico, "matricula", None) or "").strip()
        if mat and name != "—":
            return f"{name} · MP {mat}"
        if mat:
            return f"MP {mat}"
        return name
    ext = (externo or "").strip()
    return ext if ext else "—"


def _lugar_desde_muestra_o_solicitud(solicitud: SolicitudExamen, muestra: Muestra | None) -> str:
    if muestra is not None:
        lugar = (getattr(muestra, "lugar_extraccion", None) or "").strip()
        if lugar:
            return lugar
    from laboratorio.services_etiqueta_muestra import resolver_lugar_etiqueta_desde_solicitud

    return resolver_lugar_etiqueta_desde_solicitud(solicitud) or "—"


def _rank_presentacion_item(codigo: str, *, es_orina: bool, nombre: str) -> tuple:
    """Misma política que orden_grupos_informe: presentación → resto → orinas."""
    from laboratorio.orden_grupos_informe import (
        ORDEN_PRESENTACION_RANK,
        PANEL_ORINA_COMPLETA,
        PANELES_ORINA,
        CODIGOS_ORINA_SUELTOS,
    )

    code = (codigo or "").strip().upper()
    if es_orina or code in PANELES_ORINA or code in CODIGOS_ORINA_SUELTOS:
        if code == PANEL_ORINA_COMPLETA:
            sub = 10_000
        else:
            sub = ORDEN_PRESENTACION_RANK.get(code, 5_000)
        return (2, sub, nombre, code)
    if code in ORDEN_PRESENTACION_RANK:
        return (0, ORDEN_PRESENTACION_RANK[code], nombre, code)
    return (1, 2, nombre, code)


# Casillas sueltas del formulario papel que se marcan junto al panel.
# Siguen siendo componentes (no expanden el panel), pero deben figurar en el
# listado del pedido a firmar / talón (p. ej. Cloro/Ca iónico con ionograma,
# R.I.N. con coag).
LINEAS_FORMULARIO_CON_PANEL: dict[str, tuple[str, ...]] = {
    "PAN_IONO": ("CL", "CA_ION"),
    "PAN_COAG": ("INR",),
}

# EAB: casillas propias del formulario que el panel trae como componente, pero que
# solo se listan si la orden las tiene efectivamente en tipos_examen (no se
# infieren del panel ni del catálogo actual: órdenes viejas o paneles editados).
CODIGOS_PANEL_EAB = frozenset({"PAN_EAB_ART", "PAN_EAB_VEN", "PAN_EAB_Q_ART", "PAN_EAB_Q_VEN"})
LINEAS_EAB_SI_SOLICITADAS = frozenset({"CL", "CA_ION", "LACT"})
# Con EAB y el trío completo en tipos_examen se imprime «Ionograma plasmático» como
# línea de presentación (no es un panel real; Na/K no van como renglones sueltos).
CODIGO_IONOGRAMA = "PAN_IONO"
NOMBRE_IONOGRAMA = "Ionograma plasmático"
CODIGOS_TRIO_IONOGRAMA = frozenset({"NA", "K", "CL"})
CODIGOS_CUBIERTOS_POR_IONOGRAMA = frozenset({"NA", "K"})


def presentacion_eab(codigos_panel, codigos_examen) -> tuple[frozenset[str], bool]:
    """Regla pura de impresión EAB sobre los códigos efectivamente pedidos.

    Devuelve (casillas que se listan aparte si están en tipos_examen, ionograma inferido).
    Sin EAB no cambia nada. Si PAN_IONO ya está pedido no se infiere otro.
    """
    paneles = {(c or "").strip().upper() for c in codigos_panel}
    if not paneles & CODIGOS_PANEL_EAB:
        return frozenset(), False
    examenes = {(c or "").strip().upper() for c in codigos_examen}
    inferido = CODIGO_IONOGRAMA not in paneles and examenes >= CODIGOS_TRIO_IONOGRAMA
    return LINEAS_EAB_SI_SOLICITADAS, inferido


def _examenes_solicitud(solicitud: SolicitudExamen) -> list[str]:
    """Paneles/perfiles como ítem único + exámenes sueltos (sin componentes del panel).

    Orden: ORDEN_PRESENTACION_PEDIDO; orinas al final (orina completa última).
    No anota fecha de extracción por ítem (va en cabecera del talón / pie del pedido).

    Excepción: CL / CA_ION / INR se listan si está pedido su panel (casillas del formulario),
    y CL / CA_ION / LACT con un EAB; siempre que estén en tipos_examen de la orden. Con EAB y
    NA+K+CL pedidos (sin PAN_IONO) se agrega «Ionograma plasmático». Una sola vez por orden.
    """
    from laboratorio.orden_grupos_informe import PANELES_ORINA, CODIGOS_ORINA_SUELTOS, MUESTRAS_ORINA

    # (nombre, codigo, es_orina)
    items: list[tuple[str, str, bool]] = []
    seen: set[str] = set()

    paneles = list(solicitud.paneles.all().prefetch_related("tipos_examen"))
    componentes_panel: set[int] = set()
    codigos_linea_formulario: set[str] = set()
    for panel in paneles:
        tipos_panel = list(panel.tipos_examen.all())
        componentes_panel.update(te.pk for te in tipos_panel)
        codigo = (panel.codigo or "").strip().upper()
        n = (panel.nombre or panel.codigo or "").strip()
        if n and n not in seen:
            seen.add(n)
            items.append((n, codigo, codigo in PANELES_ORINA))
        codigos_linea_formulario.update(LINEAS_FORMULARIO_CON_PANEL.get(codigo, ()))
    tipos_sol = list(solicitud.tipos_examen.select_related("tipo_muestra_requerida").all())
    extras_eab, ionograma_eab = presentacion_eab(
        (p.codigo for p in paneles), (te.codigo for te in tipos_sol)
    )
    codigos_linea_formulario |= extras_eab
    if ionograma_eab and NOMBRE_IONOGRAMA not in seen:
        seen.add(NOMBRE_IONOGRAMA)
        items.append((NOMBRE_IONOGRAMA, CODIGO_IONOGRAMA, False))

    for te in tipos_sol:
        codigo_te = (te.codigo or "").strip().upper()
        # CL/CA_ION/INR/LACT: casilla del formulario aunque sean componente del panel pedido.
        if te.pk in componentes_panel and codigo_te not in codigos_linea_formulario:
            continue
        if ionograma_eab and codigo_te in CODIGOS_CUBIERTOS_POR_IONOGRAMA:
            continue
        n = (te.nombre or te.codigo or "").strip()
        if not n or n in seen:
            continue
        seen.add(n)
        codigo = (te.codigo or "").strip().upper()
        muestra = (
            (getattr(te.tipo_muestra_requerida, "codigo", None) or "").strip().upper()
            if te.tipo_muestra_requerida_id
            else ""
        )
        es_orina = codigo in CODIGOS_ORINA_SUELTOS or muestra in MUESTRAS_ORINA
        items.append((n, codigo, es_orina))

    if not items:
        for res in solicitud.resultados.select_related(
            "tipo_examen__tipo_muestra_requerida"
        ).all():
            te = res.tipo_examen
            if te is None or te.pk in componentes_panel:
                continue
            n = (te.nombre or te.codigo or "").strip()
            if not n or n in seen:
                continue
            seen.add(n)
            codigo = (te.codigo or "").strip().upper()
            muestra = (
                (getattr(te.tipo_muestra_requerida, "codigo", None) or "").strip().upper()
                if te.tipo_muestra_requerida_id
                else ""
            )
            es_orina = codigo in CODIGOS_ORINA_SUELTOS or muestra in MUESTRAS_ORINA
            items.append((n, codigo, es_orina))

    items.sort(key=lambda it: _rank_presentacion_item(it[1], es_orina=it[2], nombre=it[0]))
    return [nombre for nombre, _codigo, _orina in items]


def _lugar_estudio_micro(estudio: EstudioMicrobiologia) -> str:
    from laboratorio.procedencia_display import resolver_procedencia_solicitud
    from laboratorio.origen_solicitud import label_origen_solicitud

    sol = getattr(estudio, "solicitud", None)
    if sol is not None:
        disp = resolver_procedencia_solicitud(sol).get("procedencia_display") or ""
        if disp.strip() and disp.strip() not in ("—", "-"):
            return disp.strip()

    class _Proxy:
        pass

    proxy = _Proxy()
    proxy.paciente_id = estudio.paciente_id
    proxy.origen_solicitud = getattr(estudio, "origen_solicitud", "") or ""
    proxy.consulta_hc = getattr(estudio, "consulta_hc", None)
    proxy.fecha_solicitud = getattr(estudio, "created_at", None) or timezone.now()
    disp = resolver_procedencia_solicitud(proxy).get("procedencia_display") or ""
    if disp.strip() and disp.strip() not in ("—", "-"):
        return disp.strip()
    return label_origen_solicitud(getattr(estudio, "origen_solicitud", None) or "") or "—"


def _examenes_micro(estudio: EstudioMicrobiologia) -> list[str]:
    items: list[str] = []
    if estudio.tipo_cultivo_id:
        tc = estudio.tipo_cultivo
        n = (tc.nombre or tc.codigo or "").strip() if tc else ""
        if n:
            items.append(f"Cultivo: {n}")
    elif (estudio.tipo_estudio or "").strip():
        items.append(f"Estudio: {estudio.tipo_estudio.strip()}")
    if estudio.tipo_muestra_micro_id:
        tm = estudio.tipo_muestra_micro
        n = (tm.nombre or tm.codigo or "").strip() if tm else ""
        if n:
            items.append(f"Muestra: {n}")
    return items or ["—"]


@dataclass(frozen=True)
class TalonHalfData:
    titulo: str
    numero_pedido: str
    paciente_nombre: str
    dni: str
    lugar: str
    medico: str
    examenes: list[str]
    codigo_barra: str
    tubo_label: str = ""
    fecha_solicitud: str = ""
    fecha_extraccion: str = ""
    obra_social: str = ""
    afiliado: str = ""


def _draw_footer(c: canvas.Canvas) -> None:
    c.setFont("Helvetica", 7)
    c.setFillGray(0.4)
    ahora = timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M")
    c.drawString(MARGIN_X, MARGIN_Y, f"Generado: {ahora}")
    c.setFillGray(0)


def columnas_examenes(
    examenes: list[str],
    *,
    max_por_columna: int = MAX_EXAMENES_POR_COLUMNA,
) -> list[list[str]]:
    """Parte la lista en columnas de a lo sumo ``max_por_columna`` ítems."""
    items = examenes or ["—"]
    if max_por_columna < 1:
        raise ValueError("max_por_columna debe ser >= 1")
    return [items[i : i + max_por_columna] for i in range(0, len(items), max_por_columna)]


def filas_examenes_hasta_mitad(
    list_top: float,
    *,
    exam_line: float = EXAMEN_LINE_H,
    half_y: float = HALF_PAGE_Y,
) -> int:
    """Cuántas filas de examen caben entre ``list_top`` y la mitad de la hoja."""
    disponible = list_top - half_y
    if disponible <= 0 or exam_line <= 0:
        return 1
    return max(1, int(disponible // exam_line))


def _max_chars_columna(
    c: canvas.Canvas,
    col_w: float,
    font: str = "Helvetica",
    size: float = EXAMEN_FONT_SIZE,
) -> int:
    """Estima cuántos caracteres entran en el ancho de columna (bullet + margen)."""
    usable = max(col_w - 4 * mm, 10 * mm)
    # Aproximación: medir "M" y acotar.
    mw = c.stringWidth("M", font, size) or 1.0
    return max(8, int(usable / mw))


def _draw_talon_pages(c: canvas.Canvas, data: TalonHalfData) -> None:
    """Dibuja el talón (mitad superior); exámenes en columnas según altura."""
    line = 4.6 * mm
    exam_line = EXAMEN_LINE_H
    remaining = list(data.examenes or ["—"])
    page_idx = 0

    while remaining or page_idx == 0:
        if page_idx > 0:
            c.showPage()
        y = PAGE_H - MARGIN_Y
        x = MARGIN_X

        # Título + Pedido + Paciente: mismo tamaño/formato (Helvetica-Bold 11).
        title_size = 11
        title_line = line * 1.15
        c.setFont("Helvetica-Bold", title_size)
        if page_idx == 0:
            c.drawString(x, y, "TALÓN — LABORATORIO (por orden)")
        else:
            c.drawString(x, y, "TALÓN — LABORATORIO (continuación)")
        y -= line * 0.85
        c.setFont("Helvetica", 7.5)
        c.setFillGray(0.35)
        c.drawString(x, y, "Respaldo impresora común · no reemplaza etiqueta de tubo")
        c.setFillGray(0)
        y -= line * 1.05

        c.setFont("Helvetica-Bold", title_size)
        pedido = f"Pedido: {_texto(data.numero_pedido)}"
        if data.tubo_label:
            pedido = f"{pedido} · {data.tubo_label}"
        if page_idx > 0:
            pedido = f"{pedido} · pág. {page_idx + 1}"
        c.drawString(x, y, _trunc(pedido, 72))
        y -= title_line

        if page_idx == 0:
            c.setFont("Helvetica-Bold", title_size)
            c.drawString(x, y, _trunc(f"Paciente: {_texto(data.paciente_nombre)}", 72))
            y -= title_line * 1.1

            def _campo(label: str, value: str) -> None:
                nonlocal y
                c.setFont("Helvetica-Bold", 8.5)
                c.drawString(x, y, f"{label}:")
                c.setFont("Helvetica", 8.5)
                c.drawString(x + 32 * mm, y, _trunc(value, 78))
                y -= line

            _campo("DNI", data.dni)
            _campo("Obra social", data.obra_social or "—")
            if (data.afiliado or "").strip():
                _campo("N° afiliado", data.afiliado)
            _campo("Lugar", data.lugar)
            _campo("Médico", data.medico)
            _campo("F. solicitud", data.fecha_solicitud or "—")
            _campo("F. extracción", data.fecha_extraccion or "—")
            _campo("Código", data.codigo_barra or "(sin código aún)")
            y -= line * 0.25

        c.setFont("Helvetica-Bold", 9)
        if page_idx == 0:
            c.drawString(x, y, "Exámenes / estudios:")
        else:
            c.drawString(x, y, "Exámenes / estudios (continuación):")
        y -= line

        list_top = y
        max_rows = filas_examenes_hasta_mitad(list_top, exam_line=exam_line)
        cupo_pagina = max_rows * MAX_COLUMNAS_POR_PAGINA
        page_items = remaining[:cupo_pagina]
        remaining = remaining[cupo_pagina:]
        page_cols = columnas_examenes(page_items, max_por_columna=max_rows)
        n_cols = max(1, len(page_cols))
        usable_w = PAGE_W - 2 * MARGIN_X
        col_w = usable_w / n_cols
        max_chars = _max_chars_columna(c, col_w, size=EXAMEN_FONT_SIZE)
        c.setFont("Helvetica", EXAMEN_FONT_SIZE)
        for ci, col_items in enumerate(page_cols):
            cx = MARGIN_X + ci * col_w
            cy = list_top
            for item in col_items:
                if cy < HALF_PAGE_Y:
                    break
                c.drawString(cx + 1.5 * mm, cy, f"• {_trunc(item, max_chars)}")
                cy -= exam_line

        _draw_footer(c)
        page_idx += 1
        if not remaining:
            break


def _render_talones_pdf(talones: list[TalonHalfData]) -> bytes:
    if not talones:
        raise ValueError("Sin datos para talón.")
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for i, data in enumerate(talones):
        if i > 0:
            c.showPage()
        _draw_talon_pages(c, data)
    c.save()
    return buf.getvalue()


def _codigo_barra_orden(muestras: list[Muestra]) -> str:
    codigos = [(m.codigo_barra or "").strip() for m in muestras if (m.codigo_barra or "").strip()]
    if not codigos:
        return ""
    if len(codigos) == 1:
        return codigos[0]
    # Varios tubos: listar para referencia; no generar un talón por tubo.
    joined = " · ".join(codigos)
    return _trunc(joined, 90)


def construir_talon_solicitud(solicitud: SolicitudExamen) -> TalonHalfData:
    """Arma los datos del talón clínico (sin renderizar PDF)."""
    sol = (
        SolicitudExamen.objects.select_related(
            "paciente",
            "medico_interno",
            "consulta_hc__turno__recurso",
        )
        .prefetch_related(
            "tipos_examen",
            "paneles__tipos_examen",
            "resultados__tipo_examen",
            "muestras__tipo_contenedor",
            "muestras__tipo_muestra",
        )
        .get(pk=solicitud.pk)
    )
    from laboratorio.obra_social import obra_social_efectiva
    from laboratorio.orden_cabecera import (
        fecha_extraccion_display,
        fecha_solicitud_display,
    )

    pac_nombre, dni = _fmt_paciente(sol.paciente)
    medico = _fmt_medico(sol.medico_interno)
    examenes = _examenes_solicitud(sol) or ["—"]
    os_txt, afil_txt = obra_social_efectiva(sol)
    muestras = list(sol.muestras.all().order_by("pk"))
    primera = muestras[0] if muestras else None
    n_tubos = len(muestras)
    tubo_label = ""
    if n_tubos == 1:
        tubo_label = "1 tubo"
    elif n_tubos > 1:
        tubo_label = f"{n_tubos} tubos"

    return TalonHalfData(
        titulo="Pedido clínico — talón por orden",
        numero_pedido=sol.numero or str(sol.pk),
        paciente_nombre=pac_nombre,
        dni=dni,
        lugar=_lugar_desde_muestra_o_solicitud(sol, primera),
        medico=medico,
        examenes=examenes,
        codigo_barra=_codigo_barra_orden(muestras),
        tubo_label=tubo_label or ("Sin tubos generados aún" if not muestras else ""),
        fecha_solicitud=fecha_solicitud_display(sol),
        fecha_extraccion=fecha_extraccion_display(sol),
        obra_social=os_txt,
        afiliado=afil_txt,
    )


def generar_talon_solicitud_pdf_bytes(solicitud: SolicitudExamen) -> bytes:
    """Un talón por orden (todos los paneles/exámenes; 1 PDF page-set, no por tubo)."""
    return _render_talones_pdf([construir_talon_solicitud(solicitud)])


def generar_talon_estudio_micro_pdf_bytes(estudio: EstudioMicrobiologia) -> bytes:
    """Un talón por estudio de microbiología (1 muestra de cultivo)."""
    est = (
        EstudioMicrobiologia.objects.select_related(
            "paciente",
            "medico_interno",
            "tipo_cultivo",
            "tipo_muestra_micro",
            "solicitud",
            "consulta_hc__turno__recurso",
        ).get(pk=estudio.pk)
    )
    from laboratorio.obra_social import obra_social_efectiva
    from laboratorio.orden_cabecera import formatear_fecha_extraccion

    pac_nombre, dni = _fmt_paciente(est.paciente)
    codigo = (est.codigo_barra or est.numero or "").strip()
    fecha_sol = formatear_fecha_extraccion(getattr(est, "created_at", None))
    fecha_ext = formatear_fecha_extraccion(
        getattr(est, "fecha_inicio", None)
        or getattr(est, "fecha_programada_toma", None)
        or getattr(est, "created_at", None)
    )
    os_txt, afil_txt = obra_social_efectiva(est)
    talon = TalonHalfData(
        titulo="Pedido microbiología — talón por orden",
        numero_pedido=est.numero or str(est.pk),
        paciente_nombre=pac_nombre,
        dni=dni,
        lugar=_lugar_estudio_micro(est),
        medico=_fmt_medico(est.medico_interno, getattr(est, "medico_externo_nombre", "") or ""),
        examenes=_examenes_micro(est),
        codigo_barra=codigo,
        tubo_label="Cultivo",
        fecha_solicitud=fecha_sol or "—",
        fecha_extraccion=fecha_ext or "—",
        obra_social=os_txt,
        afiliado=afil_txt,
    )
    return _render_talones_pdf([talon])


def auditar_descarga_talon_solicitud(*, actor, solicitud: SolicitudExamen, view: str) -> None:
    log_event(
        action="UPDATE",
        actor=actor,
        entity=solicitud,
        entity_repr=f"laboratorio.SolicitudExamen:{solicitud.pk}",
        after=None,
        module="laboratorio",
        metadata={
            "accion": "talon_pedido_pdf_download",
            "solicitud_id": solicitud.pk,
            "view": view,
        },
    )


def auditar_descarga_talon_micro(*, actor, estudio: EstudioMicrobiologia, view: str) -> None:
    log_event(
        action="UPDATE",
        actor=actor,
        entity=estudio,
        entity_repr=f"laboratorio.EstudioMicrobiologia:{estudio.pk}",
        after=None,
        module="laboratorio",
        metadata={
            "accion": "talon_pedido_pdf_download",
            "estudio_id": estudio.pk,
            "view": view,
        },
    )
