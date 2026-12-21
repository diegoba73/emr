/**
 * Valores tipeados en la carga de resultados que el servidor todavía no tiene.
 *
 * Solo en memoria (sin localStorage/sessionStorage: son datos clínicos) y por
 * usuario + orden. Sobrevive a cambiar de pestaña o ir a Recepción y volver;
 * no a recargar la página (para eso está el aviso `beforeunload`).
 */
import type { ResultadoExamenLims } from '../types/lims';
import type { DraftCargaRow } from './limsCargaMuestra';

export interface FilaBorradorCarga {
  row: DraftCargaRow;
  /** Valor del servidor cuando se tipeó: si cambió, no se pisa. */
  base: string;
  /** El operador vació la fila a propósito. */
  borrada: boolean;
  /** Índice/calculado fijado a mano. */
  manual: boolean;
}

export interface BorradorCarga {
  filas: Record<number, FilaBorradorCarga>;
  /** null = sin cambios en observaciones/conclusión. */
  observaciones: string | null;
  /** Observaciones del servidor cuando se empezó a editar: si cambiaron, no se pisan. */
  observacionesBase: string;
}

const borradores = new Map<string, BorradorCarga>();

const clave = (usuarioId: number | string, ordenId: number) => `${usuarioId}:${ordenId}`;

export function baseResultado(
  r: Pick<ResultadoExamenLims, 'valor_obtenido' | 'valor_numerico'>
): string {
  return `${r.valor_obtenido ?? ''}|${r.valor_numerico ?? ''}`;
}

/** Guarda el borrador; si no tiene nada pendiente, lo descarta. */
export function guardarBorradorCarga(
  usuarioId: number | string,
  ordenId: number,
  borrador: BorradorCarga
): void {
  const k = clave(usuarioId, ordenId);
  if (Object.keys(borrador.filas).length === 0 && borrador.observaciones == null) {
    borradores.delete(k);
    return;
  }
  borradores.set(k, borrador);
}

/** Devuelve el borrador y lo saca de memoria (la pantalla pasa a ser la dueña). */
export function tomarBorradorCarga(
  usuarioId: number | string,
  ordenId: number
): BorradorCarga | null {
  const k = clave(usuarioId, ordenId);
  const b = borradores.get(k) ?? null;
  borradores.delete(k);
  return b;
}
