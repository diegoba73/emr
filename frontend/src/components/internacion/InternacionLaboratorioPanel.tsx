import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Stack,
  Typography,
} from '@mui/material';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import {
  canAccessMicrobiologiaLectura,
  canDownloadInformeClinicoPdf,
  canDownloadInformeMicroPdf,
  canOpenDetalleOrdenLab,
  MSG_RESULTADOS_SIN_INFORMAR,
  pathDetalleEstudioMicro,
  pathDetalleOrdenLab,
} from '../../utils/limsAccess';
import { labelEstadoOrdenLims, estadoOrdenColor } from '../../utils/limsEstadosOrden';
import {
  estadoMicroGeneralColor,
  labelEstadoMicroGeneral,
} from '../../utils/limsEstadosMicro';
import { withNavBack } from '../../utils/navBack';
import { downloadInformeLimsPdf } from '../../services/limsApi';
import { downloadInformeMicroPdf } from '../../services/limsMicroApi';
import { formatLimsPdfDownloadError } from '../../utils/limsDownload';
import NuevaOrdenLimsDialog from '../lims/NuevaOrdenLimsDialog';
import ResultadosOrdenLista from '../lims/ResultadosOrdenLista';
import type { EstadoSolicitudLims, OrigenSolicitudLims, ResultadoExamenLims } from '../../types/lims';
import type {
  RevistaAmbitoPedido,
  RevistaInternacionContexto,
  RevistaLabItem,
  RevistaMicroItem,
} from '../../services/internacion';
import type { Paciente } from '../../types';
import { formatFechaLocal, startOfLocalDay } from '../../utils/limsOrdenesFecha';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

type LabEvento =
  | { key: string; kind: 'lab'; fecha: string; item: RevistaLabItem }
  | { key: string; kind: 'micro'; fecha: string; item: RevistaMicroItem };

interface InternacionLaboratorioPanelProps {
  contexto: RevistaInternacionContexto | null;
  loading: boolean;
  error: string | null;
  canPedir: boolean;
  paciente: Paciente | null;
  medicoId: number | null;
  origenLimsInicial?: OrigenSolicitudLims | null;
  onRefresh: () => void;
}

const formatFecha = (iso: string | null | undefined) =>
  iso ? formatFechaHoraDisplay(iso) : '—';

const buildLabHistoria = (contexto: RevistaInternacionContexto | null): LabEvento[] => {
  if (!contexto) return [];
  const eventos: LabEvento[] = [];
  for (const lab of contexto.laboratorio) {
    eventos.push({
      key: `lab-${lab.id}`,
      kind: 'lab',
      fecha: lab.fecha_solicitud || '',
      item: lab,
    });
  }
  for (const micro of contexto.microbiologia || []) {
    eventos.push({
      key: `micro-${micro.id}`,
      kind: 'micro',
      fecha: micro.fecha_solicitud || '',
      item: micro,
    });
  }
  const ts = (iso: string) => {
    const t = Date.parse(iso);
    return Number.isNaN(t) ? 0 : t;
  };
  return eventos.sort((a, b) => ts(b.fecha) - ts(a.fecha));
};

const AMBITO_CHIP: Record<
  RevistaAmbitoPedido,
  { label: string; color: 'error' | 'success' | 'default' }
> = {
  GUARDIA: { label: 'Guardia', color: 'error' },
  INTERNACION: { label: 'Internación', color: 'success' },
  AMBULATORIO: { label: 'Ambulatorio', color: 'default' },
};

const AmbitoChip: React.FC<{ ambito?: RevistaAmbitoPedido; origenDisplay?: string | null }> = ({
  ambito,
  origenDisplay,
}) => {
  if (!ambito) return null;
  const cfg = AMBITO_CHIP[ambito];
  return (
    <Chip
      size="small"
      variant="outlined"
      color={cfg.color}
      label={cfg.label}
      title={origenDisplay || undefined}
    />
  );
};

