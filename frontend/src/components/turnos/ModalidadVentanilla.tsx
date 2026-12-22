import React from 'react';
import { Box, FormControl, FormHelperText, InputLabel, MenuItem, Select, TextField } from '@mui/material';
import type { Paciente } from '../../types';
import { TURNO_ORIGEN_OPTIONS, labelTurnoOrigen, type TurnoOrigen } from '../../utils/turnoOrigen';

/**
 * M08 — Ventanilla: canal logístico del Turno (`origen_turno` / `origen`) y cobertura
 * (`modalidad_cobertura`). No confundir con el origen clínico del estudio (INTERNO/EXTERNO)
 * ni con el estado del turno. Nunca registra ni simula pagos.
 */
export type ModalidadCobertura = 'PARTICULAR' | 'OBRA_SOCIAL';

export const MODALIDAD_COBERTURA_OPTIONS: Array<{ value: ModalidadCobertura; label: string }> = [
  { value: 'OBRA_SOCIAL', label: 'Obra social' },
  { value: 'PARTICULAR', label: 'Particular' },
];

export function labelModalidadCobertura(m?: string | null): string {
  return MODALIDAD_COBERTURA_OPTIONS.find((o) => o.value === m)?.label || 'Sin indicar';
}

/**
 * Origen por defecto de un ALTA NUEVA hecha por personal en el escritorio: PRESENCIAL.
 * El paciente (portal) conserva SISTEMA. Ediciones e históricos nunca usan este default.
 */
export function origenAltaPorDefecto(rol?: string | null): TurnoOrigen {
  return (rol || '').toUpperCase() === 'PACIENTE' ? 'SISTEMA' : 'PRESENCIAL';
}

