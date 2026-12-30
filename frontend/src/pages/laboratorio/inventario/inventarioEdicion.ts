/**
 * Edición de reactivos y lotes: PATCH mínimo contra la copia tomada al abrir el formulario.
 *
 * La lista de la pantalla se refresca (filtro de equipo, guardados) mientras se edita y la
 * carga de resultados mueve el stock: comparar contra ella reenviaría valores viejos.
 */
import type { InsumoLab, LoteInsumo } from '../../../services/limsApi';
import { admiteDeterminacionesPorEnvase } from './inventarioReactivosView';

const normUnidad = (u: string | null | undefined) => (u || '').trim().toLowerCase();
const normValor = (v: unknown) => (v === undefined || v === '' ? null : v);
const igual = (a: unknown, b: unknown) => String(normValor(a)) === String(normValor(b));

/** Solo los campos que cambian respecto de la ficha original. */
export function cambiosReactivo<T extends Partial<InsumoLab>>(
  original: InsumoLab,
  body: T
): Partial<T> {
  const out: Partial<T> = {};
  (Object.keys(body) as Array<keyof T>).forEach((k) => {
    if (!igual(body[k], original[k as keyof InsumoLab])) out[k] = body[k];
  });
  return out;
}

/**
 * Det. / envase obligatorio en el alta, al cambiar de verdad la unidad, al borrarlo o
 * si el producto ya lo tenía. Un reactivo previo sin el dato admite otros cambios (REF…).
 */
export function exigeDeterminacionesPorEnvase(
  original: Pick<InsumoLab, 'unidad' | 'determinaciones_por_envase'> | null,
  unidad: string,
  determinaciones: string | number | null | undefined
): boolean {
  if (!admiteDeterminacionesPorEnvase(unidad) || Number(determinaciones) >= 1) return false;
  if (!original) return true;
  return normUnidad(original.unidad) !== normUnidad(unidad) || original.determinaciones_por_envase != null;
}

export type LoteFormValues = {
  producto: string;
  codigo_lote: string;
  cantidad: string;
  determinaciones_usadas: string;
  fecha_vencimiento: string;
};

export type LotePatch = Partial<{
  insumo: number;
  codigo_lote: string;
  cantidad: number;
  determinaciones_usadas: number;
  fecha_vencimiento: string | null;
  cantidad_leida: number;
  determinaciones_usadas_leidas: number;
}>;

/** Entero ≥ 0 tal como se tipeó; null si está vacío, es negativo, fracción o no numérico. */
export function enteroNoNegativo(valor: string | null | undefined): number | null {
  const t = (valor ?? '').trim();
  return /^\d+$/.test(t) ? Number(t) : null;
}

/**
 * Error del formulario de lote, o null si se puede guardar. En el alta la cantidad debe ser
 * mayor que 0; al editar se admite 0 explícito (lote agotado) para corregirlo o cambiar sus
 * datos. Det. usadas, si el campo se muestra, también debe ser un entero ≥ 0.
 */
export function errorFormLote(
  form: LoteFormValues,
  opciones: { edicion: boolean; usadasVisible: boolean }
): string | null {
  if (!form.producto || !form.codigo_lote.trim()) return 'Completá producto y lote';
  const cantidad = enteroNoNegativo(form.cantidad);
  if (cantidad === null) return 'La cantidad debe ser un número entero de envases (0 o más)';
  if (!opciones.edicion && cantidad === 0) return 'Al cargar un lote la cantidad debe ser mayor que 0';
  if (opciones.usadasVisible && enteroNoNegativo(form.determinaciones_usadas) === null) {
    return 'Det. usadas debe ser un número entero (0 o más)';
  }
  return null;
}

/**
 * Aviso antes de cambiar la unidad de conteo de un producto con existencia: la cantidad
 * no se convierte (10 cartuchos pasan a ser 10 de la unidad nueva).
 */
export function avisoCambioUnidad(
  original: Pick<InsumoLab, 'unidad' | 'stock_actual'> | null,
  unidadNueva: string
): string | null {
  if (!original || normUnidad(original.unidad) === normUnidad(unidadNueva)) return null;
  const stock = Number(original.stock_actual) || 0;
  if (stock <= 0) return null;
  return (
    `Cambiar la unidad de “${original.unidad}” a “${unidadNueva.trim()}” no convierte la ` +
    `existencia: los ${stock} ${original.unidad} pasan a contarse como ${stock} ` +
    `${unidadNueva.trim()} (también en lotes inactivos). ¿Continuar?`
  );
}

/** Lotes inactivos con envase abierto: no cuentan en stock pero frenan bajar el rendimiento. */
export function lotesInactivosConEnvaseAbierto(lotes: LoteInsumo[]): LoteInsumo[] {
  return lotes.filter((l) => !l.activo && (l.determinaciones_usadas ?? 0) > 0);
}

/**
 * PATCH mínimo de un lote. Si toca el stock (cantidad o det. usadas) manda lo que se vio al
 * abrir: si hubo consumos entretanto el servidor responde 409 en lugar de pisarlos.
 */
export function cambiosLote(
  original: LoteInsumo,
  form: LoteFormValues,
  determinacionesPorEnvase?: number | null
): LotePatch {
  const out: LotePatch = {};
  const insumo = Number(form.producto);
  if (insumo !== original.insumo) out.insumo = insumo;
  const codigo = form.codigo_lote.trim();
  if (codigo !== original.codigo_lote) out.codigo_lote = codigo;
  const fecha = form.fecha_vencimiento || null;
  if (fecha !== (original.fecha_vencimiento || null)) out.fecha_vencimiento = fecha;
  // Un valor inválido (vacío, fracción, negativo) no se convierte en 0: no se manda
  // (errorFormLote ya lo rechaza antes de guardar).
  const cantidad = enteroNoNegativo(form.cantidad);
  if (cantidad !== null && cantidad !== original.cantidad) out.cantidad = cantidad;
  const usadasOriginal = original.determinaciones_usadas ?? 0;
  const usadas = enteroNoNegativo(form.determinaciones_usadas);
  if (determinacionesPorEnvase && usadas !== null && usadas !== usadasOriginal) {
    out.determinaciones_usadas = usadas;
  }
  if (out.cantidad !== undefined || out.determinaciones_usadas !== undefined) {
    out.cantidad_leida = original.cantidad;
    out.determinaciones_usadas_leidas = usadasOriginal;
  }
  return out;
}

/** 409 al guardar un lote: el stock cambió desde que se abrió la edición. */
export function isStockObsoletoError(e: unknown): boolean {
  return (e as { response?: { status?: number } })?.response?.status === 409;
}

/**
 * Cantidad por resultado de un vínculo. El stock es entero: una fracción se redondea hacia
 * arriba al descontar (0,5 → 1), sin cambiar la receta guardada.
 */
export function consumoPorResultadoDisplay(
  cantidad: string | number,
  unidad: string,
  determinacionesPorEnvase?: number | null
): string {
  const n = Number(cantidad);
  const u = determinacionesPorEnvase ? 'det.' : unidad || 'u';
  if (!(n > 0)) return `${cantidad} ${u}`;
  const efectivo = Math.ceil(n);
  return efectivo === n ? `${n} ${u}` : `${n} ${u} (descuenta ${efectivo})`;
}
