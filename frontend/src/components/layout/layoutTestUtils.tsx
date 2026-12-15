/**
 * Utilidades de prueba del layout (solo usadas por tests de `components/layout`).
 */
import React, { useMemo } from 'react';
import { ThemeProvider } from '@mui/material/styles';
import { useLocation } from 'react-router-dom';
import { ThemeModeProvider, useThemeMode } from '../../contexts/ThemeModeContext';
import { buildAppTheme } from '../../theme/buildAppTheme';
import type { User } from '../../types';

/** Simula el ancho de ventana para `useMediaQuery` (min-width / max-width en px). */
export function mockViewportWidth(width: number): void {
  const evaluate = (query: string): boolean => {
    const min = /min-width:\s*([\d.]+)px/.exec(query);
    const max = /max-width:\s*([\d.]+)px/.exec(query);
    if (min && width < Number(min[1])) return false;
    if (max && width > Number(max[1])) return false;
    return Boolean(min || max);
  };
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (query: string) => ({
      matches: evaluate(query),
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}

export const DESKTOP_WIDTH = 1400;
export const MOBILE_WIDTH = 390;

export const TestTheme: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { mode } = useThemeMode();
  const theme = useMemo(() => buildAppTheme(mode), [mode]);
  return <ThemeProvider theme={theme}>{children}</ThemeProvider>;
};

export const Providers: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <ThemeModeProvider>
    <TestTheme>{children}</TestTheme>
  </ThemeModeProvider>
);

export const LocationProbe: React.FC = () => {
  const location = useLocation();
  return <div data-testid="location">{location.pathname}</div>;
};

export function mockUser(overrides: Partial<User> & Pick<User, 'rol'>): User {
  return {
    id: 1,
    username: 'u',
    email: 'u@test.com',
    first_name: 'U',
    last_name: 'T',
    is_active: true,
    is_superuser: false,
    is_staff: false,
    ...overrides,
  };
}

/**
 * Rutas visibles por rol tomadas del sidebar lateral ANTERIOR al rediseño (HEAD b7ac75f),
 * en su orden original: oráculo independiente para verificar que no se pierde ni agrega
 * ningún acceso. Formato `ruta|etiqueta`.
 */
const ADMIN_FULL = [
  '/dashboard|Inicio', '/pacientes|Pacientes', '/pacientes/fusionar|Fusionar pacientes', '/medicos|Médicos',
  '/profesionales|Profesionales', '/horarios-medicos|Horarios de atención', '/turnos|Calendario', '/recepcion|Recepción',
  '/recepcion/config|Recepción (config)', '/guardia|Guardia', '/internacion|Internación', '/solicitudes|Laboratorio',
  '/atenciones|Atenciones Clínicas', '/estudios-complementarios|Agenda clínica',
  '/estudios-complementarios/pedidos|Pedidos de estudio',
  '/estudios-complementarios/catalogo-agenda|Catálogo agenda estudios', '/archivos|Archivos',
  '/laboratorio/estadisticas|Estadísticas', '/laboratorio/filtros-avanzados|Filtros avanzados',
  '/laboratorio/muestras/consulta|Consulta muestra', '/laboratorio/pendientes|Pendientes',
  '/laboratorio/muestras/recepcion|Recepción muestras', '/laboratorio/ordenes|Órdenes LIMS',
  '/laboratorio/microbiologia/estudios|Microbiología', '/laboratorio/inventario|Inventario', '/laboratorio/qc|Control calidad',
  '/laboratorio/analytics|Analítica resultados', '/laboratorio/instrumentos|Analizadores',
  '/laboratorio/catalogos/examenes|Exámenes', '/laboratorio/catalogos/tipos-muestra|Tipos de muestra',
  '/laboratorio/catalogos/paneles|Paneles', '/laboratorio/catalogos/paquetes-movil|Paquetes app móvil',
  '/laboratorio/microbiologia/catalogos|Catálogos micro', '/api/administracion/|Administración avanzada',
  '/usuarios|Usuarios', '/recursos|Recursos', '/novedades|Novedades', '/auditoria|Auditoría', '/catalogos/diagnosticos|CIE-10',
  '/catalogos/estudios|Estudios / prácticas', '/catalogos/procedimientos|Procedimientos', '/catalogos/cirugias|Cirugías',
  '/catalogos/medicamentos|Medicamentos', '/catalogos/especialidades|Especialidades', '/catalogos/tipos-dieta|Tipos de dieta',
];

const CLINICAL_CATALOGS = [
  '/catalogos/diagnosticos|CIE-10', '/catalogos/estudios|Estudios / prácticas', '/catalogos/procedimientos|Procedimientos',
  '/catalogos/cirugias|Cirugías', '/catalogos/medicamentos|Medicamentos', '/catalogos/especialidades|Especialidades',
  '/catalogos/tipos-dieta|Tipos de dieta',
];

const LIMS_ALL = [
  '/laboratorio/muestras/consulta|Consulta muestra', '/laboratorio/pendientes|Pendientes',
  '/laboratorio/muestras/recepcion|Recepción muestras', '/laboratorio/ordenes|Órdenes LIMS',
  '/laboratorio/microbiologia/estudios|Microbiología', '/laboratorio/inventario|Inventario', '/laboratorio/qc|Control calidad',
  '/laboratorio/analytics|Analítica resultados', '/laboratorio/instrumentos|Analizadores',
  '/laboratorio/catalogos/examenes|Exámenes', '/laboratorio/catalogos/tipos-muestra|Tipos de muestra',
  '/laboratorio/catalogos/paneles|Paneles', '/laboratorio/catalogos/paquetes-movil|Paquetes app móvil',
  '/laboratorio/microbiologia/catalogos|Catálogos micro',
];

