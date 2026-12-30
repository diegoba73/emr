import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import PacienteFormDialog from './PacienteFormDialog';
import PacienteAfiliacionesEditor from './PacienteAfiliacionesEditor';
import { updatePaciente } from '../services/apiService';
import { pacientesService } from '../services/pacientes';
import {
  listPacienteAfiliaciones,
  updatePacienteAfiliacion,
} from '../services/pacienteAfiliaciones';
import type { Paciente, PacienteAfiliacion } from '../types';

jest.mock('../services/apiService', () => ({
  convertirControlAmbiental: jest.fn(),
  createPaciente: jest.fn(),
  updatePaciente: jest.fn(),
  getCandidatosDuplicadoPaciente: jest.fn(),
}));
jest.mock('../services/pacientes', () => ({ pacientesService: { getById: jest.fn() } }));
jest.mock('../services/obrasSociales', () => ({ listObrasSociales: async () => [] }));
jest.mock('../services/pacienteAfiliaciones', () => ({
  listPacienteAfiliaciones: jest.fn(),
  createPacienteAfiliacion: jest.fn(),
  updatePacienteAfiliacion: jest.fn(),
  deletePacienteAfiliacion: jest.fn(),
}));

// Datos ficticios.
const ficha = {
  id: 8,
  nombre: 'ANA',
  apellido: 'TEST',
  dni: '123',
  fecha_nacimiento: '1990-01-01',
  obra_social: 'OS VIEJA',
  numero_afiliado: 'A-1',
  plan_obra_social: 'P1',
} as Paciente;
const vieja: PacienteAfiliacion = { id: 1, obra_social: 'OS VIEJA', numero_afiliado: 'A-1', plan: 'P1', es_principal: true, activo: true };
const nueva: PacienteAfiliacion = { id: 2, obra_social: 'OS NUEVA', numero_afiliado: 'B-2', plan: 'P2', es_principal: false, activo: true };

function demorada<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  jest.resetAllMocks();
  (pacientesService.getById as jest.Mock).mockResolvedValue(ficha);
  (updatePaciente as jest.Mock).mockResolvedValue(ficha);
});

async function abrirFicha(onClose = jest.fn()) {
  render(<PacienteFormDialog open mode="edit" paciente={ficha} onSaved={jest.fn()} onClose={onClose} />);
  await screen.findByText('OS NUEVA');
  await waitFor(() => expect(screen.getByRole('button', { name: 'Guardar Cambios' })).toBeEnabled());
  return onClose;
}

function controlesBloqueados(onClose: jest.Mock) {
  expect(screen.getByRole('button', { name: 'Guardar Cambios' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Cancelar' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Cerrar' })).toBeDisabled();
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
  expect(onClose).not.toHaveBeenCalled();
}

it('no deja guardar ni cerrar la ficha durante la mutación de afiliación y su recarga', async () => {
  const patch = demorada<PacienteAfiliacion>();
  const relectura = demorada<PacienteAfiliacion[]>();
  (listPacienteAfiliaciones as jest.Mock)
    .mockResolvedValueOnce([vieja, nueva])
    .mockReturnValueOnce(relectura.promise);
  (updatePacienteAfiliacion as jest.Mock).mockReturnValue(patch.promise);
  const onClose = await abrirFicha();

  fireEvent.click(screen.getByTitle('Marcar principal'));
  controlesBloqueados(onClose);

  await act(async () => patch.resolve({ ...nueva, es_principal: true }));
  // Sigue bloqueado mientras relee.
  controlesBloqueados(onClose);

  await act(async () =>
    relectura.resolve([{ ...vieja, es_principal: false }, { ...nueva, es_principal: true }]),
  );
  const guardar = screen.getByRole('button', { name: 'Guardar Cambios' });
  await waitFor(() => expect(guardar).toBeEnabled());
  fireEvent.click(guardar);
  await waitFor(() => expect(updatePaciente).toHaveBeenCalled());
  expect((updatePaciente as jest.Mock).mock.calls[0][1]).toEqual(
    expect.objectContaining({ obra_social: 'OS NUEVA', numero_afiliado: 'B-2', plan_obra_social: 'P2' }),
  );
});

