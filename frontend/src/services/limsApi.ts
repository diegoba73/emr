import { AxiosError } from 'axios';
import { apiClient } from './apiClient';
import { triggerBlobDownload } from './estudiosComplementariosApi';
import {
  assertValidSolicitudId,
  informeLimsPdfFilename,
  printPdfBlob,
} from '../utils/limsDownload';
import type {
  AnalisisLongitudinalOrden,
  CargarResultadoPayload,
  HistorialAnalitosOrdenLims,
  LimsPanelExamen,
  LimsTipoContenedor,
  LimsTipoExamen,
  TipoExamenLimsWriteBody,
  LimsTipoMuestra,
  MaterialPedidoLims,
  MuestraTransaccional,
  MuestraLookupLims,
  Paginated,
  OrigenSolicitudLims,
  EnviarInformeOrdenResponse,
  ResultadoExamenLims,
  SolicitudExamenLims,
  UltimosResultadosPacienteLims,
  EnsayosRecientesInternacionLims,
} from '../types/lims';
import type { TuboOrdenPreview } from '../utils/limsTubosOrden';

const LAB = '/lab';

/** Extrae mensaje legible de respuestas DRF (400/403/…). Sin registrar datos sensibles. */
export function formatDrfError(error: unknown): string {
  if (!error || typeof error !== 'object') return 'Error desconocido';
  const ax = error as AxiosError<{ detail?: string; error?: string; message?: string } | Record<string, unknown>>;
  const status = ax.response?.status;
  const data = ax.response?.data;
  if (data && typeof data === 'object') {
    const o = data as Record<string, unknown>;
    if (typeof o.detail === 'string') return o.detail;
    if (typeof o.error === 'string') return o.error;
    if (typeof o.message === 'string') return o.message;
    const parts: string[] = [];
    for (const [k, v] of Object.entries(o)) {
      if (k === 'detail' || k === 'error') continue;
      if (Array.isArray(v)) parts.push(`${k}: ${v.join(' ')}`);
      else if (typeof v === 'string') parts.push(`${k}: ${v}`);
    }
    if (parts.length) return parts.join(' · ');
  }
  if (status === 403) {
    return 'No tenés permiso para esta acción (revisá el rol o pedí a laboratorio).';
  }
  if (ax.message) return ax.message;
  return status ? `Error HTTP ${status}` : 'Error de red o servidor';
}

/** Mensajes HTTP LIMS sin exponer cuerpo de respuesta (B2-C). */
export function formatLimsHttpError(error: unknown, context?: 'cargar_resultados'): string {
  const ax = error as AxiosError;
  const status = ax.response?.status;
  if (status === 403) {
    return context === 'cargar_resultados'
      ? 'No tenés permisos para cargar resultados.'
      : 'No tenés permisos para esta operación.';
  }
  if (status === 404) {
    return 'No se encontró la solicitud o no tenés acceso.';
  }
  if (status === 500) {
    return 'Error interno del servidor. Intente más tarde.';
  }
  return formatDrfError(error);
}

function pathFromDrfNext(nextUrl: string): string {
  const base = apiClient.defaults.baseURL || '';
  try {
    // Producción usa /api: URL requiere una base absoluta incluso si next lo es.
    const absoluteBase = new URL(base || '/api', window.location.origin);
    const u = new URL(nextUrl, absoluteBase);
    const p = u.pathname + u.search;
    return p.startsWith('/api/') ? p.slice(4) : p.startsWith('/') ? p : `/${p}`;
  } catch {
    return nextUrl.startsWith('/api') ? nextUrl.replace(/^\/api/, '') : nextUrl;
  }
}

export async function getPaginatedAll<T>(
  initialPath: string,
  params?: Record<string, string | number | undefined>,
  options?: { maxPages?: number; signal?: AbortSignal }
): Promise<T[]> {
  const qs = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== '') qs.append(k, String(v));
    }
  }
  const q = qs.toString();
  let path: string | null = `${initialPath}${q ? `?${q}` : ''}`;
  const out: T[] = [];
  const seen = new Set<string>();
  const maxPages = options?.maxPages ?? 8;
  const signal = options?.signal;
  while (path && seen.size < maxPages) {
    if (signal?.aborted) break;
    if (seen.has(path)) break;
    seen.add(path);
    let res;
    try {
      res = await apiClient.get<Paginated<T> | T[]>(path, { signal });
    } catch (err) {
      if (signal?.aborted) throw err;
      if (out.length) break;
      throw err;
    }
    const body = res.data;
    if (Array.isArray(body)) {
      out.push(...body);
      break;
    }
    if (body?.results) out.push(...body.results);
    const next = body?.next;
    if (!next) break;
    try {
      path = pathFromDrfNext(next);
    } catch {
      break;
    }
  }
  return out;
}

// --- Solicitudes LIMS ---

export type ListSolicitudesParams = {
  estado?: string;
  numero?: string;
  paciente?: number;
  search?: string;
  /** Órdenes que incluyen este ensayo (suelto, en panel o con fila de resultado). */
  tipo_examen?: number;
  /** Órdenes que incluyen este panel. */
  panel?: number;
  /** YYYY-MM-DD — fecha de creación de la orden. */
  fecha?: string;
  /** YYYY-MM-DD — inicio de rango (fecha_solicitud inclusive). */
  fecha_desde?: string;
  /** YYYY-MM-DD — fin de rango (fecha_solicitud inclusive). */
  fecha_hasta?: string;
  /** YYYY-MM-DD — día en que se tomó la muestra (bandeja diaria de laboratorio). */
  fecha_muestra?: string;
  /** YYYY-MM-DD — día programado de extracción. */
  fecha_programada_toma?: string;
  /** hoy = extracciones de hoy o vencidas; programadas = futuras. */
  vista_extraccion?: 'hoy' | 'programadas';
  /** trabajo = EN_PROCESO…; abiertas = todo excepto FINALIZADO/CANCELADO. */
  cola?: 'trabajo' | 'abiertas';
  /** Restringe a protocolos LAB-{anio}-… */
  anio?: number;
};

export async function listSolicitudesExamen(
  params?: ListSolicitudesParams,
  signal?: AbortSignal
): Promise<SolicitudExamenLims[]> {
  return getPaginatedAll<SolicitudExamenLims>(
    `${LAB}/solicitudes/`,
    {
      ...params,
      page_size: 100,
    },
    { maxPages: params?.numero ? 1 : 20, signal }
  );
}

/** Count paginado (page_size=1) sin traer el listado completo. */
export async function countSolicitudesExamen(
  params?: ListSolicitudesParams,
  signal?: AbortSignal
): Promise<number> {
  const { data } = await apiClient.get<Paginated<SolicitudExamenLims> | SolicitudExamenLims[]>(
    `${LAB}/solicitudes/`,
    {
      params: { ...params, page_size: 1 },
      signal,
    }
  );
  if (Array.isArray(data)) return data.length;
  return typeof data?.count === 'number' ? data.count : (data?.results?.length ?? 0);
}

export async function getSolicitudExamen(id: number): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.get<SolicitudExamenLims>(`${LAB}/solicitudes/${id}/`);
  return data;
}

export async function patchSolicitudExamenLims(
  id: number,
  body: {
    paciente_id?: number;
    medico_id?: number | null;
    medico_externo_nombre?: string;
    origen_solicitud?: string;
    fecha_programada_toma?: string;
    fecha_entrega_prometida?: string | null;
    observaciones?: string;
    obra_social?: string;
    numero_afiliado?: string;
    afiliacion_id?: number | null;
  }
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.patch<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/`,
    body
  );
  return data;
}

export interface CambioPacienteOrdenResultado {
  solicitud_id: number;
  paciente_anterior_id: number;
  paciente_nuevo_id: number;
  muestras_actualizadas: number;
  estudios_micro_actualizados: number;
  reimprimir_etiquetas: boolean;
  orden: SolicitudExamenLims;
}

/** Pasa orden + tubos + micro a otro paciente (orden cargada al paciente equivocado). */
export async function postCambiarPacienteOrden(
  id: number,
  pacienteId: number,
  motivo = ''
): Promise<CambioPacienteOrdenResultado> {
  const { data } = await apiClient.post<CambioPacienteOrdenResultado>(
    `${LAB}/solicitudes/${id}/cambiar-paciente/`,
    { paciente_id: pacienteId, motivo }
  );
  return data;
}

/** Motivos de bloqueo (409) armados por el backend para cambiar paciente; sin datos crudos. */
export function bloqueosCambioPaciente(error: unknown): string[] {
  const resp = (error as { response?: { status?: number; data?: { bloqueos?: unknown } } })?.response;
  if (resp?.status === 409 && Array.isArray(resp.data?.bloqueos)) {
    return (resp.data!.bloqueos as unknown[]).filter((b): b is string => typeof b === 'string');
  }
  return [];
}

export async function patchEstadoObraSocialSolicitud(
  id: number,
  estado_obra_social: string,
  monto_debe_abonar: number | null = null
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.patch<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/estado-obra-social/`,
    { estado_obra_social, monto_debe_abonar }
  );
  return data;
}

export async function postTomarMuestraOrden(
  id: number,
  body: {
    muestras?: Array<{
      tipo_muestra_id: number;
      tipo_contenedor_id?: number | null;
      observaciones?: string;
    }>;
  } = {}
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.post<SolicitudExamenLims>(`${LAB}/solicitudes/${id}/tomar-muestra/`, body);
  return data;
}

export async function getTubosPreviewOrden(solicitudId: number): Promise<TuboOrdenPreview[]> {
  const { data } = await apiClient.get<{ tubos: TuboOrdenPreview[] }>(
    `${LAB}/solicitudes/${solicitudId}/tubos-preview/`
  );
  return data.tubos || [];
}

