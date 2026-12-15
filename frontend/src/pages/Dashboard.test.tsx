import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import Dashboard from './Dashboard';
import { useData } from '../contexts/DataContext';
import type { User } from '../types';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  ...jest.requireActual('react-router-dom'),
  useNavigate: () => mockNavigate,
}));
jest.mock('../contexts/DataContext', () => ({ useData: jest.fn() }));
jest.mock('../components/AnnouncementsBanner', () => () => null);
jest.mock('../components/ResumenDelDia', () => () => null);

const renderAs = (user: Partial<User>) => {
  (useData as jest.Mock).mockReturnValue({ currentUser: user as User, isLoading: false });
  return render(<Dashboard />);
};

const accesos = () =>
  within(screen.getByRole('list', { name: 'Acciones Rápidas' }))
    .getAllByRole('heading', { level: 3 })
    .map((h) => h.textContent);

beforeEach(() => mockNavigate.mockClear());

describe('Dashboard', () => {
  it('saluda con rol y muestra los accesos del paciente sin unirlos', () => {
    renderAs({ id: 1, username: 'pac', first_name: 'Ana', last_name: 'Paz', rol: 'PACIENTE' });
    expect(
      screen.getByRole('heading', { level: 1, name: 'Bienvenido, Sr./Sra. Ana Paz' }),
    ).toBeInTheDocument();
    expect(screen.getByText('PACIENTE')).toBeInTheDocument();
    expect(accesos()).toEqual(['Atenciones Clínicas', 'Mis archivos', 'Mis turnos', 'Análisis clínico']);
    expect(screen.getByText('Reservar consultas y ver tus turnos')).toBeInTheDocument();
  });

  it('cada acceso navega a su destino por click o teclado', () => {
    renderAs({ id: 2, username: 'm', rol: 'MEDICO' });
    fireEvent.click(screen.getByRole('button', { name: /Buscar Paciente/ }));
    expect(mockNavigate).toHaveBeenLastCalledWith('/pacientes');
    const internacion = screen.getByRole('button', { name: /Internación/ });
    internacion.focus();
    expect(internacion).toHaveFocus();
    fireEvent.click(internacion);
    expect(mockNavigate).toHaveBeenLastCalledWith('/internacion');
  });

  it('médico no ve acciones LIMS y sí las clínicas', () => {
    renderAs({ id: 2, username: 'm', rol: 'MEDICO' });
    expect(accesos()).not.toContain('Nueva orden');
    expect(accesos()).toContain('Buscar Paciente');
    expect(accesos()).toContain('Ver calendario');
    expect(accesos()).toContain('Atenciones Clínicas');
  });

  it('admin ve nueva orden y no ve accesos retirados del dashboard', () => {
    renderAs({ id: 3, username: 'admin', rol: 'ADMIN' });
    expect(accesos()).toContain('Nueva orden');
    expect(accesos()).not.toContain('Nuevo turno');
    expect(accesos()).not.toContain('Recepción muestras');
    expect(accesos()).not.toContain('Estadísticas');
    expect(accesos()).not.toContain('Indicadores de calidad');
  });

  it('informa cuando el rol no tiene accesos', () => {
    renderAs({ id: 4, username: 'x', rol: 'OTRO_ROL' as unknown as User['rol'] });
    expect(screen.getByText('No hay acciones disponibles para tu rol')).toBeInTheDocument();
  });
});