const MEDICO_BASE = [
  '/dashboard|Inicio', '/pacientes|Pacientes', '/turnos|Calendario', '/recepcion|Recepción', '/guardia|Guardia',
  '/internacion|Internación', '/solicitudes|Laboratorio', '/atenciones|Atenciones Clínicas',
  '/estudios-complementarios|Agenda clínica', '/estudios-complementarios/pedidos|Pedidos de estudio',
  '/estudios-complementarios/catalogo-agenda|Catálogo agenda estudios', '/archivos|Archivos',
  '/laboratorio/filtros-avanzados|Filtros avanzados',
];

const AGENDA_ONLY = ['/dashboard|Inicio', '/pacientes|Pacientes', '/turnos|Calendario', '/estudios-complementarios|Agenda clínica'];

export interface RoleCase {
  name: string;
  user: User;
  expected: string[];
}

export const ROLE_CASES: RoleCase[] = [
  { name: 'admin', user: mockUser({ rol: 'ADMIN' }), expected: ADMIN_FULL },
  { name: 'admin superuser', user: mockUser({ rol: 'ADMIN', is_superuser: true, is_staff: true }), expected: ADMIN_FULL },
  { name: 'médico', user: mockUser({ rol: 'MEDICO' }), expected: [...MEDICO_BASE, ...CLINICAL_CATALOGS] },
  {
    name: 'médico staff',
    user: mockUser({ rol: 'MEDICO', is_staff: true }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/medicos|Médicos', '/profesionales|Profesionales',
      ...MEDICO_BASE.slice(2), '/auditoria|Auditoría', ...CLINICAL_CATALOGS,
    ],
  },
  {
    name: 'médico con sede',
    user: mockUser({ rol: 'MEDICO', sedes: ['CEHTA'] }),
    expected: [...MEDICO_BASE.filter((e) => e !== '/guardia|Guardia'), ...CLINICAL_CATALOGS],
  },
  {
    name: 'secretaría',
    user: mockUser({ rol: 'SECRETARIA' }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/medicos|Médicos', '/profesionales|Profesionales',
      '/horarios-medicos|Horarios de atención', '/turnos|Calendario', '/recepcion|Recepción', '/guardia|Guardia',
      '/internacion|Internación', '/solicitudes|Laboratorio', '/estudios-complementarios|Agenda clínica',
      '/estudios-complementarios/pedidos|Pedidos de estudio',
      '/estudios-complementarios/catalogo-agenda|Catálogo agenda estudios', '/archivos|Archivos',
      '/catalogos/tipos-dieta|Tipos de dieta',
    ],
  },
  {
    name: 'secretaría laboratorio',
    user: mockUser({ rol: 'SECRETARIA_LAB' }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/pacientes/fusionar|Fusionar pacientes', '/medicos|Médicos',
      '/profesionales|Profesionales', '/recepcion|Cola extracciones', '/guardia|Guardia', '/internacion|Internación',
      '/laboratorio/estadisticas|Estadísticas', '/laboratorio/filtros-avanzados|Filtros avanzados', ...LIMS_ALL,
    ],
  },
  {
    name: 'enfermería',
    user: mockUser({ rol: 'ENFERMERIA' }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/turnos|Calendario', '/recepcion|Recepción', '/guardia|Guardia',
      '/internacion|Internación', '/solicitudes|Laboratorio', '/atenciones|Atenciones Clínicas',
      '/estudios-complementarios|Agenda clínica', '/archivos|Archivos', '/catalogos/tipos-dieta|Tipos de dieta',
    ],
  },
  ...[
    { name: 'laboratorio', user: mockUser({ rol: 'LABORATORIO' }) },
    { name: 'laboratorio staff', user: mockUser({ rol: 'LABORATORIO', is_staff: true }) },
  ].map((c) => ({
    ...c,
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/medicos|Médicos', '/profesionales|Profesionales',
      '/recepcion|Cola extracciones', '/internacion|Internación', ...LIMS_ALL,
    ],
  })),
  {
    name: 'bioquímico',
    user: mockUser({ rol: 'BIOQUIMICO', is_staff: true }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/medicos|Médicos', '/profesionales|Profesionales',
      '/internacion|Internación', '/laboratorio/estadisticas|Estadísticas', '/bi|Indicadores',
      '/laboratorio/filtros-avanzados|Filtros avanzados', ...LIMS_ALL,
    ],
  },
  {
    name: 'kinesiólogo',
    user: mockUser({ rol: 'KINESIOLOGO' }),
    expected: [
      '/dashboard|Inicio', '/pacientes|Pacientes', '/turnos|Calendario', '/internacion|Internación',
      '/estudios-complementarios|Agenda clínica', '/catalogos/tipos-dieta|Tipos de dieta',
    ],
  },
  { name: 'radiólogo', user: mockUser({ rol: 'RADIOLOGO' }), expected: AGENDA_ONLY },
  { name: 'ecografista', user: mockUser({ rol: 'ECOGRAFISTA' }), expected: AGENDA_ONLY },
  { name: 'fonoaudiólogo', user: mockUser({ rol: 'FONOAUDIOLOGO' }), expected: AGENDA_ONLY },
  {
    name: 'paciente (portal)',
    user: mockUser({ rol: 'PACIENTE', paciente: { id: 1, dni: '12345678' } }),
    expected: [
      '/portal|Mi portal', '/portal/turnos|Mis turnos', '/portal/resultados|Mis resultados',
      '/portal/documentos|Mis documentos', '/portal/historia|Mi historia',
    ],
  },
];
