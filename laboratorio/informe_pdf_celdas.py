"""Celdas de tabla compartidas por los bloques PDF especiales (CTOG, proteinograma)."""
from __future__ import annotations

from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph


def escape_pdf(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def celda_pdf(
    text: str,
    style: ParagraphStyle,
    *,
    align: int | None = None,
) -> Paragraph:
    """Paragraph escapado; vacío → "—". `align` deriva un estilo con esa alineación."""
    if align is None:
        return Paragraph(escape_pdf(text or "—"), style)
    aligned = ParagraphStyle(
        f"{style.name}_align_{align}",
        parent=style,
        alignment=align,
    )
    return Paragraph(escape_pdf(text or "—"), aligned)
