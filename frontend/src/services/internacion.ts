/**
 * Servicio para gestión de infraestructura de internación (Sectores y Camas)
 */
import { api } from './apiService';
import { fetchAllItems, toPageResult, type PageResult } from './pagination';
import { Sector, Cama, InternacionCama, TipoDieta } from '../types';

// Tipo para respuestas paginadas de la API
interface PaginatedResponse<T> {
  results?: T[];
  count?: number;
  next?: string | null;
  previous?: string | null;
}

// ============================================================================
// SECTORES
// ============================================================================

/**
 * Obtiene todos los sectores
 */
export const getSectores = async (): Promise<Sector[]> => {
  try {
    return await fetchAllItems<Sector>('/internacion/sectores/');
  } catch (error) {
    console.error('Error fetching sectores:', error);
    throw error;
  }
};

/**
 * Crea un nuevo sector
 */
export const createSector = async (sectorData: { nombre: string }): Promise<Sector> => {
  try {
    const response = await api.post<Sector>('/internacion/sectores/', sectorData);
    return response.data;
  } catch (error) {
    console.error('Error creating sector:', error);
    throw error;
  }
};

/**
 * Actualiza un sector existente
 */
export const updateSector = async (id: number, sectorData: Partial<Sector>): Promise<Sector> => {
  try {
    const response = await api.patch<Sector>(`/internacion/sectores/${id}/`, sectorData);
    return response.data;
  } catch (error) {
    console.error('Error updating sector:', error);
    throw error;
  }
};

/**
 * Elimina un sector
 */
export const deleteSector = async (id: number): Promise<void> => {
  try {
    await api.delete(`/internacion/sectores/${id}/`);
  } catch (error) {
    console.error('Error deleting sector:', error);
    throw error;
  }
};

// ============================================================================
// CAMAS
// ============================================================================

/**
 * Obtiene todas las camas (opcionalmente filtradas por sector)
 */
export const getCamas = async (sector?: string | number): Promise<Cama[]> => {
  try {
    return await fetchAllItems<Cama>('/internacion/camas/', sector ? { sector } : undefined);
  } catch (error) {
    console.error('Error fetching camas:', error);
    throw error;
  }
};

/**
 * Obtiene una cama por ID
 */
export const getCama = async (id: number): Promise<Cama> => {
  try {
    const response = await api.get<Cama>(`/internacion/camas/${id}/`);
    return response.data;
  } catch (error) {
    console.error('Error fetching cama:', error);
    throw error;
  }
};

/**
 * Crea una nueva cama
 */
export const createCama = async (camaData: {
  nombre: string;
  sector: number;
  estado?: 'DISPONIBLE' | 'OCUPADA' | 'LIMPIEZA' | 'MANTENIMIENTO';
  aislada?: boolean;
}): Promise<Cama> => {
  try {
    // El serializer espera sector_id, no sector
    const response = await api.post<Cama>('/internacion/camas/', {
      nombre: camaData.nombre,
      sector_id: camaData.sector, // Mapear sector a sector_id
      estado: camaData.estado || 'DISPONIBLE',
      aislada: camaData.aislada || false,
    });
    return response.data;
  } catch (error) {
    console.error('Error creating cama:', error);
    throw error;
  }
};

/**
 * Actualiza una cama existente
 */
export const updateCama = async (
  id: number,
  camaData: {
    nombre?: string;
    sector?: number;
    estado?: 'DISPONIBLE' | 'OCUPADA' | 'LIMPIEZA' | 'MANTENIMIENTO';
    aislada?: boolean;
  }
): Promise<Cama> => {
  try {
    const payload: Record<string, unknown> = { ...camaData };
    if (camaData.sector !== undefined) {
      payload.sector_id = camaData.sector;
      delete payload.sector;
    }
    const response = await api.patch<Cama>(`/internacion/camas/${id}/`, payload);
    return response.data;
  } catch (error) {
    console.error('Error updating cama:', error);
    throw error;
  }
};

/**
 * Elimina una cama
 */
export const deleteCama = async (id: number): Promise<void> => {
  try {
    await api.delete(`/internacion/camas/${id}/`);
  } catch (error) {
    console.error('Error deleting cama:', error);
    throw error;
  }
};

// ============================================================================
// INTERNACIONES
// ============================================================================

/**
 * Obtiene todas las internaciones activas
 */
export const getInternacionesActivas = async (): Promise<InternacionCama[]> => {
  try {
    return await fetchAllItems<InternacionCama>('/internacion/internaciones/');
  } catch (error) {
    console.error('Error fetching internaciones activas:', error);
    throw error;
  }
};

