/** TURNOS-M09d — garantías cobradas sin resolver, incluidos turnos ya cancelados. */
import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Typography,
} from '@mui/material';
import {
  devolverGarantiaCaja,
  listarGarantiasPendientes,
  type GarantiaPendiente,
} from '../../services/cajaApi';
import { getSafeApiErrorMessage } from '../../utils/apiError';
import { pesos } from './CajaTurnoDialog';

const GarantiasPendientesDialog: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [filas, setFilas] = useState<GarantiaPendiente[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const cargar = useCallback(async () => {
    try {
      setFilas(await listarGarantiasPendientes());
    } catch (e) {
      setError(getSafeApiErrorMessage(e, 'No se pudieron cargar las garantías.'));
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const devolver = async (turnoId: number) => {
    setBusy(true);
    setError(null);
    try {
      await devolverGarantiaCaja(turnoId);
      await cargar();
    } catch (e) {
      setError(getSafeApiErrorMessage(e, 'No se pudo registrar la devolución.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onClose={busy ? undefined : onClose} fullWidth maxWidth="sm">
      <DialogTitle>Garantías pendientes</DialogTitle>
      <DialogContent dividers>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}
        {filas === null && !error && <CircularProgress size={28} />}
        {filas?.length === 0 && <Typography>No hay garantías pendientes.</Typography>}
        {filas?.map((g) => (
          <Box
            key={g.turno_id}
            sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, py: 1 }}
          >
            <Box>
              <Typography fontWeight={600}>{g.paciente_nombre}</Typography>
              <Typography variant="body2">
                {new Date(g.inicio).toLocaleString('es-AR', {
                  dateStyle: 'short',
                  timeStyle: 'short',
                  hourCycle: 'h23',
                })}{' '}
                · {g.medico_nombre} · {pesos(g.importe)}
              </Typography>
            </Box>
            {g.puede_devolver ? (
              <Button
                size="small"
                variant="outlined"
                disabled={busy}
                onClick={() => void devolver(g.turno_id)}
              >
                Registrar devolución
              </Button>
            ) : (
              <Typography variant="caption" color="text.secondary">
                A la espera del turno
              </Typography>
            )}
          </Box>
        ))}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cerrar
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default GarantiasPendientesDialog;
