/**
 * Utilidad para manejar tokens CSRF
 */

const CSRF_COOKIE_CANDIDATES = [
  process.env.REACT_APP_CSRF_COOKIE_NAME || '',
  'emr_demo_csrftoken',
  'csrftoken',
].filter(Boolean);

export const getCSRFToken = (): string => {
  const cookies = document.cookie.split(';');
  for (const wanted of CSRF_COOKIE_CANDIDATES) {
    for (const cookie of cookies) {
      const [name, value] = cookie.trim().split('=');
      if (name === wanted) {
        return value || '';
      }
    }
  }
  return '';
};

/**
 * Bootstrap CSRF común a axios (`apiClient`) y `fetchWithCSRF`.
 * Orden: cookie → `GET {apiBaseUrl}/auth/csrf-token/` (llama a `get_token`, setea cookie y
 * devuelve `{csrftoken}`) → `GET {apiBaseUrl}/` (bootstrap histórico del cliente axios).
 * Nunca lanza: sin token, la petición sigue y el backend responde 403 si corresponde.
 */
export const ensureCSRFToken = async (apiBaseUrl: string): Promise<string> => {
  let csrfToken = getCSRFToken();
  if (csrfToken) return csrfToken;
  const base = (apiBaseUrl || '').replace(/\/+$/, '');
  try {
    const csrfResponse = await fetch(`${base}/auth/csrf-token/`, {
      method: 'GET',
      credentials: 'include',
    });
    if (csrfResponse.ok) {
      const data = await csrfResponse.json().catch(() => null);
      csrfToken = (data && typeof data.csrftoken === 'string' && data.csrftoken) || getCSRFToken();
    }
  } catch {
    // Error de conexión: lo detecta la petición principal.
  }
  if (csrfToken) return csrfToken;
  try {
    await fetch(`${base}/`, { method: 'GET', credentials: 'include' });
    csrfToken = getCSRFToken();
  } catch {
    // idem
  }
  return csrfToken;
};

export const fetchWithCSRF = async (url: string, options: RequestInit = {}): Promise<Response> => {
  try {
    const baseUrl = url.split('/api/')[0] + '/api';
    const csrfToken = await ensureCSRFToken(baseUrl);

    const isForm = typeof FormData !== 'undefined' && options.body instanceof FormData;
    // FormData: el runtime pone multipart + boundary.
    const headers: HeadersInit = {
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
      ...(csrfToken && { 'X-CSRFToken': csrfToken }),
      ...options.headers,
    };
    
    
    // Hacer la petición con CSRF
    const response = await fetch(url, {
      ...options,
      headers,
      credentials: 'include',
    });

    return response;
  } catch (error: any) {
    
    // Detectar errores de conexión y proporcionar mensaje más claro
    if (error.message === 'Failed to fetch' || 
        error.message?.includes('ERR_CONNECTION_RESET') ||
        error.message?.includes('NetworkError') ||
        error.name === 'TypeError') {
      const connectionError = new Error(
        'No se pudo conectar con el servidor. Verifica que el backend esté corriendo en http://localhost:8000'
      ) as any;
      connectionError.isConnectionError = true;
      connectionError.originalError = error;
      throw connectionError;
    }
    
    throw error;
  }
};