/** Talla para FGe CKiD U25 (cm por defecto). Recalcula derivados en el backend. */
export async function postTallaFge(
  id: number,
  body: {
    talla: number | string;
    unidad?: 'cm' | 'm';
    talla_fecha?: string;
    confirmar_sugerencia?: boolean;
    fuente?: 'LAB' | 'SIGNOS_VITALES';
  }
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.post<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/talla-fge/`,
    body
  );
  return data;
}

export async function postCargarResultados(
  id: number,
  resultados: CargarResultadoPayload[],
  options?: { observaciones?: string; informar_parcial?: boolean; orden_grupos_informe?: string[] }
): Promise<SolicitudExamenLims> {
  const body: {
    resultados: CargarResultadoPayload[];
    observaciones?: string;
    informar_parcial?: boolean;
    orden_grupos_informe?: string[];
  } = { resultados };
  if (options?.observaciones !== undefined) {
    body.observaciones = options.observaciones;
  }
  if (options?.informar_parcial) {
    body.informar_parcial = true;
  }
  if (options?.orden_grupos_informe !== undefined) {
    body.orden_grupos_informe = options.orden_grupos_informe;
  }
  const { data } = await apiClient.post<SolicitudExamenLims>(`${LAB}/solicitudes/${id}/cargar-resultados/`, body);
  return data;
}

export async function patchOrdenInformeOrden(
  id: number,
  orden_grupos_informe: string[]
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.patch<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/orden-informe/`,
    { orden_grupos_informe }
  );
  return data;
}

export async function getAnalisisLongitudinal(id: number): Promise<AnalisisLongitudinalOrden> {
  const { data } = await apiClient.get<AnalisisLongitudinalOrden>(
    `${LAB}/solicitudes/${id}/analisis-longitudinal/`
  );
  return data;
}

/** Últimos N valores previos por analito. Default n=10, máx. 50 en backend. */
export async function getHistorialAnalitos(
  id: number,
  n = 10
): Promise<HistorialAnalitosOrdenLims> {
  const { data } = await apiClient.get<HistorialAnalitosOrdenLims>(
    `${LAB}/solicitudes/${id}/historial-analitos/`,
    { params: { n } }
  );
  return data;
}

/** Últimos valores informados del paciente (ventana días, orden tipo informe). */
export async function getUltimosResultadosPaciente(
  pacienteId: number,
  options?: { dias?: number; limit?: number; fechaHasta?: string }
): Promise<UltimosResultadosPacienteLims> {
  const dias = options?.dias ?? 7;
  const limit = options?.limit ?? 200;
  const { data } = await apiClient.get<UltimosResultadosPacienteLims>(
    `${LAB}/pacientes/${pacienteId}/ultimos-resultados/`,
    {
      params: {
        dias,
        limit,
        ...(options?.fechaHasta ? { fecha_hasta: options.fechaHasta } : {}),
      },
    }
  );
  return data;
}

/**
 * Ensayos pedidos en internación en [fechaHasta - dias, fechaHasta]
 * (incluye el mismo día del pedido en curso).
 */
export async function getEnsayosRecientesInternacion(
  pacienteId: number,
  dias = 7,
  fechaHasta?: string
): Promise<EnsayosRecientesInternacionLims> {
  const { data } = await apiClient.get<EnsayosRecientesInternacionLims>(
    `${LAB}/pacientes/${pacienteId}/ensayos-recientes-internacion/`,
    {
      params: {
        dias,
        ...(fechaHasta ? { fecha_hasta: fechaHasta } : {}),
      },
    }
  );
  return data;
}

export interface SugerirConclusionHemogramaResponse {
  texto: string;
  fuente: 'reglas' | 'medgemma' | string;
  marcado_sugerencia?: boolean;
  detalle?: Record<string, string>;
  modelo?: string;
  vacio?: boolean;
}

/** Borrador de conclusión de hemograma (reglas y/o MedGemma). No persiste. */
export async function postSugerirConclusionHemograma(
  id: number,
  options?: {
    prefer_medgemma?: boolean;
    /** Valores tipeados en pantalla (codigo → valor numérico/informe). */
    valores_borrador?: Record<string, string | number>;
  }
): Promise<SugerirConclusionHemogramaResponse> {
  const body: {
    prefer_medgemma?: boolean;
    valores_borrador?: Record<string, string | number>;
  } = {};
  if (options?.prefer_medgemma !== undefined) {
    body.prefer_medgemma = options.prefer_medgemma;
  }
  if (options?.valores_borrador && Object.keys(options.valores_borrador).length > 0) {
    body.valores_borrador = options.valores_borrador;
  }
  const { data } = await apiClient.post<SugerirConclusionHemogramaResponse>(
    `${LAB}/solicitudes/${id}/sugerir-conclusion-hemograma/`,
    body
  );
  return data;
}

export interface SugerirInterpretacionResponse {
  texto: string;
  fuente: 'reglas' | 'medgemma' | string;
  marcado_sugerencia?: boolean;
  modelo?: string;
  vacio?: boolean;
  total_analizados?: number;
  total_cambios_significativos?: number;
}

/** Sugerencia de interpretación de la orden (reglas y/o MedGemma). No persiste en HC. */
export async function postSugerirInterpretacion(
  id: number,
  options?: { prefer_medgemma?: boolean }
): Promise<SugerirInterpretacionResponse> {
  const body: { prefer_medgemma?: boolean } = {};
  if (options?.prefer_medgemma !== undefined) {
    body.prefer_medgemma = options.prefer_medgemma;
  }
  const { data } = await apiClient.post<SugerirInterpretacionResponse>(
    `${LAB}/solicitudes/${id}/sugerir-interpretacion/`,
    body
  );
  return data;
}

export interface AnalyticsAnalitoRow {
  codigo: string;
  nombre: string;
  n: number;
  n_labwin: number;
  n_nativo: number;
  pct_fuera_rango: number;
  pct_critico: number;
  n_numericos: number;
  mediana: string | null;
  p25: string | null;
  p75: string | null;
  histograma?: { desde: string; hasta: string; n: number }[];
}

export interface AnalyticsAnalitosResponse {
  desde: string | null;
  hasta: string;
  codigo_filtro: string | null;
  total_resultados: number;
  analitos: AnalyticsAnalitoRow[];
  marcado_agregado?: boolean;
  sin_phi?: boolean;
}

/** Agregados poblacionales por analito (sin PHI). Default hasta=2026-09-29. */
export async function getAnalyticsAnalitos(params?: {
  desde?: string;
  hasta?: string;
  codigo?: string;
  histograma?: boolean;
}): Promise<AnalyticsAnalitosResponse> {
  const { data } = await apiClient.get<AnalyticsAnalitosResponse>(`${LAB}/analytics/analitos/`, {
    params: {
      desde: params?.desde,
      hasta: params?.hasta,
      codigo: params?.codigo,
      histograma: params?.histograma === false ? 'false' : undefined,
    },
  });
  return data;
}

export type EstadisticasGranularidad = 'dia' | 'mes' | 'anio';

export interface EstadisticasFiltros {
  desde?: string;
  hasta?: string;
  granularidad?: EstadisticasGranularidad;
  estado?: string;
  origen?: string;
  obra_social?: string;
  codigo?: string;
  dimension?: string;
}

export interface EstadisticasResumen {
  desde: string;
  hasta: string;
  total_ordenes: number;
  total_examenes: number;
  por_estado: { estado: string; cantidad: number; porcentaje: number }[];
  top_examenes: { codigo: string; nombre: string; cantidad: number; porcentaje: number }[];
  top_obras_sociales: { obra_social: string; cantidad: number; porcentaje: number }[];
}

export interface EstadisticasSeries {
  desde: string;
  hasta: string;
  granularidad: EstadisticasGranularidad;
  puntos: { periodo: string; ordenes: number; examenes: number }[];
}

export interface EstadisticasTabla<T> {
  desde: string;
  hasta: string;
  total: number;
  items: T[];
}

function estadisticasParams(params?: EstadisticasFiltros) {
  return {
    desde: params?.desde,
    hasta: params?.hasta,
    granularidad: params?.granularidad,
    estado: params?.estado || undefined,
    origen: params?.origen || undefined,
    obra_social: params?.obra_social || undefined,
    codigo: params?.codigo || undefined,
    dimension: params?.dimension || undefined,
  };
}

export async function getEstadisticasResumen(
  params?: EstadisticasFiltros
): Promise<EstadisticasResumen> {
  const { data } = await apiClient.get<EstadisticasResumen>(`${LAB}/estadisticas/resumen/`, {
    params: estadisticasParams(params),
  });
  return data;
}

export async function getEstadisticasSeries(
  params?: EstadisticasFiltros
): Promise<EstadisticasSeries> {
  const { data } = await apiClient.get<EstadisticasSeries>(`${LAB}/estadisticas/series/`, {
    params: estadisticasParams(params),
  });
  return data;
}

export async function getEstadisticasPorExamen(
  params?: EstadisticasFiltros
): Promise<EstadisticasTabla<{ codigo: string; nombre: string; cantidad: number; porcentaje: number }>> {
  const { data } = await apiClient.get(`${LAB}/estadisticas/por-examen/`, {
    params: estadisticasParams(params),
  });
  return data;
}

export async function getEstadisticasPorObraSocial(
  params?: EstadisticasFiltros
): Promise<EstadisticasTabla<{ obra_social: string; cantidad: number; porcentaje: number }>> {
  const { data } = await apiClient.get(`${LAB}/estadisticas/por-obra-social/`, {
    params: estadisticasParams(params),
  });
  return data;
}

export async function getEstadisticasPorOrigen(
  params?: EstadisticasFiltros
): Promise<
  EstadisticasTabla<{ origen: string; label: string; cantidad: number; porcentaje: number }>
> {
  const { data } = await apiClient.get(`${LAB}/estadisticas/por-origen/`, {
    params: estadisticasParams(params),
  });
  return data;
}

export async function getEstadisticasPorEstado(
  params?: EstadisticasFiltros
): Promise<EstadisticasTabla<{ estado: string; cantidad: number; porcentaje: number }>> {
  const { data } = await apiClient.get(`${LAB}/estadisticas/por-estado/`, {
    params: estadisticasParams(params),
  });
  return data;
}

/** Descarga CSV de agregados (sin PHI). */
export async function downloadEstadisticasCsv(params?: EstadisticasFiltros): Promise<void> {
  const { data } = await apiClient.get(`${LAB}/estadisticas/export.csv`, {
    params: estadisticasParams(params),
    responseType: 'blob',
  });
  const blob = data instanceof Blob ? data : new Blob([data], { type: 'text/csv' });
  const dim = params?.dimension || 'examen';
  triggerBlobDownload(
    blob,
    `estadisticas_lims_${dim}_${params?.desde || 'desde'}_${params?.hasta || 'hasta'}.csv`
  );
}

export type FiltrosAvanzadosModo = 'all' | 'any';

