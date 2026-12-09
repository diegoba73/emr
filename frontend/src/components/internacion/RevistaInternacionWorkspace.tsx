import React, { useEffect, useMemo, useState } from 'react';
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Stack,
  Typography,
} from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import EvolucionInternacionForm from '../../modules/atenciones/components/forms/EvolucionInternacionForm';
import RevistaHcDiarioAccordions from './hc/RevistaHcDiarioAccordions';
import type {
  RevistaInternacionContexto,
  RevistaEvolucionItem,
} from '../../services/internacion';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

type HistoriaEvento = {
  key: string;
  kind: 'evolucion';
  fecha: string;
  item: RevistaEvolucionItem;
};

interface RevistaInternacionWorkspaceProps {
  internacionId: number;
  contexto: RevistaInternacionContexto | null;
  loading: boolean;
  error: string | null;
  canOperateClinica: boolean;
  canWriteSoap: boolean;
  canWriteEnfermeria: boolean;
  canWriteKinesiologia: boolean;
  atencionHoyId: number | null;
  ensuringAtencion: boolean;
  onEnsureAtencion: () => Promise<number | null>;
  onRefresh: () => void;
  onIniciarInterconsulta?: () => void;
  iniciandoInterconsulta?: boolean;
  onAbrirAtencion?: (atencionId: number) => void;
}

const soapPreview = (evo: RevistaEvolucionItem) =>
  [evo.analisis, evo.objetivo, evo.subjetivo, evo.plan].find((t) => t && t.trim()) || 'Sin texto';

const formatFecha = (iso: string | null | undefined) =>
  iso ? formatFechaHoraDisplay(iso) : '—';

const buildHistoria = (contexto: RevistaInternacionContexto | null): HistoriaEvento[] => {
  if (!contexto) return [];
  return contexto.evoluciones
    .map((evo) => ({
      key: `evo-${evo.atencion_id}`,
      kind: 'evolucion' as const,
      fecha: evo.fecha_evolucion || evo.fecha_admision || '',
      item: evo,
    }))
    .sort((a, b) => (a.fecha < b.fecha ? 1 : a.fecha > b.fecha ? -1 : 0));
};

