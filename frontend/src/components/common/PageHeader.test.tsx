import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { Button } from '@mui/material';
import PageHeader from './PageHeader';

describe('PageHeader', () => {
  it('muestra título como h1, contexto y acciones operables', () => {
    const onNuevo = jest.fn();
    render(
      <PageHeader
        titulo="Médicos"
        contexto="12 profesionales activos"
        acciones={<Button onClick={onNuevo}>Nuevo Médico</Button>}
      />,
    );
    expect(screen.getByRole('heading', { level: 1, name: 'Médicos' })).toBeInTheDocument();
    expect(screen.getByText('12 profesionales activos')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Nuevo Médico' }));
    expect(onNuevo).toHaveBeenCalledTimes(1);
  });

  it('no renderiza contenedor de acciones ni contexto si no se pasan', () => {
    render(<PageHeader titulo="Auditoría" />);
    expect(screen.getByRole('heading', { level: 1, name: 'Auditoría' })).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
