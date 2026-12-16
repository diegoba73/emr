import React, { useState } from 'react';
import {
  Box,
  Button,
  Chip,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import { alpha, type SxProps, type Theme } from '@mui/material/styles';
import {
  estadoEstudioMicroColor,
  labelEstadoEstudioMicro,
} from '../../utils/limsEstadosMicro';
import { limsActionBtnSoftSx, limsActionBtnSx } from '../../utils/limsActionButtonSx';
import type { PendientePedidoRow } from '../../utils/limsPendientesUnificados';
import OrigenProcedenciaCellView from './OrigenProcedenciaCell';
import EstadoObraSocialDialog from './EstadoObraSocialDialog';
import EstadoOrdenLimsChip from './EstadoOrdenLimsChip';
import { colorEstadoObraSocial, labelObraSocialConMonto } from '../../utils/limsObraSocial';
import { patchEstadoObraSocialSolicitud } from '../../services/limsApi';
import { patchEstadoObraSocialEstudio } from '../../services/limsMicroApi';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

export interface OrdenesLimsTablaProps {
  rows: PendientePedidoRow[];
  emptyMessage: string;
  onVer: (row: PendientePedidoRow) => void;
  /** Si se define, el botón principal invoca esto con la fila (p. ej. imprimir etiquetas). */
  onAccion?: (row: PendientePedidoRow) => void;
  accionLabel?: string;
  /** Botón «Obra social» junto a imprimir / ver. */
  puedeObraSocial?: boolean;
  /** Tras guardar el estado de cobertura (para refrescar el listado). */
  onObraSocialSaved?: () => void;
  /** Oculta columnas técnicas (IQC, tubos, recepción) para secretaría. */
  modoEntrega?: boolean;
  /**
   * Prefijo visual 1, 2, 3… según el orden del listado del día
   * (antes del número de pedido; no agrega columna).
   */
  mostrarIndiceDia?: boolean;
  /** Filtro por determinación activo: se indica en cada orden de lab clínico. */
  determinacionResaltada?: string;
  /**
   * Un clic en la fila abre «Ver» (solo `onVer`; nunca `onAccion`).
   * Se ignora si hay texto seleccionado, si el clic fue en un control interactivo
   * o en modo entrega.
   */
  abrirConClicFila?: boolean;
  /** Filas compactas (menos padding vertical). */
  compacto?: boolean;
  /**
   * Muestra el nombre de la cobertura (`labOrden.obra_social_efectiva`, ya incluido en el listado)
   * junto al chip de obra social. Solo para la bandeja de Órdenes LIMS con permiso de obra social;
   * se ignora en modo entrega. Nunca muestra número de afiliado.
   */
  mostrarCobertura?: boolean;
}

/** Elementos interactivos propios de la fila: su clic no abre el detalle. */
const SELECTOR_INTERACTIVO =
  'button, a, input, select, textarea, label, [role="button"], [role="checkbox"], [role="menuitem"], [data-no-row-click]';

function haySeleccionDeTexto(): boolean {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return false;
  const sel = window.getSelection();
  return Boolean(sel && !sel.isCollapsed && sel.toString().trim().length > 0);
}

/** Tinte opaco (paper + capa) para que la columna sticky no transparente el contenido. */
const tinte = (t: Theme, a: number) => {
  const c = t.palette.mode === 'dark' ? alpha(t.palette.common.white, a) : alpha(t.palette.grey[500], a);
  return `linear-gradient(${c}, ${c})`;
};

const headCellSx: SxProps<Theme> = {
  fontSize: '0.75rem',
  fontWeight: 600,
  color: 'text.secondary',
  letterSpacing: 0.2,
  whiteSpace: 'nowrap',
  bgcolor: 'background.paper',
  backgroundImage: (t) => tinte(t, 0.07),
  borderBottomColor: 'divider',
  py: 1.25,
};

/**
 * Anchos chicos (<860 px): cada fila se presenta como tarjeta con CSS grid, sin duplicar
 * DOM ni handlers. La semántica de tabla se mantiene con roles explícitos y el encabezado
 * queda disponible solo para lectores de pantalla.
 */
const MQ_TARJETA = '@media (max-width: 859.95px)';

/** Chip con texto largo (cobertura con monto, determinación): envuelve en vez de cortar. */
const chipEnvolventeSx = {
  height: 'auto',
  minHeight: 24,
  maxWidth: '100%',
  '& .MuiChip-label': {
    whiteSpace: 'normal',
    overflowWrap: 'anywhere',
    lineHeight: 1.3,
    py: '3px',
  },
};

const tablaSx = (compacto: boolean): SxProps<Theme> => ({
  minWidth: 860,
  '& .MuiTableCell-root': { borderBottomColor: 'divider' },
  '& tbody .MuiTableCell-root': { py: compacto ? 0.5 : 1.25, verticalAlign: 'top' },
  // El estado se centra en la fila, alineado con el botón de acciones.
  '& tbody td.celda-estado': { verticalAlign: 'middle' },
  // Reservar lugar a las acciones fijas sin que tapen la cobertura en tablet.
  '@media (min-width: 860px) and (max-width: 939.95px)': {
    minWidth: 0,
    '& tbody td.celda-orden': { minWidth: 145 },
    '& tbody td.celda-paciente': { minWidth: 180 },
    '& tbody td.celda-medico': { minWidth: 140, overflowWrap: 'anywhere' },
    '& tbody td.celda-estado': { minWidth: 150 },
  },
  [MQ_TARJETA]: {
    minWidth: 0,
    display: 'block',
    '& thead': {
      position: 'absolute',
      width: '1px',
      height: '1px',
      overflow: 'hidden',
      clip: 'rect(0 0 0 0)',
      clipPath: 'inset(50%)',
      whiteSpace: 'nowrap',
    },
    '& tbody': {
      display: 'flex',
      flexDirection: 'column',
      gap: compacto ? 0.5 : 1,
      p: compacto ? 0.5 : 1,
    },
    '& tbody tr.orden-lims-fila': {
      display: 'grid',
      gridTemplateColumns: 'minmax(0, 1fr)',
      gridTemplateAreas: '"pac" "ord" "med" "est" "acc"',
      columnGap: compacto ? 1 : 1.5,
      rowGap: compacto ? 0.5 : 1,
      p: compacto ? 1 : 1.5,
      border: 1,
      borderColor: 'divider',
      borderRadius: '12px',
      bgcolor: 'background.paper',
      transition: 'border-color 120ms ease, background-color 120ms ease',
      [`@media (min-width: ${compacto ? 360 : 600}px)`]: {
        gridTemplateColumns: compacto ? 'minmax(0, 1.1fr) minmax(0, 1fr)' : 'repeat(2, minmax(0, 1fr))',
        gridTemplateAreas: '"pac ord" "med est" "acc acc"',
      },
      '&:hover': { borderColor: (t: Theme) => alpha(t.palette.primary.main, 0.45) },
      '&:focus-within': {
        borderColor: 'primary.main',
        boxShadow: (t: Theme) => `0 0 0 1px ${t.palette.primary.main}`,
      },
    },
    '& tbody td.MuiTableCell-root': {
      display: 'block',
      minWidth: 0,
      width: 'auto',
      overflowWrap: 'anywhere',
      p: 0,
      border: 0,
    },
    '& tbody td.celda-paciente': { gridArea: 'pac' },
    '& tbody td.celda-orden': { gridArea: 'ord' },
    '& tbody td.celda-medico': { gridArea: 'med' },
    '& tbody td.celda-estado': { gridArea: 'est' },
    '& tbody td.acciones-cell.MuiTableCell-root': {
      gridArea: 'acc',
      position: 'static',
      textAlign: 'left',
      bgcolor: 'transparent',
      backgroundImage: 'none',
      pt: compacto ? 0.5 : 1,
      borderTop: 1,
      borderColor: 'divider',
    },
    '& tbody td.acciones-cell .MuiStack-root': {
      flexWrap: 'wrap',
      justifyContent: 'flex-start',
    },
    '& tbody td.acciones-cell .MuiButton-root': { flex: '1 1 auto', minHeight: 36 },
    '& tbody .celda-paciente .paciente-nombre': { fontSize: '1rem', fontWeight: 700 },
    '& tbody .celda-paciente .paciente-dni': { fontSize: '0.8125rem', fontWeight: 600, color: 'text.primary' },
    '& tbody .MuiChip-root': chipEnvolventeSx,
    '& tbody td.celda-vacia': { p: 2 },
  },
});

const OrdenesLimsTabla: React.FC<OrdenesLimsTablaProps> = ({
  rows,
  emptyMessage,
  onVer,
  onAccion,
  accionLabel = 'Ver',
  puedeObraSocial = false,
  onObraSocialSaved,
  modoEntrega = false,
  mostrarIndiceDia = false,
  determinacionResaltada,
  abrirConClicFila = false,
  compacto = false,
  mostrarCobertura = false,
}) => {
  const [obraSocialRow, setObraSocialRow] = useState<PendientePedidoRow | null>(null);
  const filaClicable = abrirConClicFila && !modoEntrega;

  const handleGuardarObraSocial = async (estado: string, monto: number | null) => {
    if (!obraSocialRow) return;
    if (obraSocialRow.tipo === 'MICROBIOLOGIA') {
      await patchEstadoObraSocialEstudio(obraSocialRow.id, estado, monto);
    } else {
      await patchEstadoObraSocialSolicitud(obraSocialRow.id, estado, monto);
    }
    onObraSocialSaved?.();
  };

  const handleRowClick = (ev: React.MouseEvent<HTMLTableRowElement>, r: PendientePedidoRow) => {
    if (!filaClicable || ev.defaultPrevented || ev.button !== 0) return;
    const target = ev.target as HTMLElement | null;
    if (target?.closest?.(SELECTOR_INTERACTIVO)) return;
    if (haySeleccionDeTexto()) return;
    onVer(r);
  };

  return (
  <>
  <TableContainer sx={{ overflowX: 'auto' }}>
    <Table
      size="small"
      aria-label="Órdenes de laboratorio"
      role="table"
      sx={tablaSx(compacto)}
    >
      <TableHead role="rowgroup">
        <TableRow role="row">
          <TableCell role="columnheader" sx={headCellSx}>Orden</TableCell>
          <TableCell role="columnheader" sx={headCellSx}>Paciente</TableCell>
          <TableCell role="columnheader" sx={headCellSx}>Médico / origen</TableCell>
          <TableCell role="columnheader" sx={headCellSx}>Estado</TableCell>
          <TableCell
            role="columnheader"
            sx={{
              ...headCellSx,
              position: 'sticky',
              right: 0,
              zIndex: 1,
            } as SxProps<Theme>}
            align="right"
          >
            Acciones
          </TableCell>
        </TableRow>
      </TableHead>
      <TableBody role="rowgroup">
        {rows.length === 0 ? (
          <TableRow role="row">
            <TableCell role="cell" className="celda-vacia" colSpan={5} sx={{ py: 3 }}>
              <Typography color="text.secondary">{emptyMessage}</Typography>
            </TableCell>
          </TableRow>
        ) : (
          rows.map((r, idx) => (
              <TableRow
                key={r.key}
                hover
                role="row"
                className="orden-lims-fila"
                data-testid="orden-lims-fila"
                onClick={filaClicable ? (ev) => handleRowClick(ev, r) : undefined}
                sx={{
                  cursor: filaClicable ? 'pointer' : undefined,
                  '&:last-of-type > td': { borderBottom: 0 },
                  '&:focus-within': {
                    bgcolor: (t) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.12 : 0.04),
                  },
                  '&:hover > td.acciones-cell, &:focus-within > td.acciones-cell': {
                    backgroundImage: (t: Theme) => tinte(t, 0.08),
                  },
                }}
              >
                <TableCell role="cell" className="celda-orden" sx={{ minWidth: 170 }}>
                  <Stack direction="row" spacing={0.75} alignItems="center" flexWrap="wrap" useFlexGap>
                    {mostrarIndiceDia ? (
                      <Typography
                        component="span"
                        variant="body2"
                        color="text.secondary"
                        sx={{ fontVariantNumeric: 'tabular-nums', minWidth: '1.5ch' }}
                      >
                        {idx + 1}
                      </Typography>
                    ) : null}
                    <Typography component="span" variant="body2" fontWeight={700} sx={{ fontVariantNumeric: 'tabular-nums' }}>
                      {r.numero || r.id}
                    </Typography>
                    <Chip
                      size="small"
                      label={r.tipo === 'MICROBIOLOGIA' ? 'Microbiología' : 'Lab. Clínico'}
                      color={r.tipo === 'MICROBIOLOGIA' ? 'secondary' : 'primary'}
                      variant="outlined"
                      sx={{ height: 20, fontSize: '0.6875rem' }}
                    />
                  </Stack>
                  {r.tipo === 'MICROBIOLOGIA' && r.cultivo_nombre ? (
                    <Typography variant="caption" display="block" color="text.secondary" sx={{ mt: 0.25 }}>
                      {r.cultivo_nombre}
                      {r.muestra_nombre ? ` · ${r.muestra_nombre}` : ''}
                    </Typography>
                  ) : null}
                  {r.tipo === 'LAB_CLINICO' && (r.tipos_muestra_display || r.muestra_nombre) ? (
                    <Typography variant="caption" display="block" color="text.secondary" sx={{ mt: 0.25 }}>
                      {r.tipos_muestra_display || r.muestra_nombre}
                    </Typography>
                  ) : null}
                  {r.tipo === 'LAB_CLINICO' && determinacionResaltada ? (
                    <Chip
                      size="small"
                      color="success"
                      variant="outlined"
                      label={`Contiene ${determinacionResaltada}`}
                      sx={{ mt: 0.5, ...chipEnvolventeSx, minHeight: 22 }}
                    />
                  ) : null}
                </TableCell>
                <TableCell role="cell" className="celda-paciente" sx={{ minWidth: 200 }}>
                  <Typography
                    className="paciente-nombre"
                    variant="body2"
                    fontWeight={600}
                    sx={{ lineHeight: 1.35, overflowWrap: 'anywhere' }}
                  >
                    {r.paciente_nombre}
                  </Typography>
                  {r.paciente_dni ? (
                    <Typography className="paciente-dni" variant="caption" display="block" color="text.secondary">
                      DNI {r.paciente_dni}
                    </Typography>
                  ) : null}
                  {r.fecha_toma_muestra ? (
                    <Typography variant="caption" display="block" color="primary.main" sx={{ mt: 0.25 }}>
                      Extracción {formatFechaHoraDisplay(r.fecha_toma_muestra)}
                    </Typography>
                  ) : null}
                </TableCell>
                <TableCell role="cell" className="celda-medico" sx={{ minWidth: 180 }}>
                  <Typography variant="body2" sx={{ lineHeight: 1.35 }}>
                    {r.medico_display || '—'}
                  </Typography>
                  <Box sx={{ mt: 0.25, '& .MuiTypography-body2': { fontSize: '0.75rem', color: 'text.secondary' } }}>
                    <OrigenProcedenciaCellView
                      row={{
                        origen_solicitud: r.origen_solicitud,
                        origen_solicitud_display: r.origen_solicitud_display,
                        procedencia_display: r.procedencia_display,
                      }}
                    />
                  </Box>
                </TableCell>
                <TableCell role="cell" className="celda-estado" sx={{ minWidth: 170 }}>
                  <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" useFlexGap>
                    {r.tipo === 'MICROBIOLOGIA' ? (
                      <Chip
                        size="small"
                        label={labelEstadoEstudioMicro(r.estado)}
                        color={estadoEstudioMicroColor(r.estado)}
                      />
                    ) : (
                      <EstadoOrdenLimsChip
                        orden={{
                          estado: r.estado,
                          tubos_pendientes_extraccion: r.tubos_pendientes_extraccion,
                          extraccion_completa: r.labOrden?.extraccion_completa,
                        }}
                      />
                    )}
                    {r.estado_obra_social ? (
                      <Chip
                        size="small"
                        label={labelObraSocialConMonto(r.estado_obra_social, r.monto_debe_abonar)}
                        color={colorEstadoObraSocial(r.estado_obra_social)}
                        variant="outlined"
                        sx={chipEnvolventeSx}
                      />
                    ) : null}
                    {mostrarCobertura && !modoEntrega && r.labOrden?.obra_social_efectiva?.trim() ? (
                      <Typography
                        component="span"
                        variant="caption"
                        color="text.secondary"
                        className="cobertura-nombre"
                        data-testid="orden-lims-cobertura"
                        sx={{ lineHeight: 1.3, overflowWrap: 'anywhere' }}
                      >
                        {r.labOrden.obra_social_efectiva.trim()}
                      </Typography>
                    ) : null}
                    {r.esperando_recepcion && !modoEntrega && (
                      <Chip
                        size="small"
                        label="Esperando recepción"
                        color="info"
                        variant="outlined"
                      />
                    )}
                    {r.pedido_adicional && !modoEntrega && (
                      <Chip
                        size="small"
                        label="Pedido adicional"
                        color="secondary"
                        variant="outlined"
                      />
                    )}
                    {/* IQC: sin columna; solo aviso cuando hay que actuar o no hay config. */}
                    {!modoEntrega &&
                      r.tipo === 'LAB_CLINICO' &&
                      r.iqcStatus === 'falta' && (
                        <Chip
                          size="small"
                          label="Falta IQC"
                          color="warning"
                          variant="outlined"
                        />
                      )}
                    {!modoEntrega &&
                      r.tipo === 'LAB_CLINICO' &&
                      r.iqcStatus === 'sin_config' && (
                        <Chip
                          size="small"
                          label="Sin IQC"
                          color="default"
                          variant="outlined"
                        />
                      )}
                  </Stack>
                  {!modoEntrega &&
                    r.tubos_pendientes_extraccion &&
                    r.tubos_pendientes_extraccion.length > 0 && (
                      <Typography variant="caption" color="warning.main" display="block" sx={{ mt: 0.5 }}>
                        Faltan {r.tubos_pendientes_extraccion.length} tubo(s)
                      </Typography>
                    )}
                </TableCell>
                <TableCell
                  role="cell"
                  align="right"
                  className="acciones-cell"
                  sx={{
                    verticalAlign: 'middle !important',
                    position: 'sticky',
                    right: 0,
                    bgcolor: 'background.paper',
                    width: '1%',
                  }}
                >
                  <Stack
                    direction="row"
                    spacing={0.75}
                    useFlexGap
                    justifyContent="flex-end"
                    alignItems="center"
                    sx={{ flexWrap: 'nowrap' }}
                  >
                    <Button
                      size="small"
                      variant="contained"
                      color="primary"
                      disableElevation
                      sx={{ ...limsActionBtnSx, whiteSpace: 'nowrap' } as SxProps<Theme>}
                      onClick={() => (onAccion ? onAccion(r) : onVer(r))}
                    >
                      {accionLabel}
                    </Button>
                    {onAccion && (
                      <Button
                        size="small"
                        variant="outlined"
                        color="primary"
                        sx={{ ...limsActionBtnSoftSx, whiteSpace: 'nowrap' } as SxProps<Theme>}
                        onClick={() => onVer(r)}
                      >
                        Ver
                      </Button>
                    )}
                    {puedeObraSocial && (
                      <Button
                        size="small"
                        variant="outlined"
                        color="primary"
                        sx={{ ...limsActionBtnSx, whiteSpace: 'nowrap' } as SxProps<Theme>}
                        onClick={() => setObraSocialRow(r)}
                      >
                        Obra social
                      </Button>
                    )}
                  </Stack>
                </TableCell>
              </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  </TableContainer>
  <EstadoObraSocialDialog
    open={!!obraSocialRow}
    numero={obraSocialRow?.numero}
    value={obraSocialRow?.estado_obra_social}
    monto={obraSocialRow?.monto_debe_abonar}
    onClose={() => setObraSocialRow(null)}
    onSave={handleGuardarObraSocial}
  />
  </>
  );
};

export default OrdenesLimsTabla;
