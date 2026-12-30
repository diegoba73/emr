import React from 'react';
import { Box, MenuItem, TextField, Typography } from '@mui/material';
import ObraSocialSelect from './ObraSocialSelect';

export interface PacienteDemographicsFormValues {
  nombre: string;
  apellido: string;
  dni: string;
  fecha_nacimiento: string;
  sexo: 'M' | 'F' | 'O' | '';
  telefono: string;
  email: string;
  direccion: string;
  obra_social: string;
  numero_afiliado: string;
  plan_obra_social: string;
  estado_civil: string;
  familiar_nombre: string;
  familiar_telefono: string;
  antecedentes_personales: string;
  antecedentes_familiares: string;
  observaciones: string;
}

export const emptyPacienteFormValues = (): PacienteDemographicsFormValues => ({
  nombre: '',
  apellido: '',
  dni: '',
  fecha_nacimiento: '',
  sexo: '',
  telefono: '',
  email: '',
  direccion: '',
  obra_social: '',
  numero_afiliado: '',
  plan_obra_social: '',
  estado_civil: '',
  familiar_nombre: '',
  familiar_telefono: '',
  antecedentes_personales: '',
  antecedentes_familiares: '',
  observaciones: '',
});

export interface PacienteDemographicsFormProps {
  values: PacienteDemographicsFormValues;
  onChange: (patch: Partial<PacienteDemographicsFormValues>) => void;
  dniReadOnly?: boolean;
  requireBirthDate?: boolean;
  /** Obligatoria al crear (nombre/DNI/fecha ya lo son; OS también en alta). */
  requireObraSocial?: boolean;
  /** Si true, no muestra OS/afiliado (se gestionan aparte con multi-afiliación). */
  hideObraSocial?: boolean;
  /** Ficha de control ambiental (UCO 4 / BOX): admite números y no exige DNI real. */
  controlAmbiental?: boolean;
  /** Antecedentes y observaciones visibles pero no editables (laboratorio y bioquímico). */
  clinicosSoloLectura?: boolean;
  /**
   * DNI y email visibles pero no editables: laboratorio y bioquímico sobre una persona sin
   * cuenta del portal (el autovínculo usa esos datos).
   */
  identidadSoloLectura?: boolean;
}

const AYUDA_IDENTIDAD_SOLO_LECTURA = 'Sin cuenta del portal: lo cambia secretaría o administración';

/** Sección visual del formulario (solo presentación; el orden de campos no cambia). */
const FormSection: React.FC<{ titulo: string; children: React.ReactNode }> = ({ titulo, children }) => (
  <Box component="fieldset" sx={{ border: 0, p: 0, m: 0, minWidth: 0 }}>
    <Typography
      component="legend"
      sx={{
        p: 0,
        mb: 1.25,
        fontSize: '0.75rem',
        fontWeight: 600,
        letterSpacing: '0.04em',
        textTransform: 'uppercase',
        color: 'text.secondary',
      }}
    >
      {titulo}
    </Typography>
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>{children}</Box>
  </Box>
);

