/**
 * Política común de paginación DRF (`core.pagination.StandardResultsSetPagination`:
 * `page_size` por defecto 20, máximo 1000 por página).
 *
 * - `fetchPage`: UNA página; conserva `count`/`next` para que el consumidor pagine o busque.
 * - `fetchAllPages`: recorre `next`. Usar solo en listas acotadas (por paciente, atención,
 *   sector, catálogos chicos). Con `maxPages` informa `truncated` en vez de cortar en silencio.
 */
import type { AxiosInstance } from 'axios';
import { apiClient } from './apiClient';

export interface PageResult<T> {
  results: T[];
  count: number;
  next: string | null;
  previous: string | null;
}

export interface AllPagesResult<T> {
  items: T[];
  total: number;
  truncated: boolean;
}

/**
 * URL de `next`/`previous` (absoluta o con prefijo /api) → ruta relativa al baseURL del cliente.
 * DRF suele devolver `next` absoluto con el host interno (p. ej. http://backend:8000/api/...).
 */
export const toApiRelativeUrl = (url: string): string => {
  if (!url) return '';

  let pathPart = url;
  if (pathPart.startsWith('http://') || pathPart.startsWith('https://')) {
    try {
      const parsed = new URL(pathPart);
      pathPart = `${parsed.pathname}${parsed.search}`;
    } catch {
      // ignore parse errors; fall through
    }
  }

  if (pathPart.startsWith('/api/') || pathPart === '/api') {
    pathPart = pathPart.replace(/^\/api/, '') || '/';
  }

  if (!pathPart.startsWith('/')) {
    pathPart = `/${pathPart}`;
  }

  return pathPart;
};

/** Normaliza respuesta paginada (`{results,count,next}`) o lista plana. */
export function toPageResult<T>(data: unknown): PageResult<T> {
  if (Array.isArray(data)) {
    return { results: data as T[], count: data.length, next: null, previous: null };
  }
  const o = (data && typeof data === 'object' ? data : {}) as {
    results?: unknown;
    count?: unknown;
    next?: unknown;
    previous?: unknown;
  };
  const results = Array.isArray(o.results) ? (o.results as T[]) : [];
  return {
    results,
    count: typeof o.count === 'number' ? o.count : results.length,
    next: typeof o.next === 'string' && o.next ? o.next : null,
    previous: typeof o.previous === 'string' && o.previous ? o.previous : null,
  };
}

export async function fetchPage<T>(
  path: string,
  params?: Record<string, unknown>,
  client: AxiosInstance = apiClient,
): Promise<PageResult<T>> {
  const response = await client.get(path, params ? { params } : undefined);
  return toPageResult<T>(response.data);
}

export async function fetchAllPages<T>(
  path: string,
  params?: Record<string, unknown>,
  options: { maxPages?: number; client?: AxiosInstance } = {},
): Promise<AllPagesResult<T>> {
  const client = options.client ?? apiClient;
  const maxPages = options.maxPages ?? Number.POSITIVE_INFINITY;
  const first = await fetchPage<T>(path, params, client);
  const items = [...first.results];
  let total = first.count;
  let next = first.next;
  let pages = 1;
  while (next && pages < maxPages) {
    const page = await fetchPage<T>(toApiRelativeUrl(next), undefined, client);
    items.push(...page.results);
    total = page.count;
    next = page.next;
    pages += 1;
  }
  return { items, total, truncated: Boolean(next) };
}

/** Atajo para servicios que devuelven solo el array (listas acotadas). */
export async function fetchAllItems<T>(
  path: string,
  params?: Record<string, unknown>,
  client: AxiosInstance = apiClient,
): Promise<T[]> {
  const { items } = await fetchAllPages<T>(path, params, { client });
  return items;
}
