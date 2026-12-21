import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Tab,
  Tabs,
  TextField,
  Tooltip,
  Typography,
  CircularProgress,
} from '@mui/material';
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import toast from 'react-hot-toast';
import { useData } from '../../contexts/DataContext';
import type {
  MuestraTransaccional,
  OrigenSolicitudLims,
  SolicitudExamenLims,
} from '../../types/lims';
import { resolveNavBack } from '../../utils/navBack';
import { TOPBAR_HEIGHT } from '../../components/layout/TopNav';
import LimsSubNav from '../../components/lims/LimsSubNav';
import { limsPillTabsSx } from '../../components/lims/limsListadoSx';
import {
  downloadInformeLimsPdf,
  getIqcPrecheck,
  getSolicitudExamen,
  listMuestrasPorSolicitud,
  postCancelarSolicitud,
  postDesvalidarSolicitud,
  postMarcarDerivacion,
  postValidarSolicitud,
  type IqcPrecheckResult,
} from '../../services/limsApi';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../utils/apiError';
import {
  canAccessAnalisisClinicoLab,
  canAccessLimsModule,
  canAccessLimsOrdenDetalle,
  canDownloadInformeLimsPdf,
  canEnviarInformeLims,
  canOperateLims,
  canValidarOrdenLims,
} from '../../utils/limsAccess';
import { normalizeRol } from '../../utils/permissions';
import { formatLimsPdfDownloadError } from '../../utils/limsDownload';
import { formatFechaDisplay, formatFechaHoraDisplay } from '../../utils/dateFieldFormat';
import {
  ordenListaParaValidar,
  ordenPuedeAgregarExamenes,
  ordenPuedeCancelar,
  ordenPuedeCargarResultados,
  ordenPuedeDesvalidar,
  ordenPuedeEnviarInforme,
  ordenPuedeQuitarExamenes,
} from '../../utils/limsEstadosOrden';
import { MotivoDialog, useMotivoDialog } from '../../components/common/MotivoDialog';
import { countResultadosConValor, ordenResultadosCompletos } from '../../utils/limsOrdenResultados';
import CargaResultadosLims from '../../components/lims/CargaResultadosLims';
import EstadoOrdenLimsChip from '../../components/lims/EstadoOrdenLimsChip';
import AvisosOrdenLims, { type AvisoOrdenLims } from '../../components/lims/AvisosOrdenLims';
import OrdenLimsResumenPanel from '../../components/lims/OrdenLimsResumenPanel';
import MuestrasOrdenPanel from '../../components/lims/MuestrasOrdenPanel';
import TomarMuestraOrdenDialog from '../../components/lims/TomarMuestraOrdenDialog';
import EnviarInformeOrdenDialog from '../../components/lims/EnviarInformeOrdenDialog';
import NuevaOrdenLimsDialog from '../../components/lims/NuevaOrdenLimsDialog';
import EditarOrdenLimsDialog from '../../components/lims/EditarOrdenLimsDialog';
import QuitarExamenesOrdenDialog from '../../components/lims/QuitarExamenesOrdenDialog';
import { colorEstadoObraSocial, labelObraSocialConMonto, ordenPuedeValidarObraSocial } from '../../utils/limsObraSocial';
import {
  formatListaTubosPendientesRecepcion,
} from '../../utils/limsTubosRecepcion';
import {
  limsActionBtnErrorSx,
  limsActionBtnPrimaryOutlineSx,
  limsActionBtnSoftSx,
  limsActionBtnSuccessSx,
  limsActionBtnSx,
} from '../../utils/limsActionButtonSx';
import EditNoteOutlined from '@mui/icons-material/EditNoteOutlined';
import { confirmar } from '../../components/common/ConfirmDialog';

