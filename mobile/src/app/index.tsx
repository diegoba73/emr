import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, AppState, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { useSession } from '../lib/session';
import { allPages, api, capturarVigenciaSesion } from '../lib/api';
import { AnuncioRecepcion, RecepcionHoy, Turno } from '../lib/types';
import AnnouncementsBanner from '../components/AnnouncementsBanner';
import {
  Action,
  Card,
  colors,
  ErrorText,
  Loading,
  Notice,
  Page,
  Pill,
  SectionLabel,
  Small,
  Tile,
  TileGrid,
} from '../components/ui';
import { formatHoraDisplay } from '../utils/dateFieldFormat';
import { estadoTurno, fechaLarga, modalidadLabel } from '../lib/turnoEstado';
import { decisionReservaConsulta } from '../lib/turnoReserva';
import {
  type CargaLlegada,
  type CitaLlegada,
  citasParaAvisoLlegada,
  claveLlegada,
  crearAvisoLlegada,
  crearResultadoLlegada,
  desfaseRecepcion,
  emergenteVigente,
  instantesLlegada,
  pagoDeTurno,
  prefijoSesionLlegada,
  puedeAnunciarse,
  type ResultadoLlegada,
  resultadoLlegadaVisible,
  textoLlegada,
  textoRespuestaAnuncio,
  type TokenLlegada,
  turnoParaEnvioLlegada,
} from '../lib/estoyEnSala';
import { solicitarLlamado, suscribirLlamado } from '../lib/llamadoPoll';
import AnuncioSalaLlegada from '../components/AnuncioSalaLlegada';
import { turnoMananaSinRespuesta } from '../lib/turnoManana';
import {
  anuncioDeTurno,
  consultaCerrada,
  consultaEnAtencion,
  estadoVisible,
  turnoVigente,
} from '../lib/turnoPaciente';
import { revisionTurnos, useRefrescoPorInstantes } from '../lib/turnoVivo';
import { puedeConfigurarConsultas } from '../lib/turnoConfiguracion';
import { useLiveRefresh } from '../lib/useLiveRefresh';
import type { AnnouncementAudience } from '../lib/announcements';
import { claveContexto } from '../lib/reservaCbu';
import { hayAlertaLlamadoActiva } from '../lib/notifications';
import {
  accionTarjetaAviso,
  type BotonPanel,
  type CandidatoAviso,
  candidatoVigente,
  crearCoalescedor,
  crearCoordinadorAvisos,
  crearPanelAsistencia,
  desfaseAvisos,
  horaBA,
  instantesRefresco,
  type PanelAsistencia,
  puedeReagendarDesdeAviso,
  type RespuestaAsistencia,
  respuestasDisponibles,
  textoConfirmarLiberacion,
  textoRespuestaOk,
  tituloAviso,
} from '../lib/avisoAsistencia';
import AvisoTurnoRespuesta, { enviarRespuestaAsistencia } from '../components/AvisoTurnoRespuesta';
import AnuncioSalaAsistencia from '../components/AnuncioSalaAsistencia';

/** Panel de asistencia visible: guarda con la que se abrió, candidato y acción de cada botón. */
type RegistroPanel = {
  id: number;
  sigueVigente: () => boolean;
  candidato: CandidatoAviso | null;
  acciones: Record<string, () => void>;
};

/**
 * TURNOS-M07c: emergentes de asistencia de a uno, sin repetir por clínica/usuario/
 * sesión/turno/horario (en memoria; nada se guarda en el celular).
 */
const coordinador = crearCoordinadorAvisos();
/**
 * TURNOS-M08d: emergente de llegada («Estoy en sala»), de a una cita y sin insistir. Ligado a
 * la sesión efectiva (contexto + identidad de la sesión de la API); solo se sincroniza y
 * evalúa desde efectos o acciones, nunca durante el render.
 */
const llegadas = crearAvisoLlegada();

/**
 * Identidad opaca de la sesión de la API: el mismo objeto mientras siga vigente; uno nuevo
 * tras logout/login (aunque sea la misma cuenta y clínica); null sin sesión.
 */
let sesionApiActual: { vigente: () => boolean } | null = null;
function identidadSesionApi(): { vigente: () => boolean } | null {
  if (sesionApiActual?.vigente()) return sesionApiActual;
  const vigente = capturarVigenciaSesion();
  sesionApiActual = vigente() ? { vigente } : null;
  return sesionApiActual;
}

/** Turnos vigentes: futuros activos o consulta en atención (aunque haya pasado el horario). */
function countTurnosPendientes(turnos: Turno[], nowMs: number): number {
  return turnos.filter((t) => {
    if (turnoVigente(t, nowMs)) return true;
    const e = estadoVisible(t);
    if (e === 'CANCELADO' || e === 'REALIZADO' || e === 'NO_ASISTIO') return false;
    return (
      new Date(t.fecha_hora_inicio).getTime() > nowMs && Boolean(t.requiere_aceptacion_paciente)
    );
  }).length;
}

function saludo(): string {
  const h = new Date().getHours();
  if (h < 12) return 'Buen día';
  if (h < 20) return 'Buenas tardes';
  return 'Buenas noches';
}

/** Qué tiene que hacer el paciente con su próximo turno, en una línea. */
function proximaAccion(
  t: Turno,
  nowMs: number,
  llegada: string | null,
  ahoraServidorMs: number
): string {
  if (consultaEnAtencion(t)) return 'Secretaría ya te pasó con el profesional: tu consulta está en curso.';
  // M08d: mismo texto de llegada que Mis turnos, detalle y Mis estudios.
  if (llegada) return llegada;
  // Presencial o pagado por app (M07a): textos propios, sin «Falta confirmar».
  const aviso = accionTarjetaAviso(t, ahoraServidorMs);
  if (aviso) return aviso.texto;
  if (t.requiere_aceptacion_paciente) return 'Secretaría propuso un nuevo horario: aceptalo o rechazalo.';
  if (t.estado === 'RESERVADO') return 'Falta confirmar el turno.';
  if (t.estado === 'CONFIRMADO' && !t.asistencia_confirmada_en) return 'Avisanos si vas a asistir.';
  if (new Date(t.fecha_hora_inicio).getTime() - nowMs < 24 * 3600 * 1000) return 'Te esperamos. Llegá unos minutos antes.';
  return 'Todo listo. Te vamos a recordar el turno.';
}

