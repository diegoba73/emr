import type { Tone } from '../components/ui';
import type { ModalidadCobertura, Turno } from './types';

/**
 * Etiqueta legible del estado del turno (en lugar del código interno).
 * `rol`: el médico conserva «Atendido» para REALIZADO; el paciente ve «Realizado».
 */
export function estadoTurno(t: Turno, rol?: string | null): { label: string; tone: Tone } {
  // Presentación del servidor para el paciente (TURNOS-M02); servidores previos: estado.
  const estado = t.estado_presentacion || t.estado;
  if (estado === 'EN_ATENCION') return { label: 'En atención', tone: 'success' };
  if (estado === 'REALIZADO') {
    return { label: rol === 'medico' ? 'Atendido' : 'Realizado', tone: 'neutral' };
  }
  if (t.requiere_aceptacion_paciente && ['RESERVADO', 'CONFIRMADO'].includes(estado)) {
    return { label: 'Nuevo horario propuesto', tone: 'warn' };
  }
  // TURNOS-M07c: sin «falta confirmar» donde la app no confirma por el canal genérico.
  const tipoAviso = t.aviso_asistencia?.tipo;
  if (tipoAviso === 'PRESENCIAL' && estado === 'RESERVADO') {
    return { label: 'Reservado', tone: 'warn' };
  }
  if (tipoAviso === 'PAGADO_APP' && estado === 'CONFIRMADO') {
    return { label: 'Confirmado · abonado', tone: 'success' };
  }
  switch (estado) {
    case 'RESERVADO':
      return { label: 'Reservado · falta confirmar', tone: 'warn' };
    case 'CONFIRMADO':
      return t.asistencia_confirmada_en
        ? { label: 'Confirmado · asistencia confirmada', tone: 'success' }
        : { label: 'Confirmado', tone: 'success' };
    case 'CANCELADO':
      return { label: 'Cancelado', tone: 'danger' };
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
