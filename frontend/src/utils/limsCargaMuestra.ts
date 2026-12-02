/**
 * Validación y payload para carga de resultados LIMS (B2-C).
 * Sin logs de datos sensibles.
 */
import type { CargarResultadoPayload, LimsTipoExamen, MuestraTransaccional, ResultadoExamenLims } from '../types/lims';
import {
  clinicoDesdeEquipoCreatinuria,
  equipoDesdeClinicoCreatinuria,
  esCreatininuria,
  formatCreatinuriaNumero,
  parseNumeroCarga,
} from './creatinuriaDilucion';
import { convertTicketEntry, entryFromStored, usesTicketEntry } from './entradaResultados';
import { calcChcmGdl, calcHcmPg, calcVcmFl } from './hemogramaIndices';
import {
  CODIGOS_CALCULADOS,
  calcularDerivados,
  esResultadoNoCalculable,
  type DerivadosContexto,
} from './calculosDerivados';
import { getSysmexUnidad } from './sysmexHemograma';
import { numeroParaCalculo, parseValorConOperador } from './valorOperador';

export type CargaDilucionOpts = {
  /** Órdenes nuevas: CREA_U en pantalla = CM260; clínico = ×20. */
  dilucionCreatinuria?: boolean;
} & DerivadosContexto;

/** FiO2 / derivados: figuran en panel pero no se asocian a tubo. */
export function esExamenCalculadoSinMuestraObligatoria(
  te?: LimsTipoExamen | null,
  codigo?: string | null
): boolean {
  if (te?.modo_entrada === 'CALCULADO') return true;
  const c = (codigo || te?.codigo || '').trim().toUpperCase();
  if (c === 'FIO2') return true;
  return Boolean(c && CODIGOS_CALCULADOS.has(c));
}

export const MUESTRA_ESTADOS_PROCESABLES = ['TOMADA', 'RECIBIDA', 'CONSERVADA', 'EN_PROCESO'] as const;

export type DraftCargaRow = {
  valor: string;
  /** Entero tal como sale en el ticket Sysmex (hemograma). */
  valor_sysmex: string;
  valor_numerico: string;
  unidad: string;
  muestra_id: number | null;
};

export function normalizeDraftRow(row?: Partial<DraftCargaRow> | null): DraftCargaRow {
  return {
    valor: row?.valor ?? '',
    valor_sysmex: row?.valor_sysmex ?? '',
    valor_numerico: row?.valor_numerico ?? '',
    unidad: row?.unidad ?? '',
    muestra_id: row?.muestra_id ?? null,
  };
}

export function isMuestraProcesable(estado: string): boolean {
  return (MUESTRA_ESTADOS_PROCESABLES as readonly string[]).includes(estado);
}

export function filterMuestrasProcesables(muestras: MuestraTransaccional[]): MuestraTransaccional[] {
  return muestras.filter((m) => isMuestraProcesable(m.estado));
}

/** Duales: catálogo ORINA + tubo efectivo ORINA_24_H (bidón) en órdenes 24 hs. */
export const CODIGOS_ORINA_DUAL = new Set(['NA_U', 'K_U', 'CL_U', 'CREA_U', 'MICROALB']);

const ORINA_COMPAT = new Set(['ORINA', 'ORINA_24_H']);

/** Química migró HEPARINA→SUERO; tubos vivos pueden seguir en plasma/sangre heparina. */
const LEGACY_HEPARINA_PARA_SUERO = new Set(['PLASMA_HEPARINA', 'SANGRE_HEPARINA']);

