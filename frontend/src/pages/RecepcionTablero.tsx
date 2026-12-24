import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  FormControl,
  FormControlLabel,
  FormGroup,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import {
  accionLlegada,
  checkinTurnoRecepcion,
  getCoberturaHoy,
  getTableroRecepcion,
  listPuestosRecepcion,
  moverPuestoLlegada,
  putCoberturaHoy,
} from '../services/recepcionApi';
import type {
  CoberturaHoyPayload,
  LlegadaRecepcion,
  PuestoRecepcion,
  TableroRecepcion,
  TurnoPendienteCheckin,
} from '../types/recepcion';
import type { User } from '../types';
import { getSafeClinicalActionMessage } from '../utils/apiError';
import { formatHoraDisplay } from '../utils/dateFieldFormat';
import { useData } from '../contexts/DataContext';
import { normalizeRol } from '../utils/permissions';
import { apiService } from '../services/api';
import AtencionDetailDrawer from '../modules/atenciones/components/AtencionDetailDrawer';
import PageHeader from '../components/common/PageHeader';
import CajaTurnoDialog from '../components/caja/CajaTurnoDialog';
import GarantiasPendientesDialog from '../components/caja/GarantiasPendientesDialog';
import { getCajaHabilitada } from '../services/cajaApi';
import { sectionSx } from '../components/common/pageLayoutSx';

const ESTADO_COLOR: Record<string, 'default' | 'info' | 'warning' | 'success' | 'error' | 'primary'> =
  {
    EN_ESPERA_RECEPCION: 'warning',
    EN_ESPERA: 'info',
    LLAMADO: 'primary',
    EN_ATENCION: 'success',
    ATENDIDO: 'default',
    NO_ASISTIO: 'error',
    PROGRAMADO: 'default',
  };

const TIPO_LABEL: Record<string, string> = {
  CONSULTA: 'Consulta',
  ESTUDIO: 'Estudio',
  PROCEDIMIENTO: 'Procedimiento',
  CIRUGIA: 'Cirugía',
  EXTRACCION: 'Extracción',
  SIN_TURNO: 'Sin turno',
};

const PRIORIDAD_CHIP: Record<
  string,
  {
    color: 'success' | 'info' | 'warning' | 'default';
    label: (p: NonNullable<LlegadaRecepcion['prioridad']>) => string;
  }
> = {
  EN_HORARIO: {
    color: 'success',
    label: (p) => `★ Prioridad ${p.hora_turno || ''}`.trim(),
  },
  ANTICIPADO: {
    color: 'info',
    label: (p) => `Turno ${p.hora_turno || ''}`.trim(),
  },
  TARDE: {
    color: 'warning',
    label: (p) => `Tarde ${p.hora_turno || ''}`.trim(),
  },
  SIN_TURNO: {
    color: 'default',
    label: () => 'Sin turno',
  },
};

