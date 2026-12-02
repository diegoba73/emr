/**
 * Orden de grupos en el informe móvil (= PDF / web).
 * Copia acotada de frontend limsOrdenInforme + limsResultadosPanel.
 */
import type { ResultadoMovil } from './types';

export const PANEL_ORINA_COMPLETA = 'PAN_ORI';

const PANELES_ORINA = new Set([
  'PAN_ORI',
  'PAN_IONO_U',
  'PAN_IONO_U24',
  'PAN_MALB_AZ',
  'PAN_MALB24',
  'PAN_PROT24',
  'PAN_CA_U24',
  'PAN_MG_U24',
  'PAN_P_U24',
  'PAN_AU_U24',
  'PAN_UREA_U24',
  'PAN_CREA_U24',
]);

const CODIGOS_ORINA_SUELTOS = new Set(['PROT_U_AZ']);
const MUESTRAS_ORINA = new Set(['ORINA', 'ORINA_24_H']);
const MUESTRAS_SANGRE = new Set([
  'SUERO',
  'SANGRE',
  'SANGRE_EDTA',
  'PLASMA_CITRATO',
  'SANGRE_ERITRO',
  'SANGRE_CITRATO_VSG',
  'SANGRE_HEPARINA',
  'SANGRE_HEPARINA_ART',
  'SANGRE_HEPARINA_VEN',
  'PLASMA_HEPARINA',
]);

/** Alineado a materiales_pedido_catalogo.PREFIJOS_ORDEN_MATERIAL. */
const PREFIJOS_ORDEN_MATERIAL: string[] = [
  'ASP', 'COL', 'VISC', 'PH', 'ESPM', 'MIEL', 'FE', 'CIGEN', 'KARI', 'CMA', 'CALC',
  'RBC', 'NC', 'LEU', 'RAN', 'HTO', 'PAN_DIF', 'NEUT', 'LINF', 'MOMA', 'EOS', 'OTRA',
  'CRIS', 'HEMOS', 'CITOL', 'CITO', 'GLU', 'PROT', 'ALB', 'LDH', 'LACT', 'ADA', 'AMIL',
  'TG', 'CHOL', 'QUIL', 'BILI', 'CREA', 'CEA', 'B2TR', 'BTRA', 'FRUC', 'SOH', 'CALP',
  'ELAS', 'GRAS', 'UREA', 'CL',
];
const PREFIJO_MATERIAL_RANK = new Map(PREFIJOS_ORDEN_MATERIAL.map((p, i) => [p, i]));
const PREFIJOS_MATERIAL_MATCH = [...PREFIJOS_ORDEN_MATERIAL].sort((a, b) => b.length - a.length);

function prefijoCodigoMaterial(codigo: string): string | null {
  const c = codigo.toUpperCase();
  for (const pref of PREFIJOS_MATERIAL_MATCH) {
    if (c === pref || c.startsWith(`${pref}_`)) return pref;
  }
  return null;
}

function rankPresentacionCodigoMaterial(codigo: string, muestra: string): number | null {
  if (!codigo || !codigo.includes('_')) return null;
  if (MUESTRAS_ORINA.has(muestra) || MUESTRAS_SANGRE.has(muestra)) return null;
  if (/_(ART|VEN)$/.test(codigo)) return null;
  const pref = prefijoCodigoMaterial(codigo);
  if (pref == null) return null;
  if (!muestra && pref === 'COL' && codigo === 'COL_TOT') return null;
  return PREFIJO_MATERIAL_RANK.get(pref) ?? 9_000;
}

/** Fila a fila (izq → der) del formulario papel «Solicitud de análisis». */
export const ORDEN_FORMULARIO_PAPEL: string[] = [
  'PAN_HEMO', 'CPK', 'HBA1C', 'CPK_MB', 'GLU', 'TROP_I', 'UREA', 'MIOG', 'CREATI', 'TROP_US',
  'AU', 'PROBNP', 'CA', 'DDIM', 'MG', 'PAN_ORI', 'P', 'PAN_CLEAR', 'PAN_FERR', 'PAN_IONO_U24',
  'PAN_IONO', 'PAN_IONO_U', 'CL', 'PAN_PROT24', 'CA_ION', 'PROT_U_AZ', 'PAN_LIP', 'PAN_MALB24',
  'PAN_HEP', 'PAN_MALB_AZ', 'PROT_T', 'PAN_ELP', 'ALB', 'LPA', 'PAN_COAG', 'PSA', 'INR', 'TSH',
  'VSG', 'T3', 'PCR_US', 'T4', 'AMIL', 'T4L', 'LIP', 'B12', 'GGT', 'VITD', 'LDH', 'PAN_EAB_ART',
  'HBVAGS', 'PAN_EAB_VEN', 'HCVG', 'PAN_EAB_Q_ART', 'HIVAC', 'PAN_EAB_Q_VEN', 'VDRL', 'LACT',
  'GRUPO',
];

