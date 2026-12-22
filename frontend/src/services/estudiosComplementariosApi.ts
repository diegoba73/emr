import { apiClient as api } from './apiClient';
import type { AxiosResponse } from 'axios';
import type {
  AgregarArchivoEstudioPayload,
  AgendarTurnoEstudioDesdeAgendaPayload,
  AsignarTurnoEstudioPayload,
  ArchivoEstudioComplementario,
  CreateEstudioComplementarioPayload,
  EstudioComplementario,
  InformeEstudioComplementario,
  MarcarRealizadoEstudioPayload,
  ReprogramarTurnoEstudioPayload,
  SubirArchivoEstudioPayload,
  TipoEstudioComplementario,
  UpdateEstudioComplementarioPayload,
} from '../types/estudios';
import type { ApiResponse } from '../types';

export interface ListEstudiosParams {
  paciente?: number;
  paciente_id?: number;
  estado?: string;
  practica?: string;
  tipo_actividad?: string;
  search?: string;
  page?: number;
  /** A5: filtra en servidor antes de paginar */
  bandeja?: string;
  /** YYYY-MM-DD — mismo criterio que bandejas-resumen */
  fecha_desde?: string;
  fecha_hasta?: string;
}

async function fetchAllPages<T>(initialPath: string, params?: Record<string, string | number>): Promise<T[]> {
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
  while (path && seen.size < 8) {
    if (seen.has(path)) break;
    seen.add(path);
    const response: AxiosResponse<ApiResponse<T> | T[]> = await api.get(path);
    const body = response.data;
    if (Array.isArray(body)) {
      out.push(...body);
      break;
    }
    if (body?.results) out.push(...body.results);
    const next = body?.next;
    if (!next) break;
    try {
      const u = new URL(next, api.defaults.baseURL || undefined);
      path = u.pathname.replace(/^\/api/, '') + u.search;
    } catch {
      break;
    }
  }
  return out;
}

export const listTiposEstudioComplementario = async (): Promise<TipoEstudioComplementario[]> => {
  return fetchAllPages<TipoEstudioComplementario>('/estudios-complementarios/tipos/', {
    page_size: 200,
  });
};

/**
 * M08c: profesionales y salas habilitados para UN tipo de estudio (catálogo de agenda interna).
 * Lee las rutas locales fijas filtradas por `tipo_estudio` y recorre todas las páginas
 * (no sigue `next` como URL: solo lo usa para saber si hay otra página). Si falta una página,
 * la respuesta no es válida o se supera el tope, falla entera: nunca devuelve una lista parcial.
 */
export interface ElegiblesAgendaEstudio {
  tipoEstudio: number;
  medicos: number[];
  salas: number[];
}

const CATALOGO_AGENDA_PAGE_SIZE = 200;
const CATALOGO_AGENDA_MAX_PAGINAS = 8;

export class CatalogoAgendaIncompletoError extends Error {
  constructor() {
    super('No se pudo cargar el catálogo de agenda del estudio.');
    this.name = 'CatalogoAgendaIncompletoError';
  }
}

function idPositivo(v: unknown): number | null {
  return typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : null;
}

async function leerCatalogoAgendaPorTipo(
  ruta: '/estudios-complementarios/medico-tipos/' | '/estudios-complementarios/tipo-salas/',
  campo: 'medico' | 'recurso',
  tipoEstudioId: number
): Promise<number[]> {
  const ids = new Set<number>();
  for (let page = 1; page <= CATALOGO_AGENDA_MAX_PAGINAS; page += 1) {
    const response: AxiosResponse<unknown> = await api.get(ruta, {
      params: { tipo_estudio: tipoEstudioId, page_size: CATALOGO_AGENDA_PAGE_SIZE, page },
    });
    const body = response?.data;
    let filas: unknown[];
    let hayMas: boolean;
    if (Array.isArray(body)) {
      filas = body;
      hayMas = false;
    } else if (body && typeof body === 'object') {
      const { results, next } = body as { results?: unknown; next?: unknown };
      if (!Array.isArray(results) || (next != null && typeof next !== 'string')) {
        throw new CatalogoAgendaIncompletoError();
      }
      filas = results;
      hayMas = Boolean(next);
    } else {
      throw new CatalogoAgendaIncompletoError();
    }
    for (const fila of filas) {
      if (!fila || typeof fila !== 'object') throw new CatalogoAgendaIncompletoError();
      const row = fila as Record<string, unknown>;
      const tipo = idPositivo(row.tipo_estudio);
      const id = idPositivo(row[campo]);
      if (tipo === null || id === null) throw new CatalogoAgendaIncompletoError();
      // Defensa: el servidor ya filtra por tipo; filas de otro tipo no habilitan nada.
      if (tipo === tipoEstudioId) ids.add(id);
    }
    if (!hayMas) return Array.from(ids);
    // Anuncia otra página pero no trajo filas: no avanzar en falso (evita ciclos).
    if (filas.length === 0) throw new CatalogoAgendaIncompletoError();
  }
  // Más páginas que el tope: no truncar en silencio.
  throw new CatalogoAgendaIncompletoError();
}

