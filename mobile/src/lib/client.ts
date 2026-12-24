export class ApiError extends Error {
  status: number;
  /** Errores por campo (p. ej. `{ password: '...' }`) cuando el servidor los informa. */
  fields: Record<string, string>;
  constructor(message: string, status: number, fields: Record<string, string> = {}) {
    super(message);
    this.status = status;
    this.fields = fields;
  }
}

const textos = (value: unknown): string[] =>
  (Array.isArray(value) ? value.flat(2) : [value]).filter(
    (v): v is string => typeof v === 'string' && v.trim().length > 0
  ).map((v) => v.trim());

/** `{ details: { campo: [msg] } }` (registro) o errores DRF planos `{ campo: [msg] }`. */
export function fieldErrorsFromBody(data: unknown): Record<string, string> {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return {};
  const body = data as Record<string, unknown>;
  const source =
    body.details && typeof body.details === 'object' && !Array.isArray(body.details)
      ? (body.details as Record<string, unknown>)
      : body;
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(source)) {
    if (key === 'detail' || key === 'error' || key === 'details' || key === 'non_field_errors') continue;
    const parts = textos(value);
    if (parts.length) out[key] = parts.join(' ');
  }
  return out;
}

function messageFromBody(data: unknown, fallback: string): string {
  if (typeof data === 'string' && data.trim()) return data.trim();
  if (!data || typeof data !== 'object') return fallback;
  const body = data as Record<string, unknown>;
  if (typeof body.detail === 'string' && body.detail.trim()) return body.detail.trim();
  if (body.details !== undefined) {
    const detalle = [
      ...textos(Array.isArray(body.details) || typeof body.details === 'string' ? body.details : []),
      ...textos((body.details as Record<string, unknown> | null)?.non_field_errors),
      ...Object.values(fieldErrorsFromBody(data)),
    ];
    if (detalle.length) return detalle.join(' ');
  }
  if (typeof body.error === 'string' && body.error.trim()) return body.error.trim();
  if (Array.isArray(body.detail)) {
    const parts = body.detail.filter((v): v is string => typeof v === 'string' && v.trim().length > 0);
    if (parts.length) return parts.join(' ');
  }
  if (Array.isArray(data)) {
    const parts = data.filter((v): v is string => typeof v === 'string' && v.trim().length > 0);
    if (parts.length) return parts.join(' ');
  }
  const fieldErrors = Object.values(body).flat().filter((v): v is string => typeof v === 'string' && v.trim().length > 0);
  if (fieldErrors.length) return fieldErrors.join(' ');
  return fallback;
}

export type ClientOptions = {
  timeoutMs?: number;
};

export const MSG_CONEXION_SEGURA = 'La conexión segura de la app todavía no está configurada.';
export const MSG_SIN_CONEXION = 'No se pudo conectar. Verificá tu conexión e intentá nuevamente.';
export const MSG_SESION_CAMBIADA = 'La sesión cambió. Volvé a consultar.';

const LOCAL_HTTP = /^http:\/\/(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?::\d+)?\//;

/** HTTPS siempre; HTTP solo a una IP de red local y solo si se habilitó en desarrollo. */
export function origenPermitido(base: string, allowLocalHttp = false): boolean {
  return base.startsWith('https://') || (allowLocalHttp && LOCAL_HTTP.test(base));
}

/** Ruta relativa al mismo origen configurado (nunca otra URL ni `//host`). */
export function rutaRelativa(path: string): boolean {
  return path.startsWith('/') && !path.startsWith('//') && !path.includes('://') && !/[\s\\]/.test(path);
}

function fallbackPorStatus(status: number): string {
  return status === 401 ? 'La sesión venció. Iniciá sesión nuevamente.' :
    status === 403 ? 'No tenés permiso para realizar esta acción.' :
    status === 404 ? 'No se encontró lo solicitado.' :
    'No se pudo completar la operación. Intentá nuevamente.';
}

export function createClient(
  base: string,
  getToken: () => string | null,
  onUnauthorized: () => void,
  fetcher: typeof fetch = fetch,
  allowLocalHttp = false,
) {
  return async function request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
    options?: ClientOptions,
  ): Promise<T> {
    if (!origenPermitido(base, allowLocalHttp) || !path.startsWith('/') || path.startsWith('//')) {
      throw new ApiError(MSG_CONEXION_SEGURA, 0);
    }
    const controller = new AbortController();
    const timeoutMs = options?.timeoutMs ?? 15000;
    const timeout = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const token = getToken();
      const response = await fetcher(`${base.replace(/\/$/, '')}${path}`, {
        method, redirect: 'error', signal: controller.signal,
        headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      });
      const data = response.status === 204 ? null : await response.json().catch(() => null);
      if (!response.ok) {
        if (response.status === 401) onUnauthorized();
        throw new ApiError(messageFromBody(data, fallbackPorStatus(response.status)), response.status, fieldErrorsFromBody(data));
      }
      return data as T;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(MSG_SIN_CONEXION, 0);
    } finally { clearTimeout(timeout); }
  };
}

