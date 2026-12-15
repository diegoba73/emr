import React from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import AppLayout from './AppLayout';
import { DESKTOP_WIDTH, mockViewportWidth, Providers } from './layoutTestUtils';

jest.mock('../../contexts/DataContext', () => ({
  __esModule: true,
  DataProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useData: () => ({
    currentUser: { id: 1, rol: 'LABORATORIO', first_name: 'T', last_name: 'E', username: 'te' },
    logout: jest.fn().mockResolvedValue(undefined),
  }),
}));

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

function renderAt(path: string) {
  return render(
    <Providers>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="laboratorio/ordenes" element={<div>Listado</div>} />
              <Route path="laboratorio/ordenes/:id" element={<div>Detalle</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </Providers>
  );
}

describe('AppLayout — contenedor de contenido y franja sticky LIMS', () => {
  beforeEach(() => mockViewportWidth(DESKTOP_WIDTH));

  it('en la ficha de orden LIMS usa overflow-x: clip (no crea contenedor de scroll que anule sticky)', () => {
    renderAt('/laboratorio/ordenes/7');
    expect(screen.getByText('Detalle')).toBeInTheDocument();
    expect(getComputedStyle(screen.getByTestId('app-content')).overflowX).toBe('clip');
  });

  it('en el resto de pantallas mantiene overflow-x: auto (sin recortes)', () => {
    renderAt('/laboratorio/ordenes');
    expect(screen.getByText('Listado')).toBeInTheDocument();
    expect(getComputedStyle(screen.getByTestId('app-content')).overflowX).toBe('auto');
  });
});
