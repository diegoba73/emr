import React from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ResumenDelDia, { turnosPorAtenderHoy } from './ResumenDelDia';
import { useData } from '../contexts/DataContext';
import { countSolicitudesExamen } from '../services/limsApi';
import { countEstudiosMicrobiologia } from '../services/limsMicroApi';
import type { Turno } from '../types';

jest.mock('../contexts/DataContext', () => ({ useData: jest.fn() }));
jest.mock('../services/limsApi', () => ({ countSolicitudesExamen: jest.fn() }));
jest.mock('../services/limsMicroApi', () => ({ countEstudiosMicrobiologia: jest.fn() }));

const renderAs = (rol: string) => {
  (useData as jest.Mock).mockReturnValue({ currentUser: { id: 1, username: 'x', rol }, turnos: [], loading: {} });
  return render(
    <MemoryRouter>
      <ResumenDelDia />
    </MemoryRouter>
  );
};

beforeEach(() => {
  (countSolicitudesExamen as jest.Mock).mockReset().mockResolvedValue(5);
  (countEstudiosMicrobiologia as jest.Mock).mockReset().mockResolvedValue(2);
});

it('laboratorio ve el total de pendientes de clínica y microbiología', async () => {
  renderAs('LABORATORIO');
  expect(await screen.findByText('7')).toBeInTheDocument();
  expect(countSolicitudesExamen).toHaveBeenCalledWith(
    { estado: 'PENDIENTE', vista_extraccion: 'hoy' },
    expect.anything()
  );
});

it('si falla la consulta lo dice, sin mostrar cero', async () => {
  (countEstudiosMicrobiologia as jest.Mock).mockRejectedValue(new Error('x'));
  renderAs('LABORATORIO');
  expect(await screen.findByText('No se pudo consultar el total.')).toBeInTheDocument();
});

it('médico y paciente no consultan el laboratorio', () => {
  renderAs('MEDICO');
  expect(screen.getByText('No quedan turnos para hoy.')).toBeInTheDocument();
  const { container } = renderAs('PACIENTE');
  expect(container).toBeEmptyDOMElement();
  expect(countSolicitudesExamen).not.toHaveBeenCalled();
});

it('lista solo lo que falta atender hoy, por hora', () => {
  const ahora = new Date(2026, 11, 15, 10, 0);
  const t = (id: number, h: number, estado: string, dia = 15) =>
    ({
      id,
      estado,
      fecha_hora_inicio: new Date(2026, 11, dia, h).toISOString(),
      fecha_hora_fin: new Date(2026, 11, dia, h, 30).toISOString(),
    }) as unknown as Turno;
  const lista = [t(1, 15, 'CONFIRMADO'), t(2, 11, 'RESERVADO'), t(3, 8, 'CONFIRMADO'), t(4, 12, 'CANCELADO'), t(5, 11, 'RESERVADO', 16)];
  expect(turnosPorAtenderHoy(lista, ahora).map((x) => x.id)).toEqual([2, 1]);
});
