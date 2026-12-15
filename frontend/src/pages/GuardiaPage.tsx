import React, { useMemo, useState } from 'react';
import {
  Box,
  Paper,
  Typography,
  Button,
  Table,
  TableContainer,
  TableHead,
  TableRow,
  TableCell,
  TableBody,
  Chip,
  IconButton,
  Tooltip,
  CircularProgress,
  Stack,
} from '@mui/material';
import {
  Add,
  Refresh,
  Visibility,
  LocalHospital,
  TransferWithinAStation,
  CheckCircleOutline,
} from '@mui/icons-material';
import { useNavigate } from 'react-router-dom';
import toast from 'react-hot-toast';
import { useData } from '../contexts/DataContext';
import { AtencionFilters, useAtencionesQuery } from '../modules/atenciones/hooks';
import { Atencion } from '../types';
import GuardiaAtencionDialog, {
  GuardiaDialogMode,
} from '../modules/guardia/components/GuardiaAtencionDialog';
import { canOperateAtenciones } from '../utils/permissions';
import { apiService } from '../services/api';
import { formatFechaHoraDisplay } from '../utils/dateFieldFormat';
import PageHeader from '../components/common/PageHeader';
import { emptyStateMessageSx, emptyStateSx, tableSurfaceSx } from '../components/common/pageLayoutSx';
import { confirmar } from '../components/common/ConfirmDialog';

const formatDateTime = (value?: string | null) => {
  if (!value) return '—';
  return formatFechaHoraDisplay(value);
};

