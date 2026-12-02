/**
 * Agrupa resultados de una orden LIMS por panel solicitado y exámenes sueltos.
 * Si la orden no trae paneles (p. ej. import LabWin), infiere perfiles por códigos.
 */
import {
  applyOrdenGrupos,
  grupoKeyPanel,
  grupoKeyResultado,
} from './limsOrdenInforme';
import type { ResultadoExamenLims, SolicitudExamenLims } from '../types/lims';

export interface GrupoResultadosOrden {
  key: string;
  titulo: string;
  codigo?: string;
  resultados: ResultadoExamenLims[];
}

/** Perfiles clínicos conocidos (códigos LIMS) para agrupar sin paneles_resumen. */
export const PERFILES_POR_CODIGO: ReadonlyArray<{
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
    examenes: ['FIO2', 'PH_ART', 'PO2_ART', 'PCO2_ART', 'SAT_O2_ART', 'HCO3_ART', 'BE_ART'],
  },
  {
    codigo: 'PAN_EAB_VEN',
    nombre: 'EAB venoso',
    examenes: ['FIO2', 'PH_VEN', 'PO2_VEN', 'PCO2_VEN', 'SAT_O2_VEN', 'HCO3_VEN', 'BE_VEN'],
  },
  {
    codigo: 'PAN_EAB_Q_ART',
    nombre: 'EAB arterial quirófano',
    examenes: [
      'FIO2', 'PH_ART', 'PO2_ART', 'PCO2_ART', 'SAT_O2_ART', 'HCO3_ART', 'BE_ART',
      'NA', 'K', 'CL', 'CA_ION', 'LACT', 'HTO', 'GLU',
    ],
  },
  {
    codigo: 'PAN_EAB_Q_VEN',
    nombre: 'EAB venoso quirófano',
    examenes: [
      'FIO2', 'PH_VEN', 'PO2_VEN', 'PCO2_VEN', 'SAT_O2_VEN', 'HCO3_VEN', 'BE_VEN',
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
    codigo: 'PAN_FERR',
    nombre: 'Perfil férrico',
    examenes: ['FERR', 'UIBC', 'FERRIT', 'CF', 'SAT_FE', 'TRANS'],
  },
  {
    codigo: 'PAN_CLEAR',
    nombre: 'Clearance de creatinina',
    examenes: ['CREATI', 'CREA_U', 'DIUR', 'CREA_U24', 'CLEAR_CREA'],
  },
  {
    codigo: 'PAN_CTOG',
    nombre: 'Curva de tolerancia a la glucosa (CTOG)',
    examenes: ['GLU_0', 'GLU120'],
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
    codigo: 'PAN_ENA',
    nombre: 'ENA - Antígenos nucleares extraíbles Ac.IgG',
    examenes: ['ENA_RO52', 'ENA_RO60', 'ENA_SSB', 'ENA_RNP', 'ENA_SM'],
  },
];

/** Agrupa CA / PROT_T / CAIE cuando el estimado Zeisler está pedido. */
export const GRUPO_CA_ION_ZEISLER = {
  codigo: 'GRP_CA_ION',
  nombre: 'Calcio iónico estimado',
  examenes: ['CA', 'PROT_T', 'CAIE'] as const,
};

function sortByPanelOrder(
  resultados: ResultadoExamenLims[],
  orderedIds: number[] | undefined
): ResultadoExamenLims[] {
  if (!orderedIds?.length) {
    return resultados;
  }
  const rank = new Map(orderedIds.map((id, index) => [id, index]));
  return [...resultados].sort(
    (a, b) =>
      (rank.get(a.tipo_examen) ?? 10_000) - (rank.get(b.tipo_examen) ?? 10_000)
  );
}

function sortByCodigoOrder(
  resultados: ResultadoExamenLims[],
  orderedCodigos: readonly string[]
): ResultadoExamenLims[] {
  const rank = new Map(orderedCodigos.map((c, i) => [c.toUpperCase(), i]));
  return [...resultados].sort((a, b) => {
    const ca = (a.tipo_examen_codigo || '').toUpperCase();
    const cb = (b.tipo_examen_codigo || '').toUpperCase();
    return (rank.get(ca) ?? 10_000) - (rank.get(cb) ?? 10_000);
  });
}

