/**
 * Comparación contra valores de referencia del catálogo/snapshot
 * (``rango_min`` / ``rango_max`` en TipoExamen → ``*_snapshot`` en ResultadoExamen).
 *
 * Espeja ``laboratorio.resultados_clinicos.calcular_es_patologico``:
 * fuera si valor &lt; min o valor &gt; max; null si no hay número o no hay refs.
 *
 * Aviso de historial en carga: fuera del min/max de previos del paciente.
 */

import { numeroParaCalculo } from './valorOperador';

export function parseValorReferencia(raw: string | number | null | undefined): number | null {
  if (raw == null || raw === '') return null;
  const n = typeof raw === 'number' ? raw : Number(String(raw).replace(',', '.').trim());
  return Number.isFinite(n) ? n : null;
}

/**
 * @returns true fuera de valores de referencia, false dentro, null si no se puede evaluar
 */
export function esFueraDeValoresReferencia(
  valorNumerico: number | null | undefined,
  referenciaMin: string | number | null | undefined,
  referenciaMax: string | number | null | undefined
): boolean | null {
  if (valorNumerico == null || !Number.isFinite(valorNumerico)) return null;
  const min = parseValorReferencia(referenciaMin);
  const max = parseValorReferencia(referenciaMax);
  if (min == null && max == null) return null;
  if (min != null && valorNumerico < min) return true;
  if (max != null && valorNumerico > max) return true;
  return false;
}

/**
 * Refs efectivas para resaltar en carga: snapshot del resultado, o catálogo
 * si aún no se guardó (los snapshots se copian en ``cargar-resultados``).
 */
export function refsEfectivasParaCarga(
  resultado: {
    rango_min_snapshot?: string | number | null;
    rango_max_snapshot?: string | number | null;
  },
  catalogo?: {
    rango_min?: string | number | null;
    rango_max?: string | number | null;
  } | null
): { min: string | number | null; max: string | number | null } {
  const min =
    resultado.rango_min_snapshot != null && resultado.rango_min_snapshot !== ''
      ? resultado.rango_min_snapshot
      : catalogo?.rango_min ?? null;
  const max =
    resultado.rango_max_snapshot != null && resultado.rango_max_snapshot !== ''
      ? resultado.rango_max_snapshot
      : catalogo?.rango_max ?? null;
  return { min: min ?? null, max: max ?? null };
}

export type PrevioParaNivelSimilar = {
  valor: string;
  valor_numerico?: string | number | null;
  fecha?: string | null;
};

export type MotivoAvisoHistorial = 'bajo_historico' | 'supera_historico';

export type ResultadoAvisoHistorial = {
  mostrar: boolean;
  motivo: MotivoAvisoHistorial | null;
  mensaje: string | null;
  etiqueta: string | null;
};

export const AVISO_BAJO_HISTORICO = 'Valor por debajo del histórico';
export const AVISO_SUPERA_HISTORICO = 'Valor supera la tendencia histórica';

/** Extrae números de previos API (orden irrelevante para min/max). */
export function numericosDesdePrevios(
  previos: PrevioParaNivelSimilar[] | null | undefined,
  maxPrevios: number = 10
): number[] {
  if (!previos || previos.length === 0) return [];
  const out: number[] = [];
  for (const p of previos) {
    if (out.length >= maxPrevios) break;
    const n = numeroParaCalculo(p.valor_numerico ?? p.valor);
    if (n != null) out.push(n);
  }
  return out;
}

/**
 * Aviso de historial en carga (caller: fuera de valores de referencia):
 * - actual &lt; min(previos) → por debajo del histórico
 * - actual &gt; max(previos) → supera la tendencia histórica
 * - entre min y max (inclusive) → sin aviso
 */
export function evaluarAvisoHistorialCarga(
  valorActual: number | null | undefined,
  previos: PrevioParaNivelSimilar[] | null | undefined,
  opts?: { maxPrevios?: number }
): ResultadoAvisoHistorial {
  const vacio: ResultadoAvisoHistorial = {
    mostrar: false,
    motivo: null,
    mensaje: null,
    etiqueta: null,
  };
  if (valorActual == null || !Number.isFinite(valorActual)) return vacio;

  const numericos = numericosDesdePrevios(previos, opts?.maxPrevios ?? 10);
  if (numericos.length === 0) return vacio;

  const minH = Math.min(...numericos);
  const maxH = Math.max(...numericos);

  if (valorActual < minH) {
    return {
      mostrar: true,
      motivo: 'bajo_historico',
      mensaje: AVISO_BAJO_HISTORICO,
      etiqueta: AVISO_BAJO_HISTORICO,
    };
  }
  if (valorActual > maxH) {
    return {
      mostrar: true,
      motivo: 'supera_historico',
      mensaje: AVISO_SUPERA_HISTORICO,
      etiqueta: AVISO_SUPERA_HISTORICO,
    };
  }
  return vacio;
}
