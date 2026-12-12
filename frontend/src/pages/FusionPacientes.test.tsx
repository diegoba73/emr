import React from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import FusionPacientes from './FusionPacientes';
import { apiService } from '../services/api';
import {
  ejecutarFusion,
  getGruposSospechosos,
  previsualizarFusion,
} from '../services/pacienteFusion';

jest.mock('../services/api', () => ({
  apiService: { buscarPacientes: jest.fn() },
}));

jest.mock('../services/pacienteFusion', () => {
  const actual = jest.requireActual('../services/pacienteFusion');
  return {
    ...actual,
    getGruposSospechosos: jest.fn(),
    previsualizarFusion: jest.fn(),
    ejecutarFusion: jest.fn(),
  };
});

const grupos = getGruposSospechosos as jest.Mock;
const preview = previsualizarFusion as jest.Mock;
const ejecutar = ejecutarFusion as jest.Mock;

const A = { id: 1, dni: '111', apellido: 'PEREZ', nombre: 'JUAN', fecha_nacimiento: '1980-05-05' } as any;
const B = { id: 2, dni: '1110', apellido: 'PEREZ', nombre: 'JUAN', fecha_nacimiento: '1980-05-05', telefono: '299' } as any;

describe('FusionPacientes', () => {
  beforeEach(() => {
    (apiService.buscarPacientes as jest.Mock).mockResolvedValue([]);
    grupos.mockReset().mockResolvedValue([[A, B]]);
    preview.mockReset().mockResolvedValue({
      conservar: A,
      duplicado: B,
      registros: [{ clave: 'laboratorio.solicitudexamen', etiqueta: 'Solicitudes de Examen', duplicado: 3, conservar: 1 }],
      campos_completables: ['telefono'],
      bloqueos: [],
      avisos: [],
      puede_fusionar: true,
    });
    ejecutar.mockReset().mockResolvedValue({
      paciente_conservado_id: 1,
      paciente_eliminado_id: 2,
      registros_movidos: { 'laboratorio.solicitudexamen': 3 },
      consultas_hc_movidas: 0,
      campos_completados: ['telefono'],
      dni_reemplazado: false,
      cuenta_usuario_movida: false,
      paciente: A,
    });
  });

  it('elige desde posibles duplicados, previsualiza y fusiona con DNI de confirmación', async () => {
    render(<FusionPacientes />);
    const fila = await screen.findByText('DNI 1110');
    await userEvent.click(within(fila.closest('tr') as HTMLElement).getByRole('button', { name: 'Duplicada' }));

    await waitFor(() => expect(preview).toHaveBeenCalledWith(1, 2));
    expect(await screen.findByText('Solicitudes de Examen')).toBeInTheDocument();
    expect(screen.getByText(/Completar datos vacíos.*Teléfono/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Fusionar \(3 registros a mover\)/ }));
    const dialog = await screen.findByRole('dialog');
    const confirmar = within(dialog).getByRole('button', { name: 'Fusionar' });
    expect(confirmar).toBeDisabled();

    await userEvent.type(within(dialog).getByLabelText(/DNI de la ficha duplicada/), '1110');
    expect(confirmar).toBeEnabled();
    await userEvent.click(confirmar);

    await waitFor(() =>
      expect(ejecutar).toHaveBeenCalledWith({
        conservarId: 1,
        duplicadoId: 2,
        confirmarDniDuplicado: '1110',
        completarDatos: true,
        usarDniDuplicado: false,
      })
    );
    expect(await screen.findByText(/Fusión completada/)).toBeInTheDocument();
  });

  it('con bloqueos no ofrece fusionar', async () => {
    preview.mockResolvedValue({
      conservar: A,
      duplicado: B,
      registros: [],
      campos_completables: [],
      bloqueos: ['Órdenes abiertas el mismo día'],
      avisos: [],
      puede_fusionar: false,
    });
    render(<FusionPacientes />);
    const fila = await screen.findByText('DNI 1110');
    await userEvent.click(within(fila.closest('tr') as HTMLElement).getByRole('button', { name: 'Duplicada' }));
    expect(await screen.findByText('Órdenes abiertas el mismo día')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Fusionar/ })).not.toBeInTheDocument();
  });
});
