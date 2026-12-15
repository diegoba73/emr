/**
 * Fuente única de datos de navegación (barra superior, menú móvil y SidebarContent).
 *
 * Los ítems, rutas, iconos y funciones `canAccess` son los mismos que usaba el sidebar
 * lateral: este módulo solo los agrupa para la presentación. La autorización real vive en
 * el backend y en los guards de `App.tsx`; acá no se redefine ningún permiso.
 */
import React from 'react';
import {
  Home as HomeIcon,
  People as PeopleIcon,
  CalendarToday as CalendarIcon,
  LocalHospital,
  Emergency as EmergencyIcon,
  Folder as FolderIcon,
  AssignmentTurnedIn as SolicitudIcon,
  MenuBook as CatalogIcon,
  FactCheck as AuditIcon,
  Science as ScienceIcon,
  Biotech as BiotechIcon,
  HourglassEmpty as PendientesIcon,
  Description,
  QrCodeScanner as BarcodeIcon,
  Inventory as RecepcionIcon,
  Inventory2 as InventarioIcon,
  Analytics as QcIcon,
  DeviceHub as InstrumentosIcon,
  Insights as BiIcon,
  Assessment as EstadisticasIcon,
  BarChart as AnalyticsIcon,
  FilterAlt as FilterAltIcon,
  Timeline as PortalTimelineIcon,
  MeetingRoom as MeetingRoomIcon,
  MergeType as MergeIcon,
  Campaign as CampaignIcon,
  HomeOutlined,
  PeopleOutline,
  MedicalServicesOutlined,
  ScienceOutlined,
  MenuBookOutlined,
  AdminPanelSettingsOutlined,
} from '@mui/icons-material';
import type { NavigateFunction } from 'react-router-dom';
import { User } from '../../types';
import { administracionUrl } from '../../utils/administracionUrl';
import {
  canAccessArchivosMedicos,
  canAccessAtenciones,
  canAccessAuditoria,
  canAccessBiDashboard,
  canAccessEstadisticasLims,
  canAccessCatalogosClinicos,
  canAccessGuardia,
  canAccessMedicos,
  canAccessPacientes,
  canFusionarPacientes,
  canAccessPortal,
  canAccessPortalDocumentos,
  canAccessPortalHistoria,
  canAccessPortalResultados,
  canAccessPortalTurnos,
  canAccessSolicitudes,
  canAccessInternacion,
  canAccessRecepcion,
  canConfigRecepcion,
  canManageHorarios,
  canManageNovedades,
  isLaboratorioRole,
  isPacienteRole,
  isSecretariaLabRole,
  normalizeRol,
} from '../../utils/permissions';
import { canAccessEstudiosModule, canAsignarTurnoEstudio } from '../../modules/estudios/permissions';
import {
  canAccessLimsCatalogos,
  canAccessLimsPendientes,
  canAccessLimsOrdenes,
  canAccessLimsModule,
  canAccessMicrobiologia,
  canAccessMicrobiologiaListado,
  canAccessFiltrosAvanzados,
  canOperateLims,
} from '../../utils/limsAccess';
import { canAccessTurnosAgenda } from '../../utils/turnoPermissions';
import { getHomeNavLabel, getSolicitudesModuleLabel } from '../../utils/navLabels';

/** Destino especial: sitio de administración Django, se abre en pestaña nueva. */
export const ADMINISTRACION_AVANZADA_PATH = '/api/administracion/';

/** Grupo de la barra superior donde se presenta un ítem del menú principal. */
export type PrimaryNavPlacement = 'inicio' | 'pacientes' | 'atencion' | 'laboratorio';

export interface NavItem {
  text: string;
  path: string;
  icon: React.ReactElement;
  /** @deprecated usar canAccessNavItem */
  roles?: string[];
  canAccess?: (user: User | null) => boolean;
  /** Resuelve etiqueta según rol (p. ej. Laboratorio / Análisis Clínico). */
  resolveLabel?: (user: User | null) => string;
  /** Solo presentación: grupo de la barra superior (por defecto «Atención»). */
  placement?: PrimaryNavPlacement;
  /** Solo resaltado: rutas de detalle que también marcan este ítem como activo. */
  matchPaths?: string[];
}

