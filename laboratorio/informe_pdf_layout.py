"""
Layout del informe PDF LIMS — formato clínico profesional (referencia ICPL / labs internacionales).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from io import BytesIO
from typing import Any

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from laboratorio.informe_pdf_config import (
    INFORME_LAB_CONFIG,
    INFORME_TYPO,
    LABORATORIO_STATIC,
    MESES_ES,
)
from laboratorio.pdf_logos import draw_logo_cehta, draw_logo_icpl
from laboratorio.models import ResultadoExamen, SolicitudExamen
from laboratorio.orden_grupos_informe import (
    PANEL_HEMOGRAMA,
    GrupoInformeSpec,
    aplicar_orden_grupos,
    construir_grupos_informe,
)
from laboratorio.procedencia_display import resolver_procedencia_solicitud
from laboratorio.ctog import PANEL_CTOG
from laboratorio.proteinograma import PANEL_ELP
from laboratorio.solicitud_cierre import solicitud_resultados_completos

# Códigos de TipoExamen que van al pie del panel (texto libre), no a la tabla
# EXAMEN/RESULTADO/UNIDAD/REFERENCIA. Mismo patrón que ELP_CONC en proteinograma.
CODIGOS_NOTA_PIE_INFORME = frozenset({"OBS"})

# Título/logo + separación + caja de datos del paciente (tipografía +2 pt).
HEADER_HEIGHT = 5.5 * cm
CONTENT_TOP_PAD = 0.25 * cm
# Separación visual entre subtítulo institucional y caja de paciente.
HEADER_PACIENTE_GAP = 0.38 * cm
# Bloque de firmas (altura máx. del PNG) — se dibuja en CADA página.
# 5.0 cm = +25 % sobre 4.0 cm (acumulado +56 % vs 3.2 cm).
FIRMAS_BLOQUE_H = 5.0 * cm
# Espacio razonable entre última fila de esa hoja y las firmas (anti-fraude).
FIRMAS_GAP_ANTES = 0.45 * cm
# Pie de dirección/contacto bajo las firmas.
ADDRESS_ZONE_H = 1.70 * cm
# Reserva mínima bajo el frame de contenido: gap + firmas + dirección.
FOOTER_HEIGHT = FIRMAS_GAP_ANTES + FIRMAS_BLOQUE_H + ADDRESS_ZONE_H
PIE_LINEA_Y = 1.50 * cm
PIE_DIR_Y = 1.18 * cm
PIE_CONTACTO_Y = 0.88 * cm
PIE_PAGINA_Y = 0.48 * cm

# Anchos de columna (total ≈ 17.2 cm útiles en A4 con márgenes 1.8 cm)
COL_EXAMEN = 6.2 * cm
COL_RESULTADO = 2.8 * cm
COL_UNIDAD = 2.0 * cm
COL_REFERENCIA = 6.2 * cm
COL_TOTAL = COL_EXAMEN + COL_RESULTADO + COL_UNIDAD + COL_REFERENCIA

# En el informe PDF, Pro-BNP va solo en una hoja (no aplica a UI / carga).
CODIGO_PROBNP_HOJA_PROPIA = "PROBNP"


@dataclass
class GrupoResultadosPdf:
    key: str
    titulo: str
    resultados: list[ResultadoExamen] = field(default_factory=list)
    panel_codigo: str | None = None


def _grupo_es_solo_probnp(grupo: GrupoResultadosPdf) -> bool:
    """True si el bloque es únicamente Pro-BNP (código PROBNP)."""
    if not grupo.resultados:
        return False
    codigos = {
        (getattr(r.tipo_examen, "codigo", None) or "").strip().upper()
        for r in grupo.resultados
    }
    return codigos == {CODIGO_PROBNP_HOJA_PROPIA}


def _escape(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _asset_path(filename: str | None) -> str | None:
    if not filename:
        return None
    path = LABORATORIO_STATIC / filename
    return str(path) if path.is_file() else None


def _firma_image_reader(path: str) -> ImageReader | None:
    """Carga el PNG de firma sin modificar píxeles (trazo tal cual)."""
    try:
        return ImageReader(path)
    except Exception:
        return None


def _firmas_bloque_dims(usable_width: float) -> tuple[float, float, ImageReader | None, str | None]:
    """Devuelve (ancho, alto, reader, path) del PNG de firmas, o fallback vacío."""
    bloque_path = _asset_path(INFORME_LAB_CONFIG.get("firmas_bloque"))
    if not bloque_path:
        return 0.0, 0.0, None, None
    reader = _firma_image_reader(bloque_path)
    if reader is None:
        return 0.0, 0.0, None, None
    try:
        iw, ih = reader.getSize()
    except Exception:
        iw, ih = 572, 217
    if iw <= 0 or ih <= 0:
        return 0.0, 0.0, None, None
    scale = min(usable_width / float(iw), FIRMAS_BLOQUE_H / float(ih))
    return float(iw) * scale, float(ih) * scale, reader, bloque_path


def formatear_fecha_larga(dt: datetime | date) -> str:
    if isinstance(dt, datetime):
        dt = timezone.localtime(dt).date() if timezone.is_aware(dt) else dt.date()
    return f"{dt.day} de {MESES_ES[dt.month - 1]} de {dt.year}"


def formatear_paciente_apellido_nombre(paciente) -> str:
    ap = (getattr(paciente, "apellido", "") or "").strip().upper()
    nom = (getattr(paciente, "nombre", "") or "").strip().upper()
    if ap and nom:
        return f"{ap}, {nom}"
    return (getattr(paciente, "nombre_completo", "") or "—").upper()


def formatear_edad_paciente(paciente) -> str:
    edad = getattr(paciente, "edad", None)
    if edad is not None:
        return f"{edad} años"
    fn = getattr(paciente, "fecha_nacimiento", None)
    if fn:
        return formatear_fecha_larga(fn)
    return "—"


def _protocolo_display(numero: str | None, pk: int) -> str:
    if not numero:
        return str(pk)
    parts = str(numero).split("-")
    if len(parts) >= 3 and parts[-1].isdigit():
        return str(int(parts[-1]))
    return str(numero)


def _derivante_y_solicitante(procedencia: dict[str, Any]) -> tuple[str, str]:
    tipo = procedencia.get("procedencia_tipo")
    if tipo == "INTERNACION":
        sector = procedencia.get("procedencia_sector") or "Internación"
        return "Internación", sector
    if tipo == "RECURSO":
        ubic = procedencia.get("procedencia_ubicacion") or ""
        if ubic:
            return "Ambulatorio", ubic
        display = procedencia.get("procedencia_display") or "Ambulatorio"
        for token in ("CEHTA", "ICPL"):
            if token in display.upper():
                return "Ambulatorio", token
        return "Ambulatorio", display[:28]
    return "—", (procedencia.get("procedencia_display") or "—")[:28]


def agrupar_resultados_por_panel(
    solicitud: SolicitudExamen,
    resultados: list[ResultadoExamen],
) -> list[GrupoResultadosPdf]:
    specs = construir_grupos_informe(solicitud, resultados)
    orden = getattr(solicitud, "orden_grupos_informe", None) or []
    ordered: list[GrupoInformeSpec] = aplicar_orden_grupos(specs, orden if orden else None)
    return [
        GrupoResultadosPdf(
            key=g.key,
            titulo=g.titulo,
            resultados=g.resultados,
            panel_codigo=g.panel_codigo,
        )
        for g in ordered
    ]


def _referencia_texto(res: ResultadoExamen) -> str | None:
    snap = (res.rango_referencia_snapshot or "").strip()
    if snap:
        return snap
    te = res.tipo_examen
    txt = (getattr(te, "rango_referencia_texto", None) or "").strip()
    if txt:
        return txt
    vmin = res.rango_min_snapshot if res.rango_min_snapshot is not None else getattr(te, "rango_min", None)
    vmax = res.rango_max_snapshot if res.rango_max_snapshot is not None else getattr(te, "rango_max", None)
    if vmin is not None and vmax is not None:
        return f"{vmin} - {vmax}"
    return None


def _campos_detalle_lista(res: ResultadoExamen) -> list[dict[str, str]]:
    """Campos extra del catálogo (snapshot preferido). Lista de {etiqueta, valor}."""
    snap = getattr(res, "campos_detalle_snapshot", None)
    if isinstance(snap, list) and snap:
        out: list[dict[str, str]] = []
        for item in snap:
            if not isinstance(item, dict):
                continue
            etiqueta = str(item.get("etiqueta") or "").strip()
            valor = str(item.get("valor") or "").strip()
            if etiqueta:
                out.append({"etiqueta": etiqueta, "valor": valor})
        if out:
            return out
    te = res.tipo_examen
    raw = getattr(te, "campos_detalle", None) or []
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        etiqueta = str(item.get("etiqueta") or "").strip()
        valor = str(item.get("valor") or "").strip()
        if etiqueta:
            out.append({"etiqueta": etiqueta, "valor": valor})
    return out


def _tabla_interpretacion_data(res: ResultadoExamen) -> dict[str, Any] | None:
    """Tabla de interpretación (snapshot preferido)."""
    for candidate in (
        getattr(res, "tabla_interpretacion_snapshot", None),
        getattr(res.tipo_examen, "tabla_interpretacion", None),
    ):
        if not isinstance(candidate, dict):
            continue
        columnas = candidate.get("columnas")
        filas = candidate.get("filas")
        if isinstance(columnas, list) and columnas:
            return {
                "titulo": str(candidate.get("titulo") or "").strip(),
                "columnas": [str(c).strip() for c in columnas],
                "filas": [
                    [str(c).strip() for c in (fila if isinstance(fila, list) else [])]
                    for fila in (filas if isinstance(filas, list) else [])
                ],
            }
    return None


def _metodo_texto(res: ResultadoExamen) -> str | None:
    # FGe: ecuación concreta del cálculo (calculo_meta) sobre el método genérico del catálogo.
    meta = getattr(res, "calculo_meta", None) or {}
    if isinstance(meta, dict):
        ecuacion = (meta.get("ecuacion") or "").strip()
        if ecuacion:
            return f"Calculado ({ecuacion})"
    te = res.tipo_examen
    directo = (getattr(te, "metodo", None) or "").strip()
    if directo:
        return directo
    codigo = (getattr(te, "codigo", None) or "").strip().upper()
    cfg = INFORME_LAB_CONFIG.get("metodos_por_codigo") or {}
    if codigo and codigo in cfg:
        metodo = (cfg[codigo] or "").strip()
        return metodo or None
    default = (INFORME_LAB_CONFIG.get("metodo_default") or "").strip()
    return default or None


def _material_texto(res: ResultadoExamen) -> str | None:
    if res.muestra_id and getattr(res, "muestra", None):
        tm = getattr(res.muestra, "tipo_muestra", None)
        if tm:
            return tm.nombre
    te = res.tipo_examen
    tm_req = getattr(te, "tipo_muestra_requerida", None)
    if tm_req:
        return tm_req.nombre
    return None


def _valor_y_unidad(
    res: ResultadoExamen,
    *,
    valores_por_codigo: dict[str, Any] | None = None,
) -> tuple[str, str]:
    from decimal import Decimal, InvalidOperation

    from laboratorio.calculos_derivados import (
        FORMULA_LEUCO_CODIGOS,
        RESULTADO_NO_CALCULABLE,
        calc_absoluto_formula,
        format_valor_formula_leuco_con_absoluto,
    )

    valor = (res.valor_obtenido or "").strip() or "—"
    if valor == RESULTADO_NO_CALCULABLE:
        return valor, ""
    unidad = (res.unidad or res.tipo_examen.unidad_default or "").strip()
    codigo = (getattr(res.tipo_examen, "codigo", None) or "").strip().upper()
    if codigo in FORMULA_LEUCO_CODIGOS and valores_por_codigo:
        pct = res.valor_numerico
        if pct is None and valor not in ("", "—"):
            try:
                pct = Decimal(str(valor))
            except (InvalidOperation, TypeError, ValueError):
                pct = None
        leuco = valores_por_codigo.get("LEUCO")
        if pct is not None and leuco is not None:
            absoluto = calc_absoluto_formula(Decimal(str(pct)), Decimal(str(leuco)))
            if absoluto is not None:
                # «45% · abs. …/mm³» — el % va con el porcentaje cargado.
                valor = format_valor_formula_leuco_con_absoluto(valor, absoluto)
                unidad = ""
    return valor, unidad


def _nombre_validador(resultados: list[ResultadoExamen]) -> tuple[str | None, datetime | None]:
    for res in resultados:
        if res.validado_por_id and res.fecha_validacion:
            user = res.validado_por
            nombre = ""
            if user is not None:
                full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
                nombre = full or getattr(user, "username", "") or str(user)
            return nombre or None, res.fecha_validacion
    for res in resultados:
        if res.validado_por_id:
            user = res.validado_por
            nombre = ""
            if user is not None:
                full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
                nombre = full or getattr(user, "username", "") or str(user)
            return nombre or None, res.fecha_validacion
    return None, None


class _InformeIcplDoc(BaseDocTemplate):
    def __init__(self, buffer, ctx: dict[str, Any], **kwargs):
        self.ctx = ctx
        # Y del cursor tras el último flowable de cada página (coords canvas).
        self._y_bajo_contenido: dict[int, float] = {}
        super().__init__(buffer, **kwargs)
        # Reserva FOOTER_HEIGHT para firmas+dirección en hojas llenas; en hojas
        # cortas las firmas “flotan” justo bajo el último examen (misma distancia).
        frame = Frame(
            self.leftMargin,
            self.bottomMargin + FOOTER_HEIGHT,
            self.width,
            self.height - FOOTER_HEIGHT,
            id="content",
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        self.addPageTemplates(
            [
                PageTemplate(
                    id="All",
                    frames=[frame],
                    onPageEnd=self._on_page,
                )
            ]
        )

    def afterFlowable(self, flowable):
        """Registra hasta dónde bajó el contenido en la página actual."""
        if isinstance(flowable, PageBreak):
            return
        fr = getattr(self, "frame", None)
        if fr is None:
            return
        try:
            self._y_bajo_contenido[int(self.page)] = float(fr._y)
        except Exception:
            return

    def _dibujar_firmas_bajo_contenido(self, canvas, doc, y_bajo_contenido: float) -> None:
        """Firmas en cada hoja, a FIRMAS_GAP_ANTES bajo la última fila de esa hoja."""
        cfg = INFORME_LAB_CONFIG
        w, _h = A4
        usable_w = w - doc.leftMargin - doc.rightMargin
        dw, dh, reader, _path = _firmas_bloque_dims(usable_w)
        min_firma_bottom = PIE_LINEA_Y + 0.22 * cm

        if reader is not None and dw > 0 and dh > 0:
            # fr._y ya está debajo del último flowable; sumamos el gap pedido.
            firma_bottom = y_bajo_contenido - FIRMAS_GAP_ANTES - dh
            if firma_bottom < min_firma_bottom:
                firma_bottom = min_firma_bottom
            x = doc.leftMargin + (usable_w - dw) / 2.0
            try:
                canvas.drawImage(
                    reader,
                    x,
                    firma_bottom,
                    width=dw,
                    height=dh,
                    mask="auto",
                )
                return
            except Exception:
                pass

        # Fallback tipográfico.
        firmas = cfg.get("firmas") or []
        if not firmas:
            return
        slot_w = usable_w / max(len(firmas), 1)
        y_nombre = max(y_bajo_contenido - FIRMAS_GAP_ANTES - 0.55 * cm, min_firma_bottom + 0.55 * cm)
        for i, firma in enumerate(firmas):
            cx = doc.leftMargin + slot_w * i + slot_w / 2
            canvas.setFont("Helvetica", 8)
            canvas.setFillColor(colors.black)
            canvas.drawCentredString(cx, y_nombre, firma.get("nombre", ""))
            canvas.drawCentredString(cx, y_nombre - 0.32 * cm, f"M.P. {firma.get('mp', '')}")

    def _on_page(self, canvas, doc):
        ctx = self.ctx
        cfg = INFORME_LAB_CONFIG
        typo = INFORME_TYPO
        w, h = A4
        canvas.saveState()

        frame_bottom = doc.bottomMargin + FOOTER_HEIGHT
        y_bajo = self._y_bajo_contenido.get(int(doc.page), frame_bottom)

        # Limpiar encabezado y banda inferior (dirección + zona de firmas en hoja llena).
        # Las firmas flotantes (hoja corta) quedan por encima de frame_bottom y no se borran.
        canvas.setFillColor(colors.white)
        canvas.setStrokeColor(colors.white)
        canvas.rect(0, h - HEADER_HEIGHT - 0.15 * cm, w, HEADER_HEIGHT + 0.15 * cm, fill=1, stroke=0)
        canvas.rect(0, 0, w, frame_bottom, fill=1, stroke=0)
        canvas.setFillColor(colors.black)
        canvas.setStrokeColor(colors.black)

        # Misma composición que el pedido papel: ICPL izquierda + CEHTA derecha.
        logo_h = 1.45 * cm
        logo_y = h - 2.15 * cm
        draw_logo_icpl(canvas, doc.leftMargin, logo_y, 2.8 * cm, logo_h)
        draw_logo_cehta(canvas, w - doc.rightMargin, logo_y, 3.2 * cm, logo_h)

        canvas.setFont("Helvetica-Bold", 12)
        canvas.drawCentredString(w / 2, h - 1.25 * cm, cfg["titulo"])

        subtitulo = cfg.get("subtitulo_informe") or "Informe de resultados"
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor(typo["color_meta"]))
        canvas.drawCentredString(w / 2, h - 1.65 * cm, subtitulo.upper())
        canvas.setFillColor(colors.black)

        # Separación clara entre bloque institucional (logo/título) y datos del paciente.
        box_top = h - 1.95 * cm - HEADER_PACIENTE_GAP
        box_bottom = h - HEADER_HEIGHT + 0.22 * cm
        box_h = box_top - box_bottom
        canvas.setFillColor(colors.HexColor(typo["color_panel_bg"]))
        canvas.rect(doc.leftMargin, box_bottom, w - doc.leftMargin - doc.rightMargin, box_h, fill=1, stroke=0)
        canvas.setStrokeColor(colors.HexColor(typo["color_rule"]))
        canvas.setLineWidth(0.5)
        canvas.rect(doc.leftMargin, box_bottom, w - doc.leftMargin - doc.rightMargin, box_h, fill=0, stroke=1)

        mid_x = w / 2 + 0.15 * cm
        y = box_top - 0.48 * cm
        label_w = 3.1 * cm
        row_step = 0.44 * cm

        def row(label: str, value: str, x: float, yy: float, bold_value: bool = False):
            canvas.setFont("Helvetica", typo["header_label"])
            canvas.setFillColor(colors.HexColor(typo["color_meta"]))
            canvas.drawString(x, yy, label)
            canvas.setFillColor(colors.black)
            canvas.setFont("Helvetica-Bold" if bold_value else "Helvetica", typo["header_value"])
            canvas.drawString(x + label_w, yy, value[:40])

        row("Protocolo Nº", ctx["protocolo"], doc.leftMargin + 0.25 * cm, y, bold_value=True)
        row("Paciente", ctx["paciente"], mid_x, y, bold_value=True)
        y -= row_step
        row("Solicitante", ctx["solicitado_por"], doc.leftMargin + 0.25 * cm, y)
        row("Historia clínica", ctx["historia_clinica"], mid_x, y)
        y -= row_step
        row("F. solicitud", ctx["fecha"], doc.leftMargin + 0.25 * cm, y)
        row("Documento", ctx["documento"], mid_x, y)
        y -= row_step
        row("F. extracción", ctx.get("fecha_extraccion") or "—", doc.leftMargin + 0.25 * cm, y)
        row("Edad / F. nac.", ctx["fecha_nac"], mid_x, y)
        y -= row_step
        row("Derivante", ctx["derivante"], doc.leftMargin + 0.25 * cm, y)

        canvas.setLineWidth(0.8)
        canvas.line(doc.leftMargin, box_bottom - 0.08 * cm, w - doc.rightMargin, box_bottom - 0.08 * cm)

        # Firmas en todas las hojas, pegadas al último contenido de esa hoja.
        self._dibujar_firmas_bajo_contenido(canvas, doc, y_bajo)

        canvas.setStrokeColor(colors.HexColor(typo["color_rule"]))
        canvas.setLineWidth(0.4)
        canvas.line(doc.leftMargin, PIE_LINEA_Y, w - doc.rightMargin, PIE_LINEA_Y)

        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor(typo["color_meta"]))
        canvas.drawCentredString(w / 2, PIE_DIR_Y, cfg["direccion_linea"])
        canvas.drawCentredString(w / 2, PIE_CONTACTO_Y, cfg["contacto_linea"])
        canvas.setFillColor(colors.black)

        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(w - doc.rightMargin, PIE_PAGINA_Y, f"Página {doc.page}")

        canvas.restoreState()


def _styles() -> dict[str, ParagraphStyle]:
    typo = INFORME_TYPO
    meta_color = colors.HexColor(typo["color_meta"])
    return {
        "panel": ParagraphStyle(
            "PanelTitle",
            fontName="Helvetica-Bold",
            fontSize=typo["panel_title"],
            leading=typo["panel_title"] + 2,
            spaceBefore=8,
            spaceAfter=2,
            textColor=colors.black,
        ),
        "panel_meta": ParagraphStyle(
            "PanelMeta",
            fontName="Helvetica",
            fontSize=typo["panel_meta"],
            leading=typo["panel_meta"] + 2,
            textColor=meta_color,
            spaceAfter=4,
        ),
        "exam_title": ParagraphStyle(
            "ExamTitle",
            fontName="Helvetica-Bold",
            fontSize=typo["exam_title"],
            leading=typo["exam_title"] + 2,
            alignment=TA_LEFT,
        ),
        "exam_meta": ParagraphStyle(
            "ExamMeta",
            fontName="Helvetica",
            fontSize=typo["exam_meta"],
            leading=typo["exam_meta"] + 1.5,
            textColor=meta_color,
            alignment=TA_LEFT,
            spaceBefore=1,
            spaceAfter=0,
        ),
        "result_value": ParagraphStyle(
            "ResultValue",
            fontName="Helvetica-Bold",
            fontSize=typo["result_value"],
            leading=typo["result_value"] + 2,
            alignment=TA_RIGHT,
        ),
        "result_unit": ParagraphStyle(
            "ResultUnit",
            fontName="Helvetica",
            fontSize=typo["result_unit"],
            leading=typo["result_unit"] + 2,
            alignment=TA_RIGHT,
            textColor=meta_color,
        ),
        "result_ref": ParagraphStyle(
            "ResultRef",
            fontName="Helvetica",
            fontSize=typo["exam_meta"],
            leading=typo["exam_meta"] + 1.5,
            textColor=meta_color,
            alignment=TA_LEFT,
        ),
        "table_header": ParagraphStyle(
            "TableHeader",
            fontName="Helvetica-Bold",
            fontSize=typo["table_header"],
            leading=typo["table_header"] + 2,
            textColor=meta_color,
            alignment=TA_LEFT,
        ),
        # Misma alineación que los valores (derecha) para centrarlos visualmente en la columna.
        "table_header_resultado": ParagraphStyle(
            "TableHeaderResultado",
            fontName="Helvetica-Bold",
            fontSize=typo["table_header"],
            leading=typo["table_header"] + 2,
            textColor=meta_color,
            alignment=TA_RIGHT,
        ),
        "table_header_unidad": ParagraphStyle(
            "TableHeaderUnidad",
            fontName="Helvetica-Bold",
            fontSize=typo["table_header"],
            leading=typo["table_header"] + 2,
            textColor=meta_color,
            alignment=TA_RIGHT,
        ),
        "validation_block": ParagraphStyle(
            "ValidationBlock",
            fontName="Helvetica",
            fontSize=typo["exam_meta"],
            leading=typo["exam_meta"] + 2,
            textColor=colors.black,
            spaceBefore=10,
            spaceAfter=4,
        ),
        "empty": ParagraphStyle(
            "Empty",
            fontName="Helvetica-Oblique",
            fontSize=typo["exam_meta"],
            textColor=meta_color,
        ),
        "partial_banner": ParagraphStyle(
            "PartialBanner",
            fontName="Helvetica-Bold",
            fontSize=typo["panel_title"],
            leading=typo["panel_title"] + 2,
            textColor=colors.HexColor("#B45309"),
            spaceAfter=6,
        ),
        "observaciones_title": ParagraphStyle(
            "ObservacionesTitle",
            fontName="Helvetica-Bold",
            fontSize=typo["panel_title"],
            leading=typo["panel_title"] + 2,
            spaceBefore=10,
            spaceAfter=2,
        ),
        "observaciones": ParagraphStyle(
            "ObservacionesInforme",
            fontName="Helvetica",
            fontSize=typo["exam_title"],
            leading=typo["exam_title"] + 2,
            spaceBefore=2,
            spaceAfter=4,
        ),
    }


def _celda_examen(
    res: ResultadoExamen,
    styles: dict[str, ParagraphStyle],
    *,
    omitir_metodo: bool = False,
    fecha_extraccion: str | None = None,
) -> list[Any]:
    nombre = _escape((res.tipo_examen.nombre or "").upper())
    parts: list[Any] = [Paragraph(nombre, styles["exam_title"])]

    ext = (fecha_extraccion or "").strip()
    if ext and ext != "—":
        parts.append(
            Paragraph(f"Fecha de Extracción: {_escape(ext)}", styles["exam_meta"])
        )

    if not omitir_metodo:
        metodo = _metodo_texto(res)
        if metodo:
            parts.append(Paragraph(f"Método: {_escape(metodo)}", styles["exam_meta"]))

    for campo in _campos_detalle_lista(res):
        etiqueta = campo["etiqueta"]
        valor = campo["valor"]
        texto = f"{etiqueta}: {valor}" if valor else f"{etiqueta}:"
        parts.append(Paragraph(_escape(texto), styles["exam_meta"]))

    return parts


def _tabla_encabezado_columnas(styles: dict[str, ParagraphStyle]) -> Table:
    tbl = Table(
        [
            [
                Paragraph("EXAMEN", styles["table_header"]),
                Paragraph("RESULTADO", styles["table_header_resultado"]),
                Paragraph("UNIDAD", styles["table_header_unidad"]),
                Paragraph("REFERENCIA", styles["table_header"]),
            ]
        ],
        colWidths=[COL_EXAMEN, COL_RESULTADO, COL_UNIDAD, COL_REFERENCIA],
    )
    tbl.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.HexColor(INFORME_TYPO["color_rule"])),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("ALIGN", (1, 0), (2, 0), "RIGHT"),
                ("RIGHTPADDING", (1, 0), (2, 0), 6),
            ]
        )
    )
    return tbl


def _fila_resultado(
    res: ResultadoExamen,
    styles: dict[str, ParagraphStyle],
    *,
    valores_por_codigo: dict[str, Any] | None = None,
    omitir_metodo: bool = False,
    fecha_extraccion: str | None = None,
) -> Table:
    valor, unidad = _valor_y_unidad(res, valores_por_codigo=valores_por_codigo)
    ref = _referencia_texto(res) or "—"

    left_parts = _celda_examen(
        res,
        styles,
        omitir_metodo=omitir_metodo,
        fecha_extraccion=fecha_extraccion,
    )
    left = Table(
        [[p] for p in left_parts],
        colWidths=[COL_EXAMEN - 0.15 * cm],
    )
    left.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    row = Table(
        [
            [
                left,
                Paragraph(_escape(valor), styles["result_value"]),
                Paragraph(_escape(unidad or "—"), styles["result_unit"]),
                Paragraph(_escape(ref), styles["result_ref"]),
            ]
        ],
        colWidths=[COL_EXAMEN, COL_RESULTADO, COL_UNIDAD, COL_REFERENCIA],
    )
    row.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (0, 0), 2),
                ("RIGHTPADDING", (1, 0), (2, 0), 6),
                ("ALIGN", (1, 0), (2, 0), "RIGHT"),
            ]
        )
    )
    return row


def _valores_por_codigo(resultados: list[ResultadoExamen]) -> dict[str, Any]:
    valores: dict[str, Any] = {}
    for res in resultados:
        codigo = (getattr(res.tipo_examen, "codigo", None) or "").strip().upper()
        if not codigo:
            continue
        num = res.valor_numerico
        if num is None and (res.valor_obtenido or "").strip():
            from decimal import Decimal, InvalidOperation

            try:
                num = Decimal(str(res.valor_obtenido).strip())
            except (InvalidOperation, TypeError, ValueError):
                num = None
        valores[codigo] = num
    return valores


def _codigo_tipo_examen(res: ResultadoExamen) -> str:
    return (getattr(getattr(res, "tipo_examen", None), "codigo", None) or "").strip().upper()


def _es_nota_pie_informe(res: ResultadoExamen) -> bool:
    """True si el resultado es nota de texto al pie (p. ej. OBS), no fila de tabla."""
    return _codigo_tipo_examen(res) in CODIGOS_NOTA_PIE_INFORME


def _partir_analitos_y_notas_pie(
    resultados: list[ResultadoExamen],
) -> tuple[list[ResultadoExamen], list[str]]:
    analitos: list[ResultadoExamen] = []
    notas: list[str] = []
    for res in resultados:
        if _es_nota_pie_informe(res):
            texto = (res.valor_obtenido or "").strip()
            if texto:
                notas.append(texto)
            continue
        analitos.append(res)
    return analitos, notas


def _append_observaciones_panel(
    flow: list[Any],
    notas: list[str],
    styles: dict[str, ParagraphStyle],
) -> None:
    """Pie de panel estilo proteinograma (ELP_CONC): título + texto a ancho completo."""
    if not notas:
        return
    texto = "\n".join(notas)
    flow.append(Paragraph("Observaciones:", styles["observaciones_title"]))
    flow.append(
        Paragraph(_escape(texto).replace("\n", "<br/>"), styles["observaciones"])
    )


def _append_tabla_interpretacion(
    flow: list[Any],
    res: ResultadoExamen,
    styles: dict[str, ParagraphStyle],
) -> None:
    """Tabla configurable debajo del resultado (ancho completo del informe)."""
    data = _tabla_interpretacion_data(res)
    if not data:
        return
    titulo = data.get("titulo") or ""
    columnas = data["columnas"]
    filas = data["filas"]
    n = len(columnas)
    if n < 1:
        return

    if titulo:
        flow.append(Paragraph(_escape(f"{titulo}:"), styles["exam_meta"]))

    col_w = COL_TOTAL / n
    header = [Paragraph(_escape(c), styles["table_header"]) for c in columnas]
    body = [
        [Paragraph(_escape(celda), styles["exam_meta"]) for celda in fila]
        for fila in filas
        if len(fila) == n
    ]
    tbl = Table([header] + body, colWidths=[col_w] * n)
    tbl.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor(INFORME_TYPO["color_rule"])),
                ("LINEBELOW", (0, 1), (-1, -1), 0.2, colors.HexColor("#DDDDDD")),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    flow.append(tbl)
    flow.append(Spacer(1, 0.12 * cm))


def _bloque_panel(
    grupo: GrupoResultadosPdf,
    styles: dict[str, ParagraphStyle],
    *,
    valores_por_codigo: dict[str, Any] | None = None,
    mostrar_encabezado_columnas: bool = True,
    fechas_extraccion_por_resultado: dict[int, str] | None = None,
) -> list[Any]:
    """Bloque de resultados. Encabezado de sección solo si es perfil/panel."""
    flow: list[Any] = []
    es_perfil = bool(grupo.panel_codigo)
    fechas_ext = fechas_extraccion_por_resultado or {}
    analitos, notas_pie = _partir_analitos_y_notas_pie(list(grupo.resultados or []))

    if es_perfil:
        panel_header = Table(
            [[Paragraph(_escape(grupo.titulo), styles["panel"])]],
            colWidths=[COL_TOTAL],
        )
        panel_header.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(INFORME_TYPO["color_panel_bg"])),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.8, colors.HexColor(INFORME_TYPO["color_rule"])),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        flow.append(panel_header)

        materiales = []
        for res in analitos:
            mat = _material_texto(res)
            if mat and mat not in materiales:
                materiales.append(mat)
        if materiales:
            mat_txt = " · ".join(materiales)
            flow.append(Paragraph(f"Material: {_escape(mat_txt)}", styles["panel_meta"]))

        metodos: list[str] = []
        for res in analitos:
            metodo = _metodo_texto(res)
            if metodo and metodo not in metodos:
                metodos.append(metodo)
        metodo_panel = metodos[0] if len(metodos) == 1 else None
        if metodo_panel:
            flow.append(Paragraph(f"Método: {_escape(metodo_panel)}", styles["panel_meta"]))

        flow.append(Spacer(1, 0.08 * cm))
    else:
        metodo_panel = None

    if mostrar_encabezado_columnas and analitos:
        flow.append(_tabla_encabezado_columnas(styles))

    vals = valores_por_codigo
    if vals is None:
        vals = _valores_por_codigo(analitos)

    for res in analitos:
        flow.append(
            _fila_resultado(
                res,
                styles,
                valores_por_codigo=vals,
                omitir_metodo=bool(metodo_panel),
                fecha_extraccion=fechas_ext.get(res.pk),
            )
        )
        _append_tabla_interpretacion(flow, res, styles)

    _append_observaciones_panel(flow, notas_pie, styles)

    if es_perfil:
        flow.append(Spacer(1, 0.25 * cm))
    return [KeepTogether(flow)] if es_perfil else flow


def _bloque_validacion(
    solicitud: SolicitudExamen,
    resultados: list[ResultadoExamen],
    styles: dict[str, ParagraphStyle],
) -> list[Any]:
    flow: list[Any] = []
    nombre, fecha = _nombre_validador(resultados)
    if solicitud.estado == "FINALIZADO" and (nombre or fecha):
        fecha_txt = ""
        if fecha:
            fecha_txt = timezone.localtime(fecha).strftime("%d/%m/%Y %H:%M") if timezone.is_aware(fecha) else fecha.strftime("%d/%m/%Y %H:%M")
        partes = ["Resultados validados para emisión."]
        if nombre:
            partes.append(f"Validado por: {nombre}.")
        if fecha_txt:
            partes.append(f"Fecha de validación: {fecha_txt}.")
        flow.append(Paragraph(" ".join(partes), styles["validation_block"]))
    return flow


def construir_story_icpl(
    solicitud: SolicitudExamen,
    resultados: list[ResultadoExamen],
    *,
    estudios_micro: list | None = None,
) -> list[Any]:
    styles = _styles()
    story: list[Any] = []
    es_parcial = (
        solicitud.estado == "INFORMADO_PARCIAL"
        or not solicitud_resultados_completos(solicitud)
    )
    if es_parcial:
        story.append(
            Paragraph(
                "INFORME PARCIAL — algunos resultados están pendientes de completar o validar.",
                styles["partial_banner"],
            )
        )
        story.append(Spacer(1, 0.15 * cm))
    elif solicitud.estado != "FINALIZADO":
        story.append(
            Paragraph(
                "BORRADOR — resultados aún no validados para emisión oficial.",
                styles["partial_banner"],
            )
        )
        story.append(Spacer(1, 0.15 * cm))

    grupos = agrupar_resultados_por_panel(solicitud, resultados)
    obs = (getattr(solicitud, "observaciones", None) or "").strip()
    conclusion_hemo_insertada = False
    vals_global = _valores_por_codigo(list(resultados))

    from laboratorio.orden_cabecera import fecha_extraccion_de_resultado_display

    try:
        muestras_orden = list(solicitud.muestras.all())
    except Exception:
        muestras_orden = []
    fechas_ext_por_res = {
        r.pk: fecha_extraccion_de_resultado_display(r, muestras=muestras_orden)
        for r in resultados
    }

    if not grupos:
        story.append(Paragraph("Sin resultados registrados.", styles["empty"]))
    else:
        # Encabezado de columnas una sola vez al inicio de una racha de sueltos
        # (los perfiles ya lo incluyen en su bloque).
        needs_suelto_header = True
        hubo_bloque_resultado = False
        for idx, grupo in enumerate(grupos):
            es_probnp = _grupo_es_solo_probnp(grupo)
            # Pro-BNP: hoja propia respecto de otros exámenes (no de la validación final).
            if es_probnp and hubo_bloque_resultado:
                story.append(PageBreak())
                needs_suelto_header = True

            es_perfil = bool(grupo.panel_codigo)
            if es_perfil and grupo.panel_codigo == PANEL_ELP:
                from laboratorio.proteinograma_pdf import bloque_proteinograma

                story.extend(
                    bloque_proteinograma(
                        grupo,
                        styles,
                        valores_por_codigo=vals_global,
                        fechas_extraccion_por_resultado=fechas_ext_por_res,
                    )
                )
                needs_suelto_header = True
            elif es_perfil and grupo.panel_codigo == PANEL_CTOG:
                from laboratorio.ctog_pdf import bloque_ctog

                story.extend(
                    bloque_ctog(
                        grupo,
                        styles,
                        fechas_extraccion_por_resultado=fechas_ext_por_res,
                    )
                )
                needs_suelto_header = True
            elif es_perfil:
                story.extend(
                    _bloque_panel(
                        grupo,
                        styles,
                        valores_por_codigo=vals_global,
                        fechas_extraccion_por_resultado=fechas_ext_por_res,
                    )
                )
                needs_suelto_header = True
            else:
                story.extend(
                    _bloque_panel(
                        grupo,
                        styles,
                        valores_por_codigo=vals_global,
                        mostrar_encabezado_columnas=needs_suelto_header,
                        fechas_extraccion_por_resultado=fechas_ext_por_res,
                    )
                )
                needs_suelto_header = False
            hubo_bloque_resultado = True

            if obs and grupo.panel_codigo == PANEL_HEMOGRAMA and not conclusion_hemo_insertada:
                story.append(Spacer(1, 0.2 * cm))
                story.append(
                    Paragraph("CONCLUSIÓN / OBSERVACIONES (HEMOGRAMA)", styles["observaciones_title"])
                )
                story.append(
                    Paragraph(_escape(obs).replace("\n", "<br/>"), styles["observaciones"])
                )
                conclusion_hemo_insertada = True
                needs_suelto_header = True

            # Si hay más exámenes después de Pro-BNP, cerrar su hoja.
            # Validación / observaciones finales quedan en la última hoja de exámenes
            # (no generar una página solo con el pie de validación).
            if es_probnp and idx < len(grupos) - 1:
                story.append(PageBreak())
                needs_suelto_header = True

    if estudios_micro:
        story.append(Spacer(1, 0.3 * cm))
        story.append(Paragraph("MICROBIOLOGÍA", styles["panel"]))
        for est in estudios_micro:
            story.append(
                Paragraph(
                    _escape(
                        f"{est.numero or est.pk} — {est.get_tipo_estudio_display()} — "
                        f"{est.get_estado_display()}"
                    ),
                    styles["exam_meta"],
                )
            )

    if obs and not conclusion_hemo_insertada:
        story.append(Spacer(1, 0.25 * cm))
        story.append(Paragraph("CONCLUSIÓN / OBSERVACIONES", styles["observaciones_title"]))
        story.append(Paragraph(_escape(obs).replace("\n", "<br/>"), styles["observaciones"]))

    story.extend(_bloque_validacion(solicitud, resultados, styles))
    return story


def preparar_contexto_encabezado(solicitud: SolicitudExamen) -> dict[str, Any]:
    from laboratorio.orden_cabecera import fecha_extraccion_display

    paciente = solicitud.paciente
    procedencia = resolver_procedencia_solicitud(solicitud)
    solicitado, derivante = _derivante_y_solicitante(procedencia)
    hc = ""
    if solicitud.consulta_hc_id:
        hc = str(solicitud.consulta_hc_id)

    return {
        "protocolo": _protocolo_display(solicitud.numero, solicitud.pk),
        "solicitado_por": solicitado,
        "derivante": derivante,
        "fecha": formatear_fecha_larga(solicitud.fecha_solicitud),
        "fecha_extraccion": fecha_extraccion_display(solicitud),
        "paciente": formatear_paciente_apellido_nombre(paciente),
        "historia_clinica": hc or "—",
        "documento": str(getattr(paciente, "dni", "") or "—"),
        "fecha_nac": formatear_edad_paciente(paciente),
    }


def generar_pdf_icpl_bytes(
    solicitud: SolicitudExamen,
    resultados: list[ResultadoExamen],
    *,
    estudios_micro: list | None = None,
) -> bytes:
    buffer = BytesIO()
    ctx = preparar_contexto_encabezado(solicitud)
    doc = _InformeIcplDoc(
        buffer,
        ctx,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=HEADER_HEIGHT + CONTENT_TOP_PAD,
        bottomMargin=1.0 * cm,
        title=f"Informe {ctx['protocolo']}",
    )
    story = construir_story_icpl(solicitud, resultados, estudios_micro=estudios_micro)
    doc.build(story)
    return buffer.getvalue()


def generar_pdf_icpl_desde_contexto(ctx: dict[str, Any], story: list[Any]) -> bytes:
    """PDF con encabezado/pie ICPL y cuerpo arbitrario (p. ej. informe micro)."""
    buffer = BytesIO()
    doc = _InformeIcplDoc(
        buffer,
        ctx,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=HEADER_HEIGHT + CONTENT_TOP_PAD,
        bottomMargin=1.0 * cm,
        title=f"Informe {ctx.get('protocolo') or ''}".strip(),
    )
    doc.build(story)
    return buffer.getvalue()


def estilos_informe_icpl() -> dict[str, ParagraphStyle]:
    """Estilos tipográficos del informe (reutilizables fuera del layout LIMS)."""
    return _styles()


def escape_texto_informe(text: str) -> str:
    return _escape(text)


# Superíndices Unicode fuera de WinAnsi (Helvetica) → tofu/cuadrados negros en PDF.
_SUPERINDICES_PDF = {
    "⁰": "0",
    "¹": "1",
    "²": "2",
    "³": "3",
    "⁴": "4",
    "⁵": "5",
    "⁶": "6",
    "⁷": "7",
    "⁸": "8",
    "⁹": "9",
    "⁺": "+",
    "⁻": "-",
}


def escape_texto_informe_con_superindices(text: str) -> str:
    """
    Escape XML/HTML para Paragraph + convierte superíndices Unicode a <super>
    (Helvetica/WinAnsi no tiene ⁴/⁵; sin esto el PDF muestra cuadrados negros).
    También normaliza ≥/≤ y guiones tipográficos a ASCII seguro.
    """
    s = str(text or "")
    s = (
        s.replace("≥", ">=")
        .replace("≤", "<=")
        .replace("–", "-")
        .replace("—", "-")
    )
    escaped = _escape(s)
    parts: list[str] = []
    for ch in escaped:
        digito = _SUPERINDICES_PDF.get(ch)
        if digito is not None:
            parts.append(f"<super>{digito}</super>")
        else:
            parts.append(ch)
    return "".join(parts)
