"""Cabeceras HTTP para descargas públicas de informes por token (auditoría A07)."""
from __future__ import annotations


def cabeceras_entrega_publica(response):
    """
    El enlace con token es la credencial: que no quede en cachés compartidas ni
    se filtre por Referer. No cambia el contenido, el tipo ni la disposición del
    PDF (se sigue pudiendo ver, imprimir, descargar y reenviar el enlace).
    """
    try:
        response["Cache-Control"] = "no-store, private, max-age=0"
        response["Pragma"] = "no-cache"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
    except Exception:  # noqa: BLE001 — nunca romper la descarga por cabeceras
        pass
    return response
