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
jest.mock('../../components/lims/CargaResultadosLims', () => () => (
  <div data-testid="carga-resultados-stub">Carga de resultados</div>
));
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
    expect(screen.getByText('Acciones de orden')).toBeInTheDocument();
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
