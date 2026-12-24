import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import GuardiaPage from './GuardiaPage';
import { useAtencionesQuery } from '../modules/atenciones/hooks';
import { apiService } from '../services/api';
import { confirmar } from '../components/common/ConfirmDialog';

jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock('../contexts/DataContext', () => ({
  useData: () => ({ currentUser: { id: 1, rol: 'medico' } }),
}));
jest.mock('../utils/permissions', () => ({ canOperateAtenciones: () => true }));
jest.mock('../modules/guardia/components/GuardiaAtencionDialog', () => () => null);
jest.mock('../components/common/ConfirmDialog', () => ({
  confirmar: jest.fn(),
}));
jest.mock('../services/api', () => ({ apiService: { closeAtencion: jest.fn() } }));
jest.mock('../modules/atenciones/hooks', () => ({ useAtencionesQuery: jest.fn() }));

const mockQuery = useAtencionesQuery as jest.Mock;
const HORA = 60 * 60 * 1000;

const atencion = (id: number, estado: string, horas: number) => ({
  id,
  estado_clinico: estado,
  fecha_admision: new Date(Date.now() - horas * HORA).toISOString(),
  paciente: { id, apellido: `Ficticio${id}`, nombre: 'Prueba' },
});

const respuesta = (results: unknown[], extra = {}) => ({
  data: { count: results.length, results },
  isLoading: false,
  isFetching: false,
  isError: false,
  refetch: jest.fn().mockResolvedValue(undefined),
  ...extra,
});

const preparar = (abiertas: unknown, recientes: unknown) =>
  mockQuery.mockImplementation((f: { estado_clinico?: string }) =>
    f.estado_clinico === 'ABIERTA' ? abiertas : recientes
  );

const textoFilas = () => screen.getAllByRole('row').slice(1).map((f) => f.textContent ?? '');

describe('GuardiaPage', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (apiService.closeAtencion as jest.Mock).mockResolvedValue({});
    (confirmar as jest.Mock).mockResolvedValue(true);
  });

  it('muestra primero las abiertas, aunque no estén entre las recientes, y sin repetir', () => {
    const nueva = atencion(1, 'ABIERTA', 2);
    const vieja = atencion(2, 'ABIERTA', 24 * 50);
    preparar(respuesta([nueva, vieja]), respuesta([nueva, atencion(3, 'FINALIZADA', 5)]));
    render(<GuardiaPage />);

    const filas = textoFilas();
    expect(filas).toHaveLength(5);
    expect(filas[0]).toContain('Abiertas (2)');
    expect(filas[1]).toContain('Ficticio1');
    expect(filas[2]).toContain('Ficticio2');
    expect(filas[3]).toContain('Últimas atenciones');
    expect(filas[4]).toContain('Ficticio3');
    expect(filas[1]).not.toContain('Más de 24 h');
    expect(filas[2]).toContain('Más de 24 h');
    expect(filas[4]).not.toContain('Más de 24 h');
  });

  it('pide las abiertas aparte y con una página amplia', () => {
    preparar(respuesta([]), respuesta([]));
    render(<GuardiaPage />);
    expect(mockQuery).toHaveBeenCalledWith({
      contexto_atencion: 'GUARDIA',
      estado_clinico: 'ABIERTA',
      page_size: 100,
    });
    expect(screen.getByText('No hay atenciones de guardia registradas.')).toBeInTheDocument();
  });

  it('avisa si no entran todas las abiertas', () => {
    preparar(
      respuesta([], { data: { count: 250, results: [atencion(1, 'ABIERTA', 1)] } }),
      respuesta([])
    );
    render(<GuardiaPage />);
    expect(screen.getByText(/Se muestran 1 de 250/)).toBeInTheDocument();
  });

  it('no oculta una falla al cargar las abiertas', () => {
    preparar(respuesta([], { data: undefined, isError: true }), respuesta([]));
    render(<GuardiaPage />);
    expect(screen.getByText(/No se pudo cargar la lista completa/)).toBeInTheDocument();
    expect(screen.queryByText('No hay atenciones de guardia registradas.')).not.toBeInTheDocument();
  });

  it('cierra una abierta vieja y actualiza las dos listas', async () => {
    const abiertas = respuesta([atencion(2, 'ABIERTA', 24 * 50)]);
    const recientes = respuesta([]);
    preparar(abiertas, recientes);
    render(<GuardiaPage />);
    const fila = screen.getByRole('row', { name: /Ficticio2/ });
    fireEvent.click(within(fila).getByRole('button', { name: 'Cerrar atención' }));
    await waitFor(() => expect(apiService.closeAtencion).toHaveBeenCalledWith(2));
    await waitFor(() => expect(abiertas.refetch).toHaveBeenCalled());
    expect(recientes.refetch).toHaveBeenCalled();
  });
});
