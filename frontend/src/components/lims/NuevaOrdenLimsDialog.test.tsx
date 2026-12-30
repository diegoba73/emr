import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import NuevaOrdenLimsDialog from './NuevaOrdenLimsDialog';
import { apiService } from '../../services/api';
import * as limsApi from '../../services/limsApi';
import * as limsMicroApi from '../../services/limsMicroApi';
import type { Paciente } from '../../types';

let mockRol = 'BIOQUIMICO';
const mockUser = { id: 1, get rol() { return mockRol; } };
jest.mock('../../contexts/DataContext', () => ({ useData: () => ({ currentUser: mockUser }) }));
jest.mock('../../services/api', () => ({
  apiService: { getPaciente: jest.fn(), buscarPacientes: jest.fn(), getMedico: jest.fn(), buscarMedicos: jest.fn() },
}));
jest.mock('../../services/apiService', () => ({ createMedico: jest.fn(), getEspecialidades: jest.fn() }));
jest.mock('../../services/limsApi');
jest.mock('../../services/limsMicroApi');
jest.mock('../../services/obrasSociales', () => ({ listObrasSociales: async () => [] }));
jest.mock('./UltimosResultadosPaciente', () => () => null);
jest.mock('./SolicitudAnalisisMaterialesForm', () => ({
  __esModule: true,
  default: (props: {
    onSelectedMaterialsChange: (c: string[]) => void;
    onToggleExamen: (id: number) => void;
  }) => (
    <button
      onClick={() => {
        props.onSelectedMaterialsChange(['SANGRE']);
        props.onToggleExamen(1);
      }}
    >
      elegir glucosa
    </button>
  ),
  RESUMEN_SELECCION_RESERVA_SCROLL_PX: 0,
  // Sin grilla: el ensayo queda como huérfano del primer material (un solo grupo).
  idsDeMaterial: () => ({ panelIds: [], examenIds: [] }),
}));
jest.mock('../PacienteFormDialog', () => (props: {
  open: boolean;
  clinicosSoloLectura?: boolean;
  identidadSinCuentaSoloLectura?: boolean;
  onClose: () => void;
}) =>
  props.open ? (
    <button
      onClick={props.onClose}
      data-identidad-protegida={String(Boolean(props.identidadSinCuentaSoloLectura))}
    >
      {props.clinicosSoloLectura ? 'cerrar ficha sin clínicos' : 'cerrar ficha completa'}
    </button>
  ) : null
);

const ana = {
  id: 7,
  nombre: 'ANA',
  apellido: 'VIEJO',
  dni: '30111222',
  fecha_nacimiento: '1990-01-02',
  obra_social: 'OSDE',
  numero_afiliado: 'A1',
} as Paciente;
const getPaciente = apiService.getPaciente as jest.Mock;

beforeEach(() => {
  jest.resetAllMocks();
  mockRol = 'BIOQUIMICO';
  (limsApi.getTiposExamenMap as jest.Mock).mockResolvedValue(new Map());
  (limsApi.listPanelesLims as jest.Mock).mockResolvedValue([]);
  (limsApi.listMaterialesPedidoLims as jest.Mock).mockResolvedValue([]);
  (limsApi.getRestriccionesEnsayosPaciente as jest.Mock).mockResolvedValue({});
  (limsApi.getRepeticionControlCandidatos as jest.Mock).mockResolvedValue({ disponible: false });
  (limsMicroApi.listTiposCultivoMicro as jest.Mock).mockResolvedValue([]);
  (limsMicroApi.listTiposMuestraMicro as jest.Mock).mockResolvedValue([]);
});

const abrir = () =>
  render(<NuevaOrdenLimsDialog open pacienteInicial={ana} onClose={jest.fn()} onCreated={jest.fn()} />);
const afiliado = () => screen.getByLabelText('N° afiliado') as HTMLInputElement;

it.each(['LABORATORIO', 'BIOQUIMICO'])('%s corrige la ficha sin perder lo cargado en la orden', async (rol) => {
  mockRol = rol;
  getPaciente
    .mockResolvedValueOnce(ana)
    .mockResolvedValueOnce({ ...ana, apellido: 'NUEVO', telefono: '299555' });
  abrir();
  const editar = await screen.findByRole('button', { name: 'Editar datos' });
  fireEvent.change(afiliado(), { target: { value: 'SOLO-PEDIDO' } });
  fireEvent.click(editar);
  // DNI/email de personas sin cuenta protegidos para la edición limitada.
  expect(screen.getByText('cerrar ficha sin clínicos')).toHaveAttribute('data-identidad-protegida', 'true');
  fireEvent.click(screen.getByText('cerrar ficha sin clínicos'));
  expect(await screen.findByText('299555')).toBeInTheDocument();
  expect(await screen.findByText(/NUEVO, ANA/)).toBeInTheDocument();
  expect(afiliado().value).toBe('SOLO-PEDIDO');
});