export const listElegiblesAgendaEstudio = async (
  tipoEstudioId: number
): Promise<ElegiblesAgendaEstudio> => {
  if (idPositivo(tipoEstudioId) === null) throw new CatalogoAgendaIncompletoError();
  const [medicos, salas] = await Promise.all([
    leerCatalogoAgendaPorTipo('/estudios-complementarios/medico-tipos/', 'medico', tipoEstudioId),
    leerCatalogoAgendaPorTipo('/estudios-complementarios/tipo-salas/', 'recurso', tipoEstudioId),
  ]);
  return { tipoEstudio: tipoEstudioId, medicos, salas };
};

export const listEstudiosComplementarios = async (
  params?: ListEstudiosParams
): Promise<EstudioComplementario[]> => {
  // A5: el filtro `bandeja` se aplica en servidor antes de paginar; se recorren páginas.
  return fetchAllPages<EstudioComplementario>('/estudios-complementarios/', {
    page_size: 100,
    ...(params || {}),
  });
};

export const getBandejasResumenEstudios = async (
  params?: Omit<ListEstudiosParams, 'bandeja' | 'page'>
): Promise<Record<string, number>> => {
  const response = await api.get('/estudios-complementarios/bandejas-resumen/', {
    params,
  });
  return response.data || {};
};

export const getEstudioComplementario = async (
  id: number
): Promise<EstudioComplementario> => {
  const response = await api.get(`/estudios-complementarios/${id}/`);
  return response.data;
};

export const createEstudioComplementario = async (
  payload: CreateEstudioComplementarioPayload
): Promise<EstudioComplementario> => {
  const response = await api.post('/estudios-complementarios/', payload);
  return response.data;
};

export const updateEstudioComplementario = async (
  id: number,
  payload: UpdateEstudioComplementarioPayload
): Promise<EstudioComplementario> => {
  const response = await api.patch(`/estudios-complementarios/${id}/`, payload);
  return response.data;
};

export const marcarRealizadoEstudio = async (
  id: number,
  payload?: MarcarRealizadoEstudioPayload
): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/marcar-realizado/`, payload || {});
  return response.data;
};

export const cerrarCirugiaEstudio = async (id: number): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/cerrar/`, {});
  return response.data;
};

export const listProcedimientosCatalogoQuirurgicos = async (): Promise<
  { id: number; nombre: string; clasificacion_quirurgica?: string }[]
> => {
  return fetchAllPages('/procedimientos-catalogo/', {
    page_size: 200,
    clasificacion_quirurgica: 'QUIRURGICO',
    activo: 'true',
  });
};

export const listProcedimientosCatalogoNoQuirurgicos = async (): Promise<
  { id: number; nombre: string; clasificacion_quirurgica?: string }[]
> => {
  // Catálogo vivo: mayoría SIN_ASIGNAR; excluir QUIRURGICO (alta CIRUGIA usa catálogo jerárquico).
  const rows = await fetchAllPages<{
    id: number;
    nombre: string;
    clasificacion_quirurgica?: string;
  }>('/procedimientos-catalogo/', {
    page_size: 200,
    activo: 'true',
  });
  return rows.filter((p) => p.clasificacion_quirurgica !== 'QUIRURGICO');
};

export const asignarTurnoEstudio = async (
  id: number,
  payload: AsignarTurnoEstudioPayload
): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/asignar-turno/`, payload);
  return response.data;
};

/**
 * M08: reasignar el turno de UNA sesión real tras «No asistiré» (asignar-turno + sesion_id).
 * El canal/cobertura se conservan en el servidor; si se envían deben coincidir.
 */
export const reasignarTurnoSesionEstudio = async (
  id: number,
  sesionId: number,
  payload: Omit<AsignarTurnoEstudioPayload, 'sesion_id'>
): Promise<EstudioComplementario> =>
  asignarTurnoEstudio(id, { ...payload, sesion_id: sesionId });

export const reprogramarTurnoEstudio = async (
  id: number,
  payload: ReprogramarTurnoEstudioPayload
): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/reprogramar-turno/`, payload);
  return response.data;
};

/** Crea estudio (si hace falta) y asigna turno de sala en un paso — turnera. */
export const agendarTurnoEstudioDesdeAgenda = async (
  payload: AgendarTurnoEstudioDesdeAgendaPayload
): Promise<EstudioComplementario> => {
  const response = await api.post('/estudios-complementarios/agendar-turno/', payload);
  return response.data;
};

