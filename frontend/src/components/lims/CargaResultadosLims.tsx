import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  IconButton,
  InputAdornment,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material';
import { alpha, type SxProps, type Theme } from '@mui/material/styles';
import KeyboardArrowDownIcon from '@mui/icons-material/KeyboardArrowDown';
import KeyboardArrowUpIcon from '@mui/icons-material/KeyboardArrowUp';
import ShowChartIcon from '@mui/icons-material/ShowChart';
import { createPortal } from 'react-dom';
import toast from 'react-hot-toast';
import type {
  LimsTipoExamen,
  MuestraTransaccional,
  SolicitudExamenLims,
} from '../../types/lims';
import {
  getIqcPrecheck,
  getTiposExamenMap,
  patchOrdenInformeOrden,
  postCargarResultados,
  patchSolicitudExamenLims,
  postSugerirConclusionHemograma,
  postTallaFge,
  type IqcPrecheckResult,
} from '../../services/limsApi';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../utils/apiError';
import { formatFechaDisplay, formatFechaHoraDisplay } from '../../utils/dateFieldFormat';
import { groupResultadosPorPanel } from '../../utils/limsResultadosPanel';
import {
  applyOrdenGrupos,
  PANEL_HEMOGRAMA,
  reorderOrdenGrupos,
  resolveOrdenGrupos,
} from '../../utils/limsOrdenInforme';
import ResultadoRangoInfo from './ResultadoRangoInfo';
import ResultadosOrdenLista from './ResultadosOrdenLista';
import TendenciaAnalitoDialog from './TendenciaAnalitoDialog';
import { limsActionBtnSx } from '../../utils/limsActionButtonSx';
import ValorAnteriorCarga from './ValorAnteriorCarga';
import AnalisisLongitudinalPanel from './AnalisisLongitudinalPanel';
import { useHistorialAnalitos } from './useHistorialAnalitos';
import {
  applyAutofillVcmChcm,
  buildCargarResultadoPayload,
  buildValoresBorradorConclusion,
  draftCreatinuriaDesdeResultado,
  draftRowClearsServerValue,
  draftRowHasValue,
  draftSysmexTicketFromResultado,
  draftValorClinicoNumerico,
  filterMuestrasProcesables,
  getTipoExamenCatalog,
  normalizeDraftRow,
  suggestMuestraIdForResultado,
  validateCargaResultadosMuestra,
  validateCargaResultadosValores,
  resultadoDebeGuardarse,
  resultadoPuedeOmitirseSinMuestra,
  resultadoTieneValorGuardado,
  type DraftCargaRow,
} from '../../utils/limsCargaMuestra';
import {
  baseResultado,
  guardarBorradorCarga,
  tomarBorradorCarga,
  type BorradorCarga,
} from '../../utils/limsCargaBorrador';
import {
  clinicoDesdeEquipoCreatinuria,
  esCreatininuria,
  formatCreatinuriaNumero,
  parseNumeroCarga,
} from '../../utils/creatinuriaDilucion';
import { countResultadosConValor, valorTextoDesdeResultado } from '../../utils/limsOrdenResultados';
import { ordenPuedeCargarResultados } from '../../utils/limsEstadosOrden';
import {
  computeFormulaProgress,
  formatFormulaProgressLabel,
  isCalculadoEntrada,
  isFormulaPercent,
  previewTicketInforme,
  usesTicketEntry,
} from '../../utils/entradaResultados';
import {
  calcAbsolutoFormula,
  calcCaIonZeislerMmolL,
  formatAbsolutoMm3,
  FORMULA_LEUCO_CODIGOS,
  esResultadoNoCalculable,
} from '../../utils/calculosDerivados';
import { getSysmexUnidad } from '../../utils/sysmexHemograma';
import {
  CODIGO_PROT_T,
  esCodigoElpFraccion,
  formatPctElp,
  porcentajeFraccionElp,
} from '../../utils/proteinograma';
import {
  esFueraDeValoresReferencia,
  evaluarAvisoHistorialCarga,
  refsEfectivasParaCarga,
} from '../../utils/valoresReferencia';

export interface CargaResultadosLimsProps {
  orden: SolicitudExamenLims;
  muestras: MuestraTransaccional[];
  canOperate: boolean;
  /** Si false, oculta el formulario de carga/edición (solo lectura). */
  permitirEdicion?: boolean;
  onGuardado: (
    o: SolicitudExamenLims,
    meta?: { informarParcial?: boolean }
  ) => void;
  /** Contenedor de la página donde se montan los botones de guardado; sin él van al pie. */
  guardarSlot?: HTMLElement | null;
  /** «Validar y liberar» es de la página: acá solo se enfoca al completar la carga. */
  validarBtnRef?: React.RefObject<HTMLButtonElement | null>;
  /** Franja fija de la página: los campos enfocados no deben quedar debajo. */
  franjaRef?: React.RefObject<HTMLElement | null>;
  mostrarValidar?: boolean;
  validando?: boolean;
  /** p.ej. obra social no autorizada en ambulatorio. */
  validarDeshabilitado?: boolean;
  /** Dueño del borrador en memoria (otro usuario no lo recupera); sin él no se conserva. */
  usuarioId?: number | string;
}

/** Anchos fijos para que Valor/Unidad/Referencia alineen entre paneles. */
/** La última columna («Informe», orden en el informe) alcanza para el título sin quebrarlo. */
export const CARGA_COL_WIDTHS_STD = ['34%', '28%', '12%', '20%', '72px'] as const;
export const CARGA_COL_WIDTHS_TICKET = ['24%', '24%', '14%', '12%', '18%', '72px'] as const;
/**
 * Anchos mínimos en px para pantallas angostas: Examen + Valor + Unidad entran juntos al
 * inicio (300 px) y Referencia / Informe se recorren con el scroll
 * horizontal interno del panel, sin que las columnas se pisen. Suma = ancho mínimo de la tabla.
 * En angosto el padding horizontal de celda baja a 6 px (ver `cargaTablaSx`).
 */
export const CARGA_COL_MIN_STD = [112, 128, 60, 150, 68] as const;
export const CARGA_COL_MIN_TICKET = [112, 120, 96, 64, 150, 68] as const;
const MQ_CARGA_ANGOSTA = '@media (max-width: 759.95px)';

const sumar = (xs: readonly number[]) => xs.reduce((a, b) => a + b, 0);

/**
 * Estilo visual de la grilla de carga (solo presentación): cabecera tenue, fila con foco
 * resaltada suavemente y campo enfocado bien delineado para ver dónde se escribe.
 * El foco no pisa el borde de error (.Mui-error) ni el resaltado clínico (fondo de
 * fuera de referencia).
 */
const cargaTablaSx = (ticket: boolean): SxProps<Theme> => {
  const pct = ticket ? CARGA_COL_WIDTHS_TICKET : CARGA_COL_WIDTHS_STD;
  const min = ticket ? CARGA_COL_MIN_TICKET : CARGA_COL_MIN_STD;
  const colsDesktop: Record<string, { width: string }> = {};
  const colsAngosta: Record<string, { width: string }> = {};
  pct.forEach((w, i) => {
    colsDesktop[`& col.carga-col-${i}`] = { width: w };
    colsAngosta[`& col.carga-col-${i}`] = { width: `${min[i]}px` };
  });
  return {
    tableLayout: 'fixed',
    width: '100%',
    minWidth: ticket ? 720 : 600,
    ...colsDesktop,
    [MQ_CARGA_ANGOSTA]: {
      minWidth: sumar(min),
      ...colsAngosta,
      '& .MuiTableCell-root': { px: 0.75 },
      ...(!ticket && {
        '& input.MuiInputBase-input[data-carga-focus]': {
          px: 0.75,
          '&::placeholder': { fontSize: '0.8125rem' },
        },
      }),
    },
    ...cargaTablaBaseSx,
  } as SxProps<Theme>;
};

const cargaTablaBaseSx = {
  '& .MuiTableCell-root': {
    textAlign: 'left',
    verticalAlign: 'middle',
    borderBottomColor: 'divider',
    overflowWrap: 'break-word',
  },
  '& tbody .MuiTableCell-root[rowspan]': {
    verticalAlign: 'middle',
  },
  '& thead .MuiTableCell-root': {
    fontSize: '0.75rem',
    fontWeight: 600,
    color: 'text.secondary',
    letterSpacing: 0.2,
    py: 1,
    bgcolor: (t: Theme) =>
      t.palette.mode === 'dark' ? alpha(t.palette.common.white, 0.04) : alpha(t.palette.grey[500], 0.07),
  },
  '& tbody tr:last-of-type > td': { borderBottom: 0 },
  '& tbody tr': { transition: 'background-color 120ms ease' },
  '& tbody tr:focus-within': {
    bgcolor: (t: Theme) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.14 : 0.06),
  },
  // Foco visible solo en campos sin error: el borde rojo de .Mui-error se conserva tal cual
  // y no se cambia el fondo (respeta el resaltado de fuera de referencia).
  '& tbody .MuiOutlinedInput-root.Mui-focused:not(.Mui-error) .MuiOutlinedInput-notchedOutline': {
    borderWidth: 2,
    borderColor: 'primary.main',
  },
  '& tbody .MuiOutlinedInput-root.Mui-focused:not(.Mui-error)': {
    boxShadow: (t: Theme) => `0 0 0 3px ${alpha(t.palette.primary.main, 0.18)}`,
  },
};

function CargaColGroup({ ticket }: { ticket: boolean }) {
  const widths = ticket ? CARGA_COL_WIDTHS_TICKET : CARGA_COL_WIDTHS_STD;
  return (
    <colgroup>
      {widths.map((_w, i) => (
        <col key={i} className={`carga-col-${i}`} />
      ))}
    </colgroup>
  );
}

/** Índices del hemograma que se autocompletan desde HGB/HTO/Hematíes. */
const INDICES_AUTOFILL = new Set(['VCM', 'HCM', 'CHCM']);

type GrupoCarga = ReturnType<typeof groupResultadosPorPanel>[number];

/**
 * Solo presentación: une en un bloque los grupos consecutivos de un único examen para que
 * compartan encabezado. Respeta el orden del informe (y por eso también el de Enter);
 * paneles, hemograma y entrada por ticket conservan su propia tabla.
 */
export function agruparBloquesCarga(
  grupos: GrupoCarga[],
  tiposExamenMap: Map<number, LimsTipoExamen>
): GrupoCarga[][] {
  const esSimple = (g: GrupoCarga) =>
    g.resultados.length === 1 &&
    g.codigo !== PANEL_HEMOGRAMA &&
    !usesTicketEntry(
      tiposExamenMap.get(g.resultados[0].tipo_examen),
      g.resultados[0].tipo_examen_codigo
    );
  const bloques: GrupoCarga[][] = [];
  let abierto = false;
  for (const g of grupos) {
    const simple = esSimple(g);
    if (simple && abierto) bloques[bloques.length - 1].push(g);
    else bloques.push([g]);
    abierto = simple;
  }
  return bloques;
}

/**
 * Claves de foco para navegación con Enter en la grilla de carga.
 * Tras el hemograma: «Sugerir conclusión» y luego el próximo panel.
 * El textarea de conclusión/observaciones NO entra en el recorrido: tras el
 * último valor editable el foco va a Guardar (focusNextField).
 * FiO2 puede repetirse en UI (EAB art + ven); en Enter se deduplica la clave
 * para no volver al primer FiO2 al salir del panel arterial.
 */