/** Orden de presentación clínica (informe / resultados), alineado al web. */
const ORDEN_PRESENTACION_PEDIDO: string[] = [
  'PAN_HEMO', 'GLU', 'HBA1C', 'UREA', 'CREATI', 'PAN_CLEAR', 'AU', 'CA', 'MG', 'P', 'PROT_T', 'ALB',
  'FERR', 'UIBC', 'GOT', 'GPT', 'FAL', 'BIL_T', 'BIL_D', 'BIL_I', 'COL_TOT', 'HDL', 'TG',
  'LDL', 'VLDL', 'PCR_US', 'AMIL', 'LIP', 'GGT', 'LDH', 'PAN_HEP', 'PAN_LIP', 'PAN_IONO',
  'CPK', 'CPK_MB', 'TROP_I', 'TROP_US', 'MIOG', 'PAN_ENA',
];

const ORDEN_PAPEL_RANK = new Map(ORDEN_PRESENTACION_PEDIDO.map((c, i) => [c, i]));

const PERFILES_POR_CODIGO: ReadonlyArray<{
  codigo: string;
  nombre: string;
  examenes: readonly string[];
}> = [
  {
    codigo: 'PAN_HEMO',
    nombre: 'Hemograma',
    examenes: [
      'HEMATIES', 'HTO', 'HGB', 'RDW', 'VCM', 'HCM', 'CHCM', 'PLAQ', 'LEUCO',
      'NEUT_CAY', 'NEUT_SEG', 'EOS', 'BAS', 'LINF', 'MONO',
    ],
  },
  {
    codigo: 'PAN_EAB_ART',
    nombre: 'EAB arterial',
    examenes: ['PH_ART', 'PO2_ART', 'PCO2_ART', 'SAT_O2_ART', 'HCO3_ART', 'BE_ART'],
  },
  {
    codigo: 'PAN_EAB_VEN',
    nombre: 'EAB venoso',
    examenes: ['PH_VEN', 'PO2_VEN', 'PCO2_VEN', 'SAT_O2_VEN', 'HCO3_VEN', 'BE_VEN'],
  },
  {
    codigo: 'PAN_EAB_Q_ART',
    nombre: 'EAB arterial quirófano',
    examenes: [
      'PH_ART', 'PO2_ART', 'PCO2_ART', 'SAT_O2_ART', 'HCO3_ART', 'BE_ART',
      'NA', 'K', 'CL', 'CA_ION', 'LACT', 'HTO', 'GLU',
    ],
  },
  {
    codigo: 'PAN_EAB_Q_VEN',
    nombre: 'EAB venoso quirófano',
    examenes: [
      'PH_VEN', 'PO2_VEN', 'PCO2_VEN', 'SAT_O2_VEN', 'HCO3_VEN', 'BE_VEN',
      'NA', 'K', 'CL', 'CA_ION', 'LACT', 'HTO', 'GLU',
    ],
  },
  {
    codigo: 'PAN_IONO',
    nombre: 'Ionograma plasmático',
    examenes: ['NA', 'K', 'CL', 'CA_ION'],
  },
  {
    codigo: 'PAN_LIP',
    nombre: 'Perfil lipídico',
    examenes: [
      'COL_TOT', 'LDL', 'VLDL', 'HDL', 'TG', 'COL_NO_LDL', 'COL_RESID', 'RATIO_CT_HDL',
    ],
  },
  {
    codigo: 'PAN_HEP',
    nombre: 'Hepatograma',
    examenes: ['GOT', 'GPT', 'FAL', 'BIL_T', 'BIL_D', 'BIL_I'],
  },
  {
    codigo: 'PAN_COAG',
    nombre: 'Coagulograma básico',
    examenes: ['TP', 'PP', 'INR', 'KPTT'],
  },
  {
    codigo: 'PAN_ORI',
    nombre: 'Orina completa',
    examenes: [
      'ORI_COLOR', 'ORI_ASP', 'ORI_DENS', 'ORI_PH', 'ORI_GLU', 'ORI_BIL',
      'ORI_NIT', 'ORI_CET', 'ORI_CEL', 'ORI_LEU', 'ORI_HEM', 'ORI_PIO',
      'ORI_MUC', 'ORI_CRIS', 'ORI_CONC',
    ],
  },
  {
    codigo: 'PAN_IONO_U24',
    nombre: 'Ionograma urinario 24 hs',
    examenes: ['NA_U', 'K_U', 'CL_U', 'DIUR', 'NA_U24', 'K_U24', 'CL_U24'],
  },
  {
    codigo: 'PAN_MALB24',
    nombre: 'Microalbuminuria 24 hs',
    examenes: ['MICROALB', 'DIUR', 'MICROALB_24'],
  },
  {
    codigo: 'PAN_MALB_AZ',
    nombre: 'Microalbuminuria al azar',
    examenes: ['MICROALB', 'CREA_U', 'RAC'],
  },
  {
    codigo: 'PAN_PROT24',
    nombre: 'Proteinuria 24 hs',
    examenes: ['PROT_U_EQ', 'DIUR', 'PROT_U_24'],
  },
  {
    codigo: 'PAN_CA_U24',
    nombre: 'Calciuria 24 hs',
    examenes: ['CA_U', 'DIUR', 'CA_U24'],
  },
  {
    codigo: 'PAN_MG_U24',
    nombre: 'Magnesuria 24 hs',
    examenes: ['MG_U', 'DIUR', 'MG_U24'],
  },
  {
    codigo: 'PAN_P_U24',
    nombre: 'Fosfaturia 24 hs',
    examenes: ['P_U', 'DIUR', 'P_U24'],
  },
  {
    codigo: 'PAN_AU_U24',
    nombre: 'Uricuria 24 hs',
    examenes: ['AU_U', 'DIUR', 'AU_U24'],
  },
  {
    codigo: 'PAN_UREA_U24',
    nombre: 'Urea urinaria 24 hs',
    examenes: ['UREA_U', 'DIUR', 'UREA_U24'],
  },
  {
    codigo: 'PAN_CREA_U24',
    nombre: 'Creatininuria 24 hs',
    examenes: ['CREA_U', 'DIUR', 'CREA_U24'],
  },
  {
    codigo: 'PAN_CLEAR',
    nombre: 'Clearance de creatinina',
    examenes: ['CREATI', 'CREA_U', 'DIUR', 'CREA_U24', 'CLEAR_CREA'],
  },
  {
    codigo: 'PAN_ENA',
    nombre: 'ENA - Antígenos nucleares extraíbles Ac.IgG',
    examenes: ['ENA_RO52', 'ENA_RO60', 'ENA_SSB', 'ENA_RNP', 'ENA_SM'],
  },
];

