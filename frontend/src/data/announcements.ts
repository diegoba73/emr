/**
 * @deprecated Las novedades viven en la API (`/api/novedades/`) y se gestionan
 * desde Administración → Novedades. Este archivo queda solo como referencia
 * histórica; el banner ya no lo usa.
 */

export type AnnouncementAudience = 'staff' | 'paciente' | 'all';

export interface Announcement {
  id: string;
  title: string;
  body: string;
  date?: string;
  active: boolean;
  audiences?: AnnouncementAudience[];
}

/** @deprecated Usar listNovedadesActivas. */
export const ANNOUNCEMENTS: Announcement[] = [];

/** @deprecated Usar listNovedadesActivas. */
export function getActiveAnnouncements(
  _audience: AnnouncementAudience = 'all',
): Announcement[] {
  return [];
}
