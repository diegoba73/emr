import React, { useState } from 'react';
import { Box, Button, Divider, ListItemIcon, ListItemText, ListSubheader, Menu, MenuItem } from '@mui/material';
import { KeyboardArrowDown } from '@mui/icons-material';
import { Link as RouterLink, useNavigate } from 'react-router-dom';
import type { User } from '../../types';
import { TopNavGroup, goToNavPath, groupItems, navItemLabel } from './navConfig';

export const TOPBAR_HEIGHT = 60;
/** Ancho mínimo desde el que se muestra la navegación horizontal (maqueta aprobada: 1024px). */
export const TOPNAV_MIN_WIDTH = 1024;
/** Por debajo de este ancho la barra compacta espaciado, tipografía e iconos de grupo. */
const TOPNAV_COMFORT_WIDTH = 1280;
const COMPACT_MQ = `@media (max-width:${TOPNAV_COMFORT_WIDTH - 0.05}px)`;

export interface TopNavProps {
  groups: TopNavGroup[];
  activePath: string | null;
  currentUser: User | null;
}

const navButtonSx = (active: boolean) =>
  ({
    position: 'relative',
    height: TOPBAR_HEIGHT,
    px: 1.25,
    minWidth: 0,
    borderRadius: 0,
    flexShrink: 0,
    whiteSpace: 'nowrap',
    fontSize: 14,
    fontWeight: active ? 600 : 500,
    color: active ? 'primary.main' : 'text.secondary',
    '& .MuiButton-startIcon': { mr: 0.75 },
    '& .MuiButton-startIcon > *:nth-of-type(1)': { fontSize: 20 },
    '& .MuiButton-endIcon': { ml: 0.25 },
    '&:hover': { color: 'text.primary', bgcolor: 'action.hover' },
    '&::after': {
      content: '""',
      position: 'absolute',
      left: 10,
      right: 10,
      bottom: 0,
      height: 2,
      borderRadius: '2px 2px 0 0',
      bgcolor: active ? 'primary.main' : 'transparent',
    },
    // Foco visible dentro de la barra (el contenedor recorta el outline exterior).
    '&.Mui-focusVisible': { outlineOffset: -2 },
    // 1024–1279px: las 6 secciones entran sin invadir tema/usuario.
    [COMPACT_MQ]: {
      px: 1,
      fontSize: 13.5,
      // Iconos compactos (~17–18px) junto a la etiqueta, como en la maqueta a 1024px.
      '& .MuiButton-startIcon': { mr: 0.5, ml: 0 },
      '& .MuiButton-startIcon > *:nth-of-type(1)': { fontSize: 17.5 },
      '&::after': { left: 6, right: 6 },
    },
  }) as const;

/** Navegación horizontal de escritorio: accesos directos y desplegables por módulo. */
const TopNav: React.FC<TopNavProps> = ({ groups, activePath, currentUser }) => {
  const navigate = useNavigate();
  const [open, setOpen] = useState<{ key: string; anchor: HTMLElement } | null>(null);

  const close = () => setOpen(null);

  return (
    <Box
      component="nav"
      aria-label="Navegación principal"
      data-demo="topnav"
      sx={{
        display: 'flex',
        alignItems: 'stretch',
        minWidth: 0,
        gap: 0.25,
        // Red de seguridad: si no entra (zoom/fuente grande) desplaza en lugar de tapar tema/usuario.
        overflowX: 'auto',
        overflowY: 'hidden',
        scrollbarWidth: 'none',
        '&::-webkit-scrollbar': { display: 'none' },
        [COMPACT_MQ]: { gap: 0 },
      }}
    >
      {groups.map((group) => {
        const items = groupItems(group);
        const active = activePath != null && items.some((i) => i.path === activePath);

        if (group.link) {
          const item = group.link;
          return (
            <Button
              key={group.key}
              component={RouterLink}
              to={item.path}
              startIcon={group.icon}
              sx={navButtonSx(active)}
              aria-current={active ? 'page' : undefined}
              data-demo-nav={item.path}
              disableRipple
            >
              {group.label}
            </Button>
          );
        }

        const isOpen = open?.key === group.key;
        const buttonId = `topnav-btn-${group.key}`;
        const menuId = `topnav-menu-${group.key}`;
        return (
          <React.Fragment key={group.key}>
            <Button
              id={buttonId}
              startIcon={group.icon}
              endIcon={<KeyboardArrowDown sx={{ transform: isOpen ? 'rotate(180deg)' : 'none' }} />}
              sx={navButtonSx(active)}
              aria-haspopup="menu"
              aria-expanded={isOpen ? 'true' : 'false'}
              aria-controls={isOpen ? menuId : undefined}
              aria-current={active ? 'true' : undefined}
              data-active={active ? 'true' : undefined}
              onClick={(e) => setOpen(isOpen ? null : { key: group.key, anchor: e.currentTarget })}
              disableRipple
            >
              {group.label}
            </Button>
            <Menu
              id={menuId}
              anchorEl={isOpen ? open?.anchor : null}
              open={isOpen}
              onClose={close}
              anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
              transformOrigin={{ vertical: 'top', horizontal: 'left' }}
              slotProps={{
                list: { 'aria-labelledby': buttonId, dense: true },
                paper: { sx: { mt: 0.5, minWidth: 240, maxHeight: `calc(100vh - ${TOPBAR_HEIGHT + 24}px)` } },
              }}
            >
              {group.sections.flatMap((sec, idx) => {
                const nodes: React.ReactNode[] = [];
                if (idx > 0) nodes.push(<Divider key={`${sec.key}-div`} sx={{ my: 0.5 }} />);
                if (sec.title) {
                  nodes.push(
                    <ListSubheader key={`${sec.key}-title`} disableSticky>
                      {sec.title}
                    </ListSubheader>
                  );
                }
                sec.items.forEach((item) => {
                  const selected = item.path === activePath;
                  nodes.push(
                    <MenuItem
                      key={item.path}
                      selected={selected}
                      aria-current={selected ? 'page' : undefined}
                      data-demo-nav={item.path}
                      onClick={() => {
                        close();
                        goToNavPath(item.path, navigate);
                      }}
                    >
                      <ListItemIcon sx={{ color: selected ? 'primary.main' : 'text.secondary' }}>
                        {React.cloneElement(item.icon as React.ReactElement<{ fontSize?: string }>, {
                          fontSize: 'small',
                        })}
                      </ListItemIcon>
                      <ListItemText primary={navItemLabel(item, currentUser)} />
                    </MenuItem>
                  );
                });
                return nodes;
              })}
            </Menu>
          </React.Fragment>
        );
      })}
    </Box>
  );
};

export default TopNav;