export interface FiltrosAvanzadosPreview {
  modo: FiltrosAvanzadosModo | string;
  codigos: string[];
  obligatorios?: string[];
  examenes: { codigo: string; nombre: string; obligatorio?: boolean }[];
  desde: string | null;
  hasta: string | null;
  pacientes: number;
  marcado_estudio?: boolean;
}

export interface FiltrosAvanzadosBody {
  codigos: string[];
  modo: FiltrosAvanzadosModo;
  obligatorios?: string[];
  desde?: string;
  hasta?: string;
}

export async function postFiltrosAvanzadosPreview(
  body: FiltrosAvanzadosBody
): Promise<FiltrosAvanzadosPreview> {
  const { data } = await apiClient.post<FiltrosAvanzadosPreview>(
    `${LAB}/filtros-avanzados/preview/`,
    body
  );
  return data;
}

export async function downloadFiltrosAvanzadosExcel(body: FiltrosAvanzadosBody): Promise<void> {
  const { data } = await apiClient.post(`${LAB}/filtros-avanzados/excel/`, body, {
    responseType: 'blob',
  });
  const blob = data instanceof Blob ? data : new Blob([data]);
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
  await triggerBlobDownload(blob, `filtros_avanzados_${stamp}.xlsx`);
}

/** Catálogo tipos examen indexado por id (carga de resultados B2-C). */
export async function getTiposExamenMap(): Promise<Map<number, LimsTipoExamen>> {
  const list = await listTiposExamenLims({ activo: true });
  return new Map(list.map((t) => [t.id, t]));
}

type EstadoInformeEnviable = 'INFORMADO_PARCIAL' | 'FINALIZADO';

export async function postEnviarInformeOrden(
  id: number,
  body: {
    estado_esperado?: EstadoInformeEnviable;
    email?: boolean;
    whatsapp?: boolean;
    email_medico?: boolean;
    whatsapp_medico?: boolean;
  }
): Promise<EnviarInformeOrdenResponse> {
  const { data } = await apiClient.post<EnviarInformeOrdenResponse>(
    `${LAB}/solicitudes/${id}/enviar-informe/`,
    body,
    { timeout: 45_000 }
  );
  return data;
}

/** Validar y liberar informe (bioquímico / admin). Bloquea resultados. */
export async function postValidarSolicitud(
  id: number,
  options?: {
    confirmar_criticos?: boolean;
    confirmar_qc_override?: boolean;
    motivo_qc_override?: string;
  }
): Promise<SolicitudExamenLims> {
  const body: {
    confirmar_criticos?: boolean;
    confirmar_qc_override?: boolean;
    motivo_qc_override?: string;
  } = {};
  if (options?.confirmar_criticos) {
    body.confirmar_criticos = true;
  }
  if (options?.confirmar_qc_override) {
    body.confirmar_qc_override = true;
  }
  if (options?.motivo_qc_override) {
    body.motivo_qc_override = options.motivo_qc_override;
  }
  const { data } = await apiClient.post<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/validar/`,
    body
  );
  return data;
}

/** Reabre FINALIZADO → Listo para validar (bioquímico / admin). Exige motivo. */
export async function postDesvalidarSolicitud(
  id: number,
  motivo: string
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.post<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/desvalidar/`,
    { motivo }
  );
  return data;
}

/** Cancela una orden abierta (operadores LIMS). Exige motivo. */
export async function postCancelarSolicitud(
  id: number,
  motivo: string
): Promise<SolicitudExamenLims> {
  const { data } = await apiClient.post<SolicitudExamenLims>(
    `${LAB}/solicitudes/${id}/cancelar/`,
    { motivo }
  );
  return data;
}

/** @deprecated Usar postValidarSolicitud */
export async function postFinalizarOrden(
  id: number,
  options?: { confirmar_criticos?: boolean }
): Promise<SolicitudExamenLims> {
  return postValidarSolicitud(id, options);
}

/** @deprecated Usar postValidarSolicitud */
export async function postValidarOrden(
  id: number,
  options?: { confirmar_criticos?: boolean }
): Promise<SolicitudExamenLims> {
  return postValidarSolicitud(id, options);
}

export interface CreateSolicitudExamenLimsPayload {
  paciente_id: number;
  medico_id?: number;
  medico_externo_nombre?: string;
  consulta_hc_id?: number;
  origen_solicitud?: OrigenSolicitudLims;
  examenes_ids?: number[];
  paneles_ids?: number[];
  observaciones?: string;
  /** YYYY-MM-DD — obligatorio. Día de la extracción. */
  fecha_programada_toma: string;
  /** 2ª orden mismo día: solo ensayos ya informados de un INFORMADO_PARCIAL. */
  repeticion_control?: boolean;
  /** Código material (SANGRE, ORINA…). Obligatorio en altas lab. */
  material_pedido?: string;
  /**
   * Omite merge a orden abierta. No salta anti-dup material+fecha.
   * Preferir createPedidoCompletoLims para pedidos médicos.
   */
  forzar_nueva_orden?: boolean;
  /** Snapshot OS del pedido (y upsert afiliación paciente). */
  obra_social?: string;
  numero_afiliado?: string;
  afiliacion_id?: number | null;
}

export type PedidoCompletoItem = {
  tipo: 'LAB_CLINICO' | 'MICROBIOLOGIA';
  id: number;
};

export interface CreatePedidoCompletoLimsPayload {
  paciente_id: number;
  medico_id?: number | null;
  medico_externo_nombre?: string;
  consulta_hc_id?: number;
  origen_solicitud?: OrigenSolicitudLims;
  fecha_programada_toma: string;
  observaciones?: string;
  observaciones_micro?: string;
  obra_social?: string;
  numero_afiliado?: string;
  afiliacion_id?: number | null;
  solicitudes_lab?: Array<{
    material_pedido: string;
    examenes_ids?: number[];
    paneles_ids?: number[];
    observaciones?: string;
    /** Ambulatorio unificado: SANGRE/ORINA/MATERIA_FECAL en una orden. */
    materiales_unificados?: string[];
  }>;
  estudios_micro?: Array<{
    material_pedido: string;
    tipo_cultivo_id: number;
    tipo_muestra_micro_id: number;
    observaciones?: string;
  }>;
}

export interface CreatePedidoCompletoLimsResult {
  pedidos: PedidoCompletoItem[];
  solicitudes_ids: number[];
  estudios_micro_ids: number[];
  fecha_programada_toma: string;
}

/** Confirmación atómica multi-material (único camino médico). */
export async function createPedidoCompletoLims(
  body: CreatePedidoCompletoLimsPayload,
  options?: { idempotencyKey?: string }
): Promise<CreatePedidoCompletoLimsResult> {
  const headers: Record<string, string> = {};
  if (options?.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey;
  }
  const { data } = await apiClient.post<CreatePedidoCompletoLimsResult>(
    `${LAB}/pedidos-completos/`,
    body,
    { headers }
  );
  return data;
}

export async function createSolicitudExamenLims(
  body: CreateSolicitudExamenLimsPayload
): Promise<SolicitudExamenLims & { merged?: boolean }> {
  const { data } = await apiClient.post<SolicitudExamenLims & { merged?: boolean }>(
    `${LAB}/solicitudes/`,
    body
  );
  return data;
}

export async function getOrdenAbiertaPaciente(
  pacienteId: number,
  fechaProgramadaToma?: string,
  materialPedido?: string
): Promise<{
  id: number;
  numero: string | null;
  fecha_solicitud: string;
  fecha_programada_toma?: string;
  estado: string;
  material_pedido?: string;
} | null> {
  const { data } = await apiClient.get<{
    id: number;
    numero: string | null;
    fecha_solicitud: string;
    fecha_programada_toma?: string;
    estado: string;
    material_pedido?: string;
  } | null>(`${LAB}/solicitudes/orden-abierta/`, {
    params: {
      paciente_id: pacienteId,
      fecha_programada_toma: fechaProgramadaToma,
      ...(materialPedido
        ? { material_pedido: materialPedido.toUpperCase() }
        : {}),
    },
  });
  return data ?? null;
}

export type RepeticionControlCandidato = {
  id: number;
  codigo: string;
  nombre: string;
  valor_obtenido: string;
};

export type RepeticionControlResponse = {
  disponible: boolean;
  orden_origen: {
    id: number;
    numero: string | null;
    estado: string;
    fecha_programada_toma?: string | null;
  } | null;
  examenes: RepeticionControlCandidato[];
};

export async function getRepeticionControlCandidatos(
  pacienteId: number,
  fechaProgramadaToma: string
): Promise<RepeticionControlResponse> {
  const { data } = await apiClient.get<RepeticionControlResponse>(
    `${LAB}/solicitudes/repeticion-control/`,
    {
      params: {
        paciente_id: pacienteId,
        fecha_programada_toma: fechaProgramadaToma,
      },
    }
  );
  return data;
}

export type RestriccionEnsayoLims = {
  /** Siempre false: no impide pedir; el aviso es informativo. */
  bloqueado: boolean;
  /** true si hay política OS/frecuencia aplicable (confirmar al enviar). */
  aviso?: boolean;
  mensaje: string | null;
};

export type RestriccionesEnsayosLims = Record<string, RestriccionEnsayoLims>;

export async function getRestriccionesEnsayosPaciente(
  pacienteId: number,
  origenSolicitud?: string | null
): Promise<RestriccionesEnsayosLims> {
  const { data } = await apiClient.get<RestriccionesEnsayosLims>(
    `${LAB}/solicitudes/restricciones-ensayos/`,
    {
      params: {
        paciente_id: pacienteId,
        ...(origenSolicitud ? { origen_solicitud: origenSolicitud } : {}),
      },
    }
  );
  return data ?? {};
}

export type AlertaFrecuenciaOrden = {
  codigo: string;
  nombre: string;
  mensaje: string;
  tipo_examen_id?: number | null;
};

export type AlertasFrecuenciaOrdenResponse = {
  aplica_revision_etiquetas: boolean;
  alertas: AlertaFrecuenciaOrden[];
};

export async function getAlertasFrecuenciaOrden(
  solicitudId: number
): Promise<AlertasFrecuenciaOrdenResponse> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.get<AlertasFrecuenciaOrdenResponse>(
    `${LAB}/solicitudes/${solicitudId}/alertas-frecuencia/`
  );
  return data ?? { aplica_revision_etiquetas: false, alertas: [] };
}

