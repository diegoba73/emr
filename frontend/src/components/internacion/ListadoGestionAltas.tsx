import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Typography,
} from '@mui/material';
import { useData } from '../../contexts/DataContext';
import {
  anularAltaGestion,
  corregirAltaGestion,
  getGestionAltas,
  registrarAltaGestion,
  type EstadoGestion,
  type GestionAltaItem,
  type GestionAltaPage,
} from '../../services/internacion';
import { formatFecha, formatFechaDisplay } from '../../utils/dateFieldFormat';
import { canCorregirAltaGestion, canRegistrarAltaGestion } from '../../utils/permissions';

type Filtro = EstadoGestion | 'TODOS';

const FILTROS: Array<{ valor: Filtro; label: string }> = [
  { valor: 'TODOS', label: 'Todos' },
  { valor: 'INTERNADO', label: 'Internados' },
  { valor: 'EN_TRAMITE', label: 'En trámite' },
  { valor: 'DE_ALTA', label: 'De alta' },
  { valor: 'ANTERIOR', label: 'Anteriores al sistema' },
];

const COLOR_ESTADO: Record<EstadoGestion, 'info' | 'warning' | 'success' | 'default'> = {
  INTERNADO: 'info',
  EN_TRAMITE: 'warning',
  DE_ALTA: 'success',
  ANTERIOR: 'default',
};

/** Mismos títulos y colores que el panel de camas. */
const SECTORES: Record<string, { titulo: string; color: string }> = {
  UCO: { titulo: 'Unidad Coronaria (UCO)', color: 'primary.main' },
  UCE: { titulo: 'Cuidados Especiales (UCE)', color: 'secondary.main' },
};

const FILAS_POR_PAGINA = 50;

const fecha = (valor: string | null) => (valor ? formatFechaDisplay(valor) : '—');

