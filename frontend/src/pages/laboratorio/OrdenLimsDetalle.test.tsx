import React from 'react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrdenLimsDetalle from './OrdenLimsDetalle';
import { withNavBack } from '../../utils/navBack';

const mockGetSolicitud = jest.fn();

jest.mock('../../services/limsApi', () => ({
  downloadInformeLimsPdf: jest.fn(),
  getIqcPrecheck: async () => null,
  getSolicitudExamen: (...args: unknown[]) => mockGetSolicitud(...args),
  listMuestrasPorSolicitud: async () => [],
  postCancelarSolicitud: jest.fn(),
  postDesvalidarSolicitud: jest.fn(),
  postMarcarDerivacion: jest.fn(),
  postValidarSolicitud: jest.fn(),
}));

jest.mock('../../contexts/DataContext', () => ({
  useData: () => ({ currentUser: { id: 1, username: 'lab1', rol: 'LABORATORIO' } }),
}));

// Componentes clínicos: fuera del alcance de este test (tienen sus propias pruebas).
// El stub usa el lugar de la franja fija igual que el componente real.
jest.mock('../../components/lims/CargaResultadosLims', () => {
  const { createPortal } = jest.requireActual('react-dom');
  return ({ guardarSlot }: { guardarSlot?: HTMLElement | null }) => (
    <div data-testid="carga-resultados-stub">
      Carga de resultados
      {guardarSlot && createPortal(<button type="button">Guardar avance</button>, guardarSlot)}
    </div>
  );
});
jest.mock('../../components/lims/OrdenLimsResumenPanel', () => () => <div>Resumen orden</div>);
jest.mock('../../components/lims/MuestrasOrdenPanel', () => () => <div>Muestras</div>);
jest.mock('../../components/lims/TomarMuestraOrdenDialog', () => () => null);
jest.mock('../../components/lims/EnviarInformeOrdenDialog', () => () => null);
jest.mock('../../components/lims/NuevaOrdenLimsDialog', () => () => null);
jest.mock('../../components/lims/EditarOrdenLimsDialog', () => () => null);
jest.mock('../../components/lims/QuitarExamenesOrdenDialog', () => () => null);

/** Orden ficticia (sin PHI real). */
const ORDEN = {
  id: 7,
  numero: '2026-00007',
  paciente: 99,
  paciente_nombre: 'Paciente Prueba',
  paciente_dni: '00000001',
  paciente_edad: 40,
  paciente_sexo: 'F',
  estado: 'EN_PROCESO',
  estado_obra_social: 'AUTORIZADO',
  origen_solicitud: 'AMBULATORIO',
  procedencia_display: 'Consultorio de prueba',
  resultados: [
    { id: 1, tipo_examen: 1, valor_obtenido: '', estado: 'PENDIENTE' },
    { id: 2, tipo_examen: 2, valor_obtenido: '', estado: 'PENDIENTE' },
  ],
  tubos_pendientes_extraccion: [],
  tubos_pendientes_recepcion: [],
};

function renderDetalle() {
  return render(
    <MemoryRouter
      initialEntries={[
        { pathname: '/laboratorio/ordenes/7', ...withNavBack('/laboratorio/ordenes', '← Volver al listado') },
      ]}
    >
      <Routes>
        <Route path="/laboratorio/ordenes/:id" element={<OrdenLimsDetalle />} />
        <Route path="/laboratorio/ordenes" element={<div>Listado</div>} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  mockGetSolicitud.mockReset().mockResolvedValue(ORDEN);
});