export async function postMarcarDerivacion(
  solicitudId: number,
  body: {
    resultado_id: number;
    estado_derivacion?: string;
    laboratorio_derivacion_id?: number | null;
    observaciones_derivacion?: string;
  }
): Promise<ResultadoExamenLims> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.post<ResultadoExamenLims>(
    `${LAB}/solicitudes/${solicitudId}/marcar-derivacion/`,
    body
  );
  return data;
}

export async function agregarExamenesSolicitudLims(
  solicitudId: number,
  body: { examenes_ids?: number[]; paneles_ids?: number[] }
): Promise<SolicitudExamenLims & { merged?: boolean }> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.post<SolicitudExamenLims & { merged?: boolean }>(
    `${LAB}/solicitudes/${solicitudId}/agregar-examenes/`,
    body
  );
  return data;
}

export async function quitarExamenesSolicitudLims(
  solicitudId: number,
  body: { examenes_ids?: number[]; paneles_ids?: number[] }
): Promise<SolicitudExamenLims> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.post<SolicitudExamenLims>(
    `${LAB}/solicitudes/${solicitudId}/quitar-examenes/`,
    body
  );
  return data;
}

/** PDF LIMS básico (PDF-1): blob protegido, sin /media/. */
export async function getInformeLimsPdfBlob(
  solicitudId: number,
  estadoEsperado?: EstadoInformeEnviable
): Promise<Blob> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.get<Blob>(`${LAB}/solicitudes/${solicitudId}/informe-pdf/`, {
    responseType: 'blob',
    params: estadoEsperado ? { estado_esperado: estadoEsperado } : undefined,
  });
  return data;
}

/** Descarga informe PDF LIMS con filename seguro y revocación de URL temporal. */
export async function downloadInformeLimsPdf(
  solicitudId: number,
  estadoEsperado?: EstadoInformeEnviable
): Promise<void> {
  const blob = await getInformeLimsPdfBlob(solicitudId, estadoEsperado);
  await triggerBlobDownload(blob, informeLimsPdfFilename(solicitudId));
}

// --- Muestras transaccionales ---

export async function listMuestrasPorSolicitud(
  solicitudId: number,
  numeroSolicitud?: string | null
): Promise<MuestraTransaccional[]> {
  const params: Record<string, string | number | undefined> = { page_size: 200, solicitud: solicitudId };
  if (numeroSolicitud) params.search = numeroSolicitud;
  return getPaginatedAll<MuestraTransaccional>(`${LAB}/muestras-transaccionales/`, params);
}

export async function createMuestra(payload: {
  solicitud_id: number;
  tipo_muestra_id: number;
  tipo_contenedor_id?: number | null;
  observaciones?: string;
}): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/`, payload);
  return data;
}

export async function postMuestraTomar(
  id: number,
  body: { observaciones?: string; lugar_extraccion?: string } = {}
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/tomar/`, body);
  return data;
}

/** PATCH administrativo (p. ej. completar `lugar_extraccion` una vez si quedó vacío tras la toma). */
export async function patchMuestraTransaccional(
  id: number,
  body: { lugar_extraccion?: string; tipo_contenedor?: number | null; observaciones?: string }
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.patch<MuestraTransaccional>(
    `${LAB}/muestras-transaccionales/${id}/`,
    body
  );
  return data;
}

export async function getMuestraEtiquetaZpl(id: number): Promise<import('../types/lims').EtiquetaMuestraZpl> {
  const { data } = await apiClient.get(`${LAB}/muestras-transaccionales/${id}/etiqueta-zpl/`);
  return data;
}

export async function postMuestraImprimirEtiqueta(
  id: number
): Promise<{ muestra_id: number; profile: string; resultado: string; zpl: string }> {
  const { data } = await apiClient.post(`${LAB}/muestras-transaccionales/${id}/imprimir-etiqueta/`, {});
  return data;
}

export async function postMuestraConfirmarImpresionEtiqueta(
  id: number,
  profile?: string
): Promise<{ muestra_id: number; profile: string; resultado: string; transport: string }> {
  const { data } = await apiClient.post(
    `${LAB}/muestras-transaccionales/${id}/imprimir-etiqueta/confirmar/`,
    profile ? { profile } : {}
  );
  return data;
}

export async function postMuestraRecibir(
  id: number,
  body: { observaciones?: string; ubicacion_actual?: string } = {}
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/recibir/`, body);
  return data;
}

export async function postMuestraRechazar(
  id: number,
  body: { motivo_rechazo: string; observaciones?: string }
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/rechazar/`, body);
  return data;
}

export async function postMuestraConservar(
  id: number,
  body: { ubicacion_actual?: string; observaciones?: string } = {}
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/conservar/`, body);
  return data;
}

export async function postMuestraDescartar(id: number, body: { observaciones?: string } = {}): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/descartar/`, body);
  return data;
}

export async function postMuestraCancelar(
  id: number,
  body: { motivo?: string; observaciones?: string } = {}
): Promise<MuestraTransaccional> {
  const { data } = await apiClient.post<MuestraTransaccional>(`${LAB}/muestras-transaccionales/${id}/cancelar/`, body);
  return data;
}

export async function getMuestraPorCodigo(codigo: string): Promise<MuestraLookupLims> {
  const encoded = encodeURIComponent(codigo.trim());
  const { data } = await apiClient.get<MuestraLookupLims>(
    `${LAB}/muestras-transaccionales/por-codigo/${encoded}/`
  );
  return data;
}

export type LabCodigoResolve = {
  tipo: 'tubo' | 'micro';
  codigo: string;
  hint?: string;
  muestra?: MuestraLookupLims;
  estudio?: import('../types/lims').EstudioMicrobiologia;
  extraccion_completa?: boolean;
  tubos_pendientes_extraccion?: Array<{
    id: number;
    codigo_barra: string | null;
    tipo_contenedor_codigo?: string | null;
    tipo_contenedor_nombre?: string | null;
  }>;
};

/** Consulta unificada tubo (LAB-…-nn / MUE) o micro (LAB-… / MICB / MIC). */
export async function getLabCodigoPorCodigo(codigo: string): Promise<LabCodigoResolve> {
  const encoded = encodeURIComponent(codigo.trim());
  const { data } = await apiClient.get<LabCodigoResolve>(`${LAB}/codigos/por-codigo/${encoded}/`);
  return data;
}

export async function postRecibirLabCodigo(body: {
  codigo_barra: string;
  ubicacion_actual?: string;
  observaciones?: string;
}): Promise<LabCodigoResolve> {
  const { data } = await apiClient.post<LabCodigoResolve>(`${LAB}/codigos/recibir-por-codigo/`, body);
  return data;
}

export async function postRecibirMuestraPorCodigo(body: {
  codigo_barra: string;
  ubicacion_actual?: string;
  observaciones?: string;
}): Promise<MuestraLookupLims & {
  extraccion_completa?: boolean;
  tubos_pendientes_extraccion?: Array<{
    id: number;
    codigo_barra: string | null;
    tipo_contenedor_codigo?: string | null;
    tipo_contenedor_nombre?: string | null;
  }>;
}> {
  const { data } = await apiClient.post(
    `${LAB}/muestras-transaccionales/recibir-por-codigo/`,
    body
  );
  return data;
}

export async function postTomarMuestraPorCodigo(body: {
  codigo_barra: string;
  observaciones?: string;
}): Promise<MuestraLookupLims & {
  extraccion_completa?: boolean;
  tubos_pendientes_extraccion?: Array<{
    id: number;
    codigo_barra: string | null;
    tipo_contenedor_codigo?: string | null;
    tipo_contenedor_nombre?: string | null;
  }>;
}> {
  const { data } = await apiClient.post(
    `${LAB}/muestras-transaccionales/tomar-por-codigo/`,
    body
  );
  return data;
}

export async function getEtiquetaMuestraPdfBlob(muestraId: number): Promise<Blob> {
  const { data } = await apiClient.get<Blob>(`${LAB}/muestras-transaccionales/${muestraId}/etiqueta/`, {
    responseType: 'blob',
  });
  return data;
}

export async function downloadEtiquetaMuestra(muestraId: number, codigoBarra?: string | null): Promise<void> {
  const blob = await getEtiquetaMuestraPdfBlob(muestraId);
  const safe = (codigoBarra || String(muestraId)).replace(/\//g, '-');
  await triggerBlobDownload(blob, `etiqueta-muestra-${safe}.pdf`);
}

export async function getEtiquetasOrdenMuestrasPdfBlob(solicitudId: number): Promise<Blob> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.get<Blob>(`${LAB}/solicitudes/${solicitudId}/etiquetas-muestras/`, {
    responseType: 'blob',
  });
  return data;
}

