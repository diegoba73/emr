"""A05 (auditoría 2026-12-10): al cambiar la contraseña se cierran las sesiones móviles.

Decisión del usuario 2026-12-10: cuando alguien cambia su clave (perfil propio,
cambio de clave, edición por staff o Admin), se revocan todas sus sesiones de la app
móvil y se desactivan los dispositivos push asociados, igual que el logout móvil.
La app móvil no tiene flujo de cambio de clave, así que no hay sesión "actual" que
conservar. No se toca ninguna otra forma de sesión (web, JWT).

Se llama explícitamente desde cada flujo de cambio de clave, y NO desde una señal de
guardado: Django re-guarda el hash en algunos logins (actualización de hasher), y eso
no es un cambio de clave.
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


def revocar_sesiones_moviles(user, *, actor=None, origen: str = '') -> int:
    """Revoca las sesiones móviles vigentes de ``user``. Devuelve cuántas cerró."""
    if user is None or getattr(user, 'pk', None) is None:
        return 0
    from movil.models import DispositivoPush, SesionMovil

    with transaction.atomic():
        vigentes = SesionMovil.objects.filter(
            user_id=user.pk, revocada=False, expira_en__gt=timezone.now()
        )
        ids = list(vigentes.values_list('pk', flat=True))
        if not ids:
            return 0
        SesionMovil.objects.filter(pk__in=ids).update(revocada=True)
        DispositivoPush.objects.filter(sesion_id__in=ids).update(activo=False)

    try:
        from auditoria.audit_service import log_event

        log_event(
            action='UPDATE',
            actor=actor,
            entity=user,
            module='usuarios',
            metadata={
                'accion': 'sesiones_moviles_revocadas_por_cambio_clave',
                'origen': origen,
                'sesiones_revocadas': len(ids),
            },
        )
    except Exception:  # auditoría best effort: no impide el cambio de clave
        logger.exception('No se pudo auditar la revocación de sesiones móviles')
    return len(ids)