const PacienteDemographicsForm: React.FC<PacienteDemographicsFormProps> = ({
  values,
  onChange,
  dniReadOnly = false,
  requireBirthDate = false,
  requireObraSocial = false,
  hideObraSocial = false,
  controlAmbiental = false,
  clinicosSoloLectura = false,
  identidadSoloLectura = false,
}) => (
  <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5, mt: 1 }}>
    <FormSection titulo="Identificación">
      {/* `required` agrega el asterisco; el label no lo repite. */}
      <TextField
        label={controlAmbiental ? 'Nombre del lugar' : 'Nombre'}
        value={values.nombre}
        onChange={(e) => onChange({ nombre: e.target.value })}
        required
        helperText={controlAmbiental ? 'Ej. UCO 4' : undefined}
        sx={{ flex: '1 1 200px' }}
      />
      <TextField
        label={controlAmbiental ? 'Detalle' : 'Apellido'}
        value={values.apellido}
        onChange={(e) => onChange({ apellido: e.target.value })}
        required={!controlAmbiental}
        helperText={controlAmbiental ? 'Ej. BOX (opcional)' : undefined}
        sx={{ flex: '1 1 200px' }}
      />
      <TextField
        label={controlAmbiental ? 'Código interno' : 'DNI'}
        value={values.dni}
        onChange={(e) => onChange({ dni: e.target.value })}
        required={!controlAmbiental}
        disabled={dniReadOnly || identidadSoloLectura}
        helperText={
          dniReadOnly
            ? 'El DNI no se modifica desde aquí'
            : identidadSoloLectura
              ? AYUDA_IDENTIDAD_SOLO_LECTURA
            : controlAmbiental
              ? 'Opcional: si lo dejás vacío se genera AMB-000001'
              : undefined
        }
        sx={{ flex: '1 1 150px' }}
      />
      {!controlAmbiental && (
        <>
          <TextField
            label="Fecha de Nacimiento"
            required={requireBirthDate}
            helperText={requireBirthDate ? 'Obligatoria para crear el paciente' : undefined}
            type="date"
            value={values.fecha_nacimiento}
            onChange={(e) => onChange({ fecha_nacimiento: e.target.value })}
            InputLabelProps={{ shrink: true }}
            sx={{ flex: '1 1 180px' }}
          />
          <TextField
            select
            label="Sexo"
            value={values.sexo}
            onChange={(e) => onChange({ sexo: e.target.value as 'M' | 'F' | 'O' | '' })}
            sx={{ flex: '1 1 150px' }}
          >
            <MenuItem value="">Seleccionar</MenuItem>
            <MenuItem value="M">Masculino</MenuItem>
            <MenuItem value="F">Femenino</MenuItem>
            <MenuItem value="O">Otro</MenuItem>
          </TextField>
        </>
      )}
    </FormSection>

    {!controlAmbiental && (
      <>
        <FormSection titulo="Contacto">
          <TextField
            label="Teléfono"
            value={values.telefono}
            onChange={(e) => onChange({ telefono: e.target.value })}
            sx={{ flex: '1 1 180px' }}
          />
          <TextField
            label="Email"
            type="email"
            value={values.email}
            onChange={(e) => onChange({ email: e.target.value })}
            disabled={identidadSoloLectura}
            helperText={identidadSoloLectura ? AYUDA_IDENTIDAD_SOLO_LECTURA : undefined}
            sx={{ flex: '1 1 260px' }}
          />
          <TextField
            label="Dirección"
            value={values.direccion}
            onChange={(e) => onChange({ direccion: e.target.value })}
            fullWidth
          />
        </FormSection>

        {!hideObraSocial && (
          <FormSection titulo="Cobertura">
            <Box sx={{ flex: '1 1 260px' }}>
              <ObraSocialSelect
                value={values.obra_social}
                onChange={(codigo) => onChange({ obra_social: codigo })}
                required={requireObraSocial}
                helperText={
                  requireObraSocial ? 'Obligatoria para crear el paciente' : undefined
                }
              />
            </Box>
            <TextField
              label="N° Afiliado"
              value={values.numero_afiliado}
              onChange={(e) => onChange({ numero_afiliado: e.target.value })}
              sx={{ flex: '1 1 180px' }}
            />
            <TextField
              label="Plan"
              value={values.plan_obra_social}
              onChange={(e) => onChange({ plan_obra_social: e.target.value })}
              sx={{ flex: '1 1 160px' }}
              helperText={
                values.obra_social && values.obra_social !== 'PARTICULAR'
                  ? 'Requerido para reservar desde la app'
                  : undefined
              }
            />
          </FormSection>
        )}

        <FormSection titulo="Datos complementarios">
          <TextField
            label="Estado civil"
            value={values.estado_civil}
            onChange={(e) => onChange({ estado_civil: e.target.value })}
            sx={{ flex: '1 1 180px' }}
          />
          <TextField
            label="Nombre del familiar / contacto"
            value={values.familiar_nombre}
            onChange={(e) => onChange({ familiar_nombre: e.target.value })}
            sx={{ flex: '1 1 240px' }}
          />
          <TextField
            label="Teléfono del familiar / contacto"
            value={values.familiar_telefono}
            onChange={(e) => onChange({ familiar_telefono: e.target.value })}
            sx={{ flex: '1 1 240px' }}
          />
        </FormSection>

        <FormSection titulo="Antecedentes y observaciones">
          <TextField
            label="Antecedentes personales"
            value={values.antecedentes_personales}
            onChange={(e) => onChange({ antecedentes_personales: e.target.value })}
            disabled={clinicosSoloLectura}
            fullWidth
            multiline
            minRows={2}
          />
          <TextField
            label="Antecedentes familiares"
            value={values.antecedentes_familiares}
            onChange={(e) => onChange({ antecedentes_familiares: e.target.value })}
            disabled={clinicosSoloLectura}
            fullWidth
            multiline
            minRows={2}
          />
        </FormSection>
      </>
    )}

    <TextField
      label="Observaciones"
      value={values.observaciones}
      onChange={(e) => onChange({ observaciones: e.target.value })}
      disabled={clinicosSoloLectura}
      fullWidth
      multiline
      minRows={2}
    />
  </Box>
);

export default PacienteDemographicsForm;
