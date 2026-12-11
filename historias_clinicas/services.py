"""
Servicios de sincronización entre Atención/ConsultaAmbulatoria y Consulta (HC).

La Consulta de historias_clinicas es el eje documental: archivos, pedidos LIMS
y estudios complementarios se vinculan a ``consulta_hc``.
"""
from __future__ import annotations

from django.db import transaction

from historias_clinicas.models import Consulta, HistoriaClinica
from turnos.models import Atencion, ConsultaAmbulatoria


def _motivo_consulta_desde_atencion(atencion: Atencion) -> str:
    if atencion.contexto_atencion == Atencion.ContextoAtencion.INTERNACION:
        evo = getattr(atencion, 'evolucion_internacion', None)
        if evo is not None:
            return f'Internación — {evo.get_tipo_evolucion_display()}'
        return 'Internación — evolución clínica'
    if atencion.contexto_atencion == Atencion.ContextoAtencion.GUARDIA:
        return 'Guardia cardiológica'
    return 'Consulta médica'


def ensure_consulta_hc_desde_atencion(atencion: Atencion) -> Consulta:
    """Obtiene o crea la Consulta HC vinculada a una atención."""
    existing = (
        Consulta.objects.filter(atencion_id=atencion.pk).first()
        if atencion.pk
        else None
    )
    if existing is not None:
        return existing

    turno = atencion.turno
    if turno is not None:
        consulta = Consulta.objects.filter(turno_id=turno.pk).first()
        if consulta is not None:
            if not consulta.atencion_id:
                consulta.atencion = atencion
                consulta.save(update_fields=['atencion'])
            return consulta

    historia, _ = HistoriaClinica.objects.get_or_create(paciente=atencion.paciente)
    motivo = _motivo_consulta_desde_atencion(atencion)
    fecha = atencion.fecha_admision
    if turno is not None:
        motivo = turno.motivo_reserva or motivo
        fecha = turno.fecha_hora_inicio

    return Consulta.objects.create(
        historia_clinica=historia,
        medico=atencion.medico_principal,
        turno=turno,
        atencion=atencion,
        fecha_hora_consulta=fecha,
        motivo_consulta_detalle=motivo,
    )


def _notas_desde_ambulatoria(consulta_amb: ConsultaAmbulatoria) -> str:
    partes: list[str] = []
    if consulta_amb.antecedentes_relevantes:
        partes.append(f'Antecedentes: {consulta_amb.antecedentes_relevantes}')
    if consulta_amb.alergias:
        partes.append(f'Alergias: {consulta_amb.alergias}')
    if consulta_amb.medicacion_actual:
        partes.append(f'Medicación actual: {consulta_amb.medicacion_actual}')
    if consulta_amb.observaciones_medicas:
        partes.append(consulta_amb.observaciones_medicas)
    return '\n\n'.join(partes).strip()


def _dx_desde_ambulatoria(consulta_amb: ConsultaAmbulatoria) -> str:
    return consulta_amb.diagnostico_definitivo or consulta_amb.diagnostico_presuntivo or ''


def proyeccion_previa_ambulatoria(consulta_amb: ConsultaAmbulatoria | None) -> dict[str, str] | None:
    """Foto de lo que la ambulatoria proyectaba a la HC; tomarla ANTES de guardar cambios."""
    # pk = atencion (OneToOne): una instancia nueva ya tiene pk, por eso _state.adding.
    if consulta_amb is None or consulta_amb._state.adding:
        return None
    return {
        'diagnostico_presuntivo': _dx_desde_ambulatoria(consulta_amb),
        'notas_medicas': _notas_desde_ambulatoria(consulta_amb),
    }


def _proyectar_o_limpiar(hc: Consulta, campo: str, nuevo: str, previo: dict[str, str] | None) -> None:
    """
    Con contenido, la ambulatoria sobrescribe. Vacío: solo se limpia si la HC conserva
    exactamente lo que proyectó esta fuente (no borra ediciones directas de la HC, SV de
    evolución ni contenido de una Consulta HC preexistente). Sin `previo` (alta): no limpia.
    """
    if nuevo:
        setattr(hc, campo, nuevo)
        return
    anterior = (previo or {}).get(campo) or ''
    if anterior and getattr(hc, campo) == anterior:
        setattr(hc, campo, '')