/** Listado administrativo: internado → en trámite (dejó la cama) → de alta (obra social). */
const ListadoGestionAltas: React.FC = () => {
  const { currentUser } = useData();
  const puedeRegistrar = canRegistrarAltaGestion(currentUser);
  const puedeCorregir = canCorregirAltaGestion(currentUser);

  const [filtro, setFiltro] = useState<Filtro>('TODOS');
  const [texto, setTexto] = useState('');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(0);
  const [datos, setDatos] = useState<GestionAltaPage | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [seleccion, setSeleccion] = useState<GestionAltaItem | null>(null);
  const [fechaAlta, setFechaAlta] = useState('');
  const [observacion, setObservacion] = useState('');
  const [confirmaAnular, setConfirmaAnular] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [errorDialogo, setErrorDialogo] = useState<string | null>(null);

  // Descarta respuestas de una búsqueda o filtro que ya cambió.
  const pedido = useRef(0);

  const cargar = useCallback(async () => {
    pedido.current += 1;
    const actual = pedido.current;
    setCargando(true);
    setError(null);
    try {
      const respuesta = await getGestionAltas({
        estado: filtro === 'TODOS' ? undefined : filtro,
        search: busqueda || undefined,
        page: pagina + 1,
        page_size: FILAS_POR_PAGINA,
      });
      if (actual !== pedido.current) return;
      if (respuesta.results.length === 0 && pagina > 0) {
        setPagina(0);
        return;
      }
      setDatos(respuesta);
    } catch {
      if (actual !== pedido.current) return;
      if (pagina > 0) {
        setPagina(0);
        return;
      }
      setError('No se pudo cargar el listado de internaciones. Intentá nuevamente.');
    } finally {
      if (actual === pedido.current) setCargando(false);
    }
  }, [filtro, busqueda, pagina]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  useEffect(() => {
    const id = setTimeout(() => {
      setBusqueda(texto.trim());
      setPagina(0);
    }, 350);
    return () => clearTimeout(id);
  }, [texto]);

  const abrir = (item: GestionAltaItem) => {
    setSeleccion(item);
    setFechaAlta(item.fecha_alta_gestion ?? formatFecha(new Date()));
    setObservacion(item.alta_gestion_observacion ?? '');
    setConfirmaAnular(false);
    setErrorDialogo(null);
  };

  const ejecutar = async (accion: () => Promise<void>) => {
    setGuardando(true);
    setErrorDialogo(null);
    try {
      await accion();
      setSeleccion(null);
      await cargar();
    } catch {
      setErrorDialogo('No se pudo guardar. Revisá la fecha y actualizá el listado antes de reintentar.');
    } finally {
      setGuardando(false);
    }
  };

  const guardar = () => {
    if (!seleccion) return;
    const payload = { fecha_alta_gestion: fechaAlta, observacion: observacion.trim() };
    const operacion = seleccion.fecha_alta_gestion ? corregirAltaGestion : registrarAltaGestion;
    ejecutar(() => operacion(seleccion.id, payload));
  };

  const hoy = formatFecha(new Date());
  const minima = seleccion?.fecha_alta ? formatFecha(new Date(seleccion.fecha_alta)) : '';
  const fechaValida = Boolean(fechaAlta) && fechaAlta <= hoy && (!minima || fechaAlta >= minima);

  const cantidad = (valor: Filtro): number | undefined => {
    if (!datos) return undefined;
    const r = datos.resumen;
    if (valor === 'TODOS') return (r.INTERNADO ?? 0) + (r.EN_TRAMITE ?? 0) + (r.DE_ALTA ?? 0);
    return r[valor] ?? 0;
  };

  const renderAccion = (item: GestionAltaItem) => {
    if (item.estado_gestion === 'INTERNADO') return null;
    if (item.estado_gestion === 'DE_ALTA') {
      return puedeCorregir ? <Button size="small" onClick={() => abrir(item)}>Corregir</Button> : null;
    }
    return puedeRegistrar ? (
      <Button size="small" variant="outlined" onClick={() => abrir(item)}>
        Registrar alta de gestión
      </Button>
    ) : null;
  };

  const filas = datos?.results ?? [];

  return (
    <Box data-demo="internacion-listado-gestion">
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center', mb: 2 }}>
        {FILTROS.map(({ valor, label }) => {
          const n = cantidad(valor);
          return (
            <Chip
              key={valor}
              label={n === undefined ? label : `${label} (${n})`}
              color={filtro === valor ? 'primary' : 'default'}
              variant={filtro === valor ? 'filled' : 'outlined'}
              aria-pressed={filtro === valor}
              onClick={() => {
                setFiltro(valor);
                setPagina(0);
              }}
            />
          );
        })}
        <TextField
          size="small"
          label="Buscar paciente, DNI u obra social"
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          sx={{ ml: { md: 'auto' }, width: { xs: '100%', md: 320 } }}
        />
      </Box>

      {error && (
        <Alert
          severity="error"
          sx={{ mb: 2 }}
          action={<Button color="inherit" size="small" onClick={cargar}>Reintentar</Button>}
        >
          {error}
        </Alert>
      )}

      <TableContainer component={Paper} variant="outlined" aria-busy={cargando}>
        <Table size="small" aria-label="Listado de internaciones">
          <TableHead>
            <TableRow>
              <TableCell>Paciente</TableCell>
              <TableCell>Obra social</TableCell>
              <TableCell>Cama</TableCell>
              <TableCell>Ingreso</TableCell>
              <TableCell>Dejó la cama</TableCell>
              <TableCell>Alta de gestión</TableCell>
              <TableCell align="right">Días de trámite</TableCell>
              <TableCell>Estado</TableCell>
              <TableCell />
            </TableRow>
          </TableHead>
          <TableBody sx={{ opacity: cargando ? 0.5 : 1 }}>
            {filas.map((item, i) => (
              <React.Fragment key={item.id}>
              {item.sector_nombre !== filas[i - 1]?.sector_nombre && (
                <TableRow>
                  <TableCell
                    component="th"
                    scope="rowgroup"
                    colSpan={9}
                    sx={{
                      py: 1.25,
                      fontSize: '1rem',
                      fontWeight: 700,
                      bgcolor: 'action.hover',
                      color: SECTORES[item.sector_nombre]?.color ?? 'text.primary',
                      borderLeft: 4,
                      borderLeftColor: SECTORES[item.sector_nombre]?.color ?? 'divider',
                    }}
                  >
                    {SECTORES[item.sector_nombre]?.titulo ?? item.sector_nombre}
                  </TableCell>
                </TableRow>
              )}
              <TableRow hover>
                <TableCell>
                  <Typography variant="body2" fontWeight={600}>{item.paciente_nombre}</Typography>
                  <Typography variant="caption" color="text.secondary">
                    {item.paciente_dni ? `DNI ${item.paciente_dni}` : 'Sin DNI'}
                    {item.numero_internacion ? ` · ${item.numero_internacion}` : ''}
                  </Typography>
                </TableCell>
                <TableCell>
                  <Typography variant="body2">{item.obra_social || '—'}</Typography>
                  {item.numero_afiliado && (
                    <Typography variant="caption" color="text.secondary">
                      Afiliado {item.numero_afiliado}
                    </Typography>
                  )}
                </TableCell>
                <TableCell>{item.cama_nombre}</TableCell>
                <TableCell>{fecha(item.fecha_ingreso)}</TableCell>
                <TableCell>{fecha(item.fecha_alta)}</TableCell>
                <TableCell>
                  <Typography variant="body2">{fecha(item.fecha_alta_gestion)}</Typography>
                  {item.registrada_por_nombre && (
                    <Typography variant="caption" color="text.secondary" component="div">
                      Cargó {item.registrada_por_nombre}
                    </Typography>
                  )}
                  {item.alta_gestion_observacion && (
                    <Typography variant="caption" color="text.secondary" component="div">
                      {item.alta_gestion_observacion}
                    </Typography>
                  )}
                </TableCell>
                <TableCell align="right">{item.dias_tramite ?? '—'}</TableCell>
                <TableCell>
                  <Chip
                    size="small"
                    label={item.estado_gestion_display}
                    color={COLOR_ESTADO[item.estado_gestion]}
                  />
                </TableCell>
                <TableCell align="right">{renderAccion(item)}</TableCell>
              </TableRow>
              </React.Fragment>
            ))}
            {filas.length === 0 && (
              <TableRow>
                <TableCell colSpan={9} align="center" sx={{ py: 4 }}>
                  {cargando ? <CircularProgress size={28} /> : !error && 'No hay internaciones para mostrar.'}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
        <TablePagination
          component="div"
          count={datos?.count ?? 0}
          page={datos ? pagina : 0}
          rowsPerPage={FILAS_POR_PAGINA}
          rowsPerPageOptions={[FILAS_POR_PAGINA]}
          onPageChange={(_, p) => setPagina(p)}
          labelDisplayedRows={({ from, to, count }) => `${from}–${to} de ${count}`}
        />
      </TableContainer>

      <Dialog
        open={Boolean(seleccion)}
        onClose={() => !guardando && setSeleccion(null)}
        fullWidth
        maxWidth="xs"
      >
        <DialogTitle>
          {seleccion?.fecha_alta_gestion ? 'Corregir alta de gestión' : 'Registrar alta de gestión'}
        </DialogTitle>
        <DialogContent>
          <Typography variant="body2" sx={{ mb: 2 }}>
            {seleccion?.paciente_nombre} · dejó la cama el {fecha(seleccion?.fecha_alta ?? null)}
          </Typography>
          {errorDialogo && <Alert severity="error" sx={{ mb: 2 }}>{errorDialogo}</Alert>}
          <TextField
            fullWidth
            type="date"
            label="Fecha del alta de gestión"
            value={fechaAlta}
            onChange={(e) => setFechaAlta(e.target.value)}
            error={!fechaValida}
            helperText={fechaValida ? ' ' : 'Debe estar entre el día en que dejó la cama y hoy.'}
            InputLabelProps={{ shrink: true }}
            inputProps={{ min: minima || undefined, max: hoy }}
          />
          <TextField
            fullWidth
            label="Observación (opcional)"
            value={observacion}
            onChange={(e) => setObservacion(e.target.value)}
            inputProps={{ maxLength: 255 }}
            sx={{ mt: 1 }}
          />
          {confirmaAnular && (
            <Alert severity="warning" sx={{ mt: 2 }}>
              Se borra el alta de gestión y la internación vuelve a quedar pendiente.
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          {seleccion?.fecha_alta_gestion && puedeCorregir && (
            <Button
              color="error"
              disabled={guardando}
              sx={{ mr: 'auto' }}
              onClick={() => {
                if (!confirmaAnular) setConfirmaAnular(true);
                else ejecutar(() => anularAltaGestion(seleccion.id));
              }}
            >
              {confirmaAnular ? 'Confirmar anulación' : 'Anular alta'}
            </Button>
          )}
          <Button onClick={() => setSeleccion(null)} disabled={guardando}>Cancelar</Button>
          <Button variant="contained" onClick={guardar} disabled={guardando || !fechaValida}>
            Guardar
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default ListadoGestionAltas;
