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
  disabled?: boolean;
  /** Ficha releída tras editar; `cambioCobertura` avisa que cambió la obra social. */
  onActualizado: (ficha: Paciente, cambioCobertura: boolean) => void;
};

/** Identifica la cobertura vigente para saber si cambió al editar la ficha. */
function firmaCobertura(p: Paciente | null): string {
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
  disabled = false,
  onActualizado,
}) => {
  const [ficha, setFicha] = useState<Paciente | null>(null);
  const [error, setError] = useState(false);
  const [editando, setEditando] = useState(false);
  // Descarta respuestas de un paciente anterior o de una lectura ya reemplazada.
  const pedido = useRef(0);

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

  useEffect(() => {
    setFicha(null);
    setEditando(false);
    void leer();
    return () => {
      pedido.current += 1;
    };
  }, [leer]);

  // También al cancelar: el editor de afiliaciones guarda cada cambio en el momento.
  const cerrarEdicion = async () => {
    const antes = firmaCobertura(ficha);
    setEditando(false);
    const p = await leer();
    if (p) onActualizado(p, firmaCobertura(p) !== antes);
  };

  if (error) {
    return (
      <Alert
        severity="warning"
        sx={{ py: 0.5 }}
        action={
          <Button size="small" color="inherit" onClick={() => void leer()}>
            Reintentar
          </Button>
        }
      >
        No se pudieron cargar los datos del paciente. Podés continuar con la orden.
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
          <Button size="small" onClick={() => setEditando(true)} disabled={disabled}>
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
