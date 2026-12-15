import React, { useEffect, useState } from 'react';
import {
  AppBar,
  Toolbar,
  Box,
  Typography,
  IconButton,
  Menu,
  MenuItem,
  ListItemIcon,
  ListSubheader,
  Divider,
  Avatar,
  Drawer,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import { AccountCircle, Close as CloseIcon, Logout, Menu as MenuIcon } from '@mui/icons-material';
import { Link as RouterLink, useLocation, useNavigate } from 'react-router-dom';
import { useData } from '../../contexts/DataContext';
import { isDemoSessionForUser } from '../../demo/demoStorage';
import ThemeModeToggle from '../ThemeModeToggle';
import Logo from '../Logo';
import InstitutionalLogos from '../InstitutionalLogos';
import BrandMark from './BrandMark';
import TopNav, { TOPBAR_HEIGHT, TOPNAV_MIN_WIDTH } from './TopNav';
import { SidebarContent } from './Sidebar';
import {
  buildTopNavGroups,
  flattenNavSections,
  getNavSections,
  resolveActiveNavPath,
} from './navConfig';

export const MOBILE_NAV_ID = 'synesis-mobile-nav';

export interface AppHeaderProps {
  /** Título de sección (se muestra junto a la marca en pantallas angostas). */
  title?: string;
}

const Header: React.FC<AppHeaderProps> = ({ title }) => {
  const theme = useTheme();
  // Escritorio (≥1024px): navegación horizontal completa con espaciado adaptativo (ver TopNav).
  // Debajo, menú desplegable desde arriba.
  const isDesktop = useMediaQuery(`(min-width:${TOPNAV_MIN_WIDTH}px)`, { noSsr: true });
  // Logos y nombre en la barra solo con espacio amplio; si no, se muestran en el menú de usuario.
  const isWide = useMediaQuery(theme.breakpoints.up('xl'), { noSsr: true });
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser, logout } = useData();

  const sections = getNavSections(currentUser);
  const groups = buildTopNavGroups(sections, currentUser);
  const activePath = resolveActiveNavPath(flattenNavSections(sections), location.pathname);
  const demo = isDemoSessionForUser(currentUser);

  // Cierra el menú móvil al cambiar de ruta o al pasar a escritorio.
  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, isDesktop]);

  const getInitials = (user: typeof currentUser): string => {
    if (!user) return 'U';
    if (user.first_name && user.last_name) {
      return `${user.first_name[0]}${user.last_name[0]}`.toUpperCase();
    }
    if (user.username) return user.username.substring(0, 2).toUpperCase();
    return 'U';
  };

  const getUserDisplayName = (user: typeof currentUser): string => {
    if (!user) return 'Usuario';
    if (user.first_name && user.last_name) {
      return `${user.first_name} ${user.last_name}`;
    }
    return user.username || 'Usuario';
  };

  const displayName = getUserDisplayName(currentUser);

  return (
    <AppBar
      position="sticky"
      elevation={0}
      color="inherit"
      data-testid="app-topbar"
      sx={{
        top: 0,
        width: '100%',
        bgcolor: 'background.paper',
        color: 'text.primary',
        borderBottom: 1,
        borderColor: 'divider',
        zIndex: (t) => t.zIndex.appBar,
        '@media print': { display: 'none' },
      }}
    >
      <Toolbar
        disableGutters
        sx={{
          minHeight: { xs: TOPBAR_HEIGHT, sm: TOPBAR_HEIGHT },
          height: TOPBAR_HEIGHT,
          px: { xs: 1, sm: 2, lg: 2.5 },
          gap: { xs: 1, md: 1.25, xl: 2 },
        }}
      >
        {!isDesktop && (
          <IconButton
            color="inherit"
            edge="start"
            onClick={() => setMobileOpen(true)}
            aria-label="abrir menú de navegación"
            aria-controls={mobileOpen ? MOBILE_NAV_ID : undefined}
            aria-expanded={mobileOpen ? 'true' : 'false'}
            aria-haspopup="dialog"
          >
            <MenuIcon />
          </IconButton>
        )}

        <Box
          component={RouterLink}
          to={sections.isPortal ? '/portal' : '/dashboard'}
          aria-label="SYNESIS EMR/LIMS — inicio"
          sx={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none', borderRadius: 2, flexShrink: 0 }}
        >
          <BrandMark />
        </Box>

        {isDesktop ? (
          <TopNav groups={groups} activePath={activePath} currentUser={currentUser} />
        ) : (
          title && (
            <Typography
              variant="body2"
              color="text.secondary"
              noWrap
              sx={{ minWidth: 0, display: { xs: 'none', sm: 'block' }, fontWeight: 500 }}
            >
              {title}
            </Typography>
          )
        )}

        <Box sx={{ flexGrow: 1 }} />

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexShrink: 0 }}>
          {isWide &&
            (demo ? (
              <Logo size={40} demo />
            ) : (
              <Box sx={{ width: 150, display: 'flex', alignItems: 'center' }}>
                <InstitutionalLogos height={30} variant="compact" />
              </Box>
            ))}
          <ThemeModeToggle />
          {isWide && (
            <Typography variant="body2" noWrap sx={{ maxWidth: 180, fontWeight: 500 }}>
              {displayName}
            </Typography>
          )}
          <IconButton
            onClick={(e) => setAnchorEl(e.currentTarget)}
            sx={{ p: 0.25 }}
            aria-label="menú de usuario"
            aria-haspopup="menu"
            aria-expanded={anchorEl ? 'true' : 'false'}
            aria-controls={anchorEl ? 'user-menu' : undefined}
          >
            <Avatar
              sx={{
                width: 36,
                height: 36,
                fontSize: 14,
                fontWeight: 600,
                bgcolor: 'action.selected',
                color: 'primary.main',
              }}
            >
              {getInitials(currentUser)}
            </Avatar>
          </IconButton>
        </Box>

        <Menu
          id="user-menu"
          anchorEl={anchorEl}
          open={Boolean(anchorEl)}
          onClose={() => setAnchorEl(null)}
          anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
          transformOrigin={{ vertical: 'top', horizontal: 'right' }}
          slotProps={{ paper: { sx: { mt: 0.5, minWidth: 220 } } }}
        >
          <ListSubheader disableSticky sx={{ lineHeight: 1.4, py: 1, color: 'text.primary', fontWeight: 600, fontSize: 14 }}>
            {displayName}
          </ListSubheader>
          {!isWide && (
            <Box
              data-testid="user-menu-logos"
              sx={{ px: 2, pb: 1, display: 'flex', justifyContent: demo ? 'flex-start' : 'center' }}
            >
              {demo ? (
                <Logo size={40} demo />
              ) : (
                <Box sx={{ width: 180 }}>
                  <InstitutionalLogos height={30} variant="compact" />
                </Box>
              )}
            </Box>
          )}
          <Divider />
          <MenuItem
            onClick={() => {
              setAnchorEl(null);
              navigate('/perfil');
            }}
          >
            <ListItemIcon>
              <AccountCircle fontSize="small" />
            </ListItemIcon>
            Perfil
          </MenuItem>
          <Divider />
          <MenuItem
            onClick={async () => {
              setAnchorEl(null);
              await logout();
              navigate('/login', { replace: true });
            }}
          >
            <ListItemIcon>
              <Logout fontSize="small" />
            </ListItemIcon>
            Cerrar sesión
          </MenuItem>
        </Menu>
      </Toolbar>

      {!isDesktop && (
        <Drawer
          anchor="top"
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          slotProps={{
            paper: {
              id: MOBILE_NAV_ID,
              role: 'dialog',
              'aria-modal': true,
              'aria-label': 'Menú de navegación',
              sx: {
                maxHeight: '100dvh',
                overflowY: 'auto',
                borderRadius: '0 0 12px 12px',
                // El foco por teclado no queda oculto bajo la cabecera sticky.
                scrollPaddingTop: `${TOPBAR_HEIGHT + 8}px`,
                scrollPaddingBottom: '8px',
              },
            } as Record<string, unknown>,
          }}
        >
          <Box
            data-testid="mobile-nav-header"
            sx={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              // El paper del Drawer es flex-column: sin flexShrink:0 la cabecera se achicaba con muchas entradas.
              flexShrink: 0,
              height: TOPBAR_HEIGHT,
              minHeight: TOPBAR_HEIGHT,
              boxSizing: 'border-box',
              px: { xs: 1.5, sm: 2 },
              borderBottom: 1,
              borderColor: 'divider',
              position: 'sticky',
              top: 0,
              bgcolor: 'background.paper',
              zIndex: 2,
            }}
          >
            <BrandMark />
            <IconButton onClick={() => setMobileOpen(false)} aria-label="cerrar menú de navegación">
              <CloseIcon />
            </IconButton>
          </Box>
          <Box sx={{ pb: 1, flexShrink: 0 }}>
            <SidebarContent onNavigate={() => setMobileOpen(false)} />
          </Box>
        </Drawer>
      )}
    </AppBar>
  );
};

export default Header;
