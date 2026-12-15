import React from 'react';
import { Box, Typography } from '@mui/material';

export interface BrandMarkProps {
  /** Oculta el nombre (solo el icono). */
  compact?: boolean;
}

function markSrc(): string {
  const base = (process.env.PUBLIC_URL || '').replace(/\/$/, '');
  return `${base}/synesis-mark.png`;
}

/** Marca de la barra superior: isotipo Synesis + «SYNESIS EMR/LIMS». */
const BrandMark: React.FC<BrandMarkProps> = ({ compact = false }) => (
  <Box
    sx={{ display: 'inline-flex', alignItems: 'center', gap: 1, flexShrink: 0, minWidth: 0 }}
    data-testid="brand-mark"
  >
    <Box
      component="img"
      src={markSrc()}
      alt=""
      aria-hidden
      sx={{
        width: 34,
        height: 34,
        objectFit: 'cover',
        display: 'block',
        flexShrink: 0,
        borderRadius: '9px',
        bgcolor: '#fff',
      }}
    />
    {!compact && (
      <Typography
        component="span"
        sx={{
          fontSize: { xs: 15, sm: 18 },
          fontWeight: 700,
          letterSpacing: '-0.02em',
          color: 'text.primary',
          lineHeight: 1.1,
          whiteSpace: 'nowrap',
        }}
      >
        SYNESIS EMR/LIMS
      </Typography>
    )}
  </Box>
);

export default BrandMark;