export async function downloadEtiquetasOrdenMuestras(
  solicitudId: number,
  numeroOrden?: string | null
): Promise<void> {
  const blob = await getEtiquetasOrdenMuestrasPdfBlob(solicitudId);
  const ref = (numeroOrden || String(solicitudId)).replace(/\//g, '-');
  await triggerBlobDownload(blob, `etiquetas-orden-${ref}.pdf`);
}

export async function getTalonOrdenPdfBlob(solicitudId: number): Promise<Blob> {
  assertValidSolicitudId(solicitudId);
  const { data } = await apiClient.get<Blob>(`${LAB}/solicitudes/${solicitudId}/talon-pdf/`, {
    responseType: 'blob',
  });
  return data;
}

/** Abre el diálogo de impresión del navegador (impresora común). No descarga archivo. */
export async function printTalonOrden(solicitudId: number): Promise<void> {
  const blob = await getTalonOrdenPdfBlob(solicitudId);
  await printPdfBlob(blob);
}

export interface ItemImpresionOrden {
  tipo: 'LAB_CLINICO' | 'MICROBIOLOGIA';
  id: number;
}

/** PDF con el listado de órdenes del día (en el orden recibido). */
export async function getListadoOrdenesDiaPdfBlob(
  items: ItemImpresionOrden[],
  fecha: string
): Promise<Blob> {
  const { data } = await apiClient.post<Blob>(
    `${LAB}/ordenes/listado-dia-pdf/`,
    { items, fecha },
    { responseType: 'blob' }
  );
  return data;
}

export interface ResenaPedido {
  solicitud_id: number;
  texto: string;
}

export interface ResenaSugerida extends ResenaPedido {
  numero: string;
  paciente: string;
  examenes: string[];
  /** Sugerencia automática: motor de reglas o MedGemma. */
  fuente: 'reglas' | 'medgemma';
}

/** Sugerencias de reseña (no persisten) para órdenes con exámenes fuera del listado básico. */
export async function getResenasSugeridas(items: ItemImpresionOrden[]): Promise<ResenaSugerida[]> {
  const { data } = await apiClient.post<{ resenas: ResenaSugerida[] }>(
    `${LAB}/ordenes/resenas-sugeridas/`,
    { items },
    { timeout: 120000 }
  );
  return data.resenas ?? [];
}

/** PDF A4 apaisado, 2 formularios por hoja (pedido, reseña y proBNP si corresponde). */
export async function getPedidosPapelPdfBlob(
  items: ItemImpresionOrden[],
  resenas?: ResenaPedido[]
): Promise<Blob> {
  const { data } = await apiClient.post<Blob>(
    `${LAB}/ordenes/pedidos-papel-pdf/`,
    { items, resenas },
    { responseType: 'blob' }
  );
  return data;
}

/**
 * Abre el diálogo de impresión del navegador con el pedido institucional
 * (mismo formato que LIMS: A4 apaisado, 2 formularios A5).
 */
export async function imprimirPedidosPapel(
  items: ItemImpresionOrden[],
  resenas?: ResenaPedido[]
): Promise<void> {
  if (!items.length) return;
  let resenasFinal = resenas;
  if (resenasFinal === undefined) {
    try {
      resenasFinal = await getResenasSugeridas(items);
    } catch {
      resenasFinal = [];
    }
  }
  const blob = await getPedidosPapelPdfBlob(items, resenasFinal);
  await printPdfBlob(blob);
}

/** @deprecated Usar printTalonOrden — mantiene el nombre por compatibilidad de imports. */
export async function downloadTalonOrden(solicitudId: number): Promise<void> {
  await printTalonOrden(solicitudId);
}

// --- Catálogos ---

export async function listTiposExamenLims(params?: {
  activo?: boolean;
  search?: string;
  /** Filtro exacto por PK de TipoMuestra. */
  tipo_muestra_requerida?: number;
  /** Varias muestras (p. ej. todas las del material Sangre). */
  tipo_muestra_requerida__in?: number[];
}): Promise<LimsTipoExamen[]> {
  const query: Record<string, string | number | undefined> = { page_size: 2000 };
  if (params?.activo !== undefined) query.activo = params.activo ? 'true' : 'false';
  if (params?.search) query.search = params.search;
  if (params?.tipo_muestra_requerida != null) {
    query.tipo_muestra_requerida = params.tipo_muestra_requerida;
  }
  if (params?.tipo_muestra_requerida__in?.length) {
    query.tipo_muestra_requerida__in = params.tipo_muestra_requerida__in.join(',');
  }
  return getPaginatedAll<LimsTipoExamen>(`${LAB}/examenes/`, query);
}

export function sanitizeTipoExamenWriteBody(body: TipoExamenLimsWriteBody): TipoExamenLimsWriteBody {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(body)) {
    if (value === undefined) continue;
    out[key] = value;
  }
  // Campos texto opcionales: null → '' para que el PATCH limpie el valor en DB
  // (antes se borraba la clave y el vaciado nunca persistía).
  for (const key of [
    'metodo',
    'unidad_default',
    'abreviatura',
    'rango_referencia_texto',
    'formato_informe_entrada',
  ] as const) {
    if (key in out && out[key] === null) {
      out[key] = '';
    }
  }
  for (const key of ['rango_min', 'rango_max'] as const) {
    if (out[key] === '') {
      out[key] = null;
    }
  }
  const modo = out.modo_entrada;
  if (modo && modo !== 'ESTANDAR') {
    if (out.multiplicador_clinico === '' || out.multiplicador_clinico === null) {
      out.multiplicador_clinico = 1;
    }
  }
  return out as TipoExamenLimsWriteBody;
}

export async function createTipoExamenLims(
  body: TipoExamenLimsWriteBody & { codigo: string; nombre: string; tipo_muestra_requerida: number }
): Promise<LimsTipoExamen> {
  const { data } = await apiClient.post<LimsTipoExamen>(
    `${LAB}/examenes/`,
    sanitizeTipoExamenWriteBody(body)
  );
  return data;
}

export async function patchTipoExamenLims(
  id: number,
  body: TipoExamenLimsWriteBody
): Promise<LimsTipoExamen> {
  const { data } = await apiClient.patch<LimsTipoExamen>(
    `${LAB}/examenes/${id}/`,
    sanitizeTipoExamenWriteBody(body)
  );
  return data;
}

export async function listTiposMuestraLims(params?: {
  activo?: boolean;
  search?: string;
}): Promise<LimsTipoMuestra[]> {
  const query: Record<string, string | number | undefined> = { page_size: 1000 };
  if (params?.activo !== undefined) query.activo = params.activo ? 'true' : 'false';
  if (params?.search) query.search = params.search;
  return getPaginatedAll<LimsTipoMuestra>(`${LAB}/muestras/`, query);
}

export async function createTipoMuestraLims(body: {
  codigo: string;
  nombre: string;
  color_tubo?: string;
  activo?: boolean;
}): Promise<LimsTipoMuestra> {
  const { data } = await apiClient.post<LimsTipoMuestra>(`${LAB}/muestras/`, body);
  return data;
}

export async function patchTipoMuestraLims(
  id: number,
  body: Partial<Pick<LimsTipoMuestra, 'nombre' | 'color_tubo' | 'activo'>>
): Promise<LimsTipoMuestra> {
  const { data } = await apiClient.patch<LimsTipoMuestra>(`${LAB}/muestras/${id}/`, body);
  return data;
}

export async function listPanelesLims(params?: {
  activo?: boolean;
  search?: string;
}): Promise<LimsPanelExamen[]> {
  const query: Record<string, string | number | undefined> = { page_size: 200 };
  if (params?.activo !== undefined) query.activo = params.activo ? 'true' : 'false';
  if (params?.search) query.search = params.search;
  return getPaginatedAll<LimsPanelExamen>(`${LAB}/paneles/`, query);
}

export async function listMaterialesPedidoLims(): Promise<MaterialPedidoLims[]> {
  const { data } = await apiClient.get<MaterialPedidoLims[]>(`${LAB}/materiales-pedido/`);
  return Array.isArray(data) ? data : [];
}

export async function createPanelExamenLims(body: {
  codigo: string;
  nombre: string;
  tipos_examen_ids: number[];
  activo?: boolean;
  codigo_nbu?: string | null;
  ub_nbu?: string | number | null;
}): Promise<LimsPanelExamen> {
  const { data } = await apiClient.post<LimsPanelExamen>(`${LAB}/paneles/`, body);
  return data;
}

export async function patchPanelExamenLims(
  id: number,
  body: Partial<{
    nombre: string;
    tipos_examen_ids: number[];
    activo: boolean;
    codigo_nbu: string | null;
    ub_nbu: string | number | null;
  }>
): Promise<LimsPanelExamen> {
  const { data } = await apiClient.patch<LimsPanelExamen>(`${LAB}/paneles/${id}/`, body);
  return data;
}

export type ContextoPaqueteMovil = 'GUARDIA' | 'AMBULATORIO' | 'INTERNACION';

export interface PaqueteLabMovilWeb {
  id: number;
  codigo: string;
  nombre: string;
  contexto: ContextoPaqueteMovil;
  contexto_display: string;
  descripcion: string;
  activo: boolean;
  orden: number;
  paneles_ids: number[];
  examenes_ids: number[];
  paneles_detalle: Array<{ id: number; codigo: string; nombre: string }>;
  examenes_detalle: Array<{ id: number; codigo: string; nombre: string }>;
}

export async function listPaquetesLabMovil(params?: {
  activo?: boolean;
  contexto?: ContextoPaqueteMovil;
  search?: string;
}): Promise<PaqueteLabMovilWeb[]> {
  const query: Record<string, string | number | undefined> = { page_size: 200 };
  if (params?.activo !== undefined) query.activo = params.activo ? 'true' : 'false';
  if (params?.contexto) query.contexto = params.contexto;
  if (params?.search) query.search = params.search;
  return getPaginatedAll<PaqueteLabMovilWeb>(`${LAB}/paquetes-movil/`, query);
}

export async function createPaqueteLabMovil(body: {
  codigo: string;
  nombre: string;
  contexto: ContextoPaqueteMovil;
  descripcion?: string;
  activo?: boolean;
  orden?: number;
  paneles_ids?: number[];
  examenes_ids?: number[];
}): Promise<PaqueteLabMovilWeb> {
  const { data } = await apiClient.post<PaqueteLabMovilWeb>(`${LAB}/paquetes-movil/`, body);
  return data;
}

export async function patchPaqueteLabMovil(
  id: number,
  body: Partial<{
    nombre: string;
    contexto: ContextoPaqueteMovil;
    descripcion: string;
    activo: boolean;
    orden: number;
    paneles_ids: number[];
    examenes_ids: number[];
  }>
): Promise<PaqueteLabMovilWeb> {
  const { data } = await apiClient.patch<PaqueteLabMovilWeb>(`${LAB}/paquetes-movil/${id}/`, body);
  return data;
}

export async function listContenedoresLims(): Promise<LimsTipoContenedor[]> {
  return getPaginatedAll<LimsTipoContenedor>(`${LAB}/contenedores/`, { page_size: 200 });
}

// --- Inventario de laboratorio ---

export interface InsumoLab {
  id: number;
  tipo: 'REACTIVO' | 'TUBO' | 'MEDIO' | 'OTRO';
  nombre: string;
  codigo: string;
  tipo_contenedor: number | null;
  tipo_contenedor_nombre?: string | null;
  medio_cultivo: number | null;
  medio_cultivo_nombre?: string | null;
  equipo: number | null;
  equipo_codigo?: string | null;
  equipo_nombre?: string | null;
  unidad: string;
  stock_min: number;
  stock_actual: number;
  proveedor: string;
  /** REF del fabricante (Wiener/VIDAS/Finecare). Independiente del código interno. */
  ref_comercial?: string;
  unidades_por_caja?: number | null;
  volumen_por_unidad?: string | number | null;
  /** Rendimiento de cada envase; con valor, el stock descuenta por determinación. */
  determinaciones_por_envase?: number | null;
  determinaciones_disponibles?: number | null;
  composicion: '' | 'SOLO_A' | 'A_B' | 'OTRO';
  canal_analizador: '' | 'DEDICADO' | 'ABIERTO';
  /** Días de seguridad que se suman a la demora del proveedor (default 7). */
  seguridad_dias?: number;
  /** Envases en lotes activos ya vencidos: no cuentan en stock_actual. */
  stock_vencido?: number;
  activo: boolean;
}