export function buildCargaFocusOrder(
  grupos: ReturnType<typeof groupResultadosPorPanel>,
  tiposExamenMap: Map<number, LimsTipoExamen>
): string[] {
  const keys: string[] = [];
  const seen = new Set<string>();
  const pushUnique = (key: string) => {
    if (seen.has(key)) return;
    seen.add(key);
    keys.push(key);
  };
  for (const grupo of grupos) {
    for (const r of grupo.resultados) {
      const te = tiposExamenMap.get(r.tipo_examen);
      if (isCalculadoEntrada(te, r.tipo_examen_codigo)) {
        continue;
      }
      if (usesTicketEntry(te, r.tipo_examen_codigo)) {
        pushUnique(`sysmex-${r.id}`);
      } else {
        pushUnique(`valor-${r.id}`);
      }
    }
    if (grupo.codigo === PANEL_HEMOGRAMA) {
      pushUnique('sugerir-conclusion');
    }
  }
  return keys;
}

/** Primera clave de resultado vacío en el orden de carga (ignora sugerir/observaciones). */
export function resolveFirstEmptyCargaFocusKey(
  focusOrder: string[],
  draft: Record<number, DraftCargaRow>,
  resultados: SolicitudExamenLims['resultados'],
  tiposExamenMap: Map<number, LimsTipoExamen>
): string | null {
  if (!resultados?.length) return null;
  const byId = new Map(resultados.map((r) => [r.id, r]));
  for (const key of focusOrder) {
    const m = /^(?:sysmex|valor)-(\d+)$/.exec(key);
    if (!m) continue;
    const id = Number(m[1]);
    const r = byId.get(id);
    if (!r) continue;
    const te = tiposExamenMap.get(r.tipo_examen);
    if (!draftRowHasValue(draft[id], te, r.tipo_examen_codigo)) {
      return key;
    }
  }
  return null;
}

/**
 * Deja el campo a la vista por debajo de la franja fija. El margen va en el contenedor que
 * desplaza (un scroll-margin en el campo se recorta en el borde de cada tabla) y solo durante
 * el cálculo: fijo, correría la página al enfocar los botones de la propia franja.
 */
function mostrarCampoBajoFranja(el: HTMLElement, franja?: HTMLElement | null) {
  if (typeof el.scrollIntoView !== 'function') return;
  const { style } = document.body;
  const previo = style.scrollPaddingTop;
  if (franja) style.scrollPaddingTop = `${Math.max(0, franja.getBoundingClientRect().bottom) + 16}px`;
  el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  style.scrollPaddingTop = previo;
}

function focusCargaField(key: string): boolean {
  const el = document.querySelector<HTMLElement>(`[data-carga-focus="${key}"]`);
  if (!el) return false;
  if (el instanceof HTMLButtonElement && el.disabled) return false;
  if (
    (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) &&
    (el.disabled || el.readOnly)
  ) {
    return false;
  }
  el.focus();
  if (el instanceof HTMLInputElement && el.type !== 'hidden') {
    try {
      el.select();
    } catch {
      /* algunos inputs no permiten select */
    }
  } else if (el instanceof HTMLTextAreaElement) {
    try {
      el.select();
    } catch {
      /* ignore */
    }
  }
  return true;
}

