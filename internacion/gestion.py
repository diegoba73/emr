"""Situación administrativa de una internación (alta de gestión de la obra social).

El estado se deriva de los datos; no se guarda para que no pueda contradecirlos:

- ``INTERNADO``: ocupa la cama (``activo``).
- ``EN_TRAMITE``: dejó la cama y falta el alta de gestión.
- ``DE_ALTA``: con alta de gestión (final).
- ``ANTERIOR``: dejó la cama antes de existir este circuito y no tiene alta de gestión.
"""
from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

INTERNADO = 'INTERNADO'
EN_TRAMITE = 'EN_TRAMITE'
DE_ALTA = 'DE_ALTA'
ANTERIOR = 'ANTERIOR'

ESTADO_LABELS = {
    INTERNADO: 'Internado',
    EN_TRAMITE: 'En trámite',
    DE_ALTA: 'De alta',
    ANTERIOR: 'Anterior al sistema',
}

FILTROS = {
    INTERNADO: Q(activo=True),
    EN_TRAMITE: Q(activo=False, fecha_alta_gestion__isnull=True, seguimiento_gestion=True),
    DE_ALTA: Q(activo=False, fecha_alta_gestion__isnull=False),
    ANTERIOR: Q(activo=False, fecha_alta_gestion__isnull=True, seguimiento_gestion=False),
}


def estado_gestion(internacion) -> str:
    if internacion.activo:
        return INTERNADO
    if internacion.fecha_alta_gestion:
        return DE_ALTA
    return EN_TRAMITE if internacion.seguimiento_gestion else ANTERIOR


def dias_tramite(internacion) -> int | None:
    """Días corridos entre que dejó la cama y el alta de gestión (u hoy)."""
    if internacion.activo or not internacion.fecha_alta:
        return None
    if estado_gestion(internacion) == ANTERIOR:
        return None
    hasta = internacion.fecha_alta_gestion or timezone.localdate()
    return max((hasta - timezone.localdate(internacion.fecha_alta)).days, 0)
