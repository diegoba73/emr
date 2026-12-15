/**
 * Pedido Lab. Clínico por bloques de «material de pedido».
 * Sangre/orina: grillas legacy. Resto: grilla desde API materiales-pedido.
 * La selección sigue siendo paneles/examenes del catálogo (mismas APIs).
 */
import React, { useEffect, useMemo, useState } from 'react';
import {
  Autocomplete,
  Box,
  Checkbox,
  Chip,
  Divider,
  FormControlLabel,
  Paper,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
  createFilterOptions,
  useTheme,
} from '@mui/material';
import { Add, CheckCircle, Search } from '@mui/icons-material';
import toast from 'react-hot-toast';
import type {
  LimsPanelExamen,
  LimsTipoExamen,
  MaterialPedidoLims,
  TipoCultivoMicrobiologia,
  TipoMuestraMicrobiologia,
} from '../../types/lims';
import {
  esExamenExcluidoDeLabClinico,
  ORINA_SOLICITUD_PAPEL_CODIGOS,
  SOLICITUD_ANALISIS_PAPEL_ROWS,
  type PapelItemRef,
} from '../../modules/laboratorio/solicitudAnalisisPapelLayout';
import { EXAMENES_CUBIERTOS_POR_PANEL } from '../../modules/laboratorio/solicitudAnalisisSelectionRules';
import type { MicroPedidoItem } from './SolicitudMicrobiologiaForm';
import { sugerirMuestraPorCultivo } from '../../utils/limsMicroUx';
import {
  agregarCatalogOptionsForMaterial,
  chipsAgregadosCatalogForMaterial,
  examenPerteneceAMaterial,
  modalidadDeCodigoOrina,
  panelPerteneceAMaterial,
  type CatalogAddItem,
  type OrinaModalidad,
} from '../../utils/limsCatalogoPedidoMaterial';
import { materialesPedidoEfectivos } from '../../utils/limsMaterialesPedidoCatalog';

const ORINA_GRILLA_CODIGOS: readonly string[] = ORINA_SOLICITUD_PAPEL_CODIGOS;

const ORINA_EN_PAPEL = new Set<string>(ORINA_GRILLA_CODIGOS);

const filterMaterialesBase = createFilterOptions<MaterialPedidoLims>({
  // Incluye cultivo asociado: tipiar «hemocultivo» encuentra Sangre.
  stringify: (m) =>
    `${m.codigo} ${m.nombre} ${m.cultivo_micro_codigo || ''}`.trim(),
});

type CatalogItem = {
  kind: 'panel' | 'examen';
  id: number;
  codigo: string;
  nombre: string;
};

/** Opción del buscador que marca el cultivo de microbiología del material. */
type CatalogAddOrMicro =
  | CatalogAddItem
  | {
      kind: 'micro';
      id: number;
      codigo: string;
      nombre: string;
    };

