"""Base horaria estable para turnos de prueba de estudios.

Los tests arman turnos como «base + N días + X horas» (20–45 min). Si la base es
``timezone.now()``, al correr de noche el turno puede cruzar la medianoche local y
quedar fuera de la franja ESTUDIO 00:00–23:59 del fixture: el sistema lo rechaza
(correcto) y el test falla según la hora (falla intermitente vista en CI 2026-12-11).
Anclar a las 06:00 hora local mantiene todos los turnos dentro del mismo día.
"""
from datetime import datetime, time

from django.utils import timezone


def base_agenda():
    return timezone.make_aware(datetime.combine(timezone.localdate(), time(6, 0)))
