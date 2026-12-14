import React from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { getSolicitudExamen } from '../../services/limsApi';
import OrdenLimsDetalle from './OrdenLimsDetalle';

jest.mock('../../services/limsApi', () => ({
  getIqcPrecheck: async () => null,
  getSolicitudExamen: jest.fn(),
  listMuestrasPorSolicitud: async () => [],
}));
jest.mock('../../contexts/DataContext', () => ({
  useData: () => ({ currentUser: { id: 1, rol: 'LABORATORIO' } }),
}));
jest.mock('../../components/lims/CargaResultadosLims', () => () => null);
jest.mock('../../components/lims/OrdenLimsResumenPanel', () => () => null);
jest.mock('../../components/lims/MuestrasOrdenPanel', () => () => null);
jest.mock('../../components/lims/TomarMuestraOrdenDialog', () => () => null);
jest.mock('../../components/lims/EnviarInformeOrdenDialog', () => () => null);
jest.mock('../../components/lims/NuevaOrdenLimsDialog', () => () => null);
jest.mock('../../components/lims/EditarOrdenLimsDialog', () => () => null);
jest.mock('../../components/lims/QuitarExamenesOrdenDialog', () => () => null);

it.each([
  { tipo: 'PARCIAL', etiqueta: 'Último envío parcial' },
  { tipo: 'DEFINITIVO', etiqueta: 'Último envío definitivo' },
  { tipo: null, etiqueta: 'Envío previo sin tipo registrado' },
])('una orden finalizada distingue el último envío registrado ($tipo)', async ({ tipo, etiqueta }) => {
  (getSolicitudExamen as jest.Mock).mockResolvedValue({
    id: 42, numero: 'DEMO', paciente: 1, origen_solicitud: 'AMBULATORIO_ICPL',
    estado: 'FINALIZADO', resultados: [], fecha_informe_enviado: '2026-01-01T12:00:00Z',
    tipo_ultimo_informe_enviado: tipo,
  });
  render(
    <MemoryRouter initialEntries={['/laboratorio/ordenes/42']}>
      <Routes>
        <Route path="/laboratorio/ordenes/:id" element={<OrdenLimsDetalle />} />
      </Routes>
    </MemoryRouter>
  );
  expect(await screen.findByText(etiqueta)).toBeInTheDocument();
});
