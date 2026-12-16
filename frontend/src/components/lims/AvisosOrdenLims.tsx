import React, { useState } from 'react';
import { Box, Chip, Popover, Typography } from '@mui/material';
import ErrorOutline from '@mui/icons-material/ErrorOutline';
import InfoOutlined from '@mui/icons-material/InfoOutlined';
import WarningAmberOutlined from '@mui/icons-material/WarningAmberOutlined';

export interface AvisoOrdenLims {
  key: string;
  nivel: 'error' | 'warning' | 'info';
  /** Texto corto, siempre a la vista. */
  etiqueta: string;
  /** Explicación completa: se abre al tocar la etiqueta. */
  detalle: React.ReactNode;
}

const ICONOS = {
  error: <ErrorOutline />,
  warning: <WarningAmberOutlined />,
  info: <InfoOutlined />,
};

/** Avisos de la orden en formato mínimo: etiqueta corta y detalle a pedido. */
export default function AvisosOrdenLims({ avisos }: { avisos: AvisoOrdenLims[] }) {
  const [abierto, setAbierto] = useState<{ key: string; ancla: HTMLElement } | null>(null);
  const actual = avisos.find((a) => a.key === abierto?.key);
  if (avisos.length === 0) return null;

  return (
    <Box
      role="group"
      aria-label="Avisos de la orden"
      sx={{
        display: 'flex',
        flexWrap: { xs: 'nowrap', md: 'wrap' },
        overflowX: { xs: 'auto', md: 'visible' },
        flex: { xs: '1 1 100%', md: '0 1 auto' },
        order: { xs: 1, md: 0 },
        minWidth: 0,
        gap: 0.75,
      }}
    >
      {avisos.map((a) => (
        <Chip
          key={a.key}
          size="small"
          variant="outlined"
          color={a.nivel === 'info' ? 'default' : a.nivel}
          icon={ICONOS[a.nivel]}
          label={a.etiqueta}
          aria-haspopup="dialog"
          onClick={(ev) => setAbierto({ key: a.key, ancla: ev.currentTarget })}
          sx={{ flexShrink: 0, maxWidth: 280 }}
        />
      ))}
      <Popover
        open={Boolean(actual)}
        anchorEl={abierto?.ancla}
        onClose={() => setAbierto(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}
        slotProps={{
          paper: {
            role: 'dialog',
            'aria-label': actual?.etiqueta,
            sx: { p: 1.5, mt: 0.5, maxWidth: 420 },
          },
        }}
      >
        <Typography variant="body2" component="div">
          {actual?.detalle}
        </Typography>
      </Popover>
    </Box>
  );
}
