import React, { useCallback, useEffect, useMemo, useState } from 'react';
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
  TextField,
  Typography,
} from '@mui/material';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import toast from 'react-hot-toast';
import {
  createCalibracionQc,
  createCorridaQc,
  getTableroIqcHoy,
  type IqcEnsayoHoy,
  type IqcEquipoHoy,
  type IqcNivelHoy,
  type IqcTableroHoy,
} from '../../../services/limsApi';
import { CLINICAL_ACTION_ERRORS, getSafeApiErrorMessage, getSafeClinicalActionMessage } from '../../../utils/apiError';
import { filterEquiposHoyBusqueda } from './qcSearch';

type Semaforo = 'liberado' | 'falta' | 'no_ok' | 'sin_trabajo';

const COLOR: Record<Semaforo, string> = {
  liberado: '#2e7d32',
  falta: '#ed6c02',
  no_ok: '#c62828',
  sin_trabajo: '#616161',
};

const LABEL: Record<Semaforo, string> = {
  liberado: 'Liberado',
  falta: 'Falta control',
  no_ok: 'No OK — calibrar',
  sin_trabajo: 'Sin trabajo',
};

function todayISO(): string {
  const d = new Date();
  const z = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}`;
}

function plusDaysISO(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const z = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}`;
}

function nowISO(): string {
  return new Date().toISOString();
}

function NivelChip({ nivel, pack }: { nivel: string; pack: IqcNivelHoy | null | undefined }) {
  const est = pack?.estado || 'falta';
  const color =
    est === 'aceptada' ? 'success' : est === 'rechazada' ? 'error' : est === 'pendiente' ? 'warning' : 'default';
  let txt = est === 'aceptada' ? 'OK' : est === 'rechazada' ? 'No OK' : 'Falta';
  if (est === 'aceptada' && pack?.con_valores) txt = 'OK · valores';
  return <Chip size="small" color={color} variant={est === 'falta' ? 'outlined' : 'filled'} label={`${nivel} ${txt}`} />;
}