export default function Home() {
  const { user, clinic } = useSession();
  const esPaciente = user?.rol === 'paciente';
  const puedeTurnos = Boolean(user?.puede_turnos ?? (user?.rol === 'paciente' || user?.rol === 'medico'));
  const puedeEstudios = user?.rol === 'paciente' || user?.rol === 'medico';
  // Alta de turnos nuevos según el modo de /me/ (no afecta ver, confirmar ni reprogramar).
  const decisionReserva = decisionReservaConsulta(user);
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [loadingHome, setLoadingHome] = useState(Boolean(esPaciente || puedeTurnos));
  const [error, setError] = useState('');
  const [recepcionHoy, setRecepcionHoy] = useState<RecepcionHoy | null>(null);
  // M08d: desfase servidor − teléfono de /recepcion/hoy/ (`servidor_ahora`); 0 en servidores viejos.
  const [desfaseRecep, setDesfaseRecep] = useState(0);
  // Resultado del último anuncio, en la pantalla, ligado al turno exacto, la sesión y el
  // día argentino: se oculta al pasar a atención, terminar, cambiar de sesión o de día.
  const [avisoLlegada, setAvisoLlegada] = useState<ResultadoLlegada | null>(null);
  const desfaseRecepRef = useRef(0);
  // Última carga COMPLETA de /turnos/ + /recepcion/hoy/ (null si una de las dos falló: no se
  // reutilizan datos viejos). Lleva el número de sesión efectiva con el que empezó.
  const [cargaLlegada, setCargaLlegada] = useState<CargaLlegada | null>(null);
  const cargaRef = useRef<CargaLlegada | null>(null);
  const cargaGenRef = useRef(0);
  const primeraSincroniaRef = useRef(true);
  // Prioridad de emergentes: llamado vigente > aviso de asistencia (M07) > llegada.
  const [llamadoVisible, setLlamadoVisible] = useState(false);
  const llamadoVisibleRef = useRef(false);
  const llamadoEpocaRef = useRef(0);
  // Contexto del aviso de asistencia abierto (null = ninguno).
  const [asistenciaCtx, setAsistenciaCtx] = useState<string | null>(null);
  // La llegada espera a que se decida el aviso de asistencia de ese refresco (sin parpadeo).
  const [asistenciaDecidida, setAsistenciaDecidida] = useState(false);
  // Citas cerradas desde el emergente («Ahora no» o enviadas): no se reabren en esta sesión.
  const [llegadasCerradas, setLlegadasCerradas] = useState<string[]>([]);
  // Turnos anunciados con éxito en esta sesión (contexto|turno|inicio): su acción no vuelve.
  const [anunciadosOk, setAnunciadosOk] = useState<string[]>([]);
  const [busyAnuncio, setBusyAnuncio] = useState(false);
  const anunciandoRef = useRef(false);
  const [now, setNow] = useState(() => Date.now());
  // TURNOS-M07c: desfase servidor − teléfono (`hora_referencia`); 0 sin avisos.
  const [desfase, setDesfase] = useState(0);
  const desfaseRef = useRef(0);
  const ahoraSrv = now + desfase;
  // «Mis pagos» con piloto activo o reservas propias aunque el piloto esté apagado.
  const [tieneReservasCbu, setTieneReservasCbu] = useState(false);
  const [busyRespuesta, setBusyRespuesta] = useState(false);
  const rol = user?.rol;
  const contexto = esPaciente ? claveContexto(clinic?.code, user) : '';
  const enfocadaRef = useRef(false);
  const ultimaListaRef = useRef<Turno[]>([]);

  /**
   * Fija la sesión efectiva de la llegada (contexto + identidad de la sesión de la API). Si
   * cambió (otra cuenta, rol o clínica, o logout/login con la misma), el coordinador olvida
   * el aviso visible, los descartes y el envío en vuelo, y se suelta la última carga. Los
   * anunciados, cerrados y el resultado llevan el número de sesión en su clave: los de la
   * sesión anterior no coinciden con la nueva (nada de A llega a B ni queda al volver a A).
   */
  const sincronizarSesionLlegada = useCallback((): boolean => {
    const antes = llegadas.sesion();
    const cambio = llegadas.sincronizar(contexto, identidadSesionApi()) !== antes;
    if (cambio) cargaRef.current = null;
    return cambio;
  }, [contexto]);

  // M08d: aviso de asistencia controlado por React (sin Alert nativo): cede al llamado.
  const [panelCtl] = useState(() => crearPanelAsistencia());
  const [panel, setPanel] = useState<PanelAsistencia | null>(null);
  const registroPanelRef = useRef<RegistroPanel | null>(null);
  /**
   * Cambio de sesión: nada del aviso de asistencia anterior queda visible ni actúa. Solo se
   * limpia el controlador (sin setState en el efecto); el render muestra el panel únicamente
   * si sigue siendo el actual del controlador.
   */
  const limpiarPanel = useCallback(() => {
    const previo = panelCtl.actual();
    if (previo?.clave) coordinador.olvidar(previo.clave);
    panelCtl.limpiar();
    registroPanelRef.current = null;
  }, [panelCtl]);

  const audience: AnnouncementAudience = useMemo(() => {
    if (user?.rol === 'paciente') return 'paciente';
    if (user?.rol === 'medico' || user?.rol === 'bioquimico' || user?.rol === 'secretaria') return 'staff';
    return 'all';
  }, [user?.rol]);

  const silentRef = useRef(false);
  const cargar = useCallback(async (): Promise<Turno[]> => {
    let cargados: Turno[] = [];
    const silent = silentRef.current;
    // Respuestas de otra sesión (logout, cambio de usuario) o de una carga anterior que
    // llega tarde no pisan el estado actual.
    const vigenteSesion = capturarVigenciaSesion();
    const gen = ++cargaGenRef.current;
    const sesion = llegadas.sesion();
    const vigente = () => vigenteSesion() && gen === cargaGenRef.current;
    const iniciadaMs = Date.now();
    setNow(iniciadaMs);
    if (!silent) {
      setError('');
      setLoadingHome(true);
    }
    const res: {
      lista: Turno[] | null;
      recepcion: RecepcionHoy | null;
      recepcionOk: boolean;
      desfaseR: number;
    } = { lista: null, recepcion: null, recepcionOk: rol !== 'paciente', desfaseR: 0 };
    let fallo: unknown = null;
    const tasks: Promise<void>[] = [];
    if (puedeTurnos) {
      tasks.push(
        allPages<Turno>('/turnos/').then((l) => {
          res.lista = l;
        })
      );
    }
    if (rol === 'paciente') {
      tasks.push(
        api<RecepcionHoy>('/recepcion/hoy/').then((r) => {
          res.recepcion = r;
          res.desfaseR = desfaseRecepcion(r, Date.now());
          res.recepcionOk = true;
        })
      );
    }
    // Cada consulta se espera por separado: el fallo de una no deja la otra a medias.
    for (const r of await Promise.allSettled(tasks)) {
      if (r.status === 'rejected' && !fallo) fallo = r.reason;
    }
    const { recepcion, recepcionOk, desfaseR } = res;
    const listaOk = res.lista;
    try {
      if (!vigente()) return cargados;
      if (listaOk) {
        cargados = listaOk;
        const d = desfaseAvisos(listaOk, Date.now());
        desfaseRef.current = d;
        ultimaListaRef.current = listaOk;
        setDesfase(d);
        setTurnos(listaOk);
      } else if (!puedeTurnos) {
        ultimaListaRef.current = [];
        setTurnos([]);
      }
      if (rol !== 'paciente') {
        desfaseRecepRef.current = 0;
        setRecepcionHoy(null);
        setDesfaseRecep(0);
      } else if (recepcionOk) {
        desfaseRecepRef.current = desfaseR;
        setDesfaseRecep(desfaseR);
        setRecepcionHoy(recepcion);
      }
      // El emergente solo usa una carga en la que respondieron las dos consultas.
      const ok = !fallo && recepcionOk && (!puedeTurnos || listaOk !== null);
      const carga: CargaLlegada = {
        gen,
        sesion,
        ok,
        iniciadaMs,
        turnos: listaOk ?? [],
        recepcion: ok ? recepcion : null,
        desfaseMs: ok ? desfaseR : 0,
      };
      cargaRef.current = carga;
      setCargaLlegada(ok ? carga : null);
      if (fallo) setError(fallo instanceof Error ? fallo.message : 'No se pudo actualizar el inicio.');
    } finally {
      if (gen === cargaGenRef.current) {
        setNow(Date.now());
        setLoadingHome(false);
      }
    }
    return cargados;
  }, [puedeTurnos, rol]);
  // Un refresco a la vez (foco, segundo plano, revisión, instantes): sin superponer pedidos.
  const [coalescer] = useState(() => crearCoalescedor<Turno[]>());
  const refreshHome = useCallback(
    (opts?: { silent?: boolean }): Promise<Turno[]> => {
      silentRef.current = Boolean(opts?.silent);
      return coalescer(cargar);
    },
    [coalescer, cargar]
  );

  // Cambio de clínica, usuario o rol (o logout/login: `user` cambia de objeto aunque el
  // contexto se repita): se olvidan avisos mostrados y respuestas en vuelo y, si cambió la
  // sesión efectiva, se vuelve a cargar con la nueva (la primera carga la hace el foco).
  useEffect(() => {
    coordinador.cambiarContexto(contexto);
    const cambio = sincronizarSesionLlegada();
    if (cambio) limpiarPanel();
    const primera = primeraSincroniaRef.current;
    primeraSincroniaRef.current = false;
    if (cambio && !primera && contexto) void refreshHome({ silent: true });
  }, [contexto, user, sincronizarSesionLlegada, refreshHome, limpiarPanel]);

  const refreshReservasCbu = useCallback(async () => {
    if (rol !== 'paciente') return;
    const ctx = contexto;
    try {
      const data = await api<{ reservas?: unknown[] }>('/reservas-cbu/');
      if (ctx !== coordinador.contexto()) return;
      setTieneReservasCbu(Array.isArray(data?.reservas) && data.reservas.length > 0);
    } catch {
      // Servidores anteriores (404) o sin conexión: Inicio sin cambios.
      if (ctx === coordinador.contexto()) setTieneReservasCbu(false);
    }
  }, [rol, contexto]);

  /** Refleja en pantalla si hay un aviso de asistencia abierto (prioridad sobre la llegada). */
  const sincronizarAsistencia = useCallback(() => {
    setAsistenciaCtx(coordinador.hayActiva() ? coordinador.contexto() : null);
  }, []);

  /** Muestra un panel (reemplaza al anterior: un solo aviso a la vez). */
  const mostrarPanel = useCallback(
    (p: Omit<PanelAsistencia, 'id'>, registro: Omit<RegistroPanel, 'id'>) => {
      const visible = panelCtl.mostrar(p);
      registroPanelRef.current = { ...registro, id: visible.id };
      setPanel(visible);
    },
    [panelCtl]
  );

  /** Resultado del recorrido (respuesta ya enviada): solo informa; se oculta durante un llamado. */
  const mostrarResultado = useCallback(
    (clave: string | null, titulo: string, texto: string, alCerrar: () => void, sesionApi: () => boolean) => {
      const botones: BotonPanel[] = [{ id: 'ok', texto: 'Entendido' }];
      mostrarPanel(
        { clase: 'RESULTADO', clave, contexto: coordinador.contexto(), titulo, texto, botones, cancelar: 'ok' },
        { sigueVigente: sesionApi, candidato: null, acciones: { ok: alCerrar } }
      );
    },
    [mostrarPanel]
  );

  /**
   * Llamado validado o Inicio sin foco: se retira la pregunta o la confirmación sin enviar
   * nada y se olvida para volver a ofrecerla después con datos nuevos. El resultado queda.
   */
  const cederPanel = useCallback(() => {
    const clave = panelCtl.ceder();
    if (!panelCtl.actual()) registroPanelRef.current = null;
    if (clave) coordinador.olvidar(clave);
    setPanel(panelCtl.actual());
    sincronizarAsistencia();
  }, [panelCtl, sincronizarAsistencia]);

  /** Pregunta o confirmación caducada con los datos nuevos (horario, ventana, estado): se retira. */
  const revalidarPanel = useCallback(
    (lista: Turno[], ahoraServidorMs: number, legacy: Turno | null) => {
      const reg = registroPanelRef.current;
      const clave = panelCtl.revalidar(
        () => !reg?.candidato || candidatoVigente(reg.candidato, lista, ahoraServidorMs, legacy)
      );
      if (!clave) return;
      coordinador.olvidar(clave);
      registroPanelRef.current = null;
      setPanel(null);
      sincronizarAsistencia();
    },
    [panelCtl, sincronizarAsistencia]
  );

  /**
   * Toque de un botón del panel: actúa solo si es del panel visible, sigue la sesión y la
   * clínica con que se abrió y no llegó un llamado; si no, el panel se retira sin enviar
   * nada. El panel se consume al tocar: el doble toque y los botones previos no actúan.
   */
  const tocarPanel = useCallback(
    (panelId: number, boton: string) => {
      const reg = registroPanelRef.current;
      const visible = panelCtl.actual();
      const vigente = Boolean(reg && reg.id === panelId && reg.sigueVigente());
      const toma = panelCtl.tomar(panelId, coordinador.contexto(), vigente);
      setPanel(panelCtl.actual());
      if (!toma) return;
      registroPanelRef.current = null;
      if (toma.tipo === 'RETIRADO') {
        const clave = toma.clave ?? visible?.clave ?? null;
        if (clave) coordinador.olvidar(clave);
        sincronizarAsistencia();
        solicitarLlamado('foco');
        return;
      }
      reg?.acciones[boton]?.();
    },
    [panelCtl, sincronizarAsistencia]
  );

  /** Flujo anterior (turnos sin `aviso_asistencia`): /confirmar/ + /asistencia/. */
  const confirmarAsistenciaLegacy = useCallback(
    async (turno: Turno) => {
      let fallo = '';
      const sesionApi = capturarVigenciaSesion();
      const ctx = coordinador.contexto();
      let ok = false;
      try {
        if (turno.estado === 'RESERVADO') await api(`/turnos/${turno.id}/confirmar/`, 'POST', {});
        await api(`/turnos/${turno.id}/asistencia/`, 'POST', {});
        ok = true;
      } catch (e) {
        fallo = e instanceof Error ? e.message : 'No se pudo confirmar la asistencia.';
      }
      if (!sesionApi() || coordinador.contexto() !== ctx) return;
      if (ok) mostrarResultado(null, '¡Gracias!', 'Tu asistencia quedó confirmada.', () => undefined, sesionApi);
      await refreshHome();
      if (fallo) setError(fallo);
    },
    [refreshHome, mostrarResultado]
  );

  const preguntarRef = useRef<(lista: Turno[]) => void>(() => undefined);

  /**
   * Siguiente aviso, después de cerrar uno (varios turnos: de a uno). Al cerrarse un
   * diálogo se vuelve a consultar el llamado: si llegó mientras estaba abierto, no se pierde.
   */
  const seguir = useCallback(() => {
    solicitarLlamado('foco');
    setTimeout(() => {
      if (enfocadaRef.current) preguntarRef.current(ultimaListaRef.current);
      else sincronizarAsistencia();
    }, 400);
  }, [sincronizarAsistencia]);

  /** Un único POST por aviso; respuestas de otra sesión/clínica se descartan. */
  const responderAviso = useCallback(
    async (c: CandidatoAviso, respuesta: RespuestaAsistencia) => {
      const token = coordinador.iniciarRespuesta(c.clave);
      if (!token) return;
      const sesionApi = capturarVigenciaSesion();
      setBusyRespuesta(true);
      setError('');
      let ok: { titulo: string; texto: string } | null = null;
      let fallo = '';
      try {
        await enviarRespuestaAsistencia(c.turno, respuesta, respuesta === 'NO_ASISTIRE');
        ok = textoRespuestaOk(c.turno, respuesta);
      } catch (e) {
        fallo = e instanceof Error ? e.message : 'No se pudo registrar tu respuesta. Probá de nuevo.';
      } finally {
        coordinador.terminarRespuesta(token);
        setBusyRespuesta(false);
      }
      if (!coordinador.vigente(token)) return;
      await refreshHome({ silent: true });
      if (!coordinador.vigente(token)) return;
      if (!sesionApi()) {
        // Otra sesión de la API (salir y entrar con la misma cuenta): sin resultado viejo.
        coordinador.olvidar(c.clave);
        sincronizarAsistencia();
        return;
      }
      if (fallo) {
        setError(fallo);
        coordinador.cerrar(c.clave);
        sincronizarAsistencia();
        solicitarLlamado('foco');
        return;
      }
      const resultado = ok ?? textoRespuestaOk(c.turno, respuesta);
      // Envío ya hecho: el resultado se muestra (o, si hay un llamado, después de él).
      mostrarResultado(
        c.clave,
        resultado.titulo,
        resultado.texto,
        () => {
          coordinador.cerrar(c.clave);
          seguir();
        },
        sesionApi
      );
    },
    [refreshHome, seguir, sincronizarAsistencia, mostrarResultado]
  );

  /** Respuesta desde la tarjeta del próximo turno (sin emergente). */
  const responderDesdeTarjeta = useCallback(
    (t: Turno, respuesta: RespuestaAsistencia) => {
      if (busyRespuesta) return;
      const token = coordinador.iniciarRespuesta(`tarjeta|${t.id}`);
      if (!token) return;
      setBusyRespuesta(true);
      setError('');
      void enviarRespuestaAsistencia(t, respuesta, respuesta === 'NO_ASISTIRE')
        .then(() => {
          if (!coordinador.vigente(token)) return;
          const ok = textoRespuestaOk(t, respuesta);
          Alert.alert(ok.titulo, ok.texto);
        })
        .catch((e) => {
          if (coordinador.vigente(token)) {
            setError(e instanceof Error ? e.message : 'No se pudo registrar tu respuesta. Probá de nuevo.');
          }
        })
        .finally(() => {
          coordinador.terminarRespuesta(token);
          setBusyRespuesta(false);
          if (coordinador.vigente(token)) void refreshHome({ silent: true });
        });
    },
    [busyRespuesta, refreshHome]
  );

  const preguntar = useCallback((lista: Turno[]) => {
    const decidir = () => {
      sincronizarAsistencia();
      setAsistenciaDecidida(true);
    };
    if (!esPaciente || !enfocadaRef.current || llamadoVisibleRef.current || hayAlertaLlamadoActiva()) {
      decidir();
      return;
    }
    const ahoraTelefono = Date.now();
    const ahoraServidor = ahoraTelefono + desfaseRef.current;
    const legacy = turnoMananaSinRespuesta(lista, ahoraTelefono) ?? null;
    // Un panel abierto con datos viejos (otro horario, ventana cerrada, ya respondido) se retira.
    revalidarPanel(lista, ahoraServidor, legacy);
    const c = coordinador.siguiente(lista, ahoraServidor, legacy);
    if (!c || !coordinador.abrir(c.clave)) {
      decidir();
      return;
    }
    decidir();
    const t = c.turno;
    // M08d: aviso controlado en React. Si llega un llamado validado, Inicio lo retira (sin
    // POST) y lo vuelve a ofrecer con datos nuevos; un botón que quedó de antes no actúa.
    const epoca = llamadoEpocaRef.current;
    const ctxAbierto = coordinador.contexto();
    // Sesión de la API con la que se abrió: tras logout/login (aunque sea la misma cuenta)
    // los botones de este aviso no ejecutan nada.
    const sesionAbierta = capturarVigenciaSesion();
    const sigueVigente = () =>
      llamadoEpocaRef.current === epoca &&
      !llamadoVisibleRef.current &&
      !hayAlertaLlamadoActiva() &&
      coordinador.contexto() === ctxAbierto &&
      sesionAbierta();
    // Con los datos más nuevos el aviso sigue valiendo (mismo turno, horario y ventana).
    const vigenteConDatos = (r?: RespuestaAsistencia) => {
      const ahora = Date.now();
      const lst = ultimaListaRef.current;
      return candidatoVigente(c, lst, ahora + desfaseRef.current, turnoMananaSinRespuesta(lst, ahora) ?? null, r);
    };
    const registro = { sigueVigente: () => sigueVigente() && vigenteConDatos(), candidato: c };
    const retirar = () => {
      coordinador.olvidar(c.clave);
      sincronizarAsistencia();
      solicitarLlamado('foco');
    };
    const cerrarYSeguir = () => {
      coordinador.cerrar(c.clave);
      seguir();
    };
    const cerrarSinSeguir = () => {
      coordinador.cerrar(c.clave);
      sincronizarAsistencia();
      solicitarLlamado('foco');
    };
    const base = { clave: c.clave, contexto: ctxAbierto };
    const con = t.medico_nombre ? ` con ${t.medico_nombre}` : '';

    if (c.clase === 'LEGACY') {
      const hora = formatHoraDisplay(new Date(t.fecha_hora_inicio));
      mostrarPanel(
        {
          ...base,
          clase: 'PREGUNTA',
          titulo: 'Mañana tenés un turno',
          texto: `A las ${hora} h${con}. ¿Vas a asistir?`,
          botones: [
            { id: 'si', texto: 'Sí, voy a asistir' },
            { id: 'no', texto: 'No puedo ir', variante: 'secondary' },
            { id: 'ahora_no', texto: 'Ahora no', variante: 'ghost' },
          ],
          cancelar: 'ahora_no',
        },
        {
          ...registro,
          acciones: {
            ahora_no: cerrarYSeguir,
            no: () => {
              cerrarSinSeguir();
              mostrarResultado(
                null,
                'No puedo ir',
                'Comunicate con secretaría para liberar o cambiar el horario.',
                () => undefined,
                sesionAbierta
              );
            },
            si: () => {
              cerrarSinSeguir();
              void confirmarAsistenciaLegacy(t);
            },
          },
        }
      );
      return;
    }

    const titulo = tituloAviso(t, ahoraServidor);
    const hora = horaBA(t.fecha_hora_inicio);
    if (c.clase === 'PAGADO_APP') {
      // Solo recordatorio: nunca cancelar ni pedir confirmación de asistencia.
      const botones: BotonPanel[] = [{ id: 'ok', texto: 'Entendido' }];
      if (puedeReagendarDesdeAviso(t, ahoraServidor)) {
        botones.push({ id: 'cambiar', texto: 'Cambiar horario', variante: 'secondary' });
      }
      mostrarPanel(
        {
          ...base,
          clase: 'PREGUNTA',
          titulo,
          texto: `A las ${hora} h${con}. Tu consulta ya está abonada y confirmada: no hace falta que confirmes tu asistencia.`,
          botones,
          cancelar: 'ok',
        },
        {
          ...registro,
          acciones: {
            ok: cerrarYSeguir,
            cambiar: () => {
              const actual = ultimaListaRef.current.find((x) => x.id === t.id);
              cerrarSinSeguir();
              // El límite de reagenda pudo vencer con el aviso abierto: no se navega.
              if (actual && puedeReagendarDesdeAviso(actual, Date.now() + desfaseRef.current)) {
                router.push({ pathname: '/reservar', params: { reprogramar: String(t.id) } });
              }
            },
          },
        }
      );
      return;
    }

    // PRESENCIAL: «Sí, asistiré» / «No asistiré» (con confirmación antes de liberar).
    const confirmarLiberacion = () =>
      mostrarPanel(
        {
          ...base,
          clase: 'CONFIRMACION',
          titulo: '¿Liberar el horario?',
          texto: textoConfirmarLiberacion(t),
          botones: [
            { id: 'liberar', texto: 'Sí, liberar el horario', variante: 'danger' },
            { id: 'volver', texto: 'Volver', variante: 'ghost' },
          ],
          cancelar: 'volver',
        },
        {
          ...registro,
          acciones: {
            volver: cerrarYSeguir,
            liberar: () => (vigenteConDatos('NO_ASISTIRE') ? void responderAviso(c, 'NO_ASISTIRE') : retirar()),
          },
        }
      );
    mostrarPanel(
      {
        ...base,
        clase: 'PREGUNTA',
        titulo,
        texto: `A las ${hora} h${con}. ¿Vas a asistir? Si no podés, liberá el horario para que lo use otra persona.`,
        botones: [
          { id: 'si', texto: 'Sí, asistiré' },
          { id: 'no', texto: 'No asistiré', variante: 'secondary' },
          { id: 'ahora_no', texto: 'Ahora no', variante: 'ghost' },
        ],
        cancelar: 'ahora_no',
      },
      {
        ...registro,
        acciones: {
          ahora_no: cerrarYSeguir,
          no: () => (vigenteConDatos('NO_ASISTIRE') ? confirmarLiberacion() : retirar()),
          si: () => (vigenteConDatos('ASISTIRE') ? void responderAviso(c, 'ASISTIRE') : retirar()),
        },
      }
    );
  }, [
    esPaciente,
    seguir,
    responderAviso,
    confirmarAsistenciaLegacy,
    sincronizarAsistencia,
    revalidarPanel,
    mostrarPanel,
    mostrarResultado,
  ]);
  useEffect(() => {
    preguntarRef.current = preguntar;
  }, [preguntar]);

  const [enFoco, setEnFoco] = useState(false);
  const actualizarYPreguntar = useCallback(() => {
    void refreshHome().then((lista) => {
      if (enfocadaRef.current && esPaciente) preguntarRef.current(lista);
      else setAsistenciaDecidida(true);
    });
  }, [refreshHome, esPaciente]);

  const cederPanelRef = useRef(cederPanel);
  const actualizarYPreguntarRef = useRef(actualizarYPreguntar);
  useEffect(() => {
    cederPanelRef.current = cederPanel;
    actualizarYPreguntarRef.current = actualizarYPreguntar;
  }, [cederPanel, actualizarYPreguntar]);

  // Llamado vigente (raíz de la app): retira el emergente de llegada y la pregunta o
  // confirmación de asistencia abierta (sin POST; sus botones ya no actúan). Al terminar el
  // llamado, con Inicio en foco, se recarga y se vuelve a ofrecer con datos actualizados.
  useEffect(
    () =>
      suscribirLlamado((v) => {
        const antes = llamadoVisibleRef.current;
        if (v) llamadoEpocaRef.current += 1;
        llamadoVisibleRef.current = Boolean(v);
        setLlamadoVisible(Boolean(v));
        if (v) {
          cederPanelRef.current();
        } else if (antes && enfocadaRef.current) {
          // Primero se decide la asistencia y después la llegada (sin dos avisos juntos).
          setAsistenciaDecidida(false);
          actualizarYPreguntarRef.current();
        }
      }),
    []
  );

  // Cada carga nueva revalida el panel abierto (caduca si cambió el turno o cerró la ventana).
  useEffect(() => {
    const ahora = Date.now();
    revalidarPanel(turnos, ahora + desfase, turnoMananaSinRespuesta(turnos, ahora) ?? null);
  }, [turnos, desfase, revalidarPanel]);

  useFocusEffect(
    useCallback(() => {
      enfocadaRef.current = true;
      setEnFoco(true);
      // Al volver (p. ej. tras salir y entrar con la misma cuenta) se revalida la sesión.
      sincronizarSesionLlegada();
      actualizarYPreguntar();
      void refreshReservasCbu();
      // La app puede quedar abierta en segundo plano desde que se sacó el turno.
      const sub = AppState.addEventListener('change', (estado) => {
        if (estado === 'active') actualizarYPreguntar();
      });
      return () => {
        enfocadaRef.current = false;
        setEnFoco(false);
        // Sin foco no queda una pregunta de asistencia abierta: se ofrece de nuevo al volver.
        cederPanel();
        // Al volver, primero se decide el aviso de asistencia y después la llegada.
        setAsistenciaDecidida(false);
        sub.remove();
      };
    }, [actualizarYPreguntar, refreshReservasCbu, sincronizarSesionLlegada, cederPanel])
  );

  // Apertura (12:00 del día anterior), cierre y límite de reagenda: refresca y, si
  // corresponde, avisa aunque la revisión no cambie. Solo con Inicio en foco.
  // M08d: también medianoche argentina y apertura/cierre de «Estoy en sala» (hora del servidor).
  const instantes = useMemo(
    () => [...instantesRefresco(turnos, desfase), ...instantesLlegada(recepcionHoy, desfaseRecep)],
    [turnos, desfase, recepcionHoy, desfaseRecep]
  );
  useRefrescoPorInstantes(instantes, Boolean(esPaciente && puedeTurnos && enFoco), actualizarYPreguntar);

  // Paciente con Inicio en foco: refresco vivo por revisión (pase, espera y cierre). Sin
  // diálogo de asistencia y sin sondeo cuando la pantalla queda detrás de otra.
  useLiveRefresh(
    async () => {
      await refreshHome({ silent: true });
    },
    {
      enabled: Boolean(esPaciente && puedeTurnos && enFoco),
      getRevision: revisionTurnos,
    }
  );

  const badgeTurnos = countTurnosPendientes(turnos, now);

  const proximoTurno = esPaciente
    ? turnos
        .filter((t) => turnoVigente(t, now) || anuncioDeTurno(recepcionHoy, t).esperaLlamado)
        .sort((a, b) => new Date(a.fecha_hora_inicio).getTime() - new Date(b.fecha_hora_inicio).getTime())[0]
    : undefined;
  const anuncioProximo = proximoTurno ? anuncioDeTurno(recepcionHoy, proximoTurno) : null;
  // «Ya estás anunciado» general: solo si ese turno todavía espera (nunca en atención).
  const turnoAnunciado = recepcionHoy?.estoy_en_sala
    ? turnos.find((t) => t.id === recepcionHoy.estoy_en_sala?.turno_id)
    : undefined;
  // El aviso general solo si ese turno espera y no es el de la tarjeta (sin duplicar).
  // Sin ese turno en la lista: nunca «Esperá el llamado» si su ítem ya está en atención.
  const mostrarAnunciado = Boolean(
    recepcionHoy?.estoy_en_sala &&
      (turnoAnunciado
        ? turnoAnunciado.id !== proximoTurno?.id && anuncioDeTurno(recepcionHoy, turnoAnunciado).esperaLlamado
        : !recepcionHoy.turnos_estoy_en_sala?.find((x) => x.turno_id === recepcionHoy.estoy_en_sala?.turno_id)
            ?.en_curso)
  );

  // M08d: «Estoy en sala» por turno (id explícito) con la hora del servidor.
  const ahoraLlegada = now + desfaseRecep;
  // Resultado y anunciados ligados a la sesión efectiva (no solo al texto del contexto). Solo
  // se lee el coordinador; se sincroniza en efectos y acciones.
  const sesionLlegada = llegadas.contexto() === contexto ? llegadas.sesion() : 0;
  const ctxSesionLlegada = prefijoSesionLlegada(contexto, sesionLlegada);
  const puedeLlegada = (t: Turno) =>
    Boolean(esPaciente) &&
    ['RESERVADO', 'CONFIRMADO'].includes(t.estado) &&
    !consultaCerrada(t) &&
    !anunciadosOk.includes(claveLlegada(contexto, sesionLlegada, t.id, t.fecha_hora_inicio)) &&
    puedeAnunciarse(recepcionHoy, t.id, t.fecha_hora_inicio, ahoraLlegada, now);
  const textoLlegadaDe = (t: Turno, puede: boolean) => {
    const a = anuncioDeTurno(recepcionHoy, t);
    return textoLlegada({
      puede,
      esperaLlamado: a.esperaLlamado,
      codigo: a.codigo,
      mensajePago: pagoDeTurno(recepcionHoy, t.id).mensajePago,
    });
  };
  const proximoPuedeEstoyEnSala = Boolean(proximoTurno && puedeLlegada(proximoTurno));
  // A anunciado y B elegible el mismo día: B se ofrece aparte, con su id (nunca el de A).
  const otrosElegibles = esPaciente
    ? turnos
        .filter((t) => t.id !== proximoTurno?.id && puedeLlegada(t))
        .sort((a, b) => new Date(a.fecha_hora_inicio).getTime() - new Date(b.fecha_hora_inicio).getTime())
    : [];

  /**
   * Un solo anuncio a la vez; la respuesta de otra sesión se descarta. Tras un POST exitoso
   * el botón de ese turno no vuelve aunque el refresco falle (sin doble anuncio).
   */
  const estoyEnSala = useCallback(
    async (turnoId: number, inicioIso?: string) => {
      if (anunciandoRef.current) return;
      anunciandoRef.current = true;
      // Sesión de la API y sesión efectiva del pedido: la respuesta de otra sesión (otra
      // cuenta, o salir y volver a entrar con la misma) no deja resultado ni anunciados.
      const vigente = capturarVigenciaSesion();
      const ctx = llegadas.contexto();
      const sesion = llegadas.sesion();
      const inicio = inicioIso ?? ultimaListaRef.current.find((t) => t.id === turnoId)?.fecha_hora_inicio ?? '';
      setBusyAnuncio(true);
      setError('');
      setAvisoLlegada(null);
      try {
        const data = await api<AnuncioRecepcion>('/recepcion/estoy-en-sala/', 'POST', { turno_id: turnoId });
        if (!vigente() || !ctx || llegadas.sesion() !== sesion || llegadas.contexto() !== ctx) return;
        setAnunciadosOk((prev) => [...prev, claveLlegada(ctx, sesion, turnoId, inicio)]);
        setAvisoLlegada(
          crearResultadoLlegada(
            turnoId,
            'Estoy en sala',
            textoRespuestaAnuncio(data, turnoId),
            prefijoSesionLlegada(ctx, sesion),
            desfaseRecepRef.current
          )
        );
        await refreshHome({ silent: true });
      } catch (e) {
        if (vigente() && llegadas.sesion() === sesion) {
          setError(e instanceof Error ? e.message : 'No se pudo anunciarte en recepción.');
        }
      } finally {
        anunciandoRef.current = false;
        setBusyAnuncio(false);
      }
    },
    [refreshHome]
  );

  // M08d: emergente de llegada. Solo con la última carga COMPLETA de esta sesión (las dos
  // consultas en la misma carga) y la hora del servidor de esa carga; sin las anunciadas ni
  // cerradas en esta sesión. La clave incluye contexto, sesión, turno e inicio.
  const citasLlegada: CitaLlegada[] =
    !esPaciente || !contexto || !sesionLlegada || !cargaLlegada || cargaLlegada.sesion !== sesionLlegada
      ? []
      : citasParaAvisoLlegada(
          cargaLlegada.turnos,
          cargaLlegada.recepcion,
          now + cargaLlegada.desfaseMs,
          now,
          contexto,
          sesionLlegada
        ).filter((c) => !anunciadosOk.includes(c.clave) && !llegadasCerradas.includes(c.clave));

  // Un solo emergente: llamado > asistencia > llegada. Se recalcula con cada dato nuevo; la
  // misma cita no se reabre en cada sondeo y la caducada se retira.
  // El panel de asistencia (pregunta, confirmación o resultado) también cuenta como abierto.
  // Solo lectura del controlador: un panel limpiado por cambio de sesión no se muestra.
  const panelActual = panel && panelCtl.actual()?.id === panel.id ? panel : null;
  const asistenciaAbierta = (asistenciaCtx !== null && asistenciaCtx === contexto) || panelActual !== null;
  // Un solo modal: el llamado tapa todo; el panel solo con Inicio en foco y sin llamado.
  const panelVisible = esPaciente && enFoco && !llamadoVisible ? panelActual : null;
  const llegadaBloqueada =
    !enFoco ||
    !asistenciaDecidida ||
    emergenteVigente({ llamado: llamadoVisible, asistencia: asistenciaAbierta, llegada: true }) !== 'LLEGADA';
  // En el render el coordinador global solo se LEE (`previsualizar`, sin efectos); se
  // modifica únicamente desde acciones del usuario y efectos de sesión. Bloqueado, caducado
  // o cerrado no se muestra ni un instante.
  const citaEmergente = esPaciente ? llegadas.previsualizar(contexto, citasLlegada, llegadaBloqueada) : null;

  const ahoraNoLlegada = useCallback((c: CitaLlegada) => {
    llegadas.descartar(c.clave);
    setLlegadasCerradas((prev) => [...prev, c.clave]);
  }, []);

  /**
   * «Estoy en sala» desde el emergente: nunca automático. El toque reserva el envío solo si
   * la cita es la visible de ESTA sesión; después se pide una carga nueva y se envía solo si
   * las dos consultas de esa carga respondieron, la pantalla sigue en foco, la sesión es la
   * original, no hay llamado ni aviso de asistencia y la cita sigue elegible con esos datos.
   * Si no, el aviso se retira sin enviar nada.
   */
  const anunciarDesdeEmergente = useCallback(
    async (c: CitaLlegada) => {
      if (anunciandoRef.current) return;
      const sesionApi = capturarVigenciaSesion();
      const pedidoMs = Date.now();
      const bloqueado = () =>
        llamadoVisibleRef.current || hayAlertaLlamadoActiva() || coordinador.hayActiva() || !enfocadaRef.current;
      const carga = cargaRef.current;
      const citasAhora =
        carga?.ok && carga.sesion === llegadas.sesion()
          ? citasParaAvisoLlegada(
              carga.turnos,
              carga.recepcion,
              pedidoMs + carga.desfaseMs,
              pedidoMs,
              llegadas.contexto(),
              llegadas.sesion()
            )
          : [];
      // Acción del usuario: se fija la cita visible con datos actuales y se reserva el envío
      // solo si es exactamente la tocada (un botón de otra sesión o de una cita vieja: nada).
      let token: TokenLlegada | null = null;
      if (sesionApi() && contexto === llegadas.contexto()) {
        llegadas.evaluar(contexto, citasAhora, bloqueado());
        token = llegadas.iniciarEnvio(c.clave, citasAhora, bloqueado());
      }
      // El emergente se cierra ya (enviado o caducado): no se reabre esta cita.
      setLlegadasCerradas((prev) => [...prev, c.clave]);
      if (!token) return;
      try {
        await refreshHome({ silent: true });
        const turnoId = turnoParaEnvioLlegada({
          token,
          aviso: llegadas,
          carga: cargaRef.current,
          ultimaGen: cargaGenRef.current,
          pedidoMs,
          telefonoMs: Date.now(),
          enFoco: enfocadaRef.current,
          sesionApiVigente: sesionApi(),
          bloqueado: bloqueado(),
        });
        if (turnoId === null) return;
        await estoyEnSala(turnoId, cargaRef.current?.turnos.find((t) => t.id === turnoId)?.fecha_hora_inicio);
      } finally {
        llegadas.terminarEnvio(token);
      }
    },
    [refreshHome, estoyEnSala, contexto]
  );

  const anuncioLab = useCallback(async () => {
    if (anunciandoRef.current) return;
    anunciandoRef.current = true;
    const vigente = capturarVigenciaSesion();
    const ctx = llegadas.contexto();
    const sesion = llegadas.sesion();
    setBusyAnuncio(true);
    setError('');
    setAvisoLlegada(null);
    try {
      const data = await api<AnuncioRecepcion>('/recepcion/anuncio-lab/', 'POST', {});
      if (!vigente() || !ctx || llegadas.sesion() !== sesion || llegadas.contexto() !== ctx) return;
      const codigo = data?.codigo_llamado || '';
      const base = data?.mensaje || 'Esperá el llamado.';
      // Sin turno: se muestra mientras siga en la fila del laboratorio (mismo día y sesión).
      setAvisoLlegada(
        crearResultadoLlegada(
          null,
          'Laboratorio',
          codigo && !base.includes(codigo) ? `${base} Tu código es ${codigo}.` : base,
          prefijoSesionLlegada(ctx, sesion),
          desfaseRecepRef.current
        )
      );
      await refreshHome({ silent: true });
    } catch (e) {
      if (vigente() && llegadas.sesion() === sesion) {
        setError(e instanceof Error ? e.message : 'No se pudo anunciarte al laboratorio.');
      }
    } finally {
      anunciandoRef.current = false;
      setBusyAnuncio(false);
    }
  }, [refreshHome]);

  const confirmarAnuncioLab = () =>
    Alert.alert(
      'Anunciarme al laboratorio',
      'Usalo solo si ya estás en la clínica para hacerte un análisis. Vas a quedar en la fila de extracción.',
      [
        { text: 'Volver', style: 'cancel' },
        { text: 'Ya estoy en la clínica', onPress: () => void anuncioLab() },
      ]
    );

  const primerNombre = (user?.nombre || '').split(' ')[0];

  return (
    <Page compactClinic={false}>
      <AnuncioSalaAsistencia panel={panelVisible} busy={busyRespuesta} onBoton={tocarPanel} />
      <AnuncioSalaLlegada
        cita={citaEmergente || null}
        busy={busyAnuncio}
        onAnunciar={(c) => void anunciarDesdeEmergente(c)}
        onAhoraNo={ahoraNoLlegada}
      />
      <View style={{ gap: 2 }}>
        <Small>{saludo()},</Small>
        <Text accessibilityRole="header" style={{ color: colors.ink, fontSize: 26, fontWeight: '800' }}>
          {primerNombre || 'Bienvenido'}
        </Text>
      </View>

      <AnnouncementsBanner audience={audience} />
      <ErrorText text={error} />

      {esPaciente && (
        <>
          <SectionLabel>Tu próximo turno</SectionLabel>
          {loadingHome && !turnos.length ? (
            <Loading />
          ) : proximoTurno ? (
            <Card tone="alive">
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                <View style={{ flex: 1 }}>
                  <Text style={{ color: colors.ink, fontSize: 18, fontWeight: '800' }}>
                    {fechaLarga(proximoTurno.fecha_hora_inicio)}
                  </Text>
                  <Text style={{ color: colors.primaryDark, fontSize: 30, fontWeight: '800' }}>
                    {formatHoraDisplay(new Date(proximoTurno.fecha_hora_inicio))} h
                  </Text>
                </View>
                <Pill {...estadoTurno(proximoTurno, user?.rol)} />
              </View>
              <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '600' }}>
                {proximoTurno.medico_nombre}
              </Text>
              <Small>
                {proximoTurno.tipo === 'ESTUDIO' ? proximoTurno.estudio_nombre || 'Estudio' : 'Consulta'}
                {modalidadLabel(proximoTurno.modalidad_cobertura) ? ` · ${modalidadLabel(proximoTurno.modalidad_cobertura)}` : ''}
              </Small>
              {(() => {
                const respuestas =
                  !proximoPuedeEstoyEnSala && !anuncioProximo?.esperaLlamado
                    ? respuestasDisponibles(proximoTurno, ahoraSrv)
                    : [];
                return respuestas.length ? null : (
                  <Notice tone="info">
                    {proximaAccion(
                      proximoTurno,
                      now,
                      textoLlegadaDe(proximoTurno, proximoPuedeEstoyEnSala),
                      ahoraSrv
                    )}
                  </Notice>
                );
              })()}
              {!proximoPuedeEstoyEnSala && !anuncioProximo?.esperaLlamado ? (
                <AvisoTurnoRespuesta
                  turno={proximoTurno}
                  ahoraServidorMs={ahoraSrv}
                  busy={busyRespuesta || coordinador.ocupado()}
                  onResponder={(r) => responderDesdeTarjeta(proximoTurno, r)}
                />
              ) : null}
              {proximoPuedeEstoyEnSala ? (
                <Action
                  title="Estoy en sala"
                  icon="📍"
                  disabled={busyAnuncio}
                  onPress={() => void estoyEnSala(proximoTurno.id, proximoTurno.fecha_hora_inicio)}
                />
              ) : (() => {
                // Presencial y pagado por app: nunca «Confirmar turno» ni «Confirmar asistencia».
                const cerradaOEspera = consultaCerrada(proximoTurno) || Boolean(anuncioProximo?.esperaLlamado);
                const avisoTarjeta = cerradaOEspera ? null : accionTarjetaAviso(proximoTurno, ahoraSrv);
                const respondeEnTarjeta = Boolean(avisoTarjeta) && respuestasDisponibles(proximoTurno, ahoraSrv).length > 0;
                return (
                  <Action
                    title={
                      cerradaOEspera || respondeEnTarjeta
                        ? 'Ver detalle'
                        : avisoTarjeta
                          ? avisoTarjeta.boton
                          : proximoTurno.requiere_aceptacion_paciente
                            ? 'Ver nuevo horario'
                            : proximoTurno.estado === 'RESERVADO'
                              ? 'Confirmar turno'
                              : proximoTurno.estado === 'CONFIRMADO' && !proximoTurno.asistencia_confirmada_en
                                ? 'Confirmar asistencia'
                                : 'Ver detalle'
                    }
                    secondary={
                      cerradaOEspera ||
                      respondeEnTarjeta ||
                      (avisoTarjeta
                        ? avisoTarjeta.secundario
                        : proximoTurno.estado === 'CONFIRMADO' && Boolean(proximoTurno.asistencia_confirmada_en))
                    }
                    onPress={() => router.push({ pathname: '/turno/[id]', params: { id: String(proximoTurno.id) } })}
                  />
                );
              })()}
            </Card>
          ) : null}
          {!(loadingHome && !turnos.length) && proximoTurno && decisionReserva.tipo === 'actual' ? (
            <Action
              title="Sacar turno de otra especialidad"
              icon="📅"
              variant="ghost"
              onPress={() => router.push('/reservar')}
            />
          ) : null}
          {!(loadingHome && !turnos.length) && proximoTurno && decisionReserva.tipo === 'cbu' ? (
            <Action
              title="Reservar consulta de otra especialidad"
              icon="📅"
              variant="ghost"
              onPress={() => router.push('/reserva-online')}
            />
          ) : null}
          {!(loadingHome && !turnos.length) && proximoTurno && decisionReserva.tipo === 'pago_no_disponible' ? (
            <Notice tone="neutral" title="Turnos nuevos">
              {decisionReserva.mensaje}
            </Notice>
          ) : null}
          {!(loadingHome && !turnos.length) && !proximoTurno ? (
            <Card tone="hero">
              <Text style={{ color: '#fff', fontSize: 20, fontWeight: '800' }}>No tenés turnos próximos</Text>
              <Text style={{ color: '#d7f0f2', fontSize: 15, lineHeight: 21 }}>
                {decisionReserva.tipo === 'actual'
                  ? 'Elegí profesional, día y horario en pocos pasos. Podés atenderte como particular o con tu obra social.'
                  : decisionReserva.mensaje}
              </Text>
              {decisionReserva.tipo === 'actual' ? (
                <View style={{ backgroundColor: '#fff', borderRadius: 12 }}>
                  <Action title="Sacar turno" variant="secondary" icon="📅" onPress={() => router.push('/reservar')} />
                </View>
              ) : null}
              {decisionReserva.tipo === 'cbu' ? (
                <View style={{ backgroundColor: '#fff', borderRadius: 12 }}>
                  <Action
                    title="Reservar consulta online"
                    variant="secondary"
                    icon="📅"
                    onPress={() => router.push('/reserva-online')}
                  />
                </View>
              ) : null}
            </Card>
          ) : null}
          {avisoLlegada && resultadoLlegadaVisible(avisoLlegada, ctxSesionLlegada, now + desfaseRecep, turnos, recepcionHoy) ? (
            <Notice tone="success" title={avisoLlegada.titulo}>
              {avisoLlegada.texto}
            </Notice>
          ) : null}
          {otrosElegibles.length ? (
            <Card>
              <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '700' }}>
                {otrosElegibles.length === 1 ? 'Otro turno de hoy' : 'Otros turnos de hoy'}
              </Text>
              {otrosElegibles.map((t) => (
                <View key={`llegada-${t.id}`} style={{ gap: 6 }}>
                  <Small>
                    {`${formatHoraDisplay(new Date(t.fecha_hora_inicio))} h · ${
                      t.tipo === 'ESTUDIO' ? t.estudio_nombre || 'Estudio' : t.medico_nombre || 'Consulta'
                    }`}
                  </Small>
                  {pagoDeTurno(recepcionHoy, t.id).mensajePago ? (
                    <Small>{pagoDeTurno(recepcionHoy, t.id).mensajePago}</Small>
                  ) : null}
                  <Action
                    title={`Estoy en sala · ${formatHoraDisplay(new Date(t.fecha_hora_inicio))} h`}
                    icon="📍"
                    disabled={busyAnuncio}
                    onPress={() => void estoyEnSala(t.id, t.fecha_hora_inicio)}
                  />
                </View>
              ))}
            </Card>
          ) : null}
          {mostrarAnunciado && recepcionHoy?.estoy_en_sala ? (
            <Notice tone="success" title="Ya estás anunciado en recepción">
              {(turnoAnunciado && textoLlegadaDe(turnoAnunciado, false)) ||
                (recepcionHoy.estoy_en_sala.codigo_llamado
                  ? `Ya estás anunciado · código ${recepcionHoy.estoy_en_sala.codigo_llamado}. Esperá el llamado.`
                  : 'Ya estás anunciado. Esperá el llamado.')}
            </Notice>
          ) : null}
          {recepcionHoy?.lab ? (
            <Notice tone="success" title="Estás en la fila del laboratorio">
              {recepcionHoy.lab.codigo_llamado
                ? `Tu código es ${recepcionHoy.lab.codigo_llamado}. Esperá el llamado.`
                : 'Esperá el llamado.'}
            </Notice>
          ) : null}
        </>
      )}

      <SectionLabel>{esPaciente ? 'Qué querés hacer' : 'Accesos'}</SectionLabel>
      <TileGrid>
        {puedeTurnos ? (
          <Tile
            icon="🗓️"
            title={user?.rol === 'medico' ? 'Mi agenda' : 'Mis turnos'}
            subtitle={user?.rol === 'medico' ? 'Pacientes del día' : 'Próximos y anteriores'}
            badge={badgeTurnos}
            onPress={() => router.push('/turnos')}
          />
        ) : null}
        {esPaciente ? (
          <Tile icon="🧪" title="Resultados de laboratorio" subtitle="Informes validados y PDF" onPress={() => router.push('/informes')} />
        ) : (
          <Tile icon="🧪" title="Informes de laboratorio" subtitle={user?.puede_validar_informes ? 'Ver y validar' : 'Ver informes'} onPress={() => router.push('/informes')} />
        )}
        {puedeEstudios ? (
          <Tile
            icon="🩺"
            title={esPaciente ? 'Mis estudios' : 'Estudios'}
            subtitle={esPaciente ? 'Turnos e informes de estudios' : 'Informes entregados'}
            onPress={() => router.push('/estudios')}
          />
        ) : null}
        {esPaciente ? (
          <Tile icon="📋" title="Consultas anteriores" subtitle="Fecha y profesional" onPress={() => router.push('/consultas')} />
        ) : null}
        {esPaciente && (decisionReserva.tipo === 'cbu' || tieneReservasCbu) ? (
          <Tile icon="🧾" title="Mis pagos" subtitle="Reservas y transferencias" onPress={() => router.push('/mis-pagos')} />
        ) : null}
        {user?.puede_pedir_lab ? (
          <Tile icon="🧾" title="Pedir laboratorio" subtitle="Nueva orden" onPress={() => router.push('/lab')} />
        ) : null}
        {user?.puede_verificar_transferencias === true ? (
          <Tile
            icon="🧾"
            title="Transferencias"
            subtitle="Comprobantes para verificar"
            onPress={() => router.push('/pagos-verificar')}
          />
        ) : null}
        {user?.puede_verificar_transferencias === true ? (
          <Tile icon="📊" title="Caja y cierres" subtitle="Totales del día y del mes" onPress={() => router.push('/finanzas')} />
        ) : null}
        {puedeConfigurarConsultas(user) ? (
          <Tile
            icon="⚙️"
            title="Consultas online"
            subtitle="Días, valor y cuenta"
            onPress={() => router.push('/configurar-consultas')}
          />
        ) : null}
        <Tile icon="👤" title="Mi cuenta" subtitle={esPaciente ? 'Cobertura y avisos' : 'Sesión y clínica'} onPress={() => router.push('/ajustes')} />
      </TileGrid>

      {esPaciente && !recepcionHoy?.lab && (
        <Card>
          <Text style={{ color: colors.ink, fontSize: 16, fontWeight: '700' }}>¿Venís a sacarte sangre?</Text>
          <Small>Si ya estás en la clínica para un análisis, anunciate y esperá el llamado del laboratorio.</Small>
          <Action title="Anunciarme al laboratorio" secondary disabled={busyAnuncio} onPress={confirmarAnuncioLab} />
        </Card>
      )}

      {!puedeTurnos && !puedeEstudios && (
        <Notice tone="neutral">
          {`Con tu rol (${user?.rol}) podés consultar informes de laboratorio${user?.rol === 'bioquimico' ? ' y validar u informar parcialmente' : ''}.`}
        </Notice>
      )}
    </Page>
  );
}
