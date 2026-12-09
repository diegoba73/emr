import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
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
  Stack,
  TextField,
  Typography,
} from '@mui/material';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import { canSelectMedicoPedidoLims } from '../../utils/limsAccess';
import { getCurrentMedicoId } from '../../utils/turnoPermissions';
import {
  createEstudioComplementario,
  listTiposEstudioComplementario,
} from '../../services/estudiosComplementariosApi';
import { parseEstudiosApiError } from '../../modules/estudios/apiErrors';
import { labelPractica } from '../../modules/estudios/constants';
import type {
  RevistaEstudioItem,
  RevistaInternacionContexto,
} from '../../services/internacion';
import type { Paciente } from '../../types';
import type { TipoEstudioComplementario } from '../../types/estudios';
import { buildEstudioTipoCatalogOptions } from '../../utils/estudioTipoCatalog';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

interface InternacionEstudiosPanelProps {
  contexto: RevistaInternacionContexto | null;
  loading: boolean;
  error: string | null;
  canPedir: boolean;
  paciente: Paciente | null;
  medicoId: number | null;
  onRefresh: () => void;
}

const formatFecha = (iso: string | null | undefined) =>
  iso ? formatFechaHoraDisplay(iso) : '—';

const buildEstudiosHistoria = (
  contexto: RevistaInternacionContexto | null,
): RevistaEstudioItem[] => {
  if (!contexto) return [];
  return [...contexto.estudios].sort((a, b) => {
    const fa = a.fecha_solicitud || '';
    const fb = b.fecha_solicitud || '';
    return fa < fb ? 1 : fa > fb ? -1 : 0;
  });
};

const InternacionEstudiosPanel: React.FC<InternacionEstudiosPanelProps> = ({
  contexto,
  loading,
  error,
  canPedir,
  paciente,
  medicoId,
  onRefresh,
}) => {
  const navigate = useNavigate();
  const { currentUser } = useData();
  const [pedidoError, setPedidoError] = useState<string | null>(null);
  const [estudioOpen, setEstudioOpen] = useState(false);
  const [estudioSaving, setEstudioSaving] = useState(false);
  const [tiposEstudio, setTiposEstudio] = useState<TipoEstudioComplementario[]>([]);
  const [selectedTipoEstudio, setSelectedTipoEstudio] = useState<TipoEstudioComplementario | null>(null);
  const [estudioDesc, setEstudioDesc] = useState('');
  const [estudioCatalogLoading, setEstudioCatalogLoading] = useState(false);

  const historia = useMemo(() => buildEstudiosHistoria(contexto), [contexto]);

  const abrirPedidoEstudios = async () => {
    setPedidoError(null);
    if (!paciente?.id) {
      setPedidoError('No hay paciente cargado para solicitar estudios.');
      return;
    }
    setEstudioDesc('');
    setSelectedTipoEstudio(null);
    setEstudioCatalogLoading(true);
    setEstudioOpen(true);
    try {
      const catalog = await listTiposEstudioComplementario();
      setTiposEstudio(buildEstudioTipoCatalogOptions(catalog));
    } catch (e) {
      setPedidoError(parseEstudiosApiError(e, 'No se pudo cargar el catálogo de estudios.'));
      setTiposEstudio([]);
    } finally {
      setEstudioCatalogLoading(false);
    }
  };

  const guardarEstudio = async () => {
    if (!paciente?.id || !selectedTipoEstudio) return;
    setEstudioSaving(true);
    try {
      await createEstudioComplementario({
        paciente_id: paciente.id,
        practica: selectedTipoEstudio.practica,
        tipo_estudio: selectedTipoEstudio.id > 0 ? selectedTipoEstudio.id : null,
        descripcion_clinica: estudioDesc.trim() || undefined,
        medico_solicitante: canSelectMedicoPedidoLims(currentUser)
          ? medicoId
          : getCurrentMedicoId(currentUser) ?? medicoId ?? null,
        origen: 'INTERNO',
      });
      toast.success('Estudio complementario solicitado.');
      setEstudioOpen(false);
      onRefresh();
    } catch (e) {
      setPedidoError(parseEstudiosApiError(e, 'No se pudo solicitar el estudio.'));
    } finally {
      setEstudioSaving(false);
    }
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
            Estudios
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Estudios complementarios solicitados en este episodio.
          </Typography>
        </Box>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          {canPedir && (
            <Button
              variant="contained"
              size="small"
              onClick={() => void abrirPedidoEstudios()}
            >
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

      {!historia.length ? (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Todavía no hay estudios complementarios en esta internación.
        </Typography>
      ) : (
        <Stack spacing={1} sx={{ mb: 2 }}>
          {historia.map((est) => (
            <Box
              key={`estudio-${est.id}`}
              sx={{ border: 1, borderColor: 'divider', borderRadius: 1, p: 1.25 }}
            >
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                <Chip size="small" label="Estudio" color="secondary" variant="outlined" />
                <Typography variant="body2" fontWeight={600}>
                  {formatFecha(est.fecha_solicitud)}
                </Typography>
                <Typography variant="body2">
                  {est.tipo_nombre || est.practica}
                </Typography>
                <Chip size="small" label={est.estado} />
                <Button
                  size="small"
                  onClick={() => navigate(`/estudios-complementarios/${est.id}`)}
                >
                  Abrir estudio
                </Button>
              </Stack>
            </Box>
          ))}
        </Stack>
      )}

      <Dialog open={estudioOpen} onClose={() => setEstudioOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Solicitar estudio complementario</DialogTitle>
        <DialogContent>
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
                getOptionLabel={(t) => {
                  const mod = labelPractica(t.practica);
                  return mod && mod !== t.nombre && mod !== t.practica
                    ? `${t.nombre} (${mod})`
                    : t.nombre;
                }}
                isOptionEqualToValue={(a, b) => a.id === b.id}
                renderInput={(params) => (
                  <TextField {...params} label="Tipo de estudio" placeholder="Buscar…" />
                )}
              />
              <TextField
                fullWidth
                multiline
                rows={3}
                label="Indicación clínica"
                value={estudioDesc}
                onChange={(e) => setEstudioDesc(e.target.value)}
              />
            </Stack>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEstudioOpen(false)}>Cancelar</Button>
          <Button
            variant="contained"
            onClick={() => void guardarEstudio()}
            disabled={estudioCatalogLoading || estudioSaving || !selectedTipoEstudio}
          >
            {estudioSaving ? <CircularProgress size={20} /> : 'Solicitar'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default InternacionEstudiosPanel;
