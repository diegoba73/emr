import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Checkbox,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControl,
  FormControlLabel,
  FormGroup,
  InputLabel,
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Select,
  Stack,
  TextField,
  ThemeProvider,
  Typography,
} from '@mui/material';
import toast from 'react-hot-toast';
import { apiService } from '../../services/api';
import { useData } from '../../contexts/DataContext';
import type { Medico } from '../../types';
import { getCurrentMedicoId } from '../../utils/turnoPermissions';
import {
  canCreateMedico,
  canEditDatosClinicosPaciente,
  canUpdatePacienteDemographics,
  esEdicionLimitadaPaciente,
  isMedicoSoloAmbulatorio,
} from '../../utils/permissions';
import { canOperateLims, canSelectMedicoPedidoLims } from '../../utils/limsAccess';
import { createMedico, getEspecialidades } from '../../services/apiService';
import type { Especialidad } from '../../types';
import {
  agregarExamenesSolicitudLims,
  createPedidoCompletoLims,
  createSolicitudExamenLims,
  getEnsayosRecientesInternacion,
  getOrdenAbiertaPaciente,
  getRepeticionControlCandidatos,
  getRestriccionesEnsayosPaciente,
  getTiposExamenMap,
  listMaterialesPedidoLims,
  listPanelesLims,
  type RepeticionControlResponse,
  type RestriccionesEnsayosLims,
} from '../../services/limsApi';
import {
  listTiposCultivoMicro,
  listTiposMuestraMicro,
} from '../../services/limsMicroApi';
import type { Paciente } from '../../types';
import type {
  EnsayoRecienteInternacionLims,
  LimsPanelExamen,
  LimsTipoExamen,
  MaterialPedidoLims,
  OrigenSolicitudLims,
  TipoCultivoMicrobiologia,
  TipoMuestraMicrobiologia,
} from '../../types/lims';
import { formatPacienteLabel, formatPacienteObraSocial } from '../../utils/pacienteFormat';
import PacienteOrdenResumen, { firmaCobertura } from './PacienteOrdenResumen';
import UltimosResultadosPaciente from './UltimosResultadosPaciente';
import { pacienteFichaAnalisisPath } from '../../utils/navBack';
import ObraSocialPedidoFields, {
  mismoValorPedido,
  type ObraSocialPedidoValue,
  valorPedidoDesdePaciente,
} from './ObraSocialPedidoFields';
import {
  ORIGEN_SOLICITUD_LIMS_OPTIONS,
  esOrigenAmbulatorioExterno,
  esOrigenInternacion,
} from '../../utils/limsOrigenSolicitud';
import {
  esOrigenCatalogoGuardia,
  filtrarExamenesGuardia,
  filtrarPanelesGuardia,
  MENSAJE_CATALOGO_GUARDIA,
} from '../../utils/limsCatalogoGuardia';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../utils/apiError';
import {
  clinicalDrawerDialogProps,
  scrollableClinicalDialogActionsSx,
  scrollableClinicalDialogContentSx,
  scrollableClinicalDialogPaperSx,
  useClinicalDrawerDialogTheme,
  Z_DIALOG_OVER_CLINICAL_DRAWER,
} from '../../utils/layerZIndex';
import { useSolicitudAnalisisSelection } from './SolicitudAnalisisPapelForm';
import SolicitudAnalisisMaterialesForm, {
  RESUMEN_SELECCION_RESERVA_SCROLL_PX,
} from './SolicitudAnalisisMaterialesForm';
import { type MicroPedidoItem } from './SolicitudMicrobiologiaForm';
import { addLocalDays, formatFechaLocal, startOfLocalDay } from '../../utils/limsOrdenesFecha';
import {
  cultivosCodigosAutoPreselect,
  cultivosCodigosDeMateriales,
  muestraPreferidaPorCultivoDeMateriales,
  syncMicroItemsConMateriales,
} from '../../utils/limsMaterialesMicro';
import {
  materialCodigoParaCultivo as materialCodigoParaCultivoCatalog,
  materialesPedidoEfectivos,
  resolverMaterialesSeleccionados,
} from '../../utils/limsMaterialesPedidoCatalog';
import {
  collectAvisosFrecuencia,
  mensajeBloqueoExamen,
  puedeOmitirRestriccionFrecuenciaEnsayos,
  TEXTO_LAB_PUEDE_QUITAR_ENSAYOS,
  type AvisoFrecuenciaItem,
} from '../../utils/limsRestriccionesEnsayos';
import {
  agruparParaPedidoCompleto,
  particionarSeleccionPorMateriales,
} from '../../utils/limsParticionMateriales';
import { avisar } from '../common/ConfirmDialog';

export interface DraftMicroPayload {
  items: Array<{
    tipo_cultivo_id: number;
    tipo_muestra_micro_id: number;
    cultivo_nombre: string;
    muestra_nombre: string;
    material_pedido?: string;
  }>;
  observaciones?: string;
  fecha_programada_toma: string;
  material_pedido?: string;
}

export interface NuevaOrdenLimsDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (ordenId: number) => void;
  onCreatedMicro?: (estudioIds: number[]) => void;
  /** Paciente preseleccionado (p. ej. desde consulta). */
  pacienteInicial?: Paciente | null;
  /** Solo para restricciones de ensayos (agregar a orden sin ficha completa). */
  pacienteId?: number | null;
  consultaHcId?: number;
  medicoId?: number | null;
  /** Si true, solo agrega al borrador vía callback en lugar de POST inmediato. */
  draftMode?: boolean;
  onAddDraft?: (payload: {
    examenes_ids: number[];
    paneles_ids: number[];
    examenes_labels: string[];
    paneles_labels: string[];
    examenes_codigos?: string[];
    paneles_codigos?: string[];
    observaciones?: string;
    fecha_programada_toma: string;
    material_pedido: string;
    materiales_unificados?: string[];
  }) => void;
  onAddDraftMicro?: (payload: DraftMicroPayload) => void;
  /** Si se setea, agrega exámenes a esa orden abierta en lugar de crear una nueva. */
  agregarAOrdenId?: number | null;
  agregarAOrdenNumero?: string | null;
  /** Origen clínico preseleccionado (p. ej. INTERNACION_UCO desde revista). */
  origenInicial?: OrigenSolicitudLims | null;
}

