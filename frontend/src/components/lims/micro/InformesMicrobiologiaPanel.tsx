import React, { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material';
import toast from 'react-hot-toast';
import type {
  AisladoMicrobiologico,
  EstudioMicrobiologia,
  FraseRapidaMicrobiologia,
  InformeMicrobiologia,
  LecturaCultivo,
} from '../../../types/lims';
import {
  anularInformeMicrobiologia,
  createInformeMicrobiologia,
  deleteInformeMicrobiologia,
  downloadInformeMicroPdf,
  emitirInformeMicrobiologia,
  listFrasesRapidasMicro,
  updateInformeMicrobiologia,
  validarInformeMicrobiologia,
} from '../../../services/limsApi';
import EnviarInformeMicroDialog from '../EnviarInformeMicroDialog';
import { CLINICAL_ACTION_ERRORS, getSafeClinicalActionMessage } from '../../../utils/apiError';
import {
  cultivoNegativoElegibleParaInformeFinal,
  resolverFraseInformeFinalSinDesarrollo,
  textoInformeFinalSinDesarrollo,
} from '../../../utils/limsMicroCultivoNegativo';
import { InformeMicrobiologiaEstadoBadge } from './MicroBadges';
import { MotivoDialog, useMotivoDialog } from './MotivoDialog';
import { ordenPuedeValidarObraSocial } from '../../../utils/limsObraSocial';
import { confirmar } from '../../common/ConfirmDialog';

export interface InformesMicrobiologiaPanelProps {
  estudio: EstudioMicrobiologia;
  informes: InformeMicrobiologia[];
  lecturas?: LecturaCultivo[];
  aislados?: AisladoMicrobiologico[];
  /** Solo bioquímico/admin: crear, editar, emitir, anular. */
  canOperate: boolean;
  canValidar: boolean;
  canDownloadPdf?: boolean;
  canEnviar?: boolean;
  onRefresh: () => void;
}

const ESTADOS_PDF_BIO = new Set(['EMITIDO', 'VALIDADO']);
/** Informe FINAL entregable a roles no operadores (médico/secretaría). */
const ESTADOS_PDF_FINAL_PUBLICO = new Set(['VALIDADO']);
/** PRELIMINAR EMITIDO es el equivalente al informe parcial clínico. */
const ESTADOS_PDF_PRELIM_PUBLICO = new Set(['EMITIDO', 'VALIDADO']);

const InformesMicrobiologiaPanel: React.FC<InformesMicrobiologiaPanelProps> = ({
  estudio,
  informes,
  lecturas = [],
  aislados = [],
  canOperate,
  canValidar,
  canDownloadPdf = false,
  canEnviar = false,
  onRefresh,
}) => {
  const [textoNuevo, setTextoNuevo] = useState('');
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [downloading, setDownloading] = useState(false);
  const [enviarOpen, setEnviarOpen] = useState(false);
  const [creandoNegativo, setCreandoNegativo] = useState(false);
  const [frases, setFrases] = useState<FraseRapidaMicrobiologia[]>([]);
  const [fraseSel, setFraseSel] = useState<FraseRapidaMicrobiologia | null>(null);
  const { openMotivoDialog, dialogProps } = useMotivoDialog();

  useEffect(() => {
    if (!canOperate) return;
    listFrasesRapidasMicro()
      .then((rows) => setFrases(rows.filter((f) => f.activo !== false)))
      .catch(() => setFrases([]));
  }, [canOperate]);

  useEffect(() => {
    const d: Record<number, string> = {};
    for (const inf of informes) {
      // Editable hasta validar (BORRADOR y EMITIDO).
      if (inf.estado === 'BORRADOR' || inf.estado === 'EMITIDO') {
        d[inf.id] = inf.texto || '';
      }
    }
    setDrafts(d);
  }, [informes]);

  const finalVigente = informes.find((i) => i.tipo === 'FINAL' && i.estado !== 'ANULADO');
  const prelimVigente = informes.find((i) => i.tipo === 'PRELIMINAR' && i.estado !== 'ANULADO');
  const esOperadorInforme = canOperate || canValidar;
  const estadosFinalPdf = esOperadorInforme ? ESTADOS_PDF_BIO : ESTADOS_PDF_FINAL_PUBLICO;
  const estadosPrelimPdf = esOperadorInforme ? ESTADOS_PDF_BIO : ESTADOS_PDF_PRELIM_PUBLICO;
  const finalEntregable =
    finalVigente && estadosFinalPdf.has(finalVigente.estado) ? finalVigente : null;
  const prelimEntregable =
    !finalEntregable &&
    prelimVigente &&
    estadosPrelimPdf.has(prelimVigente.estado)
      ? prelimVigente
      : null;
  const informeEntregable = finalEntregable || prelimEntregable;
  const faltaFinal = !finalVigente && estudio.estado !== 'CANCELADO';
  const lecturasolo = !canOperate && !canValidar;
  const osPermiteValidar = ordenPuedeValidarObraSocial(estudio);

  const caminoNegativo = useMemo(
    () => faltaFinal && cultivoNegativoElegibleParaInformeFinal(lecturas, aislados),
    [faltaFinal, lecturas, aislados]
  );

  /** Frase de catálogo (o selección del autocomplete) para el CTA sin desarrollo. */
  const textoSinDesarrollo = useMemo(() => {
    const desdeSel = (fraseSel?.texto || '').trim();
    if (desdeSel) return desdeSel;
    return textoInformeFinalSinDesarrollo(lecturas, frases);
  }, [fraseSel, lecturas, frases]);

  const fraseSinDesarrolloCatalogo = useMemo(
    () => resolverFraseInformeFinalSinDesarrollo(frases),
    [frases]
  );

  const crear = async (tipo: 'PRELIMINAR' | 'FINAL') => {
    try {
      await createInformeMicrobiologia({
        estudio_id: estudio.id,
        tipo,
        texto: textoNuevo,
      });
      toast.success(`Informe ${tipo} en borrador`);
      setTextoNuevo('');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarInforme));
    }
  };

  const crearFinalSinDesarrollo = async () => {
    if (creandoNegativo) return;
    setCreandoNegativo(true);
    try {
      await createInformeMicrobiologia({
        estudio_id: estudio.id,
        tipo: 'FINAL',
        texto: textoSinDesarrollo,
      });
      toast.success('Informe FINAL (sin desarrollo) en borrador');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarInforme));
    } finally {
      setCreandoNegativo(false);
    }
  };

  const guardarBorrador = async (inf: InformeMicrobiologia) => {
    if (inf.estado !== 'BORRADOR') return;
    try {
      await updateInformeMicrobiologia(inf.id, { texto: drafts[inf.id] ?? '' });
      toast.success('Borrador actualizado');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsGuardarInforme));
    }
  };

  const emitir = async (id: number) => {
    try {
      await emitirInformeMicrobiologia(id, {});
      toast.success('Informe emitido');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsEmitirInforme));
    }
  };

  const validar = async (id: number) => {
    if (!osPermiteValidar) {
      toast.error(
        'En órdenes ambulatorias la obra social tiene que estar Autorizada antes de validar.'
      );
      return;
    }
    try {
      await validarInformeMicrobiologia(id);
      toast.success('Informe final validado');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsValidarInforme));
    }
  };

  const anular = (id: number) => {
    openMotivoDialog({
      title: 'Anular informe',
      label: 'Motivo de anulación',
      confirmLabel: 'Anular informe',
      onConfirm: async (motivo) => {
        try {
          await anularInformeMicrobiologia(id, motivo);
          toast.success('Informe anulado');
          onRefresh();
        } catch (e) {
          const msg = getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsAnularInforme);
          toast.error(msg);
          throw new Error(msg);
        }
      },
    });
  };

  const eliminar = async (inf: InformeMicrobiologia) => {
    if (
      !(await confirmar(`¿Eliminar informe #${inf.id} (${inf.tipo}, ${inf.estado})? Esta acción no se puede deshacer.`, { peligro: true, confirmarLabel: 'Eliminar' }))
    ) {
      return;
    }
    try {
      await deleteInformeMicrobiologia(inf.id);
      toast.success('Informe eliminado');
      onRefresh();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsEliminarRegistroMicro));
    }
  };

  const descargarPdf = async () => {
    setDownloading(true);
    try {
      await downloadInformeMicroPdf(estudio.id);
      toast.success('PDF descargado');
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsDescargarInforme));
    } finally {
      setDownloading(false);
    }
  };

  if (lecturasolo && informes.length === 0) {
    return (
      <Box>
        <Alert severity="info">
          El informe estará disponible para consulta y descarga cuando el laboratorio emita un
          preliminar o valide el final.
        </Alert>
      </Box>
    );
  }

  return (
    <Box>
      {!osPermiteValidar && estudio.estado !== 'VALIDADO' && estudio.estado !== 'INFORMADO' && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          En órdenes ambulatorias la obra social tiene que estar <strong>Autorizada</strong> para
          validar y emitir el informe.
        </Alert>
      )}
      {canOperate && caminoNegativo && (
        <Alert
          severity="info"
          sx={{ mb: 2 }}
          action={
            <Button
              color="inherit"
              size="small"
              disabled={creandoNegativo}
              onClick={() => void crearFinalSinDesarrollo()}
            >
              Crear informe final (sin desarrollo)
            </Button>
          }
        >
          Lectura <strong>sin desarrollo</strong>: podés emitir el informe final sin aislados ni
          antibiograma («{textoSinDesarrollo}»
          {fraseSel
            ? ` · frase ${fraseSel.abreviatura}`
            : fraseSinDesarrolloCatalogo
              ? ` · frase ${fraseSinDesarrolloCatalogo.abreviatura}`
              : ' · texto por defecto'}
          ). Usá el botón o creá un FINAL con el texto que prefieras.
        </Alert>
      )}
      {canOperate && faltaFinal && !caminoNegativo && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          No hay informe final vigente. Se requiere informe final validado para marcar el estudio
          como informado.
        </Alert>
      )}
      {lecturasolo && finalEntregable && (
        <Alert severity="success" sx={{ mb: 2 }}>
          Informe final validado. Ya puede consultarlo o descargar el PDF.
        </Alert>
      )}
      {lecturasolo && !finalEntregable && prelimEntregable && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Informe preliminar emitido. Podés consultarlo o descargar el PDF; el final reemplazará
          este avance cuando el bioquímico lo valide.
        </Alert>
      )}
      {informeEntregable && (canDownloadPdf || canEnviar) && (
        <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap' }}>
          {canDownloadPdf && (
            <Button variant="outlined" onClick={descargarPdf} disabled={downloading}>
              {downloading
                ? 'Descargando…'
                : prelimEntregable
                  ? 'Descargar PDF preliminar'
                  : 'Descargar PDF'}
            </Button>
          )}
          {canEnviar && (
            <Button variant="contained" onClick={() => setEnviarOpen(true)}>
              {prelimEntregable ? 'Enviar informe preliminar' : 'Enviar informe'}
            </Button>
          )}
        </Box>
      )}
      <TableContainer component={Paper} variant="outlined" sx={{ mb: 2 }}>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>ID</TableCell>
              <TableCell>Tipo</TableCell>
              <TableCell>Estado</TableCell>
              <TableCell>Texto</TableCell>
              <TableCell />
            </TableRow>
          </TableHead>
          <TableBody>
            {informes.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5}>
                  <Typography color="text.secondary">Sin informes cargados.</Typography>
                </TableCell>
              </TableRow>
            ) : (
              informes.map((inf) => (
                <TableRow key={inf.id}>
                  <TableCell>{inf.id}</TableCell>
                  <TableCell>{inf.tipo}</TableCell>
                  <TableCell>
                    <InformeMicrobiologiaEstadoBadge estado={inf.estado} tipo={inf.tipo} />
                  </TableCell>
                  <TableCell sx={{ maxWidth: 280 }}>
                    {(inf.estado === 'BORRADOR' || inf.estado === 'EMITIDO') && canOperate ? (
                      <TextField
                        fullWidth
                        multiline
                        minRows={2}
                        size="small"
                        value={drafts[inf.id] ?? ''}
                        onChange={(e) =>
                          setDrafts((d) => ({ ...d, [inf.id]: e.target.value }))
                        }
                      />
                    ) : (
                      <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                        {lecturasolo
                          ? inf.texto || ''
                          : `${(inf.texto || '').slice(0, 200)}${(inf.texto || '').length > 200 ? '…' : ''}`}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell sx={{ whiteSpace: 'nowrap' }}>
                    {canOperate && inf.estado === 'BORRADOR' && (
                      <>
                        <Button size="small" onClick={() => guardarBorrador(inf)}>
                          Guardar
                        </Button>
                        <Button size="small" variant="contained" onClick={() => emitir(inf.id)}>
                          Emitir
                        </Button>
                      </>
                    )}
                    {canOperate && inf.estado === 'EMITIDO' && (
                      <>
                        <Button size="small" onClick={() => guardarBorrador(inf)}>
                          Guardar
                        </Button>
                        <Button size="small" color="warning" onClick={() => anular(inf.id)}>
                          Anular
                        </Button>
                      </>
                    )}
                    {canValidar && inf.tipo === 'FINAL' && inf.estado === 'EMITIDO' && (
                      <Tooltip
                        title={
                          osPermiteValidar
                            ? ''
                            : 'La obra social tiene que estar Autorizada para validar el informe.'
                        }
                      >
                        <span>
                          <Button
                            size="small"
                            color="success"
                            disabled={!osPermiteValidar}
                            onClick={() => validar(inf.id)}
                          >
                            Validar
                          </Button>
                        </span>
                      </Tooltip>
                    )}
                    {canOperate && (
                      <Button size="small" color="error" onClick={() => eliminar(inf)}>
                        Eliminar
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </TableContainer>

      {canOperate && (
        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle2" gutterBottom>
            Nuevo informe (borrador)
          </Typography>
          <TextField
            fullWidth
            multiline
            minRows={4}
            label="Texto"
            value={textoNuevo}
            onChange={(e) => setTextoNuevo(e.target.value)}
            sx={{ mb: 1 }}
          />
          <Autocomplete
            size="small"
            options={frases}
            value={fraseSel}
            onChange={(_e, value) => {
              setFraseSel(value);
              if (value?.texto) {
                setTextoNuevo((prev) => (prev ? `${prev.trim()}\n${value.texto}` : value.texto));
              }
            }}
            getOptionLabel={(f) => `${f.abreviatura} — ${(f.texto || '').slice(0, 80)}`}
            isOptionEqualToValue={(a, b) => a.id === b.id}
            filterOptions={(options, state) => {
              const q = state.inputValue.trim().toLowerCase();
              if (!q) return options;
              return options.filter(
                (f) =>
                  (f.abreviatura || '').toLowerCase().includes(q) ||
                  (f.texto || '').toLowerCase().includes(q),
              );
            }}
            renderInput={(params) => (
              <TextField {...params} label="Insertar frase rápida" placeholder="Buscar abreviatura o texto" />
            )}
            sx={{ mb: 1 }}
          />
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <Button variant="outlined" onClick={() => crear('PRELIMINAR')}>
              Preliminar
            </Button>
            <Button variant="contained" onClick={() => crear('FINAL')}>
              Final
            </Button>
            {caminoNegativo && (
              <Button
                variant="outlined"
                color="secondary"
                disabled={creandoNegativo}
                onClick={() => void crearFinalSinDesarrollo()}
              >
                Crear informe final (sin desarrollo)
              </Button>
            )}
          </Box>
        </Paper>
      )}
      <MotivoDialog {...dialogProps} />
      <EnviarInformeMicroDialog
        open={enviarOpen}
        estudio={estudio}
        preliminarEmitido={Boolean(prelimEntregable)}
        onClose={() => setEnviarOpen(false)}
        onSuccess={onRefresh}
      />
    </Box>
  );
};

export default InformesMicrobiologiaPanel;