const navItems: NavItem[] = [
  { text: 'Inicio', icon: <HomeIcon />, path: '/dashboard', canAccess: (u) => !isPacienteRole(u), resolveLabel: () => getHomeNavLabel(), placement: 'inicio' },
  { text: 'Pacientes', icon: <PeopleIcon />, path: '/pacientes', canAccess: canAccessPacientes, placement: 'pacientes', matchPaths: ['/paciente'] },
  { text: 'Fusionar pacientes', icon: <MergeIcon />, path: '/pacientes/fusionar', canAccess: canFusionarPacientes },
  { text: 'Médicos', icon: <PeopleIcon />, path: '/medicos', canAccess: canAccessMedicos },
  { text: 'Profesionales', icon: <PeopleIcon />, path: '/profesionales', canAccess: canAccessMedicos },
  { text: 'Horarios de atención', icon: <CalendarIcon />, path: '/horarios-medicos', canAccess: canManageHorarios },
  { text: 'Calendario', icon: <CalendarIcon />, path: '/turnos', canAccess: canAccessTurnosAgenda },
  {
    text: 'Recepción',
    icon: <CalendarIcon />,
    path: '/recepcion',
    canAccess: canAccessRecepcion,
    resolveLabel: (u) =>
      normalizeRol(u) === 'laboratorio' || isSecretariaLabRole(normalizeRol(u))
        ? 'Cola extracciones'
        : 'Recepción',
  },
  {
    text: 'Recepción (config)',
    icon: <CalendarIcon />,
    path: '/recepcion/config',
    canAccess: canConfigRecepcion,
  },
  { text: 'Guardia', icon: <EmergencyIcon />, path: '/guardia', canAccess: canAccessGuardia },
  { text: 'Internación', icon: <LocalHospital />, path: '/internacion', canAccess: canAccessInternacion },
  {
    text: 'Laboratorio',
    icon: <SolicitudIcon />,
    path: '/solicitudes',
    canAccess: (u) => canAccessSolicitudes(u) && !isLaboratorioRole(u),
    resolveLabel: getSolicitudesModuleLabel,
    placement: 'laboratorio',
  },
  { text: 'Atenciones Clínicas', icon: <LocalHospital />, path: '/atenciones', canAccess: canAccessAtenciones },
  {
    text: 'Agenda clínica',
    icon: <Description />,
    path: '/estudios-complementarios',
    canAccess: (u) => canAccessEstudiosModule(u) && !isLaboratorioRole(u),
  },
  {
    text: 'Pedidos de estudio',
    icon: <Description />,
    path: '/estudios-complementarios/pedidos',
    canAccess: (u) => canAsignarTurnoEstudio(u) && !isLaboratorioRole(u),
  },
  {
    text: 'Catálogo agenda estudios',
    icon: <CatalogIcon />,
    path: '/estudios-complementarios/catalogo-agenda',
    canAccess: (u) => canAsignarTurnoEstudio(u) && !isLaboratorioRole(u),
  },
  { text: 'Archivos', icon: <FolderIcon />, path: '/archivos', canAccess: canAccessArchivosMedicos },
  { text: 'Estadísticas', icon: <EstadisticasIcon />, path: '/laboratorio/estadisticas', canAccess: canAccessEstadisticasLims, placement: 'laboratorio' },
  { text: 'Indicadores', icon: <BiIcon />, path: '/bi', canAccess: canAccessBiDashboard, matchPaths: ['/indicadores'] },
  {
    text: 'Filtros avanzados',
    icon: <FilterAltIcon />,
    path: '/laboratorio/filtros-avanzados',
    canAccess: canAccessFiltrosAvanzados,
    placement: 'laboratorio',
  },
];