function normalizarBusqueda(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

/**
 * ¿La búsqueda apunta al cultivo de este material?
 * Evita que «hemo» en Orina ofrezca urocultivo, o «hemograma» dispare micro.
 */
function queryCoincideConCultivoMaterial(
  query: string,
  cultivo: Pick<TipoCultivoMicrobiologia, 'codigo' | 'nombre'>
): boolean {
  const q = normalizarBusqueda(query);
  if (!q) return false;
  const cultivoNorm = normalizarBusqueda(`${cultivo.codigo} ${cultivo.nombre}`);
  if (cultivoNorm.includes(q)) return true;
  const code = (cultivo.codigo || '').toUpperCase();
  if (q === 'cultivo' || q === 'micro' || q.startsWith('microb')) return true;
  if (
    code === 'HEMOCULTIVO' &&
    (q.includes('hemocult') || q === 'hemo' || q.startsWith('hemoc'))
  ) {
    return true;
  }
  if (
    code === 'UROCULTIVO' &&
    (q.includes('urocult') || q === 'uro' || q.startsWith('uroc'))
  ) {
    return true;
  }
  if (
    code === 'COPROCULTIVO' &&
    (q.includes('coprocult') || q.startsWith('copro'))
  ) {
    return true;
  }
  return false;
}

type CatalogGridRow = { left: CatalogItem | null; right: CatalogItem | null };

interface MaterialBlock {
  id: string;
  materialKey: string;
}

/** Alto máximo de la lista de chips del resumen fijo (luego scroll propio). */
export const RESUMEN_SELECCION_CHIPS_MAX_PX = 88;
/**
 * Reserva para `scroll-padding-bottom` del contenedor desplazable que aloja el formulario:
 * alto máximo del resumen sticky (chips + título + padding y borde) más un margen, para que
 * el control enfocado con Tab nunca quede detrás del resumen.
 */
export const RESUMEN_SELECCION_RESERVA_SCROLL_PX = 174;

export interface SolicitudAnalisisMaterialesFormProps {
  examenes: LimsTipoExamen[];
  paneles: LimsPanelExamen[];
  /** Catálogo de materiales (API). Si vacío, usa fallback sangre/orina/fecal. */
  materialesPedido?: MaterialPedidoLims[];
  selectedPanelesIds: Set<number>;
  selectedExamenesIds: Set<number>;
  onTogglePanel: (id: number) => void;
  onToggleExamen: (id: number) => void;
  onDeselectMany?: (panelIds: number[], examenIds: number[]) => void;
  /** Códigos de materiales actualmente elegidos en bloques (para filtrar micro). */
  onSelectedMaterialsChange?: (codigos: string[]) => void;
  observaciones?: string;
  onObservacionesChange?: (value: string) => void;
  disabled?: boolean;
  /** Si false, no se muestra la sección Microbiología por material (p. ej. agregar a orden clínica). */
  showMicroPorMaterial?: boolean;
  cultivos?: TipoCultivoMicrobiologia[];
  tiposMuestraMicro?: TipoMuestraMicrobiologia[];
  microItems?: MicroPedidoItem[];
  onChangeMicroItems?: (items: MicroPedidoItem[]) => void;
  observacionesMicro?: string;
  onObservacionesMicroChange?: (value: string) => void;
}

function cultivoDeMaterial(
  mat: MaterialPedidoLims,
  cultivos: TipoCultivoMicrobiologia[]
): TipoCultivoMicrobiologia | null {
  const code = (mat.cultivo_micro_codigo || '').toUpperCase();
  if (!code) return null;
  return (
    cultivos.find((c) => c.activo !== false && (c.codigo || '').toUpperCase() === code) ||
    null
  );
}

function resolverMuestraMicro(
  cultivo: TipoCultivoMicrobiologia,
  tiposMuestra: TipoMuestraMicrobiologia[],
  preferidaCodigo?: string | null
): TipoMuestraMicrobiologia | null {
  if (preferidaCodigo) {
    const exact = tiposMuestra.find(
      (t) => (t.codigo || '').toUpperCase() === preferidaCodigo.toUpperCase()
    );
    if (exact) return exact;
  }
  return sugerirMuestraPorCultivo(cultivo.codigo, tiposMuestra) || tiposMuestra[0] || null;
}

/**
 * Color de identificación por material (solapa, borde y encabezado).
 * Depende del modo: en oscuro (fondo ~#1a1f2e) van tonos claros; el resto en blanco.
 */
export function colorMaterial(codigo: string, mode: 'light' | 'dark' = 'light'): string {
  const c = (codigo || '').toUpperCase();
  const dark = mode === 'dark';
  if (c === 'SANGRE') return dark ? '#ff7b7b' : '#c62828';
  if (c.startsWith('ORINA')) return dark ? '#ffd54f' : '#9a6b00';
  // Marrón claro (no amarillo) en oscuro; marrón medio legible sobre blanco.
  if (c === 'MATERIA_FECAL') return dark ? '#e0b48a' : '#8d5524';
  // Resto de materiales: todos iguales (blanco en oscuro, gris oscuro en claro).
  return dark ? '#ffffff' : '#455a64';
}

/** Texto sobre un fondo relleno con el color del material. */
function textoSobreColorMaterial(mode: 'light' | 'dark'): string {
  return mode === 'dark' ? '#111111' : '#ffffff';
}

/**
 * Orden fijo de los botones de material (y de las solapas). Todos se muestran como
 * botón; el resto del catálogo va en «Otro material…» y queda después, en su orden.
 */
const ORDEN_MATERIALES_PRINCIPALES = [
  'SANGRE',
  'ORINA',
  // Materia fecal no va como botón (poco pedida; se confundía con hisopado rectal):
  // sigue disponible en «Otro material…».
  'ESPUTO',
  'HISOP_NAS',
  'HISOP_RECT',
  'HISOP_AMB',
  'LCR',
];

function prioridadMaterial(codigo: string): number {
  const i = ORDEN_MATERIALES_PRINCIPALES.indexOf((codigo || '').toUpperCase());
  return i === -1 ? ORDEN_MATERIALES_PRINCIPALES.length : i;
}

export function ordenarPorPrioridadMaterial<T>(items: T[], codigo: (x: T) => string): T[] {
  return items
    .map((x, idx) => ({ x, idx }))
    .sort(
      (a, b) =>
        prioridadMaterial(codigo(a.x)) - prioridadMaterial(codigo(b.x)) || a.idx - b.idx
    )
    .map(({ x }) => x);
}

function newBlockId(): string {
  return `mat-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

function resolvePapelCatalogItem(
  ref: PapelItemRef | null | undefined,
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[],
  seen: Set<string>
): CatalogItem | null {
  if (!ref || ORINA_EN_PAPEL.has(ref.codigo) || seen.has(ref.codigo)) return null;
  if (ref.kind === 'panel') {
    const p = paneles.find((x) => x.codigo === ref.codigo && x.activo !== false);
    if (!p) return null;
    seen.add(p.codigo);
    return { kind: 'panel', id: p.id, codigo: p.codigo, nombre: p.nombre };
  }
  const e = examenes.find((x) => x.codigo === ref.codigo && x.activo !== false);
  if (!e || esExamenExcluidoDeLabClinico(e)) return null;
  seen.add(e.codigo);
  return { kind: 'examen', id: e.id, codigo: e.codigo, nombre: e.nombre };
}

/** Filas con columnas izquierda/derecha reales (no relleno flat i%2). */
function buildSangreRows(
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): CatalogGridRow[] {
  const seen = new Set<string>();
  const rows: CatalogGridRow[] = [];
  for (const row of SOLICITUD_ANALISIS_PAPEL_ROWS) {
    const left = resolvePapelCatalogItem(row.left, paneles, examenes, seen);
    const right = resolvePapelCatalogItem(row.right, paneles, examenes, seen);
    if (left || right) rows.push({ left, right });
  }
  return rows;
}

function buildSangreGrid(
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): CatalogItem[] {
  const items: CatalogItem[] = [];
  for (const row of buildSangreRows(paneles, examenes)) {
    if (row.left) items.push(row.left);
    if (row.right) items.push(row.right);
  }
  return items;
}

function buildOrinaGrid(
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): CatalogItem[] {
  const items: CatalogItem[] = [];
  ORINA_GRILLA_CODIGOS.forEach((codigo) => {
    const p = paneles.find((x) => x.codigo === codigo && x.activo !== false);
    if (p) {
      items.push({ kind: 'panel', id: p.id, codigo: p.codigo, nombre: p.nombre });
      return;
    }
    const e = examenes.find((x) => x.codigo === codigo && x.activo !== false);
    if (e) {
      items.push({ kind: 'examen', id: e.id, codigo: e.codigo, nombre: e.nombre });
    }
  });
  return items;
}

function buildGrillaDesdeCodigos(
  codigos: string[],
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): CatalogItem[] {
  const items: CatalogItem[] = [];
  codigos.forEach((codigo) => {
    const p = paneles.find((x) => x.codigo === codigo && x.activo !== false);
    if (p) {
      items.push({ kind: 'panel', id: p.id, codigo: p.codigo, nombre: p.nombre });
      return;
    }
    const e = examenes.find((x) => x.codigo === codigo && x.activo !== false);
    if (e && !esExamenExcluidoDeLabClinico(e)) {
      items.push({ kind: 'examen', id: e.id, codigo: e.codigo, nombre: e.nombre });
    }
  });
  return items;
}

function gridForMaterial(
  mat: MaterialPedidoLims,
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): CatalogItem[] {
  if (mat.ui_preset === 'sangre') return buildSangreGrid(paneles, examenes);
  if (mat.ui_preset === 'orina') return buildOrinaGrid(paneles, examenes);
  if (mat.grilla_codigos?.length) {
    return buildGrillaDesdeCodigos(mat.grilla_codigos, paneles, examenes);
  }
  // Fallback: todos los exámenes de esas muestras (sin cultivos micro legados).
  return examenes
    .filter(
      (e) =>
        e.activo !== false &&
        !esExamenExcluidoDeLabClinico(e) &&
        examenPerteneceAMaterial(e, mat)
    )
    .map((e) => ({
      kind: 'examen' as const,
      id: e.id,
      codigo: e.codigo,
      nombre: e.nombre,
    }));
}

export function idsDeMaterial(
  mat: MaterialPedidoLims,
  paneles: LimsPanelExamen[],
  examenes: LimsTipoExamen[]
): { panelIds: number[]; examenIds: number[] } {
  const grid = gridForMaterial(mat, paneles, examenes);
  const panelIds = grid.filter((g) => g.kind === 'panel').map((g) => g.id);
  const examenIdsFromGrid = grid.filter((g) => g.kind === 'examen').map((g) => g.id);
  const examenIdsExtra = examenes
    .filter((e) => e.activo !== false && examenPerteneceAMaterial(e, mat))
    .map((e) => e.id);
  // Paneles de grilla_codigos + paneles del catálogo cuyos componentes son de este material
  // (p. ej. agregados vía «Agregar examen clínico»).
  const panelIdsExtra = paneles
    .filter(
      (p) =>
        p.activo !== false &&
        ((mat.grilla_codigos || []).includes(p.codigo) ||
          panelPerteneceAMaterial(p, mat, examenes))
    )
    .map((p) => p.id);
  return {
    panelIds: Array.from(new Set([...panelIds, ...panelIdsExtra])),
    examenIds: Array.from(new Set([...examenIdsFromGrid, ...examenIdsExtra])),
  };
}

export default function SolicitudAnalisisMaterialesForm({
  examenes,
  paneles,
  materialesPedido,
  selectedPanelesIds,
  selectedExamenesIds,
  onTogglePanel,
  onToggleExamen,
  onDeselectMany,
  onSelectedMaterialsChange,
  observaciones = '',
  onObservacionesChange,
  disabled = false,
  showMicroPorMaterial = false,
  cultivos = [],
  tiposMuestraMicro = [],
  microItems = [],
  onChangeMicroItems,
  observacionesMicro = '',
  onObservacionesMicroChange,
}: SolicitudAnalisisMaterialesFormProps) {
  const materiales = useMemo(
    () => materialesPedidoEfectivos(materialesPedido),
    [materialesPedido]
  );

  const [blocks, setBlocks] = useState<MaterialBlock[]>(() => [
    { id: newBlockId(), materialKey: 'SANGRE' },
  ]);
  const [agregarInput, setAgregarInput] = useState<Record<string, string>>({});
  const [otroMaterialInput, setOtroMaterialInput] = useState('');
  const modo = useTheme().palette.mode;
  const colorDe = (codigo: string) => colorMaterial(codigo, modo);
  const textoRelleno = textoSobreColorMaterial(modo);
  const [activeMaterial, setActiveMaterial] = useState<string>('SANGRE');

  const panelIdByCodigo = useMemo(() => {
    const m = new Map<string, number>();
    paneles.forEach((p) => {
      if (p.activo !== false) m.set(p.codigo, p.id);
    });
    return m;
  }, [paneles]);

  const materialesUsados = useMemo(() => {
    const s = new Set<string>();
    blocks.forEach((b) => {
      if (b.materialKey) s.add(b.materialKey);
    });
    return s;
  }, [blocks]);

  useEffect(() => {
    onSelectedMaterialsChange?.(Array.from(materialesUsados));
  }, [materialesUsados, onSelectedMaterialsChange]);

  const orinaModalidad = useMemo((): OrinaModalidad => {
    let azar = false;
    let h24 = false;
    paneles.forEach((p) => {
      if (!selectedPanelesIds.has(p.id)) return;
      const mod = modalidadDeCodigoOrina(p.codigo);
      if (mod === 'azar') azar = true;
      if (mod === '24h') h24 = true;
    });
    examenes.forEach((e) => {
      if (!selectedExamenesIds.has(e.id)) return;
      const mod = modalidadDeCodigoOrina(e.codigo);
      if (mod === 'azar') azar = true;
      if (mod === '24h') h24 = true;
      const m = (e.tipo_muestra_codigo || '').toUpperCase();
      if (m === 'ORINA_24_H') h24 = true;
      else if (m === 'ORINA' && mod !== '24h') azar = true;
    });
    if (azar && !h24) return 'azar';
    if (h24 && !azar) return '24h';
    return null;
  }, [paneles, examenes, selectedPanelesIds, selectedExamenesIds]);

  const findMat = (key: string) => materiales.find((m) => m.codigo === key);

  const clearMaterialSelection = (key: string) => {
    const mat = findMat(key);
    if (!mat) return;
    const { panelIds, examenIds } = idsDeMaterial(mat, paneles, examenes);
    const panelsToClear = panelIds.filter((id) => selectedPanelesIds.has(id));
    const examsToClear = examenIds.filter((id) => selectedExamenesIds.has(id));
    if (onDeselectMany) {
      onDeselectMany(panelsToClear, examsToClear);
      return;
    }
    panelsToClear.forEach((id) => onTogglePanel(id));
    examsToClear.forEach((id) => onToggleExamen(id));
  };

  const removeBlock = (blockId: string) => {
    const prev = blocks.find((b) => b.id === blockId);
    if (prev?.materialKey) clearMaterialSelection(prev.materialKey);
    setBlocks((list) => list.filter((b) => b.id !== blockId));
  };

  /** Agrega una tarjeta para el material (si ya está, no duplica). */
  const addMaterial = (key: string) => {
    if (!key) return;
    if (!materialesUsados.has(key)) {
      setBlocks((list) => [...list, { id: newBlockId(), materialKey: key }]);
    }
    setActiveMaterial(key);
  };

  const removeMaterial = (key: string) => {
    const block = blocks.find((b) => b.materialKey === key);
    if (block) removeBlock(block.id);
    if (activeMaterial === key) {
      const resto = blocks.filter((b) => b.materialKey !== key);
      setActiveMaterial(resto[0]?.materialKey || '');
    }
  };

  // Solapa activa válida (si se quitó el material activo, cae en el primero).
  const materialActivoVisible = materialesUsados.has(activeMaterial)
    ? activeMaterial
    : blocks[0]?.materialKey || '';

  /** Cantidad tildada por material (contador de la solapa). */
  const contarDeMaterial = (key: string): number => {
    const mat = findMat(key);
    if (!mat) return 0;
    const { panelIds, examenIds } = idsDeMaterial(mat, paneles, examenes);
    let n =
      panelIds.filter((id) => selectedPanelesIds.has(id)).length +
      examenIds.filter((id) => selectedExamenesIds.has(id)).length;
    const cultivo = cultivoDeMaterial(mat, cultivos);
    if (cultivo && microItems.some((i) => i.tipo_cultivo_id === cultivo.id)) n += 1;
    return n;
  };

  const selectedCultivoIds = useMemo(
    () => new Set(microItems.map((i) => i.tipo_cultivo_id)),
    [microItems]
  );

  const agregarOpciones = (
    materialKey: string,
    query: string
  ): CatalogAddOrMicro[] => {
    const mat = findMat(materialKey);
    if (!mat) return [];
    const gridCodigos = new Set(
      gridForMaterial(mat, paneles, examenes).map((g) => g.codigo)
    );
    const q = normalizarBusqueda(query);
    // Sin texto: no listar todo el catálogo (el Autocomplete pide tipiar).
    if (!q) return [];
    const clinicos = agregarCatalogOptionsForMaterial({
      mat,
      examenes,
      paneles,
      gridCodigos,
      selectedExamenesIds,
      selectedPanelesIds,
      orinaModalidad,
    }).filter((o) => {
      const haystack = normalizarBusqueda(`${o.codigo} ${o.nombre}`);
      return haystack.includes(q);
    });
    if (!showMicroPorMaterial || !onChangeMicroItems) return clinicos;
    const cultivo = cultivoDeMaterial(mat, cultivos);
    if (!cultivo || selectedCultivoIds.has(cultivo.id)) return clinicos;
    if (!queryCoincideConCultivoMaterial(q, cultivo)) return clinicos;
    return [
      {
        kind: 'micro',
        id: cultivo.id,
        codigo: cultivo.codigo,
        nombre: cultivo.nombre,
      },
      ...clinicos,
    ];
  };

  const chipsAgregados = (materialKey: string): CatalogAddItem[] => {
    const mat = findMat(materialKey);
    if (!mat) return [];
    const gridCodigos = new Set(
      gridForMaterial(mat, paneles, examenes).map((g) => g.codigo)
    );
    return chipsAgregadosCatalogForMaterial({
      mat,
      examenes,
      paneles,
      gridCodigos,
      selectedExamenesIds,
      selectedPanelesIds,
    });
  };

  const totalClinico = selectedPanelesIds.size + selectedExamenesIds.size;
  const totalMicro = microItems.length;

  /** Lista legible de lo tildado (resumen fijo abajo, quitar con la ×). */
  const seleccionados = useMemo(() => {
    const out: {
      key: string;
      kind: 'panel' | 'examen' | 'micro';
      label: string;
      onDelete: () => void;
    }[] = [];
    paneles.forEach((p) => {
      if (selectedPanelesIds.has(p.id)) {
        out.push({ key: `p-${p.id}`, kind: 'panel', label: p.nombre, onDelete: () => onTogglePanel(p.id) });
      }
    });
    examenes.forEach((e) => {
      if (selectedExamenesIds.has(e.id)) {
        out.push({ key: `e-${e.id}`, kind: 'examen', label: e.nombre, onDelete: () => onToggleExamen(e.id) });
      }
    });
    microItems.forEach((i) => {
      out.push({
        key: `m-${i.key}`,
        kind: 'micro',
        label: i.cultivo_nombre,
        onDelete: () =>
          onChangeMicroItems?.(microItems.filter((x) => x.key !== i.key)),
      });
    });
    return out;
  }, [
    paneles,
    examenes,
    microItems,
    selectedPanelesIds,
    selectedExamenesIds,
    onTogglePanel,
    onToggleExamen,
    onChangeMicroItems,
  ]);

  /** Botones fijos (ORDEN_MATERIALES_PRINCIPALES) + los ya agregados; el resto en «Otro material…». */
  const materialesVisibles = ordenarPorPrioridadMaterial(
    materiales.filter(
      (m) =>
        prioridadMaterial(m.codigo) < ORDEN_MATERIALES_PRINCIPALES.length ||
        materialesUsados.has(m.codigo)
    ),
    (m) => m.codigo
  );
  // Solapas en el mismo orden (principales primero, luego en el orden agregado).
  const bloquesOrdenados = ordenarPorPrioridadMaterial(blocks, (b) => b.materialKey);
  const otrosMateriales = materiales.filter(
    (m) => !materialesVisibles.some((v) => v.codigo === m.codigo)
  );

  const toggleCultivoMaterial = (mat: MaterialPedidoLims) => {
    if (!onChangeMicroItems || disabled) return;
    const cultivoCode = (mat.cultivo_micro_codigo || '').trim().toUpperCase();
    const cultivo = cultivoDeMaterial(mat, cultivos);
    if (!cultivo) {
      toast.error(
        cultivoCode
          ? `No está cargado el cultivo «${cultivoCode}» en el catálogo de microbiología. En el servidor hay que correr seed_materiales_pedido (o seed de catálogos micro).`
          : `El material «${mat.nombre}» no tiene cultivo de microbiología asociado.`
      );
      return;
    }
    if (selectedCultivoIds.has(cultivo.id)) {
      onChangeMicroItems(microItems.filter((i) => i.tipo_cultivo_id !== cultivo.id));
      return;
    }
    if (tiposMuestraMicro.length === 0) {
      toast.error(
        'No hay tipos de muestra de microbiología cargados. Corré seed_materiales_pedido en el backend.'
      );
      return;
    }
    const muestra = resolverMuestraMicro(
      cultivo,
      tiposMuestraMicro,
      mat.muestra_micro_codigo
    );
    if (!muestra) {
      const preferida = (mat.muestra_micro_codigo || '').trim().toUpperCase();
      toast.error(
        preferida
          ? `Falta la muestra micro «${preferida}» (o una compatible) para el cultivo «${cultivo.codigo}». Corré seed_materiales_pedido.`
          : `No se pudo resolver el tipo de muestra para el cultivo «${cultivo.codigo}».`
      );
      return;
    }
    onChangeMicroItems([
      ...microItems,
      {
        key: `${cultivo.id}:${muestra.id}`,
        tipo_cultivo_id: cultivo.id,
        tipo_muestra_micro_id: muestra.id,
        cultivo_codigo: cultivo.codigo,
        cultivo_nombre: cultivo.nombre,
        muestra_nombre: muestra.nombre,
      },
    ]);
  };

  const sectionHeaderSx = {
    px: 1.25,
    py: 0.75,
    mb: 1.25,
    borderRadius: 1,
    bgcolor: 'action.hover',
  } as const;

  return (
    <Stack spacing={2.5}>
      <Box data-testid="selector-materiales">
        <Typography variant="subtitle2" fontWeight={700} sx={{ mb: 1 }}>
          1 · ¿Qué material?{' '}
          <Typography component="span" variant="caption" color="text.secondary">
            (podés elegir más de uno)
          </Typography>
        </Typography>
        <Stack
          direction="row"
          flexWrap="wrap"
          useFlexGap
          spacing={1}
          alignItems="center"
        >
          {materialesVisibles.map((m) => {
            const activo = materialesUsados.has(m.codigo);
            return (
              <Chip
                key={m.codigo}
                data-testid={`material-chip-${m.codigo}`}
                label={m.nombre}
                icon={activo ? <CheckCircle /> : <Add />}
                color={activo ? 'primary' : 'default'}
                variant={activo ? 'filled' : 'outlined'}
                disabled={disabled}
                onClick={activo ? undefined : () => addMaterial(m.codigo)}
                onDelete={activo ? () => removeMaterial(m.codigo) : undefined}
                sx={{
                  fontSize: '0.95rem',
                  height: 36,
                  px: 0.5,
                  ...(activo
                    ? {
                        bgcolor: colorDe(m.codigo),
                        color: textoRelleno,
                        '& .MuiChip-icon, & .MuiChip-deleteIcon': { color: textoRelleno },
                        '&:hover': { bgcolor: colorDe(m.codigo) },
                      }
                    : { borderColor: colorDe(m.codigo), color: colorDe(m.codigo) }),
                }}
              />
            );
          })}
          {otrosMateriales.length > 0 && (
            <Autocomplete
              size="small"
              sx={{ minWidth: 220, flex: '1 1 220px', maxWidth: 320 }}
              options={otrosMateriales}
              value={null}
              disabled={disabled}
              inputValue={otroMaterialInput}
              onInputChange={(_e, v) => setOtroMaterialInput(v)}
              onChange={(_e, value) => {
                if (value) addMaterial(value.codigo);
                setOtroMaterialInput('');
              }}
              getOptionLabel={(o) => o.nombre}
              isOptionEqualToValue={(a, b) => a.codigo === b.codigo}
              filterOptions={filterMaterialesBase}
              renderInput={(params) => (
                <TextField {...params} label="Otro material…" placeholder="Tipiá para buscar" />
              )}
              noOptionsText="Sin coincidencias"
            />
          )}
        </Stack>
      </Box>

      {blocks.length === 0 && (
        <Typography variant="body2" color="text.secondary">
          Elegí al menos un material para ver los análisis.
        </Typography>
      )}

      {blocks.length > 0 && (
        <Box>
          <Typography variant="subtitle2" fontWeight={700} sx={{ mb: 0.5 }}>
            2 · Marcá los análisis de cada material
          </Typography>
          <Tabs
            value={materialActivoVisible}
            onChange={(_e, v: string) => setActiveMaterial(v)}
            variant="scrollable"
            scrollButtons="auto"
            allowScrollButtonsMobile
            data-testid="solapas-materiales"
            TabIndicatorProps={{
              style: { backgroundColor: colorDe(materialActivoVisible), height: 4 },
            }}
            sx={{ borderBottom: 1, borderColor: 'divider', minHeight: 44 }}
          >
            {bloquesOrdenados.map((b) => {
              const m = findMat(b.materialKey);
              const color = colorDe(b.materialKey);
              const n = contarDeMaterial(b.materialKey);
              const activa = b.materialKey === materialActivoVisible;
              return (
                <Tab
                  key={b.id}
                  value={b.materialKey}
                  data-testid={`solapa-${b.materialKey}`}
                  sx={{
                    minHeight: 44,
                    textTransform: 'none',
                    fontWeight: 700,
                    fontSize: '0.95rem',
                    color: color,
                    '&.Mui-selected': { color: color },
                    bgcolor: activa ? `${color}14` : 'transparent',
                    borderTopLeftRadius: 8,
                    borderTopRightRadius: 8,
                  }}
                  label={
                    <Stack direction="row" spacing={0.75} alignItems="center">
                      <Box
                        component="span"
                        sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: color }}
                      />
                      <span>{m?.nombre || b.materialKey}</span>
                      <Chip
                        size="small"
                        label={n}
                        sx={{
                          height: 20,
                          fontWeight: 700,
                          bgcolor: n > 0 ? color : 'action.selected',
                          color: n > 0 ? textoRelleno : 'text.secondary',
                        }}
                      />
                    </Stack>
                  }
                />
              );
            })}
          </Tabs>
        </Box>
      )}

      {blocks.map((block) => {
        if (block.materialKey !== materialActivoVisible) return null;
        const matDef = findMat(block.materialKey);
        const grid = matDef ? gridForMaterial(matDef, paneles, examenes) : [];
        const sangreRows =
          matDef?.ui_preset === 'sangre' ? buildSangreRows(paneles, examenes) : null;
        const agregarOpts = block.materialKey
          ? agregarOpciones(block.materialKey, agregarInput[block.id] || '')
          : [];
        const chips = block.materialKey ? chipsAgregados(block.materialKey) : [];
        const soloMicro = Boolean(
          matDef &&
            !matDef.ui_preset &&
            (matDef.grilla_codigos?.length || 0) === 0 &&
            grid.length === 0 &&
            matDef.cultivo_micro_codigo
        );
        const cultivoMat = matDef ? cultivoDeMaterial(matDef, cultivos) : null;
        const cultivoChecked = Boolean(
          cultivoMat && selectedCultivoIds.has(cultivoMat.id)
        );

        return (
          <Paper
            key={block.id}
            variant="outlined"
            data-testid={`panel-material-${block.materialKey}`}
            sx={{
              p: { xs: 2, sm: 2.5 },
              mt: -2.5,
              borderTop: 4,
              borderTopColor: colorDe(block.materialKey),
              borderTopLeftRadius: 0,
              bgcolor: `${colorDe(block.materialKey)}08`,
            }}
          >
            <Typography
              variant="subtitle1"
              fontWeight={800}
              sx={{ mb: 1.5, color: colorDe(block.materialKey) }}
            >
              Análisis de {matDef?.nombre || 'material'}
            </Typography>

            {block.materialKey && (
              <Stack spacing={2}>
                <Box>
                  <Typography variant="subtitle2" fontWeight={700} sx={sectionHeaderSx}>
                    Lab. Clínico — {matDef?.nombre || 'material'}
                  </Typography>
                  {soloMicro ? (
                    <Typography variant="body2" color="text.secondary">
                      Este material (p. ej. hisopo) no genera tubos de Lab. Clínico. Marcá el
                      cultivo en <strong>Microbiología</strong> (abajo) para pedirlo; la etiqueta
                      es de microbiología, no de tubo.
                    </Typography>
                  ) : null}
                  {!soloMicro &&
                  (matDef?.grilla_codigos?.length || 0) > 0 &&
                  grid.length === 0 &&
                  !sangreRows ? (
                    <Typography variant="body2" color="error.main" sx={{ mb: 1 }}>
                      La grilla clínica de «{matDef?.nombre}» está vacía: faltan exámenes en el
                      catálogo (p. ej. líquido ascítico). En el backend corré{' '}
                      <code>seed_materiales_pedido --solo-nuevos</code>.
                    </Typography>
                  ) : null}
                  {(sangreRows ? sangreRows.length > 0 : grid.length > 0) && (
                    <>
                      {block.materialKey === 'ORINA' && orinaModalidad && (
                        <Typography
                          variant="caption"
                          color="text.secondary"
                          display="block"
                          sx={{ mb: 1.25 }}
                        >
                          {orinaModalidad === '24h'
                            ? 'Seleccionaste orina 24 hs: las de al azar quedan bloqueadas. Orina completa sigue disponible.'
                            : 'Seleccionaste orina al azar: las de 24 hs quedan bloqueadas. Orina completa sigue disponible.'}
                        </Typography>
                      )}
                      <Box
                        sx={{
                          display: 'grid',
                          // Sin scroll interno: un solo scroll (el del diálogo) evita que en
                          // monitores chicos quede oculto «¿No está en la lista?».
                          gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
                          gap: 0,
                          border: 1,
                          borderColor: 'divider',
                          borderRadius: 1,
                          mb: 2,
                        }}
                      >
                        {sangreRows
                          ? sangreRows.map((row, index) => {
                              const renderCell = (
                                item: CatalogItem | null,
                                side: 'left' | 'right'
                              ) => {
                                if (!item) {
                                  return (
                                    <Box
                                      key={`empty-${side}-${index}`}
                                      sx={{
                                        px: 1.25,
                                        py: 0.85,
                                        minHeight: 44,
                                        borderBottom:
                                          index < sangreRows.length - 1 ? 1 : 0,
                                        borderColor: 'divider',
                                        borderLeft: {
                                          sm: side === 'right' ? 1 : 0,
                                        },
                                      }}
                                    />
                                  );
                                }
                                let checked =
                                  item.kind === 'panel'
                                    ? selectedPanelesIds.has(item.id)
                                    : selectedExamenesIds.has(item.id);
                                let itemDisabled = disabled;
                                if (item.kind === 'examen') {
                                  const panelQueCubre =
                                    EXAMENES_CUBIERTOS_POR_PANEL[item.codigo];
                                  if (panelQueCubre) {
                                    const panId = panelIdByCodigo.get(panelQueCubre);
                                    if (panId != null && selectedPanelesIds.has(panId)) {
                                      checked = true;
                                      itemDisabled = true;
                                    }
                                  }
                                }
                                const onToggle =
                                  item.kind === 'panel' ? onTogglePanel : onToggleExamen;
                                return (
                                  <Box
                                    key={`${item.kind}-${item.id}`}
                                    sx={{
                                      px: 1.25,
                                      py: 0.85,
                                      borderBottom:
                                        index < sangreRows.length - 1 ? 1 : 0,
                                      borderColor: 'divider',
                                      borderLeft: {
                                        sm: side === 'right' ? 1 : 0,
                                      },
                                    }}
                                  >
                                    <FormControlLabel
                                      sx={{
                                        alignItems: 'flex-start',
                                        m: 0,
                                        width: '100%',
                                      }}
                                      control={
                                        <Checkbox
                                          size="small"
                                          checked={checked}
                                          disabled={itemDisabled}
                                          onChange={() => onToggle(item.id)}
                                          sx={{ pt: 0.35 }}
                                        />
                                      }
                                      label={
                                        <Typography
                                          variant="body2"
                                          sx={{ lineHeight: 1.4 }}
                                        >
                                          {item.nombre}{' '}
                                          <Typography
                                            component="span"
                                            variant="caption"
                                            color="text.secondary"
                                          >
                                            ({item.codigo})
                                          </Typography>
                                        </Typography>
                                      }
                                    />
                                  </Box>
                                );
                              };
                              return (
                                <React.Fragment key={`sangre-row-${index}`}>
                                  {renderCell(row.left, 'left')}
                                  {renderCell(row.right, 'right')}
                                </React.Fragment>
                              );
                            })
                          : grid.map((item, i) => {
                              let checked =
                                item.kind === 'panel'
                                  ? selectedPanelesIds.has(item.id)
                                  : selectedExamenesIds.has(item.id);
                              let itemDisabled = disabled;
                              if (item.kind === 'examen') {
                                const panelQueCubre =
                                  EXAMENES_CUBIERTOS_POR_PANEL[item.codigo];
                                if (panelQueCubre) {
                                  const panId = panelIdByCodigo.get(panelQueCubre);
                                  if (panId != null && selectedPanelesIds.has(panId)) {
                                    checked = true;
                                    itemDisabled = true;
                                  }
                                }
                              }
                              if (block.materialKey === 'ORINA' && !checked) {
                                const mod = modalidadDeCodigoOrina(item.codigo);
                                if (orinaModalidad === '24h' && mod === 'azar')
                                  itemDisabled = true;
                                if (orinaModalidad === 'azar' && mod === '24h')
                                  itemDisabled = true;
                              }
                              const onToggle =
                                item.kind === 'panel' ? onTogglePanel : onToggleExamen;
                              return (
                                <Box
                                  key={`${item.kind}-${item.id}`}
                                  sx={{
                                    px: 1.25,
                                    py: 0.85,
                                    borderBottom: 1,
                                    borderColor: 'divider',
                                    borderLeft: { sm: i % 2 === 1 ? 1 : 0 },
                                  }}
                                >
                                  <FormControlLabel
                                    sx={{
                                      alignItems: 'flex-start',
                                      m: 0,
                                      width: '100%',
                                    }}
                                    control={
                                      <Checkbox
                                        size="small"
                                        checked={checked}
                                        disabled={itemDisabled}
                                        onChange={() => onToggle(item.id)}
                                        sx={{ pt: 0.35 }}
                                      />
                                    }
                                    label={
                                      <Typography
                                        variant="body2"
                                        sx={{ lineHeight: 1.4 }}
                                      >
                                        {item.nombre}{' '}
                                        <Typography
                                          component="span"
                                          variant="caption"
                                          color="text.secondary"
                                        >
                                          ({item.codigo})
                                        </Typography>
                                      </Typography>
                                    }
                                  />
                                </Box>
                              );
                            })}
                      </Box>
                    </>
                  )}
                  {!soloMicro && (
                    <Box
                      sx={{
                        p: 1.5,
                        borderRadius: 1,
                        border: 1,
                        borderStyle: 'dashed',
                        borderColor: 'primary.light',
                        bgcolor: 'action.hover',
                      }}
                    >
                      <Stack direction="row" spacing={0.75} alignItems="center" sx={{ mb: 0.5 }}>
                        <Search fontSize="small" color="primary" />
                        <Typography variant="body2" fontWeight={700}>
                          ¿No está en la lista? Buscalo y agregalo
                        </Typography>
                      </Stack>
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        display="block"
                        sx={{ mb: 1 }}
                      >
                        {block.materialKey === 'ORINA'
                          ? 'Exámenes o paneles de orina que no están en la grilla frecuente. Cultivos (urocultivo) también aparecen al buscar.'
                          : `Buscá exámenes/paneles de ${matDef?.nombre || 'este material'}. Cultivos (p. ej. hemocultivo) se ofrecen al tipiar el nombre.`}
                      </Typography>
                      <Autocomplete
                        size="small"
                        options={agregarOpts}
                        filterOptions={(opts) => opts}
                        getOptionLabel={(o) =>
                          o.kind === 'micro'
                            ? `Microbiología · ${o.nombre}`
                            : o.kind === 'panel'
                              ? `Panel · ${o.codigo} — ${o.nombre}`
                              : `${o.codigo} — ${o.nombre}`
                        }
                        isOptionEqualToValue={(a, b) =>
                          a.kind === b.kind && a.id === b.id
                        }
                        inputValue={agregarInput[block.id] || ''}
                        onInputChange={(_e, v) =>
                          setAgregarInput((prev) => ({ ...prev, [block.id]: v }))
                        }
                        value={null}
                        disabled={disabled}
                        onChange={(_e, value) => {
                          if (!value) return;
                          if (value.kind === 'micro') {
                            if (matDef) toggleCultivoMaterial(matDef);
                          } else if (value.kind === 'panel') {
                            onTogglePanel(value.id);
                          } else {
                            onToggleExamen(value.id);
                          }
                          setAgregarInput((prev) => ({ ...prev, [block.id]: '' }));
                        }}
                        renderInput={(params) => (
                          <TextField
                            {...params}
                            label="Buscar examen o cultivo"
                            placeholder="Código, nombre o hemocultivo…"
                          />
                        )}
                        noOptionsText={
                          (agregarInput[block.id] || '').trim().length < 1
                            ? 'Escribí para buscar'
                            : 'Sin coincidencias en Lab. Clínico. Los cultivos se marcan en Microbiología (abajo) o tipiá hemocultivo/urocultivo.'
                        }
                      />
                      {chips.length > 0 && (
                        <Stack
                          direction="row"
                          flexWrap="wrap"
                          useFlexGap
                          spacing={0.5}
                          sx={{ mt: 1 }}
                        >
                          {chips.map((item) => (
                            <Chip
                              key={`${item.kind}-${item.id}`}
                              size="small"
                              label={
                                item.kind === 'panel' ? `Panel · ${item.codigo}` : item.codigo
                              }
                              onDelete={
                                disabled
                                  ? undefined
                                  : () =>
                                      item.kind === 'panel'
                                        ? onTogglePanel(item.id)
                                        : onToggleExamen(item.id)
                              }
                            />
                          ))}
                        </Stack>
                      )}
                    </Box>
                  )}
                </Box>

                {showMicroPorMaterial && (
                  <>
                    <Divider />
                    <Box>
                      <Typography variant="subtitle2" fontWeight={700} sx={sectionHeaderSx}>
                        Microbiología — {matDef?.nombre || 'material'}
                      </Typography>
                      {cultivoMat ? (
                        <>
                          {soloMicro && !cultivoChecked ? (
                            <Typography
                              variant="body2"
                              color="warning.main"
                              sx={{ mb: 1 }}
                            >
                              Marcá el cultivo para agregar el hisopo/pedido de microbiología.
                              No se selecciona solo.
                            </Typography>
                          ) : null}
                          <FormControlLabel
                            sx={{ alignItems: 'flex-start', m: 0 }}
                            control={
                              <Checkbox
                                size="small"
                                checked={cultivoChecked}
                                disabled={disabled || !onChangeMicroItems}
                                onChange={() => toggleCultivoMaterial(matDef!)}
                                sx={{ pt: 0.25 }}
                              />
                            }
                            label={
                              <Box>
                                <Typography variant="body2" sx={{ lineHeight: 1.35 }}>
                                  {cultivoMat.nombre}
                                </Typography>
                                <Typography variant="caption" color="text.secondary">
                                  Cultivo de este material
                                  {matDef?.muestra_micro_codigo
                                    ? ` · muestra ${matDef.muestra_micro_codigo}`
                                    : ''}
                                </Typography>
                              </Box>
                            }
                          />
                          {tiposMuestraMicro.length === 0 && (
                            <Typography variant="caption" color="warning.main" display="block" sx={{ mt: 0.5 }}>
                              No hay tipos de muestra de microbiología cargados. Corré
                              seed_materiales_pedido en el backend.
                            </Typography>
                          )}
                        </>
                      ) : matDef?.cultivo_micro_codigo ? (
                        <Typography variant="body2" color="error.main">
                          El material pide el cultivo «{matDef.cultivo_micro_codigo}», pero no
                          está en el catálogo activo. En producción: desplegar backend y correr{' '}
                          <code>seed_materiales_pedido --solo-nuevos</code>.
                        </Typography>
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          Este material no tiene cultivo de microbiología asociado.
                        </Typography>
                      )}
                    </Box>
                  </>
                )}
              </Stack>
            )}
          </Paper>
        );
      })}


      {/* Solo si hay pedido del área; si ya tiene texto se sigue mostrando para poder borrarlo. */}
      {onObservacionesChange && (totalClinico > 0 || observaciones.trim() !== '') && (
        <TextField
          inputProps={{ 'data-testid': 'obs-lab-clinico' }}
          fullWidth
          multiline
          minRows={2}
          label="Observaciones (Lab. Clínico)"
          placeholder="Indicaciones adicionales, diagnóstico, etc."
          value={observaciones}
          onChange={(ev) => onObservacionesChange(ev.target.value)}
          disabled={disabled}
        />
      )}

      {showMicroPorMaterial &&
        onObservacionesMicroChange &&
        (totalMicro > 0 || observacionesMicro.trim() !== '') && (
        <TextField
          inputProps={{ 'data-testid': 'obs-microbiologia' }}
          fullWidth
          multiline
          minRows={2}
          label="Observaciones (Microbiología)"
          value={observacionesMicro}
          onChange={(ev) => onObservacionesMicroChange(ev.target.value)}
          disabled={disabled}
        />
      )}

      <Paper
        elevation={3}
        data-testid="resumen-seleccion"
        sx={{
          position: 'sticky',
          bottom: 0,
          zIndex: 2,
          p: 1.25,
          borderTop: 2,
          borderColor: totalClinico + totalMicro > 0 ? 'primary.main' : 'divider',
        }}
      >
        <Typography variant="body2" fontWeight={700} sx={{ mb: seleccionados.length ? 0.75 : 0 }}>
          {totalClinico === 0 && totalMicro === 0
            ? 'Todavía no marcaste ningún análisis.'
            : `Vas a pedir: ${[
                totalClinico > 0
                  ? `${totalClinico} análisis clínico${totalClinico === 1 ? '' : 's'}`
                  : null,
                totalMicro > 0
                  ? `${totalMicro} cultivo${totalMicro === 1 ? '' : 's'}`
                  : null,
              ]
                .filter(Boolean)
                .join(' · ')}`}
        </Typography>
        {seleccionados.length > 0 && (
          <Stack
            direction="row"
            flexWrap="wrap"
            useFlexGap
            spacing={0.5}
            data-testid="resumen-seleccion-chips"
            sx={{ maxHeight: RESUMEN_SELECCION_CHIPS_MAX_PX, overflowY: 'auto' }}
          >
            {seleccionados.map((item) => (
              <Chip
                key={item.key}
                size="small"
                label={item.label}
                color={item.kind === 'micro' ? 'secondary' : 'default'}
                onDelete={disabled ? undefined : item.onDelete}
              />
            ))}
          </Stack>
        )}
      </Paper>
    </Stack>
  );
}
