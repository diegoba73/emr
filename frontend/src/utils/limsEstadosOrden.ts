import type { EstadoSolicitudLims, SolicitudExamenLims } from '../types/lims';

/** Lab/bioquímico pueden intentar agregar (API valida si cabe en tubos tras etiquetas / en curso). */
export function ordenPuedeAgregarExamenes(orden: Pick<
  SolicitudExamenLims,
  'puede_agregar_examenes' | 'orden_abierta' | 'esperando_recepcion'
>): boolean {
  if (typeof orden.puede_agregar_examenes === 'boolean') {
    return orden.puede_agregar_examenes;
  }
  return Boolean(orden.orden_abierta || orden.esperando_recepcion);
}

/** Lab write: quitar exámenes/paneles vacíos en PENDIENTE o en curso. */
export function ordenPuedeQuitarExamenes(orden: Pick<SolicitudExamenLims, 'puede_quitar_examenes' | 'estado'>): boolean {
  if (typeof orden.puede_quitar_examenes === 'boolean') {
    return orden.puede_quitar_examenes;
  }
  return orden.estado !== 'FINALIZADO' && orden.estado !== 'CANCELADO';
}

export const ESTADOS_ORDEN_LIMS: EstadoSolicitudLims[] = [
  'PENDIENTE',
  'EN_PROCESO',
  'INFORMADO_PARCIAL',
  'LISTO_PARA_VALIDAR',
  'FINALIZADO',
  'CANCELADO',
];

export const ESTADO_ORDEN_LABEL: Record<EstadoSolicitudLims, string> = {
  PENDIENTE: 'Pendiente',
  EN_PROCESO: 'En proceso',
  INFORMADO_PARCIAL: 'Informe parcial',
  LISTO_PARA_VALIDAR: 'Listo para validar',
  FINALIZADO: 'Finalizado',
  CANCELADO: 'Cancelado',
};

export function labelEstadoOrdenLims(estado: EstadoSolicitudLims | string): string {
  return ESTADO_ORDEN_LABEL[estado as EstadoSolicitudLims] || estado;
}

/** Orden ya en curso con al menos un tubo aún PENDIENTE_TOMA. */
export type OrdenExtraccionParcialInput = {
  estado: EstadoSolicitudLims | string;
  tubos_pendientes_extraccion?: readonly unknown[] | null;
  extraccion_completa?: boolean | null;
};

export function ordenTieneExtraccionParcial(orden: OrdenExtraccionParcialInput): boolean {
  if (orden.estado !== 'EN_PROCESO') return false;
  const pendientes = orden.tubos_pendientes_extraccion;
  return Array.isArray(pendientes) && pendientes.length > 0;
}

/**
 * Cuatro estados generales de UI (plan remediación LIMS):
 * Pendientes | En proceso | Informe parcial | Finalizado.
 * LISTO_PARA_VALIDAR se muestra como En proceso.
 */
export function labelEstadoOrdenGeneral(estado: EstadoSolicitudLims | string): string {
  switch (estado) {
    case 'PENDIENTE':
      return 'Pendiente';
    case 'EN_PROCESO':
    case 'LISTO_PARA_VALIDAR':
      return 'En proceso';
    case 'INFORMADO_PARCIAL':
      return 'Informe parcial';
    case 'FINALIZADO':
      return 'Finalizado';
    case 'CANCELADO':
      return 'Cancelado';
    default:
      return labelEstadoOrdenLims(estado);
  }
}

/** Color de chip; `enProceso` es un color propio del tema (violeta). */
export type EstadoOrdenChipColor =
  | 'default'
  | 'enProceso'
  | 'success'
  | 'error'
  | 'warning'
  | 'info';

export function estadoOrdenColor(estado: EstadoSolicitudLims): EstadoOrdenChipColor {
  switch (estado) {
    case 'PENDIENTE':
      return 'warning';
    case 'EN_PROCESO':
      return 'enProceso';
    case 'INFORMADO_PARCIAL':
      return 'info';
    case 'LISTO_PARA_VALIDAR':
      return 'warning';
    case 'FINALIZADO':
      return 'success';
    case 'CANCELADO':
      return 'error';
    default:
      return 'default';
  }
}

/** Operadores LIMS: cancelar orden abierta (no FINALIZADO / CANCELADO). */
export function ordenPuedeCancelar(estado: EstadoSolicitudLims): boolean {
  return estado !== 'FINALIZADO' && estado !== 'CANCELADO';
}

export function ordenPuedeCargarResultados(estado: EstadoSolicitudLims): boolean {
  return (
    estado === 'EN_PROCESO' ||
    estado === 'INFORMADO_PARCIAL' ||
    estado === 'LISTO_PARA_VALIDAR'
  );
}

export function ordenPuedeCorregirResultados(estado: EstadoSolicitudLims): boolean {
  // Tras FINALIZADO hace falta desvalidar explícitamente antes de editar.
  return ordenPuedeCargarResultados(estado);
}

/** Bio/admin: reabrir informe validado para corregir y volver a validar. */
export function ordenPuedeDesvalidar(estado: EstadoSolicitudLims): boolean {
  return estado === 'FINALIZADO';
}

/** Estado LISTO_PARA_VALIDAR (resultados completos pendientes de bioquímico). */
export function ordenListaParaValidar(
  estado: EstadoSolicitudLims,
  _resultadosCompletos?: boolean
): boolean {
  return estado === 'LISTO_PARA_VALIDAR';
}

/** Informe entregable: definitivo o parcial liberado. */
export function ordenPuedeEnviarInforme(estado: EstadoSolicitudLims): boolean {
  return estado === 'FINALIZADO' || estado === 'INFORMADO_PARCIAL';
}

export function ordenEsFinalizada(estado: EstadoSolicitudLims): boolean {
  return estado === 'FINALIZADO';
}

export function ordenEsCancelada(estado: EstadoSolicitudLims): boolean {
  return estado === 'CANCELADO';
}

export function ordenEsTerminal(estado: EstadoSolicitudLims): boolean {
  return estado === 'FINALIZADO' || estado === 'CANCELADO';
}
