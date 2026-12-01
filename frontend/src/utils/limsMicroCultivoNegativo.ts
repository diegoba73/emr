import type {
  AisladoMicrobiologico,
  FraseRapidaMicrobiologia,
  LecturaCultivo,
} from '../types/lims';

const LAX_SIGNIFICANCIA = new Set(['CONTAMINANTE', 'FLORA_HABITUAL']);

/** Fallback si no hay frase rápida activa para el camino negativo. */
export const TEXTO_INFORME_FINAL_SIN_DESARROLLO =
  'No se obtuvo desarrollo bacteriano.';

/**
 * Abreviaturas canónicas del catálogo de frases rápidas para el CTA
 * «Crear informe final (sin desarrollo)». Preferir `SIN_DESARROLLO`.
 */
export const ABREVIATURAS_FRASE_SIN_DESARROLLO = [
  'SIN_DESARROLLO',
  'SINDESARROLLO',
  'SINDES',
  'SD',
] as const;

/** Opciones típicas de recuento en urocultivo (UFC/ml). */
export const RECUENTO_BACTERIANO_OPCIONES = [
  '<10³ UFC/ml',
  '10³–10⁴ UFC/ml',
  '10⁴–10⁵ UFC/ml',
  '≥10⁵ UFC/ml',
] as const;

/**
 * ¿Hay al menos una lectura SIN_DESARROLLO y ningún aislado que bloquee
 * la completitud del informe final? (espejo ligero de la regla backend).
 */
export function cultivoNegativoElegibleParaInformeFinal(
  lecturas: LecturaCultivo[],
  aislados: AisladoMicrobiologico[]
): boolean {
  const tieneSinDesarrollo = lecturas.some((l) => l.crecimiento === 'SIN_DESARROLLO');
  if (!tieneSinDesarrollo) return false;
  for (const a of aislados) {
    if (a.estado === 'DESCARTADO') continue;
    if (a.estado === 'SOSPECHADO' && LAX_SIGNIFICANCIA.has(a.significancia || '')) continue;
    if (a.estado === 'SOSPECHADO') return false;
    if (a.estado === 'IDENTIFICADO' && a.requiere_antibiograma) return false;
  }
  return true;
}

/** Todas las lecturas (si hay) son SIN_DESARROLLO. */
export function todasLecturasSinDesarrollo(lecturas: LecturaCultivo[]): boolean {
  return lecturas.length > 0 && lecturas.every((l) => l.crecimiento === 'SIN_DESARROLLO');
}

function abreviaturaNormalizada(abrev?: string | null): string {
  return (abrev || '').trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
}

/**
 * Elige la frase rápida activa para informe final sin desarrollo.
 * Orden: abreviatura canónica → abreviatura que contenga SINDESARROL →
 * texto con «sin desarrollo» / «no se obtuvo desarrollo».
 */
export function resolverFraseInformeFinalSinDesarrollo(
  frases?: FraseRapidaMicrobiologia[] | null
): FraseRapidaMicrobiologia | null {
  const activas = (frases || []).filter(
    (f) => f.activo !== false && Boolean((f.texto || '').trim())
  );
  if (activas.length === 0) return null;

  for (const abrev of ABREVIATURAS_FRASE_SIN_DESARROLLO) {
    const hit = activas.find(
      (f) => (f.abreviatura || '').trim().toUpperCase() === abrev
    );
    if (hit) return hit;
  }

  const fuzzyAbrev = activas.find((f) => {
    const a = abreviaturaNormalizada(f.abreviatura);
    return a.includes('SINDESARROL') || a === 'SINDES';
  });
  if (fuzzyAbrev) return fuzzyAbrev;

  const byTexto = activas.find((f) =>
    /sin\s+desarrollo|no\s+se\s+obtuvo\s+desarrollo/i.test(f.texto || '')
  );
  return byTexto || null;
}

/**
 * Texto de informe negativo: frase rápida configurada si existe;
 * si no, fallback hardcodeado. El recuento va solo en lecturas de cultivo.
 */
export function textoInformeFinalSinDesarrollo(
  _lecturas?: LecturaCultivo[],
  frases?: FraseRapidaMicrobiologia[] | null
): string {
  const frase = resolverFraseInformeFinalSinDesarrollo(frases);
  const texto = (frase?.texto || '').trim();
  return texto || TEXTO_INFORME_FINAL_SIN_DESARROLLO;
}