it('si falla la recarga tras la mutación, guardar no reenvía la cobertura vieja', async () => {
  (listPacienteAfiliaciones as jest.Mock)
    .mockResolvedValueOnce([vieja, nueva])
    .mockRejectedValueOnce(new Error('sin red'));
  (updatePacienteAfiliacion as jest.Mock).mockResolvedValue({ ...nueva, es_principal: true });
  await abrirFicha();

  fireEvent.click(screen.getByTitle('Marcar principal'));
  expect(await screen.findByText(/No se pudieron releer las afiliaciones/)).toBeInTheDocument();
  const guardar = screen.getByRole('button', { name: 'Guardar Cambios' });
  await waitFor(() => expect(guardar).toBeEnabled());
  fireEvent.change(screen.getByLabelText('Teléfono'), { target: { value: '299555' } });
  fireEvent.click(guardar);
  await waitFor(() => expect(updatePaciente).toHaveBeenCalled());
  const payload = (updatePaciente as jest.Mock).mock.calls[0][1];
  expect(payload.telefono).toBe('299555');
  ['obra_social', 'numero_afiliado', 'plan_obra_social'].forEach((k) => expect(payload).not.toHaveProperty(k));
});

describe('respuestas tras desmontar o volver a la misma ficha', () => {
  const b2: PacienteAfiliacion = { id: 9, obra_social: 'OS B', numero_afiliado: 'B2', plan: '', es_principal: true, activo: true };
  const crearProps = () => ({
    obraSocialForm: '',
    numeroAfiliadoForm: '',
    onPrincipalChange: jest.fn(),
    onOcupadoChange: jest.fn(),
    onCoberturaDesincronizada: jest.fn(),
  });

  it('la lectura de A que llega después de reemplazarlo por B (key) no llega al padre', async () => {
    const listaA = demorada<PacienteAfiliacion[]>();
    (listPacienteAfiliaciones as jest.Mock).mockImplementation((id: number) =>
      id === 1 ? listaA.promise : Promise.resolve([b2]),
    );
    const props = crearProps();
    const { rerender } = render(<PacienteAfiliacionesEditor key={1} pacienteId={1} {...props} />);
    rerender(<PacienteAfiliacionesEditor key={2} pacienteId={2} {...props} />);
    await screen.findByText('OS B');
    expect(props.onPrincipalChange).toHaveBeenLastCalledWith('OS B', 'B2', '');
    await act(async () => listaA.resolve([vieja]));
    expect(props.onPrincipalChange).toHaveBeenCalledTimes(1);
    expect(props.onPrincipalChange).toHaveBeenLastCalledWith('OS B', 'B2', '');
    expect(props.onOcupadoChange).toHaveBeenLastCalledWith(false);
  });

  it('una mutación de A pendiente al desmontar no relee ni avisa al terminar', async () => {
    const patch = demorada<PacienteAfiliacion>();
    (listPacienteAfiliaciones as jest.Mock).mockImplementation((id: number) =>
      Promise.resolve(id === 1 ? [vieja, nueva] : [b2]),
    );
    (updatePacienteAfiliacion as jest.Mock).mockReturnValue(patch.promise);
    const props = crearProps();
    const { rerender } = render(<PacienteAfiliacionesEditor key={1} pacienteId={1} {...props} />);
    await screen.findByText('OS NUEVA');
    fireEvent.click(screen.getByTitle('Marcar principal'));
    rerender(<PacienteAfiliacionesEditor key={2} pacienteId={2} {...props} />);
    await screen.findByText('OS B');
    const lecturas = (listPacienteAfiliaciones as jest.Mock).mock.calls.length;
    props.onCoberturaDesincronizada.mockClear();
    props.onPrincipalChange.mockClear();
    await act(async () => patch.resolve({ ...nueva, es_principal: true }));
    expect((listPacienteAfiliaciones as jest.Mock).mock.calls.length).toBe(lecturas);
    expect(props.onCoberturaDesincronizada).not.toHaveBeenCalled();
    expect(props.onPrincipalChange).not.toHaveBeenCalled();
    expect(props.onOcupadoChange).toHaveBeenLastCalledWith(false);
  });

  it('A→B→A: la mutación de la primera visita a A no aplica en la segunda', async () => {
    const patch = demorada<PacienteAfiliacion>();
    (listPacienteAfiliaciones as jest.Mock).mockImplementation((id: number) =>
      Promise.resolve(id === 1 ? [vieja, nueva] : [b2]),
    );
    (updatePacienteAfiliacion as jest.Mock).mockReturnValue(patch.promise);
    const props = crearProps();
    const { rerender } = render(<PacienteAfiliacionesEditor pacienteId={1} {...props} />);
    await screen.findByText('OS NUEVA');
    fireEvent.click(screen.getByTitle('Marcar principal'));
    rerender(<PacienteAfiliacionesEditor pacienteId={2} {...props} />);
    await screen.findByText('OS B');
    rerender(<PacienteAfiliacionesEditor pacienteId={1} {...props} />);
    await screen.findByText('OS NUEVA');
    await waitFor(() => expect(props.onOcupadoChange).toHaveBeenLastCalledWith(false));
    const lecturas = (listPacienteAfiliaciones as jest.Mock).mock.calls.length;
    props.onCoberturaDesincronizada.mockClear();
    props.onOcupadoChange.mockClear();
    await act(async () => patch.resolve({ ...nueva, es_principal: true }));
    expect((listPacienteAfiliaciones as jest.Mock).mock.calls.length).toBe(lecturas);
    expect(props.onCoberturaDesincronizada).not.toHaveBeenCalled();
    expect(props.onOcupadoChange).not.toHaveBeenCalled();
    expect(screen.getByTitle('Marcar principal')).toBeEnabled();
  });

  it('en StrictMode lee, avisa la principal y se desbloquea', async () => {
    (listPacienteAfiliaciones as jest.Mock).mockResolvedValue([b2]);
    const props = crearProps();
    render(
      <React.StrictMode>
        <PacienteAfiliacionesEditor pacienteId={2} {...props} />
      </React.StrictMode>,
    );
    await screen.findByText('OS B');
    await waitFor(() => expect(props.onOcupadoChange).toHaveBeenLastCalledWith(false));
    expect(props.onPrincipalChange).toHaveBeenLastCalledWith('OS B', 'B2', '');
    expect(screen.getByRole('button', { name: 'Agregar' })).toBeDisabled(); // sin OS elegida
    expect(screen.getByLabelText('N° afiliado')).toBeEnabled();
  });
});

