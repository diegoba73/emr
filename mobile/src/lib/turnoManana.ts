import type { Turno } from './types';

/**
 * Turno de mañana (fecha local) que todavía espera respuesta del paciente.
 * Quedan afuera los que proponen un horario nuevo (se aceptan o rechazan en el
 * detalle), los estudios sin confirmar, que confirma secretaría, y las consultas
 * ya en atención o realizadas según la presentación del servidor.
 */
export function turnoMananaSinRespuesta(turnos: Turno[], nowMs: number): Turno | undefined {
  const hoy = new Date(nowMs);
  const manana = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() + 1).toDateString();
  return turnos
    .filter(
      (t) =>
        // TURNOS-M07c: presenciales y pagados por app usan `aviso_asistencia`, nunca este flujo.
        !(t.aviso_asistencia && (t.aviso_asistencia.tipo === 'PRESENCIAL' || t.aviso_asistencia.tipo === 'PAGADO_APP')) &&
        new Date(t.fecha_hora_inicio).toDateString() === manana &&
        t.estado_presentacion !== 'EN_ATENCION' &&
        t.estado_presentacion !== 'REALIZADO' &&
        !t.requiere_aceptacion_paciente &&
        !t.asistencia_confirmada_en &&
        (t.estado === 'CONFIRMADO' || (t.estado === 'RESERVADO' && t.tipo !== 'ESTUDIO'))
    )
    .sort((a, b) => new Date(a.fecha_hora_inicio).getTime() - new Date(b.fecha_hora_inicio).getTime())[0];
}