@transaction.atomic
def sync_consulta_hc_desde_ambulatoria(
    consulta_amb: ConsultaAmbulatoria,
    previo: dict[str, str] | None = None,
) -> Consulta | None:
    """
    Refleja el contenido clínico ambulatorio en la Consulta HC asociada.

    Propiedad de campos: anamnesis/examen_fisico/plan_manejo se copian si no son null
    ('' limpia); diagnóstico y notas se proyectan y sus borrados se propagan con
    `previo` (ver `proyeccion_previa_ambulatoria`). Archivos, pedidos LIMS y estudios
    vinculados a la Consulta HC no se tocan.
    """
    atencion = consulta_amb.atencion
    if atencion.tipo_intervencion != Atencion.TipoIntervencion.CONSULTA:
        return None

    hc = ensure_consulta_hc_desde_atencion(atencion)

    if consulta_amb.anamnesis is not None:
        hc.anamnesis = consulta_amb.anamnesis
    if consulta_amb.examen_fisico is not None:
        hc.examen_fisico = consulta_amb.examen_fisico
    if consulta_amb.plan_manejo is not None:
        hc.plan_manejo = consulta_amb.plan_manejo

    _proyectar_o_limpiar(hc, 'diagnostico_presuntivo', _dx_desde_ambulatoria(consulta_amb), previo)
    _proyectar_o_limpiar(hc, 'notas_medicas', _notas_desde_ambulatoria(consulta_amb), previo)

    if not hc.medico_id and atencion.medico_principal_id:
        hc.medico_id = atencion.medico_principal_id

    hc.save()
    return hc


@transaction.atomic
def sync_consulta_hc_desde_evolucion(evolucion) -> Consulta | None:
    """Proyecta evolución de internación hacia la Consulta HC del encuentro."""
    atencion = evolucion.atencion
    if atencion.contexto_atencion != Atencion.ContextoAtencion.INTERNACION:
        # También permitir guardia si se desea proyección
        if atencion.contexto_atencion != Atencion.ContextoAtencion.GUARDIA:
            if atencion.tipo_intervencion != Atencion.TipoIntervencion.CONSULTA:
                return None

    hc = ensure_consulta_hc_desde_atencion(atencion)
    partes = []
    if evolucion.subjetivo:
        partes.append(f'S: {evolucion.subjetivo}')
    if evolucion.objetivo:
        partes.append(f'O: {evolucion.objetivo}')
    if evolucion.analisis:
        partes.append(f'A: {evolucion.analisis}')
    if evolucion.plan:
        partes.append(f'P: {evolucion.plan}')
    soap = '\n'.join(partes)
    if soap:
        hc.anamnesis = soap
    if evolucion.diagnostico_actualizado:
        hc.diagnostico_presuntivo = evolucion.diagnostico_actualizado
    if evolucion.plan_manejo:
        hc.plan_manejo = evolucion.plan_manejo
    if evolucion.signos_vitales_resumen:
        prev = hc.notas_medicas or ''
        nota_sv = f'SV: {evolucion.signos_vitales_resumen}'
        if nota_sv not in prev:
            hc.notas_medicas = f'{prev}\n{nota_sv}'.strip() if prev else nota_sv
    if not hc.medico_id and atencion.medico_principal_id:
        hc.medico_id = atencion.medico_principal_id
    hc.save()
    return hc


def consulta_hc_id_para_atencion(atencion: Atencion) -> int | None:
    """Devuelve el id de Consulta HC para una atención, sin crear si no existe."""
    cid = (
        Consulta.objects.filter(atencion_id=atencion.pk)
        .values_list('pk', flat=True)
        .first()
    )
    if cid:
        return cid
    if atencion.turno_id:
        cid = (
            Consulta.objects.filter(turno_id=atencion.turno_id)
            .values_list('pk', flat=True)
            .first()
        )
        if cid:
            return cid
    return None
