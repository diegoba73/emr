import { apiClient } from './apiClient';

export type NovedadAudiencia = 'all' | 'staff' | 'paciente';

export interface Novedad {
  id: number;
  titulo: string;
  cuerpo: string;
  fecha?: string | null;
  activo: boolean;
  audiencia: NovedadAudiencia;
  orden: number;
  created_at?: string;
  updated_at?: string;
}

export type NovedadWrite = Partial<
  Pick<Novedad, 'titulo' | 'cuerpo' | 'fecha' | 'activo' | 'audiencia' | 'orden'>
>;

function unwrapList<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === 'object' && Array.isArray((data as { results?: unknown }).results)) {
    return (data as { results: T[] }).results;
  }
  return [];
}

/** Activadas para el home (staff o paciente). */
export async function listNovedadesActivas(
  audiencia: 'staff' | 'paciente'
): Promise<Novedad[]> {
  const { data } = await apiClient.get('/novedades/', {
    params: { audiencia, activas: 1 },
  });
  return unwrapList<Novedad>(data);
}

/** ABM admin: todas. */
export async function listNovedadesAdmin(): Promise<Novedad[]> {
  const { data } = await apiClient.get('/novedades/');
  return unwrapList<Novedad>(data);
}

export async function createNovedad(body: NovedadWrite): Promise<Novedad> {
  const { data } = await apiClient.post('/novedades/', body);
  return data as Novedad;
}

export async function updateNovedad(id: number, body: NovedadWrite): Promise<Novedad> {
  const { data } = await apiClient.patch(`/novedades/${id}/`, body);
  return data as Novedad;
}

export async function deleteNovedad(id: number): Promise<void> {
  await apiClient.delete(`/novedades/${id}/`);
}
