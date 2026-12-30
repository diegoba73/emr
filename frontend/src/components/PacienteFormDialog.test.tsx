import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PacienteFormDialog from './PacienteFormDialog';
import {
  convertirControlAmbiental,
  createPaciente,
  getCandidatosDuplicadoPaciente,
  updatePaciente,
} from '../services/apiService';
import { pacientesService } from '../services/pacientes';
import type { Paciente } from '../types';

jest.mock('../services/apiService', () => ({
  convertirControlAmbiental: jest.fn(),
  createPaciente: jest.fn(),
  updatePaciente: jest.fn(),
  getCandidatosDuplicadoPaciente: jest.fn().mockResolvedValue({ bloquea_alta: false, resultados: [] }),
}));
jest.mock('../services/pacientes', () => ({ pacientesService: { getById: jest.fn() } }));
jest.mock('../services/obrasSociales', () => ({ listObrasSociales: async () => [] }));
jest.mock('./PacienteAfiliacionesEditor', () => () => <div>Afiliaciones de la persona</div>);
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
it('con datos clínicos de solo lectura los muestra pero no los envía', async () => {
  (pacientesService.getById as jest.Mock).mockResolvedValue({ ...patient, observaciones: 'Previa' });
  (updatePaciente as jest.Mock).mockResolvedValue(patient);
  render(
    <PacienteFormDialog open mode="edit" clinicosSoloLectura paciente={patient} onSaved={jest.fn()} onClose={jest.fn()} />,
  );
  expect(await screen.findByDisplayValue('Previa')).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Teléfono'), { target: { value: '299555' } });
  fireEvent.click(screen.getByRole('button', { name: 'Guardar Cambios' }));
  await waitFor(() => expect(updatePaciente).toHaveBeenCalled());
  const payload = (updatePaciente as jest.Mock).mock.calls[0][1];
  expect(payload.telefono).toBe('299555');
  ['observaciones', 'antecedentes_personales', 'antecedentes_familiares'].forEach((k) =>
    expect(payload).not.toHaveProperty(k),
  );
});
it.each([
  ['sin cuenta del portal', null, true],
  ['con cuenta del portal', 44, false],
])('edición limitada: DNI y email %s', async (_n, cuenta, soloLectura) => {
  // La ficha liviana no trae `user`: se decide con la completa.
  (pacientesService.getById as jest.Mock).mockResolvedValue({
    ...patient,
    dni: '30111222',
    email: 'ana@example.com',
    user: cuenta,
  });
  (updatePaciente as jest.Mock).mockResolvedValue(patient);
  render(
    <PacienteFormDialog
      open
      mode="edit"
      clinicosSoloLectura
      identidadSinCuentaSoloLectura
      paciente={patient}
      onSaved={jest.fn()}
      onClose={jest.fn()}
    />,
  );
  const dni = await screen.findByDisplayValue('30111222');
  const email = screen.getByDisplayValue('ana@example.com');
  expect(dni).toHaveProperty('disabled', soloLectura);
  expect(email).toHaveProperty('disabled', soloLectura);
  fireEvent.change(screen.getByLabelText('Teléfono'), { target: { value: '299555' } });
  fireEvent.click(screen.getByRole('button', { name: 'Guardar Cambios' }));
  await waitFor(() => expect(updatePaciente).toHaveBeenCalled());
  const payload = (updatePaciente as jest.Mock).mock.calls[0][1];
  expect(payload.telefono).toBe('299555');
  expect('dni' in payload).toBe(!soloLectura);
  expect('email' in payload).toBe(!soloLectura);
});
it('control ambiental conserva el código editable en edición limitada', async () => {
  (pacientesService.getById as jest.Mock).mockResolvedValue({
    ...patient,
    dni: 'AMB-000001',
    es_control_ambiental: true,
    user: null,
  });
  render(
    <PacienteFormDialog
      open
      mode="edit"
      identidadSinCuentaSoloLectura
      paciente={patient}
      onSaved={jest.fn()}
      onClose={jest.fn()}
    />,
  );
  expect(await screen.findByDisplayValue('AMB-000001')).not.toBeDisabled();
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

const etiquetaSitio = 'Agregar Sitio de toma de muestra Ambiental (ej. UCO 4 / BOX)';
const convertir = 'Convertir en sitio de control ambiental';

function verificarSoloSitio() {
  expect(screen.getByLabelText(/^Nombre del lugar\s\*$/i)).toBeInTheDocument();
  expect(screen.getByLabelText('Detalle')).toBeInTheDocument();
  expect(screen.getByLabelText('Código interno')).toBeInTheDocument();
  expect(screen.getByLabelText('Observaciones')).toBeInTheDocument();
  expect(screen.getAllByRole('textbox')).toHaveLength(4);
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/fecha de nacimiento/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/contacto|cobertura|complementarios|antecedentes|afiliaciones|sexo/i)).not.toBeInTheDocument();
}

