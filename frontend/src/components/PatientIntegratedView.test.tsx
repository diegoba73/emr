import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import PatientIntegratedView from './PatientIntegratedView';
import type { Paciente } from '../types';

let mockRol = 'LABORATORIO';
jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }));
jest.mock('../contexts/DataContext', () => ({
  useData: () => ({ currentUser: { id: 1, rol: mockRol } }),
}));
jest.mock('../services/apiService', () => ({ updatePaciente: jest.fn() }));
jest.mock('../services/api', () => ({
  apiService: { getAtenciones: jest.fn().mockResolvedValue({ results: [] }) },
}));
jest.mock('../services/limsApi', () => ({
  downloadInformeLimsPdf: jest.fn(),
  getSolicitudExamen: jest.fn(),
  listSolicitudesExamen: jest.fn().mockResolvedValue([]),
}));
jest.mock('../services/limsMicroApi', () => ({
  downloadInformeMicroPdf: jest.fn(),
  listEstudiosMicrobiologia: jest.fn().mockResolvedValue([]),
}));
jest.mock('../modules/atenciones/components/AtencionDetailDrawer', () => () => null);
jest.mock('./lims/ResultadosOrdenLista', () => () => null);
jest.mock('./lims/UltimosResultadosPaciente', () => () => null);

// Ficha liviana: sin `user`, se trata como persona sin cuenta del portal.
const paciente = {
  id: 9,
  nombre: 'ANA',
  apellido: 'TEST',
  dni: '30111222',
  fecha_nacimiento: '1990-01-01',
  telefono: '2995550000',
  email: 'ana@example.com',
  observaciones: 'Observación previa',
} as Paciente;

const abrirEdicion = async () => {
  render(<PatientIntegratedView paciente={paciente} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Modo Edición' }));
};

it.each(['LABORATORIO', 'BIOQUIMICO'])(
  '%s: doble clic no abre observaciones ni el email de una persona sin cuenta',
  async (rol) => {
    mockRol = rol;
    await abrirEdicion();
    fireEvent.doubleClick(screen.getByText('Observación previa'));
    fireEvent.doubleClick(screen.getByText('ana@example.com'));
    expect(screen.queryByDisplayValue('Observación previa')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('ana@example.com')).not.toBeInTheDocument();
    fireEvent.doubleClick(screen.getByText('2995550000'));
    expect(screen.getByDisplayValue('2995550000')).toBeInTheDocument();
  }
);

it('secretaría edita observaciones con doble clic', async () => {
  mockRol = 'SECRETARIA';
  await abrirEdicion();
  fireEvent.doubleClick(screen.getByText('Observación previa'));
  expect(screen.getByDisplayValue('Observación previa')).toBeInTheDocument();
});