const portalItems: NavItem[] = [
  { text: 'Mi portal', icon: <HomeIcon />, path: '/portal', canAccess: canAccessPortal },
  { text: 'Mis turnos', icon: <CalendarIcon />, path: '/portal/turnos', canAccess: canAccessPortalTurnos },
  { text: 'Mis resultados', icon: <ScienceIcon />, path: '/portal/resultados', canAccess: canAccessPortalResultados },
  { text: 'Mis documentos', icon: <FolderIcon />, path: '/portal/documentos', canAccess: canAccessPortalDocumentos },
  { text: 'Mi historia', icon: <PortalTimelineIcon />, path: '/portal/historia', canAccess: canAccessPortalHistoria },
];

const adminOnly: NavItem[] = [
  { text: 'Administración avanzada', icon: <CatalogIcon />, path: ADMINISTRACION_AVANZADA_PATH, roles: ['admin'] },
  { text: 'Usuarios', icon: <PeopleIcon />, path: '/usuarios', roles: ['admin'] },
  { text: 'Recursos', icon: <MeetingRoomIcon />, path: '/recursos', roles: ['admin'] },
  { text: 'Novedades', icon: <CampaignIcon />, path: '/novedades', canAccess: canManageNovedades },
  { text: 'Auditoría', icon: <AuditIcon />, path: '/auditoria', canAccess: canAccessAuditoria },
];

const labItems: NavItem[] = [
  { text: 'Consulta muestra', icon: <BarcodeIcon />, path: '/laboratorio/muestras/consulta', canAccess: canAccessLimsModule },
  { text: 'Pendientes', icon: <PendientesIcon />, path: '/laboratorio/pendientes', canAccess: canAccessLimsPendientes },
  { text: 'Recepción muestras', icon: <RecepcionIcon />, path: '/laboratorio/muestras/recepcion', canAccess: canOperateLims },
  { text: 'Órdenes LIMS', icon: <ScienceIcon />, path: '/laboratorio/ordenes', canAccess: canAccessLimsOrdenes },
  {
    text: 'Microbiología',
    icon: <BiotechIcon />,
    path: '/laboratorio/microbiologia/estudios',
    canAccess: canAccessMicrobiologiaListado,
    // Estudios y detalle; «Catálogos micro» gana por ser una ruta más específica.
    matchPaths: ['/laboratorio/microbiologia'],
  },
  { text: 'Inventario', icon: <InventarioIcon />, path: '/laboratorio/inventario', canAccess: canAccessLimsModule },
  { text: 'Control calidad', icon: <QcIcon />, path: '/laboratorio/qc', canAccess: canAccessLimsModule },
  { text: 'Analítica resultados', icon: <AnalyticsIcon />, path: '/laboratorio/analytics', canAccess: canAccessLimsModule },
  { text: 'Analizadores', icon: <InstrumentosIcon />, path: '/laboratorio/instrumentos', canAccess: canAccessLimsModule },
];

const labCatalogItems: NavItem[] = [
  { text: 'Exámenes', icon: <CatalogIcon />, path: '/laboratorio/catalogos/examenes', canAccess: canAccessLimsCatalogos },
  { text: 'Tipos de muestra', icon: <CatalogIcon />, path: '/laboratorio/catalogos/tipos-muestra', canAccess: canAccessLimsCatalogos },
  { text: 'Paneles', icon: <CatalogIcon />, path: '/laboratorio/catalogos/paneles', canAccess: canAccessLimsCatalogos },
  { text: 'Paquetes app móvil', icon: <CatalogIcon />, path: '/laboratorio/catalogos/paquetes-movil', canAccess: canAccessLimsCatalogos },
  { text: 'Catálogos micro', icon: <CatalogIcon />, path: '/laboratorio/microbiologia/catalogos', canAccess: canAccessMicrobiologia },
];

