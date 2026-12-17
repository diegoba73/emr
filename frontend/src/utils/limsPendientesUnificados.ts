import type {
  EstadoSolicitudLims,
  EstudioMicrobiologia,
  SolicitudExamenLims,
} from '../types/lims';

export type TipoPedidoPendiente = 'LAB_CLINICO' | 'MICROBIOLOGIA';

export interface PendientePedidoRow {
  key: string;
  tipo: TipoPedidoPendiente;
  id: number;
  numero?: string | null;
  paciente_nombre?: string | null;
  paciente_dni?: string | null;
  medico_display?: string | null;
  origen_solicitud?: string;
  origen_solicitud_display?: string | null;
  procedencia_display?: string | null;
  estado: string;
  /** Estado en términos de Lab. Clínico (en micro, el equivalente). */
  estado_lab: EstadoSolicitudLims;
  estado_obra_social?: string | null;
  monto_debe_abonar?: string | number | null;
  fecha_solicitud?: string | null;
  fecha_programada_toma?: string | null;
  fecha_toma_muestra?: string | null;
  sin_etiquetas: boolean;
  esperando_recepcion: boolean;
  orden_abierta?: boolean;
  pedido_adicional?: boolean;
  puede_agregar_examenes?: boolean;
  puede_quitar_examenes?: boolean;
  tubos_pendientes_extraccion?: SolicitudExamenLims['tubos_pendientes_extraccion'];
  cultivo_nombre?: string | null;
  muestra_nombre?: string | null;
  /** Lab clínico: tipos de muestra (API tipos_muestra_display). */
  tipos_muestra_display?: string | null;
  /** Solo Lab: fila original para TomarMuestra / agregar. */
  labOrden?: SolicitudExamenLims;
  /** IQC Fase 1: ok / falta / na (sin materiales QC). */
  iqcStatus?: 'ok' | 'falta' | 'sin_config' | 'na';
}

export function mapLabToPendiente(r: SolicitudExamenLims): PendientePedidoRow {
  return {
    key: `lab-${r.id}`,
    tipo: 'LAB_CLINICO',
    id: r.id,
    numero: r.numero,
    paciente_nombre: r.paciente_nombre || String(r.paciente),
    paciente_dni: r.paciente_dni,
    medico_display: r.medico_display || r.medico_interno_nombre || null,
    origen_solicitud: r.origen_solicitud,
    origen_solicitud_display: r.origen_solicitud_display,
    procedencia_display: r.procedencia_display,
    estado: r.estado,
    estado_lab: r.estado,
    estado_obra_social: r.estado_obra_social || '',
    monto_debe_abonar: r.monto_debe_abonar ?? null,
    fecha_solicitud: r.fecha_solicitud,
    fecha_programada_toma: r.fecha_programada_toma,
    // Listado: «Extracción» solo con recepción real, no fecha programada ni sola toma.
    fecha_toma_muestra: r.fecha_recepcion_muestra || null,
    sin_etiquetas: Boolean(r.orden_abierta),
    esperando_recepcion: Boolean(r.esperando_recepcion),
    orden_abierta: Boolean(r.orden_abierta),
    pedido_adicional: Boolean(r.pedido_adicional),
    puede_agregar_examenes: Boolean(r.puede_agregar_examenes),
    puede_quitar_examenes: Boolean(r.puede_quitar_examenes),
    tubos_pendientes_extraccion: r.tubos_pendientes_extraccion,
    tipos_muestra_display: r.tipos_muestra_display || null,
    muestra_nombre: r.tipos_muestra_display || null,
    labOrden: r,
  };
}

type MicroEstadoInput = Pick<
  EstudioMicrobiologia,
  'estado' | 'tiene_informe_preliminar' | 'tiene_informe_final'
>;

/**
 * Estado de Lab. Clínico que corresponde a un estudio de microbiología.
 * Única fuente para el chip del listado, el filtro de estado y los contadores.
 */