/** Lactato (y legacy CAIE/CAIISE) comparten jeringa EAB: catálogo SANGRE_HEPARINA ↔ art/ven. */
const CODIGOS_HEPARINA_COMPARTEN_EAB = new Set([
  'LACT',
  'LACPLA',
  'CAIISE',
  'CAIE',
]);
/** Paquete EAB (iono/CA_ION/HTO/GLU) + lactato: se informan desde jeringa art/ven. */
const CODIGOS_CARGABLES_EN_JERINGA_EAB = new Set([
  ...Array.from(CODIGOS_HEPARINA_COMPARTEN_EAB),
  'NA',
  'K',
  'CL',
  'CA_ION',
  'HTO',
  'GLU',
]);
const JERINGA_EAB = new Set(['SANGRE_HEPARINA_ART', 'SANGRE_HEPARINA_VEN']);
const MUESTRAS_HEPARINA_SANGRE = new Set([
  'SANGRE_HEPARINA',
  'SANGRE_HEPARINA_ART',
  'SANGRE_HEPARINA_VEN',
]);

export function muestraTipoCompatibleConExamen(
  muestra: MuestraTransaccional,
  tipoMuestraRequeridaId?: number | null,
  tipoMuestraCodigo?: string | null,
  codigoExamen?: string | null
): boolean {
  if (tipoMuestraRequeridaId != null && muestra.tipo_muestra === tipoMuestraRequeridaId) {
    return true;
  }
  const req = (tipoMuestraCodigo || '').trim().toUpperCase();
  const got = (muestra.tipo_muestra_codigo || '').trim().toUpperCase();
  if (req && got && req === got) return true;
  if (req === 'SUERO' && LEGACY_HEPARINA_PARA_SUERO.has(got)) return true;
  const exam = (codigoExamen || '').trim().toUpperCase();
  if (exam && CODIGOS_CARGABLES_EN_JERINGA_EAB.has(exam) && JERINGA_EAB.has(got)) {
    return true;
  }
  if (
    exam &&
    CODIGOS_HEPARINA_COMPARTEN_EAB.has(exam) &&
    MUESTRAS_HEPARINA_SANGRE.has(req) &&
    MUESTRAS_HEPARINA_SANGRE.has(got)
  ) {
    return true;
  }
  if (exam && CODIGOS_ORINA_DUAL.has(exam) && ORINA_COMPAT.has(req) && ORINA_COMPAT.has(got)) {
    return true;
  }
  // Sin criterio de material: no excluir por tipo.
  if (tipoMuestraRequeridaId == null && !req) return true;
  return false;
}

export function muestrasCompatiblesParaTipo(
  procesables: MuestraTransaccional[],
  tipoMuestraRequeridaId: number | undefined,
  tipoContenedorId?: number | null,
  tipoMuestraCodigo?: string | null,
  codigoExamen?: string | null
): MuestraTransaccional[] {
  const hasMaterialFilter = tipoMuestraRequeridaId != null || Boolean((tipoMuestraCodigo || '').trim());
  const byMaterial = (pool: MuestraTransaccional[]) =>
    pool.filter((m) =>
      muestraTipoCompatibleConExamen(m, tipoMuestraRequeridaId, tipoMuestraCodigo, codigoExamen)
    );

  let pool = procesables;
  if (tipoContenedorId != null) {
    const byCont = pool.filter((m) => m.tipo_contenedor === tipoContenedorId);
    if (byCont.length > 0) pool = byCont;
  }

  if (hasMaterialFilter) {
    const byMat = byMaterial(pool);
    if (byMat.length > 0) return byMat;
    // Contenedor legacy (p. ej. HEPARINA) sin material canónico: probar todos los tubos.
    if (pool !== procesables) {
      const fallback = byMaterial(procesables);
      if (fallback.length > 0) return fallback;
    }
    return [];
  }
  return pool;
}

export function getTipoExamenCatalog(
  tipoExamenId: number,
  catalog: Map<number, LimsTipoExamen>
): LimsTipoExamen | undefined {
  return catalog.get(tipoExamenId);
}

