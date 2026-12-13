/**
 * Reglas de selección del formulario «Solicitud de análisis».
 * Códigos alineados a `laboratorio/catalogo_solicitud_papel.py`.
 */

/** Cartucho Finecare: Troponina I + CPK-MB + Mioglobina siempre juntas. */
export const CARTUCHO_CARDIACO_CODIGOS = ['TROP_I', 'CPK_MB', 'MIOG'] as const;

/**
 * EAB estándar: ionograma (Na/K/Cl + CA_ION vía panel) + lactato + Ca iónico.
 * No incluye HTO ni GLU.
 */
export const EAB_INCLUYE_CODIGOS = {
  paneles: ['PAN_IONO'] as const,
  examenes: ['LACT', 'CA_ION'] as const,
};

/**
 * EAB quirófano: lo mismo que el estándar + glucosa + hematocrito.
 * Ionograma = Na, K, Cl y calcio iónico (panel PAN_IONO).
 */
export const EAB_QUIROFANO_INCLUYE_CODIGOS = {
  paneles: ['PAN_IONO'] as const,
  examenes: ['LACT', 'CA_ION', 'GLU', 'HTO'] as const,
};

/**
 * Lo que agrega el quirófano por encima del EAB estándar (glucosa + hematocrito).
 * Al destildar el último panel de quirófano se quitan si los agregó la regla.
 */
export const EAB_QUIROFANO_SOLO_CODIGOS: readonly string[] = EAB_QUIROFANO_INCLUYE_CODIGOS.examenes.filter(
  (c) => !(EAB_INCLUYE_CODIGOS.examenes as readonly string[]).includes(c)
);

/**
 * @deprecated El EAB estándar ya no agrega HTO. Conservado vacío por compat
 * de imports; el HTO de quirófano va en `EAB_QUIROFANO_INCLUYE_CODIGOS`.
 */
export const EAB_SIN_HEMO_INCLUYE_CODIGOS = [] as const;

/**
 * Al pedir CAIE (calcio iónico estimado): incluir Ca total y proteínas
 * para Zeisler. CA_ION / K-ión medido no dispara esta regla.
 * Con EAB el iónico de equipo sigue siendo CA_ION (sin insumos Zeisler).
 */
export const CAIE_INCLUYE_CODIGOS = ['CA', 'PROT_T'] as const;

/**
 * Al pedir RAC suelto: incluir microalbuminuria y creatinuria (insumos del cálculo).
 * Alineado a `laboratorio.calculos_derivados.INSUMOS_POR_CODIGO_CALCULADO['RAC']`.
 */
export const RAC_INCLUYE_CODIGOS = ['MICROALB', 'CREA_U'] as const;

/**
 * Al pedir RAR suelto: incluir aldosterona y actividad de renina.
 * Alineado a `laboratorio.calculos_derivados.INSUMOS_POR_CODIGO_CALCULADO['RAR']`.
 */
export const RAR_INCLUYE_CODIGOS = ['ALDOS', 'ARPLA'] as const;

/**
 * Al pedir coagulograma se incluye el hemograma (plaquetas y resto del perfil).
 * Misma mecánica que EAB → ionograma: se agrega el panel, no un examen suelto.
 */
export const PANEL_COAGULOGRAMA = 'PAN_COAG';
export const PANEL_HEMOGRAMA = 'PAN_HEMO';
export const COAG_INCLUYE_CODIGOS = {
  paneles: ['PAN_HEMO'] as const,
  examenes: [] as const,
};
/**
 * @deprecated Reemplazado por `COAG_INCLUYE_CODIGOS` (panel hemograma completo).
 * Conservado vacío por compat de imports.
 */
export const COAG_SIN_HEMO_INCLUYE_CODIGOS = [] as const;

/**
 * Calculados que se ofrecen sueltos en «Agregar» aunque su panel ya esté en la
 * grilla (p. ej. RAC cubierto por PAN_MALB_AZ). Al seleccionarlos se agregan
 * los insumos vía las reglas de inclusión.
 */
export const EXAMENES_SOLICITABLES_AUNQUE_CUBIERTOS_POR_GRILLA = new Set([
  'RAC',
]);

/** EAB estándar (internación/guardia). */
export const PANELES_EAB = new Set(['PAN_EAB_ART', 'PAN_EAB_VEN']);

/** EAB quirófano (gas + extras en componentes del panel). */
export const PANELES_EAB_QUIROFANO = new Set(['PAN_EAB_Q_ART', 'PAN_EAB_Q_VEN']);

/** Componentes del formulario que no deben ir sueltos si su panel ya está pedido. */
export const EXAMENES_CUBIERTOS_POR_PANEL: Record<string, string> = {
  INR: 'PAN_COAG',
  CL: 'PAN_IONO',
  CA_ION: 'PAN_IONO',
  PLAQ: 'PAN_HEMO',
  HTO: 'PAN_HEMO',
};

export function esCodigoCartuchoCardiaco(codigo: string | undefined): boolean {
  return Boolean(codigo && (CARTUCHO_CARDIACO_CODIGOS as readonly string[]).includes(codigo));
}

export function esPanelEab(codigo: string | undefined): boolean {
  return Boolean(codigo && PANELES_EAB.has(codigo));
}

export function esPanelEabQuirofano(codigo: string | undefined): boolean {
  return Boolean(codigo && PANELES_EAB_QUIROFANO.has(codigo));
}

/** Estándar o quirófano: dispara auto ionograma + lactato (+ CA_ION). */
export function esPanelEabDisparaIonoLact(codigo: string | undefined): boolean {
  return esPanelEab(codigo) || esPanelEabQuirofano(codigo);
}
