/**
 * Rutas del trayecto listado LIMS → detalle → listado (solo UI, sin datos clínicos).
 */

export type ListadoLimsClave = 'ordenes' | 'pendientes';

export const LISTADO_LIMS_PATH: Record<ListadoLimsClave, string> = {
  ordenes: '/laboratorio/ordenes',
  pendientes: '/laboratorio/pendientes',
};

const DETALLE_ORDEN_RE = /^\/laboratorio\/ordenes\/\d+\/?$/;
const DETALLE_MICRO_RE = /^\/laboratorio\/microbiologia\/estudios\/\d+\/?$/;

function sinBarraFinal(pathname: string): string {
  return pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
}

/** Ficha de orden de laboratorio clínico (`/laboratorio/ordenes/:id`). */
export function esRutaDetalleOrdenLims(pathname: string): boolean {
  return DETALLE_ORDEN_RE.test(pathname);
}

/** Detalle abierto con «Ver» desde los listados LIMS (lab clínico o microbiología). */
export function esRutaDetalleDesdeListadoLims(pathname: string): boolean {
  return DETALLE_ORDEN_RE.test(pathname) || DETALLE_MICRO_RE.test(pathname);
}

/** ¿La ruta actual pertenece al trayecto lista → detalle → lista de ese listado? */
export function rutaEnFlujoListadoLims(clave: ListadoLimsClave, pathname: string): boolean {
  return (
    sinBarraFinal(pathname) === LISTADO_LIMS_PATH[clave] ||
    esRutaDetalleDesdeListadoLims(pathname)
  );
}

/**
 * Rutas cuyo contenido necesita que el contenedor del layout no sea contenedor de scroll
 * (para que la franja sticky del paciente funcione). El contenido ancho de esas pantallas
 * tiene su propio scroll horizontal.
 */
export function rutaRequiereContenidoSinScrollX(pathname: string): boolean {
  return esRutaDetalleOrdenLims(pathname);
}