const GuardiaPage: React.FC = () => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  const [filters] = useState<AtencionFilters>({
    contexto_atencion: 'GUARDIA',
  });
  const { data, isLoading, isFetching, refetch } = useAtencionesQuery(filters);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogMode, setDialogMode] = useState<GuardiaDialogMode>('create');
  const [dialogAtencionId, setDialogAtencionId] = useState<number | null>(null);
  const [closingId, setClosingId] = useState<number | null>(null);

  const canOperate = canOperateAtenciones(currentUser);
  /** Guardia compartida: cualquier médico/secre/admin puede editar, cerrar o derivar. */
  const canMutateAtencion = (_atencion: Atencion) => canOperate;
  const atenciones = useMemo(() => data?.results ?? [], [data?.results]);

  const openDialog = (mode: GuardiaDialogMode, atencionId?: number) => {
    setDialogMode(mode);
    setDialogAtencionId(atencionId ?? null);
    setDialogOpen(true);
  };

  const derivarInternacion = (atencion: Atencion) => {
    const pacienteId =
      typeof atencion.paciente === 'object' ? atencion.paciente.id : atencion.paciente_id;
    navigate('/internacion', {
      state: {
        derivarDesdeAtencionId: atencion.id,
        pacienteId,
        motivoIngreso: atencion.observaciones_generales ?? '',
      },
    });
  };

  const cerrarAtencion = async (atencion: Atencion) => {
    if (
      !(await confirmar('¿Cerrar esta atención de guardia? Los pedidos de laboratorio y estudios siguen su curso.', { confirmarLabel: 'Cerrar atención' }))
    ) {
      return;
    }
    setClosingId(atencion.id);
    try {
      await apiService.closeAtencion(atencion.id);
      toast.success('Atención cerrada.');
      await refetch();
    } catch (err: unknown) {
      const ax = err as { response?: { data?: { error?: string; detail?: string } } };
      toast.error(
        ax.response?.data?.error ||
          ax.response?.data?.detail ||
          'No se pudo cerrar la atención.'
      );
    } finally {
      setClosingId(null);
    }
  };

  return (
    <Box data-demo="page-guardia">
      <PageHeader
        titulo={
          <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 1 }}>
            <LocalHospital color="error" aria-hidden sx={{ fontSize: 26 }} />
            Guardia cardiológica
          </Box>
        }
        contexto="Con los resultados, cerrá la atención o derivá a internación. Los pedidos pendientes se siguen marcando en esta lista."
        acciones={
          <>
            {canOperate && (
              <Button
                variant="contained"
                color="error"
                startIcon={<Add />}
                onClick={() => openDialog('create')}
              >
                Nueva atención
              </Button>
            )}
            <Tooltip title="Actualizar">
              <span>
                <IconButton
                  onClick={() => refetch()}
                  disabled={isFetching}
                  aria-label="Actualizar"
                  sx={{ border: 1, borderColor: 'divider' }}
                >
                  <Refresh />
                </IconButton>
              </span>
            </Tooltip>
          </>
        }
      />

      <Paper variant="outlined" sx={tableSurfaceSx}>
          {isLoading ? (
            <Box display="flex" justifyContent="center" py={4}>
              <CircularProgress />
            </Box>
          ) : (
            <TableContainer>
            <Table size="small" sx={{ minWidth: 860 }}>
              <TableHead>
                <TableRow>
                  <TableCell>Fecha</TableCell>
                  <TableCell>Paciente</TableCell>
                  <TableCell>Médico</TableCell>
                  <TableCell>Motivo</TableCell>
                  <TableCell>Estado</TableCell>
                  <TableCell>Pedidos</TableCell>
                  <TableCell align="right">Acciones</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {atenciones.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={7} align="center" sx={emptyStateSx}>
                      <Typography variant="body2" color="text.secondary" sx={emptyStateMessageSx}>
                        No hay atenciones de guardia registradas.
                      </Typography>
                    </TableCell>
                  </TableRow>
                ) : (
                  atenciones.map((atencion: Atencion) => {
                    const labPend = atencion.pedidos_lab_pendientes ?? 0;
                    const estPend = atencion.pedidos_estudios_pendientes ?? 0;
                    const sinPendientes = labPend === 0 && estPend === 0;
                    return (
                      <TableRow key={atencion.id} hover>
                        <TableCell>{formatDateTime(atencion.fecha_admision)}</TableCell>
                        <TableCell>
                          {atencion.paciente
                            ? `${atencion.paciente.apellido}, ${atencion.paciente.nombre}`
                            : '—'}
                        </TableCell>
                        <TableCell>
                          {atencion.medico_principal
                            ? `Dr. ${atencion.medico_principal.apellido}, ${atencion.medico_principal.nombre}`
                            : '—'}
                        </TableCell>
                        <TableCell sx={{ maxWidth: 220 }}>
                          <Typography
                            variant="body2"
                            noWrap
                            title={atencion.observaciones_generales ?? ''}
                          >
                            {atencion.observaciones_generales || '—'}
                          </Typography>
                        </TableCell>
                        <TableCell>
                          <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
                            <Chip
                              label={atencion.estado_clinico || 'ABIERTA'}
                              size="small"
                              color={
                                atencion.estado_clinico === 'FINALIZADA' ? 'success' : 'warning'
                              }
                            />
                            {atencion.derivada_a_internacion || atencion.internacion_id ? (
                              <Chip label="Derivada" size="small" variant="outlined" color="info" />
                            ) : null}
                          </Stack>
                        </TableCell>
                        <TableCell>
                          <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
                            {labPend > 0 && (
                              <Chip
                                size="small"
                                color="warning"
                                variant="outlined"
                                label={`Lab: ${labPend}`}
                              />
                            )}
                            {estPend > 0 && (
                              <Chip
                                size="small"
                                color="warning"
                                variant="outlined"
                                label={`Estudios: ${estPend}`}
                              />
                            )}
                            {sinPendientes && (
                              <Chip
                                size="small"
                                color="success"
                                variant="outlined"
                                label="Pedidos OK"
                              />
                            )}
                          </Stack>
                        </TableCell>
                        <TableCell align="right">
                          <Tooltip title="Ver detalle">
                            <IconButton size="small" onClick={() => openDialog('view', atencion.id)}>
                              <Visibility fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          {canMutateAtencion(atencion) && atencion.estado_clinico === 'ABIERTA' && (
                            <Tooltip title="Cerrar atención">
                              <span>
                                <IconButton
                                  size="small"
                                  disabled={closingId === atencion.id}
                                  onClick={() => void cerrarAtencion(atencion)}
                                >
                                  {closingId === atencion.id ? (
                                    <CircularProgress size={16} />
                                  ) : (
                                    <CheckCircleOutline fontSize="small" />
                                  )}
                                </IconButton>
                              </span>
                            </Tooltip>
                          )}
                          {canMutateAtencion(atencion) &&
                            atencion.estado_clinico === 'ABIERTA' &&
                            !atencion.internacion_id &&
                            !atencion.derivada_a_internacion && (
                            <Tooltip title="Derivar a internación">
                              <IconButton size="small" onClick={() => derivarInternacion(atencion)}>
                                <TransferWithinAStation fontSize="small" />
                              </IconButton>
                            </Tooltip>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })
                )}
              </TableBody>
            </Table>
            </TableContainer>
          )}
      </Paper>

      <GuardiaAtencionDialog
        open={dialogOpen}
        mode={dialogMode}
        atencionId={dialogAtencionId}
        onClose={() => setDialogOpen(false)}
        onSaved={() => {
          void refetch();
        }}
      />
    </Box>
  );
};

export default GuardiaPage;
