import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { Add, SearchOutlined } from '@mui/icons-material';
import { useData } from '../contexts/DataContext';
import OrdenesLimsTabla from '../components/lims/OrdenesLimsTabla';
import NuevaOrdenLimsDialog from '../components/lims/NuevaOrdenLimsDialog';
import PageHeader from '../components/common/PageHeader';
import { surfaceSx, tableSurfaceSx } from '../components/common/pageLayoutSx';
import { limsPillTabsSx } from '../components/lims/limsListadoSx';
import { listSolicitudesExamen } from '../services/limsApi';
import { listEstudiosMicrobiologia } from '../services/limsMicroApi';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../utils/apiError';
import {
  canAccessAnalisisClinicoLab,
  canAccessMicrobiologiaLectura,
  canCrearPedidoLabDesdeListado,
  isSecretariaEntregaLab,
} from '../utils/limsAccess';
import { ESTADOS_ORDEN_LIMS, labelEstadoOrdenLims } from '../utils/limsEstadosOrden';
import {
  buildDiasLaboratorio,
  diasVisiblesParaIncluir,
  formatFechaLocal,
  labelDiaOrden,
  parseFechaLocal,
  startOfLocalDay,
} from '../utils/limsOrdenesFecha';
import { withNavBack } from '../utils/navBack';
import {
  estadosMicroDesdeFiltroLab,
  microCoincideFiltroLab,
  mapLabToPendiente,
  mapMicroToPendiente,
  sortPedidosPorNumero,
  type PendientePedidoRow,
} from '../utils/limsPendientesUnificados';
import { isPacienteRole } from '../utils/navLabels';

const DIAS_PESTANAS_INICIAL = 7;
const BUSQUEDA_TAB = '__busqueda__';

type ModoLista = 'dia' | 'busqueda';

function fechaLocalIso(iso?: string | null): string | null {
  if (!iso) return null;
  try {
    return formatFechaLocal(startOfLocalDay(new Date(iso)));
  } catch {
    return null;
  }
}