const catalogItems: NavItem[] = [
  { text: 'CIE-10', icon: <CatalogIcon />, path: '/catalogos/diagnosticos', canAccess: canAccessCatalogosClinicos },
  { text: 'Estudios / prácticas', icon: <CatalogIcon />, path: '/catalogos/estudios', canAccess: canAccessCatalogosClinicos },
  { text: 'Procedimientos', icon: <CatalogIcon />, path: '/catalogos/procedimientos', canAccess: canAccessCatalogosClinicos },
  { text: 'Cirugías', icon: <CatalogIcon />, path: '/catalogos/cirugias', canAccess: canAccessCatalogosClinicos },
  { text: 'Medicamentos', icon: <CatalogIcon />, path: '/catalogos/medicamentos', canAccess: canAccessCatalogosClinicos },
  { text: 'Especialidades', icon: <CatalogIcon />, path: '/catalogos/especialidades', canAccess: canAccessCatalogosClinicos },
  { text: 'Tipos de dieta', icon: <CatalogIcon />, path: '/catalogos/tipos-dieta', canAccess: canAccessInternacion },
];

export const filterByRole = (items: NavItem[], currentUser: User | null): NavItem[] => {
  if (!currentUser) return [];
  const userRole = (currentUser.rol || '').toLowerCase();
  const isAdmin = userRole === 'admin' || currentUser.is_superuser;
  return items.filter((item) => {
    if (item.canAccess) {
      return item.canAccess(currentUser);
    }
    if (!item.roles) return false;
    if (item.roles.includes('all')) return true;
    if (isAdmin) return true;
    return item.roles.includes(userRole);
  });
};

/** Secciones visibles para el usuario (misma lógica que el sidebar lateral original). */
export interface NavSections {
  isPortal: boolean;
  primary: NavItem[];
  labNav: NavItem[];
  labCatalogNav: NavItem[];
  adminItems: NavItem[];
  catalogNav: NavItem[];
}

export function getNavSections(currentUser: User | null): NavSections {
  const isPortal = isPacienteRole(currentUser);
  const primary = filterByRole(isPortal ? portalItems : navItems, currentUser);
  // Operadores LIMS / secretaría lab: sin Administración ni catálogos clínicos EMR (sí Catálogos LIMS).
  const limsFocusedNav =
    isLaboratorioRole(currentUser) || isSecretariaLabRole(normalizeRol(currentUser));
  const adminItems = limsFocusedNav ? [] : filterByRole(adminOnly, currentUser);
  const catalogNav = limsFocusedNav ? [] : filterByRole(catalogItems, currentUser);
  const labNav = isPortal ? [] : filterByRole(labItems, currentUser);
  const labCatalogNav = isPortal ? [] : filterByRole(labCatalogItems, currentUser);
  return { isPortal, primary, labNav, labCatalogNav, adminItems, catalogNav };
}

/** Todos los ítems visibles, en el orden del menú lateral original. */
export function flattenNavSections(s: NavSections): NavItem[] {
  return [...s.primary, ...s.labNav, ...s.labCatalogNav, ...s.adminItems, ...s.catalogNav];
}

export function navItemLabel(item: NavItem, user: User | null): string {
  return item.resolveLabel ? item.resolveLabel(user) : item.text;
}

function matchLength(pathname: string, candidate: string): number {
  if (pathname === candidate || pathname.startsWith(`${candidate}/`)) return candidate.length;
  return -1;
}

/**
 * Ruta del ítem activo para la URL actual (incluye rutas de detalle): gana la coincidencia
 * más específica. Solo afecta el resaltado visual.
 */
export function resolveActiveNavPath(items: NavItem[], pathname: string): string | null {
  let best: { path: string; len: number } | null = null;
  for (const item of items) {
    if (item.path === ADMINISTRACION_AVANZADA_PATH) continue;
    for (const candidate of [item.path, ...(item.matchPaths ?? [])]) {
      const len = matchLength(pathname, candidate);
      if (len >= 0 && (!best || len > best.len)) best = { path: item.path, len };
    }
  }
  return best ? best.path : null;
}

export type TopNavGroupKey =
  | 'inicio'
  | 'pacientes'
  | 'atencion'
  | 'laboratorio'
  | 'catalogos'
  | 'administracion'
  | 'portal';

