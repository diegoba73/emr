import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  Box,
  Typography,
  Button,
  Stack,
  Chip,
  Alert,
  CircularProgress,
  List,
  ListItemButton,
  ListItemText,
  Divider,
  Paper,
} from '@mui/material';
import { ArrowBack, Edit, PersonOutline, WarningAmber } from '@mui/icons-material';
import { sectionTitleSx, surfaceSx } from '../common/pageLayoutSx';
import { useData } from '../../contexts/DataContext';
import { apiService } from '../../services/api';
import { pathDetalleEstudioMicro, pathDetalleOrdenLab } from '../../utils/limsAccess';
import type { User } from '../../types';
import { listSolicitudesExamen } from '../../services/limsApi';
import { listEstudiosMicrobiologia } from '../../services/limsMicroApi';
import { Atencion, ArchivoMedico, InternacionCama, Paciente, PacienteTimelineEvent } from '../../types';
import type { EstudioMicrobiologia, EstadoSolicitudLims, SolicitudExamenLims } from '../../types/lims';
import { getInternaciones } from '../../services/apiService';
import PatientIntegratedView from '../PatientIntegratedView';
import PacienteFormDialog from '../PacienteFormDialog';
import { canConvertirControlAmbiental, canEditDatosClinicosPaciente, canEditProblemasClinicos, canUpdatePacienteDemographics, esEdicionLimitadaPaciente } from '../../utils/permissions';
import ProblemasClinicosPanel from './ProblemasClinicosPanel';
import { pacienteFichaAnalisisPath, withNavBack } from '../../utils/navBack';
import { estadoOrdenColor, labelEstadoOrdenLims } from '../../utils/limsEstadosOrden';
import {
  estadoEstudioMicroColor,
  labelEstadoEstudioMicro,
} from '../../utils/limsEstadosMicro';
import SectionCard from './SectionCard';
import InfoCard from './InfoCard';
import Timeline, { TimelineItem, TimelineItemType } from './Timeline';
import { patientAgeYears } from './patientAge';
import { formatFechaHoraDisplay } from '../../utils/dateFieldFormat';

export function mapTimelineEvent(
  ev: PacienteTimelineEvent,
  navigate: (path: string, opts?: { state?: unknown }) => void,
  pacienteId: number,
  user: User | null,
): TimelineItem | null {
  const date = ev.date ? new Date(ev.date) : new Date(0);
  if (Number.isNaN(date.getTime())) return null;
  const type = (ev.type || 'otro') as TimelineItemType;
  const fromEvent = Array.isArray(ev.date_lines) ? ev.date_lines.filter(Boolean) : [];
  const fromMeta = Array.isArray(ev.meta?.date_lines)
    ? (ev.meta.date_lines as unknown[]).filter((x): x is string => typeof x === 'string' && Boolean(x))
    : [];
  const dateLines = fromEvent.length > 0 ? fromEvent : fromMeta.length > 0 ? fromMeta : undefined;
  return {
    id: ev.id,
    type,
    title: ev.title,
    subtitle: ev.subtitle || undefined,
    date,
    dateLines,
    critical: Boolean(ev.critical),
    nested: Boolean(ev.nested),
    episodeGroupId: ev.episode_group_id || undefined,
    episodeGroupTitle: ev.episode_group_title || undefined,
    onClick: () => {
      const path = ev.navigate_to || '/atenciones';
      const openId = ev.atencion_id || (ev.meta?.openAtencionId as number | undefined);
      if (openId) {
        navigate(path, { state: { openAtencionId: openId } });
        return;
      }
      if (path.startsWith('/solicitudes/')) {
        navigate(
          pathDetalleOrdenLab(user, Number(path.split('/')[2])),
          withNavBack(pacienteFichaAnalisisPath(pacienteId), '← Volver a la ficha')
        );
        return;
      }
      if (path.startsWith('/laboratorio/microbiologia/estudios/')) {
        navigate(
          path,
          withNavBack(pacienteFichaAnalisisPath(pacienteId), '← Volver a la ficha')
        );
        return;
      }
      if (path.startsWith('/estudios-complementarios/')) {
        navigate(
          path,
          withNavBack(`/paciente/${pacienteId}`, '← Volver a la ficha')
        );
        return;
      }
      navigate(path);
    },
  };
}

