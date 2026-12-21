import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  ThemeProvider,
  Typography,
} from '@mui/material';
import { Add, Delete, OpenInNew } from '@mui/icons-material';
import { useLocation, useNavigate } from 'react-router-dom';
import { downloadInformeLimsPdf, formatDrfError } from '../../../services/limsApi';
import { downloadInformeMicroPdf } from '../../../services/limsMicroApi';
import { withNavBack } from '../../../utils/navBack';
import { getConsultaDetalle } from '../../../services/apiService';
import {
  listEstudiosComplementarios,
  listTiposEstudioComplementario,
} from '../../../services/estudiosComplementariosApi';
import { parseEstudiosApiError } from '../../estudios/apiErrors';
import { ESTADO_LABELS, labelPractica } from '../../estudios/constants';
import type { ConsultaDetalle } from '../../../types';
import type { EstudioComplementario, TipoEstudioComplementario } from '../../../types/estudios';
import { buildEstudioTipoCatalogOptions } from '../../../utils/estudioTipoCatalog';
import NuevaOrdenLimsDialog from '../../../components/lims/NuevaOrdenLimsDialog';
import ResultadosOrdenLista from '../../../components/lims/ResultadosOrdenLista';
import type {
  EstadoSolicitudLims,
  OrigenSolicitudLims,
  ResultadoExamenLims,
} from '../../../types/lims';
import { estadoOrdenColor, labelEstadoOrdenGeneral } from '../../../utils/limsEstadosOrden';
import {
  estadoMicroGeneralColor,
  labelEstadoMicroGeneral,
} from '../../../utils/limsEstadosMicro';
import { useData } from '../../../contexts/DataContext';
import {
  canDownloadInformeClinicoPdf,
  canDownloadInformeMicroPdf,
  MSG_RESULTADOS_SIN_INFORMAR,
} from '../../../utils/limsAccess';
import { formatLimsPdfDownloadError } from '../../../utils/limsDownload';
import { formatFechaHoraDisplay } from '../../../utils/dateFieldFormat';
import toast from 'react-hot-toast';
import {
  loadConsultaPedidosDraft,
  loadGuardiaPendingDraft,
  newDraftId,
  saveConsultaPedidosDraft,
  saveGuardiaPendingDraft,
  type ConsultaPedidosDraft,
} from '../consultaPedidosDraft';
import {
  clinicalDrawerAutocompleteSlotProps,
  clinicalDrawerDialogProps,
  clinicalDrawerDialogContentSx,
  useClinicalDrawerDialogTheme,
} from '../../../utils/layerZIndex';

interface ConsultaPedidosPanelProps {
  /** Requerido salvo cuando ``usePendingDraft`` (formulario guardia antes de crear HC). */
  consultaHcId?: number;
  pacienteId?: number;
  canEdit: boolean;
  /** `compact`: botones inline en el formulario clínico; `full`: pestaña Pedidos y resultados */
  variant?: 'full' | 'compact';
  /** Borrador local para guardia walk-in (sin consulta HC aún). */
  usePendingDraft?: boolean;
  /** Notifica cambios del borrador (p. ej. validación al guardar guardia). */
  onDraftChange?: (draft: ConsultaPedidosDraft) => void;
  /** Origen LIMS al armar el pedido (guardia → catálogo acotado). */
  origenPedidoLab?: OrigenSolicitudLims;
  /** Mostrar bloque laboratorio (y microbiología). Default true. */
  showLab?: boolean;
  /** Mostrar bloque estudios complementarios. Default true. */
  showEstudios?: boolean;
}

function buildEstudioCatalogOptions(catalog: TipoEstudioComplementario[]): TipoEstudioComplementario[] {
  return buildEstudioTipoCatalogOptions(catalog);
}

function filterCatalogOptions<T extends { nombre: string; codigo?: string | null }>(
  options: T[],
  inputValue: string
): T[] {
  const q = inputValue.trim().toLowerCase();
  if (!q) return options;
  return options.filter((o) => {
    const nombre = o.nombre.toLowerCase();
    const codigo = o.codigo ? o.codigo.toLowerCase() : '';
    return nombre.includes(q) || codigo.includes(q);
  });
}