it('si cambia la cobertura de la ficha, la toma la orden', async () => {
  mockRol = 'SECRETARIA_LAB';
  getPaciente.mockResolvedValueOnce(ana).mockResolvedValueOnce({ ...ana, numero_afiliado: 'B2' });
  abrir();
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  expect(screen.getByText('cerrar ficha completa')).toHaveAttribute('data-identidad-protegida', 'false');
  fireEvent.click(screen.getByText('cerrar ficha completa'));
  await waitFor(() => expect(afiliado().value).toBe('B2'));
});

const crearPedido = () => screen.getByRole('button', { name: 'Crear pedido' });

it('si falla la relectura tras editar no deja emitir con la cobertura anterior; Reintentar la toma', async () => {
  mockRol = 'SECRETARIA_LAB';
  const b2 = { ...ana, numero_afiliado: 'B2' };
  getPaciente
    .mockResolvedValueOnce(ana)
    .mockRejectedValueOnce(new Error('red'))
    .mockResolvedValueOnce(b2);
  abrir();
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha completa'));
  expect(await screen.findByText(/Reintentá antes de emitir la orden/)).toBeInTheDocument();
  expect(afiliado().value).toBe('A1');
  expect(crearPedido()).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
  // Resumen y pedido quedan con la misma cobertura (B2).
  expect(await screen.findByText('OSDE · Afiliado B2')).toBeInTheDocument();
  await waitFor(() => expect(afiliado().value).toBe('B2'));
  await waitFor(() => expect(crearPedido()).not.toBeDisabled());
});

it('sin cambio de cobertura, Reintentar no pisa el afiliado elegido a mano', async () => {
  mockRol = 'SECRETARIA_LAB';
  getPaciente
    .mockResolvedValueOnce(ana)
    .mockRejectedValueOnce(new Error('red'))
    .mockResolvedValueOnce({ ...ana, telefono: '299555' });
  abrir();
  const editar = await screen.findByRole('button', { name: 'Editar datos' });
  fireEvent.change(afiliado(), { target: { value: 'SOLO-PEDIDO' } });
  fireEvent.click(editar);
  fireEvent.click(screen.getByText('cerrar ficha completa'));
  fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
  expect(await screen.findByText('299555')).toBeInTheDocument();
  expect(afiliado().value).toBe('SOLO-PEDIDO');
  await waitFor(() => expect(crearPedido()).not.toBeDisabled());
});

it('al cambiar la cobertura relee las restricciones de frecuencia del mismo paciente', async () => {
  mockRol = 'SECRETARIA_LAB';
  const restricciones = limsApi.getRestriccionesEnsayosPaciente as jest.Mock;
  let responder: (v: unknown) => void = () => undefined;
  restricciones
    .mockResolvedValueOnce({})
    .mockImplementationOnce(() => new Promise((r) => { responder = r; }));
  getPaciente.mockResolvedValueOnce(ana).mockResolvedValueOnce({ ...ana, numero_afiliado: 'B2' });
  abrir();
  fireEvent.click(await screen.findByRole('button', { name: 'Editar datos' }));
  fireEvent.click(screen.getByText('cerrar ficha completa'));
  await waitFor(() => expect(restricciones).toHaveBeenCalledTimes(2));
  expect(restricciones.mock.calls[1][0]).toBe(ana.id);
  // Mientras llegan los avisos de la cobertura nueva no se envía con los viejos.
  expect(crearPedido()).toBeDisabled();
  responder({});
  await waitFor(() => expect(crearPedido()).not.toBeDisabled());
});

describe('ficha inicial desactualizada', () => {
  it('si la ficha leída trae otra cobertura, la orden la toma', async () => {
    mockRol = 'SECRETARIA_LAB';
    const restricciones = limsApi.getRestriccionesEnsayosPaciente as jest.Mock;
    getPaciente.mockResolvedValueOnce({ ...ana, numero_afiliado: 'B2' });
    abrir();
    await waitFor(() => expect(afiliado().value).toBe('B2'));
    await waitFor(() => expect(restricciones).toHaveBeenCalledTimes(2));
  });

  it('no pisa la cobertura que el operador ya cambió a mano', async () => {
    mockRol = 'SECRETARIA_LAB';
    let responder: (p: Paciente) => void = () => undefined;
    getPaciente.mockImplementationOnce(() => new Promise((r) => { responder = r; }));
    abrir();
    await waitFor(() => expect(afiliado().value).toBe('A1'));
    fireEvent.change(afiliado(), { target: { value: 'MANUAL' } });
    responder({ ...ana, numero_afiliado: 'B2' });
    expect(await screen.findByText('OSDE · Afiliado B2')).toBeInTheDocument();
    expect(afiliado().value).toBe('MANUAL');
  });

  it('si la primera lectura falla sigue con la orden y el reintento corrige', async () => {
    mockRol = 'SECRETARIA_LAB';
    getPaciente
      .mockRejectedValueOnce(new Error('red'))
      .mockResolvedValueOnce({ ...ana, numero_afiliado: 'B2' });
    abrir();
    fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(afiliado().value).toBe('B2'));
  });
});

