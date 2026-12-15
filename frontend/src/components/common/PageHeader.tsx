import React from 'react';
import { Box, Typography } from '@mui/material';

export interface PageHeaderProps {
  titulo: React.ReactNode;
  /** Línea de contexto breve bajo el título (texto real de la pantalla). */
  contexto?: React.ReactNode;
  /** Acciones alineadas a la derecha (en móvil pasan a ancho completo). */
  acciones?: React.ReactNode;
  /** Contenido extra bajo el contexto (chips, avisos breves). */
  children?: React.ReactNode;
  /** Atributo `data-demo` del tour, si la pantalla lo usaba en el título. */
  dataDemo?: string;
}

/**
 * Encabezado común de pantallas EMR / portal (diseño «Clinical Minimal»):
 * título ~25 px a la izquierda, contexto breve y acciones a la derecha.
 * Solo presentación: no decide permisos ni acciones; las recibe ya filtradas.
 */
const PageHeader: React.FC<PageHeaderProps> = ({ titulo, contexto, acciones, children, dataDemo }) => (
  <Box
    data-testid="page-header"
    data-demo={dataDemo}
    sx={{
      display: 'flex',
      flexWrap: 'wrap',
      alignItems: 'flex-start',
      justifyContent: 'space-between',
      gap: 1.5,
      mb: 2,
    }}
  >
    <Box sx={{ minWidth: 0, flex: '1 1 300px' }}>
      <Typography
        component="h1"
        sx={{
          fontSize: { xs: '1.375rem', sm: '1.5625rem' },
          fontWeight: 700,
          lineHeight: 1.25,
          letterSpacing: '-0.01em',
          mb: contexto || children ? 0.5 : 0,
          overflowWrap: 'anywhere',
        }}
      >
        {titulo}
      </Typography>
      {contexto ? (
        <Typography variant="body2" color="text.secondary" component="div">
          {contexto}
        </Typography>
      ) : null}
      {children}
    </Box>
    {acciones ? (
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 1,
          alignItems: 'center',
          justifyContent: 'flex-end',
          width: { xs: '100%', sm: 'auto' },
          '& > .MuiButton-root': {
            flex: { xs: '1 1 150px', sm: '0 0 auto' },
            whiteSpace: 'nowrap',
          },
        }}
      >
        {acciones}
      </Box>
    ) : null}
  </Box>
);

export default PageHeader;
