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
  default: () => null,
  RESUMEN_SELECCION_RESERVA_SCROLL_PX: 0,
}));
jest.mock('../PacienteFormDialog', () => (props: {
  open: boolean;
  clinicosSoloLectura?: boolean;
  onClose: () => void;
}) =>
  props.open ? (
    <button onClick={props.onClose}>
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
  fireEvent.click(screen.getByText('cerrar ficha completa'));
  await waitFor(() => expect(afiliado().value).toBe('B2'));
});

it('un rol sin permiso de edición ve los datos pero no los edita', async () => {
  mockRol = 'ENFERMERIA';
  getPaciente.mockResolvedValue(ana);
  abrir();
  expect(await screen.findByText('30111222')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Editar datos' })).not.toBeInTheDocument();
});
