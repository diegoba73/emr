import { 
  Paciente, 
  Turno, 
  Medico, 
  Consulta, 
  ArchivoMedico,
  Solicitud,
  DiagnosticoCIE10,
  EstudioDiagnostico,
  ProcedimientoCatalogo,
  Medicamento,
  Especialidad,
  Recurso,
  Cama,
  InternacionCama,
  Sector,
  TipoExamen,
  Atencion,
} from '../types';
import { apiClient as api, API_BASE_URL } from './apiClient';
import { getSafeApiErrorMessage } from '../utils/apiError';

/**
 * Normaliza una URL absoluta a una ruta relativa para usar con la instancia de api
 * que ya tiene baseURL configurado. Evita duplicar /api/ en la URL.
 * 
 * @param url - URL absoluta o relativa (ej: 'http://localhost:8000/api/medicos/?page=2')
 * @returns Ruta relativa (ej: '/medicos/?page=2')
 */
const normalizeUrl = (url: string): string => {
  if (!url) return '';

  // DRF "next" suele ser absoluto (http://backend:8000/api/... o el host público).
  // Con REACT_APP_API_URL=/api hay que quedarse solo con pathname+search.
  let pathPart = url;
  if (pathPart.startsWith('http://') || pathPart.startsWith('https://')) {
    try {
      const parsed = new URL(pathPart);
      pathPart = `${parsed.pathname}${parsed.search}`;
    } catch {
      // ignore parse errors; fall through
    }
  }

  // baseURL del cliente ya incluye /api → quitar el prefijo /api
  if (pathPart.startsWith('/api/') || pathPart === '/api') {
    pathPart = pathPart.replace(/^\/api/, '') || '/';
  }

  if (!pathPart.startsWith('/')) {
    pathPart = `/${pathPart}`;
  }

  return pathPart;
};

// Re-exportar la instancia api para compatibilidad
export { api };

