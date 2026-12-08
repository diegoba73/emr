import type { Tone } from '../components/ui';
import type { ModalidadCobertura, Turno } from './types';

/** Etiqueta legible del estado del turno (en lugar del código interno). */
export function estadoTurno(t: Turno): { label: string; tone: Tone } {
  if (t.requiere_aceptacion_paciente && ['RESERVADO', 'CONFIRMADO'].includes(t.estado)) {
    return { label: 'Nuevo horario propuesto', tone: 'warn' };
  }
  switch (t.estado) {
    case 'RESERVADO':
      return { label: 'Reservado · falta confirmar', tone: 'warn' };
    case 'CONFIRMADO':
      return t.asistencia_confirmada_en
        ? { label: 'Confirmado · asistencia confirmada', tone: 'success' }
        : { label: 'Confirmado', tone: 'success' };
    case 'CANCELADO':
      return { label: 'Cancelado', tone: 'danger' };
    case 'REALIZADO':
      return { label: 'Atendido', tone: 'neutral' };
    case 'NO_ASISTIO':
      return { label: 'Ausente', tone: 'neutral' };
    default:
      return { label: t.estado, tone: 'neutral' };
  }
}

export function modalidadLabel(m?: ModalidadCobertura | '' | null): string {
  if (m === 'PARTICULAR') return 'Particular';
  if (m === 'OBRA_SOCIAL') return 'Obra social';
  return '';
}

/** «Martes 9 de diciembre» */
export function fechaLarga(iso: string): string {
  const texto = new Date(iso)
    .toLocaleDateString('es-AR', { weekday: 'long', day: 'numeric', month: 'long' })
    .replace(',', '');
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}