export function validateCargaResultadosMuestra(
  resultados: ResultadoExamenLims[],
  draft: Record<number, DraftCargaRow>,
  catalog: Map<number, LimsTipoExamen>,
  muestras: MuestraTransaccional[],
  soloIds?: number[]
): string | null {
  for (const r of resultados) {
    if (soloIds && !soloIds.includes(r.id)) continue;
    const row = draft[r.id];
    if (!row) continue;
    const safe = normalizeDraftRow(row);
    const nombre = r.tipo_examen_nombre || String(r.tipo_examen);
    const te = catalog.get(r.tipo_examen);
    const codigo = r.tipo_examen_codigo ?? te?.codigo;

    // Borrar un valor ya informado no exige tubo (el BE no revalida muestra al limpiar).
    if (draftRowClearsServerValue(r, safe, te, codigo)) {
      continue;
    }

    if (
      te?.requiere_muestra &&
      row.muestra_id == null &&
      !esExamenCalculadoSinMuestraObligatoria(te, codigo)
    ) {
      return `El examen ${nombre} requiere una muestra asociada.`;
    }

    if (row.muestra_id != null && (te?.tipo_muestra_requerida != null || r.tipo_examen_muestra_codigo)) {
      const muestra = muestras.find((m) => m.id === row.muestra_id);
      if (
        muestra &&
        !muestraTipoCompatibleConExamen(
          muestra,
          te?.tipo_muestra_requerida,
          r.tipo_examen_muestra_codigo ?? te?.tipo_muestra_codigo,
          codigo
        )
      ) {
        return `La muestra seleccionada no corresponde al tipo requerido para ${nombre}.`;
      }
    }
  }
  return null;
}

export function parseValorNumerico(raw: string): number | string | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const parsed = parseValorConOperador(t);
  if (parsed.numero != null) return parsed.numero;
  return t;
}

export function draftRowHasValue(
  row: DraftCargaRow | Partial<DraftCargaRow> | null | undefined,
  te?: LimsTipoExamen | null,
  codigo?: string | null
): boolean {
  const safe = normalizeDraftRow(row);
  const c = te?.codigo ?? codigo ?? '';
  if (usesTicketEntry(te, c)) {
    return !!safe.valor_sysmex.trim();
  }
  return !!(safe.valor.trim() || safe.valor_numerico.trim());
}

/** True si el resultado ya tenía valor persistido (informado). */
export function resultadoTieneValorGuardado(
  r: Pick<ResultadoExamenLims, 'valor_obtenido' | 'valor_numerico'>
): boolean {
  if ((r.valor_obtenido || '').trim()) return true;
  return r.valor_numerico != null && String(r.valor_numerico).trim() !== '';
}

/** True si el borrador vacía un valor que ya estaba guardado. */
export function draftRowClearsServerValue(
  r: Pick<ResultadoExamenLims, 'valor_obtenido' | 'valor_numerico'>,
  row: DraftCargaRow,
  te?: LimsTipoExamen | null,
  codigo?: string | null
): boolean {
  if (!resultadoTieneValorGuardado(r)) return false;
  const safe = normalizeDraftRow(row);
  const c = te?.codigo ?? codigo ?? '';
  if (usesTicketEntry(te, c)) {
    return !safe.valor_sysmex.trim();
  }
  return !safe.valor.trim() && !safe.valor_numerico.trim();
}

/**
 * True si el valor del borrador difiere del persistido (o es un alta nueva).
 * Evita reenviar filas intactas (p. ej. CREA_U de clearance al guardar proteinograma).
 */
export function draftValoresEquivalentes(a: string, b: string): boolean {
  const left = (a || '').trim();
  const right = (b || '').trim();
  if (left === right) return true;
  const na = Number(left.replace(',', '.'));
  const nb = Number(right.replace(',', '.'));
  return Number.isFinite(na) && Number.isFinite(nb) && na === nb;
}

