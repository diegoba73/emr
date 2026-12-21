import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PacienteFormDialog from './PacienteFormDialog';
import {
  createPaciente,
  getCandidatosDuplicadoPaciente,
  updatePaciente,
} from '../services/apiService';
import { pacientesService } from '../services/pacientes';
import type { Paciente } from '../types';

jest.mock('../services/apiService', () => ({
  createPaciente: jest.fn(),
  updatePaciente: jest.fn(),
  getCandidatosDuplicadoPaciente: jest.fn().mockResolvedValue({ bloquea_alta: false, resultados: [] }),
}));
jest.mock('../services/pacientes', () => ({ pacientesService: { getById: jest.fn() } }));
const patient = { id: 8, nombre: 'ANA', apellido: 'TEST', dni: '123', fecha_nacimiento: '1990-01-01' } as Paciente;
beforeEach(() => {
  jest.resetAllMocks();
  (getCandidatosDuplicadoPaciente as jest.Mock).mockResolvedValue({ bloquea_alta: false, resultados: [] });
});
it('precompleta el DNI inicial al abrir desde la agenda', () => {
  render(
    <PacienteFormDialog
      open
      mode="create"
      initialValues={{ dni: '30111999' }}
      onSaved={jest.fn()}
      onClose={jest.fn()}
    />,
  );
  expect(screen.getByDisplayValue('30111999')).toBeInTheDocument();
});
it('agrupa el alta en secciones sin asterisco duplicado y con cierre accesible', () => {
  const onClose = jest.fn();
  render(<PacienteFormDialog open mode="create" onSaved={jest.fn()} onClose={onClose} />);
  ['Identificación', 'Contacto', 'Cobertura', 'Datos complementarios', 'Antecedentes y observaciones'].forEach(
    (s) => expect(screen.getByText(s)).toBeInTheDocument(),
  );
  const dialog = screen.getByRole('dialog');
  expect(dialog.textContent).not.toMatch(/\*\s*\*/);
  expect(screen.getByRole('button', { name: 'Cancelar' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Cerrar' }));
  expect(onClose).toHaveBeenCalled();
});
it('explica la fecha obligatoria antes de intentar crear', () => {
  render(<PacienteFormDialog open mode="create" onSaved={jest.fn()} onClose={jest.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Crear Paciente' }));
  expect(screen.getByRole('alert')).toHaveTextContent('fecha de nacimiento');
  expect(createPaciente).not.toHaveBeenCalled();
});
it('exige obra social al crear', () => {
  render(<PacienteFormDialog open mode="create" onSaved={jest.fn()} onClose={jest.fn()} />);
  // MUI agrega el asterisco de `required` con espacio fino (U+2009): \s lo cubre.
  fireEvent.change(screen.getByLabelText(/^Nombre\s\*$/i), { target: { value: 'Ana' } });
  fireEvent.change(screen.getByLabelText(/^Apellido\s\*$/i), { target: { value: 'Test' } });
  fireEvent.change(screen.getByLabelText(/^DNI\s\*$/i), { target: { value: '30111222' } });
  fireEvent.change(screen.getByLabelText(/Fecha de Nacimiento/i), {
    target: { value: '1990-01-01' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Crear Paciente' }));
  expect(screen.getByRole('alert')).toHaveTextContent(/obra social/i);
  expect(createPaciente).not.toHaveBeenCalled();
});
it('bloquea el alta y ofrece usar la ficha si el DNI ya existe', async () => {
  const existing = {
    id: 44,
    nombre: 'ANA',
    apellido: 'EXISTE',
    dni: '99887766',
    fecha_nacimiento: '1991-02-02',
  } as Paciente;
  (getCandidatosDuplicadoPaciente as jest.Mock).mockResolvedValue({
    bloquea_alta: true,
    resultados: [{ match: 'dni', paciente: existing }],
  });
  const onUseExisting = jest.fn();
  const onClose = jest.fn();
  render(
    <PacienteFormDialog
      open
      mode="create"
      onSaved={jest.fn()}
      onClose={onClose}
      onUseExisting={onUseExisting}
    />,
  );
  fireEvent.change(screen.getByLabelText(/DNI/i), { target: { value: '99887766' } });
  expect(await screen.findByText(/Ya existe un paciente con este DNI/i)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Crear Paciente' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Usar esta ficha' }));
  expect(onUseExisting).toHaveBeenCalledWith(existing);
  expect(onClose).toHaveBeenCalled();
  expect(createPaciente).not.toHaveBeenCalled();
});
it('carga la ficha completa y permite corregir DNI y conservar los campos omitidos en el listado', async () => {
  (pacientesService.getById as jest.Mock).mockResolvedValue({ ...patient, observaciones: 'Conservar', antecedentes_personales: 'Antecedente', estado_civil: 'Casada', familiar_nombre: 'Contacto', sexo: 'O' });
  (updatePaciente as jest.Mock).mockResolvedValue(patient);
  render(<PacienteFormDialog open mode="edit" paciente={patient} onSaved={jest.fn()} onClose={jest.fn()} />);
  const dni = await screen.findByDisplayValue('123');
  expect(dni).toBeEnabled();
  fireEvent.change(dni, { target: { value: '456' } });
  fireEvent.click(screen.getByRole('button', { name: 'Guardar Cambios' }));
  await waitFor(() => expect(updatePaciente).toHaveBeenCalledWith(8, expect.objectContaining({ dni: '456', observaciones: 'Conservar', antecedentes_personales: 'Antecedente', estado_civil: 'Casada', familiar_nombre: 'Contacto', sexo: 'O' })));
});
it('no permite guardar una edición si falla la lectura de la ficha completa', async () => {
  (pacientesService.getById as jest.Mock).mockRejectedValue(new Error('Ficha no disponible'));
  render(<PacienteFormDialog open mode="edit" paciente={patient} onSaved={jest.fn()} onClose={jest.fn()} />);
  await screen.findByRole('alert');
  expect(screen.getByRole('button', { name: 'Guardar Cambios' })).toBeDisabled();
  expect(updatePaciente).not.toHaveBeenCalled();
});
it('crea un control ambiental solo con el nombre del lugar', async () => {
  const saved = { id: 90, nombre: 'UCO 4', apellido: 'BOX', dni: 'AMB-000001', es_control_ambiental: true } as Paciente;
  (createPaciente as jest.Mock).mockResolvedValue(saved);
  const onSaved = jest.fn();
  render(<PacienteFormDialog open mode="create" onSaved={onSaved} onClose={jest.fn()} />);
  fireEvent.click(screen.getByLabelText(/control ambiental/i));
  fireEvent.change(screen.getByLabelText(/^Nombre del lugar\s\*$/i), { target: { value: 'uco 4' } });
  fireEvent.change(screen.getByLabelText(/^Detalle$/i), { target: { value: 'box' } });
  fireEvent.click(screen.getByRole('button', { name: 'Crear control ambiental' }));
  await waitFor(() => expect(createPaciente).toHaveBeenCalled());
  const payload = (createPaciente as jest.Mock).mock.calls[0][0];
  expect(payload).toMatchObject({ nombre: 'UCO 4', apellido: 'BOX', es_control_ambiental: true, dni: '' });
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
});