describe('OrdenLimsDetalle — ficha a todo el ancho', () => {
  it('franja sticky con paciente, DNI y orden', async () => {
    renderDetalle();
    const franja = await screen.findByTestId('orden-lims-franja-paciente');
    expect(within(franja).getByText('Paciente Prueba', { exact: false })).toBeInTheDocument();
    expect(within(franja).getByText('DNI 00000001')).toBeInTheDocument();
    expect(within(franja).getByText('Orden 2026-00007')).toBeInTheDocument();
    expect(franja).toHaveStyle({ position: 'sticky', top: '60px' });
    // Sin fecha de nacimiento en la respuesta no se muestra «Nac.».
    expect(within(franja).queryByTestId('orden-detalle-nacimiento')).not.toBeInTheDocument();
  });

  it('franja: «Nac.» con la fecha ya enviada, conservando DNI, edad y sexo', async () => {
    mockGetSolicitud.mockResolvedValue({ ...ORDEN, paciente_fecha_nacimiento: '1986-03-05' });
    renderDetalle();
    const franja = await screen.findByTestId('orden-lims-franja-paciente');
    expect(within(franja).getByTestId('orden-detalle-nacimiento')).toHaveTextContent('Nac. 05/03/1986');
    expect(within(franja).getByText('DNI 00000001')).toBeInTheDocument();
    expect(within(franja).getByText(/40 a · F/)).toBeInTheDocument();
  });

  it('conserva data-demo, volver contextual, acciones y pestañas', async () => {
    const { container } = renderDetalle();
    await screen.findByTestId('orden-lims-franja-paciente');
    expect(container.querySelector('[data-demo="page-lims-detalle"]')).toHaveAttribute(
      'data-demo-order',
      '2026-00007'
    );
    expect(container.querySelector('[data-demo="lims-tab-0"]')).toBeInTheDocument();
    expect(container.querySelector('[data-demo="lims-tab-1"]')).toBeInTheDocument();
    expect(container.querySelector('[data-demo="lims-content"]')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Orden 2026-00007' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Acciones de orden' })).toBeInTheDocument();
    expect(screen.getByText('Obra social: Autorizado', { exact: false })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Secciones de laboratorio' });
    expect(within(nav).getByRole('link', { name: /Órdenes LIMS/ })).toHaveAttribute('aria-current', 'page');

    // Resumen inicial; «Cargar resultados» abre la pestaña Resultados en la misma pantalla.
    expect(screen.getByText('Resumen orden')).toBeInTheDocument();
    expect(screen.queryByTestId('carga-resultados-stub')).not.toBeInTheDocument();
    userEvent.click(screen.getByRole('button', { name: 'Cargar resultados' }));
    expect(screen.getByTestId('carga-resultados-stub')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Resultados' })).toHaveAttribute('aria-selected', 'true');
  });

  it('las acciones quedan en la franja fija, con Guardar antes de Cancelar', async () => {
    renderDetalle();
    const franja = await screen.findByTestId('orden-lims-franja-paciente');
    const acciones = within(franja).getByRole('group', { name: 'Acciones de orden' });
    const cancelar = within(acciones).getByRole('button', { name: 'Cancelar orden' });
    expect(within(acciones).queryByRole('button', { name: 'Guardar avance' })).not.toBeInTheDocument();

    userEvent.click(within(acciones).getByRole('button', { name: 'Cargar resultados' }));
    const guardar = within(acciones).getByRole('button', { name: 'Guardar avance' });
    expect(guardar.compareDocumentPosition(cancelar)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it('fechas de solicitud y extracción junto al número de orden', async () => {
    mockGetSolicitud.mockResolvedValue({
      ...ORDEN,
      fecha_solicitud: '2026-12-15T20:30:00',
      fecha_toma_muestra: '2026-12-15T20:31:00',
    });
    renderDetalle();
    const franja = await screen.findByTestId('orden-lims-franja-paciente');
    expect(within(franja).getByTestId('orden-lims-fechas')).toHaveTextContent(
      'Solicitud 15/12/2026 20:30 · Extracción 15/12/2026 20:31'
    );
  });

  it('avisos: etiqueta corta siempre en la franja y detalle al tocarla', async () => {
    mockGetSolicitud.mockResolvedValue({
      ...ORDEN,
      tubos_pendientes_recepcion: [{ id: 3, codigo_barra: 'MUE-1' }],
    });
    renderDetalle();
    const franja = await screen.findByTestId('orden-lims-franja-paciente');
    const avisos = within(franja).getByRole('group', { name: 'Avisos de la orden' });
    expect(within(avisos).getByText('0/2 resultados')).toBeInTheDocument();
    expect(screen.queryByText(/guardar resultados de a poco/)).not.toBeInTheDocument();

    userEvent.click(within(avisos).getByRole('button', { name: 'Falta recepcionar 1 tubo' }));
    const detalle = await screen.findByRole('dialog', { name: 'Falta recepcionar 1 tubo' });
    expect(detalle).toHaveTextContent('Hay tubos sin recepcionar');
    expect(detalle).toHaveTextContent('MUE-1');
  });

  it('EN_PROCESO: «Cargar resultados» es el CTA principal (contained), único y primero', async () => {
    renderDetalle();
    await screen.findByTestId('orden-lims-franja-paciente');
    const ctas = screen.getAllByRole('button', { name: 'Cargar resultados' });
    expect(ctas).toHaveLength(1);
    expect(ctas[0]).toHaveClass('MuiButton-contained');
    expect(ctas[0]).toHaveClass('MuiButton-containedPrimary');
    const acciones = ctas[0].parentElement!;
    expect(within(acciones).getAllByRole('button')[0]).toBe(ctas[0]);
  });

  it('con resultados completos no ofrece «Cargar resultados»', async () => {
    mockGetSolicitud.mockResolvedValue({
      ...ORDEN,
      resultados: [
        { id: 1, tipo_examen: 1, valor_obtenido: '5', estado: 'CARGADO' },
        { id: 2, tipo_examen: 2, valor_obtenido: '7', estado: 'CARGADO' },
      ],
    });
    renderDetalle();
    await screen.findByTestId('orden-lims-franja-paciente');
    expect(screen.queryByRole('button', { name: 'Cargar resultados' })).not.toBeInTheDocument();
  });

  it('«Volver al listado» respeta withNavBack', async () => {
    renderDetalle();
    await screen.findByTestId('orden-lims-franja-paciente');
    userEvent.click(screen.getByRole('button', { name: '← Volver al listado' }));
    expect(await screen.findByText('Listado')).toBeInTheDocument();
  });
});
