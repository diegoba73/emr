import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Box,
  Button,
  Chip,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Tab,
  Tabs,
  TextField,
  Typography,
  CircularProgress,
} from '@mui/material';
import { limsPillTabsSx } from '../../components/lims/limsListadoSx';
import PrintOutlined from '@mui/icons-material/PrintOutlined';
import LibraryBooksOutlined from '@mui/icons-material/LibraryBooksOutlined';
import RefreshOutlined from '@mui/icons-material/RefreshOutlined';
import AddOutlined from '@mui/icons-material/AddOutlined';
import SearchOutlined from '@mui/icons-material/SearchOutlined';
import ViewAgendaOutlined from '@mui/icons-material/ViewAgendaOutlined';
import CheckOutlined from '@mui/icons-material/CheckOutlined';
import LimsSubNav from '../../components/lims/LimsSubNav';
import LimsPageHeader from '../../components/lims/LimsPageHeader';
import { useListadoLimsRetorno } from '../../components/lims/ListadoLimsRetornoProvider';
import { useNavigate } from 'react-router-dom';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import {
  countSolicitudesExamen,
  getListadoOrdenesDiaPdfBlob,
  listSolicitudesExamen,
} from '../../services/limsApi';
import { formatLimsPdfDownloadError, printPdfBlob } from '../../utils/limsDownload';
import ImprimirPedidosDialog from '../../components/lims/ImprimirPedidosDialog';
import {
  countEstudiosMicrobiologia,
  listEstudiosMicrobiologia,
} from '../../services/limsMicroApi';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../utils/apiError';
import {
  canAccessLimsOrdenes,
  canOperateLims,
  isLimsOperativaLimitada,
} from '../../utils/limsAccess';
import {
  buildDiasLaboratorio,
  diasVisiblesParaIncluir,
  formatFechaLocal,
  labelDiaOrden,
  parseFechaLocal,
  startOfLocalDay,
} from '../../utils/limsOrdenesFecha';
import OrdenesLimsTabla from '../../components/lims/OrdenesLimsTabla';
import { ESTADOS_ORDEN_LIMS, labelEstadoOrdenLims } from '../../utils/limsEstadosOrden';
import { withNavBack } from '../../utils/navBack';
import {
  estadosMicroDesdeFiltroLab,
  mapLabToPendiente,
  mapMicroToPendiente,
  sortPedidosPorNumero,
  type PendientePedidoRow,
} from '../../utils/limsPendientesUnificados';
import { attachIqcStatusToRows } from '../../utils/limsIqcPrecheck';
import { interpretarNumeroOrden } from '../../utils/limsBusquedaOrden';
import DeterminacionFiltroAutocomplete, {
  labelDeterminacion,
  type DeterminacionFiltro,
} from '../../components/lims/DeterminacionFiltroAutocomplete';

/** Estados en bandeja diaria (muestra ya tomada). */
const ESTADOS_BANDEJA = ESTADOS_ORDEN_LIMS.filter((s) => s !== 'PENDIENTE');

/** Búsqueda (sin texto): no finalizadas ni canceladas. */
const ESTADOS_ABIERTAS = ESTADOS_ORDEN_LIMS.filter(
  (s) => s !== 'FINALIZADO' && s !== 'CANCELADO'
);

/** Con búsqueda global: cualquier estado. */
const ESTADOS_TODOS = ESTADOS_ORDEN_LIMS;

const DIAS_PESTANAS_INICIAL = 7;
const BUSQUEDA_TAB = '__busqueda__';

type ModoLista = 'dia' | 'busqueda';

/** Estado UI de filtros recordado al volver del detalle (sin datos devueltos por la API). */
type FiltrosOrdenesLims = {
  filtroNumero: string;
  filtroPaciente: string;
  filtroDeterminacion: DeterminacionFiltro | null;
  /** Día seleccionado (YYYY-MM-DD local). */
  dia: string;
  diasPestanas: number;
  modoLista: ModoLista;
  estadoFiltro: string;
  compacto: boolean;
};