export const anularEstudio = async (
  id: number,
  motivo_anulacion: string
): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/anular/`, {
    motivo_anulacion,
  });
  return response.data;
};

export const entregarEstudio = async (id: number): Promise<EstudioComplementario> => {
  const response = await api.post(`/estudios-complementarios/${id}/entregar/`);
  return response.data;
};

export interface SugerirInformeEstudioResponse {
  texto: string;
  fuente: 'reglas' | 'medgemma' | string;
  marcado_sugerencia?: boolean;
  modelo?: string;
  vacio?: boolean;
  detalle?: Record<string, unknown>;
}

/** Borrador de informe (plantilla y/o MedGemma). No persiste. */
export const sugerirInformeEstudio = async (
  estudioId: number,
  payload?: { notas_medico?: string; prefer_medgemma?: boolean }
): Promise<SugerirInformeEstudioResponse> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/sugerir-informe/`,
    payload || {}
  );
  return response.data;
};

export const listArchivosEstudio = async (
  estudioId: number
): Promise<ArchivoEstudioComplementario[]> => {
  const response = await api.get(`/estudios-complementarios/${estudioId}/archivos/`);
  return response.data;
};

export const agregarArchivoEstudio = async (
  estudioId: number,
  payload: AgregarArchivoEstudioPayload
): Promise<ArchivoEstudioComplementario> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/agregar-archivo/`,
    payload
  );
  return response.data;
};

export const subirArchivoEstudio = async (
  estudioId: number,
  payload: SubirArchivoEstudioPayload
): Promise<ArchivoEstudioComplementario> => {
  const form = new FormData();
  form.append('archivo', payload.archivo);
  if (payload.titulo) form.append('titulo', payload.titulo);
  if (payload.tipo_archivo) form.append('tipo_archivo', payload.tipo_archivo);
  if (payload.tipo_rol) form.append('tipo_rol', payload.tipo_rol);
  if (payload.descripcion) form.append('descripcion', payload.descripcion);
  if (payload.orden != null) form.append('orden', String(payload.orden));
  if (payload.es_principal != null) form.append('es_principal', String(payload.es_principal));
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/subir-archivo/`,
    form
  );
  return response.data;
};

export const quitarArchivoEstudio = async (
  estudioId: number,
  archivoEstudioId: number
): Promise<{
  ok: boolean;
  archivo_estudio_id: number;
  archivo_medico_id: number;
  archivo_medico_eliminado: boolean;
}> => {
  const response = await api.post(`/estudios-complementarios/${estudioId}/quitar-archivo/`, {
    archivo_estudio_id: archivoEstudioId,
  });
  return response.data;
};

export const downloadArchivoEstudio = async (
  estudioId: number,
  archivoEstudioId: number
): Promise<Blob> => {
  const response = await api.get(
    `/estudios-complementarios/${estudioId}/archivos/${archivoEstudioId}/download/`,
    { responseType: 'blob' }
  );
  return response.data;
};

export const listInformesEstudio = async (
  estudioId: number
): Promise<InformeEstudioComplementario[]> => {
  const response = await api.get(`/estudios-complementarios/${estudioId}/informes/`);
  return response.data;
};

export const crearInformeEstudio = async (
  estudioId: number,
  payload: { texto?: string; tipo?: 'PRELIMINAR' | 'FINAL' }
): Promise<InformeEstudioComplementario> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/informes/`,
    payload
  );
  return response.data;
};

export const emitirInformeEstudio = async (
  estudioId: number,
  informeId: number
): Promise<InformeEstudioComplementario> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/informes/${informeId}/emitir/`
  );
  return response.data;
};

export const validarInformeEstudio = async (
  estudioId: number,
  informeId: number
): Promise<InformeEstudioComplementario> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/informes/${informeId}/validar/`
  );
  return response.data;
};

export const downloadInformeEstudioPdf = async (
  estudioId: number,
  informeId: number
): Promise<Blob> => {
  const response = await api.get(
    `/estudios-complementarios/${estudioId}/informes/${informeId}/download-pdf/`,
    { responseType: 'blob' }
  );
  return response.data;
};

export const rectificarInformeEstudio = async (
  estudioId: number,
  informeId: number,
  payload: { motivo_rectificacion: string; texto?: string }
): Promise<InformeEstudioComplementario> => {
  const response = await api.post(
    `/estudios-complementarios/${estudioId}/informes/${informeId}/rectificar/`,
    payload
  );
  return response.data;
};

/** Descarga protegida vía blob (sin /media/). */
export async function triggerBlobDownload(
  blob: Blob,
  filename: string
): Promise<void> {
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename || 'archivo';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}


export const enviarInformeEstudio = async (estudioId: number, informeId: number): Promise<void> => {
  await api.post(`/estudios-complementarios/${estudioId}/informes/${informeId}/enviar/`, {}, { timeout: 60000 });
};