const PatientDashboard: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    pacientes,
    loadPacientes,
    loading,
    archivosMedicos,
    loadArchivosMedicos,
    currentUser,
  } = useData();

  const [atenciones, setAtenciones] = useState<Atencion[]>([]);
  const [internaciones, setInternaciones] = useState<InternacionCama[]>([]);
  const [ordenesLab, setOrdenesLab] = useState<SolicitudExamenLims[]>([]);
  const [estudiosMicro, setEstudiosMicro] = useState<EstudioMicrobiologia[]>([]);
  const [timelineItems, setTimelineItems] = useState<TimelineItem[]>([]);
  const [loadingAte, setLoadingAte] = useState(false);
  const [loadingTimeline, setLoadingTimeline] = useState(false);
  const [showEditPaciente, setShowEditPaciente] = useState(false);

  const pid = Number(id);
  const fichaLabTab = searchParams.get('tab') === 'analisis' ? 2 : 0;
  const paciente: Paciente | undefined = useMemo(
    () => pacientes.find((p) => p.id === pid),
    [pacientes, pid]
  );

  useEffect(() => {
    if (!loading.pacientes && pacientes.length === 0) {
      loadPacientes();
    }
  }, [loadPacientes, loading.pacientes, pacientes.length]);

  useEffect(() => {
    if (paciente?.id) {
      loadArchivosMedicos();
    }
  }, [loadArchivosMedicos, paciente?.id]);

  const loadAtenciones = useCallback(async () => {
    if (!paciente?.id) return;
    setLoadingAte(true);
    try {
      const response = await apiService.getAtenciones({ paciente: paciente.id });
      setAtenciones(response.results || []);
    } catch {
      setAtenciones([]);
    } finally {
      setLoadingAte(false);
    }
  }, [paciente?.id]);

  const loadTimeline = useCallback(async () => {
    if (!paciente?.id) return;
    setLoadingTimeline(true);
    try {
      const events = await apiService.getPacienteTimeline(paciente.id);
      setTimelineItems(
        events
          .map((ev) => mapTimelineEvent(ev, navigate, pid, currentUser))
          .filter((x): x is TimelineItem => Boolean(x)),
      );
    } catch {
      setTimelineItems([]);
    } finally {
      setLoadingTimeline(false);
    }
  }, [paciente?.id, navigate, pid, currentUser]);

  useEffect(() => {
    loadAtenciones();
  }, [loadAtenciones]);

  useEffect(() => {
    loadTimeline();
  }, [loadTimeline]);

  useEffect(() => {
    if (!paciente?.id) return;
    listSolicitudesExamen({ paciente: paciente.id })
      .then(setOrdenesLab)
      .catch(() => setOrdenesLab([]));
    listEstudiosMicrobiologia({ paciente: paciente.id })
      .then(setEstudiosMicro)
      .catch(() => setEstudiosMicro([]));
  }, [paciente?.id]);

  const ordenesLabPx = ordenesLab;
  const estudiosMicroPx = estudiosMicro;
  const analisisResumenCount = ordenesLabPx.length + estudiosMicroPx.length;
  const archivosPx: ArchivoMedico[] = useMemo(
    () => archivosMedicos.filter((a) => a.paciente_id === pid),
    [archivosMedicos, pid]
  );

  useEffect(() => {
    if (!paciente?.id) return;
    getInternaciones({ paciente: paciente.id, historico: true })
      .then(setInternaciones)
      .catch(() => setInternaciones([]));
  }, [paciente?.id]);

  const internacionActiva = useMemo(
    () => internaciones.find((i) => i.activo),
    [internaciones],
  );
  if (!id || Number.isNaN(pid)) {
    return (
      <Box sx={{ p: 2 }}>
        <Alert severity="warning">Identificador de paciente no válido.</Alert>
        <Button sx={{ mt: 2 }} onClick={() => navigate('/pacientes')}>
          Volver a pacientes
        </Button>
      </Box>
    );
  }

  if (loading.pacientes && !paciente) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 240 }}>
        <CircularProgress size={32} />
      </Box>
    );
  }

  if (!paciente) {
    return (
      <Box sx={{ p: 2 }}>
        <Alert severity="info">
          No tiene permisos para ver este paciente o el registro no está disponible.
        </Alert>
        <Button sx={{ mt: 2 }} onClick={() => navigate('/pacientes')}>
          Volver a pacientes
        </Button>
      </Box>
    );
  }

  const edad = patientAgeYears(paciente.fecha_nacimiento);
  const alergias = (paciente.alergias || '').trim();
  const riesgo = [paciente.grupo_sanguineo, paciente.antecedentes].filter(Boolean).join(' · ');
  const canEditDemographics = canUpdatePacienteDemographics(currentUser);
  const canEditDx = canEditProblemasClinicos(currentUser);

  return (
    <Box className="fade-in" data-demo="page-paciente-360">
      <Stack direction="row" alignItems="flex-start" justifyContent="space-between" flexWrap="wrap" gap={2} sx={{ mb: 2 }}>
        <Button startIcon={<ArrowBack />} onClick={() => navigate('/pacientes')} size="small" variant="text">
          Pacientes
        </Button>
      </Stack>

      {/* Cabecera de ficha: identificación + alergias + acciones (sin gradiente; legible en claro/oscuro). */}
      <Paper
        variant="outlined"
        data-testid="paciente-360-header"
        sx={{
          ...surfaceSx,
          p: { xs: 1.5, sm: 2 },
          mb: 2,
          borderLeft: 4,
          borderLeftColor: 'primary.main',
        }}
      >
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
            gap: 1.5,
          }}
        >
          <Box sx={{ minWidth: 0, flex: '1 1 280px' }}>
            <Typography
              component="h1"
              sx={{
                fontSize: { xs: '1.375rem', sm: '1.5625rem' },
                fontWeight: 700,
                lineHeight: 1.25,
                color: 'text.primary',
                overflowWrap: 'anywhere',
              }}
            >
              {paciente.nombre} {paciente.apellido}
            </Typography>
            <Stack direction="row" flexWrap="wrap" gap={0.75} sx={{ mt: 0.75, alignItems: 'center' }}>
              <Chip
                size="small"
                variant="outlined"
                icon={<PersonOutline />}
                label={`DNI ${paciente.dni}`}
                sx={{ fontWeight: 600 }}
              />
              <Chip size="small" variant="outlined" label={`${edad} años`} />
              {internacionActiva && (
                <Chip
                  size="small"
                  color="warning"
                  label={`Internado${internacionActiva.cama_nombre ? ` · ${internacionActiva.cama_nombre}` : ''}`}
                  sx={{ fontWeight: 700 }}
                />
              )}
            </Stack>
          </Box>
          {canEditDemographics && (
            <Button
              variant="contained"
              size="small"
              startIcon={<Edit />}
              onClick={() => setShowEditPaciente(true)}
              sx={{ flex: { xs: '1 1 100%', sm: '0 0 auto' } }}
            >
              Editar datos
            </Button>
          )}
        </Box>
        <Box sx={{ mt: 1.5 }}>
          {alergias ? (
            <Alert icon={<WarningAmber />} severity="warning" sx={{ py: 0.25 }}>
              Alergias: {alergias}
            </Alert>
          ) : (
            <Typography variant="body2" color="text.secondary">
              Sin alergias registradas en ficha
            </Typography>
          )}
          {riesgo && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.75 }}>
              {riesgo}
            </Typography>
          )}
        </Box>
      </Paper>

      <PacienteFormDialog
        open={showEditPaciente}
        mode="edit"
        paciente={paciente}
        puedeConvertir={canConvertirControlAmbiental(currentUser)}
        clinicosSoloLectura={!canEditDatosClinicosPaciente(currentUser)}
        identidadSinCuentaSoloLectura={esEdicionLimitadaPaciente(currentUser)}
        onClose={() => setShowEditPaciente(false)}
        onSaved={loadPacientes}
      />

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', lg: '1fr 400px' },
          gap: 2,
          alignItems: 'stretch',
        }}
      >
        <Box data-demo="patient-timeline">
          <SectionCard
            title="Línea de tiempo clínica"
            subtitle="Timeline unificada (Atención como eje; sin duplicar HC vinculada)"
            headerRight={
              loadingAte || loadingTimeline ? <CircularProgress size={18} color="inherit" /> : null
            }
          >
            <Timeline items={timelineItems} />
          </SectionCard>
        </Box>
        <Box>
          {/* Altura natural en todas las anchuras: sin height en la columna ni en sus tarjetas
              (SectionCard/InfoCard traen height 100%, que aquí estiraba cada una al alto de la fila). */}
          <Stack
            spacing={2}
            data-testid="paciente-360-columna-resumen"
            sx={{ '&& > *': { height: 'auto', flexShrink: 0 } }}
          >
            <ProblemasClinicosPanel pacienteId={pid} canEdit={canEditDx} />
            <InfoCard title="Últimos signos vitales" dense>
              {atenciones.some((a) => a.ultimo_signo_vital || (a.signos_vitales && a.signos_vitales.length > 0)) ? (
                <List dense disablePadding>
                  {atenciones
                    .filter((a) => a.ultimo_signo_vital || (a.signos_vitales && a.signos_vitales[0]))
                    .slice(0, 3)
                    .map((a) => {
                      const sv = a.ultimo_signo_vital || a.signos_vitales?.[0];
                      if (!sv) return null;
                      const parts = [
                        sv.tension_arterial && `TA ${sv.tension_arterial}`,
                        sv.frecuencia_cardiaca != null && `FC ${sv.frecuencia_cardiaca}`,
                        sv.temperatura != null && `T ${sv.temperatura}°C`,
                        sv.saturacion_oxigeno != null && `SpO₂ ${sv.saturacion_oxigeno}%`,
                      ].filter(Boolean);
                      return (
                        <ListItemButton
                          key={`sv-${a.id}`}
                          onClick={() => navigate('/atenciones', { state: { openAtencionId: a.id } })}
                          sx={{ borderRadius: 1 }}
                        >
                          <ListItemText
                            primary={parts.join(' · ') || 'Registro SV'}
                            secondary={
                              sv.fecha_registro
                                ? formatFechaHoraDisplay(sv.fecha_registro)
                                : a.fecha_admision
                            }
                          />
                        </ListItemButton>
                      );
                    })}
                </List>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  Sin signos vitales recientes
                </Typography>
              )}
            </InfoCard>
            <InfoCard title="Últimas atenciones / consultas" dense>
              {atenciones.length === 0 ? (
                <Typography variant="body2" color="text.secondary">
                  Sin atenciones registradas
                </Typography>
              ) : (
                <List dense disablePadding>
                  {atenciones.slice(0, 5).map((a) => (
                    <ListItemButton
                      key={a.id}
                      onClick={() => navigate('/atenciones', { state: { openAtencionId: a.id } })}
                      sx={{ borderRadius: 1 }}
                    >
                      <ListItemText
                        primary={a.tipo_intervencion}
                        secondary={a.fecha_admision ? formatFechaHoraDisplay(a.fecha_admision) : ''}
                      />
                    </ListItemButton>
                  ))}
                </List>
              )}
            </InfoCard>
            <InfoCard title="Archivos médicos" dense>
              {archivosPx.length === 0 ? (
                <Typography variant="body2" color="text.secondary">
                  Sin archivos
                </Typography>
              ) : (
                <List dense disablePadding>
                  {archivosPx.slice(0, 5).map((a) => (
                    <ListItemButton
                      key={a.id}
                      onClick={() => navigate('/archivos-medicos')}
                      sx={{ borderRadius: 1 }}
                    >
                      <ListItemText primary={a.titulo} secondary={a.tipo_archivo} />
                    </ListItemButton>
                  ))}
                </List>
              )}
            </InfoCard>
            <InfoCard
              title="Análisis de laboratorio"
              dense
              action={
                <Button
                  size="small"
                  onClick={() => {
                    setSearchParams({ tab: 'analisis' });
                    document.getElementById('ficha-paciente-detalle')?.scrollIntoView({
                      behavior: 'smooth',
                      block: 'start',
                    });
                  }}
                >
                  Ver
                </Button>
              }
            >
              {analisisResumenCount === 0 ? (
                <Typography variant="body2" color="text.secondary">
                  Sin órdenes de laboratorio
                </Typography>
              ) : (
                <Stack direction="row" flexWrap="wrap" gap={0.5}>
                  {ordenesLabPx.slice(0, 4).map((s) => (
                    <Chip
                      key={`lab-${s.id}`}
                      size="small"
                      label={
                        s.numero
                          ? `${s.numero} · ${labelEstadoOrdenLims(s.estado)}`
                          : labelEstadoOrdenLims(s.estado)
                      }
                      color={estadoOrdenColor(s.estado as EstadoSolicitudLims)}
                      onClick={() =>
                        navigate(
                          pathDetalleOrdenLab(currentUser, s.id),
                          withNavBack(pacienteFichaAnalisisPath(pid), '← Volver a la ficha')
                        )
                      }
                    />
                  ))}
                  {estudiosMicroPx.slice(0, 4).map((e) => (
                    <Chip
                      key={`micro-${e.id}`}
                      size="small"
                      label={
                        e.numero
                          ? `Micro ${e.numero} · ${labelEstadoEstudioMicro(e.estado)}`
                          : `Micro · ${labelEstadoEstudioMicro(e.estado)}`
                      }
                      color={estadoEstudioMicroColor(e.estado)}
                      onClick={() =>
                        navigate(
                          pathDetalleEstudioMicro(e.id),
                          withNavBack(pacienteFichaAnalisisPath(pid), '← Volver a la ficha')
                        )
                      }
                    />
                  ))}
                </Stack>
              )}
            </InfoCard>
            <InfoCard title="Datos demográficos" dense>
              <Typography variant="body2" color="text.secondary" gutterBottom>
                {paciente.direccion || 'Sin domicilio'}
              </Typography>
              <Typography variant="body2" color="text.secondary" gutterBottom>
                Tel: {paciente.telefono || '—'} · Email: {paciente.email || '—'}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Obra social: {paciente.obra_social || '—'}
              </Typography>
            </InfoCard>
          </Stack>
        </Box>
      </Box>

      <Divider sx={{ my: 3 }} />

      <Box sx={{ mb: 1 }}>
        <Typography component="h2" sx={{ ...sectionTitleSx, mb: 0.5 }}>
          Ficha clínica detallada
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
          Información completa, atenciones y laboratorio
        </Typography>
      </Box>
      <Box id="ficha-paciente-detalle" data-demo="patient-detail">
        <PatientIntegratedView
          paciente={paciente}
          variant="page"
          initialTab={fichaLabTab}
        />
      </Box>
    </Box>
  );
};

export default PatientDashboard;