export interface LoteInsumo {
  id: number;
  insumo: number;
  insumo_codigo: string;
  insumo_nombre: string;
  codigo_lote: string;
  cantidad: number;
  /** Ya consumidas del envase abierto. */
  determinaciones_usadas?: number;
  determinaciones_por_envase?: number | null;
  determinaciones_disponibles?: number | null;
  fecha_vencimiento: string | null;
  /** Fecha anterior a hoy: se conserva en historial pero no es stock útil. */
  vencido?: boolean;
  ubicacion: string;
  activo: boolean;
  canal_analizador?: string;
}

export interface MovimientoStock {
  id: number;
  tipo: 'INGRESO' | 'EGRESO' | 'AJUSTE' | 'DESCARTE';
  lote: number;
  lote_codigo: string;
  insumo_codigo: string;
  canal_analizador?: string;
  cantidad: number;
  en_determinaciones?: boolean;
  motivo: string;
  created_at: string;
  muestra_id: number | null;
  siembra_id: number | null;
  resultado_id: number | null;
}

export interface ConsumoInsumoExamen {
  id: number;
  tipo_examen: number;
  tipo_examen_codigo: string;
  tipo_examen_nombre: string;
  insumo: number;
  insumo_codigo: string;
  insumo_nombre: string;
  insumo_unidad: string;
  insumo_determinaciones_por_envase?: number | null;
  canal_analizador?: string;
  equipo_codigo?: string | null;
  cantidad_por_determinacion: string | number;
  rol: string;
  activo: boolean;
}

/** Nivel del semáforo de reposición (backend `evaluar_reposicion`). */
export type NivelReposicion = 'OK' | 'AVISO' | 'REPONER' | 'CRITICO' | 'EN_CURSO';

/** Estado de stock y reposición de un producto activo (Pedidos / alertas). */
export interface InventarioProductoReposicion {
  insumo_id: number;
  codigo: string;
  ref_comercial?: string;
  nombre: string;
  tipo: string;
  unidad: string;
  proveedor: string;
  /** Proveedor normalizado (espacios y mayúsculas); '' = sin proveedor. */
  proveedor_clave?: string;
  proveedor_id?: number | null;
  canal_analizador: string;
  composicion: string;
  equipo_codigo: string | null;
  /** Envases útiles (sin lotes vencidos ni inactivos). */
  stock_actual: number;
  stock_vencido?: number;
  lotes_vencidos?: number;
  determinaciones_por_envase?: number | null;
  determinaciones_disponibles?: number | null;
  stock_min: number;
  /** "det." si descuenta por determinación; si no, la unidad de stock. */
  unidad_consumo?: string;
  consumo_7d: number;
  consumo_30d: number;
  dias_consumo?: number | null;
  consumo_diario?: number | null;
  con_estimacion?: boolean;
  autonomia_dias?: number | null;
  demora_dias?: number;
  seguridad_dias?: number;
  plazo_reposicion_dias?: number;
  objetivo_dias?: number;
  pendiente?: number;
  proximo_vencimiento?: string | null;
  proximo_vencimiento_dias?: number | null;
  bajo_minimo?: boolean;
  agotado?: boolean;
  agotado_con_demanda?: boolean;
  por_autonomia?: boolean;
  necesita_reposicion?: boolean;
  /** Envases / unidades de compra a pedir (ya descontados los pendientes). */
  cantidad_sugerida: number;
  nivel?: NivelReposicion;
  estado_texto?: string;
  motivos?: string[];
  motivo?: string;
  ritmo_alto: boolean;
  dias_restantes_stock: number | null;
  /** Fecha local del cálculo (YYYY-MM-DD). */
  hoy?: string;
  /** Último día que alcanza el stock aprovechable (YYYY-MM-DD); null sin consumo o agotado. */
  agota_fecha?: string | null;
  proximo_vencimiento_lote?: string | null;
  proximo_vencimiento_cantidad?: number | null;
  /** Por vencimiento, el stock dentro del plazo de reposición quedaría bajo el mínimo. */
  vence_bajo_minimo?: boolean;
  /** Envases que quedarían al cerrar el plazo descontando lo que vence sin usarse. */
  stock_proyectado_plazo?: number;
  /** Unidades de consumo que vencerían sin usarse (plazo / objetivo / 30 d). */
  merma_vencimiento_plazo?: number;
  merma_vencimiento?: number;
  merma_vencimiento_aviso?: number;
}

export interface InventarioLoteAlerta {
  lote_id: number;
  insumo_id?: number;
  codigo_lote: string;
  insumo_codigo: string;
  insumo_nombre: string;
  cantidad: number;
  unidad?: string;
  fecha_vencimiento: string;
  dias_restantes: number;
  canal_analizador?: string;
  proveedor?: string;
}

export interface InventarioProveedorGrupo {
  clave: string;
  nombre: string;
  proveedor_id: number | null;
  demora_dias: number;
  configurado: boolean;
  productos: number;
  a_reponer: number;
}

export interface InventarioAlertas {
  bajo_minimo: Array<{
    insumo_id: number;
    codigo: string;
    nombre: string;
    stock_actual: number;
    stock_min: number;
    unidad: string;
    proveedor?: string;
    canal_analizador?: string;
    consumo_30d?: number;
    cantidad_sugerida?: number;
  }>;
  /** Lotes que vencen entre hoy y 30 días (los ya vencidos van en `vencidos`). */
  por_vencer: InventarioLoteAlerta[];
  vencidos?: InventarioLoteAlerta[];
  /** Solo los que hay que pedir (contrato previo). */
  pedidos?: InventarioProductoReposicion[];
  /** Todos los productos activos, también los OK. */
  productos?: InventarioProductoReposicion[];
  proveedores?: InventarioProveedorGrupo[];
  parametros?: {
    hoy: string;
    demora_dias_default: number;
    seguridad_dias_default: number;
    dias_cobertura_min: number;
    dias_ventana_consumo: number;
    dias_aviso_vencimiento: number;
  };
}

export interface ProveedorInventario {
  id: number;
  nombre: string;
  nombre_normalizado: string;
  demora_dias: number;
  updated_at?: string;
}

export type EstadoPedidoCompra = 'PENDIENTE' | 'RECIBIDO' | 'ANULADO';

export interface PedidoCompraLinea {
  id: number;
  insumo: number;
  tipo: string;
  codigo: string;
  ref_comercial: string;
  nombre: string;
  unidad: string;
  determinaciones_por_envase: number | null;
  cantidad: number;
  cantidad_sugerida: number | null;
  codigo_lote: string;
  fecha_vencimiento: string | null;
  lote: number | null;
  lote_codigo: string | null;
  movimiento: number | null;
}

export interface PedidoCompra {
  id: number;
  numero: string | null;
  proveedor: number;
  proveedor_nombre: string;
  estado: EstadoPedidoCompra;
  observaciones: string;
  created_at: string;
  creado_por_nombre: string | null;
  recibido_at: string | null;
  recibido_por_nombre: string | null;
  anulado_at: string | null;
  anulado_por_nombre: string | null;
  total_unidades: number;
  lineas: PedidoCompraLinea[];
}

export async function listInsumosLab(params?: {
  tipo?: string;
  canal?: string;
  activo?: boolean;
}): Promise<InsumoLab[]> {
  return getPaginatedAll<InsumoLab>(`${LAB}/inventario/insumos/`, {
    page_size: 500,
    tipo: params?.tipo,
    canal: params?.canal,
    activo: params?.activo === undefined ? undefined : params.activo ? 'true' : 'false',
  });
}

export async function listLotesInsumo(params?: {
  insumo_id?: number;
  canal?: string;
}): Promise<LoteInsumo[]> {
  return getPaginatedAll<LoteInsumo>(`${LAB}/inventario/lotes/`, {
    page_size: 500,
    insumo_id: params?.insumo_id,
    canal: params?.canal,
  });
}

export async function listMovimientosStock(params?: {
  lote_id?: number;
  insumo_id?: number;
  canal?: string;
}): Promise<MovimientoStock[]> {
  return getPaginatedAll<MovimientoStock>(`${LAB}/inventario/movimientos/`, {
    page_size: 500,
    ...params,
  });
}

export async function getInventarioAlertas(): Promise<InventarioAlertas> {
  const { data } = await apiClient.get<InventarioAlertas>(`${LAB}/inventario/insumos/alertas/`);
  return data;
}

export async function createInsumoLab(
  body: Partial<InsumoLab> & { codigo: string; nombre: string; tipo: string }
) {
  const { data } = await apiClient.post<InsumoLab>(`${LAB}/inventario/insumos/`, body);
  return data;
}

export async function patchInsumoLab(id: number, body: Partial<InsumoLab>) {
  const { data } = await apiClient.patch<InsumoLab>(`${LAB}/inventario/insumos/${id}/`, body);
  return data;
}

export async function createLoteInsumo(body: {
  insumo: number;
  codigo_lote: string;
  cantidad: number;
  fecha_vencimiento?: string | null;
  ubicacion?: string;
}) {
  const { data } = await apiClient.post<LoteInsumo>(`${LAB}/inventario/lotes/`, body);
  return data;
}

export async function patchLoteInsumo(
  id: number,
  body: Partial<{
    insumo: number;
    codigo_lote: string;
    cantidad: number;
    determinaciones_usadas: number;
    fecha_vencimiento: string | null;
    ubicacion: string;
    activo: boolean;
    /** Stock visto al abrir la edición; si cambió, el servidor responde 409. */
    cantidad_leida: number;
    determinaciones_usadas_leidas: number;
  }>
) {
  const { data } = await apiClient.patch<LoteInsumo>(`${LAB}/inventario/lotes/${id}/`, body);
  return data;
}

export async function deleteLoteInsumo(id: number) {
  await apiClient.delete(`${LAB}/inventario/lotes/${id}/`);
}

export async function deleteInsumoLab(id: number) {
  await apiClient.delete(`${LAB}/inventario/insumos/${id}/`);
}

