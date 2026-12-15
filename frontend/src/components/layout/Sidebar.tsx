import React from 'react';
import {
  Box,
  List,
  ListItem,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Divider,
  Typography,
} from '@mui/material';
import { useLocation, useNavigate } from 'react-router-dom';
import { useData } from '../../contexts/DataContext';
import { isDemoSessionForUser } from '../../demo/demoStorage';
import Logo from '../Logo';
import InstitutionalLogos from '../InstitutionalLogos';
import {
  NavItem,
  flattenNavSections,
  getNavSections,
  goToNavPath,
  navItemLabel,
  resolveActiveNavPath,
} from './navConfig';

export type { NavItem } from './navConfig';

export interface SidebarContentProps {
  onNavigate?: () => void;
}

/**
 * Lista de navegación por secciones (menú móvil). Usa la misma fuente de datos que la barra
 * superior (`navConfig`), por lo que visibilidad y rutas son idénticas por rol.
 */
export const SidebarContent: React.FC<SidebarContentProps> = ({ onNavigate }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser } = useData();

  const sections = getNavSections(currentUser);
  const { primary, labNav, labCatalogNav, adminItems, catalogNav, isPortal } = sections;
  const activePath = resolveActiveNavPath(flattenNavSections(sections), location.pathname);

  const go = (path: string) => {
    if (goToNavPath(path, navigate)) onNavigate?.();
  };

  const renderNavList = (items: NavItem[]) => (
    <List dense sx={{ pt: 0.25, px: 0.5 }}>
      {items.map((item) => {
        const selected = item.path === activePath;
        return (
          <ListItem key={item.path} disablePadding>
            <ListItemButton
              selected={selected}
              onClick={() => go(item.path)}
              sx={{
                mx: 0.5,
                mb: 0.25,
                minHeight: 40,
                // Con foco por teclado la entrada queda visible bajo la cabecera sticky del menú.
                scrollMarginTop: 72,
                scrollMarginBottom: 8,
                '&.Mui-focusVisible': { outlineOffset: -2 },
              }}
              data-demo-nav={item.path}
              aria-current={selected ? 'page' : undefined}
            >
              <ListItemIcon sx={{ minWidth: 36, color: selected ? 'inherit' : 'text.secondary' }}>
                {item.icon}
              </ListItemIcon>
              <ListItemText
                primary={navItemLabel(item, currentUser)}
                primaryTypographyProps={{ fontWeight: selected ? 600 : 500, fontSize: 14 }}
              />
            </ListItemButton>
          </ListItem>
        );
      })}
    </List>
  );

  const renderSection = (title: string, items: NavItem[]) =>
    items.length > 0 && (
      <>
        <Divider sx={{ my: 0.75 }} />
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ px: 2, py: 0.5, display: 'block', fontWeight: 600 }}
        >
          {title}
        </Typography>
        {renderNavList(items)}
      </>
    );

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column' }} data-demo="sidebar">
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          px: 1.5,
          py: 1.25,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        {isDemoSessionForUser(currentUser) ? (
          <Logo size={72} demo />
        ) : (
          <Box sx={{ width: '100%', maxWidth: 260 }}>
            <InstitutionalLogos height={44} variant="compact" />
          </Box>
        )}
      </Box>
      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ px: 2, pt: 1.25, pb: 0.5, display: 'block', fontWeight: 600 }}
      >
        {isPortal ? 'Mi portal' : 'Principal'}
      </Typography>
      {renderNavList(primary)}
      {renderSection('Laboratorio (LIMS)', labNav)}
      {renderSection('Catálogos LIMS', labCatalogNav)}
      {renderSection('Administración', adminItems)}
      {renderSection('Catálogos clínicos', catalogNav)}
    </Box>
  );
};

export default SidebarContent;