const MICRO_EN_BANDEJA = new Set([
  'RECIBIDO',
  'SEMBRADO',
  'LECTURA_PRELIMINAR',
  'IDENTIFICACION',
  'ANTIBIOGRAMA',
  'LISTO_PARA_VALIDAR',
  'VALIDADO',
  'INFORMADO',
]);

/** Micro abiertas (equivalente a no FINALIZADO lab). */
const MICRO_ABIERTAS = new Set([
  'RECIBIDO',
  'SEMBRADO',
  'LECTURA_PRELIMINAR',
  'IDENTIFICACION',
  'ANTIBIOGRAMA',
  'LISTO_PARA_VALIDAR',
]);

const MICRO_CERRADAS = new Set(['VALIDADO', 'INFORMADO', 'CANCELADO']);

async function cargarMicrosConEstados(
  base: Parameters<typeof listEstudiosMicrobiologia>[0],
  microEstadosFiltro: string[] | null,
  signal?: AbortSignal
): Promise<Awaited<ReturnType<typeof listEstudiosMicrobiologia>>> {
  if (microEstadosFiltro && microEstadosFiltro.length > 1) {
    const batches = await Promise.all(
      microEstadosFiltro.map((est) =>
        listEstudiosMicrobiologia({ ...base, estado: est }, signal)
      )
    );
    const seen = new Set<number>();
    const out: Awaited<ReturnType<typeof listEstudiosMicrobiologia>> = [];
    for (const batch of batches) {
      for (const e of batch) {
        if (!seen.has(e.id)) {
          seen.add(e.id);
          out.push(e);
        }
      }
    }
    return out;
  }
  return listEstudiosMicrobiologia(
    microEstadosFiltro?.length === 1 ? { ...base, estado: microEstadosFiltro[0] } : base,
    signal
  );
}

