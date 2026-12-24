from django.conf import settings
from django.core.management.base import BaseCommand
from movil.alertas_pagos import insistir_revisiones_pendientes
from movil.recordatorios import preparar_recordatorios, enviar_pendientes, consultar_recibos


class Command(BaseCommand):
    help = (
        'Procesa recordatorios móviles: confirmación de turno (RESERVADO lejanos), '
        'asistencia (~48 hs antes, CONFIRMADO; si cae finde → viernes), '
        'asistencia del día anterior (10 a 21 hs), '
        'aviso Estoy en sala (~1 h antes) e insistencia a verificadores por '
        'comprobantes de transferencia en revisión (cada 4 h, 08 a 20 hs). '
        'Ejecutar periódicamente (cada 5 minutos).'
    )

    def handle(self, *args, **options):
        if not settings.MOBILE_PUSH_ENABLED:
            self.stdout.write('Recordatorios desactivados: MOBILE_PUSH_ENABLED=False.')
            return
        preparados = preparar_recordatorios()
        enviados = enviar_pendientes()
        recibos = consultar_recibos()
        insistencias = insistir_revisiones_pendientes()
        self.stdout.write(
            f'Preparados: {preparados}; aceptados por proveedor: {enviados}; recibos: {recibos}; '
            f'insistencias de revisión: {insistencias}.'
        )