describe('envío durante la consulta de orden abierta', () => {
  const glucosa = { id: 1, codigo: 'GLU', nombre: 'Glucosa', activo: true };
  let responder: { ok: (v: unknown) => void; error: (e: unknown) => void };

  beforeEach(() => {
    mockRol = 'SECRETARIA_LAB';
    (limsApi.getTiposExamenMap as jest.Mock).mockResolvedValue(new Map([[1, glucosa]]));
    (limsApi.getOrdenAbiertaPaciente as jest.Mock).mockImplementation(
      () => new Promise((ok, error) => { responder = { ok, error }; })
    );
    getPaciente.mockResolvedValue(ana);
  });

  const enviar = async () => {
    const vista = abrir();
    fireEvent.click(await screen.findByText('elegir glucosa'));
    await waitFor(() => expect(crearPedido()).not.toBeDisabled());
    fireEvent.click(crearPedido());
    await waitFor(() => expect(limsApi.getOrdenAbiertaPaciente).toHaveBeenCalledTimes(1));
    return vista;
  };
  const crearCompleto = limsApi.createPedidoCompletoLims as jest.Mock;

  it.each([
    ['sin orden previa', (r: typeof responder) => r.ok(null)],
    ['respuesta con orden previa', (r: typeof responder) => r.ok({ id: 99, numero: 'L-99' })],
    ['error del GET', (r: typeof responder) => r.error(new Error('red'))],
  ])('si se cambia a mano el afiliado del pedido mientras espera, descarta el envío (%s)', async (_n, resolver) => {
    await enviar();
    fireEvent.change(afiliado(), { target: { value: 'C3' } });
    resolver(responder);
    expect(await screen.findByText(/Cambiaron los datos del pedido/)).toBeInTheDocument();
    expect(screen.queryByText(/L-99/)).not.toBeInTheDocument();
    expect(crearCompleto).not.toHaveBeenCalled();
    expect(limsApi.createSolicitudExamenLims).not.toHaveBeenCalled();
    // Al reenviar sale con lo que se ve (C3), una sola vez.
    crearCompleto.mockResolvedValue({ solicitudes_ids: [5], estudios_micro_ids: [] });
    (limsApi.getOrdenAbiertaPaciente as jest.Mock).mockResolvedValue(null);
    await waitFor(() => expect(crearPedido()).not.toBeDisabled());
    fireEvent.click(crearPedido());
    await waitFor(() => expect(crearCompleto).toHaveBeenCalledTimes(1));
    expect(crearCompleto.mock.calls[0][0]).toEqual(expect.objectContaining({ numero_afiliado: 'C3' }));
  });

  it('si se desmonta mientras espera no crea la orden', async () => {
    const { unmount } = await enviar();
    unmount();
    responder.ok(null);
    await new Promise((r) => setTimeout(r, 0));
    expect(crearCompleto).not.toHaveBeenCalled();
    expect(limsApi.createSolicitudExamenLims).not.toHaveBeenCalled();
  });

  it('sin cambios en la espera y sin orden previa crea el pedido una vez', async () => {
    crearCompleto.mockResolvedValue({ solicitudes_ids: [5], estudios_micro_ids: [] });
    await enviar();
    responder.ok(null);
    await waitFor(() => expect(crearCompleto).toHaveBeenCalledTimes(1));
    expect(crearCompleto.mock.calls[0][0]).toEqual(
      expect.objectContaining({ paciente_id: ana.id, numero_afiliado: 'A1' })
    );
    expect(screen.queryByText(/Cambiaron los datos del pedido/)).not.toBeInTheDocument();
  });

  it.each([
    ['respuesta con orden previa', (r: typeof responder) => r.ok({ id: 99, numero: 'L-99' })],
    ['error del GET', (r: typeof responder) => r.error(new Error('red'))],
  ])('si se edita la ficha mientras espera, descarta el envío (%s)', async (_n, resolver) => {
    await enviar();
    // Sin doble envío mientras se consulta.
    expect(crearPedido()).toBeDisabled();
    fireEvent.click(crearPedido());
    expect(limsApi.getOrdenAbiertaPaciente).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Editar datos' }));
    resolver(responder);
    expect(await screen.findByText(/Cambiaron los datos del pedido/)).toBeInTheDocument();
    expect(screen.queryByText(/L-99/)).not.toBeInTheDocument();
    expect(limsApi.createSolicitudExamenLims).not.toHaveBeenCalled();
    expect(limsApi.createPedidoCompletoLims).not.toHaveBeenCalled();
  });

  it('sin cambios en la espera ofrece agregar a la orden previa', async () => {
    await enviar();
    responder.ok({ id: 99, numero: 'L-99' });
    expect(await screen.findByText(/L-99/)).toBeInTheDocument();
  });
});

it('un rol sin permiso de edición ve los datos pero no los edita', async () => {
  mockRol = 'ENFERMERIA';
  getPaciente.mockResolvedValue(ana);
  abrir();
  expect(await screen.findByText('30111222')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Editar datos' })).not.toBeInTheDocument();
});