const CargaResultadosLims: React.FC<CargaResultadosLimsProps> = ({
  orden,
  muestras,
  canOperate,
  permitirEdicion = true,
  onGuardado,
  guardarSlot,
  validarBtnRef,
  franjaRef,
  mostrarValidar = false,
  validando = false,
  validarDeshabilitado = false,
  usuarioId,
}) => {
  const resultados = orden.resultados || [];
  const dilucionCreatinuria = Boolean(orden.crea_u_dilucion_activa);
  const dilucionOpts = useMemo(
    () => ({
      dilucionCreatinuria,
      edadAnos: orden.paciente_edad ?? null,
      sexo: orden.paciente_sexo ?? null,
    }),
    [dilucionCreatinuria, orden.paciente_edad, orden.paciente_sexo]
  );
  const [draft, setDraft] = useState<Record<number, DraftCargaRow>>({});
  const [observacionesOrden, setObservacionesOrden] = useState('');
  const observacionesRef = useRef('');
  /** Conclusión/observaciones editadas o sugeridas que el servidor todavía no tiene. */
  const observacionesSinGuardarRef = useRef(false);
  /** Observaciones del servidor sobre las que se está editando (para no pisar a otro). */
  const observacionesBaseRef = useRef('');
  const observacionesOrdenIdRef = useRef(orden.id);
  const [saving, setSaving] = useState(false);
  /** Guardado en segundo plano al hacer Enter en un resultado. */
  const [autoGuardando, setAutoGuardando] = useState(false);
  /** Se asigna más abajo (después de la cola de guardado). */
  const autoGuardarFilaRef = useRef<(resultadoId: number) => void>(() => undefined);
  const [tallaCm, setTallaCm] = useState('');
  const [guardandoTalla, setGuardandoTalla] = useState(false);
  const [iqcPrecheck, setIqcPrecheck] = useState<IqcPrecheckResult | null>(null);
  const [sugeriendo, setSugeriendo] = useState(false);
  const [sugerenciaMeta, setSugerenciaMeta] = useState<{
    fuente: string;
    marcado: boolean;
  } | null>(null);
  const [tiposExamenMap, setTiposExamenMap] = useState<Map<number, LimsTipoExamen>>(new Map());
  const tiposHistorialKey = Array.from(new Set(resultados.map((r) => r.tipo_examen))).sort((a, b) => a - b).join(',');
  const { previosPorTipo, loading: loadingHistorial, error: errorHistorial, actualizar: actualizarHistorial } =
    useHistorialAnalitos(orden.id, tiposHistorialKey);
  const [tendencia, setTendencia] = useState<{
    tipoExamenId: number;
    tipoExamenNombre: string;
    tipoExamenCodigo?: string | null;
    valorDisplay: string;
    valorNumerico?: string | number | null;
    unidad?: string | null;
    rangoMin?: string | number | null;
    rangoMax?: string | number | null;
    fecha?: string | null;
  } | null>(null);
  /** Amarillo / aviso historial: solo tras Enter o blur (no mientras se tipea). */
  const [alertaRefUi, setAlertaRefUi] = useState<
    Record<number, { fuera: boolean; historialAviso: string | null; historialEtiqueta: string | null }>
  >({});

  const esHemograma = useMemo(
    () =>
      (orden.paneles_resumen ?? []).some((p) => p.codigo === PANEL_HEMOGRAMA) ||
      (orden.resultados ?? []).some((r) =>
        ['HGB', 'HEMATIES', 'HTO', 'PLAQ', 'RDW'].includes(
          (r.tipo_examen_codigo || '').toUpperCase()
        )
      ),
    [orden.paneles_resumen, orden.resultados]
  );

  const muestrasProcesables = useMemo(() => filterMuestrasProcesables(muestras), [muestras]);
  const gruposBase = useMemo(
    () => groupResultadosPorPanel({ ...orden, orden_grupos_informe: undefined }, resultados),
    [orden, resultados]
  );
  const [ordenGrupos, setOrdenGrupos] = useState<string[]>([]);
  const [savingOrden, setSavingOrden] = useState(false);

  useEffect(() => {
    setOrdenGrupos(resolveOrdenGrupos(gruposBase, orden.orden_grupos_informe));
  }, [orden.orden_grupos_informe, gruposBase]);

  const grupos = useMemo(
    () => applyOrdenGrupos(gruposBase, ordenGrupos),
    [gruposBase, ordenGrupos]
  );
  const analisisFingerprint = useMemo(
    () =>
      resultados
        .map((r) => `${r.id}:${r.valor_obtenido ?? ''}:${r.valor_numerico ?? ''}:${r.es_patologico}:${r.es_critico}`)
        .join('|'),
    [resultados]
  );
  const bloques = useMemo(() => agruparBloquesCarga(grupos, tiposExamenMap), [grupos, tiposExamenMap]);
  const focusOrder = useMemo(() => buildCargaFocusOrder(grupos, tiposExamenMap), [grupos, tiposExamenMap]);
  const guardarBtnRef = useRef<HTMLButtonElement>(null);
  /** Tras guardar (o Enter en Guardar), saltar a Validar si la orden queda lista. */
  const pendingFocusValidarRef = useRef(false);
  /** Evita robar el foco en cada tecla: solo al abrir/cargar la orden. */
  const initialEmptyFocusOrdenIdRef = useRef<number | null>(null);
  const [focusedSysmexKey, setFocusedSysmexKey] = useState<string | null>(null);
  const indicesManualRef = useRef<Set<number>>(new Set());
  /** Filas que el operador vació a propósito (no rellenar con Zeisler/autofill). */
  const clearedIdsRef = useRef<Set<number>>(new Set());

  const flushFocusValidar = useCallback(() => {
    if (!pendingFocusValidarRef.current) return;
    if (!mostrarValidar) return;
    if (validarDeshabilitado) {
      pendingFocusValidarRef.current = false;
      return;
    }
    if (validando || saving) return;
    pendingFocusValidarRef.current = false;
    requestAnimationFrame(() => {
      validarBtnRef?.current?.focus();
    });
  }, [mostrarValidar, validarDeshabilitado, validando, saving, validarBtnRef]);

  /** Marca foco pendiente; si el botón ya está montado y habilitado, enfoca ya. */
  const requestFocusValidar = useCallback(() => {
    pendingFocusValidarRef.current = true;
    flushFocusValidar();
  }, [flushFocusValidar]);

  useEffect(() => {
    flushFocusValidar();
  }, [flushFocusValidar, orden.estado]);

  const formulaProgress = useMemo(
    () =>
      computeFormulaProgress(
        resultados.map((r) => ({
          te: tiposExamenMap.get(r.tipo_examen),
          codigo: r.tipo_examen_codigo,
          valor_sysmex: draft[r.id]?.valor_sysmex,
        }))
      ),
    [resultados, draft, tiposExamenMap]
  );

  const focusNextField = useCallback(
    (currentKey: string) => {
      const idx = focusOrder.indexOf(currentKey);
      if (idx === -1) return;
      for (let i = idx + 1; i < focusOrder.length; i += 1) {
        if (focusCargaField(focusOrder[i])) return;
      }
      guardarBtnRef.current?.focus();
    },
    [focusOrder]
  );

  useEffect(() => {
    initialEmptyFocusOrdenIdRef.current = null;
  }, [orden.id]);

  /** Al abrir la orden: foco en el primer examen editable sin valor. */
  useEffect(() => {
    if (!permitirEdicion || !canOperate) return;
    if (initialEmptyFocusOrdenIdRef.current === orden.id) return;
    if (tiposExamenMap.size === 0 || focusOrder.length === 0) return;
    if (resultados.length > 0 && resultados.some((r) => draft[r.id] == null)) return;

    const key = resolveFirstEmptyCargaFocusKey(
      focusOrder,
      draft,
      resultados,
      tiposExamenMap
    );
    if (!key) {
      initialEmptyFocusOrdenIdRef.current = orden.id;
      return;
    }

    let cancelled = false;
    const attempt = () => {
      if (cancelled || initialEmptyFocusOrdenIdRef.current === orden.id) return;
      if (focusCargaField(key)) {
        initialEmptyFocusOrdenIdRef.current = orden.id;
      }
    };
    const raf1 = requestAnimationFrame(() => {
      attempt();
      if (initialEmptyFocusOrdenIdRef.current === orden.id) return;
      requestAnimationFrame(attempt);
    });
    return () => {
      cancelled = true;
      cancelAnimationFrame(raf1);
    };
  }, [
    orden.id,
    permitirEdicion,
    canOperate,
    focusOrder,
    draft,
    resultados,
    tiposExamenMap,
  ]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const te = await getTiposExamenMap();
        if (cancelled) return;
        setTiposExamenMap(te);
      } catch {
        if (!cancelled) {
          toast.error('No se pudo cargar el catálogo de exámenes.');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const liveIds = new Set(resultados.map((r) => r.id));
    Array.from(clearedIdsRef.current).forEach((id) => {
      if (!liveIds.has(id)) clearedIdsRef.current.delete(id);
    });
    Array.from(indicesManualRef.current).forEach((id) => {
      if (!liveIds.has(id)) indicesManualRef.current.delete(id);
    });
    setAlertaRefUi((prev) => {
      let changed = false;
      const next: typeof prev = {};
      for (const [k, v] of Object.entries(prev)) {
        const id = Number(k);
        if (liveIds.has(id)) next[id] = v;
        else changed = true;
      }
      return changed || Object.keys(next).length !== Object.keys(prev).length ? next : prev;
    });

    setDraft((prev) => {
      const next: Record<number, DraftCargaRow> = {};
      for (const r of resultados) {
        const te = tiposExamenMap.get(r.tipo_examen);
        const codigo = r.tipo_examen_codigo ?? te?.codigo;
        const muestraId = suggestMuestraIdForResultado(
          r,
          muestrasProcesables,
          tiposExamenMap,
          r.muestra_id ?? null
        );
        const unidadCatalogo =
          r.unidad?.trim() ||
          te?.unidad_default?.trim() ||
          getSysmexUnidad(codigo) ||
          '';
        const creaUDraft = draftCreatinuriaDesdeResultado(r, dilucionCreatinuria);
        const usaDraftCreaU =
          dilucionCreatinuria && esCreatininuria(codigo) && Boolean(creaUDraft.valor);
        const valorNumericoStr = usaDraftCreaU
          ? creaUDraft.valor_numerico
          : r.valor_numerico !== null && r.valor_numerico !== undefined
            ? String(r.valor_numerico)
            : '';
        const built: DraftCargaRow = {
          // Texto/símbolos (valor_obtenido) mandan; numérico solo si no hay texto.
          // CREA_U con dilución: pantalla = CM260 (clínico ÷ 20).
          valor: usaDraftCreaU ? creaUDraft.valor : valorTextoDesdeResultado(r),
          valor_sysmex: draftSysmexTicketFromResultado(r, te, codigo),
          valor_numerico: valorNumericoStr,
          unidad: unidadCatalogo,
          muestra_id: muestraId,
        };
        const prevRow = prev[r.id];
        if (prevRow) {
          // Conservar el borrador en memoria aunque esté vacío: si el operador
          // borró un valor ya informado, no restaurarlo desde el servidor al
          // refrescar catálogo/muestras (si no, "limpiar + guardar" no funciona).
          built.valor_sysmex = prevRow.valor_sysmex;
          built.valor = prevRow.valor;
          built.valor_numerico = prevRow.valor_numerico;
          if (prevRow.unidad.trim()) built.unidad = prevRow.unidad;
          if (prevRow.muestra_id != null) {
            // Re-sugerir: puede upgradear heparina legacy → SUERO canónico.
            const resolved = suggestMuestraIdForResultado(
              r,
              muestrasProcesables,
              tiposExamenMap,
              prevRow.muestra_id
            );
            if (resolved != null) built.muestra_id = resolved;
          }
          if (
            draftRowClearsServerValue(r, built, te, codigo) ||
            clearedIdsRef.current.has(r.id)
          ) {
            clearedIdsRef.current.add(r.id);
            indicesManualRef.current.add(r.id);
          }
        }
        next[r.id] = built;
        const c = (codigo || '').toUpperCase();
        if (
          (c === 'VCM' || c === 'HCM' || c === 'CHCM') &&
          draftRowHasValue(built, te, codigo) &&
          (r.valor_obtenido || r.valor_numerico != null) &&
          !clearedIdsRef.current.has(r.id)
        ) {
          // Valor ya persistido: tratar como fijado hasta que el operador edite bases.
          indicesManualRef.current.add(r.id);
        }
      }
      // CAIE persistido: solo fijar manual si no coincide con Zeisler actual.
      for (const r of resultados) {
        const te = tiposExamenMap.get(r.tipo_examen);
        const c = (r.tipo_examen_codigo || te?.codigo || '').toUpperCase();
        if (c !== 'CAIE') continue;
        if (clearedIdsRef.current.has(r.id)) {
          indicesManualRef.current.add(r.id);
          continue;
        }
        const built = next[r.id];
        if (!built || !draftRowHasValue(built, te, r.tipo_examen_codigo)) continue;
        const byCodigo = new Map<string, (typeof resultados)[number]>();
        for (const x of resultados) {
          const cx = (
            x.tipo_examen_codigo ||
            tiposExamenMap.get(x.tipo_examen)?.codigo ||
            ''
          ).toUpperCase();
          if (cx) byCodigo.set(cx, x);
        }
        const rCa = byCodigo.get('CA');
        const rProt = byCodigo.get('PROT_T');
        const caN = rCa
          ? Number(next[rCa.id]?.valor_numerico || next[rCa.id]?.valor || '')
          : NaN;
        const protN = rProt
          ? Number(next[rProt.id]?.valor_numerico || next[rProt.id]?.valor || '')
          : NaN;
        const estimado =
          Number.isFinite(caN) && Number.isFinite(protN)
            ? calcCaIonZeislerMmolL(caN, protN)
            : null;
        const actual = Number(built.valor_numerico || built.valor || '');
        if (
          estimado == null ||
          !Number.isFinite(actual) ||
          Math.round(actual * 100) !== Math.round(estimado * 100)
        ) {
          indicesManualRef.current.add(r.id);
        } else {
          indicesManualRef.current.delete(r.id);
        }
      }
      return applyAutofillVcmChcm(
        resultados,
        next,
        tiposExamenMap,
        indicesManualRef.current,
        clearedIdsRef.current,
        dilucionOpts
      );
    });
  }, [
    analisisFingerprint,
    muestrasProcesables,
    tiposExamenMap,
    resultados,
    dilucionCreatinuria,
    dilucionOpts,
  ]);

  /**
   * Cada Enter guarda en segundo plano y refresca la orden: esa respuesta puede
   * traer las observaciones de antes de escribir/sugerir la conclusión. Lo que
   * está sin guardar en pantalla manda, salvo que se abra otra orden.
   */
  useEffect(() => {
    if (observacionesOrdenIdRef.current !== orden.id) {
      observacionesOrdenIdRef.current = orden.id;
      observacionesSinGuardarRef.current = false;
    }
    if (observacionesSinGuardarRef.current) return;
    observacionesRef.current = orden.observaciones ?? '';
    setObservacionesOrden(observacionesRef.current);
    setSugerenciaMeta(null);
  }, [orden]);

  const editarObservaciones = (texto: string) => {
    // Al empezar a editar, lo que hay en pantalla es lo del servidor.
    if (!observacionesSinGuardarRef.current) observacionesBaseRef.current = observacionesRef.current;
    observacionesRef.current = texto;
    observacionesSinGuardarRef.current = true;
    setObservacionesOrden(texto);
  };

  /** Solo se da por guardado si nadie lo cambió mientras viajaba el pedido. */
  const marcarObservacionesGuardadas = (enviadas: string) => {
    if (observacionesRef.current === enviadas) observacionesSinGuardarRef.current = false;
    // Lo enviado ya es lo del servidor: la base de lo que se siga editando.
    else observacionesBaseRef.current = enviadas;
  };

  const progreso = useMemo(() => countResultadosConValor(orden), [orden]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const p = await getIqcPrecheck(orden.id);
        if (!cancelled) setIqcPrecheck(p);
      } catch {
        if (!cancelled) setIqcPrecheck(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [orden.id, orden.estado]);

  const iqcBloqueaCarga = Boolean(iqcPrecheck?.aplicable && !iqcPrecheck.ok);
  const iqcSinConfiguracion = Boolean(iqcPrecheck?.sin_configuracion);

  const editable =
    permitirEdicion &&
    canOperate &&
    ordenPuedeCargarResultados(orden.estado) &&
    resultados.length > 0;

  const tiposExamenMapRef = useRef(tiposExamenMap);
  tiposExamenMapRef.current = tiposExamenMap;
  const resultadosRef = useRef(resultados);
  resultadosRef.current = resultados;
  const dilucionOptsRef = useRef(dilucionOpts);
  dilucionOptsRef.current = dilucionOpts;
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const previosPorTipoRef = useRef(previosPorTipo);
  previosPorTipoRef.current = previosPorTipo;

  const commitEvalReferencia = useCallback((resultadoId: number) => {
    const r = resultadosRef.current.find((x) => x.id === resultadoId);
    if (!r) {
      setAlertaRefUi((prev) => {
        if (!(resultadoId in prev)) return prev;
        const next = { ...prev };
        delete next[resultadoId];
        return next;
      });
      return;
    }
    const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMapRef.current);
    const valorClinico = draftValorClinicoNumerico(
      r,
      draftRef.current,
      tiposExamenMapRef.current,
      dilucionOptsRef.current
    );
    const refs = refsEfectivasParaCarga(r, te);
    const fuera =
      valorClinico != null &&
      esFueraDeValoresReferencia(valorClinico, refs.min, refs.max) === true;
    const previos = previosPorTipoRef.current.get(r.tipo_examen) || [];
    const aviso = fuera ? evaluarAvisoHistorialCarga(valorClinico, previos) : null;
    const historialAviso = aviso?.mostrar ? aviso.mensaje : null;
    const historialEtiqueta = aviso?.mostrar ? aviso.etiqueta : null;
    setAlertaRefUi((prev) => {
      const cur = prev[resultadoId];
      if (
        cur &&
        cur.fuera === fuera &&
        cur.historialAviso === historialAviso &&
        cur.historialEtiqueta === historialEtiqueta
      ) {
        return prev;
      }
      return { ...prev, [resultadoId]: { fuera, historialAviso, historialEtiqueta } };
    });
  }, []);

  const handleEnterNextConEval = useCallback(
    (resultadoId: number, currentKey: string) => (ev: React.KeyboardEvent) => {
      if (ev.key !== 'Enter' || ev.shiftKey || ev.nativeEvent.isComposing) return;
      ev.preventDefault();
      commitEvalReferencia(resultadoId);
      focusNextField(currentKey);
      // Enter = confirmar el valor: se guarda esa fila en segundo plano.
      autoGuardarFilaRef.current(resultadoId);
    },
    [commitEvalReferencia, focusNextField]
  );

  const setRow = (id: number, patch: Partial<DraftCargaRow>) => {
    const r = resultadosRef.current.find((x) => x.id === id);
    const te = r ? tiposExamenMapRef.current.get(r.tipo_examen) : undefined;
    const codigo = (r?.tipo_examen_codigo || te?.codigo || '').toUpperCase();
    if (codigo === 'VCM' || codigo === 'HCM' || codigo === 'CHCM' || codigo === 'CAIE') {
      if (patch.valor_sysmex !== undefined || patch.valor !== undefined || patch.valor_numerico !== undefined) {
        indicesManualRef.current.add(id);
      }
    }
    setDraft((d) => {
      const merged: DraftCargaRow = {
        ...(d[id] || emptyDraft()),
        ...patch,
      };
      // Ticket vacío: limpiar también valor/numérico para no dejar basura stale.
      if (patch.valor_sysmex !== undefined && !String(patch.valor_sysmex).trim()) {
        merged.valor = '';
        merged.valor_numerico = '';
      }
      if (r && draftRowClearsServerValue(r, merged, te, codigo)) {
        clearedIdsRef.current.add(id);
        indicesManualRef.current.add(id);
      } else if (draftRowHasValue(merged, te, codigo)) {
        clearedIdsRef.current.delete(id);
      } else if (r && !resultadoTieneValorGuardado(r)) {
        clearedIdsRef.current.delete(id);
      }
      const next = { ...d, [id]: merged };
      return applyAutofillVcmChcm(
        resultadosRef.current,
        next,
        tiposExamenMapRef.current,
        indicesManualRef.current,
        clearedIdsRef.current,
        dilucionOptsRef.current
      );
    });
  };

  const moveGrupoInforme = useCallback(
    async (grupoKey: string, direction: 'up' | 'down') => {
      const next = reorderOrdenGrupos(ordenGrupos, grupoKey, direction);
      if (next === ordenGrupos) {
        return;
      }
      const prev = ordenGrupos;
      setOrdenGrupos(next);
      setSavingOrden(true);
      try {
        const updated = await patchOrdenInformeOrden(orden.id, next);
        onGuardado(updated);
      } catch {
        setOrdenGrupos(prev);
        toast.error('No se pudo guardar el orden del informe.');
      } finally {
        setSavingOrden(false);
      }
    },
    [orden.id, ordenGrupos, onGuardado]
  );

  const handleSugerirConclusion = async (): Promise<boolean> => {
    setSugeriendo(true);
    try {
      const valores_borrador = buildValoresBorradorConclusion(
        resultados,
        draft,
        tiposExamenMap,
        dilucionOpts
      );
      if (Object.keys(valores_borrador).length === 0) {
        toast.error('Ingresá al menos un valor del hemograma para sugerir la conclusión.');
        return false;
      }
      const data = await postSugerirConclusionHemograma(orden.id, { valores_borrador });
      if (!data.texto?.trim()) {
        toast.error('No se pudo generar una conclusión con los valores actuales.');
        return false;
      }
      editarObservaciones(data.texto.trim());
      setSugerenciaMeta({
        fuente: data.fuente || 'reglas',
        marcado: Boolean(data.marcado_sugerencia),
      });
      toast.success(
        data.fuente === 'medgemma'
          ? 'Sugerencia MedGemma lista — revisá y guardá.'
          : 'Sugerencia por reglas lista — revisá y guardá.'
      );
      return true;
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, 'No se pudo sugerir la conclusión.'));
      return false;
    } finally {
      setSugeriendo(false);
    }
  };

  const resultadosYaCompletos =
    orden.estado === 'LISTO_PARA_VALIDAR' ||
    (progreso.total > 0 && progreso.conValor >= progreso.total);

  const filaTieneValorEnPantalla = useCallback(
    (r: (typeof resultados)[number]) => {
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      const row = draft[r.id] || emptyDraft();
      if (clearedIdsRef.current.has(r.id) && !draftRowHasValue(row, te, r.tipo_examen_codigo)) {
        return false;
      }
      return (
        draftRowHasValue(row, te, r.tipo_examen_codigo) || resultadoTieneValorGuardado(r)
      );
    },
    [draft, tiposExamenMap, resultados]
  );

  /** Progreso en pantalla (draft + guardado): habilita informar parcial sin exigir otro click. */
  const progresoPantalla = useMemo(() => {
    const total = resultados.length;
    const conValor = resultados.filter(filaTieneValorEnPantalla).length;
    return { conValor, total };
  }, [resultados, filaTieneValorEnPantalla]);

  const puedeInformarParcial =
    progresoPantalla.conValor > 0 &&
    progresoPantalla.conValor < progresoPantalla.total &&
    orden.estado !== 'LISTO_PARA_VALIDAR' &&
    orden.estado !== 'FINALIZADO';

  const toastSinFilasAGuardar = () => {
    const completosEnPantalla =
      resultadosYaCompletos ||
      (resultados.length > 0 && resultados.every(filaTieneValorEnPantalla));
    if (completosEnPantalla) {
      const tubosPend = orden.tubos_pendientes_recepcion || [];
      if (orden.estado === 'LISTO_PARA_VALIDAR') {
        toast.success(
          'Los resultados de la orden ya están completos, ya se pueden validar.'
        );
        requestFocusValidar();
        return;
      }
      if (tubosPend.length > 0) {
        const labels = tubosPend
          .map((t) => t.codigo_barra || t.tipo_contenedor_codigo || `tubo #${t.id}`)
          .join(', ');
        toast.error(
          `Resultados completos, pero falta recepcionar ${tubosPend.length === 1 ? 'el tubo' : 'los tubos'}: ${labels}. Sin eso no aparece Validar.`
        );
        return;
      }
      toast.success(
        'Los resultados están cargados. Si no ves Validar, recepcioná los tubos pendientes o volvé a abrir la orden.'
      );
      return;
    }
    // Ya hay valores pero nada dirty: no mostrar error engañoso de “ingresá un valor”.
    if (resultados.some(filaTieneValorEnPantalla)) {
      toast.success(
        'No hay cambios nuevos para guardar. Completá el resto de ensayos o informá parcialmente.'
      );
      return;
    }
    toast.error(
      'Ingresá al menos un valor para guardar, o borrá un valor ya cargado para marcarlo como no informado.'
    );
  };

  /**
   * Valores que la pantalla recalcula sola (CALCULADO: LDL, etc.; VCM/HCM/CHCM
   * autocompletados). Al guardar una fila con Enter se envían junto con ella si
   * cambiaron, para que el derivado no quede viejo en la base.
   */
  const esValorDerivadoAuto = (
    r: (typeof resultados)[number],
    te: LimsTipoExamen | undefined
  ): boolean => {
    if (isCalculadoEntrada(te, r.tipo_examen_codigo)) return true;
    const codigo = (r.tipo_examen_codigo || te?.codigo || '').trim().toUpperCase();
    return INDICES_AUTOFILL.has(codigo) && !indicesManualRef.current.has(r.id);
  };

  /**
   * Calculados cuyo valor en pantalla sale de filas que no se van a guardar:
   * se recalculan sin ellas y, si el resultado cambia, tampoco se envían.
   */
  const calculadosQueDependenDe = (
    ids: Set<number>,
    filas: Record<number, DraftCargaRow>
  ): Set<number> => {
    const sinEllas = { ...filas };
    const autos = resultados.filter(
      (r) =>
        !ids.has(r.id) &&
        !indicesManualRef.current.has(r.id) &&
        esValorDerivadoAuto(r, getTipoExamenCatalog(r.tipo_examen, tiposExamenMap))
    );
    const vaciar = (id: number) => {
      sinEllas[id] = {
        ...normalizeDraftRow(filas[id]),
        valor: '',
        valor_sysmex: '',
        valor_numerico: '',
      };
    };
    ids.forEach(vaciar);
    autos.forEach((r) => vaciar(r.id));
    const recalculado = applyAutofillVcmChcm(
      resultados,
      sinEllas,
      tiposExamenMap,
      indicesManualRef.current,
      new Set([...Array.from(clearedIdsRef.current), ...Array.from(ids)]),
      dilucionOpts
    );
    const valorDe = (row?: DraftCargaRow) => {
      const n = normalizeDraftRow(row);
      return `${n.valor}|${n.valor_sysmex}|${n.valor_numerico}`;
    };
    return new Set(
      autos.filter((r) => valorDe(recalculado[r.id]) !== valorDe(filas[r.id])).map((r) => r.id)
    );
  };

  /** Lo tipeado que el servidor no tiene (los calculados se rehacen solos). */
  const armarBorrador = (): BorradorCarga => {
    const filas: BorradorCarga['filas'] = {};
    for (const r of resultados) {
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      const row = draft[r.id];
      if (!row) continue;
      const borrada = clearedIdsRef.current.has(r.id) && resultadoTieneValorGuardado(r);
      const manual = indicesManualRef.current.has(r.id);
      if (!borrada && !manual && esValorDerivadoAuto(r, te)) continue;
      if (!borrada && !resultadoDebeGuardarse(r, row, te, dilucionOpts)) continue;
      filas[r.id] = { row, base: baseResultado(r), borrada, manual };
    }
    return {
      filas,
      observaciones: observacionesSinGuardarRef.current ? observacionesRef.current : null,
      observacionesBase: observacionesBaseRef.current,
    };
  };

  const cargaHabilitada = permitirEdicion && canOperate;
  const borradorListoRef = useRef(false);
  const [recuperados, setRecuperados] = useState<{
    filas: number;
    pisados: number;
    observacionesPisadas?: boolean;
  } | null>(null);

  // Al volver a la pantalla, reponer lo que había quedado sin guardar.
  useEffect(() => {
    if (!cargaHabilitada || borradorListoRef.current || tiposExamenMap.size === 0) return;
    borradorListoRef.current = true;
    const guardado = usuarioId == null ? null : tomarBorradorCarga(usuarioId, orden.id);
    if (!guardado) return;
    const reponer: Record<number, DraftCargaRow> = {};
    let pisados = 0;
    for (const r of resultados) {
      const fila = guardado.filas[r.id];
      if (!fila) continue;
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      // Ya se guardó (p. ej. el pedido terminó después de salir).
      if (!resultadoDebeGuardarse(r, fila.row, te, dilucionOpts)) continue;
      // Alguien guardó otro valor mientras tanto: manda el del servidor.
      if (fila.base !== baseResultado(r)) {
        pisados += 1;
        continue;
      }
      reponer[r.id] = fila.row;
      if (fila.borrada) clearedIdsRef.current.add(r.id);
      if (fila.manual) indicesManualRef.current.add(r.id);
    }
    const filas = Object.keys(reponer).length;
    if (filas) {
      setDraft((prev) =>
        applyAutofillVcmChcm(
          resultados,
          { ...prev, ...reponer },
          tiposExamenMap,
          indicesManualRef.current,
          clearedIdsRef.current,
          dilucionOpts
        )
      );
    }
    // Conclusión/observaciones: si otro las guardó mientras tanto, manda el servidor
    // (y queda sin marcar como pendiente, así un Enter tampoco las pisa).
    let observacionesPisadas = false;
    if (guardado.observaciones != null) {
      if (guardado.observacionesBase === (orden.observaciones ?? '')) {
        editarObservaciones(guardado.observaciones);
      } else {
        observacionesPisadas = true;
      }
    }
    if (filas || pisados || observacionesPisadas) {
      setRecuperados({ filas, pisados, observacionesPisadas });
    }
  }, [
    cargaHabilitada,
    tiposExamenMap,
    usuarioId,
    orden.id,
    orden.observaciones,
    resultados,
    dilucionOpts,
  ]);

  const borradorActual = armarBorrador();
  const pendientesSinGuardar = Object.keys(borradorActual.filas).length;
  const haySinGuardar =
    cargaHabilitada && (pendientesSinGuardar > 0 || borradorActual.observaciones != null);

  const salidaRef = useRef({ borrador: borradorActual, guardando: false, habilitada: false });
  useEffect(() => {
    salidaRef.current = {
      borrador: borradorActual,
      guardando: saving || autoGuardando,
      habilitada: cargaHabilitada,
    };
  });

  // Al salir (otra pestaña, Recepción, otra orden): conservar y avisar.
  useEffect(
    () => () => {
      const { borrador, guardando, habilitada } = salidaRef.current;
      // Sin haber repuesto todavía, no pisar lo que ya estaba en memoria.
      if (!borradorListoRef.current || !habilitada) return;
      borradorListoRef.current = false;
      if (usuarioId == null) return;
      guardarBorradorCarga(usuarioId, orden.id, borrador);
      const n = Object.keys(borrador.filas).length;
      if (n > 0 && !guardando) {
        toast(
          `${n === 1 ? 'Quedó 1 resultado' : `Quedaron ${n} resultados`} sin guardar. ` +
            `Al volver a Resultados de esta orden ${n === 1 ? 'lo' : 'los'} vas a encontrar.`,
          { id: 'carga-pendiente', duration: 8000 }
        );
      }
    },
    [orden.id, usuarioId]
  );

  // Recargar o cerrar el navegador sí descarta lo tipeado.
  useEffect(() => {
    if (!haySinGuardar) return undefined;
    const avisar = (ev: BeforeUnloadEvent) => {
      ev.preventDefault();
      ev.returnValue = '';
    };
    window.addEventListener('beforeunload', avisar);
    return () => window.removeEventListener('beforeunload', avisar);
  }, [haySinGuardar]);

  /** Guardar sin valores nuevos: `cargar-resultados` exige filas, va por la cabecera. */
  const guardarSoloObservaciones = async () => {
    setSaving(true);
    try {
      const updated = await patchSolicitudExamenLims(orden.id, {
        observaciones: observacionesOrden,
      });
      marcarObservacionesGuardadas(observacionesOrden);
      toast.success(esHemograma ? 'Conclusión guardada' : 'Observaciones guardadas');
      if (updated.estado === 'LISTO_PARA_VALIDAR') requestFocusValidar();
      onGuardado(updated);
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsActualizarOrden));
    } finally {
      setSaving(false);
    }
  };

  const handleGuardar = async (
    informarParcial = false,
    opts: { silencioso?: boolean; soloIds?: number[] } = {}
  ) => {
    const silencioso = Boolean(opts.silencioso);
    const soloIds = opts.soloIds ? new Set(opts.soloIds) : null;
    // Todo lo que el servidor no tiene, se vaya a enviar o no.
    const filasPendientes = resultados.filter((r) => {
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      const row = draft[r.id] || emptyDraft();
      if (clearedIdsRef.current.has(r.id) && resultadoTieneValorGuardado(r)) {
        return true;
      }
      return resultadoDebeGuardarse(r, row, te, dilucionOpts);
    });
    // Enter: solo la fila pulsada y sus calculados automáticos.
    const filasAGuardar = filasPendientes.filter(
      (r) =>
        !soloIds ||
        soloIds.has(r.id) ||
        esValorDerivadoAuto(r, getTipoExamenCatalog(r.tipo_examen, tiposExamenMap))
    );

    // Valores ya guardados, nada dirty: marcar INFORMADO_PARCIAL sin reenviar filas.
    // No exige IQC (no muta resultados; mismo criterio que móvil / BE).
    if (!filasAGuardar.length && informarParcial) {
      if (orden.estado === 'INFORMADO_PARCIAL') {
        toast.success('La orden ya está en Informe parcial.');
        return;
      }
      if (progreso.conValor === 0) {
        toast.error('Guardá al menos un valor antes de informar parcialmente.');
        return;
      }
      if (progreso.conValor >= progreso.total || resultadosYaCompletos) {
        toastSinFilasAGuardar();
        return;
      }
      setSaving(true);
      try {
        const updated = await postCargarResultados(orden.id, [], {
          observaciones: observacionesOrden,
          informar_parcial: true,
          orden_grupos_informe: ordenGrupos,
        });
        marcarObservacionesGuardadas(observacionesOrden);
        if (updated.estado === 'INFORMADO_PARCIAL') {
          toast.success('Resultados guardados — Informe parcial');
        } else if (updated.estado === 'LISTO_PARA_VALIDAR') {
          toast.success(
            'Los resultados de la orden ya están completos, ya se pueden validar.'
          );
        } else {
          toast.success('Avance guardado');
        }
        onGuardado(updated, { informarParcial: true });
      } catch (e) {
        toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarResultado));
      } finally {
        setSaving(false);
      }
      return;
    }

    // Enter sin cambios en la fila confirmada: no guardar (ni sus derivados).
    if (silencioso && !filasAGuardar.some((r) => !soloIds || soloIds.has(r.id))) return;

    if (!filasAGuardar.length && observacionesSinGuardarRef.current) {
      await guardarSoloObservaciones();
      return;
    }

    if (iqcBloqueaCarga) {
      toast.error(
        iqcPrecheck?.problemas?.length
          ? `IQC no vigente: ${iqcPrecheck.problemas.join('; ')}`
          : 'IQC no vigente. Ejecutá control de calidad antes de cargar resultados.',
        { id: 'carga-iqc' }
      );
      return;
    }

    if (!filasAGuardar.length) {
      toastSinFilasAGuardar();
      return;
    }

    // Re-asociar tubo al guardar: catálogo tardío, varios tubos, o vínculos legacy
    // (p. ej. química en heparina cuando el catálogo ya exige suero).
    const draftSave: Record<number, DraftCargaRow> = { ...draft };
    for (const r of filasAGuardar) {
      let prev = normalizeDraftRow(draftSave[r.id] || emptyDraft());
      // Borrado explícito: forzar vacío aunque el autofill haya dejado basura.
      if (clearedIdsRef.current.has(r.id) && resultadoTieneValorGuardado(r)) {
        prev = {
          ...prev,
          valor: '',
          valor_sysmex: '',
          valor_numerico: '',
        };
        draftSave[r.id] = prev;
      }
      const resolved = suggestMuestraIdForResultado(
        r,
        muestrasProcesables,
        tiposExamenMap,
        prev.muestra_id ?? r.muestra_id ?? null
      );
      if (resolved !== prev.muestra_id) {
        draftSave[r.id] = { ...prev, muestra_id: resolved };
      }
    }
    setDraft(draftSave);

    // Una fila sin tubo recibido no frena al resto: se guarda lo demás y ella
    // queda en pantalla, con aviso.
    // Las pendientes que Enter no envía se miran igual (con su tubo resuelto, sin
    // tocar el borrador): un calculado no puede salir con un valor suyo sin tubo.
    const draftChequeo: Record<number, DraftCargaRow> = { ...draftSave };
    for (const r of filasPendientes) {
      if (filasAGuardar.includes(r)) continue;
      const prev = normalizeDraftRow(draftChequeo[r.id] || emptyDraft());
      draftChequeo[r.id] = {
        ...prev,
        muestra_id: suggestMuestraIdForResultado(
          r,
          muestrasProcesables,
          tiposExamenMap,
          prev.muestra_id ?? r.muestra_id ?? null
        ),
      };
    }
    const sinTubo = (r: (typeof resultados)[number]) => {
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      const row = normalizeDraftRow(draftChequeo[r.id] || emptyDraft());
      return (
        resultadoPuedeOmitirseSinMuestra(r, row, te) ||
        validateCargaResultadosMuestra(resultados, draftChequeo, tiposExamenMap, muestras, [
          r.id,
        ]) != null
      );
    };
    const filasSinTubo = filasAGuardar.filter(sinTubo);
    const idsSinTubo = new Set(filasSinTubo.map((r) => r.id));
    const idsPendientesSinTubo = new Set(filasPendientes.filter(sinTubo).map((r) => r.id));
    const dependeDeSinTubo = idsPendientesSinTubo.size
      ? calculadosQueDependenDe(idsPendientesSinTubo, draftSave)
      : new Set<number>();
    const filasPayload = filasAGuardar.filter(
      (r) => !idsSinTubo.has(r.id) && !dependeDeSinTubo.has(r.id)
    );
    const avisoSinTubo = filasSinTubo.length
      ? `Falta recibir el tubo de: ${filasSinTubo
          .map((r) => r.tipo_examen_nombre || r.tipo_examen_codigo || `#${r.tipo_examen}`)
          .join(', ')}. ${
          filasSinTubo.length === 1 ? 'Ese valor sigue' : 'Esos valores siguen'
        } en pantalla sin guardar.`
      : '';
    const avisarSinTubo = (guardados: number) => {
      const previo =
        guardados === 0
          ? 'No se guardó ningún resultado. '
          : `Se ${guardados === 1 ? 'guardó 1 resultado' : `guardaron ${guardados} resultados`}. `;
      toast.error(`${previo}${avisoSinTubo}`, { id: 'carga-sin-tubo', duration: 10000 });
    };

    // Enter sobre una fila sin tubo: avisar y no enviar nada más.
    if (silencioso && filasSinTubo.some((r) => !soloIds || soloIds.has(r.id))) {
      avisarSinTubo(0);
      return;
    }

    if (!filasPayload.length) {
      if (observacionesSinGuardarRef.current) await guardarSoloObservaciones();
      avisarSinTubo(0);
      return;
    }

    const payload = filasPayload.map((r) => {
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      return buildCargarResultadoPayload(
        r.id,
        draftSave[r.id] || emptyDraft(),
        te,
        r.tipo_examen_codigo
      );
    });

    const errValores = validateCargaResultadosValores(
      resultados,
      draftSave,
      tiposExamenMap,
      filasPayload.map((r) => r.id)
    );
    if (errValores) {
      toast.error(errValores, silencioso ? { id: 'carga-auto-error' } : undefined);
      return;
    }

    if (silencioso) setAutoGuardando(true);
    else setSaving(true);
    try {
      const updated = await postCargarResultados(orden.id, payload, {
        observaciones: observacionesOrden,
        informar_parcial: informarParcial,
        orden_grupos_informe: ordenGrupos,
      });
      marcarObservacionesGuardadas(observacionesOrden);
      if (informarParcial && updated.estado === 'INFORMADO_PARCIAL') {
        toast.success('Resultados guardados — Informe parcial');
      } else if (updated.estado === 'LISTO_PARA_VALIDAR') {
        toast.success(
          'Los resultados de la orden ya están completos, ya se pueden validar.'
        );
      } else if (!silencioso && !filasSinTubo.length) {
        toast.success('Avance guardado');
      }
      if (filasSinTubo.length) avisarSinTubo(filasPayload.length);
      if (!informarParcial && updated.estado === 'LISTO_PARA_VALIDAR') {
        requestFocusValidar();
      }
      for (const r of filasPayload) {
        clearedIdsRef.current.delete(r.id);
      }
      onGuardado(
        updated,
        informarParcial ? { informarParcial: true } : undefined
      );
    } catch (e) {
      toast.error(
        getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarResultado),
        silencioso ? { id: 'carga-auto-error' } : undefined
      );
    } finally {
      if (silencioso) setAutoGuardando(false);
      else setSaving(false);
    }
  };

  // Todos los guardados (Enter por fila y botones) van en fila: uno a la vez y
  // con el borrador más reciente, para no pisar ni duplicar envíos.
  const handleGuardarRef = useRef(handleGuardar);
  handleGuardarRef.current = handleGuardar;
  const colaGuardadoRef = useRef<Promise<void>>(Promise.resolve());
  const encolarGuardado = useCallback(
    (informarParcial = false, opts: { silencioso?: boolean; soloIds?: number[] } = {}) => {
      const next = colaGuardadoRef.current
        .then(() => handleGuardarRef.current(informarParcial, opts))
        .catch(() => undefined);
      colaGuardadoRef.current = next;
      return next;
    },
    []
  );
  autoGuardarFilaRef.current = (resultadoId: number) => {
    if (!permitirEdicion || !canOperate) return;
    void encolarGuardado(false, { silencioso: true, soloIds: [resultadoId] });
  };

  const resolveUnidad = useCallback(
    (r: (typeof resultados)[number], te?: LimsTipoExamen) => {
      const row = draft[r.id];
      const codigo = r.tipo_examen_codigo ?? te?.codigo;
      return (
        row?.unidad?.trim() ||
        r.unidad?.trim() ||
        te?.unidad_default?.trim() ||
        getSysmexUnidad(codigo) ||
        '—'
      );
    },
    [draft]
  );

  const fechaExtraccionPorResultado = useMemo(() => {
    const map = new Map<number, string>();
    for (const r of resultados) {
      let iso: string | null | undefined = r.muestra_fecha_toma;
      if (!iso && r.muestra_id != null) {
        iso = muestras.find((m) => m.id === r.muestra_id)?.fecha_toma;
      }
      if (!iso && r.tipo_examen_muestra_codigo) {
        const code = r.tipo_examen_muestra_codigo.toUpperCase();
        const match = muestras
          .filter(
            (m) =>
              (m.tipo_muestra_codigo || '').toUpperCase() === code && Boolean(m.fecha_toma)
          )
          .sort((a, b) => String(a.fecha_toma).localeCompare(String(b.fecha_toma)))
          .at(-1);
        iso = match?.fecha_toma;
      }
      if (iso) {
        map.set(r.id, iso);
      }
    }
    return map;
  }, [resultados, muestras]);

  const renderEditRow = useCallback(
    (
      r: (typeof resultados)[number],
      ordenOpts?: {
        ordenRowSpan?: number;
        grupoKey?: string;
        grupoIndex?: number;
        /** Panel de un solo examen dentro de la tabla unida: conserva su nombre a la vista. */
        panelLabel?: string;
      }
    ) => {
      const row = draft[r.id] || emptyDraft();
      const te = getTipoExamenCatalog(r.tipo_examen, tiposExamenMap);
      const ticketEntry = usesTicketEntry(te, r.tipo_examen_codigo);
      const informePreview = ticketEntry
        ? previewTicketInforme(te, row.valor_sysmex, r.tipo_examen_codigo)
        : null;
      const unidadLabel = resolveUnidad(r, te);
      const sysmexFocusKey = `sysmex-${r.id}`;
      const valorFocusKey = `valor-${r.id}`;
      const esFormula = isFormulaPercent(te, r.tipo_examen_codigo);
      const esCalculado = isCalculadoEntrada(te, r.tipo_examen_codigo);
      const mostrarIndicadorFormula = esFormula && focusedSysmexKey === sysmexFocusKey;
      const showOrden = ordenOpts?.ordenRowSpan !== undefined;
      const previos = previosPorTipo.get(r.tipo_examen) || [];
      const codigoUpper = (r.tipo_examen_codigo || te?.codigo || '').toUpperCase();
      const valorAnterior = (
        <ValorAnteriorCarga
          previo={previos[0]}
          unidadFila={unidadLabel}
          mostrarUnidad={esFormula || (dilucionCreatinuria && esCreatininuria(codigoUpper))}
        />
      );
      let valorDisplayExtra = '';
      if (FORMULA_LEUCO_CODIGOS.has(codigoUpper)) {
        const leucoRow = resultados.find((x) => {
          const c = (x.tipo_examen_codigo || tiposExamenMap.get(x.tipo_examen)?.codigo || '').toUpperCase();
          return c === 'LEUCO';
        });
        if (leucoRow) {
          const pct = Number(row.valor_numerico || row.valor || informePreview || '');
          const leucoDraft = draft[leucoRow.id];
          const leucoN = Number(
            leucoDraft?.valor_numerico || leucoDraft?.valor || leucoRow.valor_numerico || ''
          );
          if (Number.isFinite(pct) && Number.isFinite(leucoN)) {
            const abs = calcAbsolutoFormula(pct, leucoN);
            if (abs != null) valorDisplayExtra = ` · ${formatAbsolutoMm3(abs)}`;
          }
        }
      } else if (esCodigoElpFraccion(codigoUpper)) {
        const protRow = resultados.find((x) => {
          const c = (x.tipo_examen_codigo || tiposExamenMap.get(x.tipo_examen)?.codigo || '').toUpperCase();
          return c === CODIGO_PROT_T;
        });
        if (protRow) {
          const fracN = draftValorClinicoNumerico(r, draft, tiposExamenMap, dilucionOpts);
          const protN = draftValorClinicoNumerico(protRow, draft, tiposExamenMap, dilucionOpts);
          const pct = porcentajeFraccionElp(fracN, protN);
          const label = formatPctElp(pct);
          if (label) valorDisplayExtra = ` · ${label}`;
        }
      } else if (dilucionCreatinuria && esCreatininuria(codigoUpper)) {
        const equipo = parseNumeroCarga(row.valor || row.valor_numerico);
        if (equipo != null) {
          valorDisplayExtra = ` · ×20 → ${formatCreatinuriaNumero(clinicoDesdeEquipoCreatinuria(equipo))} mg/dL`;
        }
      }

      const alertaRef = alertaRefUi[r.id];
      const fueraDeValoresReferencia = Boolean(alertaRef?.fuera);
      const avisoHistorialMensaje = alertaRef?.historialAviso || null;
      const avisoHistorialEtiqueta = alertaRef?.historialEtiqueta || null;
      const campoFueraRefSx = fueraDeValoresReferencia
        ? {
            '& .MuiOutlinedInput-root': { bgcolor: 'warning.light' },
          }
        : undefined;

      let chipCaIonEstimado = false;
      if (codigoUpper === 'CAIE' && !indicesManualRef.current.has(r.id) && row.valor) {
        const rCa = resultados.find((x) => {
          const c = (x.tipo_examen_codigo || tiposExamenMap.get(x.tipo_examen)?.codigo || '').toUpperCase();
          return c === 'CA';
        });
        const rProt = resultados.find((x) => {
          const c = (x.tipo_examen_codigo || tiposExamenMap.get(x.tipo_examen)?.codigo || '').toUpperCase();
          return c === 'PROT_T';
        });
        if (rCa && rProt) {
          const caN = draftValorClinicoNumerico(rCa, draft, tiposExamenMap, dilucionOpts);
          const protN = draftValorClinicoNumerico(rProt, draft, tiposExamenMap, dilucionOpts);
          const est =
            caN != null && protN != null ? calcCaIonZeislerMmolL(caN, protN) : null;
          const actual = Number(row.valor_numerico || row.valor || '');
          chipCaIonEstimado =
            est != null &&
            Number.isFinite(actual) &&
            Math.round(actual * 100) === Math.round(est * 100);
        }
      }

      return (
        <TableRow key={r.id}>
          <TableCell>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', columnGap: 0.5 }}>
              <Box sx={{ flex: '1 1 80px', minWidth: 0 }}>
                <Typography variant="body2" fontWeight={600}>
                  {r.tipo_examen_nombre || r.tipo_examen}
                </Typography>
                <Typography variant="caption" color="text.secondary" display="block">
                  {r.tipo_examen_codigo}
                  {fechaExtraccionPorResultado.get(r.id)
                    ? ` · Extracción: ${formatFechaHoraDisplay(fechaExtraccionPorResultado.get(r.id))}`
                    : ''}
                  {ordenOpts?.panelLabel ? ` · ${ordenOpts.panelLabel}` : ''}
                </Typography>
              </Box>
              {previos.length > 0 && (
                <Tooltip title="Ver historial y tendencia">
                  <IconButton
                    size="small"
                    color="primary"
                    aria-label={`Ver historial de ${r.tipo_examen_nombre || r.tipo_examen}`}
                    onClick={() => {
                  const valorActual =
                    (informePreview && String(informePreview).trim()) ||
                    (row.valor || '').trim() ||
                    (r.valor_obtenido || '').trim() ||
                    '';
                  setTendencia({
                    tipoExamenId: r.tipo_examen,
                    tipoExamenNombre: String(
                      r.tipo_examen_nombre || r.tipo_examen || 'Analito'
                    ),
                    tipoExamenCodigo: r.tipo_examen_codigo,
                    valorDisplay: valorActual,
                    valorNumerico: row.valor_numerico || r.valor_numerico,
                    unidad: unidadLabel || r.unidad || null,
                    rangoMin: r.rango_min_snapshot,
                    rangoMax: r.rango_max_snapshot,
                    fecha: fechaExtraccionPorResultado.get(r.id) || null,
                  });
                }}
                  >
                    <ShowChartIcon fontSize="small" />
                  </IconButton>
                </Tooltip>
              )}
            </Box>
            {typeof r.calculo_meta?.ecuacion === 'string' && r.calculo_meta.ecuacion && (
              <Chip
                size="small"
                variant="outlined"
                label={String(r.calculo_meta.ecuacion)}
                sx={{ mt: 0.5, height: 22 }}
              />
            )}
            {chipCaIonEstimado && (
              <Chip
                size="small"
                variant="outlined"
                label="Estimado (Zeisler)"
                sx={{ mt: 0.5, height: 22 }}
              />
            )}
            {r.estado_derivacion && r.estado_derivacion !== 'LOCAL' && (
              <Box sx={{ mt: 0.5, display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                <Chip
                  size="small"
                  color="info"
                  variant="outlined"
                  label={`Derivado ${r.laboratorio_derivacion_codigo || ''}: ${r.estado_derivacion}${
                    r.estado_derivacion === 'PENDIENTE_ENVIO' || r.estado_derivacion === 'ENVIADO'
                      ? ' · cargar al llegar por correo'
                      : ''
                  }`}
                />
              </Box>
            )}
          </TableCell>
          {esCalculado ? (
            <TableCell>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="body2" fontWeight={row.valor ? 600 : 400}>
                  {row.valor || '—'}
                </Typography>
                <Chip size="small" variant="outlined" label={esResultadoNoCalculable(row.valor) ? 'No calculable' : 'Calculado'} sx={{ height: 22 }} />
                {valorAnterior}
              </Box>
            </TableCell>
          ) : ticketEntry ? (
            <>
              <TableCell>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, flexWrap: 'wrap' }}>
                  <Box sx={{ flex: '1 1 88px', minWidth: 88 }}>
                    <TextField
                      size="small"
                      value={row.valor_sysmex}
                      onChange={(ev) => {
                        const v = ev.target.value.replace(/\D/g, '');
                        setRow(r.id, { valor_sysmex: v });
                      }}
                      onFocus={() => setFocusedSysmexKey(sysmexFocusKey)}
                      onBlur={() => commitEvalReferencia(r.id)}
                      onKeyDown={handleEnterNextConEval(r.id, sysmexFocusKey)}
                      placeholder={esFormula ? 'Ej. 70' : 'Ej. 93'}
                      inputMode="numeric"
                      inputProps={{ 'data-carga-focus': sysmexFocusKey }}
                      fullWidth
                      sx={campoFueraRefSx}
                    />
                    {avisoHistorialEtiqueta ? (
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        noWrap
                        title={avisoHistorialMensaje || avisoHistorialEtiqueta}
                        sx={{ display: 'block', mt: 0.15, fontSize: '0.68rem', lineHeight: 1.1 }}
                      >
                        {avisoHistorialEtiqueta}
                      </Typography>
                    ) : null}
                  </Box>
                  {valorAnterior}
                  {mostrarIndicadorFormula && (
                    <Chip
                      size="small"
                      variant="outlined"
                      color={
                        formulaProgress.isComplete
                          ? 'success'
                          : formulaProgress.isOver
                            ? 'warning'
                            : 'primary'
                      }
                      label={formatFormulaProgressLabel(formulaProgress)}
                      sx={{ mt: 0.75, flexShrink: 0, fontWeight: 600 }}
                    />
                  )}
                </Box>
              </TableCell>
              <TableCell>
                <Typography variant="body2" fontWeight={informePreview ? 600 : 400} color={informePreview ? 'text.primary' : 'text.secondary'}>
                  {informePreview
                    ? `${informePreview}${esFormula && valorDisplayExtra ? '%' : ''}${valorDisplayExtra}`
                    : '—'}
                </Typography>
              </TableCell>
            </>
          ) : (
            <TableCell>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                <Box sx={{ flex: '1 1 120px', minWidth: 100 }}>
                  <TextField
                    size="small"
                    fullWidth
                    value={row.valor}
                    onChange={(ev) => setRow(r.id, { valor: ev.target.value, valor_numerico: '' })}
                    onBlur={() => commitEvalReferencia(r.id)}
                    onKeyDown={handleEnterNextConEval(r.id, valorFocusKey)}
                    placeholder={
                      dilucionCreatinuria && esCreatininuria(codigoUpper)
                        ? 'Valor CM260'
                        : esFormula
                          ? 'Ej. 70'
                          : 'Ej. 120 o Positivo'
                    }
                    inputProps={{ 'data-carga-focus': valorFocusKey }}
                    InputProps={
                      esFormula
                        ? {
                            endAdornment: (
                              <InputAdornment position="end">%</InputAdornment>
                            ),
                          }
                        : undefined
                    }
                    sx={campoFueraRefSx}
                  />
                  {avisoHistorialEtiqueta ? (
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      noWrap
                      title={avisoHistorialMensaje || avisoHistorialEtiqueta}
                      sx={{ display: 'block', mt: 0.15, fontSize: '0.68rem', lineHeight: 1.1 }}
                    >
                      {avisoHistorialEtiqueta}
                    </Typography>
                  ) : null}
                </Box>
                {valorAnterior}
                {valorDisplayExtra ? (
                  <Typography variant="caption" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>
                    {valorDisplayExtra.replace(/^ · /, '')}
                  </Typography>
                ) : null}
              </Box>
            </TableCell>
          )}
          <TableCell>
            <Typography variant="body2">
              {esFormula && FORMULA_LEUCO_CODIGOS.has(codigoUpper) && valorDisplayExtra
                ? '—'
                : unidadLabel}
            </Typography>
          </TableCell>
          <TableCell>
            <ResultadoRangoInfo resultado={r} />
          </TableCell>
          {showOrden && (
            <TableCell
              rowSpan={ordenOpts.ordenRowSpan}
              align="left"
              sx={{ verticalAlign: 'middle', width: 52, px: 0.5 }}
            >
              {/* Fila única: flechas a la par para no agrandar el renglón. */}
              <Box
                sx={{
                  display: 'flex',
                  flexDirection: (ordenOpts.ordenRowSpan ?? 1) > 1 ? 'column' : 'row',
                  alignItems: 'flex-start',
                  '& .MuiIconButton-root': { p: 0.5 },
                }}
              >
                <IconButton
                  size="small"
                  aria-label="Subir en informe"
                  disabled={savingOrden || (ordenOpts.grupoIndex ?? 0) <= 0}
                  onClick={() => void moveGrupoInforme(ordenOpts.grupoKey!, 'up')}
                >
                  <KeyboardArrowUpIcon fontSize="small" />
                </IconButton>
                <IconButton
                  size="small"
                  aria-label="Bajar en informe"
                  disabled={
                    savingOrden || (ordenOpts.grupoIndex ?? 0) >= ordenGrupos.length - 1
                  }
                  onClick={() => void moveGrupoInforme(ordenOpts.grupoKey!, 'down')}
                >
                  <KeyboardArrowDownIcon fontSize="small" />
                </IconButton>
              </Box>
            </TableCell>
          )}
        </TableRow>
      );
    },
    [
      draft,
      tiposExamenMap,
      resolveUnidad,
      handleEnterNextConEval,
      commitEvalReferencia,
      formulaProgress,
      focusedSysmexKey,
      moveGrupoInforme,
      ordenGrupos.length,
      savingOrden,
      previosPorTipo,
      fechaExtraccionPorResultado,
      dilucionOpts,
      alertaRefUi,
    ]
  );

  if (resultados.length === 0) {
    return (
      <Typography color="text.secondary" sx={{ py: 2 }}>
        Esta orden no tiene resultados generados (tipos/paneles vacíos al crear).
      </Typography>
    );
  }

  // En pantallas chicas la franja es un renglón deslizable: guardar va primero.
  const ordenBotonSx = { order: { xs: -1, md: 0 } };
  const botonesGuardar = (
    <>
      <Button
        ref={guardarBtnRef}
        size="small"
        variant="contained"
        disableElevation
        sx={{ ...limsActionBtnSx, ...ordenBotonSx } as SxProps<Theme>}
        onClick={() => void encolarGuardado(false)}
        disabled={saving || iqcBloqueaCarga}
        onKeyDown={(ev) => {
          if (ev.key === 'Enter' && !saving && !iqcBloqueaCarga) {
            ev.preventDefault();
            void encolarGuardado(false);
          }
        }}
      >
        Guardar avance
      </Button>
      <Button
        size="small"
        variant="outlined"
        color="info"
        sx={{ ...limsActionBtnSx, ...ordenBotonSx } as SxProps<Theme>}
        onClick={() => void encolarGuardado(true)}
        disabled={saving || !puedeInformarParcial}
      >
        Guardar e informar parcialmente
      </Button>
    </>
  );

  return (
    <Box
      onFocus={(ev) => {
        if (ev.target.matches('[data-carga-focus]')) {
          mostrarCampoBajoFranja(ev.target, franjaRef?.current);
        }
      }}
    >
      {(orden.fge_requiere_talla || orden.fge_ofrece_ckid_complementario) && editable && (
        <Alert
          severity={orden.fge_requiere_talla && !orden.talla_m ? 'warning' : 'info'}
          sx={{ mb: 2 }}
        >
          {orden.fge_requiere_talla
            ? 'Para calcular el FGe con CKiD U25 (1–17 años) se requiere la talla del paciente.'
            : 'Entre 18 y 25 años el FGe principal es CKD-EPI 2021; con talla se informa también CKiD U25 (complementario).'}
          {orden.talla_m != null && Number(orden.talla_m) > 0 ? (
            <Typography variant="body2" sx={{ mt: 1 }}>
              Talla cargada: {(Number(orden.talla_m) * 100).toFixed(0)} cm
              {orden.talla_fecha ? ` (${formatFechaDisplay(orden.talla_fecha)})` : ''}
              {orden.talla_fuente ? ` · ${orden.talla_fuente}` : ''}
            </Typography>
          ) : (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center', mt: 1 }}>
              <TextField
                size="small"
                label="Talla (cm)"
                value={tallaCm}
                onChange={(ev) => setTallaCm(ev.target.value.replace(/[^\d.,]/g, ''))}
                sx={{ width: 120 }}
              />
              <Button
                size="small"
                variant="contained"
                disabled={guardandoTalla || !tallaCm.trim()}
                onClick={async () => {
                  setGuardandoTalla(true);
                  try {
                    const updated = await postTallaFge(orden.id, {
                      talla: tallaCm,
                      unidad: 'cm',
                    });
                    toast.success('Talla guardada; FGe recalculado');
                    onGuardado(updated);
                    setTallaCm('');
                  } catch (e) {
                    toast.error(
                      getSafeClinicalActionMessage(e, 'No se pudo guardar la talla.')
                    );
                  } finally {
                    setGuardandoTalla(false);
                  }
                }}
              >
                {guardandoTalla ? 'Guardando…' : 'Guardar talla'}
              </Button>
              {orden.talla_sugerida?.talla_m != null && (
                <Button
                  size="small"
                  variant="outlined"
                  disabled={guardandoTalla}
                  onClick={async () => {
                    setGuardandoTalla(true);
                    try {
                      const cm = Number(orden.talla_sugerida!.talla_m) * 100;
                      const updated = await postTallaFge(orden.id, {
                        talla: cm,
                        unidad: 'cm',
                        talla_fecha: orden.talla_sugerida?.talla_fecha || undefined,
                        confirmar_sugerencia: true,
                      });
                      toast.success('Talla de signos vitales confirmada');
                      onGuardado(updated);
                    } catch (e) {
                      toast.error(
                        getSafeClinicalActionMessage(e, 'No se pudo confirmar la talla.')
                      );
                    } finally {
                      setGuardandoTalla(false);
                    }
                  }}
                >
                  Usar {(Number(orden.talla_sugerida.talla_m) * 100).toFixed(0)} cm (signos
                  vitales)
                </Button>
              )}
            </Box>
          )}
        </Alert>
      )}
      {errorHistorial && (
        <Alert
          severity="warning"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" disabled={loadingHistorial} onClick={actualizarHistorial}>
              Reintentar
            </Button>
          }
        >
          {errorHistorial}
        </Alert>
      )}
      {editable ? (
        <>
          {recuperados &&
            (recuperados.pisados > 0 ||
              recuperados.observacionesPisadas ||
              pendientesSinGuardar > 0) && (
            <Alert severity="warning" sx={{ mb: 2 }} onClose={() => setRecuperados(null)}>
              {recuperados.filas > 0 &&
                `Recuperamos ${
                  recuperados.filas === 1
                    ? '1 resultado que había'
                    : `${recuperados.filas} resultados que habían`
                } quedado sin guardar. Revisá y tocá «Guardar avance». `}
              {recuperados.pisados > 0 &&
                `${recuperados.pisados === 1 ? 'Un valor' : `${recuperados.pisados} valores`} sin guardar no se repuso porque el resultado cambió mientras tanto.`}
              {recuperados.observacionesPisadas &&
                ` ${
                  esHemograma
                    ? 'La conclusión sin guardar no se repuso porque otro operador la cambió mientras tanto.'
                    : 'Las observaciones sin guardar no se repusieron porque otro operador las cambió mientras tanto.'
                }`}
            </Alert>
          )}
          {muestrasProcesables.length === 0 && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              No hay muestras listas para asociar. Usá <strong>Imprimir etiquetas</strong> y luego
              confirmá el ingreso escaneando en <strong>Recepción</strong>.
            </Alert>
          )}
          {iqcBloqueaCarga && (
            <Alert severity="error" sx={{ mb: 2 }}>
              <Typography variant="body2" fontWeight={600}>
                IQC no vigente — no se pueden guardar resultados
                {iqcPrecheck?.equipos?.length
                  ? ` (${iqcPrecheck.equipos.map((e) => e.codigo).join(', ')})`
                  : iqcPrecheck?.equipo
                    ? ` (${iqcPrecheck.equipo.codigo})`
                    : ''}
                .
              </Typography>
              <Typography variant="body2" component="span">
                {(iqcPrecheck?.problemas || []).join('; ')}. Andá a{' '}
                <strong>Control de calidad</strong>, registrá corridas ACEPTADAS en cada equipo
                indicado y volvé a intentar.
              </Typography>
            </Alert>
          )}
          {!iqcBloqueaCarga && iqcSinConfiguracion && (
            <Alert severity="warning" sx={{ mb: 2 }}>
              <Typography variant="body2" fontWeight={600}>
                IQC no configurado
              </Typography>
              <Typography variant="body2">
                Esta orden no tiene materiales ni productos de control asociados a sus ensayos.
                No implica control satisfactorio: configurá QC en Control de calidad cuando
                corresponda.
              </Typography>
            </Alert>
          )}
          {bloques.map((bloque) => {
            const grupo = bloque[0];
            const unido = bloque.length > 1;
            const titulo = unido ? 'Determinaciones individuales' : grupo.titulo;
            const usaTicket = grupo.resultados.some((r) => {
              const te = tiposExamenMap.get(r.tipo_examen);
              return usesTicketEntry(te, r.tipo_examen_codigo);
            });
            const usaFormula = grupo.resultados.some((r) => {
              const te = tiposExamenMap.get(r.tipo_examen);
              return isFormulaPercent(te, r.tipo_examen_codigo);
            });
            const esGrupoHemograma = grupo.codigo === PANEL_HEMOGRAMA;
            return (
              <Box key={grupo.key} sx={{ mb: 2 }}>
                <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 0.75 }}>
                  {titulo}
                  {!unido && grupo.codigo ? (
                    <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>
                      ({grupo.codigo})
                    </Typography>
                  ) : null}
                </Typography>
                {usaTicket && (
                  <Alert severity="info" sx={{ mb: 1 }}>
                    Entrada por ticket analizador: ingrese sin punto decimal
                    (WBC 9,3 → <strong>93</strong>; HGB 7,3 → <strong>73</strong>; RBC 2,37 → <strong>237</strong>).
                    {usaFormula && (
                      <>
                        {' '}
                        En la <strong>fórmula leucocitaria</strong> (%), ingrese el entero directo
                        (cayados <strong>70</strong> → informe <strong>70</strong>). Al lado del %
                        se muestra el recuento <strong>absoluto</strong> (abs. …/mm³). Al escribir
                        verás cuánto falta para <strong>100%</strong>.
                      </>
                    )}
                  </Alert>
                )}
                <TableContainer
                  component={Paper}
                  variant="outlined"
                  role="region"
                  aria-label={`Carga de resultados: ${titulo}`}
                  sx={{ overflowX: 'auto', overscrollBehaviorX: 'contain', borderRadius: '12px' }}
                >
                  <Table
                    size="small"
                    sx={cargaTablaSx(usaTicket)}
                  >
                    <CargaColGroup ticket={usaTicket} />
                    <TableHead>
                      <TableRow>
                        <TableCell>Examen</TableCell>
                        {usaTicket ? (
                          <>
                            <TableCell>Valor ticket</TableCell>
                            <TableCell>Informe</TableCell>
                          </>
                        ) : (
                          <TableCell>Valor</TableCell>
                        )}
                        <TableCell>Unidad</TableCell>
                        <TableCell>Referencia</TableCell>
                        <TableCell
                          align="left"
                          className="carga-th-informe"
                          sx={{ whiteSpace: 'nowrap', px: 0.75 }}
                        >
                          Informe
                        </TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {bloque.flatMap((g) =>
                        g.resultados.map((r, idx) =>
                          renderEditRow(
                            r,
                            idx === 0
                              ? {
                                  ordenRowSpan: g.resultados.length,
                                  grupoKey: g.key,
                                  grupoIndex: ordenGrupos.indexOf(g.key),
                                  panelLabel:
                                    unido && g.codigo ? `${g.titulo} (${g.codigo})` : undefined,
                                }
                              : undefined
                          )
                        )
                      )}
                    </TableBody>
                  </Table>
                </TableContainer>

                {esGrupoHemograma && (
                  <Box sx={{ mt: 2 }}>
                    <Box sx={{ mb: 1, display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1 }}>
                      <Button
                        variant="outlined"
                        size="small"
                        data-carga-focus="sugerir-conclusion"
                        disabled={sugeriendo || saving}
                        onClick={(ev) => {
                          // Enter/Space en botón enfocado → click con detail 0.
                          // Mouse → revisar conclusión; teclado → seguir al próximo examen.
                          const viaTeclado = ev.detail === 0;
                          void (async () => {
                            const ok = await handleSugerirConclusion();
                            requestAnimationFrame(() => {
                              if (viaTeclado) {
                                focusNextField('sugerir-conclusion');
                              } else if (ok) {
                                focusCargaField('observaciones');
                              }
                            });
                          })();
                        }}
                      >
                        {sugeriendo ? 'Sugiriendo…' : 'Sugerir conclusión'}
                      </Button>
                      {sugerenciaMeta?.marcado && (
                        <Chip
                          size="small"
                          color="info"
                          variant="outlined"
                          label={`Sugerencia (no validada) · ${sugerenciaMeta.fuente}`}
                        />
                      )}
                    </Box>
                    <TextField
                      fullWidth
                      multiline
                      minRows={2}
                      label="Conclusión / observaciones del hemograma"
                      value={observacionesOrden}
                      onChange={(ev) => {
                        editarObservaciones(ev.target.value);
                        if (sugerenciaMeta) {
                          setSugerenciaMeta((m) => (m ? { ...m, marcado: true } : m));
                        }
                      }}
                      onKeyDown={(ev) => {
                        if (ev.key === 'Enter' && !ev.shiftKey && !ev.nativeEvent.isComposing) {
                          ev.preventDefault();
                          // Conclusión queda fuera del recorrido Enter de resultados.
                          guardarBtnRef.current?.focus();
                        }
                      }}
                      placeholder="Ej.: Anemia normocítica normocrómica, con trombocitopenia leve y anisocitosis."
                      helperText="Enter → Guardar · Shift+Enter → nueva línea. La sugerencia es borrador; revisá y guardá."
                      inputProps={{ 'data-carga-focus': 'observaciones' }}
                    />
                  </Box>
                )}
              </Box>
            );
          })}

          {!esHemograma && (
            <TextField
              fullWidth
              multiline
              minRows={2}
              label="Observaciones de la muestra / orden"
              value={observacionesOrden}
              onChange={(ev) => editarObservaciones(ev.target.value)}
              onKeyDown={(ev) => {
                if (ev.key === 'Enter' && !ev.shiftKey && !ev.nativeEvent.isComposing) {
                  ev.preventDefault();
                  guardarBtnRef.current?.focus();
                }
              }}
              placeholder="Notas generales del informe (aplican a toda la orden)"
              helperText="Enter → Guardar · Shift+Enter → nueva línea"
              inputProps={{ 'data-carga-focus': 'observaciones' }}
              sx={{ mb: 2 }}
            />
          )}

          {guardarSlot ? (
            createPortal(botonesGuardar, guardarSlot)
          ) : (
            <Box sx={{ mt: 2, display: 'flex', flexWrap: 'wrap', gap: 1 }}>{botonesGuardar}</Box>
          )}
          {autoGuardando && (
            <Typography variant="caption" color="text.secondary" aria-live="polite">
              Guardando…
            </Typography>
          )}
        </>
      ) : (
        <>
          <Typography variant="h6" sx={{ mb: 1 }}>
            Resultados
          </Typography>
          <Box sx={{ mb: 2 }}>
            <ResultadosOrdenLista
              resultados={resultados}
              orden={orden}
              observaciones={orden.observaciones}
              modo="clinico"
            />
          </Box>
          <Alert severity="info" sx={{ mb: 2 }}>
            {orden.estado === 'PENDIENTE' ? (
              <>
                La orden está <strong>pendiente</strong>. Usá <strong>Imprimir etiquetas</strong> y confirmá
                la recepción escaneando cada tubo en <strong>Recepción</strong> antes de cargar resultados.
              </>
            ) : orden.estado === 'INFORMADO_PARCIAL' && !permitirEdicion ? (
              <>
                La orden está en <strong>Informe parcial</strong>. Podés seguir cargando resultados.
                El médico ve estos valores en pantalla; ya se puede descargar o enviar el PDF
                parcial. El informe definitivo es tras <strong>Validar y liberar</strong>.
              </>
            ) : orden.estado === 'FINALIZADO' ? (
              <>
                Orden <strong>validada</strong>
                {(() => {
                  const val = (orden.resultados || []).find((r) => r.validado_por_nombre || r.fecha_validacion);
                  if (!val) return null;
                  const quien = val.validado_por_nombre || 'bioquímico';
                  const cuando = val.fecha_validacion
                    ? formatFechaHoraDisplay(val.fecha_validacion)
                    : '';
                  return (
                    <>
                      {' '}
                      — Validado por <strong>{quien}</strong>
                      {cuando ? ` (${cuando})` : ''}.
                    </>
                  );
                })()}{' '}
                Los resultados están bloqueados. Un bioquímico o admin puede usar{' '}
                <strong>Reabrir para corregir</strong> y volver a validar.
              </>
            ) : !canOperate ? (
              'Solo lectura: se requiere rol laboratorio, bioquímico o administrador para cargar resultados.'
            ) : (
              'La carga de valores no está disponible en el estado actual de la orden.'
            )}
          </Alert>
        </>
      )}

      <AnalisisLongitudinalPanel
        ordenId={orden.id}
        estadoOrden={orden.estado}
        totalResultados={progreso.conValor}
        resultadosFingerprint={analisisFingerprint}
      />
      {tendencia ? (
        <TendenciaAnalitoDialog
          open
          onClose={() => setTendencia(null)}
          solicitudId={orden.id}
          tipoExamenId={tendencia.tipoExamenId}
          tipoExamenNombre={tendencia.tipoExamenNombre}
          tipoExamenCodigo={tendencia.tipoExamenCodigo}
          actual={
            tendencia.valorDisplay
              ? {
                  valor: tendencia.valorDisplay,
                  valor_numerico: tendencia.valorNumerico,
                  unidad: tendencia.unidad ?? null,
                  fecha: tendencia.fecha ?? null,
                  rango_min: tendencia.rangoMin,
                  rango_max: tendencia.rangoMax,
                }
              : null
          }
        />
      ) : null}
    </Box>
  );
};

function emptyDraft(): DraftCargaRow {
  return {
    valor: '',
    valor_sysmex: '',
    valor_numerico: '',
    unidad: '',
    muestra_id: null,
  };
}

export default CargaResultadosLims;