export function draftRowValueChangedFromServer(
  r: Pick<ResultadoExamenLims, 'valor_obtenido' | 'valor_numerico' | 'tipo_examen_codigo'>,
  row: DraftCargaRow,
  te?: LimsTipoExamen | null,
  codigo?: string | null,
  opts?: CargaDilucionOpts
): boolean {
  const safe = normalizeDraftRow(row);
  const c = te?.codigo ?? codigo ?? r.tipo_examen_codigo;
  if (usesTicketEntry(te, c)) {
    const serverTicket = draftSysmexTicketFromResultado(
      r as ResultadoExamenLims,
      te,
      c
    );
    return safe.valor_sysmex.trim() !== serverTicket.trim();
  }
  const serverValor =
    (r.valor_obtenido || '').trim() ||
    (r.valor_numerico != null && String(r.valor_numerico).trim() !== ''
      ? String(r.valor_numerico).trim()
      : '');
  const draftValor = safe.valor.trim() || safe.valor_numerico.trim();
  if (opts?.dilucionCreatinuria && esCreatininuria(c) && serverValor) {
    const clinico = parseNumeroCarga(serverValor);
    if (clinico != null) {
      const equipoServer = formatCreatinuriaNumero(equipoDesdeClinicoCreatinuria(clinico));
      return !draftValoresEquivalentes(draftValor, equipoServer);
    }
  }
  return !draftValoresEquivalentes(draftValor, serverValor);
}

/** Filas a persistir: valor nuevo/cambiado o borrado explícito. */
export function resultadoDebeGuardarse(
  r: ResultadoExamenLims,
  row: DraftCargaRow,
  te?: LimsTipoExamen | null,
  opts?: CargaDilucionOpts
): boolean {
  const codigo = r.tipo_examen_codigo ?? te?.codigo;
  if (draftRowClearsServerValue(r, row, te, codigo)) return true;
  if (!draftRowHasValue(row, te, codigo)) return false;
  return draftRowValueChangedFromServer(r, row, te, codigo, opts);
}

/**
 * Inicializa el borrador de CREA_U: con dilución activa muestra el valor CM260
 * (clínico persistido ÷ 20).
 */
export function draftCreatinuriaDesdeResultado(
  r: Pick<ResultadoExamenLims, 'valor_obtenido' | 'valor_numerico' | 'tipo_examen_codigo'>,
  dilucionActiva: boolean
): { valor: string; valor_numerico: string } {
  const clinicoRaw =
    r.valor_numerico != null && String(r.valor_numerico).trim() !== ''
      ? String(r.valor_numerico)
      : (r.valor_obtenido || '').trim();
  if (!dilucionActiva || !esCreatininuria(r.tipo_examen_codigo) || !clinicoRaw) {
    return {
      valor: (r.valor_obtenido || '').trim() || clinicoRaw,
      valor_numerico:
        r.valor_numerico != null && String(r.valor_numerico).trim() !== ''
          ? String(r.valor_numerico)
          : '',
    };
  }
  const clinico = parseNumeroCarga(clinicoRaw);
  if (clinico == null) {
    return { valor: clinicoRaw, valor_numerico: clinicoRaw };
  }
  const equipo = formatCreatinuriaNumero(equipoDesdeClinicoCreatinuria(clinico));
  return { valor: equipo, valor_numerico: equipo };
}

/**
 * No reenviar un resultado ya informado si sigue sin tubo y no se está borrando.
 * Evita que CREA_U/etc. de otro panel bloqueen un guardado parcial.
 */
export function resultadoPuedeOmitirseSinMuestra(
  r: ResultadoExamenLims,
  row: DraftCargaRow,
  te?: LimsTipoExamen | null
): boolean {
  const codigo = r.tipo_examen_codigo ?? te?.codigo;
  if (esExamenCalculadoSinMuestraObligatoria(te, codigo)) return false;
  if (!te?.requiere_muestra) return false;
  if (normalizeDraftRow(row).muestra_id != null) return false;
  if (draftRowClearsServerValue(r, row, te, codigo)) return false;
  return resultadoTieneValorGuardado(r);
}

