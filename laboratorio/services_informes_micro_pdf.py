"""
PDF de informe microbiológico clínico — generación en memoria (formato ICPL).

Vista derivada. No modifica estado ni persiste archivos.
Preferencia: FINAL EMITIDO/VALIDADO; si no hay, PRELIMINAR EMITIDO.
"""
from __future__ import annotations

import re
from typing import Any

from django.db.models import Q
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from auditoria.audit_service import log_event
from laboratorio.informe_pdf_layout import (
    escape_texto_informe_con_superindices,
    estilos_informe_icpl,
    formatear_edad_paciente,
    formatear_fecha_larga,
    formatear_paciente_apellido_nombre,
    generar_pdf_icpl_desde_contexto,
)
from laboratorio.models_microbiologia import (
    Antibiograma,
    EstudioMicrobiologia,
    InformeMicrobiologia,
    LecturaCultivo,
)


class InformeMicroPdfError(ValueError):
    """No se puede generar el PDF del estudio micro."""


ESTADOS_INFORME_FINAL_ENTREGABLE = frozenset({"EMITIDO", "VALIDADO"})


ROTULO_ANTIBIOGRAMA_EN_PROCESO = "EN PROCESO (resultados sujetos a cambios)"


def nombre_archivo_pdf_micro(estudio_id: int) -> str:
    return f"informe-micro-{estudio_id}.pdf"


def informe_final_entregable(estudio: EstudioMicrobiologia) -> InformeMicrobiologia | None:
    return (
        InformeMicrobiologia.objects.filter(
            estudio_id=estudio.pk,
            tipo="FINAL",
            estado__in=ESTADOS_INFORME_FINAL_ENTREGABLE,
        )
        .order_by("-fecha_validacion", "-fecha_emision", "-pk")
        .first()
    )


def informe_preliminar_entregable(estudio: EstudioMicrobiologia) -> InformeMicrobiologia | None:
    return (
        InformeMicrobiologia.objects.filter(
            estudio_id=estudio.pk,
            tipo="PRELIMINAR",
            estado="EMITIDO",
        )
        .order_by("-fecha_emision", "-pk")
        .first()
    )


def informe_vigente_para_pdf(estudio: EstudioMicrobiologia) -> InformeMicrobiologia | None:
    """FINAL entregable si existe; si no, PRELIMINAR EMITIDO."""
    final = informe_final_entregable(estudio)
    if final is not None:
        return final
    return informe_preliminar_entregable(estudio)


def assert_estudio_puede_generar_pdf(estudio: EstudioMicrobiologia) -> InformeMicrobiologia:
    if estudio.estado == "CANCELADO":
        raise InformeMicroPdfError("El estudio está cancelado.")
    informe = informe_vigente_para_pdf(estudio)
    if informe is None:
        raise InformeMicroPdfError(
            "Se requiere un informe FINAL emitido/validado o un PRELIMINAR emitido."
        )
    return informe


def _cargar_estudio(estudio_id: int) -> EstudioMicrobiologia:
    return (
        EstudioMicrobiologia.objects.select_related(
            "paciente",
            "medico_interno",
            "medico_interno__user",
            "tipo_cultivo",
            "tipo_muestra_micro",
            "solicitud",
            "consulta_hc",
        )
        .prefetch_related(
            "lecturas",
            "siembras__medio",
            "aislados__microorganismo",
            "aislados__antibiogramas__resultados__antibiotico",
            "aislados__identificaciones__microorganismo",
            "informes",
        )
        .get(pk=estudio_id)
    )


def _medico_label(estudio: EstudioMicrobiologia) -> str:
    from laboratorio.display_names import format_medico_display

    mi = estudio.medico_interno
    if mi is not None:
        return format_medico_display(mi, fallback=str(mi)) or "—"
    ext = (estudio.medico_externo_nombre or "").strip()
    if ext:
        return ext
    sol = estudio.solicitud
    if sol is not None:
        mi = getattr(sol, "medico_interno", None)
        if mi is not None:
            return format_medico_display(mi, fallback=str(mi)) or "—"
        return (getattr(sol, "medico_externo_nombre", None) or "").strip() or "—"
    return "—"