const Solicitudes: React.FC = () => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  const [rows, setRows] = useState<PendientePedidoRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filtroEstado, setFiltroEstado] = useState('');
  const [filtroTipo, setFiltroTipo] = useState<'TODOS' | 'LAB_CLINICO' | 'MICROBIOLOGIA'>('TODOS');
  const [busqueda, setBusqueda] = useState('');
  const [busquedaDebounced, setBusquedaDebounced] = useState('');
  const [diaSeleccionado, setDiaSeleccionado] = useState(() => startOfLocalDay());
  const [diasPestanas, setDiasPestanas] = useState(DIAS_PESTANAS_INICIAL);
  const [modoLista, setModoLista] = useState<ModoLista>('dia');
  const [nuevoPedidoOpen, setNuevoPedidoOpen] = useState(false);

  const allowed = canAccessAnalisisClinicoLab(currentUser);
  const puedeVerMicro = canAccessMicrobiologiaLectura(currentUser);
  const esPaciente = isPacienteRole(currentUser);
  const modoEntrega = isSecretariaEntregaLab(currentUser);
  const puedeNuevoPedido = canCrearPedidoLabDesdeListado(currentUser);
  const initialLoadDone = useRef(false);
  const loadGen = useRef(0);

  const fechaApi = formatFechaLocal(diaSeleccionado);
  const modoBusqueda = modoLista === 'busqueda';
  const qBusqueda = busquedaDebounced.trim();
  const hayBusquedaTexto = qBusqueda.length > 0;
  const diasTabs = useMemo(() => buildDiasLaboratorio(diasPestanas), [diasPestanas]);
  const tabValue = modoBusqueda ? BUSQUEDA_TAB : fechaApi;

  useEffect(() => {
    const timer = window.setTimeout(() => setBusquedaDebounced(busqueda), 400);
    return () => window.clearTimeout(timer);
  }, [busqueda]);

  const load = useCallback(async () => {
    if (!allowed) {
      setLoading(false);
      return;
    }
    const gen = ++loadGen.current;
    if (!initialLoadDone.current) setLoading(true);
    setError(null);

    const labParams: Parameters<typeof listSolicitudesExamen>[0] = {};
    if (filtroEstado) labParams.estado = filtroEstado;
    if (modoBusqueda) {
      if (hayBusquedaTexto) {
        labParams.search = qBusqueda;
      } else if (!filtroEstado) {
        // Solapa Búsqueda sin texto: órdenes abiertas (como Órdenes LIMS).
        labParams.cola = 'abiertas';
      }
    } else {
      labParams.fecha = fechaApi;
      if (hayBusquedaTexto) labParams.search = qBusqueda;
    }

    const microEstados = estadosMicroDesdeFiltroLab(filtroEstado);

    const labsPromise =
      filtroTipo === 'MICROBIOLOGIA'
        ? Promise.resolve([] as Awaited<ReturnType<typeof listSolicitudesExamen>>)
        : listSolicitudesExamen(labParams);

    const microsPromise =
      puedeVerMicro && filtroTipo !== 'LAB_CLINICO'
        ? (async () => {
            const estados = microEstados === null ? [undefined] : microEstados;
            const pages = await Promise.all(
              estados.map((estado) =>
                listEstudiosMicrobiologia({
                  ...(estado ? { estado } : {}),
                  ...(modoBusqueda
                    ? hayBusquedaTexto
                      ? { search: qBusqueda }
                      : filtroEstado
                        ? {}
                        : { cola: 'abiertas' }
                    : {
                        // Por día: el listado va ordenado por número; filtrar fecha en
                        // servidor evita que el tope de páginas corte estudios recientes.
                        fecha: fechaApi,
                        ...(hayBusquedaTexto ? { search: qBusqueda } : {}),
                      }),
                })
              )
            );
            const seen = new Set<number>();
            const out: Awaited<ReturnType<typeof listEstudiosMicrobiologia>> = [];
            for (const page of pages) {
              for (const row of page) {
                if (seen.has(row.id)) continue;
                seen.add(row.id);
                out.push(row);
              }
            }
            return out;
          })()
        : Promise.resolve([] as Awaited<ReturnType<typeof listEstudiosMicrobiologia>>);

    let labs: Awaited<ReturnType<typeof listSolicitudesExamen>> = [];
    let micros: Awaited<ReturnType<typeof listEstudiosMicrobiologia>> = [];
    let labError: string | null = null;
    let microError: string | null = null;

    try {
      labs = await labsPromise;
    } catch (e) {
      labError = getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrdenes);
      labs = [];
    }

    if (gen !== loadGen.current) return;

    setRows(sortPedidosPorNumero(labs.map(mapLabToPendiente)));
    initialLoadDone.current = true;
    setLoading(false);
    if (labError) setError(labError);

    try {
      micros = await microsPromise;
    } catch (microErr) {
      microError = getSafeClinicalActionMessage(
        microErr,
        'No se pudieron cargar los pedidos de microbiología.'
      );
      micros = [];
    }

    if (gen !== loadGen.current) return;

    let microFiltrados = micros.filter((e) => microCoincideFiltroLab(e, filtroEstado));
    if (modoBusqueda && !hayBusquedaTexto && !filtroEstado) {
      // Cola abiertas: excluir cerrados/cancelados en micro.
      microFiltrados = microFiltrados.filter(
        (e) => !['VALIDADO', 'INFORMADO', 'CANCELADO'].includes(e.estado)
      );
    } else if (!modoBusqueda) {
      microFiltrados = microFiltrados.filter(
        (e) => fechaLocalIso(e.fecha_inicio || e.created_at) === fechaApi
      );
    }

    let labRows = labs.map(mapLabToPendiente);
    if (modoBusqueda && !hayBusquedaTexto && !filtroEstado) {
      labRows = labRows.filter((r) => r.estado !== 'FINALIZADO' && r.estado !== 'CANCELADO');
    }

    setRows(sortPedidosPorNumero([...labRows, ...microFiltrados.map(mapMicroToPendiente)]));
    if (labError) setError(labError);
    else if (microError) setError(microError);
  }, [
    allowed,
    puedeVerMicro,
    filtroEstado,
    filtroTipo,
    qBusqueda,
    hayBusquedaTexto,
    modoBusqueda,
    fechaApi,
  ]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const refreshIfVisible = () => {
      if (document.visibilityState === 'visible') void load();
    };
    document.addEventListener('visibilitychange', refreshIfVisible);
    window.addEventListener('focus', refreshIfVisible);
    const id = window.setInterval(refreshIfVisible, 20000);
    return () => {
      document.removeEventListener('visibilitychange', refreshIfVisible);
      window.removeEventListener('focus', refreshIfVisible);
      window.clearInterval(id);
    };
  }, [load]);

  const stats = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const st of ESTADOS_ORDEN_LIMS) counts[st] = 0;
    let lab = 0;
    let micro = 0;
    for (const r of rows) {
      if (r.tipo === 'MICROBIOLOGIA') micro += 1;
      else lab += 1;
      if (counts[r.estado_lab] !== undefined) counts[r.estado_lab] += 1;
    }
    return { counts, lab, micro };
  }, [rows]);

  const handleTabChange = (_: React.SyntheticEvent, v: string) => {
    if (v === BUSQUEDA_TAB) {
      setModoLista('busqueda');
      return;
    }
    setModoLista('dia');
    setDiaSeleccionado(parseFechaLocal(v));
  };

  const handleFechaManual = (iso: string) => {
    if (!iso) return;
    const d = parseFechaLocal(iso);
    setModoLista('dia');
    setDiaSeleccionado(d);
    setDiasPestanas((n) => diasVisiblesParaIncluir(d, n));
  };

  if (!allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="warning">No tiene acceso a análisis clínicos.</Alert>
      </Box>
    );
  }

  const pageTitle = esPaciente ? 'Mis análisis clínico' : 'Análisis de laboratorio';
  const pageDescription = esPaciente
    ? 'Pedidos de laboratorio realizados desde consultas y sus resultados, separados por día de solicitud.'
    : modoEntrega
      ? `Informes de laboratorio validados para enviar o descargar en PDF · ${
          modoBusqueda ? 'Búsqueda' : labelDiaOrden(diaSeleccionado)
        }.`
      : modoBusqueda && hayBusquedaTexto
        ? `Búsqueda global por «${qBusqueda}» (todos los días).`
        : modoBusqueda
          ? 'Búsqueda: órdenes sin finalizar (todos los días).'
          : hayBusquedaTexto
            ? `Búsqueda «${qBusqueda}» acotada al ${labelDiaOrden(diaSeleccionado)}.`
            : `Lab. Clínico y Microbiología solicitados el ${labelDiaOrden(diaSeleccionado)}.`;

  const handlePedidoCreado = () => {
    const hoy = startOfLocalDay();
    if (formatFechaLocal(hoy) !== fechaApi) {
      setDiaSeleccionado(hoy);
    } else {
      void load();
    }
  };

  const handleVer = (row: PendientePedidoRow) => {
    if (row.tipo === 'MICROBIOLOGIA') {
      navigate(
        `/laboratorio/microbiologia/estudios/${row.id}`,
        withNavBack('/solicitudes', '← Volver al listado')
      );
      return;
    }
    navigate(
      `/solicitudes/${row.id}`,
      withNavBack('/solicitudes', '← Volver al listado')
    );
  };

  return (
    <Box className="fade-in" data-demo="page-solicitudes">
      <PageHeader
        titulo={pageTitle}
        contexto={pageDescription}
        acciones={
          puedeNuevoPedido ? (
            <Button
              variant="contained"
              startIcon={<Add />}
              onClick={() => setNuevoPedidoOpen(true)}
              data-testid="btn-nuevo-pedido-lab"
            >
              Nuevo pedido
            </Button>
          ) : undefined
        }
      />

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      <Paper variant="outlined" sx={{ ...surfaceSx, mb: 2 }}>
        <Box
          sx={{
            px: 2,
            pt: 1.5,
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 1,
          }}
        >
          <Typography variant="subtitle2">
            {modoBusqueda ? 'Búsqueda' : 'Día de solicitud'}
          </Typography>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center' }}>
            <TextField
              type="date"
              size="small"
              label="Ir a fecha"
              value={fechaApi}
              onChange={(e) => handleFechaManual(e.target.value)}
              InputLabelProps={{ shrink: true }}
            />
            <Button
              size="small"
              variant="outlined"
              onClick={() => setDiasPestanas((n) => n + 7)}
            >
              Ver más días
            </Button>
          </Box>
        </Box>
        <Tabs
          value={tabValue}
          onChange={handleTabChange}
          variant="scrollable"
          scrollButtons="auto"
          aria-label={modoBusqueda ? 'Búsqueda' : 'Día de solicitud'}
          sx={{ ...limsPillTabsSx, px: 1 }}
        >
          <Tab
            value={BUSQUEDA_TAB}
            icon={<SearchOutlined fontSize="small" />}
            iconPosition="start"
            label="Búsqueda"
          />
          {diasTabs.map((d) => {
            const key = formatFechaLocal(d);
            return <Tab key={key} value={key} label={labelDiaOrden(d)} />;
          })}
        </Tabs>
      </Paper>

      <Paper variant="outlined" sx={{ ...surfaceSx, p: { xs: 1.25, sm: 1.5 }, mb: 2 }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} alignItems={{ sm: 'center' }} useFlexGap flexWrap="wrap">
          <TextField
            size="small"
            label="Búsqueda"
            placeholder="Paciente, DNI o protocolo"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            sx={{ minWidth: { xs: '100%', sm: 240 } }}
            helperText={
              modoBusqueda
                ? hayBusquedaTexto
                  ? 'Búsqueda en todos los días'
                  : 'Sin texto: órdenes sin finalizar'
                : hayBusquedaTexto
                  ? 'Acotada al día seleccionado'
                  : undefined
            }
          />
          {puedeVerMicro && (
            <FormControl size="small" sx={{ minWidth: 180 }}>
              <InputLabel>Tipo</InputLabel>
              <Select
                label="Tipo"
                value={filtroTipo}
                onChange={(e) =>
                  setFiltroTipo(e.target.value as 'TODOS' | 'LAB_CLINICO' | 'MICROBIOLOGIA')
                }
              >
                <MenuItem value="TODOS">Todos</MenuItem>
                <MenuItem value="LAB_CLINICO">Lab. Clínico</MenuItem>
                <MenuItem value="MICROBIOLOGIA">Microbiología</MenuItem>
              </Select>
            </FormControl>
          )}
          <FormControl size="small" sx={{ minWidth: 180 }}>
            <InputLabel id="solicitudes-filtro-estado-label">Estado</InputLabel>
            <Select
              labelId="solicitudes-filtro-estado-label"
              label="Estado"
              value={filtroEstado || 'TODOS'}
              onChange={(e) => {
                const v = String(e.target.value);
                setFiltroEstado(v === 'TODOS' ? '' : v);
              }}
            >
              <MenuItem value="TODOS">Todos</MenuItem>
              {ESTADOS_ORDEN_LIMS.map((st) => (
                <MenuItem key={st} value={st}>
                  {labelEstadoOrdenLims(st)}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          <Button variant="outlined" onClick={load} disabled={loading}>
            Actualizar
          </Button>
        </Stack>
      </Paper>

      <Stack direction="row" spacing={1} flexWrap="wrap" sx={{ mb: 2, gap: 1 }}>
        <Chip label={`Total: ${rows.length}`} />
        {puedeVerMicro && (
          <>
            <Chip size="small" variant="outlined" color="primary" label={`Lab. Clínico: ${stats.lab}`} />
            <Chip
              size="small"
              variant="outlined"
              color="secondary"
              label={`Microbiología: ${stats.micro}`}
            />
          </>
        )}
        {ESTADOS_ORDEN_LIMS.map((st) => (
          <Chip
            key={st}
            size="small"
            variant="outlined"
            label={`${labelEstadoOrdenLims(st)}: ${stats.counts[st] ?? 0}`}
          />
        ))}
      </Stack>

      {loading ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress />
        </Box>
      ) : (
        <Paper variant="outlined" sx={{ ...tableSurfaceSx, mb: 0 }}>
          <OrdenesLimsTabla
            rows={rows}
            emptyMessage={
              modoBusqueda
                ? hayBusquedaTexto
                  ? 'No hay órdenes que coincidan con la búsqueda.'
                  : 'No hay órdenes sin finalizar.'
                : hayBusquedaTexto
                  ? 'No hay órdenes que coincidan con la búsqueda en este día.'
                  : `Sin pedidos el ${labelDiaOrden(diaSeleccionado).toLowerCase()}.`
            }
            onVer={handleVer}
            accionLabel={modoEntrega ? 'Informe' : 'Ver detalle'}
            modoEntrega={modoEntrega}
            mostrarIndiceDia
          />
        </Paper>
      )}

      {puedeNuevoPedido && (
        <NuevaOrdenLimsDialog
          open={nuevoPedidoOpen}
          onClose={() => setNuevoPedidoOpen(false)}
          onCreated={handlePedidoCreado}
          onCreatedMicro={handlePedidoCreado}
        />
      )}
    </Box>
  );
};

export default Solicitudes;