function formatEstudioTipoLabel(t: TipoEstudioComplementario): string {
  const codigo = t.codigo ? `${t.codigo} — ` : '';
  // Si practica ≈ nombre (CEHTA), no duplicar el label entre paréntesis.
  const modLabel = labelPractica(t.practica);
  if (modLabel && modLabel !== t.nombre && modLabel !== t.practica) {
    return `${codigo}${t.nombre} (${modLabel})`;
  }
  return `${codigo}${t.nombre}`;
}

const ConsultaPedidosPanel: React.FC<ConsultaPedidosPanelProps> = ({
  consultaHcId,
  pacienteId: pacienteIdProp,
  canEdit,
  variant = 'full',
  usePendingDraft = false,
  onDraftChange,
  origenPedidoLab,
  showLab = true,
  showEstudios = true,
}) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser } = useData();
  const backFromHere = () =>
    withNavBack(
      `${location.pathname}${location.search}`,
      '← Volver a la atención'
    );
  const dialogTheme = useClinicalDrawerDialogTheme();
  const [detalle, setDetalle] = useState<ConsultaDetalle | null>(null);
  const [loading, setLoading] = useState(!canEdit && !usePendingDraft);
  const [error, setError] = useState('');
  const [estudiosPaciente, setEstudiosPaciente] = useState<EstudioComplementario[]>([]);
  const [loadingHistorial, setLoadingHistorial] = useState(false);

  const loadDraftFromStorage = useCallback((): ConsultaPedidosDraft => {
    if (usePendingDraft) {
      return loadGuardiaPendingDraft();
    }
    if (!consultaHcId) {
      return { solicitudesLab: [], solicitudesMicro: [], estudios: [] };
    }
    return loadConsultaPedidosDraft(consultaHcId);
  }, [consultaHcId, usePendingDraft]);

  const persistDraftToStorage = useCallback(
    (draft: ConsultaPedidosDraft) => {
      if (usePendingDraft) {
        saveGuardiaPendingDraft(draft);
        return;
      }
      if (consultaHcId) {
        saveConsultaPedidosDraft(consultaHcId, draft);
      }
    },
    [consultaHcId, usePendingDraft]
  );

  const [labOpen, setLabOpen] = useState(false);
  const [estudioOpen, setEstudioOpen] = useState(false);
  const [actionError, setActionError] = useState('');

  const [tiposEstudio, setTiposEstudio] = useState<TipoEstudioComplementario[]>([]);
  const [selectedTipoEstudio, setSelectedTipoEstudio] = useState<TipoEstudioComplementario | null>(null);
  const [estudioCatalogLoading, setEstudioCatalogLoading] = useState(false);
  const [estudioDesc, setEstudioDesc] = useState('');
  const [draft, setDraft] = useState<ConsultaPedidosDraft>(() => loadDraftFromStorage());

  const persistDraft = useCallback(
    (updater: (prev: ConsultaPedidosDraft) => ConsultaPedidosDraft) => {
      setDraft((prev) => {
        const next = updater(prev);
        persistDraftToStorage(next);
        return next;
      });
    },
    [persistDraftToStorage]
  );

  useEffect(() => {
    setDraft(loadDraftFromStorage());
  }, [loadDraftFromStorage]);

  useEffect(() => {
    onDraftChange?.(draft);
  }, [draft, onDraftChange]);

  const load = useCallback(async () => {
    if (canEdit || usePendingDraft) {
      setLoading(false);
      setError('');
      return;
    }
    if (!consultaHcId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const data = await getConsultaDetalle(consultaHcId);
      setDetalle(data);
    } catch (e) {
      setError(formatDrfError(e) || 'No se pudo cargar los pedidos de la consulta.');
      setDetalle(null);
    } finally {
      setLoading(false);
    }
  }, [consultaHcId, canEdit, usePendingDraft]);

  useEffect(() => {
    load();
  }, [load]);

  const pacienteIdEfectivo = pacienteIdProp || detalle?.paciente_id || undefined;

  useEffect(() => {
    if (variant !== 'full' || !pacienteIdEfectivo) {
      setEstudiosPaciente([]);
      return;
    }
    let cancelled = false;
    setLoadingHistorial(true);
    listEstudiosComplementarios({ paciente_id: pacienteIdEfectivo })
      .then((list) => {
        if (cancelled) return;
        const idsEstaConsulta = new Set(
          (detalle?.estudios_complementarios ?? []).map((e) => e.id)
        );
        setEstudiosPaciente(
          list.filter((e) => {
            if (consultaHcId && e.consulta_hc === consultaHcId) return false;
            if (idsEstaConsulta.has(e.id)) return false;
            return e.estado !== 'ANULADO';
          })
        );
      })
      .catch(() => {
        if (!cancelled) setEstudiosPaciente([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingHistorial(false);
      });
    return () => {
      cancelled = true;
    };
  }, [variant, pacienteIdEfectivo, consultaHcId, detalle?.estudios_complementarios]);

  const handleAddLabDraft = (payload: {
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
  }) => {
    persistDraft((prev) => ({
      ...prev,
      solicitudesLab: [
        ...prev.solicitudesLab,
        {
          id: newDraftId(),
          ...payload,
        },
      ],
    }));
    setActionError('');
  };

  const handleAddMicroDraft = (payload: {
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
  }) => {
    if (!payload.items.length) return;
    persistDraft((prev) => ({
      ...prev,
      solicitudesMicro: [
        ...(prev.solicitudesMicro || []),
        {
          id: newDraftId(),
          items: payload.items,
          observaciones: payload.observaciones,
          fecha_programada_toma: payload.fecha_programada_toma,
          material_pedido: payload.material_pedido,
        },
      ],
    }));
    setActionError('');
  };

  const handleAgregarEstudioBorrador = () => {
    if (!selectedTipoEstudio) {
      setActionError('Seleccioná un tipo de estudio.');
      return;
    }
    persistDraft((prev) => ({
      ...prev,
      estudios: [
        ...prev.estudios,
        {
          id: newDraftId(),
          tipo_estudio_id: selectedTipoEstudio.id > 0 ? selectedTipoEstudio.id : undefined,
          practica: selectedTipoEstudio.practica,
          tipo_label: formatEstudioTipoLabel(selectedTipoEstudio),
          descripcion_clinica: estudioDesc.trim() || undefined,
        },
      ],
    }));
    setEstudioOpen(false);
    setActionError('');
  };

  const handleEliminarLabBorrador = (id: string) => {
    persistDraft((prev) => ({
      ...prev,
      solicitudesLab: prev.solicitudesLab.filter((s) => s.id !== id),
    }));
  };

  const handleEliminarMicroBorrador = (id: string) => {
    persistDraft((prev) => ({
      ...prev,
      solicitudesMicro: (prev.solicitudesMicro || []).filter((s) => s.id !== id),
    }));
  };

  const handleEliminarEstudioBorrador = (id: string) => {
    persistDraft((prev) => ({
      ...prev,
      estudios: prev.estudios.filter((e) => e.id !== id),
    }));
  };

  const openEstudioDialog = async () => {
    setActionError('');
    setEstudioDesc('');
    setSelectedTipoEstudio(null);
    setEstudioCatalogLoading(true);
    setEstudioOpen(true);
    try {
      const catalog = await listTiposEstudioComplementario();
      setTiposEstudio(buildEstudioCatalogOptions(catalog));
    } catch (e) {
      setActionError(parseEstudiosApiError(e, 'No se pudo cargar el catálogo de estudios.'));
      setTiposEstudio(buildEstudioCatalogOptions([]));
    } finally {
      setEstudioCatalogLoading(false);
    }
  };

  const renderClinicalDialog = (
    open: boolean,
    onClose: () => void,
    title: string,
    children: React.ReactNode,
    actions: React.ReactNode
  ) => (
    <ThemeProvider theme={dialogTheme}>
      <Dialog
        open={open}
        onClose={onClose}
        maxWidth="sm"
        fullWidth
        {...clinicalDrawerDialogProps}
      >
        <DialogTitle>{title}</DialogTitle>
        <DialogContent sx={clinicalDrawerDialogContentSx}>{children}</DialogContent>
        <DialogActions>{actions}</DialogActions>
      </Dialog>
    </ThemeProvider>
  );

  const solicitudesLab = detalle?.solicitudes_laboratorio ?? [];
  const estudiosMicro = detalle?.estudios_microbiologia ?? [];
  const estudios = detalle?.estudios_complementarios ?? [];
  const draftLab = draft.solicitudesLab;
  const draftMicro = draft.solicitudesMicro || [];
  const draftEstudios = draft.estudios;

  const estudioTipoLabel = useCallback(
    (t: TipoEstudioComplementario) => formatEstudioTipoLabel(t),
    []
  );

  if (loading && variant !== 'compact') {
    return (
      <Box display="flex" justifyContent="center" py={4}>
        <CircularProgress size={28} />
      </Box>
    );
  }

  if (error) {
    return (
      <Stack spacing={2}>
        <Alert severity="error">{error}</Alert>
        <Button variant="outlined" size="small" onClick={() => load()}>
          Reintentar
        </Button>
      </Stack>
    );
  }

  const pedidosDialogs = (
    <>
      <NuevaOrdenLimsDialog
        open={labOpen}
        onClose={() => setLabOpen(false)}
        draftMode
        consultaHcId={consultaHcId}
        origenInicial={
          origenPedidoLab || (usePendingDraft ? 'GUARDIA' : 'AMBULATORIO_ICPL')
        }
        onAddDraft={handleAddLabDraft}
        onAddDraftMicro={handleAddMicroDraft}
      />

      {renderClinicalDialog(
        estudioOpen,
        () => setEstudioOpen(false),
        'Solicitar estudio complementario',
        <>
          {actionError && <Alert severity="error" sx={{ mb: 2 }}>{actionError}</Alert>}
          {estudioCatalogLoading ? (
            <Box display="flex" justifyContent="center" py={3}>
              <CircularProgress size={28} />
            </Box>
          ) : (
            <Stack spacing={2} sx={{ mt: 1 }}>
              <Autocomplete
                options={tiposEstudio}
                value={selectedTipoEstudio}
                onChange={(_e, value) => setSelectedTipoEstudio(value)}
                getOptionLabel={estudioTipoLabel}
                isOptionEqualToValue={(a, b) => a.id === b.id}
                filterOptions={(options, state) => filterCatalogOptions(options, state.inputValue)}
                noOptionsText="Sin coincidencias"
                slotProps={clinicalDrawerAutocompleteSlotProps}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    label="Buscar tipo de estudio *"
                    placeholder="Nombre, código o práctica"
                  />
                )}
              />
              <TextField
                fullWidth
                multiline
                rows={3}
                label="Indicación clínica"
                value={estudioDesc}
                onChange={(e) => setEstudioDesc(e.target.value)}
                placeholder="Motivo del estudio, región anatómica, etc."
              />
            </Stack>
          )}
        </>,
        <>
          <Button onClick={() => setEstudioOpen(false)}>
            Cancelar
          </Button>
          <Button
            variant="contained"
            onClick={handleAgregarEstudioBorrador}
            disabled={estudioCatalogLoading || !selectedTipoEstudio}
          >
            Agregar a la consulta
          </Button>
        </>
      )}
    </>
  );

  if (variant === 'compact') {
    if (loading) {
      return (
        <Box sx={{ mt: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
          <CircularProgress size={18} />
          <Typography variant="caption" color="text.secondary">
            Cargando pedidos…
          </Typography>
        </Box>
      );
    }

    const totalPendientes =
      (showLab ? draftLab.length + draftMicro.length : 0) +
      (showEstudios ? draftEstudios.length : 0);

    return (
      <Box
        sx={{
          mt: 2,
          p: 2,
          border: 1,
          borderColor: 'divider',
          borderRadius: 1,
          bgcolor: 'background.default',
        }}
      >
        <Stack spacing={1.5}>
          <Typography variant="subtitle2" fontWeight={600}>
            Pedidos clínicos
          </Typography>

          {actionError && !labOpen && !estudioOpen && (
            <Alert severity="error" onClose={() => setActionError('')}>
              {actionError}
            </Alert>
          )}

          {canEdit && (
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              {showLab && (
              <Button
                size="small"
                variant="outlined"
                startIcon={<Add />}
                onClick={() => setLabOpen(true)}
              >
                Solicitar laboratorio
              </Button>
              )}
              {showEstudios && (
              <Button
                size="small"
                variant="outlined"
                startIcon={<Add />}
                onClick={openEstudioDialog}
              >
                Solicitar estudio
              </Button>
              )}
            </Stack>
          )}

          {totalPendientes > 0 && (
            <Stack spacing={1}>
              {showLab && draftLab.map((sol) => (
                <Stack
                  key={sol.id}
                  direction="row"
                  alignItems="flex-start"
                  justifyContent="space-between"
                  spacing={1}
                  sx={{ py: 0.5 }}
                >
                  <Box sx={{ minWidth: 0, flex: 1 }}>
                    <Typography variant="body2" fontWeight={500}>
                      Lab. Clínico
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block">
                      {[
                        ...sol.examenes_labels,
                        ...sol.paneles_labels.map((p) => `Panel: ${p}`),
                      ].join(' · ') || '—'}
                    </Typography>
                  </Box>
                  {canEdit && (
                    <IconButton
                      size="small"
                      color="error"
                      aria-label="Quitar pedido de laboratorio"
                      onClick={() => handleEliminarLabBorrador(sol.id)}
                    >
                      <Delete fontSize="small" />
                    </IconButton>
                  )}
                </Stack>
              ))}
              {showLab && draftMicro.map((sol) => (
                <Stack
                  key={sol.id}
                  direction="row"
                  alignItems="flex-start"
                  justifyContent="space-between"
                  spacing={1}
                  sx={{ py: 0.5 }}
                >
                  <Box sx={{ minWidth: 0, flex: 1 }}>
                    <Typography variant="body2" fontWeight={500}>
                      Microbiología
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block">
                      {sol.items
                        .map((i) => `${i.cultivo_nombre} (${i.muestra_nombre})`)
                        .join(' · ') || '—'}
                    </Typography>
                  </Box>
                  {canEdit && (
                    <IconButton
                      size="small"
                      color="error"
                      aria-label="Quitar pedido de microbiología"
                      onClick={() => handleEliminarMicroBorrador(sol.id)}
                    >
                      <Delete fontSize="small" />
                    </IconButton>
                  )}
                </Stack>
              ))}
              {showEstudios && draftEstudios.map((est) => (
                <Stack
                  key={est.id}
                  direction="row"
                  alignItems="flex-start"
                  justifyContent="space-between"
                  spacing={1}
                  sx={{ py: 0.5 }}
                >
                  <Box sx={{ minWidth: 0, flex: 1 }}>
                    <Typography variant="body2" fontWeight={500}>
                      {est.tipo_label}
                    </Typography>
                    {est.descripcion_clinica && (
                      <Typography variant="caption" color="text.secondary" display="block">
                        {est.descripcion_clinica}
                      </Typography>
                    )}
                  </Box>
                  {canEdit && (
                    <IconButton
                      size="small"
                      color="error"
                      aria-label="Quitar estudio"
                      onClick={() => handleEliminarEstudioBorrador(est.id)}
                    >
                      <Delete fontSize="small" />
                    </IconButton>
                  )}
                </Stack>
              ))}
            </Stack>
          )}

          {canEdit && totalPendientes === 0 && (
            <Typography variant="caption" color="text.secondary">
              Opcional. Los pedidos se registran al guardar y cerrar la atención.
            </Typography>
          )}
        </Stack>
        {pedidosDialogs}
      </Box>
    );
  }

  return (
    <Stack spacing={3}>
      {canEdit && (
        <Alert severity="info">
          Los pedidos de laboratorio y estudios se registrarán al usar{' '}
          <strong>Guardar y cerrar consulta</strong> en el detalle clínico.
        </Alert>
      )}

      {actionError && !labOpen && !estudioOpen && (
        <Alert severity="error" onClose={() => setActionError('')}>
          {actionError}
        </Alert>
      )}

      {showLab && (
      <Box>
        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
          <Typography variant="subtitle1" fontWeight={600}>
            Análisis de laboratorio
          </Typography>
          {canEdit && (
            <Button size="small" startIcon={<Add />} onClick={() => setLabOpen(true)}>
              Solicitar análisis
            </Button>
          )}
        </Stack>
        {canEdit ? (
          draftLab.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No hay pedidos de laboratorio pendientes.
            </Typography>
          ) : (
            <Stack spacing={2}>
              {draftLab.map((sol) => (
                <Box key={sol.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.5 }}>
                  <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" mb={1}>
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Typography variant="body2" fontWeight={600}>
                        Pedido de laboratorio
                      </Typography>
                      <Chip label="Pendiente de guardar" size="small" color="warning" variant="outlined" />
                    </Stack>
                    <IconButton
                      size="small"
                      color="error"
                      aria-label="Eliminar pedido de laboratorio"
                      onClick={() => handleEliminarLabBorrador(sol.id)}
                    >
                      <Delete fontSize="small" />
                    </IconButton>
                  </Stack>
                  <Typography variant="caption" color="text.secondary" display="block">
                    {[
                      ...sol.examenes_labels,
                      ...sol.paneles_labels.map((p) => `Panel: ${p}`),
                    ].join(' · ') || '—'}
                  </Typography>
                  {sol.observaciones && (
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                      {sol.observaciones}
                    </Typography>
                  )}
                </Box>
              ))}
            </Stack>
          )
        ) : solicitudesLab.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No hay pedidos de laboratorio en esta consulta.
          </Typography>
        ) : (
          <Stack spacing={2}>
            {solicitudesLab.map((sol) => (
              <Box key={sol.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.5 }}>
                <Stack direction="row" spacing={1} alignItems="center" mb={1} flexWrap="wrap">
                  <Typography variant="body2" fontWeight={600}>
                    {sol.numero || `Orden #${sol.id}`}
                  </Typography>
                  <Chip
                    label={labelEstadoOrdenGeneral(sol.estado)}
                    size="small"
                    color={estadoOrdenColor(sol.estado as EstadoSolicitudLims)}
                  />
                  {sol.material_pedido ? (
                    <Chip label={sol.material_pedido} size="small" variant="outlined" />
                  ) : null}
                  <Typography variant="caption" color="text.secondary">
                    {formatFechaHoraDisplay(sol.fecha_solicitud)}
                  </Typography>
                  {canDownloadInformeClinicoPdf(currentUser, sol.estado) && (
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={() => {
                        void downloadInformeLimsPdf(sol.id).catch((err) =>
                          toast.error(formatLimsPdfDownloadError(err))
                        );
                      }}
                    >
                      {sol.estado === 'INFORMADO_PARCIAL' ? 'PDF parcial' : 'PDF'}
                    </Button>
                  )}
                </Stack>
                {sol.estado === 'INFORMADO_PARCIAL' && (
                  <Alert severity="warning" sx={{ mb: 1, py: 0.5 }}>
                    Informe parcial vigente
                  </Alert>
                )}
                <Typography variant="caption" color="text.secondary" display="block" mb={1}>
                  {[...sol.tipos_examen_nombres, ...sol.paneles_nombres.map((p) => `Panel: ${p}`)].join(' · ') || '—'}
                </Typography>
                {sol.resultados.length > 0 ? (
                  <ResultadosOrdenLista
                    modo="clinico"
                    estadoOrden={sol.estado}
                    orden={{
                      tipos_examen: sol.tipos_examen,
                      paneles_resumen: (sol.paneles_resumen ?? []).map((p) => ({
                        id: p.id,
                        codigo: p.codigo || '',
                        nombre: p.nombre,
                        tipos_examen_ids: p.tipos_examen_ids,
                      })),
                      orden_grupos_informe: sol.orden_grupos_informe,
                    }}
                    resultados={sol.resultados.map(
                      (res): ResultadoExamenLims => ({
                        id: res.id,
                        solicitud: sol.id,
                        tipo_examen: res.tipo_examen ?? 0,
                        tipo_examen_nombre: res.tipo_examen_nombre ?? undefined,
                        tipo_examen_codigo: res.tipo_examen_codigo ?? undefined,
                        tipo_examen_muestra_codigo: res.tipo_examen_muestra_codigo ?? undefined,
                        valor_obtenido: res.valor_obtenido ?? '',
                        unidad: res.unidad ?? '',
                        es_patologico: Boolean(res.es_patologico),
                      })
                    )}
                  />
                ) : (
                  <Typography variant="body2" color="text.secondary">
                    {sol.resultados_visibles === false
                      ? MSG_RESULTADOS_SIN_INFORMAR
                      : 'Resultados pendientes.'}
                  </Typography>
                )}
              </Box>
            ))}
          </Stack>
        )}
      </Box>
      )}

      {showLab && !canEdit && estudiosMicro.length > 0 && (
        <Box>
          <Typography variant="subtitle1" fontWeight={600} mb={1}>
            Microbiología
          </Typography>
          <Stack spacing={2}>
            {estudiosMicro.map((est) => {
              const microOpts = {
                tieneInformePreliminar: est.tiene_informe_preliminar,
                tieneInformeFinal: est.tiene_informe_final,
              };
              return (
              <Box key={est.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.5 }}>
                <Stack direction="row" spacing={1} alignItems="center" mb={1} flexWrap="wrap">
                  <Typography variant="body2" fontWeight={600}>
                    {est.numero || `Micro #${est.id}`}
                  </Typography>
                  <Chip
                    label={labelEstadoMicroGeneral(est.estado, microOpts)}
                    size="small"
                    color={estadoMicroGeneralColor(est.estado, microOpts)}
                  />
                  {est.material_pedido ? (
                    <Chip label={est.material_pedido} size="small" variant="outlined" />
                  ) : null}
                  {canDownloadInformeMicroPdf(currentUser, est.estado, {
                    tieneFinalValidado: Boolean(est.tiene_informe_final),
                    tienePreliminarEmitido: Boolean(est.tiene_informe_preliminar),
                  }) && (
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={() => {
                        void downloadInformeMicroPdf(est.id).catch((err) =>
                          toast.error(formatLimsPdfDownloadError(err))
                        );
                      }}
                    >
                      {est.tiene_informe_final
                        ? 'PDF'
                        : est.tiene_informe_preliminar
                          ? 'PDF preliminar'
                          : 'PDF'}
                    </Button>
                  )}
                </Stack>
                {est.tiene_informe_preliminar && !est.tiene_informe_final && (
                  <Alert severity="warning" sx={{ mb: 1, py: 0.5 }}>
                    Informe preliminar vigente
                  </Alert>
                )}
                <Typography variant="caption" color="text.secondary" display="block">
                  {[est.tipo_cultivo_nombre, est.tipo_muestra_micro_nombre]
                    .filter(Boolean)
                    .join(' · ') || '—'}
                </Typography>
              </Box>
              );
            })}
          </Stack>
        </Box>
      )}

      {showLab && canEdit && (draftMicro.length > 0 || estudiosMicro.length > 0) && (
        <Box>
          {estudiosMicro.length > 0 && (
            <>
              <Typography variant="subtitle1" fontWeight={600} mb={1}>
                Microbiología
              </Typography>
              <Stack spacing={2} mb={draftMicro.length ? 2 : 0}>
                {estudiosMicro.map((est) => {
                  const microOpts = {
                    tieneInformePreliminar: est.tiene_informe_preliminar,
                    tieneInformeFinal: est.tiene_informe_final,
                  };
                  return (
                  <Box key={est.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.5 }}>
                    <Stack direction="row" spacing={1} alignItems="center" mb={1} flexWrap="wrap">
                      <Typography variant="body2" fontWeight={600}>
                        {est.numero || `Micro #${est.id}`}
                      </Typography>
                      <Chip
                        label={labelEstadoMicroGeneral(est.estado, microOpts)}
                        size="small"
                        color={estadoMicroGeneralColor(est.estado, microOpts)}
                      />
                      {est.material_pedido ? (
                        <Chip label={est.material_pedido} size="small" variant="outlined" />
                      ) : null}
                      {canDownloadInformeMicroPdf(currentUser, est.estado, {
                        tieneFinalValidado: Boolean(est.tiene_informe_final),
                        tienePreliminarEmitido: Boolean(est.tiene_informe_preliminar),
                      }) && (
                        <Button
                          size="small"
                          variant="outlined"
                          onClick={() => {
                            void downloadInformeMicroPdf(est.id).catch((err) =>
                              toast.error(formatLimsPdfDownloadError(err))
                            );
                          }}
                        >
                          {est.tiene_informe_final
                            ? 'PDF'
                            : est.tiene_informe_preliminar
                              ? 'PDF preliminar'
                              : 'PDF'}
                        </Button>
                      )}
                    </Stack>
                    {est.tiene_informe_preliminar && !est.tiene_informe_final && (
                      <Alert severity="warning" sx={{ mb: 1, py: 0.5 }}>
                        Informe preliminar vigente
                      </Alert>
                    )}
                    <Typography variant="caption" color="text.secondary" display="block">
                      {[est.tipo_cultivo_nombre, est.tipo_muestra_micro_nombre]
                        .filter(Boolean)
                        .join(' · ') || '—'}
                    </Typography>
                  </Box>
                  );
                })}
              </Stack>
            </>
          )}
          {draftMicro.length > 0 && (
            <>
              <Typography variant="subtitle1" fontWeight={600} mb={1}>
                Microbiología (borrador)
              </Typography>
              <Stack spacing={2}>
                {draftMicro.map((sol) => (
                  <Box key={sol.id} sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.5 }}>
                    <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" mb={1}>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <Typography variant="body2" fontWeight={600}>
                          Pedido de microbiología
                        </Typography>
                        <Chip label="Pendiente de guardar" size="small" color="warning" variant="outlined" />
                      </Stack>
                      <IconButton
                        size="small"
                        color="error"
                        aria-label="Eliminar pedido de microbiología"
                        onClick={() => handleEliminarMicroBorrador(sol.id)}
                      >
                        <Delete fontSize="small" />
                      </IconButton>
                    </Stack>
                    <Typography variant="caption" color="text.secondary" display="block">
                      {sol.items
                        .map((i) => `${i.cultivo_nombre} (${i.muestra_nombre})`)
                        .join(' · ') || '—'}
                    </Typography>
                  </Box>
                ))}
              </Stack>
            </>
          )}
        </Box>
      )}

      {showEstudios && (
      <Box>
        <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
          <Typography variant="subtitle1" fontWeight={600}>
            {variant === 'full' ? 'Estudios solicitados en esta consulta' : 'Estudios complementarios'}
          </Typography>
          {canEdit && (
            <Button size="small" startIcon={<Add />} onClick={openEstudioDialog}>
              Solicitar estudio
            </Button>
          )}
        </Stack>
        {canEdit ? (
          draftEstudios.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No hay estudios complementarios pendientes.
            </Typography>
          ) : (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Estudio</TableCell>
                  <TableCell>Estado</TableCell>
                  <TableCell align="right">Acción</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {draftEstudios.map((est) => (
                  <TableRow key={est.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight={500}>
                        {est.tipo_label}
                      </Typography>
                      {est.descripcion_clinica && (
                        <Typography variant="caption" color="text.secondary">
                          {est.descripcion_clinica}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      <Chip label="Pendiente de guardar" size="small" color="warning" variant="outlined" />
                    </TableCell>
                    <TableCell align="right">
                      <IconButton
                        size="small"
                        color="error"
                        aria-label="Eliminar estudio complementario"
                        onClick={() => handleEliminarEstudioBorrador(est.id)}
                      >
                        <Delete fontSize="small" />
                      </IconButton>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )
        ) : estudios.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No hay estudios solicitados en esta consulta.
          </Typography>
        ) : (
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>Estudio</TableCell>
                <TableCell>Estado</TableCell>
                <TableCell align="right">Acción</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {estudios.map((est) => (
                <TableRow key={est.id} hover>
                  <TableCell>
                    <Typography variant="body2" fontWeight={500}>
                      {est.tipo_estudio_nombre || est.practica}
                    </Typography>
                    {est.descripcion_clinica && (
                      <Typography variant="caption" color="text.secondary">
                        {est.descripcion_clinica}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    <Chip label={est.estado} size="small" />
                  </TableCell>
                  <TableCell align="right">
                    <Button
                      size="small"
                      endIcon={<OpenInNew fontSize="small" />}
                      onClick={() =>
                        navigate(`/estudios-complementarios/${est.id}`, backFromHere())
                      }
                    >
                      Ver
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Box>
      )}

      {showEstudios && variant === 'full' && pacienteIdEfectivo ? (
        <Box>
          <Typography variant="subtitle1" fontWeight={600} mb={1}>
            Estudios del paciente
          </Typography>
          <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
            Historial de estudios complementarios del paciente (otras consultas). Los resultados se
            cargan en el detalle del estudio.
          </Typography>
          {loadingHistorial ? (
            <Box display="flex" justifyContent="center" py={2}>
              <CircularProgress size={22} />
            </Box>
          ) : estudiosPaciente.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No hay otros estudios registrados para este paciente.
            </Typography>
          ) : (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Estudio</TableCell>
                  <TableCell>Estado</TableCell>
                  <TableCell align="right">Acción</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {estudiosPaciente.map((est) => (
                  <TableRow key={est.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight={500}>
                        {est.tipo_estudio_nombre || labelPractica(est.practica)}
                      </Typography>
                      {est.fecha_solicitud && (
                        <Typography variant="caption" color="text.secondary" display="block">
                          {new Date(est.fecha_solicitud).toLocaleDateString()}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell>
                      <Chip
                        label={ESTADO_LABELS[est.estado] || est.estado}
                        size="small"
                      />
                    </TableCell>
                    <TableCell align="right">
                      <Button
                        size="small"
                        endIcon={<OpenInNew fontSize="small" />}
                        onClick={() =>
                        navigate(`/estudios-complementarios/${est.id}`, backFromHere())
                      }
                      >
                        Ver
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Box>
      ) : null}

      {pedidosDialogs}
    </Stack>
  );
};

export default ConsultaPedidosPanel;
export { ConsultaPedidosPanel };
