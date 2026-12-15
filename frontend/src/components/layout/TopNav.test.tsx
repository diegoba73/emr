import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import Header from './Header';
import {
  DESKTOP_WIDTH,
  LocationProbe,
  MOBILE_WIDTH,
  Providers,
  ROLE_CASES,
  mockUser,
  mockViewportWidth,
} from './layoutTestUtils';
import type { User } from '../../types';

jest.mock('../../contexts/DataContext', () => ({
  useData: jest.fn(),
}));

const { useData } = jest.requireMock('../../contexts/DataContext');
const logout = jest.fn().mockResolvedValue(undefined);

function setUser(user: User) {
  useData.mockReturnValue({ currentUser: user, logout });
}

function renderHeader(path = '/dashboard') {
  return render(
    <Providers>
      <MemoryRouter initialEntries={[path]}>
        <Header title="Sección" />
        <Routes>
          <Route path="*" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>
    </Providers>
  );
}

function entryOf(el: Element): string {
  const path = el.getAttribute('data-demo-nav') || '';
  return `${path}|${(el.textContent || '').trim()}`;
}

function topNav() {
  return screen.getByRole('navigation', { name: 'Navegación principal' });
}

async function closeOpenMenu(menu: HTMLElement) {
  fireEvent.keyDown(menu, { key: 'Escape' });
  await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());
}

/** Recorre accesos directos y todos los desplegables; devuelve `ruta|etiqueta` visibles. */
async function collectDesktopEntries(): Promise<string[]> {
  const nav = topNav();
  const entries: string[] = [];
  const directLinks = within(nav).queryAllByRole('link');
  directLinks.forEach((a) => entries.push(entryOf(a)));
  const menuButtons = within(nav).queryAllByRole('button').filter((b) => b.getAttribute('aria-haspopup') === 'menu');
  for (const btn of menuButtons) {
    fireEvent.click(btn);
    const menu = await screen.findByRole('menu');
    const items = within(menu).getAllByRole('menuitem');
    expect(items.length).toBeGreaterThan(0); // nunca desplegables vacíos
    items.forEach((i) => entries.push(entryOf(i)));
    await closeOpenMenu(menu);
  }
  return entries;
}

describe('TopNav escritorio: mismas rutas visibles que el sidebar original, por rol', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockViewportWidth(DESKTOP_WIDTH);
  });

  it.each(ROLE_CASES.map((c) => [c.name, c] as const))('%s', async (_name, roleCase) => {
    setUser(roleCase.user);
    renderHeader();
    // Sin botón de menú móvil en escritorio.
    expect(screen.queryByRole('button', { name: 'abrir menú de navegación' })).not.toBeInTheDocument();
    const entries = await collectDesktopEntries();
    // Ninguna ruta duplicada, ninguna perdida, ninguna nueva.
    expect(new Set(entries).size).toBe(entries.length);
    expect([...entries].sort()).toEqual([...roleCase.expected].sort());
  });
});

describe('Menú móvil: mismas rutas y orden que el sidebar original, por rol', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockViewportWidth(MOBILE_WIDTH);
  });

  it.each(ROLE_CASES.map((c) => [c.name, c] as const))('%s', async (_name, roleCase) => {
    setUser(roleCase.user);
    renderHeader();
    expect(screen.queryByRole('navigation', { name: 'Navegación principal' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'abrir menú de navegación' }));
    const dialog = await screen.findByRole('dialog', { name: 'Menú de navegación' });
    const entries = Array.from(dialog.querySelectorAll('[data-demo-nav]')).map(entryOf);
    expect(entries).toEqual(roleCase.expected);
  });
});

