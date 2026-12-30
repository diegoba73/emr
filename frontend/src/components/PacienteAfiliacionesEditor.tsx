import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  IconButton,
  Stack,
  TextField,
  Typography,
} from '@mui/material';
import { DeleteOutline, Star, StarBorder } from '@mui/icons-material';
import type { PacienteAfiliacion } from '../types';
import {
  createPacienteAfiliacion,
  deletePacienteAfiliacion,
  listPacienteAfiliaciones,
  updatePacienteAfiliacion,
} from '../services/pacienteAfiliaciones';
import { getSafeApiErrorMessage } from '../utils/apiError';
import ObraSocialSelect from './ObraSocialSelect';

type Props = {
  pacienteId: number;
  /** Campos legacy del form (espejo de la principal); se sincronizan al cambiar. */
  obraSocialForm: string;
  numeroAfiliadoForm: string;
  onPrincipalChange: (obra_social: string, numero_afiliado: string, plan?: string) => void;
  disabled?: boolean;
  /**
   * true mientras hay una mutación de afiliación o su recarga en curso: la ficha no debe
   * guardarse ni cerrarse (la relectura de la orden llegaría antes que el cambio).
   */
  onOcupadoChange?: (ocupado: boolean) => void;
  /**
   * true si, tras una mutación, la recarga falló: los campos legacy de cobertura del
   * formulario pueden ser viejos y no deben reenviarse al guardar la ficha.
   */
  onCoberturaDesincronizada?: (desincronizada: boolean) => void;
};

