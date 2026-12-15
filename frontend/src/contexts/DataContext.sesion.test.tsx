import React from 'react';
import { render, screen } from '@testing-library/react';
import { DataProvider, useData } from './DataContext';
import { authService } from '../services/auth';

jest.mock('../services/auth', () => ({
  authService: { getCurrentUser: jest.fn(), login: jest.fn(), logout: jest.fn() },
}));

/** Igual que ProtectedRoute: cargando → contenido, o login si no hay sesión. */
const vistos: string[] = [];
const Sonda = () => {
  const { isLoading, isAuthenticated } = useData();
  const estado = isLoading ? 'cargando' : isAuthenticated ? 'adentro' : 'login';
  vistos.push(estado);
  return <div>{estado}</div>;
};

it('al recargar espera la consulta de sesión antes de decidir que no hay usuario', async () => {
  (authService.getCurrentUser as jest.Mock).mockResolvedValue(null);
  render(<DataProvider><Sonda /></DataProvider>);
  expect(vistos[0]).toBe('cargando');
  expect(await screen.findByText('login')).toBeInTheDocument();
  expect(vistos.indexOf('cargando')).toBeLessThan(vistos.indexOf('login'));
});