def _cultivo_label(estudio: EstudioMicrobiologia) -> str:
    if estudio.tipo_cultivo_id and estudio.tipo_cultivo:
        return estudio.tipo_cultivo.nombre
    return (estudio.tipo_estudio or "—").replace("_", " ")


def _muestra_label(estudio: EstudioMicrobiologia) -> str:
    if estudio.tipo_muestra_micro_id and estudio.tipo_muestra_micro:
        return estudio.tipo_muestra_micro.nombre
    return "—"


def _protocolo(estudio: EstudioMicrobiologia) -> str:
    numero = (estudio.numero or "").strip()
    if not numero:
        return str(estudio.pk)
    parts = numero.split("-")
    if len(parts) >= 3 and parts[-1].isdigit():
        return str(int(parts[-1]))
    return numero


def preparar_contexto_encabezado_micro(estudio: EstudioMicrobiologia) -> dict[str, Any]:
    paciente = estudio.paciente
    fecha_solicitud = getattr(estudio, "created_at", None) or timezone.now()
    hc = str(estudio.consulta_hc_id) if estudio.consulta_hc_id else "—"
    from laboratorio.orden_cabecera import formatear_fecha_extraccion

    fecha_ext = formatear_fecha_extraccion(
        estudio.fecha_inicio
        or getattr(estudio, "fecha_programada_toma", None)
        or getattr(estudio, "created_at", None)
    )
    return {
        "protocolo": _protocolo(estudio),
        "solicitado_por": _medico_label(estudio),
        "derivante": "Microbiología",
        # Misma etiqueta de cabecera ICPL: "F. solicitud".
        "fecha": formatear_fecha_larga(fecha_solicitud),
        "fecha_extraccion": fecha_ext or "—",
        "paciente": formatear_paciente_apellido_nombre(paciente) if paciente else "—",
        "historia_clinica": hc,
        "documento": str(getattr(paciente, "dni", "") or "—") if paciente else "—",
        "fecha_nac": formatear_edad_paciente(paciente) if paciente else "—",
    }


def _estilos_antibiograma_una_hoja(n_filas_datos: int) -> dict[str, Any]:
    """Tipografía/padding compactos para que el antibiograma entre en una sola hoja.

    El frame útil del informe ICPL ronda ~15.5 cm; con muchos antibióticos se
    reduce fuente y padding para no desbordar ni generar hoja en blanco.
    """
    if n_filas_datos <= 16:
        body, header, title, panel, pad = 7.0, 7.0, 8.0, 9.0, 2.0
    elif n_filas_datos <= 24:
        body, header, title, panel, pad = 6.5, 6.5, 7.5, 8.5, 1.0
    elif n_filas_datos <= 32:
        body, header, title, panel, pad = 6.0, 6.0, 7.0, 8.0, 0.5
    else:
        body, header, title, panel, pad = 5.5, 5.5, 6.5, 7.5, 0.5
    meta = colors.HexColor("#4A4A4A")
    return {
        "pad": pad,
        "panel": ParagraphStyle(
            "MicroAbPanel",
            fontName="Helvetica-Bold",
            fontSize=panel,
            leading=panel + 1.5,
            spaceBefore=0,
            spaceAfter=2,
        ),
        "title": ParagraphStyle(
            "MicroAbTitle",
            fontName="Helvetica-Bold",
            fontSize=title,
            leading=title + 1.5,
            spaceBefore=1,
            spaceAfter=1,
        ),
        "header": ParagraphStyle(
            "MicroAbHeader",
            fontName="Helvetica-Bold",
            fontSize=header,
            leading=header + 1,
        ),
        "cell": ParagraphStyle(
            "MicroAbCell",
            fontName="Helvetica",
            fontSize=body,
            leading=body + 1.2,
            textColor=meta,
            spaceBefore=0,
            spaceAfter=0,
        ),
        "interp": ParagraphStyle(
            "MicroAbInterp",
            fontName="Helvetica-Bold",
            fontSize=body,
            leading=body + 1.2,
            spaceBefore=0,
            spaceAfter=0,
        ),
        "empty": ParagraphStyle(
            "MicroAbEmpty",
            fontName="Helvetica-Oblique",
            fontSize=body,
            leading=body + 1.2,
            textColor=meta,
        ),
    }