describe('TopNav escritorio: agrupación', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockViewportWidth(DESKTOP_WIDTH);
  });

  it('admin: Inicio y Pacientes directos; Atención, Laboratorio, Catálogos y Administración desplegables', () => {
    setUser(mockUser({ rol: 'ADMIN' }));
    renderHeader();
    const nav = topNav();
    expect(within(nav).getByRole('link', { name: 'Inicio' })).toHaveAttribute('href', '/dashboard');
    expect(within(nav).getByRole('link', { name: 'Pacientes' })).toHaveAttribute('href', '/pacientes');
    ['Atención', 'Laboratorio', 'Catálogos', 'Administración'].forEach((label) => {
      expect(within(nav).getByRole('button', { name: label })).toHaveAttribute('aria-haspopup', 'menu');
    });
    const labels = Array.from(nav.querySelectorAll('a, button')).map((n) => n.textContent);
    expect(labels).toEqual(['Inicio', 'Pacientes', 'Atención', 'Laboratorio', 'Catálogos', 'Administración']);
  });

  it('Catálogos distingue LIMS y clínicos con encabezados', async () => {
    setUser(mockUser({ rol: 'ADMIN' }));
    renderHeader();
    fireEvent.click(within(topNav()).getByRole('button', { name: 'Catálogos' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('Catálogos LIMS')).toBeInTheDocument();
    expect(within(menu).getByText('Catálogos clínicos')).toBeInTheDocument();
    expect(within(menu).getByRole('menuitem', { name: 'Exámenes' })).toBeInTheDocument();
    expect(within(menu).getByRole('menuitem', { name: 'CIE-10' })).toBeInTheDocument();
  });

  it('Laboratorio incluye /solicitudes con su etiqueta real, LIMS, estadísticas y filtros', async () => {
    setUser(mockUser({ rol: 'ADMIN' }));
    renderHeader();
    fireEvent.click(within(topNav()).getByRole('button', { name: 'Laboratorio' }));
    const menu = await screen.findByRole('menu');
    const paths = within(menu).getAllByRole('menuitem').map((i) => i.getAttribute('data-demo-nav'));
    expect(paths[0]).toBe('/solicitudes');
    expect(within(menu).getAllByRole('menuitem')[0]).toHaveTextContent('Laboratorio');
    expect(paths).toEqual(
      expect.arrayContaining(['/laboratorio/ordenes', '/laboratorio/estadisticas', '/laboratorio/filtros-avanzados'])
    );
    expect(within(menu).getByText('Laboratorio (LIMS)')).toBeInTheDocument();
  });

  it('laboratorio: sin Administración ni Catálogos clínicos; Catálogos solo LIMS', async () => {
    setUser(mockUser({ rol: 'LABORATORIO', is_staff: true }));
    renderHeader();
    const nav = topNav();
    expect(within(nav).queryByRole('button', { name: 'Administración' })).not.toBeInTheDocument();
    fireEvent.click(within(nav).getByRole('button', { name: 'Catálogos' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('Catálogos LIMS')).toBeInTheDocument();
    expect(within(menu).queryByText('Catálogos clínicos')).not.toBeInTheDocument();
  });

  it('radiólogo: sin desplegables vacíos (no hay Laboratorio, Catálogos ni Administración)', () => {
    setUser(mockUser({ rol: 'RADIOLOGO' }));
    renderHeader();
    const nav = topNav();
    expect(within(nav).queryByRole('button', { name: 'Laboratorio' })).not.toBeInTheDocument();
    expect(within(nav).queryByRole('button', { name: 'Catálogos' })).not.toBeInTheDocument();
    expect(within(nav).queryByRole('button', { name: 'Administración' })).not.toBeInTheDocument();
    expect(within(nav).getByRole('button', { name: 'Atención' })).toBeInTheDocument();
  });

  it('paciente: conserva sus opciones de portal como accesos directos, sin desplegables', () => {
    setUser(mockUser({ rol: 'PACIENTE', paciente: { id: 1, dni: '12345678' } }));
    renderHeader('/portal/resultados');
    const nav = topNav();
    expect(within(nav).queryAllByRole('button')).toHaveLength(0);
    expect(within(nav).getAllByRole('link').map((a) => a.textContent)).toEqual([
      'Mi portal', 'Mis turnos', 'Mis resultados', 'Mis documentos', 'Mi historia',
    ]);
    expect(within(nav).getByRole('link', { name: 'Mis resultados' })).toHaveAttribute('aria-current', 'page');
    expect(within(nav).getByRole('link', { name: 'Mi portal' })).not.toHaveAttribute('aria-current');
  });
});

describe('TopNav escritorio: interacción y ruta activa', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockViewportWidth(DESKTOP_WIDTH);
    setUser(mockUser({ rol: 'ADMIN' }));
  });

  it('abre el desplegable, navega y lo cierra', async () => {
    renderHeader();
    const btn = within(topNav()).getByRole('button', { name: 'Laboratorio' });
    expect(btn).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(btn);
    const menu = await screen.findByRole('menu');
    expect(btn).toHaveAttribute('aria-expanded', 'true');
    expect(menu).toHaveAttribute('aria-labelledby', btn.id);
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Órdenes LIMS' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/laboratorio/ordenes');
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());
  });

  it('Escape cierra el desplegable y devuelve el foco al botón', async () => {
    renderHeader();
    const btn = within(topNav()).getByRole('button', { name: 'Atención' });
    btn.focus();
    fireEvent.click(btn);
    const menu = await screen.findByRole('menu');
    await closeOpenMenu(menu);
    expect(btn).toHaveFocus();
    expect(btn).toHaveAttribute('aria-expanded', 'false');
  });

  it('el acceso directo navega con enlace real', () => {
    renderHeader('/dashboard');
    fireEvent.click(within(topNav()).getByRole('link', { name: 'Pacientes' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/pacientes');
  });

  it.each([
    ['/laboratorio/ordenes/55', 'Laboratorio', '/laboratorio/ordenes'],
    ['/laboratorio/microbiologia/estudios/9', 'Laboratorio', '/laboratorio/microbiologia/estudios'],
    ['/laboratorio/microbiologia/catalogos', 'Catálogos', '/laboratorio/microbiologia/catalogos'],
    ['/pacientes/fusionar', 'Atención', '/pacientes/fusionar'],
    ['/estudios-complementarios/12', 'Atención', '/estudios-complementarios'],
    ['/recepcion/config', 'Atención', '/recepcion/config'],
    ['/solicitudes/40', 'Laboratorio', '/solicitudes'],
    ['/auditoria', 'Administración', '/auditoria'],
  ])('ruta %s activa el grupo %s y el ítem %s', async (path, group, itemPath) => {
    renderHeader(path);
    const nav = topNav();
    const btn = within(nav).getByRole('button', { name: group });
    expect(btn).toHaveAttribute('data-active', 'true');
    // Solo un grupo activo a la vez.
    expect(nav.querySelectorAll('[data-active="true"], [aria-current="page"]')).toHaveLength(1);
    fireEvent.click(btn);
    const menu = await screen.findByRole('menu');
    const current = within(menu)
      .getAllByRole('menuitem')
      .filter((i) => i.getAttribute('aria-current') === 'page');
    expect(current.map((i) => i.getAttribute('data-demo-nav'))).toEqual([itemPath]);
  });

  it('detalle de paciente (/paciente/:id) resalta Pacientes', () => {
    renderHeader('/paciente/12');
    expect(within(topNav()).getByRole('link', { name: 'Pacientes' })).toHaveAttribute('aria-current', 'page');
  });

  it('Administración avanzada abre el sitio de administración en otra pestaña sin navegar', async () => {
    const open = jest.spyOn(window, 'open').mockImplementation(() => null);
    renderHeader('/dashboard');
    fireEvent.click(within(topNav()).getByRole('button', { name: 'Administración' }));
    const menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Administración avanzada' }));
    expect(open).toHaveBeenCalledWith(expect.stringContaining('/api/administracion/'), '_blank', 'noopener,noreferrer');
    expect(screen.getByTestId('location')).toHaveTextContent('/dashboard');
    open.mockRestore();
  });
});

describe('Menú de usuario y tema', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
    mockViewportWidth(DESKTOP_WIDTH);
    setUser(mockUser({ rol: 'MEDICO', first_name: 'Ana', last_name: 'Ruiz' }));
  });

  it('muestra nombre, navega a Perfil', async () => {
    renderHeader();
    fireEvent.click(screen.getByRole('button', { name: 'menú de usuario' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('Ana Ruiz')).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Perfil' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/perfil');
  });

  it('Cerrar sesión llama a logout y vuelve al login', async () => {
    renderHeader();
    fireEvent.click(screen.getByRole('button', { name: 'menú de usuario' }));
    const menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Cerrar sesión' }));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/login'));
    expect(logout).toHaveBeenCalledTimes(1);
  });

  it('conmuta el tema claro/oscuro', () => {
    renderHeader();
    fireEvent.click(screen.getByRole('button', { name: 'Activar modo oscuro' }));
    expect(document.documentElement.getAttribute('data-color-scheme')).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: 'Activar modo claro' }));
    expect(document.documentElement.getAttribute('data-color-scheme')).toBe('light');
  });

  it('muestra los logos institucionales en escritorio amplio', () => {
    mockViewportWidth(1600);
    renderHeader();
    expect(screen.getByText('Ana Ruiz')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Instituto de Cardiología Pueblo de Luis' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'CEHTA Cardiovascular' })).toBeInTheDocument();
  });
});

