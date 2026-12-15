import React from 'react';
import { Box, Typography } from '@mui/material';

export interface LimsPageHeaderProps {
  titulo: React.ReactNode;
  /** Línea de contexto breve bajo el título. */
  contexto?: React.ReactNode;
  /** Acciones alineadas arriba a la derecha. */
  acciones?: React.ReactNode;
}

/** Encabezado de pantalla LIMS: título 24–26 px, contexto conciso y acciones a la derecha. */
const LimsPageHeader: React.FC<LimsPageHeaderProps> = ({ titulo, contexto, acciones }) => (
  <Box
    sx={{
      display: 'flex',
      flexWrap: 'wrap',
      alignItems: 'flex-start',
      justifyContent: 'space-between',
      gap: 1.5,
      mb: 2,
    }}
  >
    <Box sx={{ minWidth: 0, flex: '1 1 320px' }}>
      <Typography
        component="h1"
        sx={{ fontSize: { xs: '1.375rem', sm: '1.5625rem' }, fontWeight: 700, lineHeight: 1.25, mb: 0.5 }}
      >
        {titulo}
      </Typography>
      {contexto ? (
        <Typography variant="body2" color="text.secondary" component="div">
          {contexto}
        </Typography>
      ) : null}
    </Box>
    {acciones ? (
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 1,
          alignItems: 'center',
          justifyContent: 'flex-end',
          // Móvil: acciones a ancho completo, repartidas sin recortar el texto.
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

export default LimsPageHeader;