/**
 * Crea una nueva internación (admitir paciente)
 */
export const createInternacion = async (data: {
  paciente: number;
  cama: number;
  medico?: number | null;
  diagnostico_ingreso?: string;
  diagnostico_cie_id?: number | null;
  atencion_origen?: number;
  motivo_ingreso?: string;
  tipo_dieta_id?: number | null;
  dieta_texto?: string;
}): Promise<InternacionCama> => {
  try {
    const response = await api.post<InternacionCama>('/internacion/internaciones/', data);
    return response.data;
  } catch (error) {
    console.error('Error creating internacion:', error);
    throw error;
  }
};

const unwrapList = <T>(data: T[] | PaginatedResponse<T>): T[] => {
  if (Array.isArray(data)) {
    return data;
  }
  const page = data as PaginatedResponse<T>;
  if (Array.isArray(page.results)) {
    return page.results;
  }
  return [];
};

export const getTiposDieta = async (todos = false): Promise<TipoDieta[]> => {
  const params = todos ? { todos: '1', page_size: 200 } : { page_size: 200 };
  const response = await api.get<TipoDieta[] | PaginatedResponse<TipoDieta>>(
    '/internacion/tipos-dieta/',
    { params },
  );
  return unwrapList(response.data);
};

export const createTipoDieta = async (data: Partial<TipoDieta>): Promise<TipoDieta> => {
  const response = await api.post<TipoDieta>('/internacion/tipos-dieta/', data);
  return response.data;
};

export const updateTipoDieta = async (id: number, data: Partial<TipoDieta>): Promise<TipoDieta> => {
  const response = await api.patch<TipoDieta>(`/internacion/tipos-dieta/${id}/`, data);
  return response.data;
};

export const deleteTipoDieta = async (id: number): Promise<void> => {
  await api.delete(`/internacion/tipos-dieta/${id}/`);
};

export interface RevistaEvolucionItem {
  atencion_id: number;
  estado_clinico: string;
  fecha_admision: string | null;
  medico_nombre: string | null;
  tipo_evolucion: string;
  tipo_evolucion_display: string;
  fecha_evolucion: string | null;
  subjetivo?: string | null;
  objetivo?: string | null;
  analisis?: string | null;
  plan?: string | null;
  signos_vitales_resumen?: string | null;
  diagnostico_actualizado?: string | null;
  plan_manejo?: string | null;
  observaciones?: string | null;
}

/** Dónde se pidió la orden (guardia, internación o ambulatorio previo). */
export type RevistaAmbitoPedido = 'GUARDIA' | 'INTERNACION' | 'AMBULATORIO';

export interface RevistaLabItem {
  id: number;
  numero: string | null;
  estado: string;
  origen_solicitud?: string | null;
  origen_display?: string | null;
  ambito?: RevistaAmbitoPedido;
  fecha_solicitud: string | null;
  /** YYYY-MM-DD — día de extracción; hoy y mañana no colisionan. */
  fecha_programada_toma?: string | null;
  es_de_hoy: boolean;
  tiene_resultados: boolean;
  resultados_visibles?: boolean;
  examenes: string[];
  paneles: string[];
  tipos_examen?: number[];
  paneles_resumen?: Array<{
    id: number;
    codigo?: string | null;
    nombre: string;
    tipos_examen_ids: number[];
  }>;
  orden_grupos_informe?: string[];
  resultados: Array<{
    id: number;
    tipo_examen?: number | null;
    tipo_examen_nombre?: string | null;
    tipo_examen_codigo?: string | null;
    tipo_examen_muestra_codigo?: string | null;
    valor_obtenido?: string | null;
    unidad?: string;
    estado?: string | null;
    es_patologico: boolean;
    /** Compat legacy. */
    examen: string | null;
    valor: string;
  }>;
}

export interface RevistaEstudioItem {
  id: number;
  estado: string;
  practica: string;
  tipo_nombre: string | null;
  fecha_solicitud: string | null;
  fecha_realizacion: string | null;
}

export interface RevistaMicroItem {
  id: number;
  numero: string | null;
  estado: string;
  origen_solicitud?: string | null;
  origen_display?: string | null;
  ambito?: RevistaAmbitoPedido;
  fecha_solicitud: string | null;
  fecha_programada_toma?: string | null;
  es_de_hoy: boolean;
  cultivo_nombre: string;
  muestra_nombre: string;
  tiene_informe_preliminar?: boolean;
  tiene_informe_final?: boolean;
}

