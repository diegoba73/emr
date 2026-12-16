import React from 'react';
import { render, screen } from '@testing-library/react';
import OrdenLimsResumenPanel from './OrdenLimsResumenPanel';
import type { SolicitudExamenLims } from '../../types/lims';

it('muestra el diagnóstico de la orden', () => {
  const orden = { id: 1, paciente: 1, estado: 'EN_PROCESO', diagnostico: 'Control anual' };
  render(<OrdenLimsResumenPanel orden={orden as unknown as SolicitudExamenLims} />);
  expect(screen.getByText('Diagnóstico')).toBeInTheDocument();
  expect(screen.getByText('Control anual')).toBeInTheDocument();
});
