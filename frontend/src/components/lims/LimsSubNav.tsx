import React from 'react';
import { Box, ButtonBase } from '@mui/material';
import { alpha } from '@mui/material/styles';
import PendingActionsOutlined from '@mui/icons-material/PendingActionsOutlined';
import AssignmentOutlined from '@mui/icons-material/AssignmentOutlined';
import { Link as RouterLink } from 'react-router-dom';
import { useData } from '../../contexts/DataContext';
import { canAccessLimsOrdenes, canAccessLimsPendientes } from '../../utils/limsAccess';

export type LimsSubNavActivo = 'pendientes' | 'ordenes';

interface Item {
  key: LimsSubNavActivo;
  label: string;
  path: string;
  icon: React.ReactNode;
  visible: boolean;
}

/**
 * Navegación local sobria entre Pendientes y Órdenes LIMS.
 * Misma visibilidad que el menú: `canAccessLimsPendientes` / `canAccessLimsOrdenes`.
 */
const LimsSubNav: React.FC<{ activo?: LimsSubNavActivo }> = ({ activo }) => {
  const { currentUser } = useData();
  const items: Item[] = [
    {
      key: 'pendientes' as const,
      label: 'Pendientes',
      path: '/laboratorio/pendientes',
      icon: <PendingActionsOutlined fontSize="small" />,
      visible: canAccessLimsPendientes(currentUser),
    },
    {
      key: 'ordenes' as const,
      label: 'Órdenes LIMS',
      path: '/laboratorio/ordenes',
      icon: <AssignmentOutlined fontSize="small" />,
      visible: canAccessLimsOrdenes(currentUser),
    },
  ].filter((i) => i.visible);

  if (items.length < 2) return null;

  return (
    <Box
      component="nav"
      aria-label="Secciones de laboratorio"
      sx={{
        display: 'flex',
        gap: 0.5,
        borderBottom: 1,
        borderColor: 'divider',
        mb: 2,
        overflowX: 'auto',
        '@media print': { display: 'none' },
      }}
    >
      {items.map((i) => {
        const sel = i.key === activo;
        return (
          <ButtonBase
            key={i.key}
            component={RouterLink}
            to={i.path}
            aria-current={sel ? 'page' : undefined}
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 0.75,
              px: 1.5,
              py: 1,
              mb: '-1px',
              fontSize: '0.875rem',
              fontWeight: sel ? 700 : 500,
              color: sel ? 'primary.main' : 'text.secondary',
              borderBottom: 2,
              borderColor: sel ? 'primary.main' : 'transparent',
              borderRadius: '6px 6px 0 0',
              whiteSpace: 'nowrap',
              '&:hover': { color: 'text.primary', bgcolor: (t) => alpha(t.palette.primary.main, 0.05) },
              '&.Mui-focusVisible': {
                outline: (t) => `2px solid ${t.palette.primary.main}`,
                outlineOffset: -2,
              },
            }}
          >
            {i.icon}
            {i.label}
          </ButtonBase>
        );
      })}
    </Box>
  );
};

export default LimsSubNav;