export interface PanelResumenMovil {
  id: number;
  codigo?: string | null;
  nombre: string;
  tipos_examen_ids: number[];
}

export interface GrupoResultadosMovil {
  key: string;
  titulo: string;
  codigo?: string;
  resultados: ResultadoMovil[];
}

function sortByPanelOrder(resultados: ResultadoMovil[], orderedIds?: number[]): ResultadoMovil[] {
  if (!orderedIds?.length) return resultados;
  const rank = new Map(orderedIds.map((id, index) => [id, index]));
  return [...resultados].sort(
    (a, b) => (rank.get(a.tipo_examen) ?? 10_000) - (rank.get(b.tipo_examen) ?? 10_000)
  );
}

function sortByCodigoOrder(resultados: ResultadoMovil[], orderedCodigos: readonly string[]): ResultadoMovil[] {
  const rank = new Map(orderedCodigos.map((c, i) => [c.toUpperCase(), i]));
  return [...resultados].sort((a, b) => {
    const ca = (a.tipo_examen_codigo || '').toUpperCase();
    const cb = (b.tipo_examen_codigo || '').toUpperCase();
    return (rank.get(ca) ?? 10_000) - (rank.get(cb) ?? 10_000);
  });
}

function esGrupoOrina(grupo: GrupoResultadosMovil): boolean {
  if (grupo.codigo && PANELES_ORINA.has(grupo.codigo)) return true;
  if (grupo.resultados.length >= 1) {
    if (grupo.codigo && !PANELES_ORINA.has(grupo.codigo)) return false;
    const r = grupo.resultados[0];
    const codigo = (r.tipo_examen_codigo || '').toUpperCase();
    if (CODIGOS_ORINA_SUELTOS.has(codigo)) return true;
    const muestra = (r.tipo_examen_muestra_codigo || '').toUpperCase();
    if (MUESTRAS_ORINA.has(muestra)) return true;
  }
  return false;
}

function codigoGrupo(grupo: GrupoResultadosMovil): string {
  if (grupo.codigo) return grupo.codigo.toUpperCase();
  if (grupo.resultados.length === 1) {
    return (grupo.resultados[0].tipo_examen_codigo || '').toUpperCase();
  }
  return '';
}