/** Código de cobertura normalizado (mayúsculas, sin acentos ni espacios extremos). */
export function normalizarCodigoCobertura(v?: string | null): string {
  return (v || '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .trim()
    .replace(/\s+/g, '_')
    .toUpperCase();
}

/** PARTICULAR es una fila real del catálogo que representa «sin cobertura». */
function esCodigoSinCobertura(codigo: string): boolean {
  return codigo === 'PARTICULAR';
}

export type EstadoCoberturaFicha = 'REAL' | 'SIN_COBERTURA' | 'DESCONOCIDA';

/**
 * Cobertura según la ficha: solo cuenta una obra social real y activa (nunca PARTICULAR,
 * aunque tenga id de catálogo, ni afiliaciones inactivas). Con datos ausentes o
 * ambiguos (id sin código) → DESCONOCIDA: el personal debe elegir.
 */
export function estadoCoberturaFicha(p?: Paciente | null): EstadoCoberturaFicha {
  if (!p) return 'DESCONOCIDA';
  const afiliaciones = Array.isArray(p.afiliaciones) ? p.afiliaciones : null;
  if (afiliaciones && afiliaciones.length > 0) {
    let ambigua = false;
    for (const a of afiliaciones) {
      if (!a || a.activo === false) continue;
      const codigo = normalizarCodigoCobertura(a.obra_social || a.obra_social_nombre);
      if (codigo) {
        if (!esCodigoSinCobertura(codigo)) return 'REAL';
      } else if (a.obra_social_id) {
        ambigua = true;
      }
    }
    return ambigua ? 'DESCONOCIDA' : 'SIN_COBERTURA';
  }
  const codigo = normalizarCodigoCobertura(p.obra_social || p.obra_social_nombre);
  if (codigo) return esCodigoSinCobertura(codigo) ? 'SIN_COBERTURA' : 'REAL';
  if (p.obra_social_id) return 'DESCONOCIDA';
  // Ficha sin ningún dato de cobertura cargado (ni el campo): no suponer nada.
  if (p.obra_social === undefined && p.obra_social_nombre === undefined && !afiliaciones) {
    return 'DESCONOCIDA';
  }
  return 'SIN_COBERTURA';
}

/**
 * Sugerencia inicial (editable, se pueden elegir ambas): obra social real y activa →
 * OBRA_SOCIAL; ficha sin cobertura (o PARTICULAR) → PARTICULAR; datos insuficientes → ''
 * (el formulario exige una elección explícita antes de crear el turno).
 */
export function modalidadSugerida(p?: Paciente | null): ModalidadCobertura | '' {
  if (!p) return '';
  const estado = estadoCoberturaFicha(p);
  if (estado === 'REAL') return 'OBRA_SOCIAL';
  if (estado === 'SIN_COBERTURA') return 'PARTICULAR';
  return '';
}

export function esModalidadValida(m: unknown): m is ModalidadCobertura {
  return m === 'PARTICULAR' || m === 'OBRA_SOCIAL';
}

export const MENSAJE_MODALIDAD_REQUERIDA =
  'Elegí la cobertura del turno (particular u obra social).';

/**
 * Elección manual de cobertura atada al paciente para el que se hizo: si se cambia de
 * paciente con el formulario abierto, vuelve a regir la sugerencia del nuevo paciente.
 */
export interface EleccionModalidad {
  pacienteId: number | null;
  valor: ModalidadCobertura | '';
}

export function modalidadEfectiva(
  paciente: Paciente | null | undefined,
  eleccion: EleccionModalidad | null
): ModalidadCobertura | '' {
  const pid = paciente?.id ?? null;
  if (eleccion && eleccion.pacienteId === pid) return eleccion.valor;
  return modalidadSugerida(paciente);
}

export interface ModalidadVentanillaProps {
  origen: TurnoOrigen;
  onOrigenChange?: (o: TurnoOrigen) => void;
  modalidad: ModalidadCobertura | '';
  onModalidadChange?: (m: ModalidadCobertura | '') => void;
  disabled?: boolean;
  /** Reasignación/edición: se muestran los valores del turno real, sin poder cambiarlos. */
  soloLectura?: boolean;
  /** false: solo el canal (p. ej. rol paciente, sin cambios en su pantalla). */
  mostrarModalidad?: boolean;
  /** Prefijo para ids/testids (varias instancias en una pantalla). */
  idPrefix?: string;
  /** Falta una elección válida (alta presencial de consulta/estudio). */
  error?: boolean;
}

const ModalidadVentanilla: React.FC<ModalidadVentanillaProps> = ({
  origen,
  onOrigenChange,
  modalidad,
  onModalidadChange,
  disabled = false,
  soloLectura = false,
  mostrarModalidad = true,
  idPrefix = 'ventanilla',
  error = false,
}) => {
  if (soloLectura) {
    return (
      <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }} data-testid={`${idPrefix}-solo-lectura`}>
        <TextField
          label="Canal del turno (origen de la reserva)"
          value={labelTurnoOrigen(origen)}
          InputProps={{ readOnly: true }}
          sx={{ flex: '1 1 200px' }}
          helperText="Se conserva el del turno original."
        />
        <TextField
          label="Cobertura del turno"
          value={labelModalidadCobertura(modalidad)}
          InputProps={{ readOnly: true }}
          sx={{ flex: '1 1 200px' }}
          helperText="Se conserva la del turno original."
        />
      </Box>
    );
  }
  const origenLabelId = `${idPrefix}-origen-label`;
  const modalidadLabelId = `${idPrefix}-modalidad-label`;
  return (
    <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
      <FormControl fullWidth sx={{ flex: '1 1 200px' }} disabled={disabled}>
        <InputLabel id={origenLabelId}>Origen de la reserva</InputLabel>
        <Select
          labelId={origenLabelId}
          label="Origen de la reserva"
          value={origen}
          onChange={(e) => onOrigenChange?.(e.target.value as TurnoOrigen)}
          inputProps={{ 'data-testid': `${idPrefix}-origen` }}
        >
          {TURNO_ORIGEN_OPTIONS.map((o) => (
            <MenuItem key={o.value} value={o.value}>
              {o.label}
            </MenuItem>
          ))}
        </Select>
        <FormHelperText>
          {origen === 'PRESENCIAL'
            ? 'En ventanilla: el turno queda Reservado hasta que el paciente confirme el día anterior.'
            : 'Canal por el que se pidió el turno.'}
        </FormHelperText>
      </FormControl>
      {mostrarModalidad && (
      <FormControl fullWidth sx={{ flex: '1 1 200px' }} disabled={disabled} error={error && !modalidad}>
        <InputLabel id={modalidadLabelId}>Cobertura del turno</InputLabel>
        <Select
          labelId={modalidadLabelId}
          label="Cobertura del turno"
          value={modalidad}
          onChange={(e) => onModalidadChange?.(e.target.value as ModalidadCobertura | '')}
          inputProps={{ 'data-testid': `${idPrefix}-modalidad` }}
        >
          {MODALIDAD_COBERTURA_OPTIONS.map((o) => (
            <MenuItem key={o.value} value={o.value}>
              {o.label}
            </MenuItem>
          ))}
        </Select>
        <FormHelperText>
          {modalidad === 'PARTICULAR'
            ? 'Particular en ventanilla: el cobro se gestiona en recepción (no cuenta como pago online).'
            : modalidad === 'OBRA_SOCIAL'
              ? 'Particular u obra social.'
              : 'Elegí particular u obra social (la ficha no alcanza para sugerirla).'}
        </FormHelperText>
      </FormControl>
      )}
    </Box>
  );
};

export default ModalidadVentanilla;
