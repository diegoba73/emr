import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  IconButton,
  Stack,
  Typography,
  useMediaQuery,
} from '@mui/material';
import { useTheme } from '@mui/material/styles';
import { Close } from '@mui/icons-material';
import { pacientesService } from '../services/pacientes';
import type { Paciente } from '../types';
import {
  convertirControlAmbiental,
  createPaciente,
  getCandidatosDuplicadoPaciente,
  updatePaciente,
  type PacienteDuplicadoCandidato,
} from '../services/apiService';
import { getSafeApiErrorMessage } from '../utils/apiError';
import PacienteDemographicsForm, {
  emptyPacienteFormValues,
  type PacienteDemographicsFormValues,
} from './PacienteDemographicsForm';
import PacienteAfiliacionesEditor from './PacienteAfiliacionesEditor';

function pacienteToFormValues(p: Paciente): PacienteDemographicsFormValues {
  const fecha = p.fecha_nacimiento;
  return {
    nombre: p.nombre || '',
    apellido: p.apellido || '',
    dni: p.dni || '',
    fecha_nacimiento: fecha ? String(fecha).slice(0, 10) : '',
    sexo: (p.sexo as 'M' | 'F' | 'O') || '',
    telefono: p.telefono || '',
    email: p.email || '',
    direccion: p.direccion || '',
    obra_social: p.obra_social || '',
    numero_afiliado: p.numero_afiliado || '',
    plan_obra_social: p.plan_obra_social || '',
    estado_civil: p.estado_civil || '',
    familiar_nombre: p.familiar_nombre || '',
    familiar_telefono: p.familiar_telefono || '',
    antecedentes_personales: p.antecedentes_personales || '',
    antecedentes_familiares: p.antecedentes_familiares || '',
    observaciones: p.observaciones || '',
  };
}

function formToPayload(values: PacienteDemographicsFormValues, esSitio: boolean): Record<string, string | null> {
  const upper = (s: string) => s.trim().toUpperCase();
  const comunes = {
    nombre: upper(values.nombre),
    apellido: upper(values.apellido),
    dni: values.dni.trim(),
    observaciones: values.observaciones.trim(),
  };
  // Omitir los datos personales conserva los de fichas anteriores y permite el alta sin cobertura.
  if (esSitio) return comunes;
  return {
    ...comunes,
    fecha_nacimiento: values.fecha_nacimiento || null,
    sexo: values.sexo || '',
    telefono: values.telefono.trim(),
    email: values.email.trim(),
    direccion: upper(values.direccion),
    obra_social: upper(values.obra_social),
    numero_afiliado: upper(values.numero_afiliado),
    plan_obra_social: upper(values.plan_obra_social),
    estado_civil: values.estado_civil.trim(),
    familiar_nombre: values.familiar_nombre.trim(),
    familiar_telefono: values.familiar_telefono.trim(),
    antecedentes_personales: values.antecedentes_personales.trim(),
    antecedentes_familiares: values.antecedentes_familiares.trim(),
  };
}

function labelCandidato(p: Paciente): string {
  const nombre = `${p.apellido || ''} ${p.nombre || ''}`.trim() || `Paciente #${p.id}`;
  const dni = p.dni ? `DNI ${p.dni}` : 'sin DNI';
  const fnac = p.fecha_nacimiento ? String(p.fecha_nacimiento).slice(0, 10) : 'sin fecha';
  return `${nombre} — ${dni} — ${fnac} (ID ${p.id})`;
}

export interface PacienteFormDialogProps {
  open: boolean;
  mode: 'create' | 'edit';
  paciente?: Paciente | null;
  puedeConvertir?: boolean;
  /** Muestra antecedentes y observaciones sin permitir editarlos ni enviarlos. */
  clinicosSoloLectura?: boolean;
  /**
   * Edición limitada (laboratorio y bioquímico): en personas sin cuenta del portal, DNI y
   * email quedan visibles pero no se editan ni se envían. Se decide con la ficha completa.
   */
  identidadSinCuentaSoloLectura?: boolean;
  onClose: () => void;
  /** Tras guardar: recibe la ficha creada/editada (útil para seleccionarla en agenda). */
  onSaved: (paciente?: Paciente) => void | Promise<void>;
  /** Si hay duplicado y el usuario elige la ficha existente. */
  onUseExisting?: (paciente: Paciente) => void;
  /** Prefill al abrir en modo create (p. ej. DNI buscado en el calendario). */
  initialValues?: Partial<PacienteDemographicsFormValues>;
}

