import { ApiError, ClientOptions, createClient, createImageDownloader, createUploader, MSG_SESION_CAMBIADA } from './client';
let token: string | null = null;
let unauthorized = () => {};
/** Sube con cada login, logout o cambio de institución, aunque se vuelva al token anterior. */
let epocaSesion = 0;
export const setToken = (value: string | null) => { epocaSesion++; token = value; };
export const getToken = () => token;
export const onUnauthorized = (handler: () => void) => { unauthorized = handler; };
let base = '';
let revision = 0;
export const setInstitution = (url: string) => { revision++; epocaSesion++; token = null; base = url; };
export const getApiBase = () => base;
/**
 * Vigencia de la sesión actual para operaciones largas (p. ej. registro push).
 * Solo guarda la época, nunca el token; sin sesión iniciada nunca es vigente.
 */
export function capturarVigenciaSesion(): () => boolean {
  const epoca = epocaSesion;
  const conSesion = token !== null && base !== '';
  return () => conSesion && epoca === epocaSesion;
}
const allowLocalHttp = () => __DEV__ && process.env.EXPO_PUBLIC_ALLOW_LOCAL_HTTP === 'true';

/** Institución y token con los que arrancó la petición: se revalidan al terminar. */
function capturarSesion() {
  const current = revision;
  const capturedToken = token;
  const sigueVigente = () => current === revision && capturedToken === token;
  // Un 401 de una petición vieja nunca cierra la sesión actual (misma clínica u otra).
  const on401 = () => { if (sigueVigente()) unauthorized(); };
  return { current, capturedToken, sigueVigente, on401 };
}

export async function api<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  options?: ClientOptions,
): Promise<T> {
  const s = capturarSesion();
  const client = createClient(base, () => s.capturedToken, s.on401, fetch, allowLocalHttp());
  const result = await client<T>(path, method, body, options);
  if (s.current !== revision) throw new Error('La institución cambió. Volvé a consultar.');
  if (s.capturedToken !== token) throw new ApiError(MSG_SESION_CAMBIADA, 0);
  return result;
}
export async function allPages<T>(path: string): Promise<T[]> {
  const pageRevision = revision;
  const rows: T[] = [];
  let next: string | null = path;
  while (next) {
    if (pageRevision !== revision) throw new Error('La institución cambió. Volvé a consultar.');
    const data: { results: T[]; next?: string } | T[] = await api(next);
    if (Array.isArray(data)) { rows.push(...data); break; }
    rows.push(...data.results);
    // Conservar siempre el origen móvil configurado; nunca enviar credenciales a URLs del paginador.
    next = data.next ? `${path.split('?')[0]}?${new URL(data.next, 'https://local.invalid').searchParams}` : null;
  }
  return rows;
}

/**
 * Multipart upload (p. ej. foto de pedido de estudio o comprobante). No fuerza
 * Content-Type JSON. Mismo origen HTTPS, sin redirecciones, con timeout y sin
 * filtrar datos en los errores.
 */
export async function apiUpload<T = unknown>(path: string, form: FormData, options?: ClientOptions): Promise<T> {
  const s = capturarSesion();
  const upload = createUploader(base, () => s.capturedToken, s.on401, s.sigueVigente, fetch, allowLocalHttp());
  const result = await upload<T>(path, form, options);
  if (s.current !== revision) throw new Error('La institución cambió. Volvé a consultar.');
  return result;
}

/** Imagen autenticada a memoria (data URI) para verla en pantalla, sin guardarla. */
export async function apiImagen(path: string, options?: ClientOptions & { maxBytes?: number }) {
  const s = capturarSesion();
  const download = createImageDownloader(base, () => s.capturedToken, s.on401, s.sigueVigente, fetch, allowLocalHttp());
  return download(path, options);
}