const RevistaInternacionWorkspace: React.FC<RevistaInternacionWorkspaceProps> = ({
  internacionId,
  contexto,
  loading,
  error,
  canOperateClinica,
  canWriteSoap,
  canWriteEnfermeria,
  canWriteKinesiologia,
  atencionHoyId,
  ensuringAtencion,
  onEnsureAtencion,
  onRefresh,
  onIniciarInterconsulta,
  iniciandoInterconsulta = false,
  onAbrirAtencion,
}) => {
  const [soapOpen, setSoapOpen] = useState(false);
  const [pedidoError, setPedidoError] = useState<string | null>(null);
  const [localAtencionId, setLocalAtencionId] = useState<number | null>(null);
  const [eventoAbierto, setEventoAbierto] = useState<string | null>(null);

  const effectiveAtencionId = atencionHoyId ?? localAtencionId;
  const historia = useMemo(() => buildHistoria(contexto), [contexto]);
  const showEnfermeria = canWriteEnfermeria;
  const showKinesiologia = canWriteKinesiologia;
  const showEvolucionMedica = canWriteSoap || (!showEnfermeria && !showKinesiologia);

  const ensureSoap = async () => {
    setPedidoError(null);
    let id = effectiveAtencionId;
    if (!id) {
      id = await onEnsureAtencion();
    }
    if (!id) {
      setPedidoError('No se pudo preparar la evolución de hoy.');
      setSoapOpen(false);
      return;
    }
    setLocalAtencionId(id);
    setSoapOpen(true);
  };

  useEffect(() => {
    if (atencionHoyId) setLocalAtencionId(atencionHoyId);
  }, [atencionHoyId]);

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
            Revista de sala
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Controles y notas del día, evolución médica e historial clínico del episodio.
          </Typography>
        </Box>
        <Button size="small" onClick={onRefresh} disabled={loading}>
          Actualizar
        </Button>
      </Stack>

      {(contexto?.dias_internacion != null || contexto?.tipo_dieta) && (
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 2 }}>
          {contexto.dias_internacion != null && (
            <Chip size="small" label={`${contexto.dias_internacion} día(s) de internación`} />
          )}
          {contexto.tipo_dieta && (
            <Chip size="small" variant="outlined" label={`Dieta: ${contexto.tipo_dieta}`} />
          )}
        </Stack>
      )}

      {pedidoError && (
        <Alert severity="error" sx={{ mb: 1 }} onClose={() => setPedidoError(null)}>
          {pedidoError}
        </Alert>
      )}

      <RevistaHcDiarioAccordions
        internacionId={internacionId}
        canWriteEnfermeria={canWriteEnfermeria}
        canWriteKinesiologia={canWriteKinesiologia}
        showEnfermeria={showEnfermeria}
        showKinesiologia={showKinesiologia}
      />

      {showEvolucionMedica && (
      <Accordion
        expanded={soapOpen}
        onChange={(_, expanded) => {
          if (expanded) {
            if (canWriteSoap) {
              void ensureSoap();
            } else {
              setSoapOpen(true);
            }
          } else {
            setSoapOpen(false);
          }
        }}
        disableGutters
        sx={{ border: 1, borderColor: 'divider', borderRadius: 1, mb: 2, '&:before': { display: 'none' } }}
      >
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <Typography variant="subtitle2" fontWeight={700}>
                Evolución médica
              </Typography>
              {contexto?.evolucion_hoy && (
                <Chip size="small" label="Registrada hoy" color="success" variant="outlined" />
              )}
            </Stack>
            <Typography variant="caption" color="text.secondary" display="block">
              Nota del médico tratante en la revista de sala. Una por día.
            </Typography>
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          {!canWriteSoap ? (
            <Alert severity="info">
              La evolución médica la carga el médico tratante. Podés leerla en el historial del episodio.
            </Alert>
          ) : ensuringAtencion || !effectiveAtencionId ? (
            <Stack direction="row" spacing={1} alignItems="center">
              <CircularProgress size={18} />
              <Typography variant="body2">Preparando evolución de hoy…</Typography>
            </Stack>
          ) : (
            <Stack spacing={2}>
              <EvolucionInternacionForm
                atencionId={effectiveAtencionId}
                canEdit={canWriteSoap}
                variant="revista"
                onSaveSuccess={onRefresh}
              />
              {onIniciarInterconsulta && (
                <Box sx={{ pt: 1, borderTop: 1, borderColor: 'divider' }}>
                  <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
                    Si otro profesional o especialidad deja una nota adicional en este episodio:
                  </Typography>
                  <Button
                    variant="text"
                    size="small"
                    onClick={onIniciarInterconsulta}
                    disabled={iniciandoInterconsulta}
                  >
                    Interconsulta de especialista
                  </Button>
                </Box>
              )}
            </Stack>
          )}
        </AccordionDetails>
      </Accordion>
      )}

      <Typography variant="overline" color="text.secondary">
        Historial del episodio
      </Typography>
      {!historia.length ? (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Todavía no hay evoluciones en esta internación.
        </Typography>
      ) : (
        <Stack spacing={1} sx={{ mb: 2 }}>
          {historia.map((ev) => {
            const abierto = eventoAbierto === ev.key;
            const evo = ev.item;
            const esAtencionEditable =
              canOperateClinica
              && onAbrirAtencion
              && (evo.tipo_evolucion === 'INTERCONSULTA' || evo.tipo_evolucion === 'NOTA_ENFERMERIA');
            return (
              <Box
                key={ev.key}
                sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.25 }}
              >
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                  <Chip size="small" label="Evolución" color="warning" variant="outlined" />
                  <Typography variant="body2" fontWeight={600}>
                    {formatFecha(ev.fecha)}
                  </Typography>
                  <Typography variant="body2">{evo.tipo_evolucion_display}</Typography>
                  <Chip size="small" label={evo.estado_clinico} />
                  <Button size="small" onClick={() => setEventoAbierto(abierto ? null : ev.key)}>
                    {abierto ? 'Ocultar' : 'Ver'}
                  </Button>
                  {esAtencionEditable && (
                    <Button size="small" onClick={() => onAbrirAtencion(evo.atencion_id)}>
                      Abrir
                    </Button>
                  )}
                </Stack>
                {abierto && (
                  <Box sx={{ mt: 1 }}>
                    {evo.medico_nombre && (
                      <Typography variant="caption" color="text.secondary" display="block">
                        {evo.medico_nombre}
                      </Typography>
                    )}
                    <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                      {soapPreview(evo)}
                    </Typography>
                  </Box>
                )}
              </Box>
            );
          })}
        </Stack>
      )}
    </Box>
  );
};

export default RevistaInternacionWorkspace;