const OrdenLimsDetalle: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser } = useData();
  const [tab, setTab] = useState(0);
  const [orden, setOrden] = useState<SolicitudExamenLims | null>(null);
  const [muestras, setMuestras] = useState<MuestraTransaccional[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [validando, setValidando] = useState(false);
  const [desvalidando, setDesvalidando] = useState(false);
  const [openDesvalidar, setOpenDesvalidar] = useState(false);
  const [motivoDesvalidar, setMotivoDesvalidar] = useState('');
  const [openTomarMuestra, setOpenTomarMuestra] = useState(false);
  const [openEnviarInforme, setOpenEnviarInforme] = useState(false);
  const [openAgregarExamenes, setOpenAgregarExamenes] = useState(false);
  const [openQuitarExamenes, setOpenQuitarExamenes] = useState(false);
  const [openEditarOrden, setOpenEditarOrden] = useState(false);
  const [iqcPrecheck, setIqcPrecheck] = useState<IqcPrecheckResult | null>(null);
  const [qcOverrideOpen, setQcOverrideOpen] = useState(false);
  const [qcOverrideMotivo, setQcOverrideMotivo] = useState('');
  const [pendingCriticos, setPendingCriticos] = useState(false);
  const { openMotivoDialog, dialogProps: cancelarDialogProps } = useMotivoDialog();

  const allowed = canAccessLimsModule(currentUser);
  const canVerOrden = orden ? canAccessLimsOrdenDetalle(currentUser, orden.estado) : true;
  const canOp = canOperateLims(currentUser);
  const canValidar = canValidarOrdenLims(currentUser);
  const canQcOverride =
    Boolean(currentUser?.is_superuser) || normalizeRol(currentUser) === 'admin';
  const canEnviar = canEnviarInformeLims(currentUser, orden?.estado);
  const canPdf = canDownloadInformeLimsPdf(currentUser, orden?.estado);
  const back = resolveNavBack(location.state, {
    path: '/laboratorio/ordenes',
    label: '← Volver al listado',
  });
  const goBack = () => navigate(back.path);
  const subNavActivo = back.path.startsWith('/laboratorio/pendientes')
    ? ('pendientes' as const)
    : back.path.startsWith('/laboratorio/ordenes')
      ? ('ordenes' as const)
      : undefined;

  const refreshMuestras = async (oid: number, numero?: string | null) => {
    const m = await listMuestrasPorSolicitud(oid, numero ?? undefined);
    setMuestras(m);
  };

  /** Tras recibir/cancelar tubos el BE puede promover a LISTO_PARA_VALIDAR. */
  const refreshOrdenYMuestras = async () => {
    if (!orden) return;
    try {
      const fresh = await getSolicitudExamen(orden.id);
      setOrden(fresh);
      await refreshMuestras(fresh.id, fresh.numero);
    } catch {
      await refreshMuestras(orden.id, orden.numero);
    }
  };

  const loadAll = useCallback(async () => {
    if (!allowed) {
      setLoading(false);
      return;
    }
    if (!id) {
      setLoading(false);
      setOrden(null);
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
      const o = await getSolicitudExamen(oid);
      const m = await listMuestrasPorSolicitud(oid, o.numero);
      setOrden(o);
      setMuestras(m);
      try {
        setIqcPrecheck(await getIqcPrecheck(oid));
      } catch {
        setIqcPrecheck(null);
      }
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsCargarOrden));
      setOrden(null);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }, [id, allowed]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Tubos recibidos desde otra ventana: actualizarlos sin recargar la página.
  const ordenIdActual = orden?.id;
  const ordenNumeroActual = orden?.numero;
  useEffect(() => {
    if (ordenIdActual == null) return undefined;
    const alVolver = () => {
      listMuestrasPorSolicitud(ordenIdActual, ordenNumeroActual ?? undefined)
        .then(setMuestras)
        .catch(() => undefined);
    };
    window.addEventListener('focus', alVolver);
    return () => window.removeEventListener('focus', alVolver);
  }, [ordenIdActual, ordenNumeroActual]);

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

  const runValidar = async (opts: {
    confirmar_criticos?: boolean;
    confirmar_qc_override?: boolean;
    motivo_qc_override?: string;
  }) => {
    if (!orden) return;
    setValidando(true);
    try {
      const updated = await postValidarSolicitud(orden.id, opts);
      setOrden(updated);
      toast.success('Orden validada y liberada');
      setQcOverrideOpen(false);
      setQcOverrideMotivo('');
      navigate(back.path);
    } catch (e) {
      const msg = getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarResultado);
      if (canQcOverride && /control de calidad no vigente/i.test(msg)) {
        setPendingCriticos(Boolean(opts.confirmar_criticos));
        setQcOverrideOpen(true);
        toast.error(msg);
      } else {
        toast.error(msg);
      }
    } finally {
      setValidando(false);
    }
  };

  /** Lugar de la franja fija donde la carga de resultados monta sus botones de guardado. */
  const [guardarSlot, setGuardarSlot] = useState<HTMLElement | null>(null);
  const validarBtnRef = useRef<HTMLButtonElement>(null);
  const franjaRef = useRef<HTMLDivElement>(null);


  const handleValidar = async () => {
    if (!orden) return;
    if (!ordenPuedeValidarObraSocial(orden)) {
      toast.error(
        'En órdenes ambulatorias la obra social tiene que estar Autorizada antes de validar.'
      );
      return;
    }
    const resultados = orden.resultados || [];
    const tieneAlertas = resultados.some((r) => r.es_patologico || r.es_critico);
    if (tieneAlertas) {
      const ok = await confirmar(
        'Hay resultados fuera de rango o críticos. ¿Confirmás la validación y liberación del informe?',
        { titulo: 'Validar y liberar', confirmarLabel: 'Validar y liberar', cancelarLabel: 'Revisar' }
      );
      if (!ok) return;
    }
    await runValidar({ confirmar_criticos: tieneAlertas });
  };

  const handleDesvalidar = async () => {
    if (!orden) return;
    const motivo = motivoDesvalidar.trim();
    if (motivo.length < 5) {
      toast.error('Indicá un motivo de la reapertura (mínimo 5 caracteres).');
      return;
    }
    setDesvalidando(true);
    try {
      const updated = await postDesvalidarSolicitud(orden.id, motivo);
      setOrden(updated);
      setOpenDesvalidar(false);
      setMotivoDesvalidar('');
      setTab(1);
      toast.success('Orden reabierta. Corregí los resultados y volvé a validar.');
      try {
        setIqcPrecheck(await getIqcPrecheck(updated.id));
      } catch {
        /* keep updated */
      }
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsActualizarOrden));
    } finally {
      setDesvalidando(false);
    }
  };

  if (!allowed && canAccessAnalisisClinicoLab(currentUser) && id) {
    return <Navigate to={`/solicitudes/${id}`} replace state={location.state} />;
  }

  if (!allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Sin acceso al módulo LIMS.</Typography>
      </Box>
    );
  }

  if (!loading && orden && !canVerOrden) {
    return (
      <Box sx={{ p: 3 }}>
        <Button size="small" onClick={goBack} sx={{ mb: 1 }}>
          {back.label}
        </Button>
        <Typography>No tiene permisos para ver esta orden en su estado actual.</Typography>
      </Box>
    );
  }

  if (!loading && !orden && allowed) {
    return (
      <Box sx={{ p: 3 }}>
        <Button size="small" onClick={goBack} sx={{ mb: 1 }}>
          {back.label}
        </Button>
        <Typography>{loadError ? 'No se pudo cargar la orden.' : 'Orden no encontrada.'}</Typography>
      </Box>
    );
  }

  if (loading || !orden) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 8 }}>
        <CircularProgress />
      </Box>
    );
  }

  const e = orden.estado;
  const resultadosCompletos = ordenResultadosCompletos(orden);
  const progreso = countResultadosConValor(orden);
  const enProceso = ordenPuedeCargarResultados(e);
  const informadoParcial = e === 'INFORMADO_PARCIAL';
  const finalizada = e === 'FINALIZADO';
  const cancelada = e === 'CANCELADO';
  const listaParaValidar = ordenListaParaValidar(e, resultadosCompletos);
  const puedeEnviarInforme = ordenPuedeEnviarInforme(e) && progreso.conValor > 0;
  const ultimoEnvio = orden.tipo_ultimo_informe_enviado === 'PARCIAL'
    ? 'Último envío parcial'
    : orden.tipo_ultimo_informe_enviado === 'DEFINITIVO'
      ? 'Último envío definitivo'
      : 'Envío previo sin tipo registrado';
  const osPermiteValidar = ordenPuedeValidarObraSocial(orden);
  const bloqueoObraSocial = !osPermiteValidar && e !== 'FINALIZADO' && !cancelada;
  const tubosPendientesRecepcion = orden.tubos_pendientes_recepcion || [];
  const bloqueoTubosRecepcion =
    tubosPendientesRecepcion.length > 0 &&
    !finalizada &&
    !cancelada &&
    (resultadosCompletos || e === 'EN_PROCESO' || e === 'INFORMADO_PARCIAL');
  const listaTubosRecepcionMsg = formatListaTubosPendientesRecepcion(tubosPendientesRecepcion);

  const fechaTomaReal =
    orden.fecha_toma_muestra ||
    muestras
      .map((m) => m.fecha_toma)
      .filter((f): f is string => Boolean(f))
      .sort()
      .at(-1);
  const fechaExtraccionLabel = fechaTomaReal
    ? formatFechaHoraDisplay(fechaTomaReal)
    : orden.fecha_programada_toma
      ? `${formatFechaDisplay(orden.fecha_programada_toma)} (programada)`
      : '—';

  const handleCancelarOrden = () => {
    openMotivoDialog({
      title: 'Cancelar orden de laboratorio',
      label: 'Motivo de cancelación',
      confirmLabel: 'Cancelar orden',
      onConfirm: async (motivo) => {
        try {
          const actualizada = await postCancelarSolicitud(orden.id, motivo);
          setOrden(actualizada);
          toast.success('Orden cancelada');
          await refreshMuestras(orden.id, orden.numero);
        } catch (err) {
          const msg = getSafeClinicalActionMessage(err, CLINICAL_ACTION_ERRORS.limsCancelarOrden);
          toast.error(msg);
          throw new Error(msg);
        }
      },
    });
  };
  const validadorInfo = (orden.resultados || []).find(
    (r) => r.validado_por_nombre || r.fecha_validacion
  );

  const marcarDerivacionEnviada = async (resultadoId: number, laboratorio?: string | null) => {
    try {
      await postMarcarDerivacion(orden.id, {
        resultado_id: resultadoId,
        estado_derivacion: 'ENVIADO',
      });
      const fresh = await getSolicitudExamen(orden.id);
      setOrden(fresh);
      toast.success(`Enviado a ${laboratorio || 'laboratorio externo'}`);
    } catch (err) {
      toast.error(getSafeClinicalActionMessage(err, CLINICAL_ACTION_ERRORS.limsGuardarResultado));
    }
  };

  // Primero lo que bloquea, después lo informativo.
  const avisos: AvisoOrdenLims[] = [];
  if (cancelada) {
    avisos.push({
      key: 'cancelada',
      nivel: 'error',
      etiqueta: orden.motivo_cancelacion ? `Cancelada: ${orden.motivo_cancelacion}` : 'Orden cancelada',
      detalle: (
        <>
          Orden cancelada
          {orden.motivo_cancelacion ? `: ${orden.motivo_cancelacion}` : '.'}
          {orden.fecha_cancelacion ? ` (${formatFechaHoraDisplay(orden.fecha_cancelacion)})` : ''}
        </>
      ),
    });
  }
  if (bloqueoObraSocial) {
    avisos.push({
      key: 'obra-social',
      nivel: 'warning',
      etiqueta: 'Obra social sin autorizar',
      detalle: (
        <>
          En órdenes ambulatorias la obra social tiene que estar <strong>Autorizada</strong> para
          validar y emitir el informe. Actualizá el estado desde <strong>Órdenes LIMS</strong>{' '}
          (Obra social → Autorizado).
        </>
      ),
    });
  }
  const tubosPendientesExtraccion = orden.tubos_pendientes_extraccion || [];
  if (bloqueoTubosRecepcion) {
    const n = tubosPendientesRecepcion.length;
    avisos.push({
      key: 'tubos-recepcion',
      nivel: 'warning',
      etiqueta: n === 1 ? 'Falta recepcionar 1 tubo' : `Falta recepcionar ${n} tubos`,
      detalle: resultadosCompletos ? (
        <>
          Los resultados están cargados, pero para <strong>validar</strong> hace falta{' '}
          <strong>recepcionar</strong> {n === 1 ? 'el tubo' : 'los tubos'}: {listaTubosRecepcionMsg}.
          Escanealos en <strong>Recepción</strong> o recibilos desde la pestaña de muestras. Al
          recepcionar el último, la orden pasa sola a <strong>Listo para validar</strong>.
        </>
      ) : (
        <>
          Hay tubos sin recepcionar: {listaTubosRecepcionMsg}. Podés cargar resultados de los ensayos
          cuyos tubos ya estén recibidos; para validar hay que recepcionar (o cancelar/rechazar)
          todos los pendientes.
        </>
      ),
    });
  } else if (tubosPendientesExtraccion.length > 0) {
    avisos.push({
      key: 'tubos-extraccion',
      nivel: 'warning',
      etiqueta: 'Recepción incompleta',
      detalle: (
        <>
          Recepción incompleta. Faltan escanear:{' '}
          {tubosPendientesExtraccion
            .map(
              (t) =>
                `${t.tipo_contenedor_codigo || 'Tubo'}${t.codigo_barra ? ` (${t.codigo_barra})` : ''}`
            )
            .join(', ')}
          . Podés cargar resultados de los exámenes cuyos tubos ya estén recibidos.
        </>
      ),
    });
  }
  const derivaciones = orden.derivaciones_resumen || [];
  if (derivaciones.length > 0) {
    const sinEnviar = derivaciones.filter((d) => d.estado_derivacion === 'PENDIENTE_ENVIO').length;
    avisos.push({
      key: 'derivaciones',
      nivel: sinEnviar > 0 ? 'warning' : 'info',
      etiqueta: `Derivados: ${derivaciones.length}${sinEnviar > 0 ? ` · ${sinEnviar} sin enviar` : ''}`,
      detalle: (
        <>
          <strong>Exámenes derivados a laboratorio externo</strong>
          <Box component="ul" sx={{ my: 0.5, pl: 2 }}>
            {derivaciones.map((d) => (
              <li key={d.resultado_id}>
                {d.tipo_examen_codigo} → {d.laboratorio_codigo || '—'} ({d.estado_derivacion})
                {canOp && d.estado_derivacion === 'PENDIENTE_ENVIO' && (
                  <Button
                    size="small"
                    sx={{ ml: 1 }}
                    onClick={() => void marcarDerivacionEnviada(d.resultado_id, d.laboratorio_codigo)}
                  >
                    Marcar enviado
                  </Button>
                )}
              </li>
            ))}
          </Box>
          Cuando el resultado llega por correo, cargalo manualmente en la pestaña Resultados.
        </>
      ),
    });
  }
  if (canOp && e === 'PENDIENTE') {
    avisos.push({
      key: 'pendiente',
      nivel: 'info',
      etiqueta: 'Pendiente de recepción',
      detalle: (
        <>
          Pendiente de recepción. <strong>Imprimir / Reimprimir etiquetas</strong> genera los tubos
          con código de barras; confirmá el ingreso escaneando en <strong>Recepción</strong>.
        </>
      ),
    });
  }
  if (enProceso && !resultadosCompletos) {
    avisos.push({
      key: 'progreso',
      nivel: 'info',
      etiqueta: `${progreso.conValor}/${progreso.total} resultados`,
      detalle: informadoParcial ? (
        <>
          Orden en <strong>Informe parcial</strong> ({progreso.conValor} de {progreso.total}{' '}
          resultados). Ya podés <strong>descargar o enviar el PDF parcial</strong>. Seguí completando
          en Resultados; al completar los ensayos exigibles pasa a <strong>Listo para validar</strong>.
        </>
      ) : (
        <>
          Podés guardar resultados de a poco en Resultados. Si querés que el médico vea el avance,
          usá <strong>Guardar e informar parcialmente</strong> (habilita PDF/envío parcial). Al
          completar los ensayos exigibles, la orden pasa a <strong>Listo para validar</strong>; el
          informe definitivo tras <strong>Validar y liberar</strong>.
        </>
      ),
    });
  }
  if (listaParaValidar) {
    avisos.push({
      key: 'validar',
      nivel: 'info',
      etiqueta: 'Falta validar',
      detalle: (
        <>
          Resultados completos — estado <strong>Listo para validar</strong>. Un bioquímico debe{' '}
          <strong>Validar y liberar</strong> para el informe definitivo. Hasta entonces no hay
          PDF/envío de informe final (el parcial, si existía, ya no aplica en este estado).
        </>
      ),
    });
  }
  if (finalizada && resultadosCompletos) {
    avisos.push({
      key: 'finalizada',
      nivel: 'info',
      etiqueta: 'Resultados bloqueados',
      detalle: (
        <>
          Resultados validados y bloqueados
          {validadorInfo?.fecha_validacion
            ? ` (${formatFechaHoraDisplay(validadorInfo.fecha_validacion)})`
            : ''}
          . Usá <strong>Enviar informe</strong> para entregar el PDF por email o WhatsApp.
        </>
      ),
    });
  }
  if (canOp && (ordenPuedeAgregarExamenes(orden) || ordenPuedeQuitarExamenes(orden))) {
    avisos.push({
      key: 'agregar-quitar',
      nivel: 'info',
      etiqueta: 'Agregar / quitar',
      detalle: (
        <>
          <strong>Agregar / quitar</strong>: sin etiquetas, libre; con etiquetas o en proceso se puede
          agregar aunque haga falta otro tubo (queda pendiente de extracción). No se pueden quitar
          exámenes con resultado cargado o validados, ni órdenes finalizadas.
        </>
      ),
    });
  }
  if (!canOp) {
    avisos.push({
      key: 'solo-lectura',
      nivel: 'info',
      etiqueta: 'Solo lectura',
      detalle:
        'Solo lectura: las acciones de orden requieren rol laboratorio, bioquímico o administrador.',
    });
  }

  return (
    <Box
      sx={{
        width: '100%',
        minWidth: 0,
        '& [data-carga-focus]': { scrollMarginBottom: '24px' },
      }}
      data-demo="page-lims-detalle"
      data-demo-order={orden.numero}
    >
      <LimsSubNav activo={subNavActivo} />
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 1,
          mb: 1.5,
        }}
      >
        <Button
          variant="outlined"
          size="small"
          color="inherit"
          onClick={goBack}
          sx={{ borderColor: 'divider', textTransform: 'none' }}
        >
          {back.label}
        </Button>
        <Button
          size="small"
          href={`/paciente/${orden.paciente}?tab=analisis`}
          target="_blank"
          rel="noopener noreferrer"
          sx={{ textTransform: 'none' }}
        >
          Ver historial de laboratorio del paciente
        </Button>
      </Box>
      {/* Franja sticky: paciente, orden y acciones siempre visibles al cargar lejos del inicio. */}
      <Box
        ref={franjaRef}
        data-testid="orden-lims-franja-paciente"
        sx={{
          position: 'sticky',
          top: TOPBAR_HEIGHT,
          zIndex: (t) => t.zIndex.appBar - 1,
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          columnGap: 1.5,
          rowGap: 0.5,
          px: { xs: 1.5, sm: 2 },
          py: 0.75,
          mb: 1.5,
          bgcolor: 'background.paper',
          border: 1,
          borderColor: 'divider',
          borderRadius: '12px',
          boxShadow: (t) =>
            t.palette.mode === 'dark' ? '0 2px 6px rgba(0,0,0,0.4)' : '0 2px 6px rgba(15,23,42,0.06)',
          '@media print': { position: 'static', boxShadow: 'none' },
        }}
      >
        <Typography variant="body1" fontWeight={700} component="div" sx={{ minWidth: 0 }}>
          {orden.paciente_nombre || `Paciente #${orden.paciente}`}
          {orden.paciente_dni ? (
            <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>
              DNI {orden.paciente_dni}
            </Typography>
          ) : null}
          {/* «Nac.» solo si el detalle ya trae la fecha y hay identificación del paciente. */}
          {orden.paciente_fecha_nacimiento?.trim() && (orden.paciente_dni || orden.paciente_nombre) ? (
            <Typography
              component="span"
              variant="body2"
              color="text.secondary"
              data-testid="orden-detalle-nacimiento"
              sx={{ ml: 1 }}
            >
              Nac. {formatFechaDisplay(orden.paciente_fecha_nacimiento)}
            </Typography>
          ) : null}
          {(orden.paciente_edad != null || orden.paciente_sexo) && (
            <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>
              ·{' '}
              {orden.paciente_edad != null && Number.isFinite(orden.paciente_edad)
                ? `${orden.paciente_edad} a`
                : 'edad —'}
              {orden.paciente_sexo
                ? ` · ${
                    orden.paciente_sexo === 'F'
                      ? 'F'
                      : orden.paciente_sexo === 'M'
                        ? 'M'
                        : orden.paciente_sexo
                  }`
                : ' · sexo —'}
            </Typography>
          )}
        </Typography>
        <AvisosOrdenLims avisos={avisos} />
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'flex-end',
            columnGap: 1,
            rowGap: 0.25,
            ml: 'auto',
            maxWidth: { xs: '100%', sm: 360 },
          }}
        >
          <EstadoOrdenLimsChip
            size="small"
            orden={{
              estado: e,
              tubos_pendientes_extraccion: orden.tubos_pendientes_extraccion,
              extraccion_completa: orden.extraccion_completa,
            }}
          />
          <Typography
            component="h1"
            color="primary.main"
            sx={{
              fontSize: { xs: '1rem', sm: '1.125rem' },
              fontWeight: 700,
              lineHeight: 1.3,
              whiteSpace: 'nowrap',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            Orden {orden.numero || orden.id}
          </Typography>
          <Typography
            variant="caption"
            color="text.secondary"
            data-testid="orden-lims-fechas"
            sx={{ flex: '1 1 100%', textAlign: 'right', lineHeight: 1.2 }}
          >
            Solicitud {orden.fecha_solicitud ? formatFechaHoraDisplay(orden.fecha_solicitud) : '—'} ·
            Extracción {fechaExtraccionLabel}
          </Typography>
        </Box>
        <Box
          role="group"
          aria-label="Acciones de orden"
          sx={{
            flex: '1 1 100%',
            minWidth: 0,
            display: 'flex',
            // En pantallas chicas, un solo renglón deslizable: varias filas fijas taparían la carga.
            flexWrap: { xs: 'nowrap', md: 'wrap' },
            overflowX: { xs: 'auto', md: 'visible' },
            gap: 1,
            py: 0.5,
            '& > *, & .MuiButton-root': { flexShrink: 0, whiteSpace: 'nowrap' },
            '@media print': { display: 'none' },
          }}
        >
          {/* CTA principal en EN_PROCESO (misma condición de siempre): primero y destacado. */}
          {enProceso && canOp && !resultadosCompletos && (
            <Button
              size="small"
              variant="contained"
              color="primary"
              disableElevation
              startIcon={<EditNoteOutlined fontSize="small" />}
              sx={limsActionBtnSx}
              onClick={() => setTab(1)}
            >
              Cargar resultados
            </Button>
          )}
          {canOp && e !== 'FINALIZADO' && e !== 'CANCELADO' && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              onClick={() => setOpenTomarMuestra(true)}
            >
              {orden.orden_abierta || muestras.length === 0
                ? 'Imprimir etiquetas'
                : 'Reimprimir etiquetas'}
            </Button>
          )}
          {canOp && e !== 'FINALIZADO' && e !== 'CANCELADO' && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              onClick={() => setOpenEditarOrden(true)}
            >
              Editar orden
            </Button>
          )}
          {canOp && ordenPuedeAgregarExamenes(orden) && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnPrimaryOutlineSx}
              onClick={() => setOpenAgregarExamenes(true)}
            >
              Agregar exámenes
            </Button>
          )}
          {canOp && ordenPuedeQuitarExamenes(orden) && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              onClick={() => setOpenQuitarExamenes(true)}
            >
              Quitar exámenes
            </Button>
          )}
          {listaParaValidar && canOp && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              onClick={() => setTab(1)}
            >
              Corregir resultados
            </Button>
          )}
          {/* Acá monta CargaResultadosLims «Guardar avance» y «Guardar e informar parcialmente». */}
          <Box ref={setGuardarSlot} data-testid="orden-lims-slot-guardar" sx={{ display: 'contents' }} />
          {listaParaValidar && canValidar && (
            <Tooltip
              title={
                osPermiteValidar
                  ? ''
                  : 'La obra social tiene que estar Autorizada para validar y emitir el informe.'
              }
            >
              <Box component="span" sx={{ order: { xs: -1, md: 0 } }}>
                <Button
                  ref={validarBtnRef}
                  size="small"
                  variant="outlined"
                  color="success"
                  sx={limsActionBtnSuccessSx}
                  disabled={validando || !osPermiteValidar}
                  onClick={() => void handleValidar()}
                >
                  {validando ? 'Validando…' : 'Validar y liberar'}
                </Button>
              </Box>
            </Tooltip>
          )}
          {listaParaValidar && !canValidar && canOp && (
            <Chip
              size="small"
              label="Listo para validar — pendiente del bioquímico"
              color="warning"
              variant="outlined"
            />
          )}
          {ordenPuedeDesvalidar(e) && canValidar && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              disabled={desvalidando}
              onClick={() => {
                setMotivoDesvalidar('');
                setOpenDesvalidar(true);
              }}
            >
              Reabrir para corregir
            </Button>
          )}
          {canOp && ordenPuedeCancelar(e) && (
            <Button
              size="small"
              color="error"
              variant="outlined"
              sx={limsActionBtnErrorSx}
              onClick={handleCancelarOrden}
            >
              Cancelar orden
            </Button>
          )}
          {puedeEnviarInforme && canEnviar && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnPrimaryOutlineSx}
              onClick={() => setOpenEnviarInforme(true)}
            >
              {informadoParcial ? 'Enviar informe parcial' : 'Enviar informe'}
            </Button>
          )}
          {canPdf && (
            <Button
              size="small"
              variant="outlined"
              color="primary"
              sx={limsActionBtnSoftSx}
              disabled={downloadingPdf}
              onClick={handleDownloadPdf}
            >
              {downloadingPdf
                ? 'Descargando…'
                : informadoParcial
                  ? 'Descargar PDF parcial'
                  : 'Descargar informe PDF'}
            </Button>
          )}
        </Box>
      </Box>

      <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1, mb: 2 }}>
        {orden.estado_obra_social ? (
          <Chip
            size="small"
            label={`Obra social: ${labelObraSocialConMonto(orden.estado_obra_social, orden.monto_debe_abonar)}`}
            color={colorEstadoObraSocial(orden.estado_obra_social)}
            variant="outlined"
          />
        ) : null}
        {!resultadosCompletos && !enProceso && progreso.conValor > 0 && (
          <Chip
            size="small"
            label={`${progreso.conValor}/${progreso.total} resultados`}
            variant="outlined"
          />
        )}
        {orden.fecha_informe_enviado && (
          <Chip size="small" label={ultimoEnvio} color="info" variant="outlined" />
        )}
        {finalizada && validadorInfo?.validado_por_nombre && (
          <Chip
            size="small"
            color="success"
            variant="outlined"
            label={`Validado por ${validadorInfo.validado_por_nombre}`}
          />
        )}
        {orden.procedencia_display && (
          <Typography variant="body2" color="text.secondary">
            {orden.procedencia_display}
          </Typography>
        )}
      </Box>

      {iqcPrecheck?.aplicable && !iqcPrecheck.ok && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          IQC no vigente
          {iqcPrecheck.equipos?.length
            ? ` (${iqcPrecheck.equipos.map((e) => e.codigo).join(', ')})`
            : iqcPrecheck.equipo
              ? ` (${iqcPrecheck.equipo.codigo})`
              : ''}
          : {iqcPrecheck.problemas.join('; ')}. Registrá corridas ACEPTADAS en el equipo
          correspondiente (Control de calidad) antes de cargar o liberar.
        </Alert>
      )}
      {iqcPrecheck?.sin_configuracion && (
        <Alert severity="info" sx={{ mb: 2 }}>
          IQC no configurado para los ensayos de esta orden. Esto no significa control
          satisfactorio: hay que asociar materiales/productos de control cuando corresponda.
        </Alert>
      )}

      <Box sx={{ borderBottom: 1, borderColor: 'divider', pb: 1, mb: 2 }}>
        <Tabs value={tab} onChange={(_, v) => setTab(v)} aria-label="Secciones de la orden" sx={limsPillTabsSx}>
          <Tab data-demo="lims-tab-0" label="Resumen" />
          <Tab data-demo="lims-tab-1" label="Resultados" />
        </Tabs>
      </Box>

      {/* Contenido ancho con scroll horizontal propio (el layout usa overflow-x: clip aquí). */}
      <Box data-demo="lims-content" sx={{ minWidth: 0, overflowX: 'auto' }}>
        {tab === 0 && (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <OrdenLimsResumenPanel orden={orden} />
            {/* Incluye CANCELADA: trazabilidad y continuidad de códigos de barra. */}
            <MuestrasOrdenPanel
              solicitudId={orden.id}
              solicitudNumero={orden.numero}
              ordenEstado={orden.estado}
              canOperate={canOp && !cancelada && !finalizada}
              onMuestrasChange={setMuestras}
              onMuestraAccionCompletada={() => {
                void refreshOrdenYMuestras();
              }}
              origenOrden={{
                origen_solicitud: orden.origen_solicitud,
                origen_solicitud_display: orden.origen_solicitud_display,
                procedencia_display: orden.procedencia_display,
              }}
            />
          </Box>
        )}

        {tab === 1 && (
          <CargaResultadosLims
            orden={orden}
            muestras={muestras}
            canOperate={canOp}
            usuarioId={currentUser?.id}
            permitirEdicion={(enProceso || informadoParcial) && !finalizada}
            mostrarValidar={listaParaValidar && canValidar}
            guardarSlot={guardarSlot}
            validarBtnRef={validarBtnRef}
            franjaRef={franjaRef}
            validando={validando}
            validarDeshabilitado={!osPermiteValidar}
            onGuardado={async (o, meta) => {
              if (meta?.informarParcial) {
                setOrden(o);
                navigate(back.path);
                return;
              }
              setOrden(o);
              await refreshMuestras(o.id, o.numero);
              try {
                const fresh = await getSolicitudExamen(o.id);
                setOrden(fresh);
              } catch {
                /* keep o */
              }
            }}
          />
        )}
      </Box>
      <TomarMuestraOrdenDialog
        open={openTomarMuestra}
        orden={orden}
        muestrasExistentes={muestras}
        origenOrden={{
          origen_solicitud: orden.origen_solicitud,
          origen_solicitud_display: orden.origen_solicitud_display,
          procedencia_display: orden.procedencia_display,
        }}
        onClose={() => setOpenTomarMuestra(false)}
        onPrepared={async (o) => {
          setOrden(o);
          await refreshMuestras(o.id, o.numero);
        }}
        onSuccess={async (o) => {
          setOrden(o);
          await refreshMuestras(o.id, o.numero);
          try {
            const fresh = await getSolicitudExamen(o.id);
            setOrden(fresh);
          } catch {
            /* keep o */
          }
        }}
      />
      <NuevaOrdenLimsDialog
        open={openAgregarExamenes}
        onClose={() => setOpenAgregarExamenes(false)}
        agregarAOrdenId={orden.id}
        agregarAOrdenNumero={orden.numero}
        pacienteId={orden.paciente}
        origenInicial={(orden.origen_solicitud as OrigenSolicitudLims | undefined) || null}
        onCreated={async () => {
          try {
            const fresh = await getSolicitudExamen(orden.id);
            setOrden(fresh);
          } catch {
            /* ignore */
          }
        }}
      />
      <QuitarExamenesOrdenDialog
        open={openQuitarExamenes}
        orden={orden}
        onClose={() => setOpenQuitarExamenes(false)}
        onSuccess={async (o) => {
          setOrden(o);
          try {
            const fresh = await getSolicitudExamen(o.id);
            setOrden(fresh);
          } catch {
            /* keep o */
          }
        }}
      />
      <EditarOrdenLimsDialog
        open={openEditarOrden}
        orden={orden}
        onClose={() => setOpenEditarOrden(false)}
        onSaved={async (updated) => {
          setOrden(updated);
          try {
            const fresh = await getSolicitudExamen(updated.id);
            setOrden(fresh);
          } catch {
            /* keep updated */
          }
        }}
      />
      <EnviarInformeOrdenDialog
        open={openEnviarInforme}
        orden={orden}
        onClose={() => setOpenEnviarInforme(false)}
        onSuccess={(o) => setOrden(o)}
      />

      <Dialog
        open={openDesvalidar}
        onClose={() => !desvalidando && setOpenDesvalidar(false)}
        fullWidth
        maxWidth="sm"
      >
        <DialogTitle>Reabrir informe para corregir</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            La orden vuelve a <strong>Listo para validar</strong>. Podés editar resultados y luego
            volver a validar. El motivo queda auditado.
          </Typography>
          <TextField
            autoFocus
            fullWidth
            multiline
            minRows={2}
            label="Motivo de la reapertura"
            value={motivoDesvalidar}
            onChange={(e) => setMotivoDesvalidar(e.target.value)}
            helperText="Mínimo 5 caracteres"
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenDesvalidar(false)} disabled={desvalidando}>
            Cancelar
          </Button>
          <Button
            variant="contained"
            color="warning"
            disabled={desvalidando || motivoDesvalidar.trim().length < 5}
            onClick={() => void handleDesvalidar()}
          >
            {desvalidando ? 'Reabriendo…' : 'Reabrir'}
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={qcOverrideOpen} onClose={() => !validando && setQcOverrideOpen(false)} fullWidth maxWidth="sm">
        <DialogTitle>Forzar liberación sin IQC vigente</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Solo administrador. Indicá el motivo (queda auditado).
          </Typography>
          <TextField
            autoFocus
            fullWidth
            multiline
            minRows={2}
            label="Motivo del override"
            value={qcOverrideMotivo}
            onChange={(e) => setQcOverrideMotivo(e.target.value)}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setQcOverrideOpen(false)} disabled={validando}>
            Cancelar
          </Button>
          <Button
            variant="contained"
            color="warning"
            disabled={validando || !qcOverrideMotivo.trim()}
            onClick={() =>
              void runValidar({
                confirmar_criticos: pendingCriticos,
                confirmar_qc_override: true,
                motivo_qc_override: qcOverrideMotivo.trim(),
              })
            }
          >
            {validando ? 'Validando…' : 'Forzar y liberar'}
          </Button>
        </DialogActions>
      </Dialog>

      <MotivoDialog {...cancelarDialogProps} />
    </Box>
  );
};

export default OrdenLimsDetalle;