export interface RevistaInternacionContexto {
  internacion_id: number;
  paciente_id: number;
  fecha_ingreso: string | null;
  diagnostico: string | null;
  tipo_dieta: string | null;
  dias_internacion: number | null;
  evolucion_hoy: RevistaEvolucionItem | null;
  evoluciones: RevistaEvolucionItem[];
  laboratorio: RevistaLabItem[];
  /** Pedidos de microbiología del episodio (cultivos). */
  microbiologia?: RevistaMicroItem[];
  estudios: RevistaEstudioItem[];
}

export const getRevistaInternacionContexto = async (
  internacionId: number,
): Promise<RevistaInternacionContexto> => {
  const response = await api.get<RevistaInternacionContexto>(
    `/internacion/internaciones/${internacionId}/contexto-revista/`,
  );
  return response.data;
};

const internacionHc = (internacionId: number, resource: string) =>
  `/internacion/internaciones/${internacionId}/${resource}/`;

export async function listHcResource<T>(internacionId: number, resource: string): Promise<T[]> {
  const response = await api.get<T[] | PaginatedResponse<T>>(internacionHc(internacionId, resource));
  return unwrapList(response.data);
}

export async function createHcResource<T>(
  internacionId: number,
  resource: string,
  data: Record<string, unknown>,
): Promise<T> {
  const response = await api.post<T>(internacionHc(internacionId, resource), data);
  return response.data;
}

export async function patchInternacionHcIngreso(
  internacionId: number,
  data: {
    alergias?: string;
    tiene_alergias?: boolean | null;
    anamnesis_ingreso?: string;
    examen_fisico_ingreso?: string;
    medicacion_habitual?: string;
    plan_estudio_tratamiento?: string;
    motivo_ingreso?: string;
    estado_civil?: string;
    familiar_nombre?: string;
    familiar_telefono?: string;
  },
): Promise<InternacionCama> {
  const response = await api.patch<InternacionCama>(
    `/internacion/internaciones/${internacionId}/`,
    data,
  );
  return response.data;
}

export async function deleteHcResource(internacionId: number, resource: string, id: number): Promise<void> {
  await api.delete(internacionHc(internacionId, `${resource.replace(/\/$/, '')}/${id}`));
}


// ============================================================================
// ALTA DE GESTIÓN (administrativa, la otorga la obra social)
// ============================================================================

export type EstadoGestion = 'INTERNADO' | 'EN_TRAMITE' | 'DE_ALTA' | 'ANTERIOR';

export interface GestionAltaItem {
  id: number;
  numero_internacion: string | null;
  paciente: number;
  paciente_nombre: string;
  paciente_dni: string | null;
  obra_social: string | null;
  numero_afiliado: string | null;
  cama_nombre: string;
  sector_nombre: string;
  fecha_ingreso: string;
  /** Cuándo dejó la cama. */
  fecha_alta: string | null;
  /** YYYY-MM-DD */
  fecha_alta_gestion: string | null;
  alta_gestion_observacion: string;
  alta_gestion_registrada_en: string | null;
  registrada_por_nombre: string | null;
  estado_gestion: EstadoGestion;
  estado_gestion_display: string;
  dias_tramite: number | null;
}

export interface GestionAltaPage extends PageResult<GestionAltaItem> {
  resumen: Partial<Record<EstadoGestion, number>>;
}

export const getGestionAltas = async (params: {
  estado?: EstadoGestion;
  search?: string;
  page?: number;
  page_size?: number;
}): Promise<GestionAltaPage> => {
  const response = await api.get('/internacion/gestion-altas/', { params });
  const resumen = (response.data as { resumen?: GestionAltaPage['resumen'] })?.resumen ?? {};
  return { ...toPageResult<GestionAltaItem>(response.data), resumen };
};

const altaGestionUrl = (id: number) => `/internacion/gestion-altas/${id}/alta-gestion/`;

export interface AltaGestionInput {
  fecha_alta_gestion: string;
  observacion: string;
}

export const registrarAltaGestion = async (id: number, data: AltaGestionInput): Promise<void> => {
  await api.post(altaGestionUrl(id), data);
};

export const corregirAltaGestion = async (id: number, data: AltaGestionInput): Promise<void> => {
  await api.patch(altaGestionUrl(id), data);
};

export const anularAltaGestion = async (id: number): Promise<void> => {
  await api.delete(altaGestionUrl(id));
};
