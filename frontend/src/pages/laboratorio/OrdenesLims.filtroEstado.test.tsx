import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import OrdenesLims from './OrdenesLims';
import Solicitudes from '../Solicitudes';
import { getListadoOrdenesDiaPdfBlob } from '../../services/limsApi';
import { ListadoLimsRetornoProvider } from '../../components/lims/ListadoLimsRetornoProvider';

const mockListLab = jest.fn();
const mockListMicro = jest.fn();

jest.mock('../../services/limsApi', () => ({
  countSolicitudesExamen: async () => 0,
  getListadoOrdenesDiaPdfBlob: jest.fn(),
  listSolicitudesExamen: (...args: unknown[]) => mockListLab(...args),
  listTiposExamenLims: async () => [],
  listPanelesLims: async () => [],
  patchEstadoObraSocialSolicitud: jest.fn(),
}));
jest.mock('../../services/limsMicroApi', () => ({
  countEstudiosMicrobiologia: async () => 0,
  listEstudiosMicrobiologia: (...args: unknown[]) => mockListMicro(...args),
  patchEstadoObraSocialEstudio: jest.fn(),
}));
jest.mock('../../utils/limsIqcPrecheck', () => ({
  attachIqcStatusToRows: async (rows: unknown[]) => rows,
}));
jest.mock('../../components/lims/ImprimirPedidosDialog', () => () => null);
jest.mock('../../components/lims/NuevaOrdenLimsDialog', () => () => null);

let mockUser = { id: 1, username: 'lab1', rol: 'LABORATORIO' };
jest.mock('../../contexts/DataContext', () => ({
  useData: () => ({ currentUser: mockUser }),
}));

/** Estudios ficticios (sin PHI real). */
const micro = (id: number, estado: string, extra: Record<string, unknown> = {}) => ({
  id,
  numero: `LAB-2026-0000${id}`,
  paciente: id,
  paciente_nombre: `Prueba ${estado}`,
  estado,
  created_at: new Date().toISOString(),
  fecha_inicio: new Date().toISOString(),
  ...extra,
});

const ESTUDIOS = [
  micro(1, 'RECIBIDO'),
  micro(2, 'SEMBRADO', { tiene_informe_preliminar: true }),
  micro(3, 'LISTO_PARA_VALIDAR'),
  micro(4, 'VALIDADO'),
  micro(5, 'CANCELADO'),
  micro(6, 'PENDIENTE'),
];

beforeEach(() => {
  mockListLab.mockReset().mockResolvedValue([]);
  mockListMicro
    .mockReset()
    .mockImplementation(async (p: { estado?: string; numero?: string } = {}) =>
      ESTUDIOS.filter(
        (e) => (!p.estado || e.estado === p.estado) && (!p.numero || e.numero === p.numero)
      )
    );
});

const renderizar = (pagina: React.ReactElement) =>
  render(
    <MemoryRouter>
      <ListadoLimsRetornoProvider>{pagina}</ListadoLimsRetornoProvider>
    </MemoryRouter>
  );

async function elegirEstado(nombre: string) {
  fireEvent.mouseDown(screen.getByRole('combobox', { name: /Estado/ }));
  userEvent.click(within(await screen.findByRole('listbox')).getByText(nombre));
}

const esperarFilas = (nombres: string[]) =>
  waitFor(() => {
    expect(screen.queryAllByTestId('orden-lims-fila')).toHaveLength(nombres.length);
    nombres.forEach((n) => expect(screen.getByText(n)).toBeInTheDocument());
  });

