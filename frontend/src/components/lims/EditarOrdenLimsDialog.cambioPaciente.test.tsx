import React from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import EditarOrdenLimsDialog from './EditarOrdenLimsDialog';
import { apiService } from '../../services/api';
import { patchSolicitudExamenLims, postCambiarPacienteOrden } from '../../services/limsApi';

jest.mock('react-hot-toast', () => ({ __esModule: true, default: { success: jest.fn(), error: jest.fn() } }));
jest.mock('../../services/api', () => ({
  apiService: { getPaciente: jest.fn(), getMedico: jest.fn(), buscarPacientes: jest.fn(), buscarMedicos: jest.fn() },
}));
jest.mock('../../services/apiService', () => ({ createMedico: jest.fn(), getEspecialidades: jest.fn() }));
jest.mock('../../services/limsApi', () => {
  const actual = jest.requireActual('../../services/limsApi');
  return { ...actual, patchSolicitudExamenLims: jest.fn(), postCambiarPacienteOrden: jest.fn() };
});
jest.mock('../../contexts/DataContext', () => ({ useData: () => ({ currentUser: { id: 1, rol: 'laboratorio' } }) }));
jest.mock('./ObraSocialPedidoFields', () => ({ __esModule: true, default: () => null }));

const A = { id: 1, dni: '111', apellido: 'EQUIVOCADO', nombre: 'JUAN' } as any;
const B = { id: 2, dni: '222', apellido: 'CORRECTO', nombre: 'ANA' } as any;
const orden = {
  id: 5,
  numero: 'LAB-1',
  paciente: 1,
  origen_solicitud: 'AMBULATORIO_CEHTA',
  fecha_programada_toma: '2026-12-12',
  medico_externo_nombre: 'Dr Externo',
  medico_interno: null,
  observaciones: '',
} as any;

describe('EditarOrdenLimsDialog — cambio de paciente', () => {
  beforeEach(() => {
    (apiService.getPaciente as jest.Mock).mockResolvedValue(A);
    (apiService.buscarPacientes as jest.Mock).mockResolvedValue([A, B]);
    (postCambiarPacienteOrden as jest.Mock).mockResolvedValue({
      reimprimir_etiquetas: true,
      orden: { ...orden, paciente: 2 },
    });
    (patchSolicitudExamenLims as jest.Mock).mockResolvedValue({ ...orden, paciente: 2 });
  });

  it('usa la acción cambiar-paciente y avisa reimprimir', async () => {
    const onSaved = jest.fn();
    render(<EditarOrdenLimsDialog open orden={orden} onClose={jest.fn()} onSaved={onSaved} />);
    const dialog = await screen.findByRole('dialog');
    const input = within(dialog).getByLabelText(/Paciente \*/);
    await waitFor(() => expect((input as HTMLInputElement).value).toContain('EQUIVOCADO'));

    await userEvent.clear(input);
    await userEvent.type(input, 'CORR');
    await userEvent.click(await screen.findByText(/CORRECTO/));

    expect(await within(dialog).findByText(/Vas a pasar la orden, sus tubos/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }));

    await waitFor(() => expect(postCambiarPacienteOrden).toHaveBeenCalledWith(5, 2, expect.any(String)));
    await waitFor(() => expect(patchSolicitudExamenLims).toHaveBeenCalled());
    expect(onSaved).toHaveBeenCalled();
  });

  it('si el backend bloquea, muestra el motivo y no guarda la cabecera', async () => {
    (postCambiarPacienteOrden as jest.Mock).mockRejectedValue({
      response: { status: 409, data: { bloqueos: ['Hay resultados validados: desvalidalos antes de cambiar el paciente.'] } },
    });
    render(<EditarOrdenLimsDialog open orden={orden} onClose={jest.fn()} onSaved={jest.fn()} />);
    const dialog = await screen.findByRole('dialog');
    const input = within(dialog).getByLabelText(/Paciente \*/);
    await waitFor(() => expect((input as HTMLInputElement).value).toContain('EQUIVOCADO'));
    await userEvent.clear(input);
    await userEvent.type(input, 'CORR');
    await userEvent.click(await screen.findByText(/CORRECTO/));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }));

    expect(await within(dialog).findByText(/Hay resultados validados/)).toBeInTheDocument();
    expect(patchSolicitudExamenLims).not.toHaveBeenCalled();
  });
});
