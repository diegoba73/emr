import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Box, Button, CircularProgress, Stack, Typography } from '@mui/material';
import toast from 'react-hot-toast';
import PacienteFormDialog from '../PacienteFormDialog';
import { apiService } from '../../services/api';
import type { Paciente } from '../../types';
import { formatFechaDisplay } from '../../utils/dateFieldFormat';
import { formatPacienteObraSocial } from '../../utils/pacienteFormat';

const SEXO_LABEL: Record<string, string> = { M: 'Masculino', F: 'Femenino', O: 'Otro' };

type Props = {
  pacienteId: number;
  puedeEditar: boolean;
  clinicosSoloLectura?: boolean;
  /** Laboratorio y bioquímico: DNI y email de personas sin cuenta en solo lectura. */
  identidadSinCuentaSoloLectura?: boolean;
  disabled?: boolean;
  /** Ficha releída tras editar; `cambioCobertura` avisa que cambió la obra social. */
  onActualizado: (ficha: Paciente, cambioCobertura: boolean) => void;
  /**
   * true desde que se abre la edición hasta que la orden recibe la ficha releída (también
   * si la relectura falla): mientras tanto la orden no debe emitirse con la cobertura vieja.
   */
  onSincronizacionPendiente?: (pendiente: boolean) => void;
  /**
   * Primera ficha leída sin edición (o su reintento): la orden la compara con la que tenía
   * (p. ej. un `pacienteInicial` desactualizado) y corrige la cobertura si difiere.
   */
  onFichaLeida?: (ficha: Paciente) => void;
};

/** Identifica la cobertura vigente para saber si cambió al editar la ficha. */
export function firmaCobertura(p: Paciente | null | undefined): string {
  return JSON.stringify([
    p?.obra_social || '',
    p?.numero_afiliado || '',
    (p?.afiliaciones || []).map((a) => [a.id, a.obra_social, a.numero_afiliado, a.es_principal]),
  ]);
}