const InternacionLaboratorioPanel: React.FC<InternacionLaboratorioPanelProps> = ({
  contexto,
  loading,
  error,
  canPedir,
  paciente,
  medicoId,
  origenLimsInicial = null,
  onRefresh,
}) => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  const puedeAbrirLab = canOpenDetalleOrdenLab(currentUser);
  const puedeAbrirMicro = canAccessMicrobiologiaLectura(currentUser);
  const [pedidoOpen, setPedidoOpen] = useState(false);
  const [pedidoError, setPedidoError] = useState<string | null>(null);
  const [eventoAbierto, setEventoAbierto] = useState<string | null>(null);

  const historia = useMemo(() => buildLabHistoria(contexto), [contexto]);
  const hoyExtraccion = formatFechaLocal(startOfLocalDay());
  const labProgramadaOtroDia =
    contexto?.laboratorio.find(
      (l) =>
        l.ambito !== 'AMBULATORIO' &&
        l.estado !== 'FINALIZADO' &&
        Boolean(l.fecha_programada_toma) &&
        l.fecha_programada_toma !== hoyExtraccion,
    ) ?? null;

  const abrirPedidoLab = () => {
    setPedidoError(null);
    if (!paciente?.id) {
      setPedidoError('No hay paciente cargado para solicitar laboratorio.');
      return;
    }
    setPedidoOpen(true);
  };

  if (loading && !contexto) {
    return (
      <Box display="flex" justifyContent="center" py={4}>
        <CircularProgress size={28} />
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ mb: 2 }}>
        {error}
      </Alert>
    );
  }

  return (
    <Box>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        justifyContent="space-between"
        alignItems={{ xs: 'stretch', sm: 'center' }}
        spacing={1}
        sx={{ mb: 2 }}
      >
        <Box>
          <Typography variant="subtitle1" fontWeight={700}>
            Laboratorio
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Guardia, internación y ambulatorio reciente, del más nuevo al más viejo.
          </Typography>
        </Box>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          {canPedir && (
            <Button variant="contained" size="small" onClick={abrirPedidoLab}>
              Solicitar pedido
            </Button>
          )}
          <Button size="small" onClick={onRefresh} disabled={loading}>
            Actualizar
          </Button>
        </Stack>
      </Stack>

      {pedidoError && (
        <Alert severity="error" sx={{ mb: 1 }} onClose={() => setPedidoError(null)}>
          {pedidoError}
        </Alert>
      )}

      {canPedir && labProgramadaOtroDia && (
        <Alert severity="info" sx={{ mb: 2 }}>
          Hay una orden programada para otro día
          {labProgramadaOtroDia.numero ? ` (${labProgramadaOtroDia.numero})` : ''}
          {labProgramadaOtroDia.fecha_programada_toma
            ? ` — extracción ${labProgramadaOtroDia.fecha_programada_toma}`
            : ''}
          . Podés pedir análisis para hoy igual.
        </Alert>
      )}

      {!historia.length ? (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Todavía no hay pedidos de laboratorio en esta internación.
        </Typography>
      ) : (
        <Stack spacing={1} sx={{ mb: 2 }}>
          {historia.map((ev) => {
            const abierto = eventoAbierto === ev.key;
            if (ev.kind === 'lab') {
              const lab = ev.item;
              return (
                <Box
                  key={ev.key}
                  sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.25 }}
                >
                  <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                    <Chip size="small" label="Análisis" color="primary" variant="outlined" />
                    <AmbitoChip ambito={lab.ambito} origenDisplay={lab.origen_display} />
                    <Typography variant="body2" fontWeight={600}>
                      {formatFecha(ev.fecha)}
                    </Typography>
                    <Typography variant="body2">
                      {lab.numero || `Orden #${lab.id}`}
                    </Typography>
                    <Chip
                      size="small"
                      label={labelEstadoOrdenLims(lab.estado)}
                      color={estadoOrdenColor(lab.estado as EstadoSolicitudLims)}
                    />
                    <Button size="small" onClick={() => setEventoAbierto(abierto ? null : ev.key)}>
                      {abierto ? 'Ocultar' : 'Ver'}
                    </Button>
                    {puedeAbrirLab && (
                      <Button
                        size="small"
                        onClick={() =>
                          navigate(
                            pathDetalleOrdenLab(currentUser, lab.id),
                            withNavBack('/internacion', '← Volver a internación')
                          )
                        }
                      >
                        Abrir en laboratorio
                      </Button>
                    )}
                    {canDownloadInformeClinicoPdf(currentUser, lab.estado) && (
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={() => {
                          void downloadInformeLimsPdf(lab.id).catch((err) =>
                            toast.error(formatLimsPdfDownloadError(err))
                          );
                        }}
                      >
                        {lab.estado === 'INFORMADO_PARCIAL' ? 'PDF parcial' : 'PDF informe'}
                      </Button>
                    )}
                  </Stack>
                  {abierto && (
                    <Box sx={{ mt: 1 }}>
                      {lab.estado === 'INFORMADO_PARCIAL' && (
                        <Alert severity="warning" sx={{ mb: 1 }}>
                          Informe parcial: hay resultados disponibles, pero la orden aún no está
                          completa. Al validar el definitivo, este parcial deja de estar vigente.
                        </Alert>
                      )}
                      <Typography variant="caption" color="text.secondary" display="block" mb={1}>
                        {[...lab.examenes, ...lab.paneles.map((p) => `Panel: ${p}`)].join(' · ') || '—'}
                      </Typography>
                      {lab.resultados.length > 0 ? (
                        <ResultadosOrdenLista
                          modo="clinico"
                          estadoOrden={lab.estado}
                          orden={{
                            tipos_examen: lab.tipos_examen,
                            paneles_resumen: (lab.paneles_resumen ?? []).map((p) => ({
                              id: p.id,
                              codigo: p.codigo || '',
                              nombre: p.nombre,
                              tipos_examen_ids: p.tipos_examen_ids,
                            })),
                            orden_grupos_informe: lab.orden_grupos_informe,
                          }}
                          resultados={lab.resultados.map(
                            (r): ResultadoExamenLims => ({
                              id: r.id,
                              solicitud: lab.id,
                              tipo_examen: r.tipo_examen ?? 0,
                              tipo_examen_nombre: r.tipo_examen_nombre ?? r.examen ?? undefined,
                              tipo_examen_codigo: r.tipo_examen_codigo ?? undefined,
                              tipo_examen_muestra_codigo: r.tipo_examen_muestra_codigo ?? undefined,
                              valor_obtenido: r.valor_obtenido ?? r.valor ?? '',
                              unidad: r.unidad ?? '',
                              es_patologico: Boolean(r.es_patologico),
                            })
                          )}
                        />
                      ) : (
                        <Typography variant="body2" color="text.secondary">
                          {lab.resultados_visibles === false
                            ? MSG_RESULTADOS_SIN_INFORMAR
                            : 'Sin resultados cargados todavía.'}
                        </Typography>
                      )}
                    </Box>
                  )}
                </Box>
              );
            }

            const micro = ev.item;
            const detalleMicro = [micro.cultivo_nombre, micro.muestra_nombre]
              .filter(Boolean)
              .join(' · ');
            const microInformeOpts = {
              tieneInformePreliminar: Boolean(micro.tiene_informe_preliminar),
              tieneInformeFinal: Boolean(micro.tiene_informe_final),
            };
            return (
              <Box
                key={ev.key}
                sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.25 }}
              >
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                  <Chip size="small" label="Micro" color="secondary" variant="outlined" />
                  <AmbitoChip ambito={micro.ambito} origenDisplay={micro.origen_display} />
                  <Typography variant="body2" fontWeight={600}>
                    {formatFecha(ev.fecha)}
                  </Typography>
                  <Typography variant="body2">
                    {micro.numero || `Estudio #${micro.id}`}
                  </Typography>
                  <Chip
                    size="small"
                    label={labelEstadoMicroGeneral(micro.estado, microInformeOpts)}
                    color={estadoMicroGeneralColor(micro.estado, microInformeOpts)}
                  />
                  <Button size="small" onClick={() => setEventoAbierto(abierto ? null : ev.key)}>
                    {abierto ? 'Ocultar' : 'Ver'}
                  </Button>
                  {puedeAbrirMicro && (
                    <Button
                      size="small"
                      onClick={() =>
                        navigate(
                          pathDetalleEstudioMicro(micro.id),
                          withNavBack('/internacion', '← Volver a internación')
                        )
                      }
                    >
                      Abrir en laboratorio
                    </Button>
                  )}
                  {canDownloadInformeMicroPdf(currentUser, micro.estado, {
                    tieneFinalValidado: microInformeOpts.tieneInformeFinal,
                    tienePreliminarEmitido: microInformeOpts.tieneInformePreliminar,
                  }) && (
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={() => {
                        void downloadInformeMicroPdf(micro.id).catch((err) =>
                          toast.error(formatLimsPdfDownloadError(err))
                        );
                      }}
                    >
                      {microInformeOpts.tieneInformeFinal
                        ? 'PDF informe'
                        : microInformeOpts.tieneInformePreliminar
                          ? 'PDF preliminar'
                          : 'PDF informe'}
                    </Button>
                  )}
                </Stack>
                {abierto && (
                  <Box sx={{ mt: 1 }}>
                    {microInformeOpts.tieneInformePreliminar &&
                      !microInformeOpts.tieneInformeFinal && (
                        <Alert severity="warning" sx={{ mb: 1 }}>
                          Informe preliminar: hay avance disponible. Al validar el final, este
                          preliminar deja de estar vigente.
                        </Alert>
                      )}
                    <Typography variant="body2" color="text.secondary">
                      {detalleMicro || 'Pedido de microbiología.'}
                    </Typography>
                  </Box>
                )}
              </Box>
            );
          })}
        </Stack>
      )}

      {paciente && (
        <NuevaOrdenLimsDialog
          open={pedidoOpen}
          onClose={() => setPedidoOpen(false)}
          pacienteInicial={paciente}
          medicoId={medicoId}
          origenInicial={origenLimsInicial}
          onCreated={() => {
            setPedidoOpen(false);
            onRefresh();
          }}
          onCreatedMicro={() => {
            setPedidoOpen(false);
            onRefresh();
          }}
        />
      )}
    </Box>
  );
};

export default InternacionLaboratorioPanel;