export async function registrarMovimientoStock(body: {
  lote_id: number;
  tipo: 'INGRESO' | 'AJUSTE' | 'DESCARTE';
  cantidad: number;
  motivo?: string;
}) {
  const { data } = await apiClient.post<MovimientoStock>(`${LAB}/inventario/movimientos/`, body);
  return data;
}

export async function listConsumosInsumoExamen(params?: {
  tipo_examen_id?: number;
  insumo_id?: number;
  equipo?: string;
  activo?: boolean;
}): Promise<ConsumoInsumoExamen[]> {
  return getPaginatedAll<ConsumoInsumoExamen>(`${LAB}/inventario/consumos-examen/`, {
    page_size: 1000,
    tipo_examen_id: params?.tipo_examen_id,
    insumo_id: params?.insumo_id,
    equipo: params?.equipo,
    activo: params?.activo === undefined ? undefined : params.activo ? 'true' : 'false',
  });
}

export async function createConsumoInsumoExamen(body: {
  tipo_examen: number;
  insumo: number;
  cantidad_por_determinacion: number | string;
  rol?: string;
  activo?: boolean;
}) {
  const { data } = await apiClient.post<ConsumoInsumoExamen>(
    `${LAB}/inventario/consumos-examen/`,
    body
  );
  return data;
}

export async function patchConsumoInsumoExamen(
  id: number,
  body: Partial<{
    tipo_examen: number;
    insumo: number;
    cantidad_por_determinacion: number | string;
    rol: string;
    activo: boolean;
  }>
) {
  const { data } = await apiClient.patch<ConsumoInsumoExamen>(
    `${LAB}/inventario/consumos-examen/${id}/`,
    body
  );
  return data;
}

export async function deleteConsumoInsumoExamen(id: number) {
  await apiClient.delete(`${LAB}/inventario/consumos-examen/${id}/`);
}

export async function listProveedoresInventario(): Promise<ProveedorInventario[]> {
  return getPaginatedAll<ProveedorInventario>(`${LAB}/inventario/proveedores/`, {
    page_size: 500,
  });
}

/** Crea o actualiza la demora del proveedor (por nombre normalizado). */
export async function guardarDemoraProveedor(body: { nombre: string; demora_dias: number }) {
  const { data } = await apiClient.post<ProveedorInventario>(
    `${LAB}/inventario/proveedores/`,
    body
  );
  return data;
}

export async function listPedidosCompra(params?: {
  estado?: string;
  proveedor?: string;
}): Promise<PedidoCompra[]> {
  return getPaginatedAll<PedidoCompra>(`${LAB}/inventario/pedidos/`, {
    page_size: 200,
    estado: params?.estado,
    proveedor: params?.proveedor,
  });
}

export async function createPedidoCompra(body: {
  proveedor: string;
  lineas: Array<{ insumo: number; cantidad: number }>;
  observaciones?: string;
  /** Reenviar con la misma clave no duplica el pedido. */
  clave_idempotencia?: string;
}) {
  const { data } = await apiClient.post<PedidoCompra>(`${LAB}/inventario/pedidos/`, body);
  return data;
}

export async function recibirPedidoCompra(
  id: number,
  lineas: Array<{ linea: number; codigo_lote: string; fecha_vencimiento: string | null }>
) {
  const { data } = await apiClient.post<PedidoCompra>(
    `${LAB}/inventario/pedidos/${id}/recibir/`,
    { lineas }
  );
  return data;
}

export async function anularPedidoCompra(id: number) {
  const { data } = await apiClient.post<PedidoCompra>(`${LAB}/inventario/pedidos/${id}/anular/`);
  return data;
}

/** Descarga la planilla del pedido (.xlsx). No envía nada al proveedor. */
export async function descargarExcelPedidoCompra(pedido: Pick<PedidoCompra, 'id' | 'numero'>) {
  const { data } = await apiClient.get(`${LAB}/inventario/pedidos/${pedido.id}/excel/`, {
    responseType: 'blob',
  });
  const blob = data instanceof Blob ? data : new Blob([data]);
  await triggerBlobDownload(blob, `pedido_${pedido.numero || pedido.id}.xlsx`);
}

// --- Control de calidad Westgard ---

export interface EquipoAnalizador {
  id: number;
  nombre: string;
  codigo: string;
  marca_modelo: string;
  area: number | null;
  seccion: number | null;
  activo: boolean;
}

export interface MaterialControl {
  id: number;
  nombre: string;
  marca: string;
  producto: string;
  nivel: 'N1' | 'N2' | 'N3';
  tipo_examen: number;
  tipo_examen_codigo: string;
  tipo_examen_nombre: string;
  equipo: number | null;
  equipo_codigo: string | null;
  equipo_nombre: string | null;
  media_target: string;
  de_target: string;
  activo: boolean;
}

export interface LoteControl {
  id: number;
  material: number;
  material_nombre: string;
  codigo_lote: string;
  vencimiento: string;
  activo: boolean;
}

export interface PuntoCurvaCalibracion {
  orden?: number;
  concentracion: string | number;
  senal?: string | number;
  unidad?: string;
}

export interface ProductoControl {
  id: number;
  codigo: string;
  nombre: string;
  marca: string;
  equipo: number;
  equipo_codigo: string;
  equipo_nombre: string;
  modo: 'MULTIPARAM' | 'POR_ENSAYO';
  activo: boolean;
}

export interface TargetLoteControl {
  id: number;
  lote: number;
  tipo_examen: number;
  tipo_examen_codigo: string;
  tipo_examen_nombre: string;
  nivel: 'N1' | 'N2' | 'N3';
  media_target: string;
  de_target: string;
}

export interface LoteProductoControl {
  id: number;
  producto: number;
  producto_codigo: string;
  producto_nombre: string;
  equipo: number;
  equipo_codigo: string;
  codigo_lote: string;
  vencimiento: string;
  activo: boolean;
  targets: TargetLoteControl[];
}

export interface PuntoQC {
  id: number;
  tipo_examen?: number | null;
  tipo_examen_codigo?: string | null;
  valor: string;
  z_score: number | null;
  reglas_disparadas: string[];
  fuera_control: boolean;
  warning: boolean;
  created_at: string;
}

export interface CorridaQC {
  id: number;
  equipo: number | null;
  lote_control: number | null;
  lote_producto: number | null;
  nivel: string;
  lote_codigo: string;
  material_nombre: string;
  producto_nombre?: string;
  fecha: string;
  estado: 'PENDIENTE' | 'ACEPTADA' | 'RECHAZADA';
  observaciones: string;
  puntos: PuntoQC[];
}

export interface Calibracion {
  id: number;
  equipo: number;
  equipo_nombre: string;
  equipo_codigo: string;
  tipo_examen: number | null;
  tipo_examen_codigo: string | null;
  tipo_examen_nombre: string | null;
  fecha: string;
  vigente_hasta: string;
  calibrador_nombre: string;
  marca: string;
  codigo_lote: string;
  tipo: 'PUNTO_UNICO' | 'CURVA_MULTIPUNTO';
  puntos_curva: PuntoCurvaCalibracion[];
  observaciones: string;
}

export interface LeveyJenningsSeries {
  material_id: number | null;
  material_nombre: string;
  tipo_examen_id?: number;
  tipo_examen_codigo: string;
  media_target: number;
  de_target: number;
  puntos: Array<{
    id: number;
    fecha: string;
    valor: number;
    z_score: number | null;
    fuera_control: boolean;
    warning: boolean;
    reglas: string[];
  }>;
}

export interface IqcPrecheckResult {
  solicitud_id?: number;
  ok: boolean;
  aplicable: boolean;
  /** True cuando no hay materiales/productos QC para la orden (no es “IQC OK”). */
  sin_configuracion?: boolean;
  motivo_no_aplicable?: string | null;
  problemas: string[];
  equipo: { id: number; codigo: string; nombre: string } | null;
  equipos?: Array<{ id: number; codigo: string; nombre: string }>;
}

export async function getIqcPrecheck(solicitudId: number): Promise<IqcPrecheckResult> {
  const { data } = await apiClient.get<IqcPrecheckResult>(`${LAB}/qc/precheck/`, {
    params: { solicitud: solicitudId },
  });
  return data;
}

export async function postIqcPrecheckBatch(solicitudIds: number[]): Promise<IqcPrecheckResult[]> {
  if (!solicitudIds.length) return [];
  const { data } = await apiClient.post<{ results: IqcPrecheckResult[] }>(
    `${LAB}/qc/precheck-batch/`,
    { solicitud_ids: solicitudIds }
  );
  return data.results || [];
}

export type IqcNivelEstado = 'aceptada' | 'rechazada' | 'pendiente' | 'falta';

export interface IqcNivelHoy {
  estado: IqcNivelEstado;
  corrida_id?: number | null;
  con_valores?: boolean;
  material_id?: number | null;
  lote_control_id?: number | null;
  lote_producto_id?: number | null;
  lote_codigo?: string | null;
}

export interface IqcEnsayoHoy {
  tipo_examen: number;
  codigo: string;
  nombre: string;
  estado: 'liberado' | 'falta' | 'no_ok' | 'sin_trabajo';
  resumen: string;
  pedido_hoy: boolean;
  s1: IqcNivelHoy;
  s2: IqcNivelHoy;
  aviso_valores?: boolean;
  aviso_valores_mensaje?: string | null;
}

export interface IqcEquipoHoy {
  id: number;
  codigo: string;
  nombre: string;
  modo: 'MULTIPARAM' | 'POR_ENSAYO';
  estado: 'liberado' | 'falta' | 'no_ok' | 'sin_trabajo';
  resumen: string;
  tiene_trabajo: boolean;
  calibracion_hoy: { id: number; fecha: string; observaciones: string } | null;
  producto: { id: number; codigo: string; nombre: string } | null;
  lote_producto_id: number | null;
  lote_codigo: string | null;
  s1: IqcNivelHoy | null;
  s2: IqcNivelHoy | null;
  ensayos_hoy: Array<{
    id: number;
    codigo: string;
    nombre: string;
    liberado?: boolean;
    razon?: string | null;
  }>;
  ensayos: IqcEnsayoHoy[];
  aviso_valores?: boolean;
  aviso_valores_mensaje?: string | null;
  politica_valores?: 'LUN_VIE' | 'A_DEMANDA';
}