const OrdenesLims: React.FC = () => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  /** Filtros UI recordados en memoria React al volver de «Ver» (nunca filas ni resultados). */
  const { inicial: filtrosPrevios, recordar: recordarFiltros } =
    useListadoLimsRetorno<FiltrosOrdenesLims>('ordenes');
  const [rows, setRows] = useState<PendientePedidoRow[]>([]);
  const [loading, setLoading] = useState(true);
  /** Descarta respuestas viejas si cambian filtros mientras un fetch sigue en vuelo. */
  const loadSeqRef = useRef(0);
  const loadAbortRef = useRef<AbortController | null>(null);
  const [filtroNumero, setFiltroNumero] = useState(() => filtrosPrevios?.filtroNumero ?? '');
  const [filtroNumeroDebounced, setFiltroNumeroDebounced] = useState(
    () => filtrosPrevios?.filtroNumero ?? ''
  );
  const [filtroPaciente, setFiltroPaciente] = useState(() => filtrosPrevios?.filtroPaciente ?? '');
  const [filtroPacienteDebounced, setFiltroPacienteDebounced] = useState(
    () => filtrosPrevios?.filtroPaciente ?? ''
  );
  const [filtroDeterminacion, setFiltroDeterminacion] = useState<DeterminacionFiltro | null>(
    () => filtrosPrevios?.filtroDeterminacion ?? null
  );
  const [diaSeleccionado, setDiaSeleccionado] = useState(() =>
    filtrosPrevios?.dia ? parseFechaLocal(filtrosPrevios.dia) : startOfLocalDay()
  );
  const [diasPestanas, setDiasPestanas] = useState(
    () => filtrosPrevios?.diasPestanas ?? DIAS_PESTANAS_INICIAL
  );
  const [modoLista, setModoLista] = useState<ModoLista>(() => filtrosPrevios?.modoLista ?? 'dia');
  const [imprimiendoListado, setImprimiendoListado] = useState(false);
  const [dialogPedidosOpen, setDialogPedidosOpen] = useState(false);
  const [countSinFinalizar, setCountSinFinalizar] = useState<number | null>(null);
  const [compacto, setCompacto] = useState(() => filtrosPrevios?.compacto ?? false);

  const allowed = canAccessLimsOrdenes(currentUser);
  const vistaLimitada = isLimsOperativaLimitada(currentUser);
  const puedeObraSocial = canOperateLims(currentUser);
  const modoBusqueda = !vistaLimitada && modoLista === 'busqueda';

  const [estadoFiltro, setEstadoFiltro] = useState<string>(() => filtrosPrevios?.estadoFiltro ?? '');

  const fechaApi = formatFechaLocal(diaSeleccionado);
  const interpNumero = useMemo(
    () => interpretarNumeroOrden(filtroNumeroDebounced),
    [filtroNumeroDebounced]
  );
  const qPaciente = filtroPacienteDebounced.trim();
  const busquedaPorProtocolo = interpNumero.tipo === 'exacto';
  const busquedaPorPaciente = !busquedaPorProtocolo && qPaciente.length > 0;
  const busquedaPorDeterminacion = filtroDeterminacion != null;
  const hayBusquedaTexto = busquedaPorProtocolo || busquedaPorPaciente || busquedaPorDeterminacion;
  const etiquetaDeterminacion = filtroDeterminacion ? labelDeterminacion(filtroDeterminacion) : '';
  /** Parámetros API del filtro por determinación (solo lab clínico). */
  const determinacionParams = useMemo((): Pick<
    NonNullable<Parameters<typeof listSolicitudesExamen>[0]>,
    'tipo_examen' | 'panel'
  > => {
    if (!filtroDeterminacion) return {};
    return filtroDeterminacion.tipo === 'panel'
      ? { panel: filtroDeterminacion.id }
      : { tipo_examen: filtroDeterminacion.id };
  }, [filtroDeterminacion]);
  /** En solapa Búsqueda + texto: puede traer finalizadas. */
  const busquedaGlobal = modoBusqueda && hayBusquedaTexto;

  const estadosFiltroOpciones = modoBusqueda
    ? busquedaGlobal
      ? ESTADOS_TODOS
      : ESTADOS_ABIERTAS
    : vistaLimitada
      ? (['FINALIZADO'] as const)
      : ESTADOS_BANDEJA;

  const diasTabs = useMemo(() => buildDiasLaboratorio(diasPestanas), [diasPestanas]);
  const tabValue = modoBusqueda ? BUSQUEDA_TAB : fechaApi;

  useEffect(() => {
    const t = window.setTimeout(() => setFiltroNumeroDebounced(filtroNumero), 300);
    return () => window.clearTimeout(t);
  }, [filtroNumero]);

  useEffect(() => {
    const t = window.setTimeout(() => setFiltroPacienteDebounced(filtroPaciente), 350);
    return () => window.clearTimeout(t);
  }, [filtroPaciente]);

  const refreshCountAbiertas = useCallback(
    async (signal?: AbortSignal) => {
      if (!allowed || vistaLimitada) return;
      try {
        const [labN, microN] = await Promise.all([
          countSolicitudesExamen({ cola: 'abiertas' }, signal),
          countEstudiosMicrobiologia({ cola: 'abiertas' }, signal),
        ]);
        if (signal?.aborted) return;
        setCountSinFinalizar(labN + microN);
      } catch {
        /* silencioso: el badge es auxiliar */
      }
    },
    [allowed, vistaLimitada]
  );

  const load = useCallback(async () => {
    if (!allowed) return;
    const seq = ++loadSeqRef.current;
    loadAbortRef.current?.abort();
    const ac = new AbortController();
    loadAbortRef.current = ac;
    const signal = ac.signal;
    setLoading(true);

    const commitRows = async (base: PendientePedidoRow[]) => {
      if (seq !== loadSeqRef.current) return;
      setRows(base.map((r) => ({ ...r, iqcStatus: r.iqcStatus ?? ('na' as const) })));
      const enriched = await attachIqcStatusToRows(base);
      if (seq !== loadSeqRef.current) return;
      setRows(enriched);
    };

    try {
      let labs: Awaited<ReturnType<typeof listSolicitudesExamen>>;
      let micros: Awaited<ReturnType<typeof listEstudiosMicrobiologia>> = [];

      // ——— Solapa BÚSQUEDA ———
      if (modoBusqueda) {
        if (busquedaPorProtocolo && interpNumero.tipo === 'exacto') {
          const [labsRes, microsRes] = await Promise.all([
            listSolicitudesExamen(
              {
                numero: interpNumero.numero,
                estado: estadoFiltro || undefined,
                ...determinacionParams,
              },
              signal
            ),
            busquedaPorDeterminacion
              ? Promise.resolve([])
              : listEstudiosMicrobiologia(
                  {
                    numero: interpNumero.numero,
                    estado: estadoFiltro || undefined,
                  },
                  signal
                ).catch(() => []),
          ]);
          labs = labsRes;
          micros = microsRes;
          await commitRows(
            sortPedidosPorNumero([
              ...labs.map(mapLabToPendiente),
              ...micros.map(mapMicroToPendiente),
            ])
          );
        } else if (busquedaPorPaciente || busquedaPorDeterminacion) {
          const labParams: Parameters<typeof listSolicitudesExamen>[0] = {
            ...determinacionParams,
          };
          if (busquedaPorPaciente) {
            labParams.search = qPaciente;
          }
          const microParams: Parameters<typeof listEstudiosMicrobiologia>[0] = {
            search: qPaciente,
          };
          if (estadoFiltro) {
            labParams.estado = estadoFiltro;
          }
          const [labsRes, microsRes] = await Promise.all([
            listSolicitudesExamen(labParams, signal),
            busquedaPorDeterminacion
              ? Promise.resolve([])
              : cargarMicrosConEstados(
                  microParams,
                  estadoFiltro ? estadosMicroDesdeFiltroLab(estadoFiltro) : null,
                  signal
                ).catch(() => []),
          ]);
          labs = labsRes;
          micros = microsRes;
          let microRows = micros.map(mapMicroToPendiente);
          if (estadoFiltro) {
            const allowedMicro = estadosMicroDesdeFiltroLab(estadoFiltro);
            if (allowedMicro) {
              microRows = microRows.filter((r) => allowedMicro.includes(r.estado));
            }
          }
          await commitRows(
            sortPedidosPorNumero([...labs.map(mapLabToPendiente), ...microRows])
          );
        } else {
          // Sin texto: solo no finalizadas / no canceladas.
          const estadoAbierto =
            estadoFiltro &&
            ESTADOS_ABIERTAS.includes(estadoFiltro as (typeof ESTADOS_ABIERTAS)[number])
              ? estadoFiltro
              : '';
          const labParams: Parameters<typeof listSolicitudesExamen>[0] = estadoAbierto
            ? { estado: estadoAbierto }
            : { cola: 'abiertas' };
          const microParams: Parameters<typeof listEstudiosMicrobiologia>[0] = estadoAbierto
            ? {}
            : { cola: 'abiertas' };
          const microEstadosFiltro = estadoAbierto
            ? estadosMicroDesdeFiltroLab(estadoAbierto)
            : null;

          const [labsRes, microsRes] = await Promise.all([
            listSolicitudesExamen(labParams, signal),
            cargarMicrosConEstados(microParams, microEstadosFiltro, signal).catch(() => []),
          ]);
          labs = labsRes;
          micros = microsRes;
          let microRows = micros.map(mapMicroToPendiente);
          if (microEstadosFiltro) {
            microRows = microRows.filter((r) => microEstadosFiltro.includes(r.estado));
          } else {
            microRows = microRows.filter((r) => MICRO_ABIERTAS.has(r.estado));
          }
          microRows = microRows.filter((r) => !MICRO_CERRADAS.has(r.estado));
          await commitRows(
            sortPedidosPorNumero([
              ...labs
                .filter((l) => l.estado !== 'FINALIZADO' && l.estado !== 'CANCELADO')
                .map(mapLabToPendiente),
              ...microRows,
            ])
          );
        }
        void refreshCountAbiertas(signal);
        return;
      }

      // ——— Solapas por día: solo ese día (búsqueda acotada al día) ———
      const labDay: Parameters<typeof listSolicitudesExamen>[0] = {
        fecha_muestra: fechaApi,
        estado: estadoFiltro || undefined,
        ...determinacionParams,
      };
      const microDay: Parameters<typeof listEstudiosMicrobiologia>[0] = {
        fecha: fechaApi,
      };

      if (busquedaPorProtocolo && interpNumero.tipo === 'exacto') {
        labDay.numero = interpNumero.numero;
        microDay.numero = interpNumero.numero;
      } else if (busquedaPorPaciente) {
        labDay.search = qPaciente;
        microDay.search = qPaciente;
      }

      const [labsRes, microsRes] = await Promise.all([
        listSolicitudesExamen(labDay, signal),
        busquedaPorDeterminacion
          ? Promise.resolve([])
          : listEstudiosMicrobiologia(microDay, signal).catch(() => []),
      ]);
      labs = labsRes;
      micros = microsRes;
      let microRows = micros
        .filter((e) => MICRO_EN_BANDEJA.has(e.estado))
        .map(mapMicroToPendiente);
      if (vistaLimitada) {
        microRows = microRows.filter((r) =>
          r.estado === 'VALIDADO' || r.estado === 'INFORMADO'
        );
      } else if (estadoFiltro) {
        if (estadoFiltro === 'FINALIZADO') {
          microRows = microRows.filter(
            (r) => r.estado === 'VALIDADO' || r.estado === 'INFORMADO'
          );
        } else {
          const allowedMicro = estadosMicroDesdeFiltroLab(estadoFiltro);
          microRows = allowedMicro
            ? microRows.filter((r) => allowedMicro.includes(r.estado))
            : [];
        }
      }
      await commitRows(
        sortPedidosPorNumero([...labs.map(mapLabToPendiente), ...microRows])
      );
      void refreshCountAbiertas(signal);
    } catch (e) {
      if (signal.aborted || seq !== loadSeqRef.current) return;
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrdenes));
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, [
    allowed,
    busquedaPorDeterminacion,
    busquedaPorPaciente,
    busquedaPorProtocolo,
    determinacionParams,
    estadoFiltro,
    fechaApi,
    interpNumero,
    modoBusqueda,
    qPaciente,
    refreshCountAbiertas,
    vistaLimitada,
  ]);

  useEffect(() => {
    void load();
    return () => {
      loadAbortRef.current?.abort();
    };
  }, [load]);

  const filtradas = rows;

  const etiquetaVista = modoBusqueda
    ? 'Búsqueda'
    : labelDiaOrden(diaSeleccionado);

  const imprimirListado = async () => {
    if (!filtradas.length) return;
    setImprimiendoListado(true);
    try {
      const blob = await getListadoOrdenesDiaPdfBlob(
        filtradas.map((r) => ({ tipo: r.tipo, id: r.id })),
        modoBusqueda ? formatFechaLocal(startOfLocalDay()) : fechaApi
      );
      await printPdfBlob(blob);
    } catch (e) {
      toast.error(formatLimsPdfDownloadError(e));
    } finally {
      setImprimiendoListado(false);
    }
  };

  const handleTabChange = (_: React.SyntheticEvent, v: string) => {
    if (v === BUSQUEDA_TAB) {
      setModoLista('busqueda');
      setEstadoFiltro((prev) =>
        prev && ESTADOS_ABIERTAS.includes(prev as (typeof ESTADOS_ABIERTAS)[number])
          ? prev
          : ''
      );
      return;
    }
    setModoLista('dia');
    setEstadoFiltro(vistaLimitada ? 'FINALIZADO' : '');
    setDiaSeleccionado(parseFechaLocal(v));
  };

  const handleFechaManual = (iso: string) => {
    if (!iso) return;
    const d = parseFechaLocal(iso);
    setModoLista('dia');
    setEstadoFiltro(vistaLimitada ? 'FINALIZADO' : '');
    setDiaSeleccionado(d);
    setDiasPestanas((n) => diasVisiblesParaIncluir(d, n));
  };

  const onVer = (row: PendientePedidoRow) => {
    recordarFiltros({
      filtroNumero,
      filtroPaciente,
      filtroDeterminacion,
      dia: fechaApi,
      diasPestanas,
      modoLista,
      estadoFiltro,
      compacto,
    });
    if (row.tipo === 'MICROBIOLOGIA') {
      navigate(
        `/laboratorio/microbiologia/estudios/${row.id}`,
        withNavBack('/laboratorio/ordenes', '← Volver al listado')
      );
      return;
    }
    navigate(
      `/laboratorio/ordenes/${row.id}`,
      withNavBack('/laboratorio/ordenes', '← Volver al listado')
    );
  };

  if (!allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>No tiene permisos para acceder al módulo de órdenes LIMS.</Typography>
      </Box>
    );
  }

  // «hoy» / «ayer» / «el lun 3 dic»: evita «el Hoy» / «el Ayer» en las frases.
  const etiquetaDia = labelDiaOrden(diaSeleccionado);
  const cuandoDia =
    etiquetaDia === 'Hoy' ? 'hoy' : etiquetaDia === 'Ayer' ? 'ayer' : `el ${etiquetaDia}`;
  const deDia =
    etiquetaDia === 'Hoy' ? 'de hoy' : etiquetaDia === 'Ayer' ? 'de ayer' : `del ${etiquetaDia}`;

  const textoContexto =
    modoBusqueda && busquedaPorProtocolo && interpNumero.tipo === 'exacto'
      ? `Búsqueda global · protocolo ${interpNumero.numero}${
          busquedaPorDeterminacion ? ` · con ${etiquetaDeterminacion}` : ''
        }.`
      : modoBusqueda && (busquedaPorPaciente || busquedaPorDeterminacion)
        ? `Búsqueda global${busquedaPorPaciente ? ` por paciente «${qPaciente}»` : ''}${
            busquedaPorDeterminacion ? ` · órdenes con ${etiquetaDeterminacion}` : ''
          } (incluye finalizadas).`
        : modoBusqueda
          ? 'Búsqueda: órdenes sin finalizar (todos los días). Extracción y etiquetas en '
          : hayBusquedaTexto
            ? `Filtro sobre los pedidos ${deDia}.`
            : vistaLimitada
              ? `Pedidos finalizados / informados con actividad ${cuandoDia}. Las pendientes de recepción están en `
              : `Lab clínico (muestra tomada) y microbiología (recibidos) ${cuandoDia}. Pendientes de recepción en `;

  return (
    <Box sx={{ width: '100%', minWidth: 0 }} data-demo="page-lims-ordenes">
      <LimsSubNav activo="ordenes" />
      <LimsPageHeader
        titulo="Órdenes LIMS"
        contexto={
          <>
            {textoContexto}
            {!hayBusquedaTexto && (
              <>
                <Button
                  size="small"
                  sx={{ p: 0, minWidth: 0, verticalAlign: 'baseline', textTransform: 'none' }}
                  onClick={() => navigate('/laboratorio/pendientes')}
                >
                  Pendientes
                </Button>
                .
              </>
            )}
          </>
        }
        acciones={
          puedeObraSocial ? (
            <>
              <Button
                variant="outlined"
                onClick={imprimirListado}
                disabled={loading || imprimiendoListado || filtradas.length === 0}
                startIcon={
                  imprimiendoListado ? <CircularProgress size={16} /> : <PrintOutlined fontSize="small" />
                }
              >
                Imprimir listado
              </Button>
              <Button
                variant="contained"
                disableElevation
                onClick={() => setDialogPedidosOpen(true)}
                disabled={loading || filtradas.length === 0}
                startIcon={<LibraryBooksOutlined fontSize="small" />}
              >
                Imprimir pedidos
              </Button>
            </>
          ) : null
        }
      />

      {/* Día de toma / recepción o Búsqueda (sin tarjeta: barra liviana). */}
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: 1,
          pb: 1.25,
          mb: 1.5,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ fontWeight: 600, flexBasis: '100%', lineHeight: 1.2 }}
        >
          {modoBusqueda ? 'Búsqueda' : 'Día de toma / recepción'}
        </Typography>
        <Box sx={{ flex: '1 1 420px', minWidth: 0 }}>
        <Tabs
          value={tabValue}
          onChange={handleTabChange}
          variant="scrollable"
          scrollButtons="auto"
          aria-label={modoBusqueda ? 'Búsqueda' : 'Día de toma / recepción'}
          sx={limsPillTabsSx}
        >
          {!vistaLimitada && (
            <Tab
              value={BUSQUEDA_TAB}
              icon={<SearchOutlined fontSize="small" />}
              iconPosition="start"
              label={
                <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.75 }}>
                  Búsqueda
                  <Box
                    component="span"
                    sx={{
                      fontSize: '0.7rem',
                      fontWeight: 600,
                      color: 'text.secondary',
                      bgcolor: 'action.hover',
                      borderRadius: '6px',
                      px: 0.75,
                      py: 0.1,
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {countSinFinalizar == null
                      ? '… sin finalizar'
                      : `${countSinFinalizar} sin finalizar`}
                  </Box>
                </Box>
              }
            />
          )}
          {diasTabs.map((d) => {
            const key = formatFechaLocal(d);
            return <Tab key={key} value={key} label={labelDiaOrden(d)} />;
          })}
        </Tabs>
        </Box>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, alignItems: 'center', ml: 'auto' }}>
          <Button
            size="small"
            onClick={() => setDiasPestanas((n) => n + 7)}
            startIcon={<AddOutlined fontSize="small" />}
            sx={{ textTransform: 'none' }}
          >
            Ver más días
          </Button>
          <TextField
            type="date"
            size="small"
            label="Ir a fecha"
            value={fechaApi}
            onChange={(e) => handleFechaManual(e.target.value)}
            InputLabelProps={{ shrink: true }}
            sx={{ width: 170 }}
          />
        </Box>
      </Box>

      {/* Filtros: Número, Paciente o DNI, Determinación, Estado. */}
      <Box
        role="search"
        aria-label="Filtros de órdenes"
        sx={{
          // Grilla: la ayuda de cada campo queda en su flujo (no se superpone con el siguiente).
          display: 'grid',
          gridTemplateColumns: {
            xs: 'minmax(0, 1fr)',
            sm: 'repeat(2, minmax(0, 1fr))',
            md: 'minmax(120px, 0.85fr) minmax(128px, 1.1fr) minmax(202px, 1.4fr) minmax(150px, 1fr) auto',
            lg: 'minmax(130px, 170px) minmax(0, 1.3fr) minmax(0, 1.2fr) minmax(150px, 200px) auto',
          },
          columnGap: { xs: 1, sm: 1.5, md: 1, lg: 1.5 },
          rowGap: 1.25,
          '@media (min-width: 360px) and (max-width: 599.95px)': {
            gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
            rowGap: 1,
          },
          alignItems: 'start',
          pb: 1.5,
          mb: 0.5,
          '& > .MuiTextField-root, & > .MuiAutocomplete-root, & > .MuiFormControl-root': {
            width: '100%',
            minWidth: 0,
            m: 0,
          },
          '& .MuiFormHelperText-root': {
            mx: 0,
            mt: 0.25,
            lineHeight: 1.25,
            whiteSpace: 'normal',
            overflowWrap: 'anywhere',
          },
        }}
      >
        <TextField
          size="small"
          label="Número"
          value={filtroNumero}
          onChange={(e) => setFiltroNumero(e.target.value)}
          placeholder="130"
          helperText={`Otro año: ${new Date().getFullYear() - 1}-00130`}
          inputProps={{ inputMode: 'numeric', 'aria-label': 'Número de protocolo' }}
        />
        <TextField
          size="small"
          label="Paciente"
          value={filtroPaciente}
          onChange={(e) => setFiltroPaciente(e.target.value)}
          placeholder="Apellido o DNI"
          helperText={
            modoBusqueda
              ? 'Global (incluye finalizadas)'
              : 'Solo en este día'
          }
          disabled={busquedaPorProtocolo}
          inputProps={{ 'aria-label': 'Buscar paciente' }}
        />
        <DeterminacionFiltroAutocomplete
          value={filtroDeterminacion}
          onChange={setFiltroDeterminacion}
        />
        <FormControl size="small">
          <InputLabel id="ordenes-lims-estado">Estado</InputLabel>
          <Select
            labelId="ordenes-lims-estado"
            label="Estado"
            value={estadoFiltro}
            onChange={(e) => setEstadoFiltro(e.target.value as string)}
            disabled={vistaLimitada}
            sx={{ '& .MuiSelect-select': { whiteSpace: 'normal' } }}
          >
            {!vistaLimitada && (
              <MenuItem value="">
                {modoBusqueda
                  ? busquedaGlobal
                    ? 'Todos'
                    : 'Sin finalizar'
                  : 'Todos (con muestra)'}
              </MenuItem>
            )}
            {estadosFiltroOpciones.map((s) => (
              <MenuItem key={s} value={s}>
                {labelEstadoOrdenLims(s)}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: 1,
            minHeight: 40,
            gridColumn: { xs: '1 / -1', md: 'auto' },
          }}
        >
          <Button
            variant="outlined"
            onClick={load}
            disabled={loading}
            startIcon={<RefreshOutlined fontSize="small" />}
          >
            Actualizar
          </Button>
          <Chip size="small" label={`${filtradas.length} pedido(s)`} variant="outlined" />
        </Box>
      </Box>

      <ImprimirPedidosDialog
        open={dialogPedidosOpen}
        onClose={() => setDialogPedidosOpen(false)}
        rows={filtradas}
        diaLabel={etiquetaVista}
      />

      <Paper variant="outlined" sx={{ borderRadius: '12px', overflow: 'hidden' }}>
        {loading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
            <CircularProgress aria-label="Cargando órdenes" />
          </Box>
        ) : (
          <OrdenesLimsTabla
            rows={filtradas}
            emptyMessage={
              busquedaPorDeterminacion
                ? modoBusqueda
                  ? `Sin órdenes con ${etiquetaDeterminacion}${busquedaPorPaciente ? ' para ese paciente' : ''}.`
                  : `Sin órdenes con ${etiquetaDeterminacion} ${cuandoDia}.`
                : busquedaPorProtocolo
                ? modoBusqueda
                  ? 'Sin pedidos con ese número.'
                  : `Sin pedidos con ese número ${cuandoDia}.`
                : busquedaPorPaciente
                  ? modoBusqueda
                    ? 'Sin pedidos para ese paciente.'
                    : `Sin pedidos para ese paciente ${cuandoDia}.`
                  : modoBusqueda
                    ? 'Sin órdenes abiertas (sin finalizar).'
                    : `Sin pedidos ${cuandoDia}.`
            }
            mostrarIndiceDia={modoLista === 'dia'}
            determinacionResaltada={etiquetaDeterminacion || undefined}
            onVer={onVer}
            puedeObraSocial={puedeObraSocial}
            mostrarCobertura={puedeObraSocial}
            onObraSocialSaved={load}
            abrirConClicFila
            compacto={compacto}
          />
        )}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 1,
            px: 2,
            py: 0.75,
            borderTop: 1,
            borderColor: 'divider',
          }}
        >
          <Typography variant="caption" color="text.secondary">
            {loading ? 'Cargando…' : `${filtradas.length} pedido(s)`}
          </Typography>
          <Button
            size="small"
            color="inherit"
            aria-pressed={compacto}
            onClick={() => setCompacto((c) => !c)}
            startIcon={compacto ? <CheckOutlined fontSize="small" /> : <ViewAgendaOutlined fontSize="small" />}
            sx={{
              textTransform: 'none',
              color: compacto ? 'primary.main' : 'text.secondary',
              bgcolor: compacto ? 'action.selected' : 'transparent',
            }}
          >
            Compactar filas
          </Button>
        </Box>
      </Paper>
    </Box>
  );
};

export default OrdenesLims;