const NuevaOrdenLimsDialog: React.FC<NuevaOrdenLimsDialogProps> = ({
  open,
  onClose,
  onCreated,
  onCreatedMicro,
  pacienteInicial = null,
  pacienteId = null,
  consultaHcId,
  medicoId,
  draftMode = false,
  onAddDraft,
  onAddDraftMicro,
  agregarAOrdenId = null,
  agregarAOrdenNumero = null,
  origenInicial = null,
}) => {
  const dialogTheme = useClinicalDrawerDialogTheme();
  const soloLab = Boolean(agregarAOrdenId);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [mergeConfirm, setMergeConfirm] = useState<{
    id: number;
    numero: string | null;
  } | null>(null);
  const [pendingSubmit, setPendingSubmit] = useState<'draft' | 'create' | 'agregar' | null>(
    null
  );
  const [ensayosRecientesInternacion, setEnsayosRecientesInternacion] = useState<
    EnsayoRecienteInternacionLims[]
  >([]);
  const [sugerenciaConfirm, setSugerenciaConfirm] = useState<
    EnsayoRecienteInternacionLims[] | null
  >(null);
  const [sugerenciaSelectedIds, setSugerenciaSelectedIds] = useState<Set<number>>(
    () => new Set()
  );
  const [repeticionMode, setRepeticionMode] = useState(false);
  const [repeticionInfo, setRepeticionInfo] = useState<RepeticionControlResponse | null>(null);
  const [selectedRepeticionIds, setSelectedRepeticionIds] = useState<Set<number>>(() => new Set());
  const [restriccionesEnsayos, setRestriccionesEnsayos] = useState<RestriccionesEnsayosLims>({});
  const [avisosConfirm, setAvisosConfirm] = useState<AvisoFrecuenciaItem[] | null>(null);
  const skipAvisosRef = useRef(false);
  const { currentUser } = useData();
  const omiteRestriccionesEnsayos = puedeOmitirRestriccionFrecuenciaEnsayos(currentUser?.rol);
  const soloAmbulatorio = isMedicoSoloAmbulatorio(currentUser);
  /** Médico (sin elegir solicitante): siempre a su nombre → sin orígenes de médico externo. */
  const soloPedidoPropio = !canSelectMedicoPedidoLims(currentUser);
  const origenOptions = ORIGEN_SOLICITUD_LIMS_OPTIONS.filter((opt) => {
    if (soloPedidoPropio && opt.group === 'Ambulatorio externo') return false;
    if (soloAmbulatorio) return opt.group === 'Ambulatorio' || opt.group === 'Ambulatorio externo';
    return true;
  });
  const [examenes, setExamenes] = useState<LimsTipoExamen[]>([]);
  const [paneles, setPaneles] = useState<LimsPanelExamen[]>([]);
  const [materialesPedido, setMaterialesPedido] = useState<MaterialPedidoLims[]>([]);
  const [selectedMaterialCodigos, setSelectedMaterialCodigos] = useState<string[]>([]);
  const [cultivos, setCultivos] = useState<TipoCultivoMicrobiologia[]>([]);
  const [tiposMuestraMicro, setTiposMuestraMicro] = useState<TipoMuestraMicrobiologia[]>([]);
  const [microItems, setMicroItems] = useState<MicroPedidoItem[]>([]);
  const [observaciones, setObservaciones] = useState('');
  const [observacionesMicro, setObservacionesMicro] = useState('');
  const [fechaProgramadaToma, setFechaProgramadaToma] = useState(() =>
    formatFechaLocal(startOfLocalDay())
  );

  const [paciente, setPaciente] = useState<Paciente | null>(pacienteInicial);
  const [pacienteQuery, setPacienteQuery] = useState('');
  const [pacienteOptions, setPacienteOptions] = useState<Paciente[]>([]);
  const [searchingPaciente, setSearchingPaciente] = useState(false);
  const [obraSocialPedido, setObraSocialPedido] = useState<ObraSocialPedidoValue>({
    afiliacionId: null,
    obra_social: '',
    numero_afiliado: '',
  });
  /**
   * Sube cuando la ficha editada cambia de cobertura (aunque sea el mismo paciente): remonta
   * los campos de OS del pedido y relee las restricciones de frecuencia.
   */
  const [coberturaVersion, setCoberturaVersion] = useState(0);
  /** Edición de la ficha sin releer todavía: no emitir con la cobertura anterior. */
  const [fichaPendiente, setFichaPendienteState] = useState(false);
  /** Restricciones/avisos de frecuencia en lectura: no enviar con los de otra cobertura. */
  const [restriccionesCargando, setRestriccionesCargandoState] = useState(false);
  // Refs: los confirmes (avisos, merge, sugerencia) llaman al envío desde closures viejas.
  const fichaPendienteRef = useRef(false);
  const restriccionesCargandoRef = useRef(false);
  const setFichaPendiente = useCallback((v: boolean) => {
    fichaPendienteRef.current = v;
    setFichaPendienteState(v);
  }, []);
  const setRestriccionesCargando = useCallback((v: boolean) => {
    restriccionesCargandoRef.current = v;
    setRestriccionesCargandoState(v);
  }, []);
  /** Sube cuando cambia la cobertura de la ficha (relee restricciones sin remontar la OS). */
  const [restriccionesVersion, setRestriccionesVersion] = useState(0);
  /** Consulta de orden abierta en curso (evita doble envío). */
  const [verificandoOrden, setVerificandoOrden] = useState(false);
  const verificandoOrdenRef = useRef(false);
  /**
   * Cambia con paciente, ficha, cobertura, datos del pedido, apertura o desmontaje:
   * invalida un envío que estaba esperando.
   */
  const envioTokenRef = useRef(0);
  const openRef = useRef(open);
  openRef.current = open;
  const [origenManual, setOrigenManual] = useState<OrigenSolicitudLims>('AMBULATORIO_ICPL');
  const [medicoExterno, setMedicoExterno] = useState('');
  const [medicoExternoMode, setMedicoExternoMode] = useState(false);
  /** Solo admin / laboratorio / bioquímico eligen médico; el resto (p. ej. médico) queda fijado. */
  const canSelectMedico = canSelectMedicoPedidoLims(currentUser);
  const lockMedico = !canSelectMedico;
  /** Repetición/control usa create granular (solo ROLES_LIMS_WRITE); el médico no. */
  const puedeRepeticionControl = canOperateLims(currentUser ?? null);
  const [medicoInterno, setMedicoInterno] = useState<Medico | null>(null);
  const [medicoQuery, setMedicoQuery] = useState('');
  const [medicoOptions, setMedicoOptions] = useState<Medico[]>([]);
  const [searchingMedico, setSearchingMedico] = useState(false);
  const [openNuevoMedico, setOpenNuevoMedico] = useState(false);
  const [nuevoMedicoSaving, setNuevoMedicoSaving] = useState(false);
  const [nuevoMedicoError, setNuevoMedicoError] = useState('');
  const [especialidades, setEspecialidades] = useState<Especialidad[]>([]);
  const [nuevoMedicoForm, setNuevoMedicoForm] = useState({
    nombre: '',
    apellido: '',
    matricula: '',
    especialidad_id: '',
  });
  const puedeAltaMedico = canCreateMedico(currentUser);
  const usarMedicoExterno =
    medicoExternoMode || esOrigenAmbulatorioExterno(origenManual);
  const resolveMedicoIdPedido = (): number | undefined => {
    if (lockMedico) return getCurrentMedicoId(currentUser);
    return medicoInterno?.id ?? medicoId ?? undefined;
  };

  const {
    selectedPanelesIds,
    selectedExamenesIds,
    togglePanel,
    toggleExamen,
    resetSelection,
    deselectMany,
    getSelectionArrays,
    hasSelection,
  } = useSolicitudAnalisisSelection({ examenes, paneles });

  useEffect(() => {
    if (!open) return;
    setPaciente(pacienteInicial ?? null);
    setObservaciones('');
    setObservacionesMicro('');
    setFechaProgramadaToma(formatFechaLocal(startOfLocalDay()));
    setMicroItems([]);
    setSelectedMaterialCodigos([]);
    setError('');
    setOrigenManual(origenInicial || 'AMBULATORIO_ICPL');
    setMedicoExterno('');
    setMedicoExternoMode(false);
    setMedicoInterno(null);
    setMedicoQuery('');
    setMedicoOptions([]);
    setRestriccionesEnsayos({});
    setRepeticionMode(false);
    setRepeticionInfo(null);
    setSelectedRepeticionIds(new Set());
    setEnsayosRecientesInternacion([]);
    setSugerenciaConfirm(null);
    setSugerenciaSelectedIds(new Set());
    setMergeConfirm(null);
    setPendingSubmit(null);
    setFichaPendiente(false);
    resetSelection();
  }, [open, pacienteInicial, origenInicial, resetSelection, setFichaPendiente]);

  // Prefetch ensayos recientes de internación (sugerencia al crear).
  useEffect(() => {
    if (!open || draftMode || repeticionMode) {
      setEnsayosRecientesInternacion([]);
      return;
    }
    if (!esOrigenInternacion(origenManual)) {
      setEnsayosRecientesInternacion([]);
      return;
    }
    const pid = paciente?.id ?? pacienteInicial?.id ?? pacienteId ?? null;
    if (!pid || !fechaProgramadaToma) {
      setEnsayosRecientesInternacion([]);
      return;
    }
    let cancelled = false;
    getEnsayosRecientesInternacion(pid, 7, fechaProgramadaToma)
      .then((data) => {
        if (!cancelled) setEnsayosRecientesInternacion(data.examenes || []);
      })
      .catch(() => {
        if (!cancelled) setEnsayosRecientesInternacion([]);
      });
    return () => {
      cancelled = true;
    };
  }, [
    open,
    draftMode,
    repeticionMode,
    origenManual,
    paciente?.id,
    pacienteInicial?.id,
    pacienteId,
    fechaProgramadaToma,
  ]);

  // Candidatos a repetición/control (orden INFORMADO_PARCIAL mismo día).
  useEffect(() => {
    if (!open || draftMode || agregarAOrdenId) {
      setRepeticionInfo(null);
      return;
    }
    const pid = paciente?.id ?? pacienteInicial?.id ?? null;
    if (!pid || !fechaProgramadaToma) {
      setRepeticionInfo(null);
      return;
    }
    let cancelled = false;
    getRepeticionControlCandidatos(pid, fechaProgramadaToma)
      .then((data) => {
        if (cancelled) return;
        setRepeticionInfo(data);
        if (!data.disponible) {
          setRepeticionMode(false);
          setSelectedRepeticionIds(new Set());
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRepeticionInfo(null);
          setRepeticionMode(false);
          setSelectedRepeticionIds(new Set());
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, draftMode, agregarAOrdenId, paciente?.id, pacienteInicial?.id, fechaProgramadaToma]);

  const toggleRepeticionExamen = (examenId: number) => {
    setSelectedRepeticionIds((prev) => {
      const next = new Set(prev);
      if (next.has(examenId)) next.delete(examenId);
      else next.add(examenId);
      return next;
    });
  };

  const enterRepeticionMode = (enabled: boolean) => {
    setRepeticionMode(enabled);
    setSelectedRepeticionIds(new Set());
    if (enabled) {
      resetSelection();
      setMicroItems([]);
      setError('');
    }
  };

  // Si solo llega pacienteId (agregar a orden), cargar ficha para mostrar obra social.
  useEffect(() => {
    if (!open || pacienteInicial) return;
    const pid = pacienteId ?? null;
    if (!pid) return;
    let cancelled = false;
    apiService
      .getPaciente(pid)
      .then((p) => {
        if (!cancelled) setPaciente(p);
      })
      .catch(() => {
        /* la orden sigue operativa aunque falle la ficha */
      });
    return () => {
      cancelled = true;
    };
  }, [open, pacienteId, pacienteInicial]);

  // Origen efectivo para bloqueo: al agregar a orden usa el de la orden (origenInicial).
  const origenParaRestricciones = agregarAOrdenId
    ? origenInicial || origenManual
    : origenManual;
  // Agrupación multi-material (ambulatorio): draft/consulta usan origenInicial o manual.
  const origenParaAgrupar = origenInicial || origenManual;

  useEffect(() => {
    // Soft avisos (bloqueado=false): se usan al enviar; no impiden tildar.
    if (!open || omiteRestriccionesEnsayos) {
      setRestriccionesEnsayos({});
      setRestriccionesCargando(false);
      return;
    }
    const pid = paciente?.id ?? pacienteInicial?.id ?? pacienteId ?? null;
    if (!pid) {
      setRestriccionesEnsayos({});
      setRestriccionesCargando(false);
      return;
    }
    let cancelled = false;
    // La selección no se toca; las restricciones previas quedan hasta que llegan las nuevas,
    // pero el envío espera (avisos de otra cobertura no sirven).
    setRestriccionesCargando(true);
    getRestriccionesEnsayosPaciente(pid, origenParaRestricciones)
      .then((data) => {
        if (!cancelled) setRestriccionesEnsayos(data || {});
      })
      .catch(() => {
        if (!cancelled) setRestriccionesEnsayos({});
      })
      .finally(() => {
        if (!cancelled) setRestriccionesCargando(false);
      });
    return () => {
      // Descarta respuestas fuera de orden (cambio de paciente, origen o cobertura).
      cancelled = true;
    };
  }, [
    open,
    omiteRestriccionesEnsayos,
    origenParaRestricciones,
    paciente?.id,
    pacienteInicial?.id,
    pacienteId,
    restriccionesVersion,
    setRestriccionesCargando,
  ]);

  const handleToggleExamen = useCallback(
    (id: number) => {
      if (selectedExamenesIds.has(id)) {
        toggleExamen(id);
        return;
      }
      const exam = examenes.find((e) => e.id === id);
      const msg = mensajeBloqueoExamen(exam?.codigo, restriccionesEnsayos);
      if (msg) {
        void avisar(msg, 'Estudio no disponible');
        return;
      }
      toggleExamen(id);
    },
    [examenes, restriccionesEnsayos, selectedExamenesIds, toggleExamen]
  );

  const handleTogglePanel = useCallback(
    (id: number) => {
      if (selectedPanelesIds.has(id)) {
        togglePanel(id);
        return;
      }
      const panel = paneles.find((p) => p.id === id);
      const msg = mensajeBloqueoExamen(panel?.codigo, restriccionesEnsayos);
      if (msg) {
        void avisar(msg, 'Estudio no disponible');
        return;
      }
      togglePanel(id);
    },
    [paneles, restriccionesEnsayos, selectedPanelesIds, togglePanel]
  );

  /** Misma fuente que el form (API o fallback): evita fallar hemocultivo/micro. */
  const catalogoMateriales = useMemo(
    () => materialesPedidoEfectivos(materialesPedido),
    [materialesPedido]
  );

  const materialesSeleccionados = useMemo(
    () =>
      resolverMaterialesSeleccionados(selectedMaterialCodigos, catalogoMateriales),
    [selectedMaterialCodigos, catalogoMateriales]
  );

  /**
   * Cultivos permitidos = unión de todos los materiales del pedido.
   * No auto-preselecciona cultivos (orina ≠ urocultivo automático): el operador los marca.
   */
  const cultivosPermitidos = useMemo(
    () => cultivosCodigosDeMateriales(materialesSeleccionados),
    [materialesSeleccionados]
  );

  const cultivosAutoPreselect = useMemo(
    () => cultivosCodigosAutoPreselect(materialesSeleccionados),
    [materialesSeleccionados]
  );

  const muestraPreferidaPorCultivo = useMemo(
    () => muestraPreferidaPorCultivoDeMateriales(materialesSeleccionados),
    [materialesSeleccionados]
  );

  useEffect(() => {
    if (soloLab) return;
    if (!cultivosPermitidos.length && !cultivosAutoPreselect.length) {
      setMicroItems((prev) => (prev.length ? [] : prev));
      return;
    }
    setMicroItems((prev) =>
      syncMicroItemsConMateriales(prev, {
        permitidos: cultivosPermitidos,
        autoPreselect: cultivosAutoPreselect,
        buildItem: (codigoCultivo) => {
          const cultivo = cultivos.find(
            (c) =>
              (c.codigo || '').toUpperCase() === codigoCultivo.toUpperCase() &&
              c.activo !== false
          );
          if (!cultivo) return null;
          const preferida =
            muestraPreferidaPorCultivo[cultivo.codigo] ||
            muestraPreferidaPorCultivo[cultivo.codigo.toUpperCase()];
          const muestra =
            (preferida &&
              tiposMuestraMicro.find(
                (t) => (t.codigo || '').toUpperCase() === preferida.toUpperCase()
              )) ||
            tiposMuestraMicro[0];
          if (!muestra) return null;
          return {
            key: `${cultivo.id}:${muestra.id}`,
            tipo_cultivo_id: cultivo.id,
            tipo_muestra_micro_id: muestra.id,
            cultivo_codigo: cultivo.codigo,
            cultivo_nombre: cultivo.nombre,
            muestra_nombre: muestra.nombre,
          };
        },
      })
    );
  }, [
    soloLab,
    cultivosPermitidos,
    cultivosAutoPreselect,
    cultivos,
    tiposMuestraMicro,
    muestraPreferidaPorCultivo,
  ]);
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setCatalogLoading(true);
    const origenCatalogo = origenInicial || origenManual;
    const restringirGuardia = esOrigenCatalogoGuardia(origenCatalogo);
    const loaders: Promise<unknown>[] = [
      getTiposExamenMap().then((examMap) => {
        if (!cancelled) {
          const activos = Array.from(examMap.values()).filter((e) => e.activo !== false);
          setExamenes(
            restringirGuardia ? filtrarExamenesGuardia(activos) : activos
          );
        }
      }),
      listPanelesLims({ activo: true }).then((panList) => {
        if (!cancelled) {
          const activos = panList.filter((p) => p.activo !== false);
          setPaneles(restringirGuardia ? filtrarPanelesGuardia(activos) : activos);
        }
      }),
      listMaterialesPedidoLims()
        .then((list) => {
          if (!cancelled) setMaterialesPedido(list);
        })
        .catch(() => {
          if (!cancelled) setMaterialesPedido([]);
        }),
    ];
    if (!soloLab) {
      loaders.push(
        listTiposCultivoMicro().then((list) => {
          if (!cancelled) setCultivos(list.filter((c) => c.activo !== false));
        }),
        listTiposMuestraMicro().then((list) => {
          if (!cancelled) setTiposMuestraMicro(list.filter((t) => t.activo !== false));
        })
      );
    }
    Promise.all(loaders)
      .catch((e) => {
        if (!cancelled) setError(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarCatalogo));
      })
      .finally(() => {
        if (!cancelled) setCatalogLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, soloLab, origenInicial, origenManual]);

  useEffect(() => {
    if (!open || pacienteInicial || draftMode) return;
    const q = pacienteQuery.trim();
    if (q.length < 2) {
      setPacienteOptions([]);
      return;
    }
    const t = window.setTimeout(async () => {
      setSearchingPaciente(true);
      try {
        const results = await apiService.buscarPacientes(q);
        setPacienteOptions(results);
      } catch {
        setPacienteOptions([]);
      } finally {
        setSearchingPaciente(false);
      }
    }, 250);
    return () => window.clearTimeout(t);
  }, [pacienteQuery, open, pacienteInicial, draftMode]);

  useEffect(() => {
    if (!open) return;
    const mid = lockMedico ? getCurrentMedicoId(currentUser) : medicoId ?? undefined;
    if (!mid) return;
    let cancelled = false;
    (async () => {
      try {
        const m = await apiService.getMedico(mid);
        if (!cancelled) {
          setMedicoInterno(m);
          setMedicoQuery(
            `Dr. ${[m.apellido, m.nombre].filter(Boolean).join(', ')}`.trim()
          );
        }
      } catch {
        /* ignore */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, lockMedico, currentUser, medicoId]);

  useEffect(() => {
    if (!open || lockMedico || draftMode || consultaHcId || usarMedicoExterno) return;
    const q = medicoQuery.trim();
    if (q.length < 2) {
      setMedicoOptions([]);
      return;
    }
    const tmr = window.setTimeout(async () => {
      setSearchingMedico(true);
      try {
        const results = await apiService.buscarMedicos(q);
        setMedicoOptions(results);
      } catch {
        setMedicoOptions([]);
      } finally {
        setSearchingMedico(false);
      }
    }, 250);
    return () => window.clearTimeout(tmr);
  }, [medicoQuery, open, lockMedico, draftMode, consultaHcId, usarMedicoExterno]);

  const pacienteVisible = paciente ?? pacienteInicial;
  const pacienteVisibleRef = useRef<Paciente | null | undefined>(undefined);
  pacienteVisibleRef.current = pacienteVisible;
  const obraSocialPedidoRef = useRef(obraSocialPedido);
  obraSocialPedidoRef.current = obraSocialPedido;

  /**
   * Datos editables que viajan en el envío, como texto (sin identidades de objetos/Sets):
   * si cambian mientras se consulta la orden abierta, el envío esperando quedaría con los
   * valores viejos de su closure y se descarta.
   */
  const firmaPedido = JSON.stringify([
    obraSocialPedido.afiliacionId,
    obraSocialPedido.obra_social,
    obraSocialPedido.numero_afiliado,
    Array.from(selectedExamenesIds).sort(),
    Array.from(selectedPanelesIds).sort(),
    [...selectedMaterialCodigos].sort(),
    microItems.map((i) => [i.tipo_cultivo_id, i.tipo_muestra_micro_id]),
    fechaProgramadaToma,
    medicoInterno?.id ?? null,
    medicoExterno,
    medicoExternoMode,
    origenManual,
    observaciones,
    observacionesMicro,
    repeticionMode,
    Array.from(selectedRepeticionIds).sort(),
  ]);

  useEffect(() => {
    envioTokenRef.current += 1;
  }, [open, pacienteVisible?.id, coberturaVersion, restriccionesVersion, fichaPendiente, firmaPedido]);

  useEffect(
    () => () => {
      // Desmontado (p. ej. navegación) con un envío esperando: no crear la orden.
      envioTokenRef.current += 1;
      openRef.current = false;
    },
    []
  );

  /**
   * Primera lectura de la ficha: si su cobertura difiere de la que trajo la orden (p. ej.
   * `pacienteInicial` desactualizado) la corrige, salvo que el operador ya haya cambiado a
   * mano la OS del pedido. Las restricciones de frecuencia se releen igual.
   */
  const corregirCoberturaInicial = (ficha: Paciente) => {
    const previa = pacienteVisibleRef.current;
    if (!previa || ficha.id !== previa.id) return;
    if (firmaCobertura(ficha) === firmaCobertura(previa)) return;
    const manual = !mismoValorPedido(obraSocialPedidoRef.current, valorPedidoDesdePaciente(previa));
    setPaciente(ficha);
    setRestriccionesVersion((v) => v + 1);
    if (!manual) setCoberturaVersion((v) => v + 1);
  };

  const osPayload = () => {
    const os = obraSocialPedido.obra_social.trim();
    if (!os && obraSocialPedido.afiliacionId == null) return {};
    return {
      obra_social: os || undefined,
      numero_afiliado: obraSocialPedido.numero_afiliado.trim() || undefined,
      afiliacion_id: obraSocialPedido.afiliacionId ?? undefined,
    };
  };

  const idsExamenesYaSeleccionados = useCallback((): Set<number> => {
    const ids = new Set(selectedExamenesIds);
    Array.from(selectedPanelesIds).forEach((panelId) => {
      const panel = paneles.find((p) => p.id === panelId);
      (panel?.tipos_examen || []).forEach((teId) => {
        ids.add(teId);
      });
    });
    return ids;
  }, [paneles, selectedExamenesIds, selectedPanelesIds]);

  const faltantesSugerencia = useCallback((): EnsayoRecienteInternacionLims[] => {
    if (!esOrigenInternacion(origenManual)) return [];
    if (!ensayosRecientesInternacion.length) return [];
    const ya = idsExamenesYaSeleccionados();
    return ensayosRecientesInternacion.filter((e) => !ya.has(e.id));
  }, [ensayosRecientesInternacion, idsExamenesYaSeleccionados, origenManual]);

  /** true si se abrió el diálogo y hay que esperar confirmación. */
  const gateSugerenciaSeguimiento = (next: 'create' | 'agregar'): boolean => {
    if (draftMode || repeticionMode) return false;
    const faltantes = faltantesSugerencia();
    if (!faltantes.length) return false;
    setSugerenciaConfirm(faltantes);
    setSugerenciaSelectedIds(new Set());
    setPendingSubmit(next);
    return true;
  };

  const gruposLabPorMaterial = (extraExamenesIds?: number[]) => {
    const { paneles_ids, examenes_ids } = getSelectionArrays();
    const examMerged = Array.from(
      new Set([...examenes_ids, ...(extraExamenesIds || [])])
    );
    if (examMerged.length === 0 && paneles_ids.length === 0) return [];
    const groups = particionarSeleccionPorMateriales({
      materialesOrden: materialesSeleccionados,
      selectedExamenesIds: new Set(examMerged),
      selectedPanelesIds: new Set(paneles_ids),
      examenes,
      paneles,
    });
    if (groups.length > 0) return groups;
    // Sin materiales mapeados: un solo grupo con toda la selección.
    return [
      {
        material: materialesSeleccionados[0] ?? {
          codigo: '_',
          nombre: 'Lab. clínico',
          tipo_muestra_codigos: [],
          grilla_codigos: [],
        },
        examenes_ids: examMerged,
        paneles_ids,
      },
    ];
  };

  const materialCodigoParaCultivo = (cultivoCodigo: string): string => {
    // 1) materiales del pedido; 2) catálogo completo (API/fallback) por cultivo.
    return (
      materialCodigoParaCultivoCatalog(cultivoCodigo, materialesSeleccionados) ||
      materialCodigoParaCultivoCatalog(cultivoCodigo, catalogoMateriales)
    );
  };

  /** true = no enviar aún (también desde los confirmes de avisos, merge y sugerencia). */
  const envioEnEspera = (): boolean => {
    if (fichaPendienteRef.current) {
      setError(
        'Los datos del paciente se editaron y todavía no se releyeron. Esperá o tocá Reintentar en la ficha antes de emitir la orden.'
      );
      return true;
    }
    if (restriccionesCargandoRef.current) {
      setError('Actualizando los avisos de cobertura y frecuencia. Probá de nuevo en un instante.');
      return true;
    }
    return false;
  };

  const executeDraft = () => {
    if (envioEnEspera()) return;
    if (!fechaProgramadaToma) {
      setError('Indicá el día de la extracción.');
      return;
    }
    const groups = agruparParaPedidoCompleto(gruposLabPorMaterial(), origenParaAgrupar);
    for (const g of groups) {
      const mat = (g.material.codigo || '').toUpperCase();
      const uni = g.materialesUnificados;
      if ((!mat || mat === '_') && !(uni && uni.length >= 2)) {
        setError('Seleccioná un material de pedido válido.');
        return;
      }
      const paneles_labels = g.paneles_ids
        .map((id) => paneles.find((p) => p.id === id)?.nombre)
        .filter(Boolean) as string[];
      const examenes_labels = g.examenes_ids
        .map((id) => examenes.find((e) => e.id === id)?.nombre)
        .filter(Boolean) as string[];
      const paneles_codigos = g.paneles_ids
        .map((id) => paneles.find((p) => p.id === id)?.codigo)
        .filter(Boolean) as string[];
      const examenes_codigos = g.examenes_ids
        .map((id) => examenes.find((e) => e.id === id)?.codigo)
        .filter(Boolean) as string[];
      onAddDraft?.({
        paneles_ids: g.paneles_ids,
        examenes_ids: g.examenes_ids,
        paneles_labels,
        examenes_labels,
        paneles_codigos,
        examenes_codigos,
        observaciones: observaciones.trim() || undefined,
        fecha_programada_toma: fechaProgramadaToma,
        material_pedido: mat,
        materiales_unificados: uni,
      });
    }
    for (const i of microItems) {
      const mat = materialCodigoParaCultivo(i.cultivo_codigo);
      if (!mat) {
        setError(`No se pudo asociar material al cultivo ${i.cultivo_nombre}.`);
        return;
      }
      onAddDraftMicro?.({
        items: [
          {
            tipo_cultivo_id: i.tipo_cultivo_id,
            tipo_muestra_micro_id: i.tipo_muestra_micro_id,
            cultivo_nombre: i.cultivo_nombre,
            muestra_nombre: i.muestra_nombre,
            material_pedido: mat,
          },
        ],
        observaciones: observacionesMicro.trim() || undefined,
        fecha_programada_toma: fechaProgramadaToma,
        material_pedido: mat,
      });
    }
    onClose();
  };

  const executeAgregar = async (extraExamenesIds?: number[]) => {
    if (!agregarAOrdenId) return;
    if (envioEnEspera()) return;
    const { paneles_ids, examenes_ids } = getSelectionArrays();
    const merged = Array.from(new Set([...examenes_ids, ...(extraExamenesIds || [])]));
    if (merged.length === 0 && paneles_ids.length === 0) {
      setError('Seleccioná al menos un análisis o panel.');
      return;
    }
    setSaving(true);
    try {
      const orden = await agregarExamenesSolicitudLims(agregarAOrdenId, {
        examenes_ids: merged,
        paneles_ids,
      });
      toast.success(
        `Exámenes agregados a la orden ${orden.numero || agregarAOrdenNumero || `#${orden.id}`}.`
      );
      onCreated?.(orden.id);
      onClose();
    } catch (e) {
      setError(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrdenes));
    } finally {
      setSaving(false);
    }
  };

  const executeCreate = async (extraExamenesIds?: number[]) => {
    if (envioEnEspera()) return;
    if (!paciente?.id) {
      setError('Seleccioná un paciente.');
      return;
    }
    if (!fechaProgramadaToma) {
      setError('Indicá el día de la extracción.');
      return;
    }
    if (usarMedicoExterno && !medicoExterno.trim()) {
      setError('Indicá el médico solicitante externo.');
      return;
    }

    if (repeticionMode) {
      const examenes_ids = Array.from(selectedRepeticionIds);
      if (examenes_ids.length === 0) {
        setError('Seleccioná al menos un ensayo ya informado para repetir.');
        return;
      }
      setSaving(true);
      try {
        const orden = await createSolicitudExamenLims({
          paciente_id: paciente.id,
          medico_id: usarMedicoExterno ? undefined : resolveMedicoIdPedido(),
          consulta_hc_id: consultaHcId,
          origen_solicitud: consultaHcId ? undefined : origenManual,
          medico_externo_nombre: usarMedicoExterno
            ? medicoExterno.trim()
            : undefined,
          examenes_ids,
          observaciones: observaciones.trim() || undefined,
          fecha_programada_toma: fechaProgramadaToma,
          repeticion_control: true,
          ...osPayload(),
        });
        toast.success(
          `Orden de repetición/control ${orden.numero || `#${orden.id}`} creada.`
        );
        onCreated?.(orden.id);
        onClose();
      } catch (e) {
        setError(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrdenes));
      } finally {
        setSaving(false);
      }
      return;
    }

    const groups = agruparParaPedidoCompleto(
      gruposLabPorMaterial(extraExamenesIds),
      origenParaAgrupar
    );
    const hasLab = groups.length > 0;
    const hasMicro = microItems.length > 0;
    if (!hasLab && !hasMicro) {
      setError('Seleccioná análisis de Lab. Clínico y/o cultivos de Microbiología.');
      return;
    }

    setSaving(true);
    try {
      const solicitudes_lab = groups.map((g) => {
        const mat = (g.material.codigo || '').toUpperCase();
        const uni = g.materialesUnificados;
        if ((!mat || mat === '_') && !(uni && uni.length >= 2)) {
          throw new Error('Seleccioná un material de pedido válido.');
        }
        return {
          material_pedido: mat,
          examenes_ids: g.examenes_ids,
          paneles_ids: g.paneles_ids,
          observaciones: observaciones.trim() || undefined,
          ...(uni && uni.length >= 2 ? { materiales_unificados: uni } : {}),
        };
      });
      const estudios_micro = microItems.map((i) => {
        const mat = materialCodigoParaCultivo(i.cultivo_codigo);
        if (!mat) {
          throw new Error(`No se pudo asociar material al cultivo ${i.cultivo_nombre}.`);
        }
        return {
          material_pedido: mat,
          tipo_cultivo_id: i.tipo_cultivo_id,
          tipo_muestra_micro_id: i.tipo_muestra_micro_id,
          observaciones: observacionesMicro.trim() || undefined,
        };
      });

      const idempotencyKey =
        typeof crypto !== 'undefined' && 'randomUUID' in crypto
          ? crypto.randomUUID()
          : `pedido-${Date.now()}-${Math.random().toString(36).slice(2)}`;

      const result = await createPedidoCompletoLims(
        {
          paciente_id: paciente.id,
          medico_id: usarMedicoExterno ? undefined : resolveMedicoIdPedido(),
          medico_externo_nombre: usarMedicoExterno
            ? medicoExterno.trim()
            : undefined,
          consulta_hc_id: consultaHcId,
          origen_solicitud: consultaHcId ? undefined : origenManual,
          fecha_programada_toma: fechaProgramadaToma,
          solicitudes_lab: hasLab ? solicitudes_lab : [],
          estudios_micro: hasMicro ? estudios_micro : [],
          ...osPayload(),
        },
        { idempotencyKey }
      );

      for (const id of result.solicitudes_ids || []) {
        onCreated?.(id);
      }
      if (result.estudios_micro_ids?.length) {
        onCreatedMicro?.(result.estudios_micro_ids);
      }
      const nLab = result.solicitudes_ids?.length || 0;
      const nMicro = result.estudios_micro_ids?.length || 0;
      toast.success(
        [
          nLab ? `${nLab} orden(es) lab.` : null,
          nMicro ? `${nMicro} micro` : null,
        ]
          .filter(Boolean)
          .join(' · ') + ' creados.'
      );
      onClose();
    } catch (e) {
      const msg = getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCrearPedido);
      setError(msg);
    } finally {
      setSaving(false);
    }
  };

  const collectAvisosSeleccionActual = useCallback((): AvisoFrecuenciaItem[] => {
    if (omiteRestriccionesEnsayos) return [];
    const items: Array<{
      codigo?: string | null;
      nombre?: string | null;
      componentes?: Array<{ codigo?: string | null; nombre?: string | null }> | null;
    }> = [];
    for (const id of Array.from(selectedExamenesIds)) {
      const e = examenes.find((x) => x.id === id);
      items.push({ codigo: e?.codigo, nombre: e?.nombre });
    }
    for (const id of Array.from(selectedPanelesIds)) {
      const p = paneles.find((x) => x.id === id);
      items.push({
        codigo: p?.codigo,
        nombre: p?.nombre,
        componentes: p?.tipos_examen_detalle || null,
      });
    }
    if (repeticionMode) {
      for (const id of Array.from(selectedRepeticionIds)) {
        const e = examenes.find((x) => x.id === id);
        items.push({ codigo: e?.codigo, nombre: e?.nombre });
      }
    }
    return collectAvisosFrecuencia(items, restriccionesEnsayos);
  }, [
    examenes,
    omiteRestriccionesEnsayos,
    paneles,
    repeticionMode,
    restriccionesEnsayos,
    selectedExamenesIds,
    selectedPanelesIds,
    selectedRepeticionIds,
  ]);

  /** true = se abrió el diálogo de aviso; no continuar aún. */
  const gateAvisosFrecuencia = (next: 'create' | 'draft' | 'agregar'): boolean => {
    if (skipAvisosRef.current) {
      skipAvisosRef.current = false;
      return false;
    }
    const avisos = collectAvisosSeleccionActual();
    if (!avisos.length) return false;
    setAvisosConfirm(avisos);
    setPendingSubmit(next);
    return true;
  };

  const handleSubmit = async () => {
    setError('');
    // Antes de los avisos: se calculan con las restricciones de la cobertura vigente.
    if (envioEnEspera()) return;

    if (agregarAOrdenId) {
      if (!hasSelection) {
        setError('Seleccioná al menos un análisis o panel.');
        return;
      }
      if (gateAvisosFrecuencia('agregar')) return;
      if (gateSugerenciaSeguimiento('agregar')) return;
      await executeAgregar();
      return;
    }

    if (!fechaProgramadaToma) {
      setError('Indicá el día de la extracción.');
      return;
    }

    if (repeticionMode) {
      if (selectedRepeticionIds.size === 0) {
        setError('Seleccioná al menos un ensayo ya informado para repetir.');
        return;
      }
      if (draftMode) {
        setError('La repetición/control se crea como orden real (no como borrador de consulta).');
        return;
      }
      if (gateAvisosFrecuencia('create')) return;
      await executeCreate();
      return;
    }

    const groups = gruposLabPorMaterial();
    const hasLab = groups.length > 0;
    const hasMicro = !soloLab && microItems.length > 0;

    if (!hasLab && !hasMicro) {
      setError('Seleccioná análisis de Lab. Clínico y/o cultivos de Microbiología.');
      return;
    }

    if (gateAvisosFrecuencia(draftMode ? 'draft' : 'create')) return;

    // Mismo material + PENDIENTE sin etiquetas → avisar merge a esa orden.
    // Otro material → orden nueva (sin este diálogo). Con etiquetas/en proceso el BE rechaza.
    const pacienteIdMerge = paciente?.id ?? pacienteInicial?.id;
    if (hasLab && groups.length === 1 && pacienteIdMerge) {
      const mat = (groups[0].material.codigo || '').toUpperCase();
      if (mat && mat !== '_') {
        // Sin doble envío mientras se consulta; si durante la espera cambia el paciente,
        // la ficha, la cobertura o se cierra el diálogo, el envío se descarta (también si
        // el GET falla) y no se ofrece la confirmación de una orden previa ajena.
        if (verificandoOrdenRef.current) return;
        const token = envioTokenRef.current;
        verificandoOrdenRef.current = true;
        setVerificandoOrden(true);
        let abierta: Awaited<ReturnType<typeof getOrdenAbiertaPaciente>> | null = null;
        try {
          abierta = await getOrdenAbiertaPaciente(pacienteIdMerge, fechaProgramadaToma, mat);
        } catch {
          /* si falla el check, seguimos con create */
        } finally {
          verificandoOrdenRef.current = false;
          setVerificandoOrden(false);
        }
        if (token !== envioTokenRef.current) {
          if (openRef.current) {
            setError('Cambiaron los datos del pedido mientras se verificaba. Revisalos y volvé a enviar.');
          }
          return;
        }
        if (abierta) {
          setMergeConfirm({ id: abierta.id, numero: abierta.numero });
          setPendingSubmit(draftMode ? 'draft' : 'create');
          return;
        }
      }
    }

    if (draftMode) {
      executeDraft();
      return;
    }
    if (gateSugerenciaSeguimiento('create')) return;
    await executeCreate();
  };

  const confirmAvisosContinuar = () => {
    setAvisosConfirm(null);
    setPendingSubmit(null);
    skipAvisosRef.current = true;
    void handleSubmit();
  };

  const confirmMerge = async () => {
    const mode = pendingSubmit;
    setMergeConfirm(null);
    setPendingSubmit(null);
    if (mode === 'draft') {
      executeDraft();
      return;
    }
    if (mode === 'create') {
      if (gateSugerenciaSeguimiento('create')) return;
      await executeCreate();
    }
  };

  const confirmSugerenciaCrearIgual = async () => {
    const mode = pendingSubmit;
    setSugerenciaConfirm(null);
    setSugerenciaSelectedIds(new Set());
    setPendingSubmit(null);
    if (mode === 'agregar') await executeAgregar();
    else if (mode === 'create') await executeCreate();
  };

  const confirmSugerenciaAgregarYCrear = async () => {
    const mode = pendingSubmit;
    const extras = Array.from(sugerenciaSelectedIds);
    setSugerenciaConfirm(null);
    setSugerenciaSelectedIds(new Set());
    setPendingSubmit(null);
    for (const id of extras) {
      if (!selectedExamenesIds.has(id)) toggleExamen(id);
    }
    if (mode === 'agregar') await executeAgregar(extras);
    else if (mode === 'create') await executeCreate(extras);
  };

  const showPacientePicker = !draftMode && !pacienteInicial && !agregarAOrdenId;
  const pacienteIdHistorial = pacienteVisible?.id ?? pacienteId ?? null;

  return (
    <ThemeProvider theme={dialogTheme}>
      <Dialog
        open={open}
        onClose={saving ? undefined : onClose}
        maxWidth="lg"
        fullWidth
        disableScrollLock={clinicalDrawerDialogProps.disableScrollLock}
        slotProps={{
          root: clinicalDrawerDialogProps.slotProps?.root,
          paper: {
            sx: {
              ...scrollableClinicalDialogPaperSx,
              // En teléfono el diálogo entra completo en la ventana: la barra de acciones
              // queda al pie del papel y nunca se superpone a los controles del contenido.
              m: { xs: 1, sm: 4 },
              width: { xs: 'calc(100% - 16px)', sm: '100%' },
              maxHeight: { xs: 'calc(100% - 16px)', sm: scrollableClinicalDialogPaperSx.maxHeight },
              zIndex: Z_DIALOG_OVER_CLINICAL_DRAWER,
            },
          },
        }}
      >
        <DialogTitle sx={{ flexShrink: 0, py: 2, px: 3 }}>
          {draftMode
            ? 'Solicitar análisis de laboratorio'
            : agregarAOrdenId
              ? `Agregar exámenes a ${agregarAOrdenNumero || `orden #${agregarAOrdenId}`}`
              : repeticionMode
                ? 'Repetición / control (mismo día)'
                : 'Nueva orden de laboratorio'}
        </DialogTitle>
        <DialogContent
          dividers
          sx={{
            ...scrollableClinicalDialogContentSx,
            px: { xs: 2, sm: 3 },
            py: 2.5,
            // Al navegar con Tab, el control enfocado queda visible por encima del resumen sticky
            // de la selección (chips hasta 88 px + título y espacios), no detrás de él.
            scrollPaddingBottom: `${RESUMEN_SELECCION_RESERVA_SCROLL_PX}px`,
          }}
        >
          <Stack spacing={2.5} sx={{ mt: 0.5 }}>
            {error && <Alert severity="error">{error}</Alert>}
            {esOrigenCatalogoGuardia(origenInicial || origenManual) ? (
              <Alert severity="info" sx={{ py: 0.5 }}>
                {MENSAJE_CATALOGO_GUARDIA}
              </Alert>
            ) : null}
            {agregarAOrdenId ? (
              <Alert severity="info" sx={{ py: 0.5 }}>
                Si el examen cabe en un tubo ya generado se reutiliza; si necesita otro tubo o
                extracción, se crea uno pendiente de toma para imprimir y recibir.
              </Alert>
            ) : null}

            {showPacientePicker && (
              <Autocomplete
                options={pacienteOptions}
                value={paciente}
                onChange={(_e, value) => setPaciente(value)}
                inputValue={pacienteQuery}
                onInputChange={(_e, value) => setPacienteQuery(value)}
                getOptionLabel={(p) => formatPacienteLabel(p)}
                isOptionEqualToValue={(a, b) => a.id === b.id}
                loading={searchingPaciente}
                noOptionsText={
                  pacienteQuery.trim().length < 2
                    ? 'Escribí al menos 2 caracteres'
                    : 'Sin coincidencias'
                }
                renderOption={(props, option) => {
                  const os = formatPacienteObraSocial(option);
                  return (
                    <li {...props} key={option.id}>
                      <Box sx={{ py: 0.25 }}>
                        <Typography variant="body2">{formatPacienteLabel(option)}</Typography>
                        <Typography variant="caption" color={os ? 'text.secondary' : 'warning.main'}>
                          {os || 'Sin obra social cargada'}
                        </Typography>
                      </Box>
                    </li>
                  );
                }}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    label="Paciente *"
                    placeholder="DNI, apellido o nombre"
                  />
                )}
              />
            )}

            {pacienteInicial && (
              <Alert severity="info" sx={{ py: 0.5 }}>
                Paciente: <strong>{formatPacienteLabel(pacienteVisible)}</strong>
              </Alert>
            )}

            {pacienteVisible && !agregarAOrdenId && (
              <PacienteOrdenResumen
                pacienteId={pacienteVisible.id}
                puedeEditar={canUpdatePacienteDemographics(currentUser)}
                clinicosSoloLectura={!canEditDatosClinicosPaciente(currentUser)}
                identidadSinCuentaSoloLectura={esEdicionLimitadaPaciente(currentUser)}
                disabled={saving}
                onActualizado={(ficha, cambioCobertura) => {
                  // Una ficha de otro paciente (respuesta tardía) no entra en esta orden.
                  if (ficha.id !== pacienteVisibleRef.current?.id) return;
                  setPaciente(ficha);
                  if (cambioCobertura) {
                    setCoberturaVersion((v) => v + 1);
                    setRestriccionesVersion((v) => v + 1);
                  }
                }}
                onFichaLeida={corregirCoberturaInicial}
                onSincronizacionPendiente={setFichaPendiente}
              />
            )}

            {pacienteIdHistorial != null && (
              <UltimosResultadosPaciente
                pacienteId={pacienteIdHistorial}
                compact
                defaultExpanded={false}
                backPath={pacienteFichaAnalisisPath(pacienteIdHistorial)}
                backLabel="← Volver a la ficha"
              />
            )}

            {pacienteVisible && !agregarAOrdenId && (
              <ObraSocialPedidoFields
                key={coberturaVersion}
                paciente={pacienteVisible}
                value={obraSocialPedido}
                onChange={setObraSocialPedido}
                disabled={saving}
              />
            )}

            {pacienteVisible && agregarAOrdenId && (
              <Alert
                severity={formatPacienteObraSocial(pacienteVisible) ? 'info' : 'warning'}
                sx={{ py: 0.5 }}
              >
                Obra social:{' '}
                <strong>
                  {formatPacienteObraSocial(pacienteVisible) || 'Sin obra social cargada'}
                </strong>
              </Alert>
            )}

            {!agregarAOrdenId && (
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <TextField
                  required
                  size="small"
                  type="date"
                  label="Extracción"
                  value={fechaProgramadaToma}
                  onChange={(e) => setFechaProgramadaToma(e.target.value)}
                  InputLabelProps={{ shrink: true }}
                  sx={{ minWidth: 170 }}
                  helperText="Día en que se saca la muestra"
                />
                <Button
                  size="small"
                  variant={
                    fechaProgramadaToma === formatFechaLocal(startOfLocalDay())
                      ? 'contained'
                      : 'outlined'
                  }
                  onClick={() => setFechaProgramadaToma(formatFechaLocal(startOfLocalDay()))}
                >
                  Hoy
                </Button>
                <Button
                  size="small"
                  variant={
                    fechaProgramadaToma ===
                    formatFechaLocal(addLocalDays(startOfLocalDay(), 1))
                      ? 'contained'
                      : 'outlined'
                  }
                  onClick={() =>
                    setFechaProgramadaToma(formatFechaLocal(addLocalDays(startOfLocalDay(), 1)))
                  }
                >
                  Mañana
                </Button>
              </Stack>
            )}

            {!draftMode &&
              !agregarAOrdenId &&
              puedeRepeticionControl &&
              repeticionInfo?.disponible &&
              repeticionInfo.orden_origen && (
                <Alert
                  severity={repeticionMode ? 'warning' : 'info'}
                  sx={{ py: 0.5 }}
                  action={
                    <Button
                      color="inherit"
                      size="small"
                      onClick={() => enterRepeticionMode(!repeticionMode)}
                    >
                      {repeticionMode ? 'Pedido normal' : 'Repetición / control'}
                    </Button>
                  }
                >
                  Hay una orden en informe parcial (
                  {repeticionInfo.orden_origen.numero ||
                    `#${repeticionInfo.orden_origen.id}`}
                  ). Podés pedir una 2ª orden el mismo día solo con ensayos ya
                  informados (ej. control de troponina).
                </Alert>
              )}

            {consultaHcId && (
              <Alert severity="info" sx={{ py: 0.5 }}>
                El origen clínico se determina al guardar según internación, guardia o ambulatorio
                (CEHTA / ICPL).
              </Alert>
            )}

            {!consultaHcId && !draftMode && !agregarAOrdenId && (
              <>
                <FormControl fullWidth size="small">
                  <InputLabel id="origen-lims-label">Origen clínico</InputLabel>
                  <Select
                    labelId="origen-lims-label"
                    label="Origen clínico"
                    value={origenManual}
                    onChange={(e) => {
                      const next = e.target.value as OrigenSolicitudLims;
                      setOrigenManual(next);
                      if (esOrigenAmbulatorioExterno(next)) {
                        setMedicoExternoMode(true);
                        setMedicoInterno(null);
                        setMedicoQuery('');
                      }
                    }}
                  >
                    {origenOptions.map((opt) => (
                      <MenuItem key={opt.value} value={opt.value}>
                        {opt.label}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>

                {!lockMedico && !esOrigenAmbulatorioExterno(origenManual) && (
                  <Button
                    size="small"
                    variant="text"
                    onClick={() => {
                      setMedicoExternoMode((v) => !v);
                      setMedicoInterno(null);
                      setMedicoExterno('');
                      setMedicoQuery('');
                    }}
                    sx={{ alignSelf: 'flex-start' }}
                  >
                    {medicoExternoMode
                      ? 'Usar médico interno del sistema'
                      : 'Médico externo (texto libre)'}
                  </Button>
                )}

                {usarMedicoExterno ? (
                  <TextField
                    fullWidth
                    size="small"
                    required
                    label="Médico solicitante (externo)"
                    placeholder="Apellido y nombre del médico"
                    value={medicoExterno}
                    onChange={(e) => setMedicoExterno(e.target.value)}
                    helperText={
                      esOrigenAmbulatorioExterno(origenManual)
                        ? 'Receta emitida fuera de la clínica; el paciente presenta el pedido en laboratorio.'
                        : 'Médico fuera del sistema; se guarda como texto libre.'
                    }
                  />
                ) : (
                  <Stack spacing={1}>
                    <Autocomplete
                      options={medicoOptions}
                      value={medicoInterno}
                      onChange={(_e, value) => setMedicoInterno(value)}
                      inputValue={medicoQuery}
                      onInputChange={(_e, value, reason) => {
                        if (reason === 'reset' && lockMedico) return;
                        setMedicoQuery(value);
                      }}
                      getOptionLabel={(m) =>
                        `Dr. ${[m.apellido, m.nombre].filter(Boolean).join(', ')}${
                          m.matricula ? ` — MP ${m.matricula}` : ''
                        }`
                      }
                      isOptionEqualToValue={(a, b) => a.id === b.id}
                      loading={searchingMedico}
                      disabled={lockMedico}
                      noOptionsText={
                        medicoQuery.trim().length < 2
                          ? 'Escribí al menos 2 caracteres'
                          : 'Sin coincidencias'
                      }
                      renderInput={(params) => (
                        <TextField
                          {...params}
                          label="Médico solicitante"
                          placeholder="Apellido o matrícula"
                          helperText={
                            lockMedico
                              ? 'Se asigna automáticamente al médico logueado (solo laboratorio, bioquímico o admin pueden cambiarlo).'
                              : 'Médico de la clínica que solicita el análisis.'
                          }
                        />
                      )}
                    />
                    {puedeAltaMedico && !lockMedico && (
                      <Button
                        size="small"
                        variant="outlined"
                        sx={{ alignSelf: 'flex-start' }}
                        onClick={() => {
                          setNuevoMedicoError('');
                          setNuevoMedicoForm({
                            nombre: '',
                            apellido: '',
                            matricula: '',
                            especialidad_id: '',
                          });
                          setOpenNuevoMedico(true);
                          void getEspecialidades()
                            .then(setEspecialidades)
                            .catch(() => setEspecialidades([]));
                        }}
                      >
                        Nuevo médico
                      </Button>
                    )}
                  </Stack>
                )}
              </>
            )}

            {repeticionMode ? (
              <Stack spacing={1.5}>
                <Typography variant="body2" color="text.secondary">
                  Marcá solo los ensayos ya informados que querés repetir o controlar.
                  Se crea una orden nueva (no se agregan a la parcial).
                </Typography>
                <FormGroup>
                  {(repeticionInfo?.examenes ?? []).map((ex) => (
                    <FormControlLabel
                      key={ex.id}
                      control={
                        <Checkbox
                          checked={selectedRepeticionIds.has(ex.id)}
                          onChange={() => toggleRepeticionExamen(ex.id)}
                          disabled={saving}
                        />
                      }
                      label={
                        <Box>
                          <Typography variant="body2">
                            {ex.codigo ? `${ex.codigo} — ` : ''}
                            {ex.nombre}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            Valor informado: {ex.valor_obtenido || '—'}
                          </Typography>
                        </Box>
                      }
                    />
                  ))}
                </FormGroup>
                <TextField
                  fullWidth
                  size="small"
                  multiline
                  minRows={2}
                  label="Observaciones (opcional)"
                  value={observaciones}
                  onChange={(e) => setObservaciones(e.target.value)}
                  disabled={saving}
                  helperText="Se antepone automáticamente la referencia a la orden parcial."
                />
              </Stack>
            ) : catalogLoading ? (
              <Box display="flex" justifyContent="center" py={4}>
                <CircularProgress size={32} />
              </Box>
            ) : (
              <SolicitudAnalisisMaterialesForm
                examenes={examenes}
                paneles={paneles}
                materialesPedido={catalogoMateriales}
                selectedPanelesIds={selectedPanelesIds}
                selectedExamenesIds={selectedExamenesIds}
                onTogglePanel={handleTogglePanel}
                onToggleExamen={handleToggleExamen}
                onDeselectMany={deselectMany}
                onSelectedMaterialsChange={setSelectedMaterialCodigos}
                observaciones={observaciones}
                onObservacionesChange={setObservaciones}
                disabled={saving}
                showMicroPorMaterial={!soloLab}
                cultivos={cultivos}
                tiposMuestraMicro={tiposMuestraMicro}
                microItems={microItems}
                onChangeMicroItems={setMicroItems}
                observacionesMicro={observacionesMicro}
                onObservacionesMicroChange={setObservacionesMicro}
              />
            )}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ ...scrollableClinicalDialogActionsSx, px: { xs: 2, sm: 3 }, flexWrap: 'wrap', gap: 1 }}>
          <Button onClick={onClose} disabled={saving}>
            Cancelar
          </Button>
          <Button
            variant="contained"
            onClick={handleSubmit}
            disabled={
              saving ||
              fichaPendiente ||
              restriccionesCargando ||
              verificandoOrden ||
              (!repeticionMode && catalogLoading) ||
              (!draftMode && !agregarAOrdenId && !pacienteInicial && !paciente) ||
              (repeticionMode && selectedRepeticionIds.size === 0)
            }
          >
            {saving ? (
              <CircularProgress size={22} color="inherit" />
            ) : draftMode ? (
              'Agregar a la consulta'
            ) : agregarAOrdenId ? (
              'Agregar exámenes'
            ) : repeticionMode ? (
              'Crear repetición / control'
            ) : (
              'Crear pedido'
            )}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={Boolean(avisosConfirm?.length)}
        onClose={() => {
          setAvisosConfirm(null);
          setPendingSubmit(null);
        }}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Aviso de cobertura / frecuencia</DialogTitle>
        <DialogContent>
          <Alert severity="warning" sx={{ mb: 2 }}>
            Podés enviar el pedido igual. {TEXTO_LAB_PUEDE_QUITAR_ENSAYOS}
          </Alert>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            Estos ensayos pueden no cumplir la política de la obra social:
          </Typography>
          <List dense disablePadding>
            {(avisosConfirm || []).map((a) => (
              <ListItem key={a.codigo} alignItems="flex-start" sx={{ px: 0 }}>
                <ListItemText
                  primary={`${a.nombre} (${a.codigo})`}
                  secondary={a.mensaje}
                  primaryTypographyProps={{ fontWeight: 600 }}
                />
              </ListItem>
            ))}
          </List>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setAvisosConfirm(null);
              setPendingSubmit(null);
            }}
          >
            Volver
          </Button>
          <Button variant="contained" color="warning" onClick={confirmAvisosContinuar}>
            Enviar de todas formas
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={Boolean(mergeConfirm)}
        onClose={() => {
          setMergeConfirm(null);
          setPendingSubmit(null);
        }}
      >
        <DialogTitle>Ya hay una orden solicitada</DialogTitle>
        <DialogContent>
          <DialogContentText>
            El paciente ya tiene la orden{' '}
            <strong>{mergeConfirm?.numero || `#${mergeConfirm?.id}`}</strong> pendiente sin
            etiquetas y del mismo material. Los exámenes de Lab. Clínico se agregarán a esa orden.
            Si pedís otro material, se crea una orden nueva. Los cultivos de microbiología se crean
            aparte. ¿Continuar?
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setMergeConfirm(null);
              setPendingSubmit(null);
            }}
          >
            Cancelar
          </Button>
          <Button variant="contained" onClick={() => void confirmMerge()}>
            Continuar
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={Boolean(sugerenciaConfirm)}
        onClose={() => {
          setSugerenciaConfirm(null);
          setSugerenciaSelectedIds(new Set());
          setPendingSubmit(null);
        }}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Ensayos recientes de internación</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 1.5 }}>
            En los últimos 7 días (incluido el día de este pedido) se pidieron estos ensayos
            y no están en la selección actual. Podés agregarlos o continuar igual.
          </DialogContentText>
          <FormGroup>
            {(sugerenciaConfirm || []).map((ex) => (
              <FormControlLabel
                key={ex.id}
                control={
                  <Checkbox
                    checked={sugerenciaSelectedIds.has(ex.id)}
                    onChange={() => {
                      setSugerenciaSelectedIds((prev) => {
                        const next = new Set(prev);
                        if (next.has(ex.id)) next.delete(ex.id);
                        else next.add(ex.id);
                        return next;
                      });
                    }}
                  />
                }
                label={
                  <Typography variant="body2">
                    <strong>{ex.codigo}</strong> — {ex.nombre}
                    <Typography component="span" variant="caption" color="text.secondary">
                      {` · ${ex.ultima_fecha}${
                        ex.orden_numero ? ` · ${ex.orden_numero}` : ''
                      }`}
                    </Typography>
                  </Typography>
                }
              />
            ))}
          </FormGroup>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setSugerenciaConfirm(null);
              setSugerenciaSelectedIds(new Set());
              setPendingSubmit(null);
            }}
          >
            Cancelar
          </Button>
          <Button onClick={() => void confirmSugerenciaCrearIgual()}>
            {pendingSubmit === 'agregar' ? 'Continuar igual' : 'Crear igual'}
          </Button>
          <Button
            variant="contained"
            disabled={sugerenciaSelectedIds.size === 0}
            onClick={() => void confirmSugerenciaAgregarYCrear()}
          >
            {pendingSubmit === 'agregar'
              ? 'Agregar seleccionados'
              : 'Agregar seleccionados y crear'}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={openNuevoMedico}
        onClose={nuevoMedicoSaving ? undefined : () => setOpenNuevoMedico(false)}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle>Nuevo médico</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ mt: 1 }}>
            {nuevoMedicoError && <Alert severity="error">{nuevoMedicoError}</Alert>}
            <TextField
              label="Apellido *"
              size="small"
              value={nuevoMedicoForm.apellido}
              onChange={(e) =>
                setNuevoMedicoForm((f) => ({ ...f, apellido: e.target.value }))
              }
            />
            <TextField
              label="Nombre *"
              size="small"
              value={nuevoMedicoForm.nombre}
              onChange={(e) =>
                setNuevoMedicoForm((f) => ({ ...f, nombre: e.target.value }))
              }
            />
            <TextField
              label="Matrícula *"
              size="small"
              value={nuevoMedicoForm.matricula}
              onChange={(e) =>
                setNuevoMedicoForm((f) => ({ ...f, matricula: e.target.value }))
              }
            />
            <TextField
              select
              label="Especialidad"
              size="small"
              value={nuevoMedicoForm.especialidad_id}
              onChange={(e) =>
                setNuevoMedicoForm((f) => ({ ...f, especialidad_id: e.target.value }))
              }
            >
              <MenuItem value="">Sin especialidad</MenuItem>
              {especialidades.map((esp) => (
                <MenuItem key={esp.id} value={String(esp.id)}>
                  {esp.nombre}
                </MenuItem>
              ))}
            </TextField>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={nuevoMedicoSaving} onClick={() => setOpenNuevoMedico(false)}>
            Cancelar
          </Button>
          <Button
            variant="contained"
            disabled={nuevoMedicoSaving}
            onClick={() => {
              void (async () => {
                const nombre = nuevoMedicoForm.nombre.trim();
                const apellido = nuevoMedicoForm.apellido.trim();
                const matricula = nuevoMedicoForm.matricula.trim();
                if (!nombre || !apellido || !matricula) {
                  setNuevoMedicoError('Completá nombre, apellido y matrícula.');
                  return;
                }
                setNuevoMedicoSaving(true);
                setNuevoMedicoError('');
                try {
                  const created = await createMedico({
                    nombre,
                    apellido,
                    matricula,
                    especialidad_id: nuevoMedicoForm.especialidad_id
                      ? Number(nuevoMedicoForm.especialidad_id)
                      : undefined,
                  } as Partial<Medico>);
                  setMedicoInterno(created);
                  setMedicoQuery(
                    `Dr. ${[created.apellido, created.nombre].filter(Boolean).join(', ')}`
                  );
                  setMedicoOptions((prev) =>
                    prev.some((m) => m.id === created.id) ? prev : [created, ...prev]
                  );
                  setOpenNuevoMedico(false);
                  toast.success('Médico dado de alta.');
                } catch (e) {
                  setNuevoMedicoError(
                    getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.genericClinicalAction)
                  );
                } finally {
                  setNuevoMedicoSaving(false);
                }
              })();
            }}
          >
            {nuevoMedicoSaving ? <CircularProgress size={20} color="inherit" /> : 'Guardar'}
          </Button>
        </DialogActions>
      </Dialog>
    </ThemeProvider>
  );
};

export default NuevaOrdenLimsDialog;
