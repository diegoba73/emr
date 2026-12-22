/**
 * TURNOS-M09: devoluciones, panel económico y garantías. Lógica pura sin imports de
 * runtime (se prueba transpilada). El servidor calcula importes y permisos.
 */

export type Compensacion = {
  id: number;
  estado: 'PENDIENTE' | 'DEVOLUCION_SOLICITADA' | 'DEVUELTA' | 'REUBICADA';
  medico_nombre: string;
  turno_cancelado_inicio: string;
  turno_nuevo: { id: number; inicio: string } | null;
  importe: string;
  puede_elegir: boolean;
  puede_confirmar: boolean;
  paciente?: string;
};

export type MedicoPanel = { medico_id: number; nombre: string; ver_totales: boolean; hacer_cierres: boolean };
export type PeriodoTipo = 'DIA' | 'MES';

export type Totales = Record<string, string>;
export type Cierre = { id: number; tipo: PeriodoTipo; desde: string; hasta: string; totales?: Totales };
export type ResumenPanelData = {
  tipo: PeriodoTipo;
  desde: string;
  hasta: string;
  version: string;
  puede_cerrar: boolean;
  cierre: Cierre | null;
  totales?: Totales;
  posteriores?: { id: number; importe: string; fecha: string; motivo: string; actor: string }[];
};

export const RENGLONES: [string, string][] = [
  ['ingreso', 'Ingreso'],
  ['en_caja', 'Dinero en caja'],
  ['garantias_a_devolver', 'Garantías a devolver'],
  ['cobros_transferencia', 'Cobros por transferencia'],
  ['cobros_efectivo', 'Cobros en efectivo'],
  ['reintegros', 'Reintegros'],
  ['ajustes', 'Ajustes'],
  ['garantias_cobradas', 'Garantías cobradas'],
  ['garantias_devueltas', 'Garantías devueltas'],
  ['garantias_perdidas', 'Garantías perdidas'],
];

export function estadoCompensacion(c: Compensacion): string {
  if (c.estado === 'PENDIENTE') return 'Elegí otro horario o la devolución';
  if (c.estado === 'DEVOLUCION_SOLICITADA') return 'Devolución pedida';
  if (c.estado === 'DEVUELTA') return 'Devuelto';
  return 'Turno reubicado';
}

/** Importe del servidor (admite negativos) en formato argentino. */
export function pesosFirmados(v: string | null | undefined): string {
  const m = /^(-?)(\d{1,12})(?:\.(\d{1,2}))?$/.exec(String(v ?? '').trim());
  if (!m) return '—';
  const entero = m[2].replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  return `${m[1]}$ ${entero},${(m[3] || '').padEnd(2, '0')}`;
}

/** "YYYY-MM-DD" de hoy en Argentina (UTC-3, sin horario de verano). */
export function hoyArg(ahora: number = Date.now()): string {
  return new Date(ahora - 3 * 3600_000).toISOString().slice(0, 10);
}

export function moverFecha(fecha: string, tipo: PeriodoTipo, pasos: number): string {
  const d = new Date(`${fecha}T12:00:00Z`);
  if (tipo === 'DIA') d.setUTCDate(d.getUTCDate() + pasos);
  else d.setUTCMonth(d.getUTCMonth() + pasos, 1);
  return d.toISOString().slice(0, 10);
}

export function esFuturo(fecha: string, tipo: PeriodoTipo, hoy: string): boolean {
  const n = tipo === 'DIA' ? 10 : 7;
  return fecha.slice(0, n) > hoy.slice(0, n);
}

export function etiquetaPeriodo(fecha: string, tipo: PeriodoTipo): string {
  const [a, m, d] = fecha.split('-');
  return tipo === 'DIA' ? `${d}/${m}/${a}` : `${m}/${a}`;
}

/** Importe tipeado (coma o punto) → texto para el servidor, o null. */
export function importeTipeado(v: string): string | null {
  const t = v.trim().replace(',', '.');
  return /^\d{1,10}(\.\d{1,2})?$/.test(t) && Number(t) > 0 ? t : null;
}
