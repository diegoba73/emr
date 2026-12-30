import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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

it('tras editar, si falla la relectura queda pendiente y Reintentar entrega la ficha a la orden', async () => {
  const b2 = { ...ficha, numero_afiliado: 'B2' };
  getPaciente
    .mockResolvedValueOnce(ficha)
    .mockRejectedValueOnce(new Error('x'))
    .mockResolvedValueOnce(b2);
  const onActualizado = jest.fn();
  const onPendiente = jest.fn();
  render(
    <PacienteOrdenResumen
      pacienteId={7}
      puedeEditar
      onActualizado={onActualizado}
      onSincronizacionPendiente={onPendiente}
    />
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  expect(onPendiente).toHaveBeenLastCalledWith(true);
  fireEvent.click(screen.getByText('cerrar ficha'));
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  await waitFor(() => expect(onActualizado).toHaveBeenCalledWith(b2, true));
  expect(onActualizado).toHaveBeenCalledTimes(1);
  expect(onPendiente).toHaveBeenLastCalledWith(false);
});

it('si cambia el paciente durante la relectura no entrega la ficha anterior', async () => {
  let responder: (p: Paciente) => void = () => undefined;
  getPaciente
    .mockResolvedValueOnce(ficha)
    .mockImplementationOnce(() => new Promise((r) => { responder = r; }))
    .mockResolvedValueOnce({ ...ficha, id: 8, dni: '40111222' });
  const onActualizado = jest.fn();
  const onPendiente = jest.fn();
  const { rerender } = render(
    <PacienteOrdenResumen
      pacienteId={7}
      puedeEditar
      onActualizado={onActualizado}
      onSincronizacionPendiente={onPendiente}
    />
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  rerender(
    <PacienteOrdenResumen
      pacienteId={8}
      puedeEditar
      onActualizado={onActualizado}
      onSincronizacionPendiente={onPendiente}
    />
  );
  expect(onPendiente).toHaveBeenLastCalledWith(false);
  responder({ ...ficha, numero_afiliado: 'B2' });
  expect(await screen.findByText('40111222')).toBeInTheDocument();
  expect(onActualizado).not.toHaveBeenCalled();
});

it('no deja reabrir el editor mientras relee la ficha editada', async () => {
  let responder: (p: Paciente) => void = () => undefined;
  getPaciente
    .mockResolvedValueOnce(ficha)
    .mockImplementationOnce(() => new Promise((r) => { responder = r; }));
  const onActualizado = jest.fn();
  render(<PacienteOrdenResumen pacienteId={7} puedeEditar onActualizado={onActualizado} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  expect(screen.getByRole('button', { name: 'Editar datos' })).toBeDisabled();
  responder({ ...ficha, telefono: '299' });
  await waitFor(() => expect(onActualizado).toHaveBeenCalled());
  expect(screen.getByRole('button', { name: 'Editar datos' })).not.toBeDisabled();
});

it('la relectura vieja de A no habilita editar B mientras B sigue releyendo', async () => {
  const b = { ...ficha, id: 8, dni: '40111222' };
  const pendientes: Array<{ ok: (p: Paciente) => void; error: (e: unknown) => void }> = [];
  const demorada = () => new Promise<Paciente>((ok, error) => { pendientes.push({ ok, error }); });
  getPaciente
    .mockResolvedValueOnce(ficha) // lectura inicial A
    .mockImplementationOnce(demorada) // relectura A (queda pendiente)
    .mockResolvedValueOnce(b) // lectura inicial B
    .mockImplementationOnce(demorada) // relectura B (queda pendiente)
    .mockResolvedValueOnce(b); // reintento de B
  const onActualizado = jest.fn();
  const props = { puedeEditar: true, onActualizado };
  const { rerender } = render(<PacienteOrdenResumen pacienteId={7} {...props} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  rerender(<PacienteOrdenResumen pacienteId={8} {...props} />);
  expect(await screen.findByText('40111222')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  const editar = screen.getByRole('button', { name: 'Editar datos' });
  expect(editar).toBeDisabled();

  // Llega la relectura de A: no se entrega ni desbloquea el editor de B.
  await act(async () => pendientes[0].ok({ ...ficha, numero_afiliado: 'A1' }));
  expect(editar).toBeDisabled();
  expect(onActualizado).not.toHaveBeenCalled();

  // Si falla la relectura vigente de B, se puede reintentar.
  await act(async () => pendientes[1].error(new Error('x')));
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  await waitFor(() => expect(onActualizado).toHaveBeenCalledWith(b, false));
  expect(onActualizado).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('button', { name: 'Editar datos' })).not.toBeDisabled();
});

it('avisa la primera ficha leída (y su reintento), no la releída tras editar', async () => {
  getPaciente
    .mockRejectedValueOnce(new Error('x'))
    .mockResolvedValueOnce(ficha)
    .mockResolvedValueOnce({ ...ficha, telefono: '299' });
  const onFichaLeida = jest.fn();
  render(
    <PacienteOrdenResumen pacienteId={7} puedeEditar onActualizado={jest.fn()} onFichaLeida={onFichaLeida} />
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  await waitFor(() => expect(onFichaLeida).toHaveBeenCalledWith(ficha));
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha'));
  expect(await screen.findByText('299')).toBeInTheDocument();
  expect(onFichaLeida).toHaveBeenCalledTimes(1);
});

it('si falla la lectura avisa y permite reintentar', async () => {
  getPaciente.mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce(ficha);
  render(<PacienteOrdenResumen pacienteId={7} puedeEditar onActualizado={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  expect(await screen.findByText('30111222')).toBeInTheDocument();
});
