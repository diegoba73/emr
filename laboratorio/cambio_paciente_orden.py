"""Cambio de paciente de una orden LIMS cargada al paciente equivocado.

Acción de negocio explícita (no PATCH de cabecera): en una sola transacción
pasa al paciente correcto la orden, sus tubos (``Muestra.paciente``) y sus
estudios de microbiología, y limpia ``consulta_hc`` (era de la HC del otro
paciente). Antes, editar ``paciente_id`` en la cabecera dejaba los tubos con
el paciente viejo y ``Muestra.clean()`` bloqueaba reimprimir, cancelar o
borrar tubos.

Solo mientras no haya nada firmado ni entregado para el paciente equivocado:
- orden no FINALIZADO / INFORMADO_PARCIAL / CANCELADO, sin informe enviado;
- ningún resultado validado;
- ningún estudio micro VALIDADO / INFORMADO ni informe micro emitido;
- sin otra orden abierta del paciente nuevo el mismo día y material (O6).

Las etiquetas ya impresas traen el nombre del paciente viejo: hay que
reimprimirlas (la respuesta lo indica). No cambia estados de orden/tubos.
"""
from __future__ import annotations

from typing import Any

from django.db import transaction

from pacientes.models import Paciente

ESTADOS_ORDEN_NO_PERMITEN = frozenset({"FINALIZADO", "INFORMADO_PARCIAL", "CANCELADO"})
ESTADOS_ORDEN_BLOQUEANTES_O6 = frozenset({"PENDIENTE", "EN_PROCESO", "LISTO_PARA_VALIDAR"})
ESTADOS_MICRO_NO_PERMITEN = frozenset({"VALIDADO", "INFORMADO"})


class CambioPacienteOrdenError(Exception):
    def __init__(self, bloqueos: list[str]):
        self.bloqueos = bloqueos
        super().__init__("; ".join(bloqueos))


def bloqueos_cambio_paciente(solicitud, paciente_nuevo: Paciente) -> list[str]:
    """Motivos por los que no se puede cambiar el paciente (vacío = se puede)."""
    from laboratorio.models import ResultadoExamen, SolicitudExamen
    from laboratorio.models_microbiologia import EstudioMicrobiologia, InformeMicrobiologia

    bloqueos: list[str] = []
    if solicitud.paciente_id == paciente_nuevo.pk:
        bloqueos.append("La orden ya es de ese paciente.")
        return bloqueos
    if solicitud.estado in ESTADOS_ORDEN_NO_PERMITEN:
        bloqueos.append(
            f"La orden está {solicitud.get_estado_display().lower()}: no se puede cambiar el paciente."
        )
    if solicitud.informe_enviado_por_id or getattr(solicitud, "fecha_informe_enviado", None):
        bloqueos.append("Ya se envió un informe de esta orden.")
    if ResultadoExamen.objects.filter(solicitud=solicitud).exclude(
        fecha_validacion__isnull=True, validado_por__isnull=True
    ).exists():
        bloqueos.append(
            "Hay resultados validados: desvalidalos antes de cambiar el paciente."
        )
    estudios = EstudioMicrobiologia.objects.filter(solicitud=solicitud)
    if estudios.filter(estado__in=ESTADOS_MICRO_NO_PERMITEN).exists():
        bloqueos.append("Hay estudios de microbiología validados o informados.")
    if InformeMicrobiologia.objects.filter(estudio__solicitud=solicitud, estado="EMITIDO").exists():
        bloqueos.append("Hay informes de microbiología emitidos.")

    if solicitud.estado in ESTADOS_ORDEN_BLOQUEANTES_O6:
        material = (solicitud.material_pedido or "").strip().upper()
        choque = (
            SolicitudExamen.objects.filter(
                paciente=paciente_nuevo,
                estado__in=ESTADOS_ORDEN_BLOQUEANTES_O6,
                fecha_programada_toma=solicitud.fecha_programada_toma,
            )
            .exclude(pk=solicitud.pk)
            .filter(material_pedido__iexact=material)
            .first()
        )
        if choque is not None:
            bloqueos.append(
                f"El paciente nuevo ya tiene la orden {choque.numero or '#' + str(choque.pk)} "
                "abierta el mismo día y material. Agregá los ensayos ahí o cancelá una."
            )
    return bloqueos


def cambiar_paciente_orden(
    *, solicitud_id: int, paciente_nuevo_id: int, actor=None, motivo: str = ""
) -> dict[str, Any]:
    """Reasigna orden + tubos + micro al paciente correcto. Lanza ``CambioPacienteOrdenError``."""
    from auditoria.audit_service import log_event
    from laboratorio.models import SolicitudExamen
    from laboratorio.models_catalog import Muestra
    from laboratorio.models_microbiologia import EstudioMicrobiologia

    with transaction.atomic():
        solicitud = SolicitudExamen.objects.select_for_update().filter(pk=solicitud_id).first()
        if solicitud is None:
            raise CambioPacienteOrdenError(["La orden no existe."])
        paciente_nuevo = Paciente.objects.filter(pk=paciente_nuevo_id).first()
        if paciente_nuevo is None:
            raise CambioPacienteOrdenError(["El paciente no existe."])

        bloqueos = bloqueos_cambio_paciente(solicitud, paciente_nuevo)
        if bloqueos:
            raise CambioPacienteOrdenError(bloqueos)

        paciente_anterior_id = solicitud.paciente_id
        estudios_ids = list(
            EstudioMicrobiologia.objects.filter(solicitud=solicitud).values_list("pk", flat=True)
        )
        muestras_ids = sorted(
            set(Muestra.objects.filter(solicitud=solicitud).values_list("pk", flat=True))
            | set(
                EstudioMicrobiologia.objects.filter(pk__in=estudios_ids)
                .exclude(muestra__isnull=True)
                .values_list("muestra_id", flat=True)
            )
        )

        # UPDATE directo: no pasa por máquinas de estado ni cambia estados.
        SolicitudExamen.objects.filter(pk=solicitud.pk).update(
            paciente=paciente_nuevo, consulta_hc=None
        )
        Muestra.objects.filter(pk__in=muestras_ids).update(paciente=paciente_nuevo)
        EstudioMicrobiologia.objects.filter(pk__in=estudios_ids).update(
            paciente=paciente_nuevo, consulta_hc=None
        )

        metadata = {
            "evento": "cambio_paciente_orden",
            "solicitud_id": solicitud.pk,
            "numero_solicitud": solicitud.numero,
            "paciente_anterior_id": paciente_anterior_id,
            "paciente_nuevo_id": paciente_nuevo.pk,
            "muestras_ids": muestras_ids,
            "estudios_micro_ids": estudios_ids,
            "motivo": (motivo or "")[:500],
        }
        log_event(
            action="UPDATE",
            actor=actor,
            entity=solicitud,
            before={"paciente_id": paciente_anterior_id},
            after={"paciente_id": paciente_nuevo.pk},
            module="laboratorio",
            metadata=metadata,
        )

    return {
        "solicitud_id": solicitud.pk,
        "paciente_anterior_id": paciente_anterior_id,
        "paciente_nuevo_id": paciente_nuevo.pk,
        "muestras_actualizadas": len(muestras_ids),
        "estudios_micro_actualizados": len(estudios_ids),
        "reimprimir_etiquetas": bool(muestras_ids),
    }
