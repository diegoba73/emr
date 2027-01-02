"""
Actualiza el catálogo CIE-10-ES de la edición 2024 a la 2026 conservando el historial.

Por defecto simula: valida archivos y catálogo, muestra el balance y no escribe.
Procedimiento y rollback: docs_synesis/DOC_CIE10_VERSIONADO.md
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from catalogos import cie10_versionado as versionado


class Command(BaseCommand):
    help = 'Simula, aplica o revierte la edición CIE-10-ES 2026 (sin opciones, solo simula)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--archivo', required=True,
            help='Ruta local al XLSX oficial 2026 (no se descarga ni se guarda en el repo)',
        )
        parser.add_argument(
            '--base',
            default=str(Path(settings.BASE_DIR) / 'data' / 'cie10_es2024_diagnosticos.xlsx'),
            help='Ruta al XLSX 2024 con el que se cargó el catálogo actual',
        )
        accion = parser.add_mutually_exclusive_group()
        accion.add_argument('--aplicar', action='store_true', help='Aplica o reaplica la edición')
        accion.add_argument('--revertir', action='store_true', help='Vuelve a la edición 2024')

    def handle(self, *args, **options):
        try:
            plan = versionado.preparar_plan(
                versionado.ES2026, options['base'], options['archivo']
            )
            self.stdout.write(f'Edición {plan.spec.version} sobre {plan.spec.version_base}')
            for nombre, cantidad in plan.balance().items():
                self.stdout.write(f'  {nombre}: {cantidad}')
            if options['aplicar']:
                hubo_cambios, hecho = versionado.aplicar(plan), 'aplicada'
            elif options['revertir']:
                hubo_cambios, hecho = versionado.revertir(plan), 'revertida'
            else:
                estado, _, _ = versionado.verificar(plan)
                self.stdout.write(f'Estado comprobado del catálogo: {estado}')
                self.stdout.write(self.style.WARNING(
                    'SIMULACIÓN: no se escribió nada. Usar --aplicar o --revertir.'
                ))
                return
        except versionado.VersionadoCIE10Error as exc:
            raise CommandError(f'{exc} No se modificó el catálogo.') from exc
        if hubo_cambios:
            self.stdout.write(self.style.SUCCESS(f'Edición {plan.spec.version} {hecho}.'))
        else:
            self.stdout.write(f'La edición {plan.spec.version} ya estaba {hecho}: sin cambios.')
