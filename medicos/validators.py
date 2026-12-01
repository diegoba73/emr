"""Validadores para firma digital del médico."""
from __future__ import annotations

import os

from django.core.exceptions import ValidationError

EXTENSIONES_FIRMA = ('.jpg', '.jpeg', '.png', '.webp')
MAX_FIRMA_MB = 2


def validar_tamanio_firma(archivo):
    """Firma digital: máximo 2 MB."""
    max_bytes = MAX_FIRMA_MB * 1024 * 1024
    size = getattr(archivo, 'size', None)
    if size is None:
        return
    if size > max_bytes:
        tamanio_mb = size / (1024 * 1024)
        raise ValidationError(
            f'La firma es demasiado grande ({tamanio_mb:.2f} MB). '
            f'El tamaño máximo permitido es {MAX_FIRMA_MB} MB.'
        )


def validar_extension_firma(archivo):
    """Solo imágenes comunes (jpg/png/webp)."""
    nombre = getattr(archivo, 'name', '') or ''
    _, extension = os.path.splitext(nombre.lower())
    if extension not in EXTENSIONES_FIRMA:
        raise ValidationError(
            f'La extensión "{extension or "(sin extensión)"}" no está permitida. '
            f'Use: {", ".join(EXTENSIONES_FIRMA)}'
        )