function fechaHoyLocal(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

const TIPO_CHIP_COBERTURA: { value: string; label: string }[] = [
  { value: 'CONSULTA', label: 'T' },
  { value: 'SIN_TURNO', label: 'S' },
  { value: 'ESTUDIO', label: 'E' },
  { value: 'PROCEDIMIENTO', label: 'P' },
  { value: 'CIRUGIA', label: 'Cirugía' },
];

/** Registro en recepción hecho + turno con médico → el llamado es del médico, no de secretaría. */
function esColaDelMedico(l: LlegadaRecepcion): boolean {
  if (!l.turno || !l.medico_nombre) return false;
  if (['EN_ESPERA', 'EN_ATENCION'].includes(l.estado_flujo)) return true;
  return l.estado_flujo === 'LLAMADO' && (l.zona_llamado || '') === 'MEDICO';
}

/**
 * M08: autorización EXPLÍCITA y activa para lo privado de pago (distintivo y pase directo).
 * Espeja `rol_ve_distintivo_pago` del servidor: solo recepción administrativa conocida
 * (secretaría institucional, enfermería, admin o superusuario). Nunca por descarte:
 * cuenta ausente/inactiva, rol desconocido, laboratorio, secretaria_lab, bioquímico,
 * médico o paciente → false. Además el servidor debe enviar el campo en cada fila.
 */
function puedeVerPagoRecepcion(user: User | null | undefined): boolean {
  if (!user || user.is_active === false) return false;
  if (user.is_superuser === true) return true;
  const rol = normalizeRol(user);
  return rol === 'secretaria' || rol === 'enfermeria' || rol === 'admin';
}

function esPagadoOnlineItem(item: { pagado_online?: boolean } | null | undefined): boolean {
  return item?.pagado_online === true;
}

function esSinAcceso(e: unknown): boolean {
  const status = (e as { response?: { status?: number } })?.response?.status;
  return status === 401 || status === 403;
}

function textoDistintivo(item: { distintivo_pago?: string | null }): string {
  return item.distintivo_pago || 'PARTICULAR PAGADO ONLINE';
}

const DistintivoPagoOnline: React.FC<{ texto: string }> = ({ texto }) => (
  <Chip
    size="small"
    color="secondary"
    label={texto}
    role="status"
    aria-label={`Distintivo: ${texto}`}
    data-testid="distintivo-pagado-online"
    sx={{ fontWeight: 800, letterSpacing: 0.3, mt: 0.5 }}
  />
);

/** Mensaje sencillo cuando el servidor rechaza el puesto (sede sin puesto válido). */
function mensajeCheckin(e: unknown, fallback: string): string {
  const data = (e as { response?: { status?: number; data?: Record<string, unknown> } })?.response;
  if (data?.status === 400 && data.data && 'puesto_id' in data.data) {
    return 'No hay un puesto de recepción disponible para la sede de este turno. Elegí un puesto de esa sede en tu cobertura o pedí que lo configuren.';
  }
  return getSafeClinicalActionMessage(e, fallback);
}

/** Cola por hora de turno. Anticipados quedan visibles y accionables. */
function sortLlegadas(rows: LlegadaRecepcion[]): LlegadaRecepcion[] {
  return [...rows].sort((a, b) => {
    const ta = a.turno_inicio ? new Date(a.turno_inicio).getTime() : Number.MAX_SAFE_INTEGER;
    const tb = b.turno_inicio ? new Date(b.turno_inicio).getTime() : Number.MAX_SAFE_INTEGER;
    if (ta !== tb) return ta - tb;
    return (a.id || 0) - (b.id || 0);
  });
}

/**
 * Cada sesión (usuario, rol, sedes, estado activo y autorización de pago) monta su propio
 * tablero (`key`): al cambiar de cuenta —aun entre dos secretarías con el mismo rol— no
 * se renderiza ni un cuadro con cobertura, puesto, tabla o acciones de la anterior, y las
 * respuestas pendientes de la sesión vieja quedan sin efecto.
 */
const RecepcionTablero: React.FC = () => {
  const { currentUser } = useData();
  if (!currentUser) {
    return (
      <Box data-demo="page-recepcion-tablero">
        <Alert severity="info">Iniciá sesión para ver el tablero de recepción.</Alert>
      </Box>
    );
  }
  const sesionKey = [
    currentUser.id ?? '',
    normalizeRol(currentUser),
    [...(currentUser.sedes || [])].sort().join(','),
    currentUser.is_active === false ? 'inactiva' : 'activa',
    puedeVerPagoRecepcion(currentUser) ? 'pago' : 'sin-pago',
  ].join('|');
  return <TableroSesion key={sesionKey} currentUser={currentUser} />;
};

const TableroSesion: React.FC<{ currentUser: User }> = ({ currentUser }) => {
  const rol = normalizeRol(currentUser);
  const soyMedico = rol === 'medico';
  const soyLab = rol === 'laboratorio' || rol === 'secretaria_lab';
  // Capacidades generales previas del tablero (no las de pago, que son explícitas).
  const soySecretaria = !soyMedico && !soyLab;
  const puedePago = puedeVerPagoRecepcion(currentUser);
  // TURNOS-M09d: caja de ventanilla. El servidor decide quién opera cada profesional.
  const rolPuedeCaja = rol === 'medico' || rol === 'secretaria';
  const [cajaHabilitada, setCajaHabilitada] = useState(false);
  const [cajaTurno, setCajaTurno] = useState<{ id: number; paciente: string } | null>(null);
  const [verGarantias, setVerGarantias] = useState(false);
  const puedeCaja = rolPuedeCaja && cajaHabilitada;
  useEffect(() => {
    let vivo = true;
    setCajaHabilitada(false);
    setCajaTurno(null);
    setVerGarantias(false);
    if (rolPuedeCaja) {
      getCajaHabilitada()
        .then((v) => vivo && setCajaHabilitada(v))
        .catch(() => undefined); // sin respuesta, la caja no se ofrece
    }
    return () => {
      vivo = false;
    };
  }, [rolPuedeCaja, currentUser?.id]);
  const botonCaja = (turnoId: number, paciente: string) => (
    <Button
      size="small"
      variant="outlined"
      aria-label={`Caja — ${paciente}`}
      onClick={() => setCajaTurno({ id: turnoId, paciente })}
    >
      Caja
    </Button>
  );
  /** Privado de pago: autorización explícita del usuario Y campo enviado por el servidor. */
  const esPagadoOnline = (item: { pagado_online?: boolean } | null | undefined) =>
    puedePago && esPagadoOnlineItem(item);
  const [sinAcceso, setSinAcceso] = useState(false);
  const aliveRef = useRef(true);
  useEffect(() => {
    aliveRef.current = true;
    return () => {
      aliveRef.current = false;
    };
  }, []);
  const [puestos, setPuestos] = useState<PuestoRecepcion[]>([]);
  const [puestoId, setPuestoId] = useState<number | ''>('');
  const [tablero, setTablero] = useState<TableroRecepcion | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | string | null>(null);
  const [atencionId, setAtencionId] = useState<number | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [filtroTipo, setFiltroTipo] = useState<string>('TODOS');
  const [coberturaPayload, setCoberturaPayload] = useState<CoberturaHoyPayload | null>(null);
  const [covPuestoId, setCovPuestoId] = useState<number | ''>('');
  const [covTipos, setCovTipos] = useState<string[]>([]);
  const [savingCobertura, setSavingCobertura] = useState(false);
  const fecha = fechaHoyLocal();

  const coberturaSeqRef = useRef(0);
  const loadCobertura = useCallback(async () => {
    if (!soySecretaria) return;
    // Solo la respuesta del último pedido (ni una vieja ni una de la sesión anterior).
    const seq = ++coberturaSeqRef.current;
    try {
      const data = await getCoberturaHoy();
      if (!aliveRef.current || seq !== coberturaSeqRef.current) return;
      setCoberturaPayload(data);
      setPuestos(data.puestos_disponibles || []);
      if (data.cobertura) {
        setCovPuestoId(data.cobertura.puesto);
        setCovTipos(data.cobertura.tipos || []);
        setPuestoId(data.cobertura.puesto);
      } else {
        setCovPuestoId('');
        setCovTipos([]);
        setPuestoId('');
      }
    } catch (e) {
      if (!aliveRef.current || seq !== coberturaSeqRef.current) return;
      setCoberturaPayload(null);
      if (esSinAcceso(e)) {
        // Sin permiso: no conservar puesto ni tipos de una cobertura anterior.
        setPuestos([]);
        setCovPuestoId('');
        setCovTipos([]);
        setPuestoId('');
      }
    }
  }, [soySecretaria]);

  // M08: dentro de la sesión, el contexto cambia con el puesto elegido (laboratorio). Una
  // respuesta pedida con otro contexto, o superada por un pedido más nuevo (sondeo de
  // 15 s, foco, acción), se descarta. El cambio de usuario/rol/sedes remonta el tablero.
  const contextoKey = soySecretaria ? 'recepcion' : `puesto:${puestoId}`;
  const contextoRef = useRef(contextoKey);
  const loadSeqRef = useRef(0);
  const accionesEnCursoRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (contextoRef.current !== contextoKey) {
      contextoRef.current = contextoKey;
      // No arrastrar datos ni acciones habilitadas del contexto anterior.
      loadSeqRef.current += 1;
      accionesEnCursoRef.current = new Set();
      setTablero(null);
      setBusyId(null);
      setError(null);
    }
  }, [contextoKey]);

  /** La respuesta/acción sigue siendo de esta sesión y de este contexto. */
  const vigente = (ctx: string) => aliveRef.current && ctx === contextoRef.current;

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    const ctx = contextoKey;
    try {
      const data = await getTableroRecepcion(fecha, soySecretaria ? null : puestoId || null);
      if (!aliveRef.current || seq !== loadSeqRef.current || ctx !== contextoRef.current) return;
      setSinAcceso(false);
      setError(null);
      setTablero(data);
    } catch (e) {
      if (!aliveRef.current || seq !== loadSeqRef.current || ctx !== contextoRef.current) return;
      if (esSinAcceso(e)) {
        // Permiso rechazado: no dejar datos ni acciones (de pago u otras) habilitados.
        accionesEnCursoRef.current = new Set();
        setSinAcceso(true);
        setTablero(null);
        setBusyId(null);
        setError('No tenés acceso al tablero de recepción con esta cuenta.');
      } else {
        setError(getSafeClinicalActionMessage(e, 'No se pudo cargar el tablero.'));
      }
    } finally {
      if (aliveRef.current && seq === loadSeqRef.current) setLoading(false);
    }
  }, [fecha, puestoId, soySecretaria, contextoKey]);

  useEffect(() => {
    if (soySecretaria) {
      void loadCobertura();
      return;
    }
    listPuestosRecepcion()
      .then((rows) => {
        if (!aliveRef.current) return;
        const activos = rows.filter((p) => p.activo);
        if (soyLab) {
          const sala = activos.filter(
            (p) =>
              p.codigo === 'sala-extraccion' ||
              (p.label_publico || p.nombre || '').toLowerCase().includes('extracci')
          );
          setPuestos(sala.length ? sala : activos);
          if (sala[0]) setPuestoId(sala[0].id);
        } else {
          setPuestos(activos);
        }
      })
      .catch(() => {
        if (aliveRef.current) setPuestos([]);
      });
  }, [soyLab, soySecretaria, loadCobertura]);

  useEffect(() => {
    setLoading(true);
    void load();
    const id = window.setInterval(() => void load(), 15000);
    const onFoco = () => {
      if (document.visibilityState === 'hidden') return;
      void load();
    };
    window.addEventListener('focus', onFoco);
    document.addEventListener('visibilitychange', onFoco);
    return () => {
      window.clearInterval(id);
      window.removeEventListener('focus', onFoco);
      document.removeEventListener('visibilitychange', onFoco);
    };
  }, [load]);

  /** Bloqueo sincrónico de doble clic (el estado `busyId` no alcanza entre clics seguidos). */
  const conBloqueo = async (clave: string, fn: () => Promise<void>) => {
    const enCurso = accionesEnCursoRef.current;
    if (enCurso.has(clave)) return;
    enCurso.add(clave);
    try {
      await fn();
    } finally {
      enCurso.delete(clave);
    }
  };

  const puestoActual = useMemo(
    () => puestos.find((p) => p.id === (covPuestoId || puestoId)) || null,
    [puestos, puestoId, covPuestoId]
  );

  const tieneCobertura = Boolean(coberturaPayload?.cobertura);
  const tiposCoberturaLabel = (coberturaPayload?.cobertura?.tipos || [])
    .map((t) => TIPO_CHIP_COBERTURA.find((x) => x.value === t)?.label || t)
    .join(' ');

  const guardarCobertura = async () => {
    const opciones = coberturaPayload?.puestos_disponibles || puestos;
    if (!covPuestoId || !opciones.some((p) => p.id === covPuestoId) || covTipos.length === 0) {
      setError('Elegí puesto y al menos un tipo (T/S/E/P) para tu cobertura de hoy.');
      return;
    }
    setSavingCobertura(true);
    setError(null);
    try {
      await putCoberturaHoy({ puesto: Number(covPuestoId), tipos: covTipos });
      if (!aliveRef.current) return;
      await loadCobertura();
      await load();
    } catch (e) {
      if (aliveRef.current) {
        setError(getSafeClinicalActionMessage(e, 'No se pudo guardar la cobertura.'));
      }
    } finally {
      if (aliveRef.current) setSavingCobertura(false);
    }
  };

  const toggleTipoCobertura = (tipo: string) => {
    setCovTipos((prev) =>
      prev.includes(tipo) ? prev.filter((t) => t !== tipo) : [...prev, tipo]
    );
  };

  /**
   * Registrar llegada (circuito normal) o, si el servidor marcó el turno como pagado online,
   * un solo pedido checkin-turno con pasar_a_medico (llegada + pase a cola médico).
   * Sin puesto sugerido (sede sin puesto propio ni común) no se elige uno automáticamente:
   * el servidor resuelve dentro de la sede del turno o responde un error que se explica.
   */
  const onCheckin = (t: TurnoPendienteCheckin, pasarAMedicoPedido = false) =>
    conBloqueo(`t-${t.turno_id}`, async () => {
      const ctx = contextoRef.current;
      // Revalidado al ejecutar: autorización explícita + campo del servidor.
      const pasarAMedico = pasarAMedicoPedido && esPagadoOnline(t);
      setBusyId(`t-${t.turno_id}`);
      let fallo: unknown = null;
      try {
        // El puesto sugerido es el de la sede del TURNO (calculado por el servidor); nunca
        // se manda el puesto elegido en la cobertura, que puede ser de otra sede.
        await checkinTurnoRecepcion(
          t.turno_id,
          t.puesto_sugerido_id ?? null,
          pasarAMedico ? { pasarAMedico: true } : undefined
        );
      } catch (e) {
        fallo = e;
      }
      if (!vigente(ctx)) return;
      // Siempre se refresca: el turno puede haber pasado a llegadas desde el celular.
      await load();
      if (!vigente(ctx)) return;
      setBusyId(null);
      if (fallo) {
        setError(
          mensajeCheckin(
            fallo,
            pasarAMedico
              ? 'No se pudo pasar a la cola del médico.'
              : 'No se pudo registrar la llegada.'
          )
        );
      }
    });

  const abrirConsulta = async (l: LlegadaRecepcion) => {
    if (!l.turno) {
      throw new Error('Esta llegada no tiene turno; no se puede abrir la consulta.');
    }
    const result = await apiService.iniciarAtencionTurno(l.turno);
    const id = result.atencion?.id;
    if (!id) throw new Error('No se obtuvo la atención clínica del turno.');
    setAtencionId(id);
    setDrawerOpen(true);
  };

  const onAccion = async (
    l: LlegadaRecepcion,
    accion:
      | 'llamar'
      | 'derivar-espera'
      | 'volver-recepcion'
      | 'en-atencion'
      | 'atendido'
      | 'no-asistio'
  ) =>
    conBloqueo(`l-${l.id}`, async () => {
      const ctx = contextoRef.current;
      setBusyId(l.id);
      try {
        if (accion === 'en-atencion' && soyMedico) {
          if (l.estado_flujo !== 'EN_ATENCION') {
            await accionLlegada(l.id, 'en-atencion');
          }
          if (!vigente(ctx)) return;
          await abrirConsulta(l);
          if (!vigente(ctx)) return;
          await load();
          return;
        }
        await accionLlegada(l.id, accion);
        if (!vigente(ctx)) return;
        await load();
      } catch (e) {
        if (!vigente(ctx)) return;
        // La fila puede haber cambiado (p. ej. ya derivada desde el celular): refrescar.
        await load();
        if (!vigente(ctx)) return;
        setError(
          getSafeClinicalActionMessage(
            e,
            accion === 'derivar-espera'
              ? 'No se pudo pasar a la cola del médico.'
              : 'No se pudo completar la acción.'
          )
        );
      } finally {
        if (vigente(ctx)) setBusyId(null);
      }
    });

  const onMover = (l: LlegadaRecepcion, nuevoPuesto: number) =>
    conBloqueo(`l-${l.id}`, async () => {
      const ctx = contextoRef.current;
      setBusyId(l.id);
      try {
        await moverPuestoLlegada(l.id, nuevoPuesto);
        if (!vigente(ctx)) return;
        await load();
      } catch (e) {
        if (vigente(ctx)) setError(getSafeClinicalActionMessage(e, 'No se pudo mover de puesto.'));
      } finally {
        if (vigente(ctx)) setBusyId(null);
      }
    });

  const llegadas = sortLlegadas(tablero?.llegadas || []);
  const pendientes = tablero?.turnos_pendientes_checkin || [];
  const enCursoAll = llegadas.filter((l) => {
    if (soyMedico) {
      // Solo tras registro de secretaría (cola clínica / llamado a consultorio).
      if (['EN_ESPERA', 'EN_ATENCION'].includes(l.estado_flujo)) return true;
      return l.estado_flujo === 'LLAMADO' && (l.zona_llamado || '') === 'MEDICO';
    }
    return ['EN_ESPERA_RECEPCION', 'EN_ESPERA', 'LLAMADO', 'EN_ATENCION'].includes(
      l.estado_flujo
    );
  });
  const enCurso =
    filtroTipo === 'TODOS'
      ? enCursoAll
      : filtroTipo === 'PROCEDIMIENTO'
        ? enCursoAll.filter((l) =>
            l.tipo_actividad === 'PROCEDIMIENTO' || l.tipo_actividad === 'CIRUGIA'
          )
        : enCursoAll.filter((l) => l.tipo_actividad === filtroTipo);
  const atendidos = llegadas.filter((l) => l.estado_flujo === 'ATENDIDO');

  const contadoresTipo = useMemo(() => {
    const keys = ['CONSULTA', 'SIN_TURNO', 'ESTUDIO', 'PROCEDIMIENTO', 'CIRUGIA', 'EXTRACCION'] as const;
    const map: Record<string, number> = {};
    for (const k of keys) map[k] = 0;
    for (const l of enCursoAll) {
      if (l.tipo_actividad && map[l.tipo_actividad] != null) map[l.tipo_actividad] += 1;
    }
    // Prefijos turnero: T≈CONSULTA con turno, S=SIN_TURNO, E, P=PROC+CIR, L
    return {
      T: map.CONSULTA || 0,
      S: map.SIN_TURNO || 0,
      E: map.ESTUDIO || 0,
      P: (map.PROCEDIMIENTO || 0) + (map.CIRUGIA || 0),
      L: map.EXTRACCION || 0,
      total: enCursoAll.length,
    };
  }, [enCursoAll]);

  const renderAccionesLlegada = (l: LlegadaRecepcion) => {
    const busy = busyId === l.id;
    if (l.estado_flujo === 'ATENDIDO') {
      return soyMedico && l.turno ? (
        <Button
          size="small"
          disabled={busy}
          onClick={() => {
            setBusyId(l.id);
            void abrirConsulta(l)
              .then(() => load())
              .catch((e) =>
                setError(getSafeClinicalActionMessage(e, 'No se pudo abrir la consulta.'))
              )
              .finally(() => setBusyId(null));
          }}
        >
          Ver consulta
        </Button>
      ) : (
        <Typography variant="caption" color="text.secondary">
          Consulta guardada
        </Typography>
      );
    }

    if (esColaDelMedico(l) && !soyMedico) {
      return (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, justifyContent: 'flex-end' }}>
          <Typography variant="caption" color="text.secondary" sx={{ maxWidth: 160 }}>
            En cola del médico (ya no se llama desde recepción)
          </Typography>
          {soySecretaria && l.estado_flujo === 'EN_ESPERA' && (
            <Button
              size="small"
              variant="outlined"
              disabled={busy}
              onClick={() => void onAccion(l, 'volver-recepcion')}
            >
              Volver a recepción
            </Button>
          )}
          <Button
            size="small"
            color="error"
            disabled={busy}
            onClick={() => void onAccion(l, 'no-asistio')}
          >
            No asistió
          </Button>
        </Box>
      );
    }

    const secretariaPuedeCheckinMedico =
      soySecretaria &&
      Boolean(l.turno) &&
      !esColaDelMedico(l) &&
      ['EN_ESPERA_RECEPCION', 'LLAMADO'].includes(l.estado_flujo);
    // M08: llegada de consulta pagada online (según el servidor) → pase directo en un clic,
    // sin depender de deducir el rol en el cliente. El servidor revalida rol, sede y estado.
    const pagadoApto =
      esPagadoOnline(l) &&
      Boolean(l.turno) &&
      !esColaDelMedico(l) &&
      ['EN_ESPERA_RECEPCION', 'LLAMADO'].includes(l.estado_flujo);

    return (
      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, justifyContent: 'flex-end' }}>
        {(secretariaPuedeCheckinMedico || pagadoApto) && (
          <Button
            size="small"
            variant="contained"
            color="success"
            disabled={busy}
            aria-label={
              pagadoApto
                ? `A cola médico (particular pagado online) — ${l.paciente_nombre || 'paciente'}`
                : undefined
            }
            onClick={() => void onAccion(l, 'derivar-espera')}
          >
            A cola médico
          </Button>
        )}
        {((soyMedico &&
          (l.estado_flujo === 'EN_ESPERA' ||
            (l.estado_flujo === 'LLAMADO' && (l.zona_llamado || '') === 'MEDICO'))) ||
          (soyLab &&
            ['EN_ESPERA_RECEPCION', 'EN_ESPERA', 'LLAMADO'].includes(l.estado_flujo)) ||
          (soySecretaria &&
            l.tipo_actividad !== 'EXTRACCION' &&
            ['EN_ESPERA_RECEPCION', 'LLAMADO'].includes(l.estado_flujo) &&
            !esColaDelMedico(l))) && (
          <Button
            size="small"
            variant="contained"
            color="primary"
            disabled={busy}
            onClick={() => void onAccion(l, 'llamar')}
          >
            {l.estado_flujo === 'LLAMADO' ? 'Rellamar ventanilla' : 'Llamar ventanilla'}
          </Button>
        )}
        {soyMedico && (l.estado_flujo === 'LLAMADO' || l.estado_flujo === 'EN_ATENCION') && (
          <Button
            size="small"
            variant="contained"
            disabled={busy}
            onClick={() => void onAccion(l, 'en-atencion')}
          >
            {l.estado_flujo === 'EN_ATENCION' ? 'Abrir consulta' : 'En atención'}
          </Button>
        )}
        {((soyMedico && ['LLAMADO', 'EN_ATENCION'].includes(l.estado_flujo)) ||
          (soyLab && ['LLAMADO', 'EN_ATENCION'].includes(l.estado_flujo))) && (
          <Button
            size="small"
            color="success"
            disabled={busy}
            onClick={() => void onAccion(l, 'atendido')}
          >
            Atendido
          </Button>
        )}
        <Button
          size="small"
          color="error"
          disabled={busy}
          onClick={() => void onAccion(l, 'no-asistio')}
        >
          No asistió
        </Button>
      </Box>
    );
  };

  const renderTablaEnCurso = (rows: LlegadaRecepcion[]) => (
    <TableContainer component={Paper} sx={{ mb: 3 }}>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>#</TableCell>
            <TableCell>Paciente</TableCell>
            <TableCell>Tipo</TableCell>
            <TableCell>Horario</TableCell>
            <TableCell>Médico / destino</TableCell>
            <TableCell>Estado</TableCell>
            {!soyMedico && <TableCell>Puesto</TableCell>}
            <TableCell align="right">Acciones</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.length === 0 ? (
            <TableRow>
              <TableCell colSpan={soyMedico ? 7 : 8}>
                <Typography color="text.secondary">Nadie en esta sección todavía.</Typography>
              </TableCell>
            </TableRow>
          ) : (
            rows.map((l) => {
              const pr = l.prioridad;
              const chipCfg = PRIORIDAD_CHIP[pr?.codigo || 'SIN_TURNO'] || PRIORIDAD_CHIP.SIN_TURNO;
              return (
                <TableRow
                  key={l.id}
                  hover
                  selected={l.estado_flujo === 'LLAMADO' || pr?.es_prioridad === true}
                >
                  <TableCell>
                    <Typography fontWeight={800} letterSpacing={0.5}>
                      {l.codigo_llamado || (l.numero_orden_dia != null ? `#${l.numero_orden_dia}` : '—')}
                    </Typography>
                  </TableCell>
                  <TableCell>
                    <Typography fontWeight={600}>{l.paciente_nombre}</Typography>
                    <Typography variant="caption" color="text.secondary">
                      DNI {l.paciente_dni || '—'}
                    </Typography>
                    {esPagadoOnline(l) && <DistintivoPagoOnline texto={textoDistintivo(l)} />}
                  </TableCell>
                  <TableCell>
                    <Chip size="small" label={TIPO_LABEL[l.tipo_actividad] || l.tipo_actividad} />
                  </TableCell>
                  <TableCell>
                    <Chip
                      size="small"
                      color={chipCfg.color}
                      label={pr ? chipCfg.label(pr) : 'Sin turno'}
                      sx={pr?.es_prioridad ? { fontWeight: 700 } : undefined}
                    />
                  </TableCell>
                  <TableCell>
                    {l.medico_nombre || '—'}
                    {(l.destino || l.destino_label) && (
                      <Typography variant="caption" display="block" color="text.secondary">
                        → {l.destino || l.destino_label}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    <Chip
                      size="small"
                      color={ESTADO_COLOR[l.estado_flujo] || 'default'}
                      label={l.estado_flujo.replace(/_/g, ' ')}
                    />
                  </TableCell>
                  {!soyMedico && (
                    <TableCell>
                      <Select
                        size="small"
                        value={String(l.puesto)}
                        disabled={
                          sinAcceso || busyId === l.id || l.estado_flujo === 'ATENDIDO'
                        }
                        onChange={(e) => {
                          const nuevo = Number(e.target.value);
                          if (nuevo && nuevo !== l.puesto) void onMover(l, nuevo);
                        }}
                        inputProps={{
                          'aria-label': `Puesto de ${l.paciente_nombre || 'la llegada'}`,
                        }}
                        sx={{ minWidth: 140 }}
                      >
                        {/* El puesto actual puede no estar entre los disponibles (otra sede,
                            inactivo o lista vacía): se muestra igual, sin poder elegirlo. */}
                        {!puestos.some((p) => p.id === l.puesto) && (
                          <MenuItem value={String(l.puesto)} disabled>
                            {l.puesto_label || l.puesto_nombre || 'Puesto actual'}
                          </MenuItem>
                        )}
                        {puestos.map((p) => (
                          <MenuItem key={p.id} value={String(p.id)}>
                            {p.nombre}
                          </MenuItem>
                        ))}
                      </Select>
                    </TableCell>
                  )}
                  <TableCell align="right">
                    {puedeCaja && l.turno ? (
                      <Box sx={{ mb: 0.5 }}>{botonCaja(l.turno, l.paciente_nombre || 'paciente')}</Box>
                    ) : null}
                    {renderAccionesLlegada(l)}
                  </TableCell>
                </TableRow>
              );
            })
          )}
        </TableBody>
      </Table>
    </TableContainer>
  );

  return (
    <Box data-demo="page-recepcion-tablero">
      <PageHeader
        titulo={
          soyMedico
            ? 'Recepción — mis pacientes de hoy'
            : soyLab
              ? 'Laboratorio — cola de extracciones (L)'
              : 'Recepción — tablero del día'
        }
        contexto={
          soyLab ? (
            <Box component="span" sx={{ fontWeight: 600 }}>
              Puesto: Sala de extracción
            </Box>
          ) : undefined
        }
        acciones={
          <Box sx={{ display: 'flex', gap: 1 }}>
            {puedeCaja && (
              <Button variant="outlined" onClick={() => setVerGarantias(true)}>
                Garantías pendientes
              </Button>
            )}
            <Button variant="outlined" onClick={() => void load()} disabled={loading}>
              Actualizar
            </Button>
          </Box>
        }
      />

      {soySecretaria && !sinAcceso && (
        <Paper variant="outlined" sx={sectionSx}>
          <Typography variant="subtitle2" sx={{ mb: 1, fontWeight: 700 }}>
            Hoy estoy en
            {tieneCobertura && puestoActual
              ? `: ${puestoActual.label_publico || puestoActual.nombre} · Atiendo: ${tiposCoberturaLabel || '—'}`
              : '…'}
          </Typography>
          {!tieneCobertura && (
            <Alert severity="info" sx={{ mb: 1.5 }}>
              Sin cobertura guardada: podés llamar igual (usa el puesto actual). Guardala para
              filtrar la cola por tipos y fijar tu ventanilla.
            </Alert>
          )}
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2, alignItems: 'center' }}>
            <FormControl size="small" sx={{ minWidth: 200 }}>
              <InputLabel>Puesto</InputLabel>
              <Select
                label="Puesto"
                // Un puesto que ya no está entre los disponibles no queda seleccionado.
                value={
                  covPuestoId !== '' &&
                  (coberturaPayload?.puestos_disponibles || puestos).some((p) => p.id === covPuestoId)
                    ? String(covPuestoId)
                    : ''
                }
                onChange={(e) =>
                  setCovPuestoId(e.target.value === '' ? '' : Number(e.target.value))
                }
              >
                {(coberturaPayload?.puestos_disponibles || puestos).map((p) => (
                  <MenuItem key={p.id} value={String(p.id)}>
                    {p.label_publico || p.nombre}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <FormGroup row>
              {TIPO_CHIP_COBERTURA.map((t) => (
                <FormControlLabel
                  key={t.value}
                  control={
                    <Checkbox
                      size="small"
                      checked={covTipos.includes(t.value)}
                      onChange={() => toggleTipoCobertura(t.value)}
                    />
                  }
                  label={t.label}
                />
              ))}
            </FormGroup>
            <Button
              variant="contained"
              size="small"
              disabled={savingCobertura}
              onClick={() => void guardarCobertura()}
            >
              Guardar cobertura
            </Button>
          </Box>
        </Paper>
      )}

      <Alert severity="info" sx={{ mb: 2 }}>
        {soyMedico ? (
          <>
            Pacientes ya registrados en recepción (cola médica). <strong>Llamar</strong> avisa en la
            app y en la TV; <strong>En atención</strong> inicia la consulta (o el paciente toca «Ya
            voy»).
          </>
        ) : soyLab ? (
          <>
            Cola <strong>L</strong> → destino fijo <strong>Sala de extracción</strong>.{' '}
            <strong>Llamar</strong> avisa al paciente en la TV; no pasa por secretaría ni por el
            médico.
          </>
        ) : (
          <>
            El paciente se anuncia por QR o app («en sala» = espera en recepción).{' '}
            <strong>Llamar ventanilla</strong> lo llama a tu puesto (no requiere cobertura).{' '}
            <strong>A cola médico</strong> es el check-in administrativo y recién ahí el médico
            puede llamarlo al consultorio. Si lo mandaste antes de tiempo, usá{' '}
            <strong>Volver a recepción</strong>.
          </>
        )}
      </Alert>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}

      {!soyMedico && (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mb: 2, alignItems: 'center' }}>
          <Typography variant="body2" color="text.secondary" sx={{ mr: 0.5 }}>
            En espera:
          </Typography>
          {(
            [
              { key: 'TODOS', label: `Todos (${contadoresTipo.total})` },
              { key: 'CONSULTA', label: `T ${contadoresTipo.T}` },
              { key: 'SIN_TURNO', label: `S ${contadoresTipo.S}` },
              { key: 'ESTUDIO', label: `E ${contadoresTipo.E}` },
              { key: 'PROCEDIMIENTO', label: `P ${contadoresTipo.P}` },
              { key: 'EXTRACCION', label: `L ${contadoresTipo.L}` },
            ] as const
          )
            .filter((c) => {
              if (soyLab) return c.key === 'TODOS' || c.key === 'EXTRACCION';
              if (soySecretaria) {
                if (c.key === 'EXTRACCION') return false;
                if (c.key === 'TODOS') return true;
                const tipos = coberturaPayload?.cobertura?.tipos || [];
                if (!tipos.length) return true;
                if (c.key === 'PROCEDIMIENTO') {
                  return tipos.includes('PROCEDIMIENTO') || tipos.includes('CIRUGIA');
                }
                return tipos.includes(c.key);
              }
              return true;
            })
            .map((c) => (
              <Chip
                key={c.key}
                size="small"
                label={c.label}
                color={filtroTipo === c.key ? 'primary' : 'default'}
                variant={filtroTipo === c.key ? 'filled' : 'outlined'}
                onClick={() => setFiltroTipo(c.key)}
                sx={{ fontWeight: 700 }}
              />
            ))}
        </Box>
      )}

      {sinAcceso ? null : loading && !tablero ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress />
        </Box>
      ) : (
        <>
          {/* Extracciones (L): walk-in / orden de llegada — sin turnos de agenda. */}
          {!soyLab && (
            <>
              <Typography variant="subtitle1" sx={{ mb: 1, fontWeight: 600 }}>
                1. Turnos de hoy sin registro en recepción ({pendientes.length})
              </Typography>
              <TableContainer component={Paper} sx={{ mb: 3 }}>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Hora</TableCell>
                      <TableCell>Paciente</TableCell>
                      <TableCell>Tipo</TableCell>
                      <TableCell>Médico / recurso</TableCell>
                      <TableCell>Puesto sugerido</TableCell>
                      <TableCell align="right">Acción</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {pendientes.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={6}>
                          <Typography color="text.secondary">
                            No hay turnos pendientes de registro.
                          </Typography>
                        </TableCell>
                      </TableRow>
                    ) : (
                      pendientes.map((t) => (
                        <TableRow key={t.turno_id} hover>
                          <TableCell>
                            {formatHoraDisplay(new Date(t.inicio))}
                          </TableCell>
                          <TableCell>
                            <Typography fontWeight={600}>{t.paciente_nombre}</Typography>
                            <Typography variant="caption">DNI {t.paciente_dni || '—'}</Typography>
                            {esPagadoOnline(t) && (
                              <Box>
                                <DistintivoPagoOnline texto={textoDistintivo(t)} />
                              </Box>
                            )}
                          </TableCell>
                          <TableCell>
                            <Chip
                              size="small"
                              label={TIPO_LABEL[t.tipo_actividad] || t.tipo_actividad}
                            />
                          </TableCell>
                          <TableCell>
                            {t.medico_nombre || '—'}
                            {t.recurso_nombre && (
                              <Typography variant="caption" display="block">
                                {t.recurso_nombre}
                              </Typography>
                            )}
                          </TableCell>
                          <TableCell>
                            {t.puesto_sugerido_id ? (
                              t.puesto_sugerido_label
                            ) : (
                              <Typography variant="caption" color="text.secondary">
                                Sin puesto para esta sede
                              </Typography>
                            )}
                          </TableCell>
                          <TableCell align="right">
                            {puedeCaja && (
                              <Box component="span" sx={{ mr: 0.5 }}>
                                {botonCaja(t.turno_id, t.paciente_nombre)}
                              </Box>
                            )}
                            {soyMedico ? (
                              <Typography variant="caption" color="text.secondary">
                                Esperando registro de recepción
                              </Typography>
                            ) : esPagadoOnline(t) ? (
                              <Button
                                size="small"
                                variant="contained"
                                color="success"
                                disabled={busyId === `t-${t.turno_id}`}
                                aria-label={`A cola médico (particular pagado online) — ${t.paciente_nombre}`}
                                onClick={() => void onCheckin(t, true)}
                              >
                                A cola médico
                              </Button>
                            ) : (
                              <Button
                                size="small"
                                variant="contained"
                                disabled={busyId === `t-${t.turno_id}`}
                                onClick={() => void onCheckin(t)}
                              >
                                Registrar llegada
                              </Button>
                            )}
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            </>
          )}

          <Typography variant="subtitle1" sx={{ mb: 1, fontWeight: 600 }}>
            {soyLab ? '1' : '2'}. En recepción / en curso ({enCurso.length})
          </Typography>
          {renderTablaEnCurso(enCurso)}

          <Typography variant="subtitle1" sx={{ mb: 1, fontWeight: 600 }}>
            {soyLab ? '2' : '3'}. Atendidos — consulta guardada ({atendidos.length})
          </Typography>
          {renderTablaEnCurso(atendidos)}
        </>
      )}

      {puedeCaja && cajaTurno && (
        <CajaTurnoDialog
          turnoId={cajaTurno.id}
          paciente={cajaTurno.paciente}
          onClose={() => setCajaTurno(null)}
        />
      )}
      {puedeCaja && verGarantias && (
        <GarantiasPendientesDialog onClose={() => setVerGarantias(false)} />
      )}

      <AtencionDetailDrawer
        atencionId={atencionId}
        open={drawerOpen}
        onClose={() => {
          setDrawerOpen(false);
          setAtencionId(null);
          void load();
        }}
        currentUser={currentUser}
        forceEdit
        initialTab="detalle"
        onIntervencionSaved={async () => {
          await load();
        }}
      />
    </Box>
  );
};

export default RecepcionTablero;