it('no aplica respuestas de otra ficha', async () => {
  const listaA = demorada<PacienteAfiliacion[]>();
  const patchA = demorada<PacienteAfiliacion>();
  (listPacienteAfiliaciones as jest.Mock).mockImplementation((id: number) =>
    id === 1 ? listaA.promise : Promise.resolve([{ ...nueva, id: 9, es_principal: true }]),
  );
  const onPrincipalChange = jest.fn();
  const onOcupadoChange = jest.fn();
  const onCoberturaDesincronizada = jest.fn();
  const props = { obraSocialForm: '', numeroAfiliadoForm: '', onPrincipalChange, onOcupadoChange, onCoberturaDesincronizada };
  const { rerender } = render(<PacienteAfiliacionesEditor pacienteId={1} {...props} />);
  rerender(<PacienteAfiliacionesEditor pacienteId={2} {...props} />);
  await screen.findByText('OS NUEVA');
  await act(async () => listaA.resolve([vieja]));
  expect(onPrincipalChange).toHaveBeenCalledTimes(1);
  expect(onPrincipalChange).toHaveBeenLastCalledWith('OS NUEVA', 'B-2', 'P2');
  expect(screen.queryByText('OS VIEJA')).not.toBeInTheDocument();

  // Mutación iniciada en la ficha 1 que termina después de pasar a la 3: no relee ni marca nada.
  (updatePacienteAfiliacion as jest.Mock).mockReturnValue(patchA.promise);
  (listPacienteAfiliaciones as jest.Mock).mockImplementation((id: number) =>
    Promise.resolve(id === 1 ? [vieja, { ...nueva, es_principal: false }] : []),
  );
  rerender(<PacienteAfiliacionesEditor pacienteId={1} {...props} />);
  await screen.findByText('OS VIEJA');
  fireEvent.click(screen.getByTitle('Marcar principal'));
  rerender(<PacienteAfiliacionesEditor pacienteId={3} {...props} />);
  const llamadasAntes = (listPacienteAfiliaciones as jest.Mock).mock.calls.length;
  onCoberturaDesincronizada.mockClear();
  await act(async () => patchA.reject(new Error('fallo')));
  expect((listPacienteAfiliaciones as jest.Mock).mock.calls.length).toBe(llamadasAntes);
  expect(onCoberturaDesincronizada).not.toHaveBeenCalled();
  expect(screen.queryByText(/No se pudo marcar como principal/)).not.toBeInTheDocument();
  expect(onOcupadoChange).toHaveBeenLastCalledWith(false);
});