/**
 * Subida multipart (comprobantes, fotos de pedidos) con las mismas garantías que
 * `createClient`: origen HTTPS configurado, ruta relativa, sin redirecciones y con
 * timeout. `sigueVigente` se evalúa al terminar y ANTES de actuar sobre un 401, para
 * que una respuesta vieja nunca cierre otra sesión (misma clínica u otra).
 */
export function createUploader(
  base: string,
  getToken: () => string | null,
  onUnauthorized: () => void,
  sigueVigente: () => boolean,
  fetcher: typeof fetch = fetch,
  allowLocalHttp = false,
) {
  return async function upload<T>(path: string, form: FormData, options?: ClientOptions): Promise<T> {
    if (!origenPermitido(base, allowLocalHttp) || !rutaRelativa(path)) {
      throw new ApiError(MSG_CONEXION_SEGURA, 0);
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), options?.timeoutMs ?? 60000);
    try {
      const token = getToken();
      const response = await fetcher(`${base.replace(/\/$/, '')}${path}`, {
        method: 'POST', redirect: 'error', signal: controller.signal,
        headers: { Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: form,
      });
      const data = response.status === 204 ? null : await response.json().catch(() => null);
      if (!sigueVigente()) throw new ApiError(MSG_SESION_CAMBIADA, 0);
      if (!response.ok) {
        if (response.status === 401) onUnauthorized();
        throw new ApiError(messageFromBody(data, fallbackPorStatus(response.status)), response.status, fieldErrorsFromBody(data));
      }
      return data as T;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(MSG_SIN_CONEXION, 0);
    } finally { clearTimeout(timeout); }
  };
}

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

export function base64DesdeBytes(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i += 3) {
    const a = bytes[i], b = bytes[i + 1], c = bytes[i + 2];
    const n = (a << 16) | ((b ?? 0) << 8) | (c ?? 0);
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] +
      (b === undefined ? '=' : B64[(n >> 6) & 63]) + (c === undefined ? '=' : B64[n & 63]);
  }
  return out;
}

/** Tipo real por firma (no por encabezado): solo PNG o JPEG. */
export function tipoImagenPorFirma(bytes: Uint8Array): 'image/png' | 'image/jpeg' | null {
  if (bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47 &&
    bytes[4] === 0x0d && bytes[5] === 0x0a && bytes[6] === 0x1a && bytes[7] === 0x0a) return 'image/png';
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'image/jpeg';
  return null;
}

export const MSG_IMAGEN_INVALIDA = 'No se pudo mostrar el comprobante. Intentá nuevamente.';

/**
 * Accept de la descarga del comprobante (TURNOS-M06b). DRF negocia el contenido
 * ANTES del GET con sus renderers JSON: sin `application/json` responde 406. El
 * cuerpo igual se valida por firma (PNG/JPEG), así que un JSON 200 se rechaza.
 * Este mismo literal se prueba contra la API Django en `test_turnos_m06b.py`.
 */
export const ACCEPT_DESCARGA_IMAGEN = 'application/json, image/png, image/jpeg';

/**
 * Descarga autenticada de una imagen (comprobante) a memoria, para verla en pantalla
 * sin guardarla en el dispositivo ni poner credenciales en la URL. Mismo origen,
 * HTTPS, sin redirecciones, timeout, tope de tamaño y tipo verificado por firma.
 */
export function createImageDownloader(
  base: string,
  getToken: () => string | null,
  onUnauthorized: () => void,
  sigueVigente: () => boolean,
  fetcher: typeof fetch = fetch,
  allowLocalHttp = false,
) {
  return async function download(
    path: string,
    options?: ClientOptions & { maxBytes?: number },
  ): Promise<{ dataUri: string; tipo: 'image/png' | 'image/jpeg' }> {
    if (!origenPermitido(base, allowLocalHttp) || !rutaRelativa(path)) {
      throw new ApiError(MSG_CONEXION_SEGURA, 0);
    }
    const maxBytes = options?.maxBytes ?? 8 * 1024 * 1024;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), options?.timeoutMs ?? 30000);
    try {
      const token = getToken();
      const response = await fetcher(`${base.replace(/\/$/, '')}${path}`, {
        method: 'GET', redirect: 'error', signal: controller.signal,
        headers: { Accept: ACCEPT_DESCARGA_IMAGEN, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (!sigueVigente()) throw new ApiError(MSG_SESION_CAMBIADA, 0);
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        if (!sigueVigente()) throw new ApiError(MSG_SESION_CAMBIADA, 0);
        if (response.status === 401) onUnauthorized();
        throw new ApiError(messageFromBody(data, fallbackPorStatus(response.status)), response.status);
      }
      const declarado = Number(response.headers.get('content-length') || 0);
      if (declarado > maxBytes) throw new ApiError(MSG_IMAGEN_INVALIDA, 0);
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (!sigueVigente()) throw new ApiError(MSG_SESION_CAMBIADA, 0);
      const tipo = tipoImagenPorFirma(bytes);
      if (!bytes.length || bytes.length > maxBytes || !tipo) throw new ApiError(MSG_IMAGEN_INVALIDA, 0);
      return { dataUri: `data:${tipo};base64,${base64DesdeBytes(bytes)}`, tipo };
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(MSG_SIN_CONEXION, 0);
    } finally { clearTimeout(timeout); }
  };
}
