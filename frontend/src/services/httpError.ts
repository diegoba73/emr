/**
 * Error HTTP estructurado común para axios y fetch.
 *
 * Contrato: `status`, `code` (código de negocio del backend, p. ej. `PROTECTED`) y
 * `fieldErrors` (errores de validación DRF por campo). Con `exposeResponse` se agrega
 * `response: { status, statusText, data }` con la misma forma que un error de axios, que es
 * lo que leen `getSafeApiErrorMessage` / `getSafeClinicalActionMessage`.
 */

export type FieldErrors = Record<string, string[]>;

export interface ApiErrorInfo {
  status?: number;
  code?: string;
  fieldErrors: FieldErrors;
  data?: unknown;
}

const NON_FIELD_KEYS = new Set(['detail', 'error', 'code', 'message', 'details']);

export function extractFieldErrors(data: unknown): FieldErrors {
  const out: FieldErrors = {};
  if (!data || typeof data !== 'object' || Array.isArray(data)) return out;
  for (const [key, raw] of Object.entries(data as Record<string, unknown>)) {
    if (NON_FIELD_KEYS.has(key)) continue;
    const msgs = Array.isArray(raw)
      ? raw.filter((m): m is string => typeof m === 'string')
      : typeof raw === 'string'
        ? [raw]
        : [];
    if (msgs.length) out[key] = msgs;
  }
  return out;
}

function extractCode(data: unknown): string | undefined {
  if (!data || typeof data !== 'object') return undefined;
  const code = (data as { code?: unknown }).code;
  return typeof code === 'string' ? code : undefined;
}

export class ApiHttpError extends Error {
  status: number;
  code?: string;
  fieldErrors: FieldErrors;
  data: unknown;
  response?: { status: number; statusText: string; data: unknown };

  constructor(
    message: string,
    init: { status: number; statusText?: string; data?: unknown; exposeResponse?: boolean },
  ) {
    super(message);
    this.name = 'ApiHttpError';
    this.status = init.status;
    this.data = init.data;
    this.code = extractCode(init.data);
    this.fieldErrors = extractFieldErrors(init.data);
    if (init.exposeResponse !== false) {
      this.response = { status: init.status, statusText: init.statusText ?? '', data: init.data };
    }
  }
}

/** Lee el cuerpo de una respuesta fetch fallida: JSON si se puede, si no el texto. */
export async function readErrorBody(
  response: Response,
): Promise<{ data: unknown; text: string; isJson: boolean }> {
  let text = '';
  try {
    text = await response.text();
  } catch {
    return { data: undefined, text: '', isJson: false };
  }
  try {
    return { data: JSON.parse(text) as unknown, text, isJson: true };
  } catch {
    return { data: text || undefined, text, isJson: false };
  }
}

/** Información estructurada desde un ApiHttpError, un error de axios o un Error con `response`. */
export function getApiErrorInfo(error: unknown): ApiErrorInfo {
  if (error instanceof ApiHttpError) {
    return { status: error.status, code: error.code, fieldErrors: error.fieldErrors, data: error.data };
  }
  const response = (error as { response?: { status?: unknown; data?: unknown } })?.response;
  const status = typeof response?.status === 'number' ? response.status : undefined;
  const data = response?.data;
  return { status, code: extractCode(data), fieldErrors: extractFieldErrors(data), data };
}

/**
 * 400 con error de validación en `dni` (duplicado o inválido). El backend no expone códigos
 * por campo; para confirmar duplicado usar `GET /pacientes/candidatos-duplicado/`.
 */
export function isDniValidationError(error: unknown): boolean {
  const info = getApiErrorInfo(error);
  return info.status === 400 && Boolean(info.fieldErrors.dni?.length);
}
