import React from 'react';
import { render, screen } from '@testing-library/react';
import InstitutionalLogos from './InstitutionalLogos';
import { esTemporadaNavidad } from './GorroNavidad';

describe('gorros navideños en los logos institucionales', () => {
  afterEach(() => jest.useRealTimers());

  const fijarFecha = (fecha: Date) => jest.useFakeTimers().setSystemTime(fecha);

  it.each([
    [new Date(2026, 11, 7, 23, 59), false],
    [new Date(2026, 11, 8), true],
    [new Date(2026, 11, 25), true],
    [new Date(2027, 0, 6, 23, 59), true],
    [new Date(2027, 0, 7), false],
  ])('temporada en %s: %s', (fecha, esperado) => {
    expect(esTemporadaNavidad(fecha)).toBe(esperado);
  });

  it('pone un gorro a cada logo del login en temporada', () => {
    fijarFecha(new Date(2026, 11, 16));
    render(<InstitutionalLogos variant="login" />);
    expect(screen.getAllByTestId('gorro-navidad')).toHaveLength(2);
    expect(screen.getByAltText(/pueblo de luis/i)).toBeInTheDocument();
    expect(screen.getByAltText(/cehta/i)).toBeInTheDocument();
  });

  it('no los muestra fuera de temporada ni fuera del login', () => {
    fijarFecha(new Date(2026, 11, 16));
    const { unmount } = render(<InstitutionalLogos variant="compact" />);
    expect(screen.queryByTestId('gorro-navidad')).not.toBeInTheDocument();
    unmount();

    fijarFecha(new Date(2027, 1, 1));
    render(<InstitutionalLogos variant="login" />);
    expect(screen.queryByTestId('gorro-navidad')).not.toBeInTheDocument();
  });
});
