/**
 * Novedades del home móvil — lectura desde `/api/novedades/` (ABM web solo admin).
 */
import { api } from './api';

export type AnnouncementAudience = 'staff' | 'paciente' | 'all';

export interface Announcement {
  id: string | number;
  title: string;
  body: string;
  date?: string | null;
  active: boolean;
  audiences?: AnnouncementAudience[];
}

type NovedadApi = {
  id: number;
  titulo: string;
  cuerpo: string;
  fecha?: string | null;
  activo: boolean;
  audiencia: AnnouncementAudience;
};

function unwrapList(data: unknown): NovedadApi[] {
  if (Array.isArray(data)) return data as NovedadApi[];
  if (data && typeof data === 'object' && Array.isArray((data as { results?: unknown }).results)) {
    return (data as { results: NovedadApi[] }).results;
  }
  return [];
}

export async function fetchActiveAnnouncements(
  audience: AnnouncementAudience = 'all',
): Promise<Announcement[]> {
  const audiencia = audience === 'paciente' ? 'paciente' : 'staff';
  const data = await api<unknown>(`/novedades/?audiencia=${audiencia}&activas=1`);
  return unwrapList(data).map((n) => ({
    id: n.id,
    title: n.titulo,
    body: n.cuerpo,
    date: n.fecha,
    active: n.activo,
    audiences: [n.audiencia],
  }));
}

/** @deprecated Usar fetchActiveAnnouncements. */
export function getActiveAnnouncements(
  _audience: AnnouncementAudience = 'all',
): Announcement[] {
  return [];
}
