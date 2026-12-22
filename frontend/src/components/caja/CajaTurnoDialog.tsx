/**
 * TURNOS-M09d — caja presencial de un turno. La pantalla no calcula ni autoriza nada:
 * muestra lo que informa el servidor y registra dinero ya recibido o entregado.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
  Typography,
} from '@mui/material';
import {
  abrirCajaTurno,
  cobrarCaja,
  cobrarGarantiaCaja,
  devolverGarantiaCaja,
  fijarValorCaja,
  getCajaTurno,
  type CajaResumen,
} from '../../services/cajaApi';
import { getSafeApiErrorMessage } from '../../utils/apiError';

const CONCEPTO: Record<string, string> = {
  SENA: 'Seña',
  SALDO: 'Saldo',
  TOTAL: 'Pago total',
  GARANTIA: 'Garantía',
};

export const pesos = (v: string | null) =>
  v === null ? '—' : `$ ${Number(v).toLocaleString('es-AR', { minimumFractionDigits: 2 })}`;

/** Acepta coma decimal; el servidor valida el importe. */
const normalizar = (v: string) => v.trim().replace(',', '.');

export const nuevaClave = () =>
  `WEB-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

interface Props {
  turnoId: number;
  paciente: string;
  onClose: () => void;
}

const CajaTurnoDialog: React.FC<Props> = ({ turnoId, paciente, onClose }) => {
  const [data, setData] = useState<CajaResumen | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [valor, setValor] = useState('');
  const [importe, setImporte] = useState('');
  // Misma operación reintentada = misma clave: nunca se cobra dos veces.
  const clave = useRef<{ operacion: string; valor: string } | null>(null);
  const enCurso = useRef(false);

  const claveDe = (operacion: string) => {
    if (clave.current?.operacion !== operacion) {
      clave.current = { operacion, valor: nuevaClave() };
    }
    return clave.current.valor;
  };

  const ejecutar = useCallback(async (accion: () => Promise<CajaResumen>, ok?: string) => {
    if (enCurso.current) return;
    enCurso.current = true;
    setBusy(true);
    setError(null);
    setAviso(null);
    try {
      setData(await accion());
      clave.current = null;
      setImporte('');
      if (ok) setAviso(ok);
    } catch (e) {
      setError(getSafeApiErrorMessage(e, 'No se pudo registrar la operación de caja.'));
    } finally {
      enCurso.current = false;
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void ejecutar(() => getCajaTurno(turnoId));
  }, [ejecutar, turnoId]);

  const particular = data?.modalidad === 'PARTICULAR';
  const saldoPendiente = data?.saldo != null && Number(data.saldo) > 0;
  const garantia = data?.garantia;

  return (
    <Dialog open onClose={busy ? undefined : onClose} fullWidth maxWidth="xs">
      <DialogTitle>Caja — {paciente}</DialogTitle>
      <DialogContent dividers>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}
        {aviso && (
          <Alert severity="success" sx={{ mb: 2 }}>
            {aviso}
          </Alert>
        )}
        {!data && busy && <CircularProgress size={28} />}
        {data && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <Typography variant="body2" color="text.secondary">
              {data.tipo_prestacion === 'ESTUDIO' ? 'Estudio' : 'Consulta'} ·{' '}
              {particular ? 'Particular' : 'Obra social'} · {data.sede}
            </Typography>

            {particular && data.importe_total === null && (
              <Box>
                <TextField
                  label="Valor de la prestación"
                  value={valor}
                  onChange={(e) => setValor(e.target.value)}
                  inputProps={{ inputMode: 'decimal' }}
                  size="small"
                  fullWidth
                  helperText="Se fija una sola vez y no se puede cambiar."
                />
                <Button
                  sx={{ mt: 1 }}
                  variant="contained"
                  disabled={busy || !valor.trim()}
                  onClick={() => void ejecutar(() => fijarValorCaja(turnoId, normalizar(valor)))}
                >
                  Fijar valor
                </Button>
              </Box>
            )}

            {particular && data.importe_total !== null && (
              <Box>
                <Typography>Valor: {pesos(data.importe_total)}</Typography>
                <Typography>Cobrado: {pesos(data.cobrado)}</Typography>
                <Typography fontWeight={600}>Saldo: {pesos(data.saldo)}</Typography>
              </Box>
            )}

            {particular && saldoPendiente && (
              <Box>
                <TextField
                  label="Importe recibido en efectivo"
                  value={importe}
                  onChange={(e) => setImporte(e.target.value)}
                  inputProps={{ inputMode: 'decimal' }}
                  size="small"
                  fullWidth
                />
                <Button
                  sx={{ mt: 1 }}
                  variant="contained"
                  disabled={busy || !importe.trim()}
                  onClick={() => {
                    const monto = normalizar(importe);
                    void ejecutar(
                      () => cobrarCaja(turnoId, monto, claveDe(`cobro:${monto}`)),
                      'Cobro registrado.'
                    );
                  }}
                >
                  Registrar cobro
                </Button>
              </Box>
            )}

            {!particular && !data.cuenta_abierta && (
              <Button
                variant="outlined"
                disabled={busy}
                onClick={() => void ejecutar(() => abrirCajaTurno(turnoId))}
              >
                Consultar garantía
              </Button>
            )}

            {!particular && data.cuenta_abierta && (
              <Box>
                {(!garantia?.estado || garantia.estado === 'NO_APLICA') && (
                  <Typography>Esta prestación no lleva garantía.</Typography>
                )}
                {garantia?.estado === 'ACORDADA' && (
                  <Button
                    variant="contained"
                    disabled={busy}
                    onClick={() =>
                      void ejecutar(
                        () => cobrarGarantiaCaja(turnoId, claveDe('garantia')),
                        'Garantía registrada.'
                      )
                    }
                  >
                    Cobrar garantía {pesos(garantia.importe)}
                  </Button>
                )}
                {garantia?.estado === 'PENDIENTE_RESOLUCION' && (
                  <>
                    <Typography sx={{ mb: 1 }}>
                      Garantía cobrada: {pesos(garantia.importe)}
                    </Typography>
                    <Button
                      variant="outlined"
                      disabled={busy}
                      onClick={() =>
                        void ejecutar(async () => {
                          await devolverGarantiaCaja(turnoId);
                          return getCajaTurno(turnoId);
                        }, 'Devolución registrada.')
                      }
                    >
                      Registrar devolución entregada
                    </Button>
                  </>
                )}
                {garantia?.estado === 'DEVUELTA' && (
                  <Typography>Garantía devuelta: {pesos(garantia.importe)}</Typography>
                )}
                {garantia?.estado === 'PERDIDA' && (
                  <Typography>Garantía perdida por ausencia: {pesos(garantia.importe)}</Typography>
                )}
              </Box>
            )}

            {data.cobros.length > 0 && (
              <Box>
                <Typography variant="subtitle2">Movimientos</Typography>
                {data.cobros.map((c) => (
                  <Typography key={c.id} variant="body2">
                    {c.fecha.split('-').reverse().join('/')} · {CONCEPTO[c.concepto] || c.concepto} ·{' '}
                    {pesos(c.importe)}
                  </Typography>
                ))}
              </Box>
            )}
          </Box>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>
          Cerrar
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default CajaTurnoDialog;
