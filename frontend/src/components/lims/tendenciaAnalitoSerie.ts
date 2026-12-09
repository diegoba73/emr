import { numeroParaCalculo } from '../../utils/valorOperador';

/** Punto unificado (histórico o valor actual) para gráfica/tabla de tendencia. */
export interface PuntoTendenciaAnalito {
  fecha: string | null;
  valor: string;
  valorNumerico: number | null;
  unidad: string | null;
  solicitudId: number | null;
  solicitudNumero: string | null;
  esActual: boolean;
}

/** Número para eje Y; acepta ``<0.1`` usando el límite. */
export function parseValorNumerico(raw: string | number | null | undefined): number | null {
  return numeroParaCalculo(raw);
}

/** dd/mm/aaaa [hh:mm] — `Date.parse` lo leería como mes/día. */
const FECHA_DIA_MES = /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:[ ,]+(\d{1,2}):(\d{2}))?/;

/** Instante de la fecha (ISO o dd/mm/aaaa); null si no se puede interpretar. */
export function fechaTendenciaMs(fecha: string | null | undefined): number | null {
  if (!fecha) return null;
  const dm = FECHA_DIA_MES.exec(fecha.trim());
  if (dm) {
    const [, d, m, y, hh, mm] = dm;
    const t = new Date(Number(y), Number(m) - 1, Number(d), Number(hh ?? 0), Number(mm ?? 0)).getTime();
    return Number.isFinite(t) ? t : null;
  }
  const t = Date.parse(fecha);
  return Number.isFinite(t) ? t : null;
}

/** Sin fecha cuenta como la más reciente (el valor en carga). */
function fechaMs(fecha: string | null): number {
  return fechaTendenciaMs(fecha) ?? Number.POSITIVE_INFINITY;
}

/** Une previos + actual; orden cronológico decreciente (más reciente primero). */
export function armarSerieTendencia(args: {
  previos: Array<{
    valor: string;
    valor_numerico?: string | number | null;
    unidad?: string | null;
    fecha: string | null;
    solicitud_id: number;
    solicitud_numero: string | null;
  }>;
  actual?: {
    valor: string;
    valor_numerico?: string | number | null;
    unidad?: string | null;
    fecha?: string | null;
    solicitudId?: number | null;
    solicitudNumero?: string | null;
  } | null;
}): PuntoTendenciaAnalito[] {
  const puntos: PuntoTendenciaAnalito[] = args.previos.map((p) => ({
    fecha: p.fecha,
    valor: p.valor,
    valorNumerico: parseValorNumerico(p.valor_numerico ?? p.valor),
    unidad: p.unidad ?? null,
    solicitudId: p.solicitud_id,
    solicitudNumero: p.solicitud_numero,
    esActual: false,
  }));

  if (args.actual && (args.actual.valor || '').trim()) {
    puntos.push({
      fecha: args.actual.fecha ?? null,
      valor: args.actual.valor,
      valorNumerico: parseValorNumerico(args.actual.valor_numerico ?? args.actual.valor),
      unidad: args.actual.unidad ?? null,
      solicitudId: args.actual.solicitudId ?? null,
      solicitudNumero: args.actual.solicitudNumero ?? null,
      esActual: true,
    });
  }

  return puntos.sort((a, b) => {
    const da = fechaMs(a.fecha);
    const db = fechaMs(b.fecha);
    if (da !== db) return db - da;
    if (a.esActual !== b.esActual) return a.esActual ? -1 : 1;
    return (b.solicitudId ?? 0) - (a.solicitudId ?? 0);
  });
}

export function puntosNumericos(serie: PuntoTendenciaAnalito[]): PuntoTendenciaAnalito[] {
  return serie.filter((p) => p.valorNumerico != null);
}