const QcHoyPage: React.FC = () => {
  const [board, setBoard] = useState<IqcTableroHoy | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notaCal, setNotaCal] = useState<Record<number, string>>({});
  const [valorEnsayo, setValorEnsayo] = useState<Record<string, string>>({});
  const [qHoy, setQHoy] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setBoard(await getTableroIqcHoy());
    } catch (e) {
      toast.error(
        getSafeApiErrorMessage(
          e,
          'No se pudo cargar el tablero de hoy. Si acabás de actualizar, reiniciá el backend.'
        )
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const registrarNivel = async (opts: {
    lote_producto?: number | null;
    lote_control?: number | null;
    nivel: 'N1' | 'N2';
    equipo: number;
    ok: boolean;
    valor?: string;
  }) => {
    if (opts.lote_producto && opts.lote_control) return;
    if (!opts.lote_producto && !opts.lote_control) {
      toast.error('Falta lote de control. Cargalo en Catálogo / lotes.');
      return;
    }
    setSaving(true);
    try {
      const modo = opts.ok
        ? opts.valor?.trim()
          ? 'VALORES'
          : 'ACEPTAR_NIVEL'
        : 'RECHAZAR_NIVEL';
      await createCorridaQc({
        lote_producto: opts.lote_producto || null,
        lote_control: opts.lote_control || null,
        nivel: opts.nivel,
        equipo: opts.equipo,
        fecha: nowISO(),
        modo,
        valor: opts.valor?.trim() ? Number(opts.valor.replace(',', '.')) : undefined,
        observaciones: opts.ok ? 'control OK' : 'control no OK',
      });
      toast.success(opts.ok ? `Control ${opts.nivel === 'N1' ? 'S1' : 'S2'} OK` : 'Control no OK registrado');
      await load();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsRegistrarCorridaQc));
    } finally {
      setSaving(false);
    }
  };

  const calibrar = async (eq: IqcEquipoHoy, tipoExamen?: number) => {
    setSaving(true);
    try {
      await createCalibracionQc({
        equipo: eq.id,
        fecha: todayISO(),
        vigente_hasta: plusDaysISO(1),
        calibrador_nombre: 'Recalibración',
        tipo: 'PUNTO_UNICO',
        tipo_examen: tipoExamen ?? null,
        observaciones: (notaCal[eq.id] || '').trim() || 'recalibración por control fuera',
      });
      toast.success('Calibración registrada. Repetí el control.');
      await load();
    } catch (e) {
      toast.error(getSafeClinicalActionMessage(e, CLINICAL_ACTION_ERRORS.limsQcCatalogo));
    } finally {
      setSaving(false);
    }
  };

  const siguienteNivel = (s1?: IqcNivelHoy | null, s2?: IqcNivelHoy | null): 'N1' | 'N2' =>
    s1?.estado === 'aceptada' ? 'N2' : 'N1';

  const accionesMultiparam = (eq: IqcEquipoHoy) => {
    const nivel = siguienteNivel(eq.s1, eq.s2);
    const pack = nivel === 'N1' ? eq.s1 : eq.s2;
    const loteId = eq.lote_producto_id || pack?.lote_producto_id;
    const tag = nivel === 'N1' ? 'S1' : 'S2';
    return (
      <Stack spacing={1.5}>
        <Stack direction="row" spacing={1} flexWrap="wrap">
          <NivelChip nivel="S1" pack={eq.s1} />
          <NivelChip nivel="S2" pack={eq.s2} />
          {eq.lote_codigo && (
            <Chip size="small" variant="outlined" label={`Lote ${eq.lote_codigo}`} />
          )}
        </Stack>
        {eq.estado !== 'liberado' && loteId && (
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
            <Button
              size="large"
              variant="contained"
              color="success"
              disabled={saving}
              onClick={() =>
                void registrarNivel({
                  lote_producto: loteId,
                  nivel,
                  equipo: eq.id,
                  ok: true,
                })
              }
              sx={{ flex: 1, py: 1.5, fontSize: '1.05rem', fontWeight: 700 }}
            >
              Control {tag} OK
            </Button>
            <Button
              size="large"
              variant="contained"
              color="error"
              disabled={saving}
              onClick={() =>
                void registrarNivel({
                  lote_producto: loteId,
                  nivel,
                  equipo: eq.id,
                  ok: false,
                })
              }
              sx={{ flex: 1, py: 1.5, fontSize: '1.05rem', fontWeight: 700 }}
            >
              Control {tag} no OK
            </Button>
          </Stack>
        )}
        {eq.estado === 'no_ok' && (
          <CalibrarBloque
            eq={eq}
            nota={notaCal[eq.id] || ''}
            onNota={(v) => setNotaCal((p) => ({ ...p, [eq.id]: v }))}
            onCalibrar={() => void calibrar(eq)}
            saving={saving}
          />
        )}
      </Stack>
    );
  };

  const filaEnsayo = (eq: IqcEquipoHoy, fila: IqcEnsayoHoy) => {
    const nivel = siguienteNivel(fila.s1, fila.s2);
    const pack = nivel === 'N1' ? fila.s1 : fila.s2;
    const loteId = pack?.lote_control_id;
    const tag = nivel === 'N1' ? 'S1' : 'S2';
    const vKey = `${eq.id}-${fila.tipo_examen}-${nivel}`;
    return (
      <Box
        key={fila.tipo_examen}
        sx={{
          border: '1px solid',
          borderColor: 'divider',
          borderLeft: `6px solid ${COLOR[fila.estado]}`,
          borderRadius: 1,
          p: 1.5,
          bgcolor: fila.pedido_hoy ? 'action.hover' : 'transparent',
        }}
      >
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1} alignItems={{ md: 'center' }}>
          <Box sx={{ minWidth: 160, flex: 1 }}>
            <Typography fontWeight={700}>
              {fila.codigo}
              {fila.pedido_hoy ? ' · pedido hoy' : ''}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {fila.nombre} — {fila.resumen}
            </Typography>
            {fila.aviso_valores && fila.aviso_valores_mensaje && (
              <Typography variant="caption" color="warning.main" sx={{ display: 'block', mt: 0.5 }}>
                {fila.aviso_valores_mensaje}
              </Typography>
            )}
          </Box>
          <Stack direction="row" spacing={0.5}>
            <NivelChip nivel="S1" pack={fila.s1} />
            <NivelChip nivel="S2" pack={fila.s2} />
          </Stack>
          {fila.estado !== 'liberado' && loteId && (
            <Stack direction="row" spacing={1}>
              <Button
                variant="contained"
                color="success"
                disabled={saving}
                onClick={() =>
                  void registrarNivel({
                    lote_control: loteId,
                    nivel,
                    equipo: eq.id,
                    ok: true,
                    valor: valorEnsayo[vKey],
                  })
                }
              >
                {tag} OK
              </Button>
              <Button
                variant="contained"
                color="error"
                disabled={saving}
                onClick={() =>
                  void registrarNivel({
                    lote_control: loteId,
                    nivel,
                    equipo: eq.id,
                    ok: false,
                  })
                }
              >
                {tag} no OK
              </Button>
            </Stack>
          )}
        </Stack>
        {fila.estado === 'no_ok' && (
          <CalibrarBloque
            eq={eq}
            nota={notaCal[eq.id] || ''}
            onNota={(v) => setNotaCal((p) => ({ ...p, [eq.id]: v }))}
            onCalibrar={() => void calibrar(eq, fila.tipo_examen)}
            saving={saving}
          />
        )}
        {fila.estado !== 'liberado' && loteId && (
          <Accordion disableGutters elevation={0} sx={{ bgcolor: 'transparent', mt: 0.5 }}>
            <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0, minHeight: 36 }}>
              <Typography variant="body2">Cargar valor del aparato (opcional)</Typography>
            </AccordionSummary>
            <AccordionDetails sx={{ px: 0 }}>
              <TextField
                size="small"
                label={`Valor ${tag}`}
                type="number"
                value={valorEnsayo[vKey] || ''}
                onChange={(e) => setValorEnsayo((p) => ({ ...p, [vKey]: e.target.value }))}
                sx={{ width: 160 }}
              />
            </AccordionDetails>
          </Accordion>
        )}
      </Box>
    );
  };

  const equipos = useMemo(() => {
    const base = (board?.equipos || []).filter(
      (e) => e.codigo !== 'ANALIZADOR-DEMO' && e.codigo !== 'DIESTRO'
    );
    return filterEquiposHoyBusqueda(base, qHoy);
  }, [board, qHoy]);

  if (loading && !board) {
    return <CircularProgress size={28} />;
  }

  return (
    <Box>
      <Typography component="h2" sx={{ fontSize: '1.125rem', fontWeight: 700, lineHeight: 1.3, mb: 0.75 }}>
        Hoy — controles de la mañana
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2, maxWidth: 720 }}>
        Largá los controles <strong>antes</strong> de ensayar. Verde = liberado. Ámbar = falta S1 o S2. Rojo =
        no OK: calibrá y repetí el control. El OK rápido siempre sirve para salir del apuro. Cartas lun/vie
        en química, hemo, coag y ERBA EC90; VIDAS, Finecare y EDAN cargan valores a demanda.
      </Typography>
      <TextField
        size="small"
        label="Buscar"
        placeholder="Equipo o ensayo…"
        value={qHoy}
        onChange={(e) => setQHoy(e.target.value)}
        sx={{ mb: 2, minWidth: 240, maxWidth: 360 }}
        inputProps={{ 'aria-label': 'Buscar equipos del día' }}
      />
      {board && (
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
          {board.fecha}
          {board.dia_semana ? ` · ${board.dia_semana}` : ''}
        </Typography>
      )}
      {board?.dia_aviso_control_valores && (board.avisos_valores?.length ?? 0) > 0 && (
        <Alert severity="info" sx={{ mb: 2, maxWidth: 720 }}>
          Hoy corresponde control con valores. Todavía falta en:{' '}
          {(board.avisos_valores || []).map((a) => a.codigo).join(', ')}. El OK rápido no se bloquea.
        </Alert>
      )}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          gap: 2,
        }}
      >
        {equipos.length === 0 && (
          <Typography color="text.secondary">
            {qHoy.trim() ? 'Ningún equipo coincide con la búsqueda.' : 'Sin equipos en el tablero de hoy.'}
          </Typography>
        )}
        {equipos.map((eq) => (
          <Box
            key={eq.id}
            sx={{
              borderRadius: 2,
              overflow: 'hidden',
              border: '1px solid',
              borderColor: 'divider',
              bgcolor: 'background.paper',
            }}
          >
            <Box sx={{ bgcolor: COLOR[eq.estado], color: '#fff', px: 2, py: 1.5 }}>
              <Typography variant="h6" fontWeight={800} sx={{ lineHeight: 1.2 }}>
                {eq.codigo} — {LABEL[eq.estado]}
              </Typography>
              <Typography variant="body2" sx={{ opacity: 0.95 }}>
                {eq.nombre} · {eq.resumen}
              </Typography>
            </Box>
            <Box sx={{ p: 2 }}>
              {eq.politica_valores === 'A_DEMANDA' && (
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
                  Valores a demanda: al calibrar, vencer o cambiar lote
                  {eq.codigo === 'VIDAS_KUBE' ? ' (el control se larga con el calibrador)' : ''}. El OK
                  del día sigue haciendo falta para liberar.
                </Typography>
              )}
              {eq.aviso_valores && eq.aviso_valores_mensaje && (
                <Alert severity="warning" sx={{ mb: 1.5 }}>
                  {eq.aviso_valores_mensaje}
                </Alert>
              )}
              {eq.modo === 'MULTIPARAM' ? (
                <>
                  {accionesMultiparam(eq)}
                  {eq.ensayos_hoy.length > 0 && (
                    <Box sx={{ mt: 2 }}>
                      <Typography variant="subtitle2" gutterBottom>
                        Ensayos de hoy
                      </Typography>
                      <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
                        {eq.ensayos_hoy.map((ex) => (
                          <Chip
                            key={ex.id}
                            label={ex.codigo}
                            size="small"
                            color={ex.liberado ? 'success' : 'default'}
                            variant={ex.liberado ? 'filled' : 'outlined'}
                            title={ex.liberado ? 'Liberado' : ex.razon || 'No liberado'}
                          />
                        ))}
                      </Stack>
                      {!eq.ensayos_hoy[0]?.liberado && eq.estado !== 'liberado' && (
                        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                          {eq.resumen}. Cuando S1 y S2 estén OK, todos estos ensayos se liberan juntos.
                        </Typography>
                      )}
                    </Box>
                  )}
                  {eq.ensayos_hoy.length === 0 && eq.tiene_trabajo && (
                    <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
                      Sin órdenes en curso. Igual podés liberar el equipo para el día.
                    </Typography>
                  )}
                  <Accordion
                    disableGutters
                    elevation={0}
                    defaultExpanded={Boolean(eq.aviso_valores)}
                    sx={{ bgcolor: 'transparent', mt: 1 }}
                  >
                    <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0, minHeight: 36 }}>
                      <Typography variant="body2">
                        {eq.politica_valores === 'A_DEMANDA'
                          ? 'Cargar valores del aparato (a demanda)'
                          : eq.aviso_valores
                            ? 'Cargar valores del aparato (recomendado hoy)'
                            : 'Cargar valores del aparato (opcional)'}
                      </Typography>
                    </AccordionSummary>
                    <AccordionDetails sx={{ px: 0 }}>
                      <Typography variant="body2" color="text.secondary">
                        {eq.politica_valores === 'A_DEMANDA'
                          ? 'No hay recordatorio de lunes y viernes. Cargá números en Catálogo / lotes → Corridas cuando calibres, venza o cambie el lote. El OK de arriba libera el día.'
                          : eq.aviso_valores
                            ? 'Lunes y viernes conviene cargar los números del aparato (Catálogo / lotes → Corridas). El OK rápido de arriba sigue valiendo para liberar.'
                            : 'El día a día es Control OK / no OK. Si querés Westgard con números por ensayo, usá Catálogo / lotes → Corridas.'}
                      </Typography>
                    </AccordionDetails>
                  </Accordion>
                </>
              ) : (
                <Stack spacing={1.25}>
                  {eq.ensayos.length === 0 && (
                    <Alert severity="info">No hay materiales de ensayo. Cargalos en Catálogo / lotes.</Alert>
                  )}
                  {eq.ensayos.map((fila) => filaEnsayo(eq, fila))}
                </Stack>
              )}
              {eq.calibracion_hoy && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1.5 }}>
                  Calibración hoy: {eq.calibracion_hoy.observaciones || eq.calibracion_hoy.fecha}
                </Typography>
              )}
              {!eq.tiene_trabajo && eq.modo === 'MULTIPARAM' && (
                <Alert severity="warning" sx={{ mt: 1 }}>
                  Falta producto o lote de control. Configuralo en Catálogo / lotes.
                </Alert>
              )}
            </Box>
          </Box>
        ))}
      </Box>
    </Box>
  );
};

function CalibrarBloque({
  eq,
  nota,
  onNota,
  onCalibrar,
  saving,
}: {
  eq: IqcEquipoHoy;
  nota: string;
  onNota: (v: string) => void;
  onCalibrar: () => void;
  saving: boolean;
}) {
  return (
    <Alert severity="error" sx={{ mt: 1 }}>
      <Typography fontWeight={700} gutterBottom>
        Calibrá {eq.codigo} y repetí el control
      </Typography>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems="center">
        <TextField
          size="small"
          label="Nota (opcional)"
          value={nota}
          onChange={(e) => onNota(e.target.value)}
          sx={{ flex: 1, minWidth: 200 }}
        />
        <Button variant="outlined" color="inherit" disabled={saving} onClick={onCalibrar}>
          Calibré
        </Button>
      </Stack>
    </Alert>
  );
}

export default QcHoyPage;