export interface IqcTableroHoy {
  fecha: string;
  dia_aviso_control_valores?: boolean;
  dia_semana?: string;
  avisos_valores?: Array<{ equipo_id: number; codigo: string; mensaje: string }>;
  equipos: IqcEquipoHoy[];
}

export async function getTableroIqcHoy(): Promise<IqcTableroHoy> {
  const { data } = await apiClient.get<IqcTableroHoy>(`${LAB}/qc/tablero-hoy/`);
  return data;
}

export async function listEquiposQc(): Promise<EquipoAnalizador[]> {
  return getPaginatedAll<EquipoAnalizador>(`${LAB}/qc/equipos/`, { page_size: 200 });
}

export async function createEquipoQc(body: {
  codigo: string;
  nombre: string;
  marca_modelo?: string;
  activo?: boolean;
  area?: number | null;
  seccion?: number | null;
}): Promise<EquipoAnalizador> {
  const { data } = await apiClient.post<EquipoAnalizador>(`${LAB}/qc/equipos/`, body);
  return data;
}

export async function patchEquipoQc(id: number, body: Partial<EquipoAnalizador>): Promise<EquipoAnalizador> {
  const { data } = await apiClient.patch<EquipoAnalizador>(`${LAB}/qc/equipos/${id}/`, body);
  return data;
}

export async function deleteEquipoQc(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/equipos/${id}/`);
}

export async function listMaterialesQc(): Promise<MaterialControl[]> {
  return getPaginatedAll<MaterialControl>(`${LAB}/qc/materiales/`, { page_size: 200 });
}

export async function createMaterialQc(body: {
  nombre: string;
  tipo_examen: number;
  nivel: 'N1' | 'N2' | 'N3';
  media_target: number | string;
  de_target: number | string;
  marca?: string;
  producto?: string;
  equipo?: number | null;
  activo?: boolean;
}): Promise<MaterialControl> {
  const { data } = await apiClient.post<MaterialControl>(`${LAB}/qc/materiales/`, body);
  return data;
}

export async function patchMaterialQc(
  id: number,
  body: Partial<{
    nombre: string;
    tipo_examen: number;
    nivel: 'N1' | 'N2' | 'N3';
    media_target: number | string;
    de_target: number | string;
    marca: string;
    producto: string;
    equipo: number | null;
    activo: boolean;
  }>
): Promise<MaterialControl> {
  const { data } = await apiClient.patch<MaterialControl>(`${LAB}/qc/materiales/${id}/`, body);
  return data;
}

export async function deleteMaterialQc(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/materiales/${id}/`);
}

export async function listProductosQc(): Promise<ProductoControl[]> {
  return getPaginatedAll<ProductoControl>(`${LAB}/qc/productos/`, { page_size: 200 });
}

export async function createProductoQc(body: {
  codigo: string;
  nombre: string;
  marca?: string;
  equipo: number;
  modo?: 'MULTIPARAM' | 'POR_ENSAYO';
  activo?: boolean;
}): Promise<ProductoControl> {
  const { data } = await apiClient.post<ProductoControl>(`${LAB}/qc/productos/`, body);
  return data;
}

export async function patchProductoQc(
  id: number,
  body: Partial<{
    codigo: string;
    nombre: string;
    marca: string;
    equipo: number;
    modo: 'MULTIPARAM' | 'POR_ENSAYO';
    activo: boolean;
  }>
): Promise<ProductoControl> {
  const { data } = await apiClient.patch<ProductoControl>(`${LAB}/qc/productos/${id}/`, body);
  return data;
}

export async function deleteProductoQc(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/productos/${id}/`);
}

export async function listLotesProductoQc(params?: {
  producto_id?: number;
}): Promise<LoteProductoControl[]> {
  return getPaginatedAll<LoteProductoControl>(`${LAB}/qc/lotes-producto/`, {
    page_size: 200,
    producto_id: params?.producto_id,
  });
}

export async function createLoteProductoQc(body: {
  producto: number;
  codigo_lote: string;
  vencimiento: string;
  activo?: boolean;
}): Promise<LoteProductoControl> {
  const { data } = await apiClient.post<LoteProductoControl>(`${LAB}/qc/lotes-producto/`, body);
  return data;
}

export async function patchLoteProductoQc(
  id: number,
  body: Partial<{
    producto: number;
    codigo_lote: string;
    vencimiento: string;
    activo: boolean;
  }>
): Promise<LoteProductoControl> {
  const { data } = await apiClient.patch<LoteProductoControl>(
    `${LAB}/qc/lotes-producto/${id}/`,
    body
  );
  return data;
}

export async function deleteLoteProductoQc(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/lotes-producto/${id}/`);
}

export async function putTargetsLoteProducto(
  loteId: number,
  targets: Array<{
    tipo_examen: number;
    nivel: 'N1' | 'N2' | 'N3';
    media_target: number | string;
    de_target: number | string;
  }>
): Promise<TargetLoteControl[]> {
  const { data } = await apiClient.put<TargetLoteControl[]>(
    `${LAB}/qc/lotes-producto/${loteId}/targets/`,
    targets
  );
  return data;
}

export async function listLotesControl(params?: { material_id?: number }): Promise<LoteControl[]> {
  return getPaginatedAll<LoteControl>(`${LAB}/qc/lotes/`, { page_size: 200, material_id: params?.material_id });
}

export async function createLoteControl(body: {
  material: number;
  codigo_lote: string;
  vencimiento: string;
  activo?: boolean;
}): Promise<LoteControl> {
  const { data } = await apiClient.post<LoteControl>(`${LAB}/qc/lotes/`, body);
  return data;
}

export async function patchLoteControl(
  id: number,
  body: Partial<{
    material: number;
    codigo_lote: string;
    vencimiento: string;
    activo: boolean;
  }>
): Promise<LoteControl> {
  const { data } = await apiClient.patch<LoteControl>(`${LAB}/qc/lotes/${id}/`, body);
  return data;
}

export async function deleteLoteControl(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/lotes/${id}/`);
}

export async function listCorridasQc(): Promise<CorridaQC[]> {
  return getPaginatedAll<CorridaQC>(`${LAB}/qc/corridas/`, { page_size: 200 });
}

export async function listCalibracionesQc(): Promise<Calibracion[]> {
  return getPaginatedAll<Calibracion>(`${LAB}/qc/calibraciones/`, { page_size: 200 });
}

export async function createCalibracionQc(body: {
  equipo: number;
  fecha: string;
  vigente_hasta: string;
  calibrador_nombre?: string;
  marca?: string;
  codigo_lote?: string;
  tipo?: 'PUNTO_UNICO' | 'CURVA_MULTIPUNTO';
  tipo_examen?: number | null;
  puntos_curva?: PuntoCurvaCalibracion[];
  observaciones?: string;
}): Promise<Calibracion> {
  const { data } = await apiClient.post<Calibracion>(`${LAB}/qc/calibraciones/`, body);
  return data;
}

export async function patchCalibracionQc(
  id: number,
  body: Partial<{
    equipo: number;
    fecha: string;
    vigente_hasta: string;
    calibrador_nombre: string;
    marca: string;
    codigo_lote: string;
    tipo: 'PUNTO_UNICO' | 'CURVA_MULTIPUNTO';
    tipo_examen: number | null;
    puntos_curva: PuntoCurvaCalibracion[];
    observaciones: string;
  }>
): Promise<Calibracion> {
  const { data } = await apiClient.patch<Calibracion>(`${LAB}/qc/calibraciones/${id}/`, body);
  return data;
}

export async function deleteCalibracionQc(id: number): Promise<void> {
  await apiClient.delete(`${LAB}/qc/calibraciones/${id}/`);
}

export async function getLeveyJenningsMaterial(materialId: number): Promise<LeveyJenningsSeries> {
  const { data } = await apiClient.get<LeveyJenningsSeries>(
    `${LAB}/qc/materiales/${materialId}/levey-jennings/`
  );
  return data;
}

export async function getLeveyJenningsExamen(tipoExamenId: number): Promise<LeveyJenningsSeries> {
  const { data } = await apiClient.get<LeveyJenningsSeries>(`${LAB}/qc/levey-jennings/`, {
    params: { tipo_examen: tipoExamenId },
  });
  return data;
}

export interface InterfazInstrumento {
  id: number;
  nombre: string;
  equipo: number;
  equipo_codigo: string;
  equipo_nombre: string;
  driver: string;
  transporte: string;
  host: string;
  puerto: number | null;
  puerto_serie: string;
  activo: boolean;
  ultimo_contacto: string | null;
}

export interface MensajeInstrumento {
  id: number;
  interfaz: number;
  interfaz_nombre: string;
  interfaz_driver: string;
  direccion: string;
  estado: string;
  sample_id: string;
  detalle: string;
  muestra: number | null;
  solicitud: number | null;
  solicitud_numero: string | null;
  created_at: string;
}

export async function listInterfacesInstrumento(): Promise<InterfazInstrumento[]> {
  return getPaginatedAll<InterfazInstrumento>(`${LAB}/instrumentos/interfaces/`, { page_size: 200 });
}

export async function listMensajesInstrumento(params?: {
  excepciones?: boolean;
  interfaz?: number;
}): Promise<MensajeInstrumento[]> {
  return getPaginatedAll<MensajeInstrumento>(`${LAB}/instrumentos/mensajes/`, {
    page_size: 50,
    excepciones: params?.excepciones ? '1' : undefined,
    interfaz: params?.interfaz,
  });
}

export async function createCorridaQc(body: {
  lote_control?: number | null;
  lote_producto?: number | null;
  nivel?: string;
  equipo?: number | null;
  fecha: string;
  observaciones?: string;
  modo?: 'ACEPTAR_NIVEL' | 'VALORES' | 'RECHAZAR_NIVEL';
  valor?: number | string;
  valores?: Array<{ tipo_examen: number; valor: number | string }>;
}) {
  const { data } = await apiClient.post<CorridaQC>(`${LAB}/qc/corridas/`, body);
  return data;
}

export async function addPuntoCorridaQc(
  corridaId: number,
  body: { valor: number | string; tipo_examen?: number; finalize?: boolean }
) {
  const { data } = await apiClient.post<{ punto: PuntoQC; corrida: CorridaQC }>(
    `${LAB}/qc/corridas/${corridaId}/puntos/`,
    body
  );
  return data;
}

export * from './limsMicroApi';
