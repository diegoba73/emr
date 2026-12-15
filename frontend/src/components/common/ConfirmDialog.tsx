import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
} from '@mui/material';

export interface ConfirmarOpciones {
  titulo?: string;
  confirmarLabel?: string;
  cancelarLabel?: string;
  /** Acción destructiva: botón rojo y foco inicial en «Cancelar». */
  peligro?: boolean;
}

interface Pedido extends ConfirmarOpciones {
  mensaje: string;
  soloAviso: boolean;
  resolver: (ok: boolean) => void;
}

/** Lo registra `ConfirmDialogHost` (montado una sola vez en App). */
let encolar: ((pedido: Pedido) => void) | null = null;

/**
 * Reemplazo de `window.confirm` con el estilo de la app.
 * Resuelve `true` solo si la persona confirma; Escape y «Cancelar» dan `false`; el clic afuera no responde.
 * Sin host montado (tests aislados) usa el diálogo nativo: nunca confirma por su cuenta.
 */
export function confirmar(mensaje: string, opciones: ConfirmarOpciones = {}): Promise<boolean> {
  const destino = encolar;
  if (!destino) return Promise.resolve(Boolean(window.confirm(mensaje)));
  return new Promise((resolver) =>
    destino({ ...opciones, mensaje, soloAviso: false, resolver })
  );
}

/** Aviso que hay que leer antes de seguir (reemplazo de `window.alert`). */
export function avisar(mensaje: string, titulo = 'Aviso'): Promise<void> {
  const destino = encolar;
  if (!destino) {
    window.alert(mensaje);
    return Promise.resolve();
  }
  return new Promise((resolver) =>
    destino({ mensaje, titulo, soloAviso: true, resolver: () => resolver() })
  );
}

export const ConfirmDialogHost: React.FC = () => {
  const [cola, setCola] = useState<Pedido[]>([]);
  // Conserva el texto mientras el diálogo termina de cerrarse.
  const [ultimo, setUltimo] = useState<Pedido | null>(null);
  const pendientes = useRef<Pedido[]>([]);
  const actual = cola[0] ?? null;

  useEffect(() => {
    const agregar = (pedido: Pedido) => {
      pendientes.current = [...pendientes.current, pedido];
      setCola(pendientes.current);
    };
    encolar = agregar;
    return () => {
      if (encolar === agregar) encolar = null;
      pendientes.current.forEach((p) => p.resolver(false));
      pendientes.current = [];
    };
  }, []);

  useEffect(() => {
    if (actual) setUltimo(actual);
  }, [actual]);

  const responder = useCallback((ok: boolean) => {
    const [primero, ...resto] = pendientes.current;
    if (!primero) return;
    pendientes.current = resto;
    setCola(resto);
    primero.resolver(ok);
  }, []);

  const visto = actual ?? ultimo;
  const peligro = Boolean(visto?.peligro);

  return (
    <Dialog
      open={Boolean(actual)}
      onClose={(_ev, motivo) => {
        // Como el diálogo nativo: un clic afuera no responde por la persona.
        if (motivo !== 'backdropClick') responder(false);
      }}
      maxWidth="xs"
      fullWidth
      aria-labelledby="confirm-dialog-titulo"
      aria-describedby="confirm-dialog-mensaje"
      // Enter sostenido desde la pantalla de atrás no debe aceptar sin leer.
      onKeyDown={(ev) => {
        if (ev.key === 'Enter' && ev.repeat) ev.preventDefault();
      }}
    >
      <DialogTitle id="confirm-dialog-titulo">{visto?.titulo ?? 'Confirmar'}</DialogTitle>
      <DialogContent>
        <DialogContentText
          id="confirm-dialog-mensaje"
          sx={{ whiteSpace: 'pre-line', color: 'text.primary', overflowWrap: 'anywhere' }}
        >
          {visto?.mensaje}
        </DialogContentText>
      </DialogContent>
      <DialogActions>
        {!visto?.soloAviso && (
          <Button color="inherit" autoFocus={peligro} onClick={() => responder(false)}>
            {visto?.cancelarLabel ?? 'Cancelar'}
          </Button>
        )}
        <Button
          variant="contained"
          color={peligro ? 'error' : 'primary'}
          autoFocus={!peligro}
          onClick={() => responder(true)}
        >
          {visto?.confirmarLabel ?? (visto?.soloAviso ? 'Entendido' : 'Confirmar')}
        </Button>
      </DialogActions>
    </Dialog>
  );
};
