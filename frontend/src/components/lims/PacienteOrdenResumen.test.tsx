import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PacienteOrdenResumen from './PacienteOrdenResumen';
import { apiService } from '../../services/api';
import type { Paciente } from '../../types';

jest.mock('../../services/api', () => ({ apiService: { getPaciente: jest.fn() } }));
jest.mock('../PacienteFormDialog', () => (props: { open: boolean; onClose: () => void }) =>
  props.open ? <button onClick={props.onClose}>cerrar ficha</button> : null
);

const getPaciente = apiService.getPaciente as jest.Mock;
const ficha = {
  id: 7,
  nombre: 'ANA',
  apellido: 'TEST',
  dni: '30111222',
  fecha_nacimiento: '1990-01-02',
  edad: 36,
  sexo: 'F',
  obra_social: 'OSDE',
  numero_afiliado: '1',
} as Paciente;

beforeEach(() => getPaciente.mockReset());

it('muestra la ficha completa y marca lo que falta', async () => {
  getPaciente.mockResolvedValue(ficha);
  render(<PacienteOrdenResumen pacienteId={7} puedeEditar={false} onActualizado={jest.fn()} />);
  expect(await screen.findByText('30111222')).toBeInTheDocument();
  expect(screen.getByText(/36 años/)).toBeInTheDocument();
  expect(screen.getByText('Femenino')).toBeInTheDocument();
  expect(screen.getByText('OSDE · Afiliado 1')).toBeInTheDocument();
  // Teléfono, email y dirección
  expect(screen.getAllByText('Sin cargar')).toHaveLength(3);
  expect(screen.queryByRole('button', { name: 'Editar datos' })).not.toBeInTheDocument();
});

it.each([
  ['sin cambio de cobertura', { telefono: '299' }, false],
  ['con cambio de cobertura', { obra_social: 'SEROS' }, true],
])('al cerrar la edición relee la ficha %s', async (_n, cambio, cambioCobertura) => {
  const nueva = { ...ficha, ...cambio };
  getPaciente.mockResolvedValueOnce(ficha).mockResolvedValueOnce(nueva);
  const onActualizado = jest.fn();
  render(<PacienteOrdenResumen pacienteId={7} puedeEditar onActualizado={onActualizado} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  await waitFor(() => expect(onActualizado).toHaveBeenCalledWith(nueva, cambioCobertura));
});

it('si falla la lectura avisa y permite reintentar', async () => {
  getPaciente.mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce(ficha);
  render(<PacienteOrdenResumen pacienteId={7} puedeEditar onActualizado={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  expect(await screen.findByText('30111222')).toBeInTheDocument();
});