function inferirGrupoCaIon(
  pool: ResultadoExamenLims[]
): { grupo: GrupoResultadosOrden | null; sobrantes: ResultadoExamenLims[] } {
  const set = new Set(GRUPO_CA_ION_ZEISLER.examenes.map((c) => c.toUpperCase()));
  const match = pool.filter((r) => set.has((r.tipo_examen_codigo || '').toUpperCase()));
  const tieneCaie = match.some(
    (r) => (r.tipo_examen_codigo || '').toUpperCase() === 'CAIE'
  );
  // Solo agrupar si hay CAIE y al menos un insumo (CA o PROT_T).
  if (!tieneCaie) {
    return { grupo: null, sobrantes: pool };
  }
  if (match.length === 1) {
    // Solo CAIE sin insumos aún: suelto.
    return { grupo: null, sobrantes: pool };
  }
  const matchIds = new Set(match.map((r) => r.id));
  return {
    grupo: {
      key: `inferido-${GRUPO_CA_ION_ZEISLER.codigo}`,
      titulo: GRUPO_CA_ION_ZEISLER.nombre,
      codigo: GRUPO_CA_ION_ZEISLER.codigo,
      resultados: sortByCodigoOrder(match, GRUPO_CA_ION_ZEISLER.examenes),
    },
    sobrantes: pool.filter((r) => !matchIds.has(r.id)),
  };
}

function inferirGruposPorCodigo(
  restantes: ResultadoExamenLims[],
  codigosPanelYaUsados: Set<string>
): { grupos: GrupoResultadosOrden[]; sobrantes: ResultadoExamenLims[] } {
  let pool = [...restantes];
  const grupos: GrupoResultadosOrden[] = [];

  const { grupo: grupoCaIon, sobrantes: trasCaIon } = inferirGrupoCaIon(pool);
  if (grupoCaIon) {
    grupos.push(grupoCaIon);
    pool = trasCaIon;
  }

  for (const perfil of PERFILES_POR_CODIGO) {
    if (codigosPanelYaUsados.has(perfil.codigo)) continue;
    const set = new Set(perfil.examenes.map((c) => c.toUpperCase()));
    const match = pool.filter((r) => set.has((r.tipo_examen_codigo || '').toUpperCase()));
    // Al menos 2 analitos del perfil (o todos si el perfil es chico).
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

  return { grupos, sobrantes: pool };
}

export function groupResultadosPorPanel(
  orden: Pick<SolicitudExamenLims, 'paneles_resumen' | 'tipos_examen' | 'orden_grupos_informe'>,
  resultados: ResultadoExamenLims[]
): GrupoResultadosOrden[] {
  const paneles = orden.paneles_resumen ?? [];
  const assignedResultIds = new Set<number>();
  const grupos: GrupoResultadosOrden[] = [];
  const codigosPanelUsados = new Set<string>();

  for (const panel of paneles) {
    const idsPanel = new Set(panel.tipos_examen_ids);
    const rows = sortByPanelOrder(
      resultados.filter((r) => idsPanel.has(r.tipo_examen)),
      panel.tipos_examen_ids
    );
    rows.forEach((r) => assignedResultIds.add(r.id));
    if (panel.codigo) codigosPanelUsados.add(panel.codigo);
    if (rows.length > 0) {
      grupos.push({
        key: grupoKeyPanel(panel.id),
        titulo: panel.nombre,
        codigo: panel.codigo,
        resultados: rows,
      });
    }
  }

  const sinPanel = resultados.filter((r) => !assignedResultIds.has(r.id));
  const { grupos: inferidos, sobrantes } = inferirGruposPorCodigo(sinPanel, codigosPanelUsados);
  grupos.push(...inferidos);

  for (const r of sobrantes) {
    grupos.push({
      key: grupoKeyResultado(r.id),
      titulo: r.tipo_examen_nombre || `Examen #${r.tipo_examen}`,
      resultados: [r],
    });
  }

  if (grupos.length === 0) {
    return grupos;
  }

  return applyOrdenGrupos(grupos, orden.orden_grupos_informe);
}