def _construir_story_micro(
    estudio: EstudioMicrobiologia,
    informe: InformeMicrobiologia,
) -> list[Any]:
    styles = estilos_informe_icpl()
    # Helvetica: escape XML + superíndices Unicode (10⁴/10⁵ UFC/ml) → <super>.
    esc = escape_texto_informe_con_superindices
    story: list[Any] = []

    es_preliminar = getattr(informe, "tipo", None) == "PRELIMINAR"
    if es_preliminar:
        story.append(
            Paragraph(
                "INFORME PRELIMINAR — no es el informe definitivo del estudio.",
                styles["partial_banner"],
            )
        )
        story.append(Spacer(1, 0.15 * cm))
    elif estudio.estado not in ("VALIDADO", "INFORMADO"):
        story.append(
            Paragraph(
                "INFORME EMITIDO — pendiente de validación bioquímica / cierre.",
                styles["partial_banner"],
            )
        )
        story.append(Spacer(1, 0.15 * cm))

    story.append(Paragraph("ESTUDIO MICROBIOLÓGICO", styles["panel"]))
    from laboratorio.orden_cabecera import formatear_fecha_extraccion

    fecha_sol = formatear_fecha_extraccion(getattr(estudio, "created_at", None)) or "—"
    fecha_ext = formatear_fecha_extraccion(
        estudio.fecha_inicio
        or getattr(estudio, "fecha_programada_toma", None)
        or getattr(estudio, "created_at", None)
    ) or "—"
    tipo_lbl = "PRELIMINAR" if es_preliminar else "FINAL"
    meta_lines = [
        f"Número: {esc(estudio.numero or f'#{estudio.pk}')}",
        f"Cultivo: {esc(_cultivo_label(estudio))}",
        f"Muestra: {esc(_muestra_label(estudio))}",
        f"Fecha solicitud: {esc(fecha_sol)}",
        f"Fecha extracción: {esc(fecha_ext)}",
        f"Estado estudio: {esc(estudio.get_estado_display())}",
        f"Informe: {tipo_lbl} — {esc(informe.get_estado_display())}",
    ]
    for line in meta_lines:
        story.append(Paragraph(line, styles["exam_meta"]))
    story.append(Spacer(1, 0.2 * cm))

    # Lecturas
    from laboratorio.examen_orina_micro import (
        CAMPOS_SEDIMENTO,
        CAMPOS_TIRA,
        examen_orina_tiene_datos,
        estudio_admite_examen_orina,
        normalizar_examen_orina,
    )

    es_urocultivo = estudio_admite_examen_orina(estudio)

    lecturas = list(
        LecturaCultivo.objects.filter(estudio_id=estudio.pk)
        .select_related("siembra", "siembra__medio")
        .order_by("pk")
    )
    story.append(Paragraph("LECTURAS DE CULTIVO", styles["panel"]))
    if not lecturas:
        story.append(Paragraph("Sin lecturas registradas.", styles["empty"]))
    else:
        header = [
            Paragraph("Siembra / medio", styles["table_header"]),
            Paragraph("Crecimiento", styles["table_header"]),
            Paragraph("Gram / colonias", styles["table_header"]),
        ]
        rows = [header]
        for lec in lecturas:
            medio = ""
            if lec.siembra_id and getattr(lec.siembra, "medio", None):
                medio = lec.siembra.medio.nombre or lec.siembra.medio.codigo or ""
            medio_lbl = f"#{lec.siembra_id} {medio}".strip()
            crecimiento_lbl = (
                lec.get_crecimiento_display()
                if lec.crecimiento
                else "—"
            )
            partes_detalle = [
                x
                for x in [
                    (lec.tincion_gram or "").strip(),
                    (lec.descripcion_colonias or "").strip(),
                ]
                if x
            ]
            # Urocultivo: el recuento de colonias siempre figura en la lectura.
            if es_urocultivo:
                recuento = (getattr(lec, "recuento_bacteriano", None) or "").strip() or "—"
                partes_detalle.append(f"Recuento de colonias: {recuento}")
            else:
                recuento = (getattr(lec, "recuento_bacteriano", None) or "").strip()
                if recuento:
                    partes_detalle.append(f"Recuento de colonias: {recuento}")
            detalle = " · ".join(partes_detalle) or "—"
            rows.append(
                [
                    Paragraph(esc(medio_lbl), styles["exam_meta"]),
                    Paragraph(f"<b>{esc(crecimiento_lbl)}</b>", styles["exam_meta"]),
                    Paragraph(esc(detalle), styles["exam_meta"]),
                ]
            )
        table = Table(rows, colWidths=[5.5 * cm, 4.0 * cm, 7.7 * cm])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#E5E7EB")),
                ]
            )
        )
        story.append(table)
    story.append(Spacer(1, 0.25 * cm))

    # Examen de orina (tira + sedimento) — solo urocultivo
    if es_urocultivo:
        raw_orina = getattr(estudio, "examen_orina", None)
        # Usar raw (no normalizado): los defaults NO CONTIENE no cuentan como “cargado”.
        if examen_orina_tiene_datos(raw_orina if isinstance(raw_orina, dict) else None):
            orina = normalizar_examen_orina(raw_orina)
            story.append(Paragraph("EXAMEN DE ORINA (TIRA Y SEDIMENTO)", styles["panel"]))
            story.append(
                Paragraph(
                    "Misma muestra del urocultivo — no es un pedido separado de orina completa.",
                    styles["exam_meta"],
                )
            )
            story.append(Spacer(1, 0.08 * cm))
            story.append(Paragraph("Tira reactiva", styles["exam_title"]))
            for codigo, label in CAMPOS_TIRA:
                val = (orina.get(codigo) or "").strip() or "—"
                story.append(
                    Paragraph(esc(f"{label}: {val}"), styles["exam_meta"])
                )
            story.append(Spacer(1, 0.1 * cm))
            story.append(Paragraph("Sedimento", styles["exam_title"]))
            for codigo, label in CAMPOS_SEDIMENTO:
                val = (orina.get(codigo) or "").strip() or "—"
                story.append(
                    Paragraph(esc(f"{label}: {val}"), styles["exam_meta"])
                )
            story.append(Spacer(1, 0.25 * cm))

    # Examen microscópico directo (fresco / Gram / KOH / parasitológico)
    from laboratorio.examen_fresco_micro import (
        examen_fresco_tiene_datos,
        estudio_admite_examen_fresco,
        normalizar_examen_fresco,
        seccion_tiene_datos,
        secciones_examen_directo,
        titulo_informe_examen_fresco,
    )

    if estudio_admite_examen_fresco(estudio):
        raw_fresco = getattr(estudio, "examen_fresco", None)
        if examen_fresco_tiene_datos(raw_fresco if isinstance(raw_fresco, dict) else None):
            fresco = normalizar_examen_fresco(raw_fresco)
            secciones = [
                sec
                for sec in secciones_examen_directo(estudio)
                if seccion_tiene_datos(sec, fresco)
            ]
            if secciones:
                story.append(
                    Paragraph(titulo_informe_examen_fresco(estudio), styles["panel"])
                )
                story.append(Spacer(1, 0.08 * cm))
                for sec in secciones:
                    story.append(
                        Paragraph(esc(sec["titulo_informe"]), styles["exam_title"])
                    )
                    # Gram / KOH: un solo campo texto → valor sin repetir el label.
                    if sec["tecnica"] in ("gram", "koh") and len(sec["campos"]) == 1:
                        codigo, _label = sec["campos"][0]
                        val = (fresco.get(codigo) or "").strip()
                        if val:
                            story.append(Paragraph(esc(val), styles["exam_meta"]))
                    else:
                        for codigo, label in sec["campos"]:
                            val = (fresco.get(codigo) or "").strip()
                            if not val:
                                continue
                            story.append(
                                Paragraph(esc(f"{label}: {val}"), styles["exam_meta"])
                            )
                    story.append(Spacer(1, 0.1 * cm))
                story.append(Spacer(1, 0.15 * cm))

    # Sin desarrollo: no mostrar secciones AISLADOS ni ANTIBIOGRAMA.
    cultivo_sin_desarrollo = bool(lecturas) and all(
        (lec.crecimiento or "") == "SIN_DESARROLLO" for lec in lecturas
    )

    if not cultivo_sin_desarrollo:
        # Aislados
        aislados = [
            a
            for a in estudio.aislados.all()
            if a.estado != "DESCARTADO"
        ]
        story.append(Paragraph("AISLADOS E IDENTIFICACIÓN", styles["panel"]))
        if not aislados:
            story.append(Paragraph("Sin aislados vigentes.", styles["empty"]))
        else:
            for a in aislados:
                micro = a.microorganismo
                if micro is None:
                    ident = a.identificaciones.order_by("-pk").first()
                    micro = ident.microorganismo if ident else None
                micro_lbl = "—"
                if micro is not None:
                    micro_lbl = f"{micro.codigo} — {micro.nombre}".strip(" —")
                partes_aislado = [
                    f"Aislado #{a.pk}",
                    a.get_estado_display() or a.estado or "—",
                    micro_lbl,
                ]
                # NO_DEFINIDA = default sin clasificar; no ensuciar el informe clínico.
                sig = (a.significancia or "").strip()
                if sig and sig != "NO_DEFINIDA":
                    partes_aislado.append(
                        f"Significancia: {a.get_significancia_display()}"
                    )
                story.append(
                    Paragraph(
                        esc(" · ".join(partes_aislado)),
                        styles["exam_title"],
                    )
                )

        # Antibiograma: COMPLETO, o sin completar pero con antibióticos cargados
        # (rotulado EN PROCESO, para no omitir datos que el médico ya ve en pantalla).
        # - Con ATB → hoja nueva + bloque junto (no partir / no hoja en blanco).
        # - Sin ATB → no forzar 2ª hoja; conclusión/aislados quedan en la 1ª si caben.
        abs_informables = list(
            Antibiograma.objects.filter(aislado__estudio_id=estudio.pk)
            .filter(
                Q(estado="COMPLETO")
                | (
                    Q(estado__in=("PENDIENTE", "EN_PROCESO"), resultados__isnull=False)
                    & ~Q(aislado__estado="DESCARTADO")
                )
            )
            .distinct()
            .select_related("aislado", "aislado__microorganismo")
            .prefetch_related("resultados__antibiotico")
            .order_by("pk")
        )
        if abs_informables:
            resultados_por_ab = [list(ab.resultados.all()) for ab in abs_informables]
            n_filas_datos = sum(len(rs) for rs in resultados_por_ab)
            ab_styles = _estilos_antibiograma_una_hoja(n_filas_datos)
            pad = ab_styles["pad"]

            bloque_ab: list[Any] = [Paragraph("ANTIBIOGRAMA", ab_styles["panel"])]
            for ab, resultados in zip(abs_informables, resultados_por_ab):
                aislado = ab.aislado
                micro = aislado.microorganismo if aislado else None
                micro_lbl = (
                    f"{micro.codigo} — {micro.nombre}" if micro else f"Aislado #{aislado.pk}"
                )
                titulo_ab = f"Antibiograma #{ab.pk} · {micro_lbl}"
                if ab.estado != "COMPLETO":
                    titulo_ab += f" · {ROTULO_ANTIBIOGRAMA_EN_PROCESO}"
                bloque_ab.append(Paragraph(esc(titulo_ab), ab_styles["title"]))
                if not resultados:
                    bloque_ab.append(
                        Paragraph("Sin resultados cargados.", ab_styles["empty"])
                    )
                    continue
                header = [
                    Paragraph("Antibiótico", ab_styles["header"]),
                    Paragraph("MIC", ab_styles["header"]),
                    Paragraph("Interp.", ab_styles["header"]),
                ]
                rows = [header]
                for r in resultados:
                    abio = r.antibiotico
                    nom = (
                        f"{abio.codigo} — {abio.nombre}" if abio else str(r.antibiotico_id)
                    )
                    rows.append(
                        [
                            Paragraph(esc(nom), ab_styles["cell"]),
                            Paragraph(esc(r.mic or "—"), ab_styles["cell"]),
                            Paragraph(esc(r.interpretacion or "—"), ab_styles["interp"]),
                        ]
                    )
                table = Table(rows, colWidths=[10.0 * cm, 3.5 * cm, 3.7 * cm])
                table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, -1), pad),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
                            ("LEFTPADDING", (0, 0), (-1, -1), 3),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                            ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#E5E7EB")),
                        ]
                    )
                )
                # No partir filas: el bloque entero va en KeepTogether + tipografía compacta.
                table.splitByRow = 0
                bloque_ab.append(table)

            story.append(PageBreak())
            story.append(KeepTogether(bloque_ab))

    # Texto informe (el recuento vive en lecturas; no repetirlo en la conclusión).
    texto = (informe.texto or "").strip()
    texto = re.sub(
        r"\s*Recuento(?:\s+de\s+colonias)?\s*:\s*.+$",
        "",
        texto,
        flags=re.IGNORECASE | re.DOTALL,
    ).strip()
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph("INFORME / CONCLUSIÓN", styles["observaciones_title"]))
    if texto:
        story.append(
            Paragraph(esc(texto).replace("\n", "<br/>"), styles["observaciones"])
        )
    else:
        story.append(Paragraph("Sin texto de informe.", styles["empty"]))

    obs = (estudio.observaciones or "").strip()
    if obs:
        story.append(Spacer(1, 0.15 * cm))
        story.append(Paragraph("OBSERVACIONES DEL ESTUDIO", styles["observaciones_title"]))
        story.append(
            Paragraph(esc(obs).replace("\n", "<br/>"), styles["observaciones"])
        )

    return story