describe('Órdenes LIMS: filtro de estado sobre microbiología', () => {
  it('Búsqueda sin texto: Listo para validar no trae estudios en proceso', async () => {
    renderizar(<OrdenesLims />);
    userEvent.click(screen.getByRole('tab', { name: /Búsqueda/ }));
    await elegirEstado('Listo para validar');
    await esperarFilas(['Prueba LISTO_PARA_VALIDAR']);
  });

  it('Búsqueda sin texto ni estado: Sin finalizar incluye los pendientes', async () => {
    renderizar(<OrdenesLims />);
    userEvent.click(screen.getByRole('tab', { name: /Búsqueda/ }));
    await esperarFilas([
      'Prueba PENDIENTE',
      'Prueba RECIBIDO',
      'Prueba SEMBRADO',
      'Prueba LISTO_PARA_VALIDAR',
    ]);
  });

  it('por día: informe parcial exige preliminar y los cancelados se listan al filtrarlos', async () => {
    renderizar(<OrdenesLims />);
    await esperarFilas([
      'Prueba RECIBIDO',
      'Prueba SEMBRADO',
      'Prueba LISTO_PARA_VALIDAR',
      'Prueba VALIDADO',
    ]);
    await elegirEstado('Informe parcial');
    await esperarFilas(['Prueba SEMBRADO']);
    await elegirEstado('Cancelado');
    await esperarFilas(['Prueba CANCELADO']);
  });

  it('número exacto + Finalizado encuentra el estudio; al borrar el texto se limpia el estado', async () => {
    renderizar(<OrdenesLims />);
    userEvent.click(screen.getByRole('tab', { name: /Búsqueda/ }));
    const numero = screen.getByLabelText(/número/i);
    fireEvent.change(numero, { target: { value: 'LAB-2026-00004' } });
    await esperarFilas(['Prueba VALIDADO']);
    await elegirEstado('Finalizado');
    await waitFor(() =>
      expect(mockListLab).toHaveBeenLastCalledWith(
        expect.objectContaining({ estado: 'FINALIZADO' }),
        expect.anything()
      )
    );
    await esperarFilas(['Prueba VALIDADO']);

    fireEvent.change(numero, { target: { value: '' } });
    await esperarFilas([
      'Prueba PENDIENTE',
      'Prueba RECIBIDO',
      'Prueba SEMBRADO',
      'Prueba LISTO_PARA_VALIDAR',
    ]);
    expect(screen.getByRole('combobox', { name: /Estado/ })).not.toHaveTextContent('Finalizado');
  });
});

describe('Órdenes LIMS: impresión sin canceladas', () => {
  it('el listado impreso omite las canceladas que se ven en pantalla', async () => {
    mockListMicro.mockImplementation(async () => [micro(1, 'RECIBIDO'), micro(5, 'CANCELADO')]);
    renderizar(<OrdenesLims />);
    userEvent.click(screen.getByRole('tab', { name: /Búsqueda/ }));
    fireEvent.change(screen.getByLabelText(/número/i), { target: { value: 'LAB-2026-00001' } });
    await esperarFilas(['Prueba RECIBIDO', 'Prueba CANCELADO']);
    userEvent.click(screen.getByRole('button', { name: 'Imprimir listado' }));
    await waitFor(() =>
      expect(getListadoOrdenesDiaPdfBlob).toHaveBeenCalledWith(
        [{ tipo: 'MICROBIOLOGIA', id: 1 }],
        expect.any(String)
      )
    );
  });

  it('con solo canceladas a la vista no hay nada para imprimir', async () => {
    renderizar(<OrdenesLims />);
    await elegirEstado('Cancelado');
    await esperarFilas(['Prueba CANCELADO']);
    expect(screen.getByRole('button', { name: 'Imprimir listado' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Imprimir pedidos' })).toBeDisabled();
  });
});

describe('Solicitudes: contadores y filtro', () => {
  it('cuenta micro por su estado equivalente y filtra Listo para validar', async () => {
    mockUser = { id: 2, username: 'med1', rol: 'MEDICO' };
    renderizar(<Solicitudes />);
    for (const texto of [
      'En proceso: 1',
      'Informe parcial: 1',
      'Listo para validar: 1',
      'Finalizado: 1',
      'Cancelado: 1',
    ]) {
      expect(await screen.findByText(texto)).toBeInTheDocument();
    }
    await elegirEstado('Listo para validar');
    await esperarFilas(['Prueba LISTO_PARA_VALIDAR']);
  });
});
