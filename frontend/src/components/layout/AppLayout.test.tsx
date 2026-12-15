import React, { useMemo } from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import AppLayout from './AppLayout';
import { ThemeModeProvider, useThemeMode } from '../../contexts/ThemeModeContext';
import { buildAppTheme } from '../../theme/buildAppTheme';
import { DESKTOP_WIDTH, MOBILE_WIDTH, mockViewportWidth } from './layoutTestUtils';

jest.mock('../../contexts/DataContext', () => ({
  __esModule: true,
  DataProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useData: () => ({
    currentUser: { rol: 'MEDICO', first_name: 'T', last_name: 'E', username: 'te' },
    logout: jest.fn().mockResolvedValue(undefined),
  }),
}));

const TestTheme: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { mode } = useThemeMode();
  const theme = useMemo(() => buildAppTheme(mode), [mode]);
  return <ThemeProvider theme={theme}>{children}</ThemeProvider>;
};

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

const Placeholder: React.FC = () => <div>Contenido de prueba</div>;

function renderLayout(path = '/dashboard') {
  return render(
    <ThemeModeProvider>
      <QueryClientProvider client={queryClient}>
        <TestTheme>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route element={<AppLayout />}>
                <Route path="dashboard" element={<Placeholder />} />
                <Route path="paciente/:id" element={<Placeholder />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </TestTheme>
      </QueryClientProvider>
    </ThemeModeProvider>
  );
}

describe('AppLayout', () => {
  beforeEach(() => mockViewportWidth(DESKTOP_WIDTH));

  it('renderiza el área principal con Outlet', () => {
    renderLayout();
    expect(screen.getByText('Contenido de prueba')).toBeInTheDocument();
    const copyrightLink = screen.getByRole('link', { name: 'PlanDigital' });
    expect(copyrightLink).toHaveAttribute('href', 'https://plandigital.com.ar');
  });

  it('usa barra superior sticky a todo el ancho, sin drawer lateral permanente', () => {
    const { container } = renderLayout();
    const bar = screen.getByTestId('app-topbar');
    expect(bar).toHaveClass('MuiAppBar-positionSticky');
    expect(bar).not.toHaveClass('MuiAppBar-positionFixed');
    expect(getComputedStyle(bar).marginLeft).not.toBe('260px');
    expect(container.querySelector('.MuiDrawer-docked')).toBeNull();
    expect(document.querySelector('.MuiDrawer-root')).toBeNull();
    expect(screen.getByRole('navigation', { name: 'Navegación principal' })).toBeInTheDocument();
    expect(screen.getByText('SYNESIS EMR/LIMS')).toBeInTheDocument();
  });

  it('el contenido principal no reserva margen ni ancho del sidebar', () => {
    renderLayout();
    const main = screen.getByRole('main');
    const style = getComputedStyle(main);
    expect(style.marginLeft).not.toBe('260px');
    expect(style.width).not.toContain('260px');
    // El header sticky precede al contenido en el flujo (no lo tapa).
    const bar = screen.getByTestId('app-topbar');
    expect(bar.compareDocumentPosition(main) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('en pantallas angostas ofrece el botón de menú y no la navegación horizontal', () => {
    mockViewportWidth(MOBILE_WIDTH);
    renderLayout('/paciente/3');
    expect(screen.getByRole('button', { name: 'abrir menú de navegación' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Navegación principal' })).not.toBeInTheDocument();
    expect(screen.getByText('Paciente 360')).toBeInTheDocument();
  });
});