export function validateCargaResultadosValores(
  resultados: ResultadoExamenLims[],
  draft: Record<number, DraftCargaRow>,
  catalog: Map<number, LimsTipoExamen>,
  soloIds: number[]
): string | null {
  for (const r of resultados) {
    if (!soloIds.includes(r.id)) continue;
    const row = draft[r.id];
    if (!row) continue;
    const safe = normalizeDraftRow(row);
    const te = catalog.get(r.tipo_examen);
    const codigo = r.tipo_examen_codigo ?? te?.codigo;
    const nombre = r.tipo_examen_nombre || codigo || String(r.tipo_examen);
    if (usesTicketEntry(te, codigo)) {
      const raw = safe.valor_sysmex.trim();
      if (raw && !convertTicketEntry(te, raw, codigo)) {
        return `${nombre}: valor de ticket inválido. Ingresá solo dígitos, sin punto decimal.`;
      }
      // Ticket vacío = limpiar valor informado (si había).
      continue;
    } else if (!safe.valor.trim() && !safe.valor_numerico.trim()) {
      if (resultadoTieneValorGuardado(r)) continue;
      return `${nombre}: ingresá un valor.`;
    }
  }
  return null;
}

export function buildCargarResultadoPayload(
  resultadoId: number,
  row: DraftCargaRow,
  te?: LimsTipoExamen | null,
  tipoExamenCodigo?: string | null
): CargarResultadoPayload {
  const codigo = te?.codigo ?? tipoExamenCodigo?.trim().toUpperCase() ?? '';
  const ticketEntry = usesTicketEntry(te, codigo);
  const ticketRaw = row.valor_sysmex.trim();

  if (ticketEntry && ticketRaw) {
    const conv = convertTicketEntry(te, ticketRaw, codigo);
    const item: CargarResultadoPayload = {
      id: resultadoId,
      valor: conv?.valorInforme ?? '',
      valor_sysmex: ticketRaw,
    };
    if (conv) {
      item.valor_numerico = Math.round(conv.valorNumerico * 10000) / 10000;
    }
    const unidad = row.unidad.trim() || te?.unidad_default?.trim() || getSysmexUnidad(codigo);
    if (unidad) item.unidad = unidad;
    if (row.muestra_id != null) item.muestra_id = row.muestra_id;
    return item;
  }

  // Ticket vacío o valor vacío: marcar no informado (el BE limpia al recibir valor "").
  if (ticketEntry && !ticketRaw) {
    const item: CargarResultadoPayload = {
      id: resultadoId,
      valor: '',
      valor_sysmex: '',
      valor_numerico: null,
    };
    if (row.muestra_id != null) item.muestra_id = row.muestra_id;
    return item;
  }

  let valor = row.valor.trim();
  const vnStr = row.valor_numerico.trim();
  // Compat: si solo quedó numérico en draft (p. ej. autofill VCM), usarlo como valor.
  if (!valor && vnStr) valor = vnStr;

  const item: CargarResultadoPayload = {
    id: resultadoId,
    valor,
  };

  // Derivar número para flags/tendencias: draft explícito, o Valor si es parseable.
  const vnFromDraft = parseValorNumerico(vnStr);
  if (!valor) {
    item.valor_numerico = null;
  } else if (esResultadoNoCalculable(valor)) {
    item.valor_numerico = null;
  } else if (vnFromDraft !== undefined && typeof vnFromDraft === 'number') {
    item.valor_numerico = vnFromDraft;
  } else {
    const vnFromValor = parseValorNumerico(valor);
    if (vnFromValor !== undefined && typeof vnFromValor === 'number') {
      item.valor_numerico = vnFromValor;
    }
  }

  const unidad = row.unidad.trim();
  if (unidad) item.unidad = unidad;

  if (row.muestra_id != null) {
    item.muestra_id = row.muestra_id;
  }

  return item;
}

/**
 * Mapa codigo→valor clínico para sugerir conclusión con el borrador de pantalla
 * (incluye conversión Sysmex). Si la fila no tiene draft, usa valor ya guardado.
 */