const PacienteFormDialog: React.FC<PacienteFormDialogProps> = ({
  open,
  mode,
  paciente,
  puedeConvertir = false,
  clinicosSoloLectura = false,
  identidadSinCuentaSoloLectura = false,
  onClose,
  onSaved,
  onUseExisting,
  initialValues,
}) => {
  const [values, setValues] = useState<PacienteDemographicsFormValues>(emptyPacienteFormValues());
  const theme = useTheme();
  // Teléfono: diálogo a pantalla completa con acciones fijas abajo (siempre visibles).
  const isPhone = useMediaQuery(theme.breakpoints.down('sm'));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [detailsReady, setDetailsReady] = useState(false);
  const [dupLoading, setDupLoading] = useState(false);
  const [candidatos, setCandidatos] = useState<PacienteDuplicadoCandidato[]>([]);
  const [bloqueaAlta, setBloqueaAlta] = useState(false);
  const [confirmDistinct, setConfirmDistinct] = useState(false);
  // Control ambiental (UCO 4 / BOX): se elige al crear; en edición viene de la ficha.
  const [esControlAmbiental, setEsControlAmbiental] = useState(false);
  const [confirmarConversion, setConfirmarConversion] = useState(false);
  const [edicionPendiente, setEdicionPendiente] = useState(false);
  // Sin dato (ficha aún no leída) se asume sin cuenta: es el caso restringido.
  const [tieneCuentaPortal, setTieneCuentaPortal] = useState(false);
  // Mutación/recarga de afiliaciones en curso: no guardar ni cerrar hasta que termine.
  const [afiliacionesOcupado, setAfiliacionesOcupado] = useState(false);
  // Falló la recarga tras una mutación: obra_social/afiliado/plan del form pueden ser viejos.
  const [coberturaDesincronizada, setCoberturaDesincronizada] = useState(false);
  const ocupado = saving || afiliacionesOcupado;
  const identidadBloqueada =
    mode === 'edit' && identidadSinCuentaSoloLectura && !esControlAmbiental && !tieneCuentaPortal;
  const mostrarConversion = mode === 'edit' && puedeConvertir && !esControlAmbiental && detailsReady && !loadingDetails;
  const convirtiendo = mostrarConversion && confirmarConversion;

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError('');
    setCandidatos([]);
    setBloqueaAlta(false);
    setConfirmDistinct(false);
    setConfirmarConversion(false);
    setEdicionPendiente(false);
    setTieneCuentaPortal(false);
    setAfiliacionesOcupado(false);
    setCoberturaDesincronizada(false);
    setDetailsReady(mode === 'create');
    setEsControlAmbiental(Boolean(mode === 'edit' && paciente?.es_control_ambiental));
    setValues({
      ...emptyPacienteFormValues(),
      ...(mode === 'create' && initialValues ? initialValues : {}),
    });
    setLoadingDetails(mode === 'edit');
    if (mode === 'edit' && paciente) {
      // El listado usa un serializer reducido: leer la ficha evita borrar datos omitidos.
      pacientesService.getById(paciente.id).then((full) => {
        if (cancelled) return;
        setValues(pacienteToFormValues(full));
        setEsControlAmbiental(Boolean(full.es_control_ambiental));
        setTieneCuentaPortal(full.user != null);
        setDetailsReady(true);
      }).catch((e: unknown) => {
        if (!cancelled) setError(getSafeApiErrorMessage(e, 'No se pudo cargar la ficha completa. Cerrá y volvé a intentar.'));
      }).finally(() => { if (!cancelled) setLoadingDetails(false); });
    }
    return () => { cancelled = true; };
    // initialValues solo se aplica al abrir (evita resetear el form al tipear).
    // eslint-disable-next-line react-hooks/exhaustive-deps -- open/mode/paciente.id
  }, [open, mode, paciente?.id]);

  useEffect(() => {
    if (!open || mode !== 'create') return;

    const dni = values.dni.trim();
    const nombre = values.nombre.trim();
    const apellido = values.apellido.trim();
    const fecha_nacimiento = values.fecha_nacimiento.trim();
    const canCheckDni = dni.length >= 3;
    const canCheckIdentidad = !esControlAmbiental && Boolean(nombre && apellido && fecha_nacimiento);
    if (!canCheckDni && !canCheckIdentidad) {
      setCandidatos([]);
      setBloqueaAlta(false);
      setConfirmDistinct(false);
      setDupLoading(false);
      return;
    }

    let cancelled = false;
    const timer = window.setTimeout(() => {
      setDupLoading(true);
      void getCandidatosDuplicadoPaciente({
        ...(canCheckDni ? { dni } : {}),
        ...(canCheckIdentidad ? { nombre, apellido, fecha_nacimiento } : {}),
      })
        .then((res) => {
          if (cancelled) return;
          setCandidatos(res.resultados || []);
          setBloqueaAlta(Boolean(res.bloquea_alta));
          setConfirmDistinct(false);
        })
        .catch(() => {
          if (cancelled) return;
          // No bloquear el alta si falla el chequeo preventivo; el POST sigue validando DNI.
          setCandidatos([]);
          setBloqueaAlta(false);
        })
        .finally(() => {
          if (!cancelled) setDupLoading(false);
        });
    }, 400);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [
    open,
    mode,
    values.dni,
    values.nombre,
    values.apellido,
    values.fecha_nacimiento,
    esControlAmbiental,
  ]);

  const handlePrincipalChange = useCallback(
    (obra_social: string, numero_afiliado: string, plan?: string) => {
      setValues((prev) => ({
        ...prev,
        obra_social,
        numero_afiliado,
        plan_obra_social: plan ?? prev.plan_obra_social,
      }));
    },
    []
  );

  const hasIdentidadOnly = useMemo(
    () => !bloqueaAlta && candidatos.some((c) => c.match === 'identidad'),
    [bloqueaAlta, candidatos],
  );

  const createBlocked = mode === 'create' && (bloqueaAlta || (hasIdentidadOnly && !confirmDistinct));

  const handleUseExisting = (p: Paciente) => {
    if (onUseExisting) {
      onUseExisting(p);
    }
    onClose();
  };

  const handleSave = async () => {
    if (!detailsReady || loadingDetails || saving || afiliacionesOcupado) return;
    setError('');
    if (convirtiendo && paciente && !edicionPendiente) {
      setSaving(true);
      try {
        const sitio = await convertirControlAmbiental(paciente.id);
        await onSaved(sitio);
        onClose();
      } catch (e: unknown) {
        setError(getSafeApiErrorMessage(e, 'No se pudo convertir la ficha en sitio de control ambiental.'));
      } finally {
        setSaving(false);
      }
      return;
    }
    if (esControlAmbiental) {
      if (!values.nombre.trim()) {
        setError('El nombre del lugar es obligatorio (ej. UCO 4)');
        return;
      }
    } else if (mode === 'create' && !values.fecha_nacimiento) {
      setError('La fecha de nacimiento es obligatoria para crear el paciente');
      return;
    } else if (!values.nombre.trim() || !values.apellido.trim() || !values.dni.trim()) {
      setError('Nombre, apellido y DNI son obligatorios');
      return;
    }
    if (mode === 'create' && !esControlAmbiental && !values.obra_social.trim()) {
      setError('La obra social es obligatoria para crear el paciente');
      return;
    }
    if (createBlocked) {
      setError(
        bloqueaAlta
          ? 'Ya existe un paciente con este DNI. Usá la ficha existente.'
          : 'Hay posibles duplicados. Confirmá que es otra persona o usá la ficha existente.',
      );
      return;
    }
    setSaving(true);
    try {
      const payload: Record<string, string | boolean | null> = formToPayload(values, esControlAmbiental);
      if (mode === 'create' && esControlAmbiental) {
        payload.es_control_ambiental = true;
      }
      if (clinicosSoloLectura) {
        delete payload.antecedentes_personales;
        delete payload.antecedentes_familiares;
        delete payload.observaciones;
      }
      if (identidadBloqueada) {
        // Omitirlos conserva los guardados (el backend responde 403 si cambian).
        delete payload.dni;
        delete payload.email;
      }
      if (mode === 'edit' && coberturaDesincronizada) {
        // Las afiliaciones ya cambiaron en el servidor y no se pudieron releer: reenviar
        // estos campos pisaría la cobertura nueva con la vieja.
        delete payload.obra_social;
        delete payload.numero_afiliado;
        delete payload.plan_obra_social;
      }
      let saved: Paciente | undefined;
      if (mode === 'create') {
        saved = await createPaciente(payload as Partial<Paciente>);
      } else if (paciente) {
        saved = await updatePaciente(paciente.id, payload as Partial<Paciente>);
      }
      await onSaved(saved);
      onClose();
    } catch (e: unknown) {
      setError(getSafeApiErrorMessage(e, mode === 'create' ? 'Error al crear el paciente' : 'Error al guardar los cambios'));
    } finally {
      setSaving(false);
    }
  };

  const title = esControlAmbiental
    ? mode === 'create' ? 'Nuevo control ambiental' : 'Editar control ambiental'
    : mode === 'create' ? 'Nuevo Paciente' : 'Editar Paciente';

  return (
    <Dialog
      open={open}
      onClose={ocupado ? undefined : onClose}
      maxWidth="md"
      fullWidth
      fullScreen={isPhone}
      scroll="paper"
      aria-labelledby="paciente-form-dialog-title"
    >
      <DialogTitle id="paciente-form-dialog-title" component="div" sx={{ borderBottom: 1, borderColor: 'divider' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
          <Typography component="h2" sx={{ fontSize: '1.125rem', fontWeight: 600 }}>
            {convirtiendo ? 'Convertir en sitio de control ambiental' : title}
          </Typography>
          <IconButton onClick={onClose} disabled={ocupado} aria-label="Cerrar" sx={{ color: 'text.secondary' }}>
            <Close />
          </IconButton>
        </Box>
      </DialogTitle>
      <DialogContent sx={{ pt: '16px !important' }}>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}
        {mode === 'create' && candidatos.length > 0 && (
          <Alert
            severity={bloqueaAlta ? 'error' : 'warning'}
            sx={{ mb: 2 }}
          >
            <Typography variant="subtitle2" sx={{ mb: 1 }}>
              {bloqueaAlta
                ? 'Ya existe un paciente con este DNI. No se puede crear otra ficha.'
                : 'Posible duplicado: mismo nombre, apellido y fecha de nacimiento.'}
            </Typography>
            <Stack spacing={1}>
              {candidatos.map(({ match, paciente: p }) => (
                <Box
                  key={p.id}
                  sx={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    gap: 1,
                    alignItems: 'center',
                    justifyContent: 'space-between',
                  }}
                >
                  <Typography variant="body2">
                    {labelCandidato(p)}
                    {match === 'dni' ? ' · DNI coincidente' : ' · Identidad coincidente'}
                  </Typography>
                  <Button size="small" variant="outlined" onClick={() => handleUseExisting(p)} disabled={saving}>
                    Usar esta ficha
                  </Button>
                </Box>
              ))}
            </Stack>
            {hasIdentidadOnly && (
              <FormControlLabel
                sx={{ mt: 1 }}
                control={
                  <Checkbox
                    checked={confirmDistinct}
                    onChange={(e) => setConfirmDistinct(e.target.checked)}
                  />
                }
                label="Confirmo que es otra persona (no es un duplicado)"
              />
            )}
          </Alert>
        )}
        {mode === 'create' && dupLoading && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
            Buscando posibles duplicados…
          </Typography>
        )}
        {mode === 'edit' && paciente && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {paciente.nombre} {paciente.apellido} — ID {paciente.id}
          </Typography>
        )}
        {loadingDetails && <CircularProgress aria-label="Cargando ficha" size={24} />}
        {convirtiendo && (
          <Alert severity="warning">
            Confirmá que esta ficha corresponde a un lugar de toma de muestras.
            Se conservarán el código, los datos y las órdenes existentes.
            No podrás deshacer la conversión desde esta pantalla.
          </Alert>
        )}
        {detailsReady && !convirtiendo && (
          <>
            {mostrarConversion && (
              <Box sx={{ mb: 1 }}>
                <Button
                  variant="outlined"
                  disabled={ocupado || edicionPendiente}
                  onClick={() => {
                    setError('');
                    setConfirmarConversion(true);
                  }}
                >
                  Convertir en sitio de control ambiental
                </Button>
                {edicionPendiente && (
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                    Guardá o descartá los cambios antes de convertir la ficha.
                  </Typography>
                )}
              </Box>
            )}
            {mode === 'create' && (
              <FormControlLabel
                sx={{ mb: 1 }}
                control={
                  <Checkbox
                    checked={esControlAmbiental}
                    disabled={saving}
                    onChange={(e) => {
                      setError('');
                      setEsControlAmbiental(e.target.checked);
                    }}
                  />
                }
                label="Agregar Sitio de toma de muestra Ambiental (ej. UCO 4 / BOX)"
              />
            )}
            {mode === 'edit' && esControlAmbiental && (
              <Alert severity="info" sx={{ mb: 1 }}>
                Esta ficha corresponde a un sitio de control ambiental.
              </Alert>
            )}
            <PacienteDemographicsForm
              values={values}
              onChange={(patch) => {
                setEdicionPendiente(true);
                setValues((prev) => ({ ...prev, ...patch }));
              }}
              requireBirthDate={mode === 'create' && !esControlAmbiental}
              requireObraSocial={mode === 'create' && !esControlAmbiental}
              hideObraSocial={mode === 'edit'}
              controlAmbiental={esControlAmbiental}
              clinicosSoloLectura={clinicosSoloLectura}
              identidadSoloLectura={identidadBloqueada}
            />
            {mode === 'edit' && paciente && !esControlAmbiental && (
              <PacienteAfiliacionesEditor
                pacienteId={paciente.id}
                obraSocialForm={values.obra_social}
                numeroAfiliadoForm={values.numero_afiliado}
                onPrincipalChange={handlePrincipalChange}
                disabled={saving}
                onOcupadoChange={setAfiliacionesOcupado}
                onCoberturaDesincronizada={setCoberturaDesincronizada}
              />
            )}
            {mode === 'edit' && coberturaDesincronizada && (
              <Alert severity="warning" sx={{ mt: 1 }}>
                No se pudieron releer las afiliaciones. Al guardar no se modificará la obra social;
                cerrá y volvé a abrir la ficha para verla actualizada.
              </Alert>
            )}
          </>
        )}
      </DialogContent>
      <DialogActions
        sx={{
          borderTop: 1,
          borderColor: 'divider',
          flexWrap: 'wrap',
          '& > .MuiButton-root': { flex: { xs: '1 1 140px', sm: '0 0 auto' } },
        }}
      >
        <Button
          onClick={convirtiendo ? () => { setError(''); setConfirmarConversion(false); } : onClose}
          disabled={ocupado}
          variant="outlined"
        >
          {convirtiendo ? 'Volver' : 'Cancelar'}
        </Button>
        <Button
          variant="contained"
          disabled={ocupado || loadingDetails || !detailsReady || createBlocked || dupLoading}
          onClick={handleSave}
        >
          {convirtiendo ? (saving ? 'Convirtiendo…' : 'Confirmar conversión') : saving
            ? 'Guardando…'
            : mode === 'create'
              ? esControlAmbiental ? 'Crear control ambiental' : 'Crear Paciente'
              : 'Guardar Cambios'}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default PacienteFormDialog;