/** Datos de la ficha en la nueva orden, con edición sin salir de la carga. */
const PacienteOrdenResumen: React.FC<Props> = ({
  pacienteId,
  puedeEditar,
  clinicosSoloLectura = false,
  identidadSinCuentaSoloLectura = false,
  disabled = false,
  onActualizado,
  onSincronizacionPendiente,
  onFichaLeida,
}) => {
  const [ficha, setFicha] = useState<Paciente | null>(null);
  const [error, setError] = useState(false);
  const [editando, setEditando] = useState(false);
  /** Relectura tras editar en curso: no reabrir el editor (esa segunda edición se perdía). */
  const [releyendo, setReleyendo] = useState(false);
  // Descarta respuestas de un paciente anterior o de una lectura ya reemplazada.
  const pedido = useRef(0);
  /** Cobertura que tiene la orden; no null = edición sin entregar todavía a la orden. */
  const firmaOrden = useRef<string | null>(null);
  const [pendiente, setPendiente] = useState(false);
  // Las respuestas llegan después del render que las pidió: usar siempre los callbacks vigentes.
  const callbacks = useRef({ onActualizado, onSincronizacionPendiente, onFichaLeida });
  callbacks.current = { onActualizado, onSincronizacionPendiente, onFichaLeida };

  const marcarPendiente = useCallback((firma: string | null) => {
    firmaOrden.current = firma;
    setPendiente(firma !== null);
    callbacks.current.onSincronizacionPendiente?.(firma !== null);
  }, []);

  const leer = useCallback(async (): Promise<Paciente | null> => {
    const n = ++pedido.current;
    setError(false);
    try {
      const p = await apiService.getPaciente(pacienteId);
      if (n !== pedido.current) return null;
      setFicha(p);
      return p;
    } catch {
      if (n === pedido.current) setError(true);
      return null;
    }
  }, [pacienteId]);

  /** Lectura sin edición pendiente: la orden decide si corrige su cobertura inicial. */
  const leerInicial = useCallback(async () => {
    const p = await leer();
    if (p && firmaOrden.current === null) callbacks.current.onFichaLeida?.(p);
  }, [leer]);

  useEffect(() => {
    setFicha(null);
    setEditando(false);
    setReleyendo(false);
    void leerInicial();
    return () => {
      pedido.current += 1;
      // Otro paciente (o se cierra la orden): lo pendiente era del anterior.
      if (firmaOrden.current !== null) marcarPendiente(null);
    };
  }, [leerInicial, marcarPendiente]);

  /** Relee la ficha y recién entonces la entrega a la orden (con su cobertura nueva). */
  const sincronizarOrden = async () => {
    const antes = firmaOrden.current;
    if (antes === null) return;
    setReleyendo(true);
    const lectura = leer();
    // `leer` sube `pedido` al llamarla: esa es la generación de esta relectura.
    const n = pedido.current;
    const p = await lectura;
    // Reemplazada (otro paciente u otra lectura): no tocar `releyendo` de la vigente.
    if (n !== pedido.current) return;
    setReleyendo(false);
    // Falló (queda pendiente, se puede reintentar) o la reemplazó otra lectura/paciente.
    if (!p || firmaOrden.current !== antes) return;
    callbacks.current.onActualizado(p, firmaCobertura(p) !== antes);
    marcarPendiente(null);
  };

  const abrirEdicion = () => {
    if (releyendo) return;
    // Si ya había una relectura pendiente se compara contra lo que tiene la orden.
    if (firmaOrden.current === null) marcarPendiente(firmaCobertura(ficha));
    setEditando(true);
  };

  // También al cancelar: el editor de afiliaciones guarda cada cambio en el momento.
  const cerrarEdicion = () => {
    setEditando(false);
    void sincronizarOrden();
  };

  if (error) {
    return (
      <Alert
        severity="warning"
        sx={{ py: 0.5 }}
        action={
          <Button
            size="small"
            color="inherit"
            onClick={() => void (pendiente ? sincronizarOrden() : leerInicial())}
          >
            Reintentar
          </Button>
        }
      >
        {pendiente
          ? 'No se pudieron releer los datos del paciente después de editarlos. Reintentá antes de emitir la orden, para no usar la cobertura anterior.'
          : 'No se pudieron cargar los datos del paciente. Podés continuar con la orden.'}
      </Alert>
    );
  }
  if (!ficha) return <CircularProgress size={20} aria-label="Cargando datos del paciente" />;

  const edad = ficha.edad != null ? ` (${ficha.edad} años)` : '';
  const datos: Array<[string, string]> = ficha.es_control_ambiental
    ? [['Código interno', ficha.dni]]
    : [
        ['DNI', ficha.dni],
        [
          'Fecha de nacimiento',
          ficha.fecha_nacimiento ? `${formatFechaDisplay(ficha.fecha_nacimiento)}${edad}` : '',
        ],
        ['Sexo', SEXO_LABEL[ficha.sexo || ''] || ''],
        ['Teléfono', ficha.telefono || ''],
        ['Email', ficha.email || ''],
        ['Dirección', ficha.direccion || ''],
        ['Obra social', formatPacienteObraSocial(ficha)],
      ];

  return (
    <Box
      component="section"
      aria-label="Datos del paciente"
      sx={{ border: '1px solid', borderColor: 'divider', borderRadius: 1, p: 1.5 }}
    >
      <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: 1 }}>
        <Typography variant="subtitle2">
          {ficha.es_control_ambiental ? 'Sitio de control ambiental' : 'Datos del paciente'}
        </Typography>
        {puedeEditar && (
          <Button size="small" onClick={abrirEdicion} disabled={disabled || releyendo}>
            Editar datos
          </Button>
        )}
      </Stack>
      <Box
        component="dl"
        sx={{
          m: 0,
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
          gap: 1,
        }}
      >
        {datos.map(([label, valor]) => (
          <Box key={label} sx={{ minWidth: 0 }}>
            <Typography component="dt" variant="caption" color="text.secondary">
              {label}
            </Typography>
            <Typography
              component="dd"
              variant="body2"
              color={valor ? 'text.primary' : 'warning.main'}
              sx={{ m: 0, overflowWrap: 'anywhere' }}
            >
              {valor || 'Sin cargar'}
            </Typography>
          </Box>
        ))}
      </Box>
      {puedeEditar && (
        <PacienteFormDialog
          open={editando}
          mode="edit"
          paciente={ficha}
          clinicosSoloLectura={clinicosSoloLectura}
          identidadSinCuentaSoloLectura={identidadSinCuentaSoloLectura}
          onSaved={() => {
            toast.success('Datos del paciente actualizados');
          }}
          onClose={() => void cerrarEdicion()}
        />
      )}
    </Box>
  );
};

export default PacienteOrdenResumen;
