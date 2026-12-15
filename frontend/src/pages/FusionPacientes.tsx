import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import { SwapHoriz as SwapIcon } from '@mui/icons-material';
import type { Paciente } from '../types';
import PageHeader from '../components/common/PageHeader';
import { apiService } from '../services/api';
import {
  bloqueosDeError,
  ejecutarFusion,
  getGruposSospechosos,
  previsualizarFusion,
  type PrevisualizacionFusion,
  type ResultadoFusion,
} from '../services/pacienteFusion';

const ETIQUETA_CAMPO: Record<string, string> = {
  nombre: 'Nombre',
  apellido: 'Apellido',
  fecha_nacimiento: 'Fecha de nacimiento',
  sexo: 'Sexo',
  estado_civil: 'Estado civil',
  telefono: 'Teléfono',
  email: 'Email',
  direccion: 'Dirección',
  obra_social: 'Obra social',
  numero_afiliado: 'N° de afiliado',
  plan_obra_social: 'Plan',
  familiar_nombre: 'Familiar',
  familiar_telefono: 'Teléfono del familiar',
  observaciones: 'Observaciones',
  antecedentes_personales: 'Antecedentes personales',
  antecedentes_familiares: 'Antecedentes familiares',
};

function formatFecha(iso?: string | null): string {
  if (!iso) return '—';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

function obraSocial(p: Paciente): string {
  return p.obra_social_nombre || p.obra_social || '—';
}

const FILAS_COMPARACION: Array<{ label: string; valor: (p: Paciente) => string }> = [
  { label: 'DNI', valor: (p) => p.dni || '—' },
  { label: 'Apellido', valor: (p) => p.apellido || '—' },
  { label: 'Nombre', valor: (p) => p.nombre || '—' },
  { label: 'Fecha de nacimiento', valor: (p) => formatFecha(p.fecha_nacimiento) },
  { label: 'Sexo', valor: (p) => p.sexo || '—' },
  { label: 'Teléfono', valor: (p) => p.telefono || '—' },
  { label: 'Email', valor: (p) => p.email || '—' },
  { label: 'Obra social', valor: obraSocial },
  { label: 'N° de afiliado', valor: (p) => p.numero_afiliado || '—' },
];

function etiquetaPaciente(p: Paciente): string {
  const nombre = [p.apellido, p.nombre].filter(Boolean).join(', ');
  return `${nombre || 'Sin nombre'} · DNI ${p.dni} · #${p.id}`;
}

const SelectorPaciente: React.FC<{
  label: string;
  value: Paciente | null;
  onChange: (p: Paciente | null) => void;
}> = ({ label, value, onChange }) => {
  const [input, setInput] = useState('');
  const [opciones, setOpciones] = useState<Paciente[]>([]);
  const [cargando, setCargando] = useState(false);

  useEffect(() => {
    const q = input.trim();
    if (q.length < 2) {
      setOpciones([]);
      return;
    }
    let cancelado = false;
    setCargando(true);
    const t = setTimeout(() => {
      apiService
        .buscarPacientes(q)
        .then((res) => {
          if (!cancelado) setOpciones(res);
        })
        .catch(() => {
          if (!cancelado) setOpciones([]);
        })
        .finally(() => {
          if (!cancelado) setCargando(false);
        });
    }, 300);
    return () => {
      cancelado = true;
      clearTimeout(t);
    };
  }, [input]);

  return (
    <Autocomplete
      sx={{ flex: 1, minWidth: 260 }}
      value={value}
      options={value && !opciones.some((o) => o.id === value.id) ? [value, ...opciones] : opciones}
      getOptionLabel={etiquetaPaciente}
      isOptionEqualToValue={(a, b) => a.id === b.id}
      filterOptions={(x) => x}
      loading={cargando}
      onChange={(_, p) => onChange(p)}
      onInputChange={(_, v, reason) => {
        // Solo buscar cuando se escribe; elegir una opción no dispara otra búsqueda.
        setInput(reason === 'input' ? v : '');
      }}
      noOptionsText={input.trim().length < 2 ? 'Escribí DNI o apellido' : 'Sin resultados'}
      renderInput={(params) => <TextField {...params} label={label} size="small" />}
    />
  );
};

const FusionPacientes: React.FC = () => {
  const [grupos, setGrupos] = useState<Paciente[][]>([]);
  const [cargandoGrupos, setCargandoGrupos] = useState(false);
  const [errorGrupos, setErrorGrupos] = useState('');

  const [conservar, setConservar] = useState<Paciente | null>(null);
  const [duplicado, setDuplicado] = useState<Paciente | null>(null);
  const [preview, setPreview] = useState<PrevisualizacionFusion | null>(null);
  const [cargandoPreview, setCargandoPreview] = useState(false);
  const [errorPreview, setErrorPreview] = useState('');

  const [completarDatos, setCompletarDatos] = useState(true);
  const [usarDniDuplicado, setUsarDniDuplicado] = useState(false);
  const [dialogoAbierto, setDialogoAbierto] = useState(false);
  const [dniConfirmacion, setDniConfirmacion] = useState('');
  const [ejecutando, setEjecutando] = useState(false);
  const [errorEjecucion, setErrorEjecucion] = useState<string[]>([]);
  const [resultado, setResultado] = useState<ResultadoFusion | null>(null);

  const cargarGrupos = useCallback(() => {
    setCargandoGrupos(true);
    setErrorGrupos('');
    getGruposSospechosos()
      .then(setGrupos)
      .catch(() => setErrorGrupos('No se pudo cargar la lista de posibles duplicados.'))
      .finally(() => setCargandoGrupos(false));
  }, []);

  useEffect(() => {
    cargarGrupos();
  }, [cargarGrupos]);

  useEffect(() => {
    setPreview(null);
    setErrorPreview('');
    setUsarDniDuplicado(false);
    if (!conservar || !duplicado) return;
    if (conservar.id === duplicado.id) {
      setErrorPreview('Elegí dos fichas distintas.');
      return;
    }
    let cancelado = false;
    setCargandoPreview(true);
    previsualizarFusion(conservar.id, duplicado.id)
      .then((p) => {
        if (!cancelado) setPreview(p);
      })
      .catch(() => {
        if (!cancelado) setErrorPreview('No se pudo calcular la fusión de estas fichas.');
      })
      .finally(() => {
        if (!cancelado) setCargandoPreview(false);
      });
    return () => {
      cancelado = true;
    };
  }, [conservar, duplicado]);

  const totalAMover = useMemo(
    () => (preview?.registros ?? []).reduce((acc, r) => acc + r.duplicado, 0),
    [preview]
  );

  const intercambiar = () => {
    setConservar(duplicado);
    setDuplicado(conservar);
  };

  const elegirDesdeGrupo = (grupo: Paciente[], p: Paciente, rol: 'conservar' | 'duplicado') => {
    setResultado(null);
    if (rol === 'conservar') {
      setConservar(p);
      if (!duplicado || duplicado.id === p.id) setDuplicado(grupo.find((g) => g.id !== p.id) ?? null);
    } else {
      setDuplicado(p);
      if (!conservar || conservar.id === p.id) setConservar(grupo.find((g) => g.id !== p.id) ?? null);
    }
  };

  const abrirDialogo = () => {
    setDniConfirmacion('');
    setErrorEjecucion([]);
    setDialogoAbierto(true);
  };

  const confirmar = async () => {
    if (!preview) return;
    setEjecutando(true);
    setErrorEjecucion([]);
    try {
      const r = await ejecutarFusion({
        conservarId: preview.conservar.id,
        duplicadoId: preview.duplicado.id,
        confirmarDniDuplicado: dniConfirmacion.trim(),
        completarDatos,
        usarDniDuplicado,
      });
      setResultado(r);
      setDialogoAbierto(false);
      setConservar(null);
      setDuplicado(null);
      cargarGrupos();
    } catch (err) {
      const bloqueos = bloqueosDeError(err);
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (bloqueos.length) setErrorEjecucion(bloqueos);
      else if (status === 400) setErrorEjecucion(['El DNI de confirmación no coincide con el de la ficha duplicada.']);
      else setErrorEjecucion(['No se pudo completar la fusión. No se modificó ningún dato.']);
    } finally {
      setEjecutando(false);
    }
  };

  const dniOk = preview ? dniConfirmacion.trim() === String(preview.duplicado.dni).trim() : false;

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        gap: 2,
        // El espaciado vertical lo da el `gap`; sin margen extra bajo la cabecera.
        '& > [data-testid="page-header"]': { mb: 0 },
      }}
    >
      <PageHeader
        titulo="Fusionar pacientes"
        contexto={
          <>
            Elegí la ficha que queda y la duplicada. Todos los registros de la duplicada (turnos, órdenes,
            muestras, historia clínica, archivos…) pasan a la que queda, y la duplicada se elimina.
          </>
        }
      />

      {resultado && (
        <Alert severity="success" onClose={() => setResultado(null)}>
          Fusión completada: se movieron{' '}
          {Object.values(resultado.registros_movidos).reduce((a, b) => a + b, 0)} registro(s) a la ficha #
          {resultado.paciente_conservado_id} y se eliminó la ficha #{resultado.paciente_eliminado_id}.
        </Alert>
      )}

      <Card variant="outlined">
        <CardContent>
          <Stack direction={{ xs: 'column', md: 'row' }} spacing={1} alignItems="center">
            <SelectorPaciente label="Ficha que queda" value={conservar} onChange={setConservar} />
            <Button
              onClick={intercambiar}
              disabled={!conservar && !duplicado}
              startIcon={<SwapIcon />}
              aria-label="Intercambiar"
            >
              Intercambiar
            </Button>
            <SelectorPaciente label="Ficha duplicada (se elimina)" value={duplicado} onChange={setDuplicado} />
          </Stack>

          {cargandoPreview && (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 3 }}>
              <CircularProgress size={28} />
            </Box>
          )}
          {errorPreview && (
            <Alert severity="warning" sx={{ mt: 2 }}>
              {errorPreview}
            </Alert>
          )}

          {preview && !cargandoPreview && (
            <Box sx={{ mt: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
              <Table size="small" aria-label="Comparación de fichas">
                <TableHead>
                  <TableRow>
                    <TableCell />
                    <TableCell>Queda (#{preview.conservar.id})</TableCell>
                    <TableCell>Duplicada (#{preview.duplicado.id})</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {FILAS_COMPARACION.map((f) => {
                    const a = f.valor(preview.conservar);
                    const b = f.valor(preview.duplicado);
                    return (
                      <TableRow key={f.label}>
                        <TableCell sx={{ fontWeight: 500 }}>{f.label}</TableCell>
                        <TableCell>{a}</TableCell>
                        <TableCell sx={a !== b ? { color: 'warning.main' } : undefined}>{b}</TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>

              <Box>
                <Typography variant="subtitle2" gutterBottom>
                  Registros asociados
                </Typography>
                {preview.registros.length === 0 ? (
                  <Typography variant="body2" color="text.secondary">
                    Ninguna de las dos fichas tiene registros asociados.
                  </Typography>
                ) : (
                  <Table size="small" aria-label="Registros asociados">
                    <TableHead>
                      <TableRow>
                        <TableCell>Tipo</TableCell>
                        <TableCell align="right">En la que queda</TableCell>
                        <TableCell align="right">Se mueven de la duplicada</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {preview.registros.map((r) => (
                        <TableRow key={r.clave}>
                          <TableCell>{r.etiqueta}</TableCell>
                          <TableCell align="right">{r.conservar}</TableCell>
                          <TableCell align="right">{r.duplicado}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </Box>

              {preview.avisos.map((a) => (
                <Alert key={a} severity="info">
                  {a}
                </Alert>
              ))}
              {preview.bloqueos.map((b) => (
                <Alert key={b} severity="error">
                  {b}
                </Alert>
              ))}

              {preview.puede_fusionar && (
                <Box>
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={completarDatos}
                        onChange={(e) => setCompletarDatos(e.target.checked)}
                        disabled={preview.campos_completables.length === 0}
                      />
                    }
                    label={
                      preview.campos_completables.length
                        ? `Completar datos vacíos con los de la duplicada: ${preview.campos_completables
                            .map((c) => ETIQUETA_CAMPO[c] || c)
                            .join(', ')}`
                        : 'No hay datos vacíos para completar desde la duplicada'
                    }
                  />
                  {preview.conservar.dni !== preview.duplicado.dni && (
                    <FormControlLabel
                      control={
                        <Checkbox
                          checked={usarDniDuplicado}
                          onChange={(e) => setUsarDniDuplicado(e.target.checked)}
                        />
                      }
                      label={`Usar el DNI de la duplicada (${preview.duplicado.dni}) en la ficha que queda`}
                    />
                  )}
                  <Box sx={{ mt: 1 }}>
                    <Button variant="contained" color="warning" onClick={abrirDialogo}>
                      Fusionar ({totalAMover} registro{totalAMover === 1 ? '' : 's'} a mover)
                    </Button>
                  </Box>
                </Box>
              )}
            </Box>
          )}
        </CardContent>
      </Card>

      <Card variant="outlined">
        <CardContent>
          <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1 }}>
            <Typography variant="subtitle1">Posibles duplicados (mismo apellido y nombre)</Typography>
            <Button size="small" onClick={cargarGrupos} disabled={cargandoGrupos}>
              Actualizar
            </Button>
          </Stack>
          {cargandoGrupos && <CircularProgress size={24} />}
          {errorGrupos && <Alert severity="warning">{errorGrupos}</Alert>}
          {!cargandoGrupos && !errorGrupos && grupos.length === 0 && (
            <Typography variant="body2" color="text.secondary">
              No se encontraron fichas con el mismo apellido y nombre.
            </Typography>
          )}
          {grupos.map((grupo) => (
            <Table key={grupo.map((g) => g.id).join('-')} size="small" sx={{ mb: 2 }}>
              <TableBody>
                {grupo.map((p) => (
                  <TableRow key={p.id} selected={p.id === conservar?.id || p.id === duplicado?.id}>
                    <TableCell sx={{ width: '35%' }}>
                      {[p.apellido, p.nombre].filter(Boolean).join(', ')}
                    </TableCell>
                    <TableCell>DNI {p.dni}</TableCell>
                    <TableCell>{formatFecha(p.fecha_nacimiento)}</TableCell>
                    <TableCell>#{p.id}</TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                      <Button size="small" onClick={() => elegirDesdeGrupo(grupo, p, 'conservar')}>
                        Queda
                      </Button>
                      <Button size="small" color="warning" onClick={() => elegirDesdeGrupo(grupo, p, 'duplicado')}>
                        Duplicada
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ))}
        </CardContent>
      </Card>

      <Dialog open={dialogoAbierto} onClose={() => !ejecutando && setDialogoAbierto(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Confirmar fusión</DialogTitle>
        <DialogContent>
          {preview && (
            <Stack spacing={2} sx={{ mt: 1 }}>
              <Typography variant="body2">
                Se moverán {totalAMover} registro(s) a la ficha #{preview.conservar.id} y se eliminará la ficha #
                {preview.duplicado.id}. Esta acción no se puede deshacer desde la pantalla.
              </Typography>
              <TextField
                label="Escribí el DNI de la ficha duplicada para confirmar"
                value={dniConfirmacion}
                onChange={(e) => setDniConfirmacion(e.target.value)}
                size="small"
                autoFocus
                fullWidth
              />
              {errorEjecucion.map((e) => (
                <Alert key={e} severity="error">
                  {e}
                </Alert>
              ))}
            </Stack>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogoAbierto(false)} disabled={ejecutando}>
            Cancelar
          </Button>
          <Button variant="contained" color="warning" onClick={confirmar} disabled={!dniOk || ejecutando}>
            {ejecutando ? 'Fusionando…' : 'Fusionar'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default FusionPacientes;
