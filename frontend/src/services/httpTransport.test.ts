import { apiClient } from './apiClient';
import { fetchAllPages, fetchAllItems, toApiRelativeUrl, toPageResult } from './pagination';
import { ApiHttpError, extractFieldErrors, getApiErrorInfo, isDniValidationError } from './httpError';
import { ensureCSRFToken } from '../utils/csrf';
import { apiService } from './api';
import { pacientesService } from './pacientes';
import { getCamas } from './apiService';

jest.mock('./apiClient', () => ({
  apiClient: { defaults: { baseURL: '/api' }, get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn() },
  API_BASE_URL: '/api',
}));

const mockedGet = apiClient.get as jest.Mock;
const mockedPost = apiClient.post as jest.Mock;

type FakeResponse = {
  ok: boolean;
  status: number;
  statusText: string;
  text: () => Promise<string>;
  json: () => Promise<unknown>;
};

const fakeResponse = (status: number, body: unknown, statusText = ''): FakeResponse => {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText,
    text: async () => text,
    json: async () => JSON.parse(text),
  };
};

const clearCookies = () => {
  for (const c of document.cookie.split(';')) {
    const name = c.split('=')[0].trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
};

beforeEach(() => {
  jest.clearAllMocks();
  clearCookies();
  (global as unknown as { fetch: jest.Mock }).fetch = jest.fn();
});

describe('pagination', () => {
  it('normaliza next absoluto con host interno y prefijo /api', () => {
    expect(toApiRelativeUrl('http://backend:8000/api/internacion/camas/?page=2')).toBe('/internacion/camas/?page=2');
    expect(toApiRelativeUrl('/api/medicos/')).toBe('/medicos/');
  });

  it('acepta lista plana o sobre paginado', () => {
    expect(toPageResult([1, 2])).toEqual({ results: [1, 2], count: 2, next: null, previous: null });
    expect(toPageResult({ count: 30, next: 'x', results: [1] }).count).toBe(30);
    expect(toPageResult(undefined).results).toEqual([]);
  });

  it('recorre todas las páginas sin truncar en 20', async () => {
    mockedGet
      .mockResolvedValueOnce({ data: { count: 3, next: 'http://backend:8000/api/internacion/camas/?page=2&sector=UCO', results: [{ id: 1 }, { id: 2 }] } })
      .mockResolvedValueOnce({ data: { count: 3, next: null, results: [{ id: 3 }] } });
    const camas = await getCamas('UCO');
    expect(camas.map((c) => c.id)).toEqual([1, 2, 3]);
    expect(mockedGet).toHaveBeenNthCalledWith(1, '/internacion/camas/', { params: { sector: 'UCO' } });
    expect(mockedGet).toHaveBeenNthCalledWith(2, '/internacion/camas/?page=2&sector=UCO', undefined);
  });

  it('con maxPages informa truncated en lugar de cortar en silencio', async () => {
    mockedGet.mockResolvedValue({ data: { count: 99, next: '/api/x/?page=2', results: [{ id: 1 }] } });
    const out = await fetchAllPages('/x/', undefined, { maxPages: 2 });
    expect(out).toEqual({ items: [{ id: 1 }, { id: 1 }], total: 99, truncated: true });
    expect(mockedGet).toHaveBeenCalledTimes(2);
  });

  it('propaga el error del cliente', async () => {
    mockedGet.mockRejectedValueOnce(Object.assign(new Error('boom'), { response: { status: 403 } }));
    await expect(fetchAllItems('/x/')).rejects.toThrow('boom');
  });
});

describe('httpError', () => {
  it('separa errores por campo de detail/code', () => {
    expect(extractFieldErrors({ detail: 'x', code: 'PROTECTED', dni: ['Ya existe'], nombre: 'Requerido' })).toEqual({
      dni: ['Ya existe'],
      nombre: ['Requerido'],
    });
  });

  it('lee status/code de errores axios y de ApiHttpError', () => {
    expect(getApiErrorInfo({ response: { status: 409, data: { code: 'PROTECTED', detail: 'x' } } })).toMatchObject({
      status: 409,
      code: 'PROTECTED',
    });
    const err = new ApiHttpError('m', { status: 400, data: { dni: ['dup'] }, exposeResponse: false });
    expect(err.response).toBeUndefined();
    expect(isDniValidationError(err)).toBe(true);
  });

  it('DNI: solo 400 con error en el campo dni', () => {
    expect(isDniValidationError({ response: { status: 400, data: { dni: ['Ya existe un paciente con este DNI.'] } } })).toBe(true);
    expect(isDniValidationError({ response: { status: 400, data: { detail: 'DNI inválido' } } })).toBe(false);
    expect(isDniValidationError({ response: { status: 500, data: { dni: ['x'] } } })).toBe(false);
  });
});

describe('ensureCSRFToken', () => {
  it('usa la cookie sin pedir nada', async () => {
    document.cookie = 'csrftoken=abc; path=/';
    await expect(ensureCSRFToken('/api')).resolves.toBe('abc');
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('sin cookie pide /auth/csrf-token/ con credenciales', async () => {
    (global.fetch as jest.Mock).mockResolvedValueOnce(fakeResponse(200, { csrftoken: 'tok' }));
    await expect(ensureCSRFToken('http://192.168.0.10:8000/api/')).resolves.toBe('tok');
    expect(global.fetch).toHaveBeenCalledWith('http://192.168.0.10:8000/api/auth/csrf-token/', {
      method: 'GET',
      credentials: 'include',
    });
  });

  it('si el endpoint falla cae al GET raíz histórico y nunca lanza', async () => {
    (global.fetch as jest.Mock).mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce(fakeResponse(200, {}));
    await expect(ensureCSRFToken('/api')).resolves.toBe('');
    expect((global.fetch as jest.Mock).mock.calls[1][0]).toBe('/api/');
  });
});

describe('api.ts: errores estructurados sin cambiar el texto visible', () => {
  it('createTurno conserva el mensaje DRF y agrega status/fieldErrors', async () => {
    document.cookie = 'csrftoken=abc; path=/';
    const body = { fecha_hora_inicio: ['Horario ocupado'] };
    (global.fetch as jest.Mock).mockResolvedValueOnce(fakeResponse(400, body, 'Bad Request'));
    const err = await apiService.createTurno({}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiHttpError);
    expect((err as ApiHttpError).message).toBe('fecha_hora_inicio: Horario ocupado');
    expect((err as ApiHttpError).status).toBe(400);
    expect((err as ApiHttpError).fieldErrors).toEqual(body);
    expect((err as ApiHttpError).response).toBeUndefined();
    const [, init] = (global.fetch as jest.Mock).mock.calls[0];
    expect(init.credentials).toBe('include');
    expect(init.headers['X-CSRFToken']).toBe('abc');
  });

  it('deleteTurno mantiene "HTTP <status>: <statusText>"', async () => {
    document.cookie = 'csrftoken=abc; path=/';
    (global.fetch as jest.Mock).mockResolvedValueOnce(fakeResponse(403, { detail: 'No' }, 'Forbidden'));
    await expect(apiService.deleteTurno(1)).rejects.toMatchObject({ message: 'HTTP 403: Forbidden', status: 403 });
  });
});

describe('pacientes: detección de DNI duplicado', () => {
  it('mapea 400 con dni a DNI_DUPLICADO conservando response', async () => {
    const axiosErr = Object.assign(new Error('Request failed'), {
      response: { status: 400, data: { dni: ['Ya existe un paciente con este DNI.'] } },
    });
    mockedPost.mockRejectedValueOnce(axiosErr);
    const err = await pacientesService.create({ nombre: 'A', apellido: 'B', dni: '1' }).catch((e: unknown) => e);
    expect((err as Error).message).toBe('DNI_DUPLICADO');
    expect(err).toMatchObject({ status: 400, fieldErrors: { dni: ['Ya existe un paciente con este DNI.'] } });
    expect((err as { response?: unknown }).response).toBe(axiosErr.response);
  });

  it('otros errores de validación conservan el detail', async () => {
    mockedPost.mockRejectedValueOnce(Object.assign(new Error('x'), { response: { status: 400, data: { detail: 'Fecha inválida' } } }));
    await expect(pacientesService.create({ nombre: 'A', apellido: 'B', dni: '1' })).rejects.toThrow('Fecha inválida');
  });
});