def generar_informe_micro_pdf_bytes(estudio: EstudioMicrobiologia) -> bytes:
    """Construye PDF en memoria del estudio micro con informe FINAL entregable."""
    estudio = _cargar_estudio(estudio.pk)
    informe = assert_estudio_puede_generar_pdf(estudio)
    ctx = preparar_contexto_encabezado_micro(estudio)
    story = _construir_story_micro(estudio, informe)
    return generar_pdf_icpl_desde_contexto(ctx, story)


def auditar_descarga_informe_micro_pdf(*, actor, estudio: EstudioMicrobiologia) -> None:
    log_event(
        action="UPDATE",
        actor=actor,
        entity=estudio,
        entity_repr=f"laboratorio.EstudioMicrobiologia:{estudio.pk}",
        after=None,
        module="laboratorio",
        metadata={
            "accion": "lims_micro_informe_pdf_download",
            "estudio_id": estudio.pk,
            "numero_estudio": estudio.numero,
            "view": "EstudioMicrobiologiaViewSet.informe_pdf",
        },
    )


def auditar_descarga_informe_micro_entrega_publico(*, estudio: EstudioMicrobiologia) -> None:
    """Descarga pública micro por token. Sin PHI; actor anónimo."""
    log_event(
        action="UPDATE",
        actor=None,
        entity=estudio,
        entity_repr=f"laboratorio.EstudioMicrobiologia:{estudio.pk}",
        after=None,
        module="laboratorio",
        metadata={
            "accion": "lims_micro_informe_entrega_publico",
            "estudio_id": estudio.pk,
            "via": "informe_entrega_publico",
            "view": "EstudioMicrobiologiaViewSet.informe_entrega",
        },
    )