function prioridadGrupoDefault(grupo: GrupoResultadosMovil): number {
  const codigo = codigoGrupo(grupo);
  const presentacionLen = ORDEN_PRESENTACION_PEDIDO.length;
  if (esGrupoOrina(grupo)) {
    const baseOrina = presentacionLen + 1000;
    if (codigo === PANEL_ORINA_COMPLETA) return baseOrina + 10_000;
    return baseOrina + (ORDEN_PAPEL_RANK.get(codigo) ?? 5_000);
  }
  if (codigo && ORDEN_PAPEL_RANK.has(codigo)) {
    return ORDEN_PAPEL_RANK.get(codigo)!;
  }
  const muestra = (grupo.resultados[0]?.tipo_examen_muestra_codigo || '').toUpperCase();
  const matRank = rankPresentacionCodigoMaterial(codigo, muestra);
  if (matRank != null) {
    return presentacionLen + matRank;
  }
  const base = presentacionLen + 100;
  if (grupo.codigo === 'PAN_HEMO') return base;
  if (grupo.key.startsWith('panel-') || grupo.key.startsWith('inferido-') || grupo.resultados.length > 1) {
    return base + 100;
  }
  return base + 200;
}

function ordenarGruposPorDefecto(grupos: GrupoResultadosMovil[]): GrupoResultadosMovil[] {
  return forzarOrinaCompletaUltima(
    [...grupos].sort(
      (a, b) =>
        prioridadGrupoDefault(a) - prioridadGrupoDefault(b) ||
        a.titulo.localeCompare(b.titulo, 'es') ||
        a.key.localeCompare(b.key)
    )
  );
}

function forzarOrinaCompletaUltima(grupos: GrupoResultadosMovil[]): GrupoResultadosMovil[] {
  const ori = grupos.filter((g) => (g.codigo || '').toUpperCase() === PANEL_ORINA_COMPLETA);
  if (!ori.length) return grupos;
  const resto = grupos.filter((g) => (g.codigo || '').toUpperCase() !== PANEL_ORINA_COMPLETA);
  return [...resto, ...ori];
}

function applyOrdenGrupos(
  grupos: GrupoResultadosMovil[],
  ordenCustom?: string[] | null
): GrupoResultadosMovil[] {
  if (!ordenCustom?.length) return ordenarGruposPorDefecto(grupos);
  const byKey = new Map(grupos.map((g) => [g.key, g]));
  const ordered: GrupoResultadosMovil[] = [];
  const seen = new Set<string>();
  for (const key of ordenCustom) {
    const grupo = byKey.get(key);
    if (grupo && !seen.has(key)) {
      ordered.push(grupo);
      seen.add(key);
    }
  }
  const rest = grupos.filter((g) => !seen.has(g.key));
  if (rest.length) ordered.push(...ordenarGruposPorDefecto(rest));
  return forzarOrinaCompletaUltima(ordered);
}

export function groupResultadosInformeMovil(
  orden: {
    paneles_resumen?: PanelResumenMovil[];
    orden_grupos_informe?: string[];
  },
  resultados: ResultadoMovil[]
): GrupoResultadosMovil[] {
  const paneles = orden.paneles_resumen ?? [];
  const assigned = new Set<number>();
  const grupos: GrupoResultadosMovil[] = [];
  const codigosUsados = new Set<string>();

  for (const panel of paneles) {
    const idsPanel = new Set(panel.tipos_examen_ids);
    const rows = sortByPanelOrder(
      resultados.filter((r) => idsPanel.has(r.tipo_examen)),
      panel.tipos_examen_ids
    );
    rows.forEach((r) => assigned.add(r.id));
    if (panel.codigo) codigosUsados.add(panel.codigo);
    if (rows.length > 0) {
      grupos.push({
        key: `panel-${panel.id}`,
        titulo: panel.nombre,
        codigo: panel.codigo ?? undefined,
        resultados: rows,
      });
    }
  }

  let pool = resultados.filter((r) => !assigned.has(r.id));
  for (const perfil of PERFILES_POR_CODIGO) {
    if (codigosUsados.has(perfil.codigo)) continue;
    const set = new Set(perfil.examenes.map((c) => c.toUpperCase()));
    const match = pool.filter((r) => set.has((r.tipo_examen_codigo || '').toUpperCase()));
    const umbral = Math.min(2, perfil.examenes.length);
    if (match.length < umbral) continue;
    const matchIds = new Set(match.map((r) => r.id));
    grupos.push({
      key: `inferido-${perfil.codigo}`,
      titulo: perfil.nombre,
      codigo: perfil.codigo,
      resultados: sortByCodigoOrder(match, perfil.examenes),
    });
    pool = pool.filter((r) => !matchIds.has(r.id));
  }

  for (const r of pool) {
    grupos.push({
      key: `resultado-${r.id}`,
      titulo: r.tipo_examen_nombre || `Examen #${r.tipo_examen}`,
      resultados: [r],
    });
  }

  if (!grupos.length) return grupos;
  return applyOrdenGrupos(grupos, orden.orden_grupos_informe);
}