export function estadoLabEquivalenteMicro(e: MicroEstadoInput): EstadoSolicitudLims {
  switch (e.estado) {
    case 'PENDIENTE':
    case 'LISTO_PARA_VALIDAR':
    case 'CANCELADO':
      return e.estado;
    case 'VALIDADO':
    case 'INFORMADO':
      return 'FINALIZADO';
    default:
      return e.tiene_informe_preliminar && !e.tiene_informe_final
        ? 'INFORMADO_PARCIAL'
        : 'EN_PROCESO';
  }
}

/** «En proceso» agrupa también lo listo para validar en micro (DOC_FLUJOS_LIMS). */
export function microCoincideFiltroLab(e: MicroEstadoInput, estadoLab: string): boolean {
  const filtro = (estadoLab || '').trim();
  if (!filtro) return true;
  const equivalente = estadoLabEquivalenteMicro(e);
  if (filtro === 'EN_PROCESO' && equivalente === 'LISTO_PARA_VALIDAR') return true;
  return equivalente === filtro;
}

const MICRO_ETAPAS_EN_CURSO = [
  'RECIBIDO',
  'SEMBRADO',
  'LECTURA_PRELIMINAR',
  'IDENTIFICACION',
  'ANTIBIOGRAMA',
];

/**
 * Estados técnicos de micro a pedir a la API para un filtro de Lab. Clínico.
 * «Informe parcial» no es un estado de micro (depende del preliminar emitido):
 * el resultado siempre se completa con `microCoincideFiltroLab`.
 */
export function estadosMicroDesdeFiltroLab(estadoLab: string): string[] | null {
  const estado = (estadoLab || '').trim();
  if (!estado) return null;
  if (estado === 'FINALIZADO') return ['VALIDADO', 'INFORMADO'];
  if (estado === 'INFORMADO_PARCIAL') return [...MICRO_ETAPAS_EN_CURSO];
  if (estado === 'EN_PROCESO') return [...MICRO_ETAPAS_EN_CURSO, 'LISTO_PARA_VALIDAR'];
  return [estado];
}

/** Solo por número de protocolo (ascendente: primero → último). Sin desempates. */
export function sortPedidosPorNumero<T extends { numero?: string | null }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => {
    const na = (a.numero || '').trim();
    const nb = (b.numero || '').trim();
    if (!na && !nb) return 0;
    if (!na) return 1;
    if (!nb) return -1;
    return na.localeCompare(nb, 'es', { numeric: true, sensitivity: 'base' });
  });
}

/** @deprecated Usar sortPedidosPorNumero (ahora ascendente). */
export const sortPedidosMasRecientesPrimero = sortPedidosPorNumero;

export function mapMicroToPendiente(e: EstudioMicrobiologia): PendientePedidoRow {
  return {
    key: `micro-${e.id}`,
    tipo: 'MICROBIOLOGIA',
    id: e.id,
    numero: e.numero,
    paciente_nombre: e.paciente_nombre || String(e.paciente),
    paciente_dni: e.paciente_dni,
    medico_display: e.medico_display || e.medico_externo_nombre || null,
    origen_solicitud: e.origen_solicitud,
    origen_solicitud_display: e.origen_solicitud_display,
    procedencia_display: e.procedencia_display,
    estado: e.estado,
    estado_lab: estadoLabEquivalenteMicro(e),
    estado_obra_social: e.estado_obra_social || '',
    monto_debe_abonar: e.monto_debe_abonar ?? null,
    fecha_solicitud: e.created_at,
    fecha_programada_toma: e.fecha_programada_toma,
    // Extracción = recepción real (PENDIENTE → RECIBIDO). Nunca created_at ni programada.
    fecha_toma_muestra:
      e.estado !== 'PENDIENTE' && e.fecha_inicio ? e.fecha_inicio : null,
    sin_etiquetas: Boolean(e.sin_etiquetas ?? (e.estado === 'PENDIENTE' && !e.etiquetas_impresas_at)),
    esperando_recepcion: Boolean(
      e.esperando_recepcion ?? (e.estado === 'PENDIENTE' && e.etiquetas_impresas_at)
    ),
    cultivo_nombre: e.tipo_cultivo_nombre || e.tipo_estudio,
    muestra_nombre: e.tipo_muestra_micro_nombre || e.muestra_tipo_nombre,
  };
}
