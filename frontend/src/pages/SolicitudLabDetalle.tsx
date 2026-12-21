import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Paper,
  Typography,
} from '@mui/material';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import toast from 'react-hot-toast';
import OrdenLimsResumenPanel from '../components/lims/OrdenLimsResumenPanel';
import ResultadosOrdenLista from '../components/lims/ResultadosOrdenLista';
import EnviarInformeOrdenDialog from '../components/lims/EnviarInformeOrdenDialog';
import SugerirInterpretacionPanel from '../components/lims/SugerirInterpretacionPanel';
import { useData } from '../contexts/DataContext';
import { downloadInformeLimsPdf, getSolicitudExamen } from '../services/limsApi';
import type { SolicitudExamenLims } from '../types/lims';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../utils/apiError';
import {
  canAccessAnalisisClinicoLab,
  canDownloadInformeClinicoPdf,
  canEnviarInformeLims,
  canSeeResultadosClinicos,
  MSG_RESULTADOS_SIN_INFORMAR,
  isSecretariaEntregaLab,
} from '../utils/limsAccess';
import { formatLimsPdfDownloadError } from '../utils/limsDownload';
import { ordenPuedeEnviarInforme } from '../utils/limsEstadosOrden';
import { resolveNavBack } from '../utils/navBack';
import EstadoOrdenLimsChip from '../components/lims/EstadoOrdenLimsChip';
import PageHeader from '../components/common/PageHeader';
import { sectionSx, sectionTitleSx } from '../components/common/pageLayoutSx';

const SolicitudLabDetalle: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser } = useData();
  const [orden, setOrden] = useState<SolicitudExamenLims | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [openEnviarInforme, setOpenEnviarInforme] = useState(false);

  const allowed = canAccessAnalisisClinicoLab(currentUser);
  const back = resolveNavBack(location.state, {
    path: '/solicitudes',
    label: '← Volver al listado',
  });

  const goBack = () => navigate(back.path);

  const load = useCallback(async () => {
    if (!allowed || !id) {
      setLoading(false);
      return;
    }
    setLoadError(false);
    setLoading(true);
    try {
      const oid = Number(id);
      if (Number.isNaN(oid)) {
        setOrden(null);
        setLoadError(true);
        return;
      }
      const data = await getSolicitudExamen(oid);
      setOrden(data);
    } catch (e) {
      setOrden(null);
      setLoadError(true);
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrden));
    } finally {
      setLoading(false);
    }
  }, [allowed, id]);

  useEffect(() => {
    load();
  }, [load]);

  const handleDownloadPdf = async () => {
    if (!orden) return;
    setDownloadingPdf(true);
    try {
      await downloadInformeLimsPdf(orden.id);
      toast.success('Informe PDF descargado');
    } catch (e) {
      toast.error(formatLimsPdfDownloadError(e));
    } finally {
      setDownloadingPdf(false);
    }
  };

  if (!allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="warning">No tiene acceso a este análisis.</Alert>
      </Box>
    );
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    );
  }

  if (!orden) {
    return (
      <Box sx={{ p: 3 }}>
        <Button size="small" onClick={goBack} sx={{ mb: 2 }}>
          {back.label}
        </Button>
        <Alert severity={loadError ? 'error' : 'info'}>
          {loadError ? 'No se pudo cargar la orden.' : 'Orden no encontrada.'}
        </Alert>
      </Box>
    );
  }

  const resultados = orden.resultados ?? [];
  const modoEntrega = isSecretariaEntregaLab(currentUser);
  const puedeVerResultados = canSeeResultadosClinicos(currentUser, orden.estado);
  const puedePdf = canDownloadInformeClinicoPdf(currentUser, orden.estado);
  const puedeEnviar =
    ordenPuedeEnviarInforme(orden.estado) && canEnviarInformeLims(currentUser, orden.estado);

  return (
    <Box>
      <Button size="small" onClick={goBack} sx={{ mb: 1 }}>
        {back.label}
      </Button>

      <PageHeader
        titulo={`Orden ${orden.numero || `#${orden.id}`}`}
        acciones={
          puedeEnviar || puedePdf ? (
            <>
              {puedeEnviar && (
                <Button variant="contained" onClick={() => setOpenEnviarInforme(true)}>
                  Enviar informe
                </Button>
              )}
              {puedePdf && (
                <Button variant="outlined" disabled={downloadingPdf} onClick={handleDownloadPdf}>
                  {downloadingPdf ? 'Descargando…' : 'Descargar informe PDF'}
                </Button>
              )}
            </>
          ) : undefined
        }
      >
        <Box sx={{ mt: 0.75 }}>
          <EstadoOrdenLimsChip
            size="medium"
            orden={{
              estado: orden.estado,
              tubos_pendientes_extraccion: orden.tubos_pendientes_extraccion,
              extraccion_completa: orden.extraccion_completa,
            }}
          />
        </Box>
      </PageHeader>

      {orden.estado === 'INFORMADO_PARCIAL' && puedeVerResultados && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Informe parcial: hay resultados disponibles, pero la orden aún no está completa
          (faltan determinaciones o muestras). Podés descargar o enviar el PDF parcial; al
          validar el informe definitivo este parcial deja de estar vigente.
        </Alert>
      )}

      {modoEntrega ? (
        <Paper variant="outlined" sx={sectionSx}>
          <Typography variant="overline" color="text.secondary" display="block">
            Paciente
          </Typography>
          <Typography fontWeight={600}>
            {orden.paciente_nombre || `ID ${orden.paciente}`}
          </Typography>
          {orden.paciente_dni && (
            <Typography variant="body2" color="text.secondary">
              DNI {orden.paciente_dni}
            </Typography>
          )}
          {orden.medico_display || orden.medico_interno_nombre ? (
            <Typography variant="body2" sx={{ mt: 1 }}>
              Médico: {orden.medico_display || orden.medico_interno_nombre}
            </Typography>
          ) : null}
          {!puedePdf && !puedeEnviar ? (
            <Alert severity="info" sx={{ mt: 2 }}>
              El informe estará disponible para enviar o descargar cuando esté validado.
            </Alert>
          ) : (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
              Informe validado. Podés enviarlo o descargar el PDF.
            </Typography>
          )}
        </Paper>
      ) : (
        <>
          <Box sx={{ mb: 2 }}>
            <OrdenLimsResumenPanel orden={orden} />
          </Box>

          {puedeVerResultados && resultados.length > 0 ? (
            <SugerirInterpretacionPanel ordenId={orden.id} estadoOrden={orden.estado} />
          ) : null}

          <Paper variant="outlined" sx={sectionSx}>
            <Typography component="h2" sx={{ ...sectionTitleSx, mb: 0.5 }}>
              Resultados
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Agrupados por perfil (hemograma, orina, ionograma, EAB, etc.)
            </Typography>
            {!puedeVerResultados ? (
              <Alert severity="info">
                {MSG_RESULTADOS_SIN_INFORMAR}
              </Alert>
            ) : resultados.length === 0 ? (
              <Typography color="text.secondary">Resultados pendientes.</Typography>
            ) : (
              <ResultadosOrdenLista
                resultados={resultados}
                orden={orden}
                observaciones={orden.observaciones}
                modo="clinico"
                estadoOrden={orden.estado}
              />
            )}
          </Paper>
        </>
      )}

      <EnviarInformeOrdenDialog
        open={openEnviarInforme}
        orden={orden}
        onClose={() => setOpenEnviarInforme(false)}
        onSuccess={(updated) => {
          setOrden(updated);
          setOpenEnviarInforme(false);
        }}
      />
    </Box>
  );
};

export default SolicitudLabDetalle;