export function buildValoresBorradorConclusion(
  resultados: ResultadoExamenLims[],
  draft: Record<number, DraftCargaRow>,
  catalog: Map<number, LimsTipoExamen>,
  opts?: CargaDilucionOpts
): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  for (const r of resultados) {
    const te = catalog.get(r.tipo_examen);
    const codigo = (r.tipo_examen_codigo || te?.codigo || '').trim().toUpperCase();
    if (!codigo) continue;

    const row = draft[r.id];
    if (row && draftRowHasValue(row, te, r.tipo_examen_codigo)) {
      const payload = buildCargarResultadoPayload(r.id, row, te, r.tipo_examen_codigo);
      let raw: string | number | null | undefined = payload.valor_numerico;
      if (raw == null || raw === '') {
        raw = payload.valor?.trim() || null;
      }
      if (raw == null || raw === '') continue;
      if (opts?.dilucionCreatinuria && esCreatininuria(codigo)) {
        const equipo = parseNumeroCarga(raw);
        if (equipo != null) {
          out[codigo] = clinicoDesdeEquipoCreatinuria(equipo);
          continue;
        }
      }
      out[codigo] = raw;
      continue;
    }

    if (r.valor_numerico != null && String(r.valor_numerico).trim() !== '') {
      out[codigo] = r.valor_numerico as string | number;
    } else if ((r.valor_obtenido || '').trim()) {
      out[codigo] = (r.valor_obtenido || '').trim();
    }
  }
  return out;
}

/** Valor clínico numérico desde draft (Sysmex o estándar) para un resultado. */
export function draftValorClinicoNumerico(
  r: ResultadoExamenLims,
  draft: Record<number, DraftCargaRow>,
  catalog: Map<number, LimsTipoExamen>,
  opts?: CargaDilucionOpts
): number | null {
  const te = catalog.get(r.tipo_examen);
  const codigo = (r.tipo_examen_codigo || te?.codigo || '').trim().toUpperCase();
  const row = draft[r.id];
  if (row && draftRowHasValue(row, te, r.tipo_examen_codigo)) {
    const payload = buildCargarResultadoPayload(r.id, row, te, r.tipo_examen_codigo);
    let n: number | null = null;
    if (payload.valor_numerico != null && payload.valor_numerico !== '') {
      n = Number(payload.valor_numerico);
      if (!Number.isFinite(n)) n = null;
    }
    if (n == null) n = numeroParaCalculo(payload.valor);
    if (n == null) return null;
    if (opts?.dilucionCreatinuria && esCreatininuria(codigo)) {
      return clinicoDesdeEquipoCreatinuria(n);
    }
    return n;
  }
  if (r.valor_numerico != null && String(r.valor_numerico).trim() !== '') {
    const n = Number(r.valor_numerico);
    if (Number.isFinite(n)) return n;
  }
  return numeroParaCalculo((r.valor_obtenido || '').trim());
}

function patchIndiceTicket(
  draft: Record<number, DraftCargaRow>,
  r: ResultadoExamenLims,
  catalog: Map<number, LimsTipoExamen>,
  clinical: number,
  manualIds: ReadonlySet<number>
): Record<number, DraftCargaRow> {
  if (manualIds.has(r.id)) return draft;
  const te = catalog.get(r.tipo_examen);
  const row = draft[r.id] || {
    valor: '',
    valor_sysmex: '',
    valor_numerico: '',
    unidad: '',
    muestra_id: null,
  };
  const ticket = entryFromStored(te, clinical, r.tipo_examen_codigo);
  if (!ticket) return draft;
  const conv = convertTicketEntry(te, ticket, r.tipo_examen_codigo);
  const unidad =
    row.unidad.trim() ||
    te?.unidad_default?.trim() ||
    getSysmexUnidad(r.tipo_examen_codigo || te?.codigo) ||
    '';
  return {
    ...draft,
    [r.id]: {
      ...row,
      valor_sysmex: ticket,
      valor: conv?.valorInforme ?? String(clinical),
      valor_numerico: conv ? String(conv.valorNumerico) : String(clinical),
      unidad,
    },
  };
}

