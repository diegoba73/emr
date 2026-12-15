import React from 'react';
import { Box, Link, Typography } from '@mui/material';
import { Outlet, useLocation } from 'react-router-dom';
import Header from './Header';
import { useData } from '../../contexts/DataContext';
import { getAppSegmentTitle } from '../../utils/navLabels';
import { ListadoLimsRetornoProvider } from '../lims/ListadoLimsRetornoProvider';
import { rutaRequiereContenidoSinScrollX } from '../lims/limsListadoRutas';

/**
 * Layout principal: barra superior sticky a todo el ancho (navegación por módulos),
 * contenido con padding acotado y footer institucional.
 */
const AppLayout: React.FC = () => {
  const location = useLocation();
  const { currentUser } = useData();

  const segmentTitle = getAppSegmentTitle(location.pathname, currentUser);
  // overflow-x:auto convierte overflow-y en auto y rompe `position: sticky` de los hijos.
  // En la ficha de orden LIMS (franja sticky del paciente) se usa clip: su contenido
  // ancho (tablas) ya tiene scroll horizontal propio.
  const contenidoSinScrollX = rutaRequiereContenidoSinScrollX(location.pathname);

  return (
    <Box
      sx={{ display: 'flex', flexDirection: 'column', minHeight: '100vh', bgcolor: 'background.default' }}
      data-testid="app-layout"
    >
      <Header title={segmentTitle} />
      <Box
        component="main"
        sx={{
          flex: 1,
          width: '100%',
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <Box
          sx={{
            flex: 1,
            minWidth: 0,
            // Igual que antes: contenido muy ancho desplaza dentro del área, sin desbordar la página.
            overflowX: contenidoSinScrollX ? 'clip' : 'auto',
            px: { xs: 1.5, sm: 2, lg: 3 },
            py: { xs: 1.5, md: 2 },
          }}
          data-testid="app-content"
        >
          <ListadoLimsRetornoProvider>
            <Outlet />
          </ListadoLimsRetornoProvider>
        </Box>
      </Box>
      <Box
        component="footer"
        sx={{
          py: 1.25,
          px: { xs: 1.5, sm: 2, lg: 3 },
          borderTop: 1,
          borderColor: 'divider',
          textAlign: 'center',
          bgcolor: 'background.paper',
        }}
      >
        <Typography variant="caption" color="text.secondary">
          © {new Date().getFullYear()}{' '}
          <Link
            href="https://plandigital.com.ar"
            target="_blank"
            rel="noopener noreferrer"
            color="inherit"
            underline="hover"
          >
            PlanDigital
          </Link>
        </Typography>
      </Box>
    </Box>
  );
};

export default AppLayout;
