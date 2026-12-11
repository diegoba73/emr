"""Normalización de teléfonos compartida (turnos y envío de informes LIMS)."""
from __future__ import annotations

import re


def normalize_whatsapp_phone(telefono: str | None) -> str | None:
    """Solo dígitos con prefijo país 54 (wa.me / Twilio). None si no hay dígitos."""
    if not telefono:
        return None
    digits = re.sub(r'\D', '', telefono)
    if not digits:
        return None
    if digits.startswith('0'):
        digits = '54' + digits[1:]
    elif len(digits) <= 10 and not digits.startswith('54'):
        digits = '54' + digits
    return digits