describe('Barra horizontal desde 1024px', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
  });

  it('a 1024px el admin ve las 6 secciones en la barra, con tema y usuario', () => {
    mockViewportWidth(1024);
    setUser(mockUser({ rol: 'ADMIN', first_name: 'Ana', last_name: 'Ruiz' }));
    renderHeader();
    expect(screen.queryByRole('button', { name: 'abrir menú de navegación' })).not.toBeInTheDocument();
    const nav = topNav();
    expect(nav).toHaveAttribute('data-demo', 'topnav');
    const labels = Array.from(nav.querySelectorAll('a, button')).map((n) => n.textContent);
    expect(labels).toEqual(['Inicio', 'Pacientes', 'Atención', 'Laboratorio', 'Catálogos', 'Administración']);
    expect(screen.getByRole('button', { name: 'Activar modo oscuro' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'menú de usuario' })).toBeInTheDocument();
  });

  it('a 1023px vuelve al menú desplegable desde arriba', () => {
    mockViewportWidth(1023);
    setUser(mockUser({ rol: 'ADMIN' }));
    renderHeader();
    expect(screen.queryByRole('navigation', { name: 'Navegación principal' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'abrir menú de navegación' })).toBeInTheDocument();
  });

  it('sin espacio para logos en la barra, se muestran en el menú de usuario', async () => {
    mockViewportWidth(1024);
    setUser(mockUser({ rol: 'MEDICO', first_name: 'Ana', last_name: 'Ruiz' }));
    renderHeader();
    expect(screen.queryByRole('img', { name: 'CEHTA Cardiovascular' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'menú de usuario' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('Ana Ruiz')).toBeInTheDocument();
    expect(screen.getByTestId('user-menu-logos')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Instituto de Cardiología Pueblo de Luis' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'CEHTA Cardiovascular' })).toBeInTheDocument();
  });

  it('en escritorio amplio los logos no se duplican en el menú de usuario', async () => {
    mockViewportWidth(1600);
    setUser(mockUser({ rol: 'MEDICO', first_name: 'Ana', last_name: 'Ruiz' }));
    renderHeader();
    fireEvent.click(screen.getByRole('button', { name: 'menú de usuario' }));
    await screen.findByRole('menu');
    expect(screen.queryByTestId('user-menu-logos')).not.toBeInTheDocument();
  });
});

describe('Menú móvil: apertura, cierre y navegación', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockViewportWidth(MOBILE_WIDTH);
    setUser(mockUser({ rol: 'ADMIN' }));
  });

  async function openMobile() {
    const trigger = screen.getByRole('button', { name: 'abrir menú de navegación' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    trigger.focus();
    fireEvent.click(trigger);
    const dialog = await screen.findByRole('dialog', { name: 'Menú de navegación' });
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    return { trigger, dialog };
  }

  it('se cierra al navegar y marca la ruta destino', async () => {
    renderHeader('/dashboard');
    const { dialog } = await openMobile();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Guardia' }));
    expect(screen.getByTestId('location')).toHaveTextContent('/guardia');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('se cierra con Escape y devuelve el foco al botón', async () => {
    renderHeader();
    const { trigger, dialog } = await openMobile();
    fireEvent.keyDown(dialog, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(trigger).toHaveFocus();
  });

  it('se cierra con el botón cerrar', async () => {
    renderHeader();
    const { dialog } = await openMobile();
    fireEvent.click(within(dialog).getByRole('button', { name: 'cerrar menú de navegación' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('se cierra con clic fuera (fondo)', async () => {
    renderHeader();
    await openMobile();
    const backdrop = document.querySelector('.MuiBackdrop-root');
    expect(backdrop).not.toBeNull();
    fireEvent.click(backdrop as Element);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('resalta la ruta activa incluyendo detalle', async () => {
    renderHeader('/laboratorio/ordenes/77');
    const { dialog } = await openMobile();
    const current = Array.from(dialog.querySelectorAll('[aria-current="page"]'));
    expect(current.map((n) => n.getAttribute('data-demo-nav'))).toEqual(['/laboratorio/ordenes']);
  });

  it('la cabecera interna es sticky, no se encoge y conserva el cierre', async () => {
    renderHeader();
    const { dialog } = await openMobile();
    const header = within(dialog).getByTestId('mobile-nav-header');
    const style = window.getComputedStyle(header);
    expect(style.position).toBe('sticky');
    expect(style.flexShrink).toBe('0');
    expect(style.minHeight).toBe('60px');
    expect(within(header).getByRole('button', { name: 'cerrar menú de navegación' })).toBeInTheDocument();
    // Muchas entradas: el resto del contenido tampoco se comprime.
    expect(dialog.querySelectorAll('[data-demo-nav]').length).toBeGreaterThan(20);
    expect(dialog.querySelector('[data-demo="sidebar"]')).not.toBeNull();
  });

  it('las entradas dejan margen de scroll bajo la cabecera para el foco por teclado', async () => {
    renderHeader();
    const { dialog } = await openMobile();
    const entry = within(dialog).getByRole('button', { name: 'Guardia' });
    expect(window.getComputedStyle(entry).scrollMarginTop).toBe('72px');
    entry.focus();
    expect(entry).toHaveFocus();
  });

  it('muestra el título de sección y el menú de usuario', () => {
    renderHeader();
    expect(screen.getByText('Sección')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'menú de usuario' })).toBeInTheDocument();
  });
});
