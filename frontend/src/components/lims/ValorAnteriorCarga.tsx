import React from 'react';
import { Box, Tooltip, Typography } from '@mui/material';
import type { HistorialAnalitoPrevioLims } from '../../types/lims';
import { formatFechaDisplay, formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

interface Props {
  /** Análisis inmediatamente anterior del mismo examen; sin él no se muestra nada. */
  previo?: HistorialAnalitoPrevioLims;
  /** Unidad de la fila: la del valor anterior solo se aclara si es otra. */
  unidadFila?: string | null;
  /** El campo se carga en otra escala (p. ej. creatininuria diluida). */
  mostrarUnidad?: boolean;
}

/** Ayuda memoria junto al campo de carga: último valor informado y su fecha. */
export default function ValorAnteriorCarga({ previo, unidadFila, mostrarUnidad }: Props) {
  const valor = (previo?.valor || '').trim();
  if (!previo || !valor) return null;
  const unidad = (previo.unidad || '').trim();
  const conUnidad = Boolean(unidad) && (mostrarUnidad || unidad !== (unidadFila || '').trim());
  const detalle = [
    `Análisis anterior: ${valor}${unidad ? ` ${unidad}` : ''}`,
    previo.fecha ? formatFechaHoraDisplay(previo.fecha) : '',
    previo.solicitud_numero ? `Orden ${previo.solicitud_numero}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <Tooltip title={detalle}>
      <Box data-testid="valor-anterior" sx={{ flex: '0 1 auto', minWidth: 0, maxWidth: 120 }}>
        <Typography variant="body2" noWrap sx={{ lineHeight: 1.25 }}>
          <Box component="span" sx={{ color: 'text.secondary', fontSize: '0.75rem' }}>
            Ant.{' '}
          </Box>
          <strong>{valor}</strong>
          {conUnidad ? ` ${unidad}` : ''}
        </Typography>
        {previo.fecha && (
          <Typography
            variant="caption"
            color="text.secondary"
            noWrap
            sx={{ display: 'block', fontSize: '0.68rem', lineHeight: 1.1 }}
          >
            {formatFechaDisplay(previo.fecha)}
          </Typography>
        )}
      </Box>
    </Tooltip>
  );
}