function patchValorCalculado(
  draft: Record<number, DraftCargaRow>,
  r: ResultadoExamenLims,
  catalog: Map<number, LimsTipoExamen>,
  clinical: number | null,
  informe: string
): Record<number, DraftCargaRow> {
  const te = catalog.get(r.tipo_examen);
  const row = draft[r.id] || {
    valor: '',
    valor_sysmex: '',
    valor_numerico: '',
    unidad: '',
    muestra_id: null,
  };
  const unidad = row.unidad.trim() || te?.unidad_default?.trim() || '';
  return {
    ...draft,
    [r.id]: {
      ...row,
      valor_sysmex: '',
      valor: informe,
      valor_numerico: clinical == null ? '' : String(clinical),
      unidad,
    },
  };
}

/**
 * Rellena índices hemo (VCM/HCM/CHCM) y parámetros calculados
 * (lípidos / BIL_I / férrico / clearance / Zeisler CAIE).
 * ``manualIds`` / ``clearedIds``: no pisar edición manual ni borrado explícito.
 * Los CALCULADO se sobrescriben salvo que estén en clearedIds.
 */
export function applyAutofillVcmChcm(
  resultados: ResultadoExamenLims[],
  draft: Record<number, DraftCargaRow>,
  catalog: Map<number, LimsTipoExamen>,
  manualIds: ReadonlySet<number>,
  clearedIds: ReadonlySet<number> = new Set(),
  opts?: CargaDilucionOpts
): Record<number, DraftCargaRow> {
  const byCodigo = new Map<string, ResultadoExamenLims>();
  for (const r of resultados) {
    const te = catalog.get(r.tipo_examen);
    const c = (r.tipo_examen_codigo || te?.codigo || '').trim().toUpperCase();
    if (c) byCodigo.set(c, r);
  }

  const locked = (id: number) => manualIds.has(id) || clearedIds.has(id);

  let next = draft;
  const rHgb = byCodigo.get('HGB');
  const rHto = byCodigo.get('HTO');
  const rRbc = byCodigo.get('HEMATIES');
  const rVcm = byCodigo.get('VCM');
  const rHcm = byCodigo.get('HCM');
  const rChcm = byCodigo.get('CHCM');

  if (rHgb && rHto && rRbc) {
    const hgb = draftValorClinicoNumerico(rHgb, next, catalog, opts);
    const hto = draftValorClinicoNumerico(rHto, next, catalog, opts);
    const rbc = draftValorClinicoNumerico(rRbc, next, catalog, opts);
    if (hgb != null && hto != null && rbc != null) {
      const vcm = calcVcmFl(hto, rbc);
      if (rVcm && vcm != null && !locked(rVcm.id)) {
        next = patchIndiceTicket(next, rVcm, catalog, vcm, manualIds);
      }
      const hcm = calcHcmPg(hgb, rbc);
      if (rHcm && hcm != null && !locked(rHcm.id)) {
        next = patchIndiceTicket(next, rHcm, catalog, hcm, manualIds);
      }
      const chcm = calcChcmGdl(hgb, hto);
      if (rChcm && chcm != null && !locked(rChcm.id)) {
        next = patchIndiceTicket(next, rChcm, catalog, chcm, manualIds);
      }
    }
  }

  const valores: Record<string, number | null> = {};
  byCodigo.forEach((r, codigo) => {
    // Fila vaciada a propósito: no alimentar derivados con el valor de servidor.
    if (clearedIds.has(r.id)) {
      valores[codigo] = null;
      return;
    }
    valores[codigo] = draftValorClinicoNumerico(r, next, catalog, opts);
  });
  const derivados = calcularDerivados(valores, {
    edadAnos: opts?.edadAnos,
    sexo: opts?.sexo,
  });
  for (const [codigo, val] of Object.entries(derivados)) {
    const row = byCodigo.get(codigo);
    if (!row) continue;
    if (locked(row.id)) continue;
    next = patchValorCalculado(next, row, catalog, val.numerico, val.informe);
  }

  return next;
}

