import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import AnnouncementsBanner from './AnnouncementsBanner';

const mockList = jest.fn();

jest.mock('../services/novedadesApi', () => ({
  listNovedadesActivas: (...args: unknown[]) => mockList(...args),
}));

describe('AnnouncementsBanner', () => {
  beforeEach(() => {
    jest.useRealTimers();
    mockList.mockReset();
    mockList.mockResolvedValue([]);
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('muestra una sola novedad a la vez en el home de staff', async () => {
    mockList.mockResolvedValue([
      {
        id: 1,
        titulo: 'Aviso staff',
        cuerpo: 'Mensaje para el dashboard.',
        fecha: '2026-11-02',
        activo: true,
        audiencia: 'staff',
        orden: 0,
      },
      {
        id: 2,
        titulo: 'Segundo aviso',
        cuerpo: 'Otro ítem.',
        activo: true,
        audiencia: 'all',
        orden: 1,
      },
    ]);
    render(<AnnouncementsBanner audience="staff" />);
    await waitFor(() => {
      expect(screen.getByTestId('announcements-banner')).toBeInTheDocument();
    });
    expect(mockList).toHaveBeenCalledWith('staff');
    expect(screen.getByText('Aviso staff')).toBeInTheDocument();
    expect(screen.queryByText('Segundo aviso')).not.toBeInTheDocument();
  });

  it('rota a la siguiente novedad tras el intervalo', async () => {
    jest.useFakeTimers();
    mockList.mockResolvedValue([
      {
        id: 1,
        titulo: 'Primera',
        cuerpo: 'Uno',
        activo: true,
        audiencia: 'staff',
        orden: 0,
      },
      {
        id: 2,
        titulo: 'Segunda',
        cuerpo: 'Dos',
        activo: true,
        audiencia: 'staff',
        orden: 1,
      },
    ]);
    render(<AnnouncementsBanner audience="staff" intervalSec={30} />);
    await waitFor(() => {
      expect(screen.getByText('Primera')).toBeInTheDocument();
    });
    act(() => {
      jest.advanceTimersByTime(30_000);
    });
    expect(screen.getByText('Segunda')).toBeInTheDocument();
    expect(screen.queryByText('Primera')).not.toBeInTheDocument();
    act(() => {
      jest.advanceTimersByTime(30_000);
    });
    expect(screen.getByText('Primera')).toBeInTheDocument();
  });

  it('muestra anuncios del portal paciente', async () => {
    mockList.mockResolvedValue([
      {
        id: 3,
        titulo: 'Aviso pacientes',
        cuerpo: 'Mensaje para el portal.',
        fecha: '2026-11-01',
        activo: true,
        audiencia: 'paciente',
        orden: 0,
      },
    ]);
    render(<AnnouncementsBanner audience="paciente" heading="Avisos" />);
    await waitFor(() => {
      expect(screen.getByText('Avisos')).toBeInTheDocument();
    });
    expect(mockList).toHaveBeenCalledWith('paciente');
    expect(screen.getByText('Aviso pacientes')).toBeInTheDocument();
  });

  it('se puede ocultar en la sesión', async () => {
    mockList.mockResolvedValue([
      {
        id: 1,
        titulo: 'Aviso staff',
        cuerpo: 'Mensaje para el dashboard.',
        activo: true,
        audiencia: 'staff',
        orden: 0,
      },
    ]);
    render(<AnnouncementsBanner audience="staff" />);
    await waitFor(() => {
      expect(screen.getByTestId('announcements-banner')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Ocultar novedades' }));
    await waitFor(() => {
      expect(screen.queryByTestId('announcements-banner')).not.toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar novedades' }));
    expect(screen.getByTestId('announcements-banner')).toBeInTheDocument();
    expect(screen.getByText('Aviso staff')).toBeInTheDocument();
  });

  it('no renderiza si no hay anuncios activos', async () => {
    mockList.mockResolvedValue([]);
    const { container } = render(<AnnouncementsBanner audience="staff" />);
    await waitFor(() => {
      expect(mockList).toHaveBeenCalled();
    });
    expect(container).toBeEmptyDOMElement();
  });
});
