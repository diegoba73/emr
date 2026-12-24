/**
 * M08c — catálogo de agenda por tipo de estudio (profesionales y salas habilitados).
 * Datos ficticios: el servidor pagina (page_size) y la lectura debe recorrer todas las
 * páginas por la ruta local fija, sin seguir hosts de `next` y sin devolver listas parciales.
 */
import { apiClient } from './services/apiClient';
import {
  CatalogoAgendaIncompletoError,
  listElegiblesAgendaEstudio,
} from './services/estudiosComplementariosApi';

type Fila = Record<string, unknown>;
type Pagina = Fila[] | 'error' | 'invalida';

const RUTA_MEDICOS = '/estudios-complementarios/medico-tipos/';
const RUTA_SALAS = '/estudios-complementarios/tipo-salas/';

function responder(paginas: Pagina[], page: number) {
  const p = paginas[page - 1];
  if (p === undefined || p === 'error') return Promise.reject(new Error('Network Error 500'));
  if (p === 'invalida') return Promise.resolve({ data: '<html>proxy</html>' });
  const hayMas = page < paginas.length;
  return Promise.resolve({
    data: {
      count: 999,
      // Host ajeno a propósito: la lectura no debe seguirlo.
      next: hayMas ? `https://otro-host.invalid/api/x/?page=${page + 1}` : null,
      previous: null,
      results: p,
    },
  });
}

let getSpy: jest.SpyInstance;

function catalogo(medicos: Pagina[], salas: Pagina[]) {
  getSpy.mockImplementation((url: string, config?: { params?: { page?: number } }) => {
    const page = Number(config?.params?.page ?? 1);
    if (url === RUTA_MEDICOS) return responder(medicos, page);
    if (url === RUTA_SALAS) return responder(salas, page);
    return Promise.reject(new Error(`ruta inesperada ${url}`));
  });
}

beforeEach(() => {
  getSpy = jest.spyOn(apiClient, 'get');
});

afterEach(() => {
  getSpy.mockRestore();
});

describe('listElegiblesAgendaEstudio — M08c', () => {
  it('médico y sala que solo llegan en la segunda página: se incluyen sin perder los de la primera', async () => {
    catalogo(
      [
        [
          { id: 1, medico: 7, tipo_estudio: 5 },
          { id: 2, medico: 8, tipo_estudio: 5 },
        ],
        [{ id: 3, medico: 9, tipo_estudio: 5 }],
      ],
      [[{ id: 1, recurso: 3, tipo_estudio: 5 }], [{ id: 2, recurso: 4, tipo_estudio: 5 }]]
    );
    const res = await listElegiblesAgendaEstudio(5);
    expect(res.tipoEstudio).toBe(5);
    expect(res.medicos.sort()).toEqual([7, 8, 9]);
    expect(res.salas.sort()).toEqual([3, 4]);
    // Rutas locales fijas, filtradas por tipo y con página explícita (nunca el host de `next`).
    for (const [url, config] of getSpy.mock.calls) {
      expect([RUTA_MEDICOS, RUTA_SALAS]).toContain(url);
      expect(config.params).toEqual(
        expect.objectContaining({ tipo_estudio: 5, page: expect.any(Number) })
      );
    }
    expect(getSpy.mock.calls.map(([, c]) => c.params.page).sort()).toEqual([1, 1, 2, 2]);
    expect(getSpy.mock.calls.some(([url]) => String(url).includes('otro-host'))).toBe(false);
  });

  it('códigos de tipo distintos: las filas de otro tipo no habilitan nada', async () => {
    catalogo(
      [[{ id: 1, medico: 7, tipo_estudio: 6 }], [{ id: 2, medico: 9, tipo_estudio: 5 }]],
      [[{ id: 1, recurso: 3, tipo_estudio: 6 }, { id: 2, recurso: 4, tipo_estudio: 5 }]]
    );
    const res = await listElegiblesAgendaEstudio(5);
    expect(res.medicos).toEqual([9]);
    expect(res.salas).toEqual([4]);
  });

  it('respuesta sin paginar (lista): la acepta tal cual', async () => {
    getSpy.mockImplementation((url: string) =>
      Promise.resolve({
        data:
          url === RUTA_MEDICOS
            ? [{ id: 1, medico: 7, tipo_estudio: 5 }]
            : [{ id: 1, recurso: 4, tipo_estudio: 5 }],
      })
    );
    await expect(listElegiblesAgendaEstudio(5)).resolves.toEqual({
      tipoEstudio: 5,
      medicos: [7],
      salas: [4],
    });
  });

  it('falla una página posterior: rechaza entero, sin lista parcial', async () => {
    catalogo([[{ id: 1, medico: 7, tipo_estudio: 5 }], 'error'], [[{ id: 1, recurso: 4, tipo_estudio: 5 }]]);
    await expect(listElegiblesAgendaEstudio(5)).rejects.toThrow();
  });

  it('respuesta no válida (HTML, results no lista, fila sin id): rechaza', async () => {
    catalogo(['invalida'], [[{ id: 1, recurso: 4, tipo_estudio: 5 }]]);
    await expect(listElegiblesAgendaEstudio(5)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);

    getSpy.mockImplementation(() => Promise.resolve({ data: { results: 'x', next: null } }));
    await expect(listElegiblesAgendaEstudio(5)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);

    catalogo([[{ id: 1, medico: '7', tipo_estudio: 5 }]], [[{ id: 1, recurso: 4, tipo_estudio: 5 }]]);
    await expect(listElegiblesAgendaEstudio(5)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);
  });

  it('anuncia otra página pero viene vacía: no avanza en falso (evita ciclos)', async () => {
    catalogo([[], [{ id: 1, medico: 7, tipo_estudio: 5 }]], [[{ id: 1, recurso: 4, tipo_estudio: 5 }]]);
    await expect(listElegiblesAgendaEstudio(5)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);
  });

  it('más de 8 páginas: no trunca en silencio y no pide más allá del tope', async () => {
    const muchas: Pagina[] = Array.from({ length: 12 }, (_, i) => [
      { id: i + 1, medico: i + 1, tipo_estudio: 5 },
    ]);
    catalogo(muchas, [[{ id: 1, recurso: 4, tipo_estudio: 5 }]]);
    await expect(listElegiblesAgendaEstudio(5)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);
    const paginasMedicos = getSpy.mock.calls.filter(([url]) => url === RUTA_MEDICOS);
    expect(paginasMedicos).toHaveLength(8);
  });

  it('tipo inválido: no consulta y rechaza', async () => {
    await expect(listElegiblesAgendaEstudio(0)).rejects.toBeInstanceOf(CatalogoAgendaIncompletoError);
    expect(getSpy).not.toHaveBeenCalled();
  });
});