export function draftSysmexTicketFromResultado(
  r: ResultadoExamenLims,
  te?: LimsTipoExamen | null,
  codigo?: string | null
): string {
  const c = te?.codigo ?? codigo ?? r.tipo_examen_codigo;
  if (!usesTicketEntry(te, c)) return '';
  const fromNumeric = entryFromStored(te, r.valor_numerico, c ?? '');
  if (fromNumeric) return fromNumeric;
  const raw = (r.valor_obtenido ?? '').trim();
  if (/^\d+$/.test(raw)) return raw;
  return '';
}

export function suggestMuestraIdForResultado(
  r: ResultadoExamenLims,
  procesables: MuestraTransaccional[],
  catalog: Map<number, LimsTipoExamen>,
  currentMuestraId: number | null
): number | null {
  if (procesables.length === 0) return null;
  const te = catalog.get(r.tipo_examen);
  const codigo = r.tipo_examen_codigo ?? te?.codigo;
  if (esExamenCalculadoSinMuestraObligatoria(te, codigo)) return null;

  const tipoMuestraCodigo = r.tipo_examen_muestra_codigo ?? te?.tipo_muestra_codigo;
  const tipoMuestraRequerida = te?.tipo_muestra_requerida;
  const current =
    currentMuestraId != null ? procesables.find((m) => m.id === currentMuestraId) : undefined;
  const currentOk =
    current != null &&
    muestraTipoCompatibleConExamen(current, tipoMuestraRequerida, tipoMuestraCodigo, codigo);
  const reqMat = (tipoMuestraCodigo || '').trim().toUpperCase();
  const currentEsLegacyHepParaSuero =
    currentOk &&
    reqMat === 'SUERO' &&
    LEGACY_HEPARINA_PARA_SUERO.has((current?.tipo_muestra_codigo || '').trim().toUpperCase());

  // Mantener tubo compatible, salvo heparina legacy cuando hay SUERO canónico.
  if (currentOk && !currentEsLegacyHepParaSuero) {
    return currentMuestraId;
  }

  const opciones = muestrasCompatiblesParaTipo(
    procesables,
    tipoMuestraRequerida,
    te?.tipo_contenedor,
    tipoMuestraCodigo,
    codigo
  );
  // SUERO canónico: buscar en todos los tubos (el contenedor del catálogo puede
  // seguir en HEPARINA en órdenes/catálogos legacy).
  const canonicas =
    reqMat === 'SUERO'
      ? procesables.filter(
          (m) =>
            (m.tipo_muestra_codigo || '').trim().toUpperCase() === 'SUERO' &&
            muestraTipoCompatibleConExamen(m, tipoMuestraRequerida, tipoMuestraCodigo, codigo)
        )
      : [];
  const poolPreferido = canonicas.length > 0 ? canonicas : opciones;
  if (poolPreferido.length === 1) return poolPreferido[0].id;
  if (poolPreferido.length > 1) {
    // Solo autoelegir entre varios si el filtro redujo el universo (evita EDTA en CPK_MB).
    const filtroActivo =
      Boolean(te?.tipo_contenedor || te?.tipo_muestra_requerida) ||
      poolPreferido.length < procesables.length;
    if (filtroActivo) return poolPreferido[0].id;
  }
  // Legacy heparina sigue siendo válido si no hay SUERO canónico en la orden.
  if (currentOk) return currentMuestraId;
  // Un solo tubo procesable → asociarlo (catálogo tarde o sin tipo en examen).
  if (procesables.length === 1) return procesables[0].id;
  return null;
}