it('permite alternar el alta y no envía datos ocultos ni una cobertura vacía', async () => {
  const saved = { id: 90, nombre: 'UCO 4', apellido: 'BOX', dni: 'AMB-000001', es_control_ambiental: true } as Paciente;
  (createPaciente as jest.Mock).mockResolvedValue(saved);
  const onSaved = jest.fn();
  render(<PacienteFormDialog open mode="create" onSaved={onSaved} onClose={jest.fn()} />);
  fireEvent.change(screen.getByLabelText('Teléfono'), { target: { value: '123' } });
  fireEvent.click(screen.getByLabelText(etiquetaSitio));
  verificarSoloSitio();
  fireEvent.click(screen.getByLabelText(etiquetaSitio));
  expect(screen.getByLabelText('Teléfono')).toHaveValue('123');
  expect(screen.getByText('Cobertura')).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(etiquetaSitio));
  fireEvent.change(screen.getByLabelText(/^Nombre del lugar\s\*$/i), { target: { value: 'uco 4' } });
  fireEvent.change(screen.getByLabelText(/^Detalle$/i), { target: { value: 'box' } });
  fireEvent.change(screen.getByLabelText('Observaciones'), { target: { value: '  Puerta  ' } });
  fireEvent.click(screen.getByRole('button', { name: 'Crear control ambiental' }));
  await waitFor(() => expect(createPaciente).toHaveBeenCalled());
  const payload = (createPaciente as jest.Mock).mock.calls[0][0];
  expect(payload).toEqual({
    nombre: 'UCO 4', apellido: 'BOX', es_control_ambiental: true, dni: '', observaciones: 'Puerta',
  });
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
});

it('edita un sitio sin exponer datos de persona ni cambiar su tipo o afiliaciones', async () => {
  const sitio = { ...patient, nombre: 'SALA 1', es_control_ambiental: true, telefono: '123', obra_social: 'TEST' };
  (pacientesService.getById as jest.Mock).mockResolvedValue(sitio);
  render(<PacienteFormDialog open mode="edit" paciente={patient} puedeConvertir onSaved={jest.fn()} onClose={jest.fn()} />);
  await screen.findByDisplayValue('SALA 1');
  verificarSoloSitio();
  expect(screen.queryByRole('button', { name: convertir })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Observaciones'), { target: { value: 'Nota' } });
  fireEvent.click(screen.getByRole('button', { name: 'Guardar Cambios' }));
  await waitFor(() => expect(updatePaciente).toHaveBeenCalledWith(patient.id, {
    nombre: 'SALA 1', apellido: 'TEST', dni: '123', observaciones: 'Nota',
  }));
});

it('no ofrece convertir sin permiso ni mientras haya cambios pendientes', async () => {
  (pacientesService.getById as jest.Mock).mockResolvedValue(patient);
  const props = { paciente: patient, onSaved: jest.fn(), onClose: jest.fn() };
  const view = render(<PacienteFormDialog open mode="edit" {...props} />);
  await screen.findByDisplayValue('ANA');
  expect(screen.queryByRole('button', { name: convertir })).not.toBeInTheDocument();
  view.rerender(<PacienteFormDialog open mode="edit" puedeConvertir {...props} />);
  fireEvent.change(screen.getByLabelText('Observaciones'), { target: { value: 'Sin guardar' } });
  expect(screen.getByRole('button', { name: convertir })).toBeDisabled();
  expect(convertirControlAmbiental).not.toHaveBeenCalled();
});

it('convierte solo al confirmar, conserva el formulario al volver y refresca la ficha', async () => {
  const sitio = { ...patient, es_control_ambiental: true };
  (pacientesService.getById as jest.Mock).mockResolvedValue(patient);
  (convertirControlAmbiental as jest.Mock).mockResolvedValue(sitio);
  const onSaved = jest.fn();
  const onClose = jest.fn();
  render(<PacienteFormDialog open mode="edit" paciente={patient} puedeConvertir onSaved={onSaved} onClose={onClose} />);
  fireEvent.click(await screen.findByRole('button', { name: convertir }));
  expect(screen.getByText(/se conservarán/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Volver' }));
  expect(screen.getByDisplayValue('ANA')).toBeInTheDocument();
  expect(convertirControlAmbiental).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: convertir }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirmar conversión' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith(sitio));
  expect(convertirControlAmbiental).toHaveBeenCalledWith(patient.id);
  expect(updatePaciente).not.toHaveBeenCalled();
  expect(onClose).toHaveBeenCalledTimes(1);
});