export interface TopNavSection {
  key: string;
  title?: string;
  items: NavItem[];
}

export interface TopNavGroup {
  /** Clave estable (portal: la ruta del ítem). */
  key: string;
  kind: TopNavGroupKey;
  label: string;
  icon: React.ReactElement;
  /** Acceso directo (sin desplegable). */
  link?: NavItem;
  /** Secciones del desplegable (solo con entradas). */
  sections: TopNavSection[];
}

function section(key: string, items: NavItem[], title?: string): TopNavSection[] {
  return items.length > 0 ? [{ key, title, items }] : [];
}

/**
 * Agrupa las secciones visibles para la barra superior. No filtra ni agrega ítems:
 * cada ítem visible aparece exactamente una vez.
 */
export function buildTopNavGroups(s: NavSections, user: User | null): TopNavGroup[] {
  if (s.isPortal) {
    return s.primary.map((item) => ({
      key: item.path,
      kind: 'portal' as const,
      label: navItemLabel(item, user),
      icon: item.icon,
      link: item,
      sections: [],
    }));
  }

  const byPlacement = (p: PrimaryNavPlacement) =>
    s.primary.filter((item) => (item.placement ?? 'atencion') === p);

  const groups: TopNavGroup[] = [];
  const inicio = byPlacement('inicio');
  const pacientes = byPlacement('pacientes');
  const atencion = byPlacement('atencion');
  const labPrimary = byPlacement('laboratorio');

  inicio.forEach((item) =>
    groups.push({ key: 'inicio', kind: 'inicio', label: navItemLabel(item, user), icon: <HomeOutlined />, link: item, sections: [] })
  );
  pacientes.forEach((item) =>
    groups.push({ key: 'pacientes', kind: 'pacientes', label: navItemLabel(item, user), icon: <PeopleOutline />, link: item, sections: [] })
  );

  const atencionSections = section('atencion', atencion);
  if (atencionSections.length) {
    groups.push({ key: 'atencion', kind: 'atencion', label: 'Atención', icon: <MedicalServicesOutlined />, sections: atencionSections });
  }

  const solicitudes = labPrimary.filter((i) => i.path === '/solicitudes');
  const reportes = labPrimary.filter((i) => i.path !== '/solicitudes');
  const labSections = [
    ...section('solicitudes', solicitudes),
    ...section('lims', s.labNav, 'Laboratorio (LIMS)'),
    ...section('reportes', reportes, 'Reportes'),
  ];
  if (labSections.length) {
    groups.push({ key: 'laboratorio', kind: 'laboratorio', label: 'Laboratorio', icon: <ScienceOutlined />, sections: labSections });
  }

  const catalogSections = [
    ...section('catalogos-lims', s.labCatalogNav, 'Catálogos LIMS'),
    ...section('catalogos-clinicos', s.catalogNav, 'Catálogos clínicos'),
  ];
  if (catalogSections.length) {
    groups.push({ key: 'catalogos', kind: 'catalogos', label: 'Catálogos', icon: <MenuBookOutlined />, sections: catalogSections });
  }

  const adminSections = section('administracion', s.adminItems);
  if (adminSections.length) {
    groups.push({
      key: 'administracion',
      kind: 'administracion',
      label: 'Administración',
      icon: <AdminPanelSettingsOutlined />,
      sections: adminSections,
    });
  }
  return groups;
}

export function groupItems(group: TopNavGroup): NavItem[] {
  return group.link ? [group.link] : group.sections.flatMap((sec) => sec.items);
}

/** Navega a un ítem; el sitio de administración se abre en otra pestaña. Devuelve si navegó en la SPA. */
export function goToNavPath(path: string, navigate: NavigateFunction): boolean {
  if (path === ADMINISTRACION_AVANZADA_PATH) {
    window.open(administracionUrl(), '_blank', 'noopener,noreferrer');
    return false;
  }
  navigate(path);
  return true;
}