const PacienteAfiliacionesEditor: React.FC<Props> = ({
  pacienteId,
  obraSocialForm,
  numeroAfiliadoForm,
  onPrincipalChange,
  disabled = false,
  onOcupadoChange,
  onCoberturaDesincronizada,
}) => {
  const [items, setItems] = useState<PacienteAfiliacion[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [nuevaOs, setNuevaOs] = useState('');
  const [nuevaAfil, setNuevaAfil] = useState('');
  const [nuevaPlan, setNuevaPlan] = useState('');
  const [saving, setSaving] = useState(false);
  // Respuestas de otra ficha (o de una recarga reemplazada) no se aplican. La generación
  // sube en cada cambio de ficha y al desmontar (también A→B→A y StrictMode): lo pendiente
  // de una generación vieja no toca estado ni callbacks.
  const generacion = useRef(0);
  const recargaN = useRef(0);
  const callbacks = useRef({ onPrincipalChange, onOcupadoChange, onCoberturaDesincronizada });
  callbacks.current = { onPrincipalChange, onOcupadoChange, onCoberturaDesincronizada };

  const ocupado = saving || loading;
  useEffect(() => {
    callbacks.current.onOcupadoChange?.(ocupado);
  }, [ocupado]);
  useEffect(
    () => () => {
      callbacks.current.onOcupadoChange?.(false);
    },
    []
  );

  /** true si se aplicó; false si falló o quedó obsoleta (otra ficha / otra recarga). */
  const reload = useCallback(async (): Promise<boolean> => {
    const g = generacion.current;
    const n = ++recargaN.current;
    const vigente = () => g === generacion.current && n === recargaN.current;
    setLoading(true);
    setError('');
    try {
      const data = await listPacienteAfiliaciones(pacienteId);
      if (!vigente()) return false;
      setItems(data);
      const principal = data.find((a) => a.es_principal) || data[0];
      if (principal) {
        callbacks.current.onPrincipalChange(
          principal.obra_social || '',
          principal.numero_afiliado || '',
          principal.plan || ''
        );
      } else {
        callbacks.current.onPrincipalChange('', '', '');
      }
      return true;
    } catch (e) {
      if (vigente()) setError(getSafeApiErrorMessage(e, 'No se pudieron cargar las afiliaciones.'));
      return false;
    } finally {
      if (vigente()) setLoading(false);
    }
  }, [pacienteId]);

  useEffect(() => {
    // Cambio de ficha: lo pendiente de la anterior ya no aplica.
    setSaving(false);
    callbacks.current.onCoberturaDesincronizada?.(false);
    void reload();
    return () => {
      // Otra ficha o desmontaje: invalida lecturas y mutaciones en curso.
      generacion.current += 1;
    };
  }, [reload]);

  /** Mutación + recarga; si la recarga falla, la cobertura del form queda desincronizada. */
  const mutar = async (accion: () => Promise<unknown>, mensajeError: string, alTerminar?: () => void) => {
    const g = generacion.current;
    const vigente = () => g === generacion.current;
    setSaving(true);
    setError('');
    try {
      await accion();
      if (!vigente()) return;
      alTerminar?.();
      const ok = await reload();
      if (vigente()) callbacks.current.onCoberturaDesincronizada?.(!ok);
    } catch (e) {
      if (vigente()) setError(getSafeApiErrorMessage(e, mensajeError));
    } finally {
      if (vigente()) setSaving(false);
    }
  };

  const handleAdd = async () => {
    const os = nuevaOs.trim();
    if (!os) {
      setError('Indicá la obra social.');
      return;
    }
    await mutar(
      () =>
        createPacienteAfiliacion(pacienteId, {
          obra_social: os,
          numero_afiliado: nuevaAfil.trim(),
          plan: nuevaPlan.trim(),
          es_principal: items.length === 0,
        }),
      'No se pudo agregar la afiliación.',
      () => {
        setNuevaOs('');
        setNuevaAfil('');
        setNuevaPlan('');
      }
    );
  };

  const handlePrincipal = (afil: PacienteAfiliacion) =>
    mutar(
      () => updatePacienteAfiliacion(pacienteId, afil.id, { es_principal: true }),
      'No se pudo marcar como principal.'
    );

  const handleDelete = (afil: PacienteAfiliacion) =>
    mutar(() => deletePacienteAfiliacion(pacienteId, afil.id), 'No se pudo quitar la afiliación.');

  return (
    <Box sx={{ width: '100%', mt: 1 }}>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>
        Obras sociales
      </Typography>
      {loading ? (
        <CircularProgress size={22} />
      ) : (
        <Stack spacing={1}>
          {items.map((a) => (
            <Stack
              key={a.id}
              direction="row"
              spacing={1}
              alignItems="center"
              sx={{
                border: '1px solid',
                borderColor: 'divider',
                borderRadius: 1,
                px: 1,
                py: 0.75,
              }}
            >
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="body2" noWrap>
                  <strong>{a.obra_social}</strong>
                  {a.numero_afiliado ? ` · ${a.numero_afiliado}` : ''}
                  {a.plan ? ` · plan ${a.plan}` : ''}
                </Typography>
              </Box>
              {a.es_principal ? (
                <Chip size="small" label="Principal" color="primary" />
              ) : (
                <IconButton
                  size="small"
                  title="Marcar principal"
                  disabled={disabled || ocupado}
                  onClick={() => void handlePrincipal(a)}
                >
                  <StarBorder fontSize="small" />
                </IconButton>
              )}
              {a.es_principal && <Star fontSize="small" color="primary" />}
              <IconButton
                size="small"
                title="Quitar"
                disabled={disabled || ocupado}
                onClick={() => void handleDelete(a)}
              >
                <DeleteOutline fontSize="small" />
              </IconButton>
            </Stack>
          ))}
          {items.length === 0 && (
            <Typography variant="caption" color="text.secondary">
              Sin afiliaciones. Podés cargar la principal abajo o agregar varias.
              {obraSocialForm.trim()
                ? ` (Formulario: ${obraSocialForm}${
                    numeroAfiliadoForm.trim() ? ` · ${numeroAfiliadoForm}` : ''
                  })`
                : ''}
            </Typography>
          )}
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems="flex-start">
            <Box sx={{ flex: 2, minWidth: 160 }}>
              <ObraSocialSelect
                size="small"
                label="Nueva obra social"
                value={nuevaOs}
                onChange={setNuevaOs}
                disabled={disabled || ocupado}
              />
            </Box>
            <TextField
              size="small"
              label="N° afiliado"
              value={nuevaAfil}
              onChange={(e) => setNuevaAfil(e.target.value)}
              disabled={disabled || ocupado}
              sx={{ flex: 1, minWidth: 120 }}
            />
            <TextField
              size="small"
              label="Plan"
              value={nuevaPlan}
              onChange={(e) => setNuevaPlan(e.target.value)}
              disabled={disabled || ocupado}
              sx={{ flex: 1, minWidth: 100 }}
            />
            <Button
              variant="outlined"
              size="small"
              onClick={() => void handleAdd()}
              disabled={disabled || ocupado || !nuevaOs.trim()}
              sx={{ whiteSpace: 'nowrap' }}
            >
              Agregar
            </Button>
          </Stack>
          {error && (
            <Typography variant="caption" color="error">
              {error}
            </Typography>
          )}
        </Stack>
      )}
    </Box>
  );
};

export default PacienteAfiliacionesEditor;