// Pacientes
export const getPacientes = async (): Promise<Paciente[]> => {
  try {
    const response = await api.get('/pacientes/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export type PacienteDuplicadoMatch = 'dni' | 'identidad';

export interface PacienteDuplicadoCandidato {
  match: PacienteDuplicadoMatch;
  paciente: Paciente;
}

export interface PacienteDuplicadoCheckResponse {
  bloquea_alta: boolean;
  resultados: PacienteDuplicadoCandidato[];
}

export const getCandidatosDuplicadoPaciente = async (params: {
  dni?: string;
  nombre?: string;
  apellido?: string;
  fecha_nacimiento?: string;
  exclude_id?: number;
}): Promise<PacienteDuplicadoCheckResponse> => {
  const response = await api.get('/pacientes/candidatos-duplicado/', { params });
  return response.data as PacienteDuplicadoCheckResponse;
};

export const createPaciente = async (pacienteData: Partial<Paciente>): Promise<Paciente> => {
  try {
    const response = await api.post('/pacientes/', pacienteData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updatePaciente = async (id: number, pacienteData: Partial<Paciente>): Promise<Paciente> => {
  try {
    const response = await api.patch(`/pacientes/${id}/`, pacienteData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deletePaciente = async (id: number): Promise<void> => {
  try {
    await api.delete(`/pacientes/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Médicos - SIEMPRE obtener TODOS los registros
export const getMedicos = async (): Promise<Medico[]> => {
  try {
    const response = await api.get('/medicos/', { params: { page_size: 500 } });
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allMedicos = [...response.data.results];
      let nextUrl = response.data.next;
      
      // Obtener todas las páginas si existen
      while (nextUrl) {
        const relativeUrl = normalizeUrl(nextUrl);
        const nextResponse = await api.get(relativeUrl);
        allMedicos = [...allMedicos, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      
      return allMedicos;
    }
    // Si no hay paginación, retornar directamente
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

// Turnos
export const getTurnos = async (): Promise<Turno[]> => {
  try {
    const response = await api.get('/turnos/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

/** Stamp liviano para sync multi-cliente (`GET /api/turnos/revision/`). */
export const getTurnosRevision = async (): Promise<string> => {
  const response = await api.get<{ revision: string }>('/turnos/revision/');
  return response.data?.revision ?? '0|0';
};

export const createTurno = async (turnoData: Partial<Turno>): Promise<Turno> => {
  try {
    const response = await api.post('/turnos/', turnoData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateTurno = async (id: number, turnoData: Partial<Turno>): Promise<Turno> => {
  try {
    const response = await api.patch(`/turnos/${id}/`, turnoData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteTurno = async (id: number): Promise<void> => {
  try {
    await api.delete(`/turnos/${id}/`);
  } catch (error) {
    throw error;
  }
};

export const confirmarTurno = async (id: number): Promise<Turno> => {
  try {
    const response = await api.post(`/turnos/${id}/confirmar/`, {});
    return response.data.turno ?? response.data;
  } catch (error) {
    throw error;
  }
};

export const cancelarTurno = async (id: number, motivo: string): Promise<Turno> => {
  try {
    const response = await api.post(`/turnos/${id}/cancelar/`, { motivo });
    return response.data.turno ?? response.data;
  } catch (error) {
    throw error;
  }
};

// Consultas
export const getConsultas = async (params?: { historia_clinica_id?: number; page_size?: number }): Promise<{ results: Consulta[]; count: number; next?: string; previous?: string }> => {
  try {
    const queryParams: Record<string, string | number> = { page_size: params?.page_size || 1000 };
    if (params?.historia_clinica_id) {
      queryParams.historia_clinica_id = params.historia_clinica_id;
    }
    const response = await api.get('/consultas/', { params: queryParams });
    
    // Si hay paginación, obtener todas las páginas
    if (response.data.results && response.data.next) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      
      return {
        results: allItems,
        count: response.data.count || allItems.length,
        next: undefined,
        previous: undefined,
      };
    }
    
    // Si no hay paginación, retornar como está
    if (response.data.results) {
      return response.data;
    }
    
    // Si es un array directo
    return {
      results: Array.isArray(response.data) ? response.data : [],
      count: Array.isArray(response.data) ? response.data.length : 0,
    };
  } catch (error) {
    throw error;
  }
};

export const getConsultaDetalle = async (id: number): Promise<import('../types').ConsultaDetalle> => {
  const response = await api.get(`/consultas/${id}/`);
  return response.data;
};

export const createConsulta = async (consultaData: Partial<Consulta>): Promise<Consulta> => {
  try {
    const response = await api.post('/consultas/', consultaData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateConsulta = async (id: number, consultaData: Partial<Consulta>): Promise<Consulta> => {
  try {
    const response = await api.patch(`/consultas/${id}/`, consultaData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteConsulta = async (id: number): Promise<void> => {
  try {
    await api.delete(`/consultas/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Archivos Médicos
export const getArchivosMedicos = async (): Promise<ArchivoMedico[]> => {
  try {
    const response = await api.get('/archivos-medicos/archivos/');
    return response.data.results || response.data;
  } catch {
    throw new Error('No se pudieron cargar los archivos médicos.');
  }
};

export const getArchivosPorPaciente = async (pacienteId: number): Promise<ArchivoMedico[]> => {
  try {
    // Usar parámetro paciente_id para compatibilidad
    const response = await api.get(`/archivos-medicos/archivos/`, {
      params: { paciente_id: pacienteId }
    });
    return response.data.results || response.data || [];
  } catch {
    throw new Error('No se pudieron cargar los archivos del paciente.');
  }
};

export const getArchivosPorConsulta = async (consultaId: number): Promise<ArchivoMedico[]> => {
  try {
    const response = await api.get(`/archivos-medicos/archivos/`, {
      params: { consulta: consultaId },
    });
    return response.data.results || response.data || [];
  } catch {
    throw new Error('No se pudieron cargar los archivos de la consulta.');
  }
};

export const getArchivosPorAtencion = async (atencionId: number): Promise<ArchivoMedico[]> => {
  try {
    const response = await api.get(`/archivos-medicos/archivos/`, {
      params: { atencion_id: atencionId },
    });
    return response.data.results || response.data || [];
  } catch {
    throw new Error('No se pudieron cargar los archivos de la atención.');
  }
};

export const createArchivoMedico = async (archivoData: FormData | Partial<ArchivoMedico>): Promise<ArchivoMedico> => {
  const isForm = typeof FormData !== 'undefined' && archivoData instanceof FormData;
  try {
    const response = await api.post('/archivos-medicos/archivos/', archivoData, {
      // No fijar Content-Type: apiClient lo limpia para FormData y axios agrega el boundary.
      headers: isForm ? undefined : { 'Content-Type': 'application/json' },
    });
    return response.data;
  } catch (err) {
    throw new Error(getSafeApiErrorMessage(err, 'No se pudo crear el archivo médico.'));
  }
};

export const updateArchivoMedico = async (id: number, archivoData: FormData | Partial<ArchivoMedico>): Promise<ArchivoMedico> => {
  const isForm = typeof FormData !== 'undefined' && archivoData instanceof FormData;
  try {
    const response = await api.patch(`/archivos-medicos/archivos/${id}/`, archivoData, {
      headers: isForm ? undefined : undefined,
    });
    return response.data;
  } catch (err) {
    throw new Error(getSafeApiErrorMessage(err, 'No se pudo actualizar el archivo médico.'));
  }
};

export const downloadArchivoMedico = async (id: number): Promise<Blob> => {
  try {
    const response = await api.get(`/archivos-medicos/archivos/${id}/download/`, {
      responseType: 'blob',
    });
    return response.data;
  } catch {
    throw new Error('No se pudo descargar el archivo médico.');
  }
};

export const getTiposArchivo = async (): Promise<{value: string, label: string}[]> => {
  try {
    const response = await api.get('/archivos-medicos/archivos/tipos_disponibles/');
    return response.data;
  } catch {
    throw new Error('No se pudieron cargar los tipos de archivo.');
  }
};

// Solicitudes
export const getSolicitudes = async (): Promise<Solicitud[]> => {
  try {
    const response = await api.get('/solicitudes/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export const getSolicitud = async (id: number): Promise<Solicitud> => {
  try {
    const response = await api.get(`/solicitudes/${id}/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

// Solicitudes genéricas EMR — lectura vía getSolicitudes/getSolicitud.
// Mutaciones legacy (create/update/delete/cambiar_estado/cancelar/reabrir/enviar_lims):
// admin-only o bloqueadas en backend (PERM-01). No invocar desde UI sin verificar rol.
export const createSolicitud = async (data: Partial<Solicitud>): Promise<Solicitud> => {
  try {
    const response = await api.post('/solicitudes/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateSolicitud = async (id: number, data: Partial<Solicitud>): Promise<Solicitud> => {
  try {
    const response = await api.patch(`/solicitudes/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Admin-only en backend (PERM-01). */
export const deleteSolicitud = async (id: number): Promise<void> => {
  try {
    await api.delete(`/solicitudes/${id}/`);
  } catch (error) {
    throw error;
  }
};

export const getSolicitudesPendientes = async (): Promise<Solicitud[]> => {
  try {
    const response = await api.get('/solicitudes/pendientes/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

/** Admin-only / bloqueado para roles clínicos (PERM-01). */
export const cambiarEstadoSolicitud = async (id: number, nuevoEstado: string): Promise<Solicitud> => {
  try {
    const response = await api.patch(`/solicitudes/${id}/cambiar_estado/`, {
      estado: nuevoEstado
    });
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Admin-only en backend (PERM-01). */
export const marcarSolicitudCompletada = async (id: number): Promise<Solicitud> => {
  try {
    const response = await api.post(`/solicitudes/${id}/marcar_como_completada/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Limitado por rol en backend; no expuesto en UI actual. */
export const cancelarSolicitud = async (id: number): Promise<Solicitud> => {
  try {
    const response = await api.post(`/solicitudes/${id}/cancelar/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Admin-only en backend (PERM-01). */
export const reabrirSolicitud = async (id: number): Promise<Solicitud> => {
  try {
    const response = await api.post(`/solicitudes/${id}/reabrir/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Admin-only: envío LIMS externo (PERM-01). No usar desde UI estándar. */
export const enviarSolicitudALims = async (id: number, data: { paneles?: (number|string)[]; tipos_examen?: (number|string)[] }): Promise<{ lims_id: string }> => {
  try {
    const response = await api.post(`/solicitudes/${id}/enviar_lims/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const getSolicitudesEstadisticas = async (): Promise<any> => {
  try {
    const response = await api.get('/solicitudes/estadisticas/');
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const getSolicitudesVencidas = async (): Promise<Solicitud[]> => {
  try {
    const response = await api.get('/solicitudes/vencidas/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export const getSolicitudesProximasVencer = async (): Promise<Solicitud[]> => {
  try {
    const response = await api.get('/solicitudes/proximas_vencer/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

// Médicos - CRUD (solo admin)
export const getMedico = async (id: number): Promise<Medico> => {
  try {
    const response = await api.get(`/medicos/${id}/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const createMedico = async (medicoData: Partial<Medico>): Promise<Medico> => {
  try {
    const response = await api.post('/medicos/', medicoData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateMedico = async (id: number, medicoData: Partial<Medico>): Promise<Medico> => {
  try {
    const response = await api.patch(`/medicos/${id}/`, medicoData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Sube o reemplaza la firma digital del médico (multipart, campo «firma»). */
export const uploadFirmaMedico = async (id: number, file: File): Promise<Medico> => {
  const formData = new FormData();
  formData.append('firma', file);
  try {
    const response = await api.post(`/medicos/${id}/firma/`, formData);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Quita la firma digital del médico. */
export const deleteFirmaMedico = async (id: number): Promise<Medico> => {
  try {
    const response = await api.delete(`/medicos/${id}/firma/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

/** Descarga autenticada de la firma (blob para preview o uso en documentos). */
export const downloadFirmaMedico = async (id: number): Promise<Blob> => {
  try {
    const response = await api.get(`/medicos/${id}/firma/download/`, {
      responseType: 'blob',
    });
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteMedico = async (id: number): Promise<void> => {
  try {
    await api.delete(`/medicos/${id}/`);
  } catch (error) {
    throw error;
  }
};

export const getProfesionales = async (): Promise<import('../types').Profesional[]> => {
  const response = await api.get('/profesionales/', { params: { page_size: 500 } });
  if (response.data.results) {
    let all = [...response.data.results];
    let nextUrl = response.data.next;
    while (nextUrl) {
      const relativeUrl = normalizeUrl(nextUrl);
      const nextResponse = await api.get(relativeUrl);
      all = [...all, ...nextResponse.data.results];
      nextUrl = nextResponse.data.next;
    }
    return all;
  }
  return response.data;
};

export const createProfesional = async (
  data: Partial<import('../types').Profesional> & { especialidad_id?: number }
): Promise<import('../types').Profesional> => {
  const response = await api.post('/profesionales/', data);
  return response.data;
};

export const updateProfesional = async (
  id: number,
  data: Partial<import('../types').Profesional> & { especialidad_id?: number }
): Promise<import('../types').Profesional> => {
  const response = await api.patch(`/profesionales/${id}/`, data);
  return response.data;
};

export const deleteProfesional = async (id: number): Promise<void> => {
  await api.delete(`/profesionales/${id}/`);
};

// Diagnósticos CIE-10 - CRUD (médicos y admin) - SIEMPRE obtener TODOS
export const getDiagnosticosCIE10 = async (): Promise<DiagnosticoCIE10[]> => {
  try {
    const response = await api.get('/diagnosticos-cie10/');
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

// Búsqueda de diagnósticos CIE-10
export const buscarDiagnosticosCIE10 = async (query: string): Promise<DiagnosticoCIE10[]> => {
  if (!query || query.trim().length < 2) {
    return [];
  }
  try {
    const trimmedQuery = query.trim();
    
    const response = await api.get('/diagnosticos-cie10/buscar/', {
      params: { q: trimmedQuery },
    });
    
    const data = response.data as any;
    let results: DiagnosticoCIE10[] = [];
    
    if (Array.isArray(data)) {
      results = data;
    } else if (Array.isArray(data?.results)) {
      results = data.results;
    } else {
      return [];
    }
    
    return results;
  } catch (error: unknown) {
    throw error;
  }
};

export const createDiagnosticoCIE10 = async (data: Partial<DiagnosticoCIE10>): Promise<DiagnosticoCIE10> => {
  try {
    const response = await api.post('/diagnosticos-cie10/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateDiagnosticoCIE10 = async (id: number, data: Partial<DiagnosticoCIE10>): Promise<DiagnosticoCIE10> => {
  try {
    const response = await api.patch(`/diagnosticos-cie10/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteDiagnosticoCIE10 = async (id: number): Promise<void> => {
  try {
    await api.delete(`/diagnosticos-cie10/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Estudios Diagnósticos - CRUD (médicos y admin) - SIEMPRE obtener TODOS
export const getEstudiosDiagnostico = async (): Promise<EstudioDiagnostico[]> => {
  try {
    const response = await api.get('/estudios-diagnosticos/');
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

export const createEstudioDiagnostico = async (data: Partial<EstudioDiagnostico>): Promise<EstudioDiagnostico> => {
  try {
    const response = await api.post('/estudios-diagnosticos/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateEstudioDiagnostico = async (id: number, data: Partial<EstudioDiagnostico>): Promise<EstudioDiagnostico> => {
  try {
    const response = await api.patch(`/estudios-diagnosticos/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteEstudioDiagnostico = async (id: number): Promise<void> => {
  try {
    await api.delete(`/estudios-diagnosticos/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Procedimientos Catálogo - CRUD (médicos y admin) - SIEMPRE obtener TODOS
export const getProcedimientosCatalogo = async (): Promise<ProcedimientoCatalogo[]> => {
  try {
    const response = await api.get('/procedimientos-catalogo/');
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

export const createProcedimientoCatalogo = async (data: Partial<ProcedimientoCatalogo>): Promise<ProcedimientoCatalogo> => {
  try {
    const response = await api.post('/procedimientos-catalogo/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateProcedimientoCatalogo = async (id: number, data: Partial<ProcedimientoCatalogo>): Promise<ProcedimientoCatalogo> => {
  try {
    const response = await api.patch(`/procedimientos-catalogo/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteProcedimientoCatalogo = async (id: number): Promise<void> => {
  try {
    await api.delete(`/procedimientos-catalogo/${id}/`);
  } catch (error) {
    throw error;
  }
};

const unwrapCatalogList = <T,>(data: any): T[] => {
  if (Array.isArray(data)) return data;
  if (data?.results) return data.results;
  return [];
};

export const getCirugiaEspecialidades = async (activo = true) => {
  const response = await api.get('/cirugia-especialidades/', {
    params: activo ? { activo: 'true' } : undefined,
  });
  return unwrapCatalogList(response.data);
};

export const createCirugiaEspecialidad = async (data: Record<string, unknown>) => {
  const response = await api.post('/cirugia-especialidades/', data);
  return response.data;
};

export const updateCirugiaEspecialidad = async (id: number, data: Record<string, unknown>) => {
  const response = await api.patch(`/cirugia-especialidades/${id}/`, data);
  return response.data;
};

export const deleteCirugiaEspecialidad = async (id: number) => {
  await api.delete(`/cirugia-especialidades/${id}/`);
};

export const getCirugiaProcedimientos = async (especialidad?: number, activo = true) => {
  const response = await api.get('/cirugia-procedimientos/', {
    params: {
      ...(activo ? { activo: 'true' } : {}),
      ...(especialidad ? { especialidad } : {}),
    },
  });
  return unwrapCatalogList(response.data);
};

export const createCirugiaProcedimiento = async (data: Record<string, unknown>) => {
  const response = await api.post('/cirugia-procedimientos/', data);
  return response.data;
};

export const updateCirugiaProcedimiento = async (id: number, data: Record<string, unknown>) => {
  const response = await api.patch(`/cirugia-procedimientos/${id}/`, data);
  return response.data;
};

export const deleteCirugiaProcedimiento = async (id: number) => {
  await api.delete(`/cirugia-procedimientos/${id}/`);
};

export const getCirugiaAbordajes = async (procedimiento?: number, activo = true) => {
  const response = await api.get('/cirugia-abordajes/', {
    params: {
      ...(activo ? { activo: 'true' } : {}),
      ...(procedimiento ? { procedimiento } : {}),
    },
  });
  return unwrapCatalogList(response.data);
};

export const createCirugiaAbordaje = async (data: Record<string, unknown>) => {
  const response = await api.post('/cirugia-abordajes/', data);
  return response.data;
};

export const updateCirugiaAbordaje = async (id: number, data: Record<string, unknown>) => {
  const response = await api.patch(`/cirugia-abordajes/${id}/`, data);
  return response.data;
};

export const deleteCirugiaAbordaje = async (id: number) => {
  await api.delete(`/cirugia-abordajes/${id}/`);
};

// Medicamentos - CRUD (médicos y admin) - SIEMPRE obtener TODOS
export const getMedicamentos = async (): Promise<Medicamento[]> => {
  try {
    const response = await api.get('/medicamentos/');
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

export const createMedicamento = async (data: Partial<Medicamento>): Promise<Medicamento> => {
  try {
    const response = await api.post('/medicamentos/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateMedicamento = async (id: number, data: Partial<Medicamento>): Promise<Medicamento> => {
  try {
    const response = await api.patch(`/medicamentos/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteMedicamento = async (id: number): Promise<void> => {
  try {
    await api.delete(`/medicamentos/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Especialidades - CRUD (médicos y admin) - SIEMPRE obtener TODAS
export const getEspecialidades = async (): Promise<Especialidad[]> => {
  try {
    const response = await api.get('/especialidades/');
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

export const createEspecialidad = async (data: Partial<Especialidad>): Promise<Especialidad> => {
  try {
    const response = await api.post('/especialidades/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateEspecialidad = async (id: number, data: Partial<Especialidad>): Promise<Especialidad> => {
  try {
    const response = await api.patch(`/especialidades/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteEspecialidad = async (id: number): Promise<void> => {
  try {
    await api.delete(`/especialidades/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Recursos físicos (consultorios, salas, hemodinamia, quirófanos) — solo admin escribe
export const getRecursos = async (): Promise<Recurso[]> => {
  try {
    const response = await api.get('/recursos/', { params: { page_size: 500 } });
    if (response.data.results) {
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      while (nextUrl) {
        const nextResponse = await api.get(normalizeUrl(nextUrl));
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      return allItems;
    }
    return Array.isArray(response.data) ? response.data : [];
  } catch (error) {
    throw error;
  }
};

export const createRecurso = async (data: Partial<Recurso>): Promise<Recurso> => {
  try {
    const response = await api.post('/recursos/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const updateRecurso = async (id: number, data: Partial<Recurso>): Promise<Recurso> => {
  try {
    const response = await api.patch(`/recursos/${id}/`, data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const deleteRecurso = async (id: number): Promise<void> => {
  try {
    // Baja lógica en backend (activo=False) para no cascader turnos históricos.
    await api.delete(`/recursos/${id}/`);
  } catch (error) {
    throw error;
  }
};

// Internación - Gestión de Camas
export const getCamas = async (sector?: string): Promise<Cama[]> => {
  try {
    const url = sector 
      ? `/internacion/camas/?sector=${sector}`
      : '/internacion/camas/';
    const response = await api.get(url);
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export const getCama = async (id: number): Promise<Cama> => {
  try {
    const response = await api.get(`/internacion/camas/${id}/`);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const getSectores = async (): Promise<Sector[]> => {
  try {
    const response = await api.get('/internacion/sectores/');
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export const createInternacion = async (data: {
  paciente: number;
  cama: number;
  medico: number | null;
  diagnostico_cie_id?: number | null;
  diagnostico_ingreso?: string;
}): Promise<InternacionCama> => {
  try {
    const response = await api.post('/internacion/internaciones/ingresar/', data);
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const darAltaInternacion = async (
  id: number,
  fecha_alta?: string,
  diagnostico_egreso?: string
): Promise<InternacionCama> => {
  try {
    const response = await api.post(`/internacion/internaciones/${id}/alta/`, {
      fecha_alta: fecha_alta || null,
      ...(diagnostico_egreso != null && diagnostico_egreso !== ''
        ? { diagnostico_egreso }
        : {}),
    });
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const getInternacion = async (id: number): Promise<InternacionCama> => {
  const response = await api.get(`/internacion/internaciones/${id}/`);
  return response.data;
};

export const getInternaciones = async (params?: { paciente?: number; historico?: boolean }): Promise<InternacionCama[]> => {
  try {
    const response = await api.get('/internacion/internaciones/', { params });
    return response.data.results || response.data;
  } catch (error) {
    throw error;
  }
};

export interface InternacionEvolucionesResponse {
  internacion_id: number;
  evolucion_diaria_hoy: boolean;
  atenciones: Atencion[];
}

export const getInternacionEvoluciones = async (internacionId: number): Promise<InternacionEvolucionesResponse> => {
  const response = await api.get(`/internacion/internaciones/${internacionId}/evoluciones/`);
  return response.data;
};

export const iniciarEvolucionDiariaInternacion = async (internacionId: number): Promise<Atencion> => {
  const response = await api.post(`/internacion/internaciones/${internacionId}/iniciar-evolucion/`);
  return response.data;
};

export const iniciarNotaInternacion = async (
  internacionId: number,
  tipoEvolucion: 'INTERCONSULTA' | 'NOTA_ENFERMERIA' = 'INTERCONSULTA',
): Promise<Atencion> => {
  const response = await api.post(`/internacion/internaciones/${internacionId}/iniciar-nota/`, {
    tipo_evolucion: tipoEvolucion,
  });
  return response.data;
};

export const updateInternacion = async (id: number, data: Partial<InternacionCama>): Promise<InternacionCama> => {
  try {
    const response = await api.patch(`/internacion/internaciones/${id}/`, data);
    return response.data;
  } catch (error: unknown) {
    throw error;
  }
};

export const moverPacienteCama = async (internacionId: number, camaDestinoId: number): Promise<{ message?: string; mensaje?: string }> => {
  try {
    const response = await api.post(`/internacion/internaciones/${internacionId}/mover-cama/`, {
      cama_id: camaDestinoId,
    });
    return response.data;
  } catch (error: unknown) {
    throw error;
  }
};

export const updateCama = async (id: number, data: Partial<Cama>): Promise<Cama> => {
  try {
    const response = await api.patch(`/internacion/camas/${id}/`, data);
    return response.data;
  } catch (error: unknown) {
    throw error;
  }
};

// Laboratorio - Tipos de Examen
// Documentos - Tipos de documento
export const getTiposDocumento = async (): Promise<Array<{ value: string; label: string }>> => {
  try {
    const response = await api.get('/documentos/tipos/');
    return response.data;
  } catch (error) {
    throw error;
  }
};

export const getTiposExamen = async (): Promise<TipoExamen[]> => {
  try {
    
    const response = await api.get('/laboratorio/tipos-examen/');
    
    
    // Si hay paginación, obtener todas las páginas
    if (response.data.results) {
      
      let allItems = [...response.data.results];
      let nextUrl = response.data.next;
      let pageCount = 1;
      
      while (nextUrl) {
        pageCount++;
        
        // Normalizar la URL para evitar duplicar /api/
        const relativeUrl = normalizeUrl(nextUrl);
        
        const nextResponse = await api.get(relativeUrl);
        allItems = [...allItems, ...nextResponse.data.results];
        nextUrl = nextResponse.data.next;
      }
      
      return allItems;
    }
    
    const result = Array.isArray(response.data) ? response.data : [];
    return result;
  } catch (error: unknown) {
    const err = error as { message?: string; response?: { status?: number; data?: unknown } };
    throw error;
  }
};
