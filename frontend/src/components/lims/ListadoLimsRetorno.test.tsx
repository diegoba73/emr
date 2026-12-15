import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Outlet, Route, Routes } from 'react-router-dom';
import OrdenesLims from '../../pages/laboratorio/OrdenesLims';
import OrdenesLimsPendientes from '../../pages/laboratorio/OrdenesLimsPendientes';
import { ListadoLimsRetornoProvider } from './ListadoLimsRetornoProvider';
import {
  esRutaDetalleOrdenLims,
  rutaEnFlujoListadoLims,
  rutaRequiereContenidoSinScrollX,
} from './limsListadoRutas';

const mockListSolicitudes = jest.fn();
const mockListMicro = jest.fn();

jest.mock('../../services/limsApi', () => ({
  countSolicitudesExamen: async () => 0,
  getListadoOrdenesDiaPdfBlob: jest.fn(),
  listSolicitudesExamen: (...args: unknown[]) => mockListSolicitudes(...args),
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
jest.mock('./ImprimirPedidosDialog', () => () => null);
jest.mock('./NuevaOrdenLimsDialog', () => () => null);
jest.mock('./TomarMuestraOrdenDialog', () => () => null);
jest.mock('./EtiquetasMuestrasZplOrdenDialog', () => () => null);
jest.mock('./micro/ImprimirPedidoMicroDialog', () => () => null);

let mockCurrentUser: Record<string, unknown> | null = null;
jest.mock('../../contexts/DataContext', () => ({
  useData: () => ({ currentUser: mockCurrentUser }),
}));

/** Orden ficticia (sin PHI real). */
const ORDEN = {
  id: 7,
  numero: '2026-00007',
  paciente: 99,
  paciente_nombre: 'Paciente Prueba',
  paciente_dni: '00000001',
  estado: 'EN_PROCESO',
  origen_solicitud: 'AMBULATORIO',
  orden_abierta: true,
  esperando_recepcion: false,
};

const LayoutConProvider: React.FC = () => (
  <ListadoLimsRetornoProvider>
    <Outlet />
  </ListadoLimsRetornoProvider>
);

const DetalleFalso: React.FC<{ volverA: string }> = ({ volverA }) => (
  <div>
    <p>Detalle de orden</p>
    <Link to={volverA}>Volver al listado</Link>
    <Link to="/dashboard">Ir a inicio</Link>
  </div>
);

const Inicio: React.FC = () => (
  <div>
    <p>Inicio</p>
    <Link to="/laboratorio/ordenes">Abrir órdenes</Link>
  </div>
);

function renderFlujo(path: string, volverA: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<LayoutConProvider />}>
          <Route path="/laboratorio/ordenes" element={<OrdenesLims />} />
          <Route path="/laboratorio/pendientes" element={<OrdenesLimsPendientes />} />
          <Route path="/laboratorio/ordenes/:id" element={<DetalleFalso volverA={volverA} />} />
          <Route path="/dashboard" element={<Inicio />} />
        </Route>
      </Routes>
    </MemoryRouter>
  );
}

const ultimaLlamada = () =>
  mockListSolicitudes.mock.calls[mockListSolicitudes.mock.calls.length - 1]?.[0] as
    | Record<string, unknown>
    | undefined;

async function buscarPacienteEnBusqueda() {
  await waitFor(() => expect(mockListSolicitudes).toHaveBeenCalled());
  userEvent.click(screen.getByRole('tab', { name: /Búsqueda/ }));
  fireEvent.change(screen.getByLabelText('Buscar paciente'), { target: { value: 'Prueba' } });
  await waitFor(() => expect(ultimaLlamada()).toEqual(expect.objectContaining({ search: 'Prueba' })));
  await screen.findByText('Paciente Prueba');
}

beforeEach(() => {
  mockCurrentUser = { id: 1, username: 'lab1', rol: 'LABORATORIO' };
  mockListSolicitudes.mockReset().mockResolvedValue([ORDEN]);
  mockListMicro.mockReset().mockResolvedValue([]);
});

describe('Rutas del trayecto listado LIMS', () => {
  it('reconoce listado, detalle de orden y detalle micro como parte del flujo', () => {
    expect(rutaEnFlujoListadoLims('ordenes', '/laboratorio/ordenes')).toBe(true);
    expect(rutaEnFlujoListadoLims('ordenes', '/laboratorio/ordenes/12')).toBe(true);
    expect(rutaEnFlujoListadoLims('ordenes', '/laboratorio/microbiologia/estudios/3')).toBe(true);
    expect(rutaEnFlujoListadoLims('ordenes', '/laboratorio/pendientes')).toBe(false);
    expect(rutaEnFlujoListadoLims('pendientes', '/laboratorio/pendientes')).toBe(true);
    expect(rutaEnFlujoListadoLims('pendientes', '/dashboard')).toBe(false);
    expect(esRutaDetalleOrdenLims('/laboratorio/ordenes/12')).toBe(true);
    expect(rutaRequiereContenidoSinScrollX('/laboratorio/ordenes')).toBe(false);
    expect(rutaRequiereContenidoSinScrollX('/laboratorio/ordenes/12')).toBe(true);
  });
});

describe('Órdenes LIMS: conservación de filtros lista → detalle → lista', () => {
  it('al volver del detalle restaura modo Búsqueda y paciente, y reconsulta con esos filtros', async () => {
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();

    userEvent.click(screen.getByText('Paciente Prueba'));
    expect(await screen.findByText('Detalle de orden')).toBeInTheDocument();

    mockListSolicitudes.mockClear();
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('Prueba');
    expect(screen.getByRole('tab', { name: /Búsqueda/ })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => expect(mockListSolicitudes).toHaveBeenCalled());
    expect(mockListSolicitudes.mock.calls[0][0]).toEqual(expect.objectContaining({ search: 'Prueba' }));
  });

  it('al salir del trayecto se descartan los filtros', async () => {
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(within(screen.getByTestId('orden-lims-fila')).getByRole('button', { name: 'Ver' }));
    await screen.findByText('Detalle de orden');

    userEvent.click(screen.getByRole('link', { name: 'Ir a inicio' }));
    await screen.findByText('Inicio');
    userEvent.click(screen.getByRole('link', { name: 'Abrir órdenes' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('');
    expect(screen.getByRole('tab', { name: /Búsqueda/ })).toHaveAttribute('aria-selected', 'false');
  });

  it('si cambia el usuario no se restauran los filtros del anterior', async () => {
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(screen.getByText('Paciente Prueba'));
    await screen.findByText('Detalle de orden');

    mockCurrentUser = { id: 2, username: 'lab2', rol: 'LABORATORIO' };
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('');
  });

  it('si cambia el rol con el mismo id y username no se restauran los filtros', async () => {
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(screen.getByText('Paciente Prueba'));
    await screen.findByText('Detalle de orden');

    mockCurrentUser = { id: 1, username: 'lab1', rol: 'BIOQUIMICO' };
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('');
    expect(screen.getByRole('tab', { name: /Búsqueda/ })).toHaveAttribute('aria-selected', 'false');
  });

  it('si cambian las sedes con el mismo id, username y rol no se restauran los filtros', async () => {
    mockCurrentUser = { id: 1, username: 'lab1', rol: 'LABORATORIO', sedes: ['CEHTA'] };
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(screen.getByText('Paciente Prueba'));
    await screen.findByText('Detalle de orden');

    mockCurrentUser = { id: 1, username: 'lab1', rol: 'LABORATORIO', sedes: ['CEHTA', 'ICPL'] };
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('');
  });

  it('con el mismo perfil efectivo (sedes en otro orden) sí restaura', async () => {
    mockCurrentUser = { id: 1, username: 'lab1', rol: 'LABORATORIO', sedes: ['ICPL', 'CEHTA'] };
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(screen.getByText('Paciente Prueba'));
    await screen.findByText('Detalle de orden');

    mockCurrentUser = { id: 1, username: 'lab1', rol: 'LABORATORIO', sedes: ['CEHTA', 'ICPL'] };
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar paciente')).toHaveValue('Prueba');
  });

  it('no persiste filtros en localStorage/sessionStorage', async () => {
    const setItem = jest.spyOn(Storage.prototype, 'setItem');
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await buscarPacienteEnBusqueda();
    userEvent.click(screen.getByText('Paciente Prueba'));
    await screen.findByText('Detalle de orden');
    expect(setItem).not.toHaveBeenCalled();
    setItem.mockRestore();
  });

  it('sin provider funciona igual que antes (no-op)', async () => {
    render(
      <MemoryRouter initialEntries={['/laboratorio/ordenes']}>
        <Routes>
          <Route path="/laboratorio/ordenes" element={<OrdenesLims />} />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByText('Paciente Prueba')).toBeInTheDocument();
    expect(screen.getByLabelText('Buscar paciente')).toHaveValue('');
  });
});

describe('Órdenes LIMS: pie y navegación local', () => {
  it('muestra recuento y alterna «Compactar filas»', async () => {
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    await screen.findByText('Paciente Prueba');
    const compactar = screen.getByRole('button', { name: 'Compactar filas' });
    expect(compactar).toHaveAttribute('aria-pressed', 'false');
    userEvent.click(compactar);
    expect(compactar).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getAllByText('1 pedido(s)').length).toBeGreaterThan(0);
    const nav = screen.getByRole('navigation', { name: 'Secciones de laboratorio' });
    expect(within(nav).getByRole('link', { name: /Órdenes LIMS/ })).toHaveAttribute('aria-current', 'page');
    expect(within(nav).getByRole('link', { name: /Pendientes/ })).toBeInTheDocument();
    // Botones de impresión arriba, con su lógica de habilitación intacta.
    expect(screen.getByRole('button', { name: 'Imprimir listado' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Imprimir pedidos' })).toBeEnabled();
  });

  it('sin acceso LIMS no muestra la navegación local ni el listado', () => {
    mockCurrentUser = { id: 3, username: 'med', rol: 'MEDICO' };
    renderFlujo('/laboratorio/ordenes', '/laboratorio/ordenes');
    expect(screen.getByText('No tiene permisos para acceder al módulo de órdenes LIMS.')).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Secciones de laboratorio' })).not.toBeInTheDocument();
  });
});

describe('Pendientes: conservación de filtros lista → detalle → lista', () => {
  it('restaura búsqueda y vista Programadas al volver con «Volver a pendientes»', async () => {
    renderFlujo('/laboratorio/pendientes', '/laboratorio/pendientes');
    await screen.findByText('Paciente Prueba');
    userEvent.click(screen.getByRole('tab', { name: 'Programadas' }));
    await waitFor(() =>
      expect(ultimaLlamada()).toEqual(expect.objectContaining({ vista_extraccion: 'programadas' }))
    );
    await screen.findByText('Paciente Prueba');
    fireEvent.change(screen.getByLabelText('Buscar (nº, paciente, DNI, cultivo)'), {
      target: { value: 'Prueba' },
    });

    userEvent.click(within(screen.getByTestId('orden-lims-fila')).getByRole('button', { name: 'Ver' }));
    await screen.findByText('Detalle de orden');

    mockListSolicitudes.mockClear();
    userEvent.click(screen.getByRole('link', { name: 'Volver al listado' }));

    expect(await screen.findByLabelText('Buscar (nº, paciente, DNI, cultivo)')).toHaveValue('Prueba');
    expect(screen.getByRole('tab', { name: 'Programadas' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() =>
      expect(mockListSolicitudes.mock.calls[0]?.[0]).toEqual(
        expect.objectContaining({ vista_extraccion: 'programadas' })
      )
    );
  });

  it('tocar la fila en Pendientes abre Ver y no imprime etiquetas', async () => {
    renderFlujo('/laboratorio/pendientes', '/laboratorio/pendientes');
    userEvent.click(await screen.findByText('Paciente Prueba'));
    expect(await screen.findByText('Detalle de orden')).toBeInTheDocument();
  });
});
