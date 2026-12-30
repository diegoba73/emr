/**
 * Pedidos / alertas de inventario: agrupación por proveedor, búsqueda y validaciones de UI.
 * La regla de reposición la calcula el backend; acá solo se presenta y se arma el pedido.
 */
import type {
  InventarioProductoReposicion,
  NivelReposicion,
  PedidoCompraLinea,
} from '../../../services/limsApi';
import { matchesSearch, normalizeSearch } from './inventarioSearch';

export const SIN_PROVEEDOR = 'Sin proveedor';

/** Misma clave que el backend: espacios colapsados y sin distinguir mayúsculas. */
export function normalizarProveedor(nombre: string | null | undefined): string {
  return (nombre || '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();
}

export type FiltroReposicion = 'todos' | 'reponer' | 'ok';
export type FiltroTipo = 'todos' | 'reactivos' | 'insumos';

export function filtrarProductosReposicion(
  productos: InventarioProductoReposicion[],
  opciones: { q: string; estado: FiltroReposicion; tipo: FiltroTipo }
): InventarioProductoReposicion[] {
  return productos.filter((p) => {
    if (opciones.tipo === 'reactivos' && p.tipo !== 'REACTIVO') return false;
    if (opciones.tipo === 'insumos' && p.tipo === 'REACTIVO') return false;
    const aReponer = Boolean(p.necesita_reposicion);
    if (opciones.estado === 'reponer' && !aReponer) return false;
    if (opciones.estado === 'ok' && aReponer) return false;
    if (!normalizeSearch(opciones.q)) return true;
    return matchesSearch(opciones.q, p.nombre, p.codigo, p.ref_comercial, p.proveedor);
  });
}

export type GrupoProveedor = {
  clave: string;
  nombre: string;
  productos: InventarioProductoReposicion[];
  aReponer: number;
};

const ordenNivel: Record<NivelReposicion, number> = {
  CRITICO: 0,
  REPONER: 1,
  EN_CURSO: 2,
  AVISO: 3,
  OK: 4,
};

/** Agrupa por proveedor (sin proveedor al final); dentro, lo urgente primero y por nombre. */
export function agruparPorProveedor(productos: InventarioProductoReposicion[]): GrupoProveedor[] {
  const grupos = new Map<string, GrupoProveedor>();
  for (const p of productos) {
    const clave = p.proveedor_clave ?? normalizarProveedor(p.proveedor);
    let g = grupos.get(clave);
    if (!g) {
      g = { clave, nombre: clave ? p.proveedor : SIN_PROVEEDOR, productos: [], aReponer: 0 };
      grupos.set(clave, g);
    }
    g.productos.push(p);
    if (p.cantidad_sugerida > 0) g.aReponer += 1;
  }
  const lista = Array.from(grupos.values());
  for (const g of lista) {
    g.productos.sort(
      (a, b) =>
        ordenNivel[a.nivel || 'OK'] - ordenNivel[b.nivel || 'OK'] ||
        a.nombre.localeCompare(b.nombre, 'es', { sensitivity: 'base' })
    );
  }
  return lista.sort((a, b) => {
    if (!a.clave !== !b.clave) return a.clave ? -1 : 1;
    return a.nombre.localeCompare(b.nombre, 'es', { sensitivity: 'base' });
  });
}

/** Tope de PositiveIntegerField en PostgreSQL (el backend responde 400 si se supera). */
export const MAX_CANTIDAD_PEDIDO = 2147483647;

/** Cantidad de pedido: entero 1..MAX (sin decimales ni signos). Si no, null. */
export function cantidadPedidoValida(valor: string | number | null | undefined): number | null {
  const s = String(valor ?? '').trim();
  if (!/^\d+$/.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) && n >= 1 && n <= MAX_CANTIDAD_PEDIDO ? n : null;
}

/** Días de demora / seguridad: entero 0..365. */
export function diasConfigValidos(valor: string | number | null | undefined): number | null {
  const s = String(valor ?? '').trim();
  if (!/^\d+$/.test(s)) return null;
  const n = Number(s);
  return n >= 0 && n <= 365 ? n : null;
}

export type SeleccionPedido = Record<number, string>;

/** Selección inicial de un proveedor: lo sugerido (> 0). */
export function seleccionSugerida(productos: InventarioProductoReposicion[]): SeleccionPedido {
  const sel: SeleccionPedido = {};
  for (const p of productos) {
    if (p.cantidad_sugerida > 0) sel[p.insumo_id] = String(p.cantidad_sugerida);
  }
  return sel;
}

/** Líneas listas para el POST, o el error a mostrar. */
export function lineasDesdeSeleccion(
  seleccion: SeleccionPedido,
  productos: InventarioProductoReposicion[]
): { lineas: Array<{ insumo: number; cantidad: number }>; error: string | null } {
  const porId = new Map(productos.map((p) => [p.insumo_id, p]));
  const lineas: Array<{ insumo: number; cantidad: number }> = [];
  for (const [id, valor] of Object.entries(seleccion)) {
    const p = porId.get(Number(id));
    if (!p) continue;
    const cantidad = cantidadPedidoValida(valor);
    if (cantidad == null) {
      return {
        lineas: [],
        error: `Cantidad inválida en ${p.nombre}: usá un entero entre 1 y ${MAX_CANTIDAD_PEDIDO}.`,
      };
    }
    lineas.push({ insumo: p.insumo_id, cantidad });
  }
  if (!lineas.length) return { lineas: [], error: 'Elegí al menos un producto.' };
  return { lineas, error: null };
}

/** "Glucosa × 6 caja; Urea × 2 caja": lo que se va a enviar, en el orden elegido. */
export function resumenPedido(
  lineas: Array<{ insumo: number; cantidad: number }>,
  productos: InventarioProductoReposicion[]
): string {
  const porId = new Map(productos.map((p) => [p.insumo_id, p]));
  return lineas
    .map((l) => {
      const p = porId.get(l.insumo);
      return `${p?.nombre ?? `#${l.insumo}`} × ${l.cantidad} ${p?.unidad ?? ''}`.trim();
    })
    .join('; ');
}

export function nuevaClaveIdempotencia(): string {
  const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto;
  if (c?.randomUUID) return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export type RecepcionLinea = { codigo_lote: string; fecha_vencimiento: string };

const TIPOS_CON_VENCIMIENTO = ['REACTIVO', 'MEDIO'];

export function exigeVencimiento(tipo: string): boolean {
  return TIPOS_CON_VENCIMIENTO.includes(tipo);
}

/** Error de la recepción (completa: todas las líneas con lote; vencimiento no pasado). */
export function errorRecepcion(
  lineas: Array<Pick<PedidoCompraLinea, 'id' | 'nombre' | 'tipo'>>,
  datos: Record<number, RecepcionLinea | undefined>,
  hoyIso: string
): string | null {
  for (const l of lineas) {
    const d = datos[l.id];
    if (!d || !d.codigo_lote.trim()) return `Falta el lote de ${l.nombre}.`;
    if (!d.fecha_vencimiento && exigeVencimiento(l.tipo)) return `Falta el vencimiento de ${l.nombre}.`;
    if (d.fecha_vencimiento && d.fecha_vencimiento < hoyIso) {
      return `El lote de ${l.nombre} ya está vencido.`;
    }
  }
  return null;
}

export function semaforo(nivel: NivelReposicion | undefined): {
  color: 'success' | 'warning' | 'error' | 'info';
  label: string;
} {
  if (nivel === 'CRITICO') return { color: 'error', label: 'Crítico' };
  if (nivel === 'REPONER') return { color: 'warning', label: 'Reponer' };
  if (nivel === 'EN_CURSO') return { color: 'info', label: 'En curso' };
  if (nivel === 'AVISO') return { color: 'info', label: 'Vigilar' };
  return { color: 'success', label: 'OK' };
}

const fmt = (n: number) =>
  n.toLocaleString('es-AR', { maximumFractionDigits: 2, minimumFractionDigits: 0 });

/** "4 det./día" o "Sin estimación" si no hay historial. */
export function consumoDiarioDisplay(p: InventarioProductoReposicion): string {
  if (p.consumo_diario == null) return 'Sin estimación';
  const unidad = p.unidad_consumo || p.unidad || 'u';
  return `${fmt(p.consumo_diario)} ${unidad}/día`;
}

function diasEntre(desdeIso: string, hastaIso: string): number | null {
  const a = /^(\d{4})-(\d{2})-(\d{2})/.exec(desdeIso);
  const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(hastaIso);
  if (!a || !b) return null;
  const ms = (m: RegExpExecArray) => Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return Math.round((ms(b) - ms(a)) / 86400000);
}

/** "hoy", "mañana" o "el 05/01" (mismo texto que el backend). */
export function cuandoDisplay(fechaIso: string | null | undefined, hoyIso: string | null | undefined): string | null {
  if (!fechaIso) return null;
  const dias = hoyIso ? diasEntre(hoyIso, fechaIso) : null;
  if (dias === 0) return 'hoy';
  if (dias === 1) return 'mañana';
  const m = /^\d{4}-(\d{2})-(\d{2})/.exec(fechaIso);
  return m ? `el ${m[2]}/${m[1]}` : null;
}

/** Autonomía legible: nunca "0 d"; con la fecha hasta la que alcanza si el backend la informa. */
export function autonomiaDisplay(p: InventarioProductoReposicion): string {
  if (p.consumo_diario == null) return 'Sin estimación';
  if (p.autonomia_dias == null) return 'Sin consumo';
  if (p.autonomia_dias <= 0) return 'Agotado';
  // El backend ya redondea hacia el lado de la decisión (14,05 sin disparo → 14,1).
  const dias =
    p.autonomia_dias < 1
      ? 'Menos de 1 d'
      : `${p.autonomia_dias.toLocaleString('es-AR', { maximumFractionDigits: 1 })} d`;
  const hasta = cuandoDisplay(p.agota_fecha, p.hoy);
  return hasta ? `${dias} · hasta ${hasta}` : dias;
}

/** Próximo vencimiento: "Vence hoy · lote L" o null si no hay fecha. */
export function vencimientoDisplay(p: InventarioProductoReposicion): string | null {
  const cuando = cuandoDisplay(p.proximo_vencimiento, p.hoy);
  if (!cuando) return null;
  return p.proximo_vencimiento_lote
    ? `Vence ${cuando} · lote ${p.proximo_vencimiento_lote}`
    : `Vence ${cuando}`;
}

/** Stock útil: envases y, si descuenta por determinación, las det. disponibles. */
export function stockUtilDisplay(p: InventarioProductoReposicion): string {
  const unidad = p.unidad || 'u';
  const base = `${p.stock_actual} ${unidad}`;
  return p.determinaciones_disponibles != null
    ? `${base} · ${p.determinaciones_disponibles} det.`
    : base;
}
