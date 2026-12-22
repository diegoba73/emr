import type { AnuncioRecepcion, RecepcionHoy, Turno, TurnoEstoyEnSalaEstado } from './types';

/**
 * «Estoy en sala» (anuncio de llegada) en la app paciente.
 *
 * TURNOS-M08d: con servidores M08b la ventana se decide con la hora del servidor
 * (`servidor_ahora`) y los límites por turno (`ventana_desde`, `ventana_hasta`), nunca con
 * el reloj ni la zona del teléfono. `/recepcion/hoy/` responde solo por el día argentino:
 * se vuelve a pedir al cruzar la medianoche argentina y al abrir o cerrar cada ventana.
 * Servidores anteriores (sin esos campos) conservan el flujo previo.
 *
 * Sin imports en tiempo de ejecución: se prueba con relojes simulados en tests/.
 */

/** Ventana: desde 1 h antes del inicio hasta el inicio (no después). */
export const VENTANA_ESTOY_EN_SALA_MS = 60 * 60 * 1000;

/** Argentina: UTC−03:00 sin horario de verano. */
const OFFSET_AR_MS = -3 * 60 * 60 * 1000;
const DIA_MS = 24 * 60 * 60 * 1000;

const dateKeyLocal = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

/**
 * Flujo anterior (servidor sin `servidor_ahora`): turno de hoy (fecha local) y `now` en
 * [inicio-1h, inicio).
 */
export function enVentanaEstoyEnSala(inicioIso: string, nowMs = Date.now()): boolean {
  const inicio = new Date(inicioIso).getTime();
  if (Number.isNaN(inicio)) return false;
  if (dateKeyLocal(new Date(inicio)) !== dateKeyLocal(new Date(nowMs))) return false;
  return inicio - VENTANA_ESTOY_EN_SALA_MS <= nowMs && nowMs < inicio;
}

export function esTurnoHoy(inicioIso: string, nowMs = Date.now()): boolean {
  const inicio = new Date(inicioIso).getTime();
  if (Number.isNaN(inicio)) return false;
  return dateKeyLocal(new Date(inicio)) === dateKeyLocal(new Date(nowMs));
}

const ISO_RE =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$/;

/** Milisegundos de un ISO con zona (los microsegundos no cambian el ms); `null` si no es válido. */
export function isoAMs(iso: unknown): number | null {
  if (typeof iso !== 'string' || iso.length > 64) return null;
  const m = ISO_RE.exec(iso);
  if (!m) return null;
  const [, y, mo, d, h, mi, s, frac, zona] = m;
  const mes = Number(mo);
  const dia = Number(d);
  if (mes < 1 || mes > 12 || dia < 1 || dia > 31 || Number(h) > 23 || Number(mi) > 59 || Number(s) > 59) {
    return null;
  }
  const base = Date.UTC(Number(y), mes - 1, dia, Number(h), Number(mi), Number(s));
  const check = new Date(base);
  if (check.getUTCDate() !== dia || check.getUTCMonth() !== mes - 1) return null;
  let offsetMin = 0;
  if (zona !== 'Z') {
    const signo = zona[0] === '-' ? -1 : 1;
    offsetMin = signo * (Number(zona.slice(1, 3)) * 60 + Number(zona.slice(4, 6)));
  }
  const ms = Number((frac || '').padEnd(3, '0').slice(0, 3));
  return base - offsetMin * 60_000 + ms;
}

/** Fecha argentina `AAAA-MM-DD` de un instante (independiente de la zona del teléfono). */
export function fechaAR(ms: number): string {
  const d = new Date(ms + OFFSET_AR_MS);
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
}

/** Fecha argentina de un ISO del servidor ('' si no es válido). */
export function fechaARDeIso(iso: unknown): string {
  const ms = isoAMs(iso) ?? (typeof iso === 'string' ? new Date(iso).getTime() : NaN);
  return Number.isFinite(ms) ? fechaAR(ms) : '';
}

/** 00:00 argentino del día que contiene `ms`. */
export function inicioDiaARMs(ms: number): number {
  return Math.floor((ms + OFFSET_AR_MS) / DIA_MS) * DIA_MS - OFFSET_AR_MS;
}

/** Próxima medianoche argentina estrictamente posterior a `ms`. */
export function siguienteMedianocheARMs(ms: number): number {
  return inicioDiaARMs(ms) + DIA_MS;
}

/**
 * Desfase servidor − teléfono (ms) de una respuesta de `/recepcion/hoy/`, medido al
 * recibirla. 0 con servidores anteriores (sin `servidor_ahora`).
 */
export function desfaseRecepcion(recepcion: RecepcionHoy | null | undefined, telefonoMs: number): number {
  const srv = isoAMs(recepcion?.servidor_ahora);
  return srv === null ? 0 : srv - telefonoMs;
}

function itemDe(
  recepcion: RecepcionHoy | null | undefined,
  turnoId: number
): TurnoEstoyEnSalaEstado | undefined {
  const lista = recepcion?.turnos_estoy_en_sala;
  return Array.isArray(lista) ? lista.find((x) => x?.turno_id === turnoId) : undefined;
}

/**
 * Ventana real [desde, hasta) de un ítem M08b (ms del servidor). Abre en el máximo entre el
 * inicio del día argentino de la cita y `ventana_desde`; cierra al alcanzar `ventana_hasta`.
 */
export function ventanaItem(
  item: Pick<TurnoEstoyEnSalaEstado, 'ventana_desde' | 'ventana_hasta'> | null | undefined
): { desde: number; hasta: number } | null {
  const desdeRaw = isoAMs(item?.ventana_desde);
  const hasta = isoAMs(item?.ventana_hasta);
  if (desdeRaw === null || hasta === null) return null;
  const desde = Math.max(desdeRaw, inicioDiaARMs(hasta));
  return desde < hasta ? { desde, hasta } : null;
}

/** Instante (ms) de un ISO del turno: estricto con zona o, si no, el parser del motor. */
function instanteMs(iso: unknown): number | null {
  const ms = isoAMs(iso) ?? (typeof iso === 'string' ? new Date(iso).getTime() : NaN);
  return Number.isFinite(ms) ? ms : null;
}

/**
 * El ítem de recepción describe ESTA cita: en el servidor (`movil/views_recepcion.py`)
 * `ventana_hasta` es el inicio del turno. Si no coincide al milisegundo con el inicio que
 * tenemos (UTC o -03:00 da igual), las dos respuestas son de horarios distintos del mismo id
 * (p. ej. reprogramado entre una consulta y otra) y no se mezclan.
 */
export function itemCoincideConInicio(
  item: Pick<TurnoEstoyEnSalaEstado, 'ventana_hasta'> | null | undefined,
  inicioIso: string
): boolean {
  const hasta = isoAMs(item?.ventana_hasta);
  const inicio = instanteMs(inicioIso);
  return hasta !== null && inicio !== null && hasta === inicio;
}

/**
 * Se puede ofrecer «Estoy en sala» para ESTE turno (por id), ahora.
 * - Servidor M08b: solo con su ítem, `puedo_estoy_en_sala`, `ventana_hasta` igual al inicio
 *   real del turno y dentro de la ventana según la hora del servidor (`ahoraServidorMs`);
 *   el teléfono en otra zona no la corre.
 * - Lista sin el ítem (varios turnos): no se asume que se puede.
 * - Servidor viejo sin lista: solo si `turno_hoy_id` es exactamente este turno.
 * Estado del turno y consulta cerrada se validan aparte en cada pantalla.
 */
export function puedeAnunciarse(
  recepcion: RecepcionHoy | null | undefined,
  turnoId: number,
  inicioIso: string,
  ahoraServidorMs: number,
  telefonoMs: number
): boolean {
  if (!recepcion) return false;
  const lista = recepcion.turnos_estoy_en_sala;
  if (Array.isArray(lista)) {
    const item = itemDe(recepcion, turnoId);
    if (!item || !item.puedo_estoy_en_sala || item.anunciado || item.en_curso) return false;
    if (isoAMs(recepcion.servidor_ahora) !== null) {
      if (!itemCoincideConInicio(item, inicioIso)) return false;
      const v = ventanaItem(item);
      return Boolean(v && v.desde <= ahoraServidorMs && ahoraServidorMs < v.hasta);
    }
    return enVentanaEstoyEnSala(inicioIso, telefonoMs);
  }
  return Boolean(
    recepcion.puedo_estoy_en_sala &&
      recepcion.turno_hoy_id === turnoId &&
      enVentanaEstoyEnSala(inicioIso, telefonoMs)
  );
}

/**
 * Instantes (hora del TELÉFONO) en que hay que volver a pedir `/recepcion/hoy/` aunque la
 * revisión no cambie: medianoche argentina siguiente (aunque no haya turnos listados) y
 * apertura/cierre de cada ventana. Vacío con servidores anteriores.
 */
export function instantesLlegada(
  recepcion: RecepcionHoy | null | undefined,
  desfaseMs: number
): number[] {
  const srv = isoAMs(recepcion?.servidor_ahora);
  if (srv === null) return [];
  const out = [siguienteMedianocheARMs(srv) - desfaseMs];
  for (const item of recepcion?.turnos_estoy_en_sala ?? []) {
    const v = ventanaItem(item);
    if (v) out.push(v.desde - desfaseMs, v.hasta - desfaseMs);
  }
  return out;
}

/** Pago por la app de ESTE turno (solo datos del titular; sin importes ni cuentas). */
export function pagoDeTurno(
  recepcion: RecepcionHoy | null | undefined,
  turnoId: number
): { pagadoOnline: boolean; mensajePago: string } {
  const item = itemDe(recepcion, turnoId);
  const fuente =
    item ?? (recepcion?.estoy_en_sala?.turno_id === turnoId ? recepcion.estoy_en_sala : undefined);
  const mensaje = typeof fuente?.mensaje_pago === 'string' ? fuente.mensaje_pago.trim() : '';
  return fuente?.pagado_online === true && mensaje
    ? { pagadoOnline: true, mensajePago: mensaje }
    : { pagadoOnline: false, mensajePago: '' };
}

/**
 * Mensaje único de llegada para Inicio, Mis turnos, detalle y Mis estudios.
 * El `mensaje_pago` (consulta pagada por la app) prevalece y conserva el código.
 */
export function textoLlegada(e: {
  puede: boolean;
  esperaLlamado: boolean;
  codigo: string;
  mensajePago: string;
}): string | null {
  if (e.esperaLlamado) {
    if (e.mensajePago) return `${e.mensajePago}${e.codigo ? ` Tu código es ${e.codigo}.` : ''}`;
    return `Ya estás anunciado${e.codigo ? ` · código ${e.codigo}` : ''}. Esperá el llamado.`;
  }
  if (e.puede) {
    return e.mensajePago
      ? `${e.mensajePago} Cuando llegues a la clínica, tocá «Estoy en sala».`
      : 'Cuando llegues a la clínica, tocá «Estoy en sala».';
  }
  return null;
}

/**
 * Texto tras anunciarse. Si la respuesta no es del turno pedido (respuesta cruzada) no se
 * muestra su código ni su pago.
 */
export function textoRespuestaAnuncio(data: AnuncioRecepcion | null | undefined, turnoId: number): string {
  if (!data || data.turno_id !== turnoId) return 'Listo. Revisá el estado de tu turno.';
  const pago =
    data.pagado_online === true && typeof data.mensaje_pago === 'string' && data.mensaje_pago.trim()
      ? data.mensaje_pago.trim()
      : '';
  const base = pago || (typeof data.mensaje === 'string' && data.mensaje.trim()) || 'Esperá el llamado.';
  const codigo = typeof data.codigo_llamado === 'string' ? data.codigo_llamado : '';
  return codigo && !base.includes(codigo) ? `${base} Tu código es ${codigo}.` : base;
}

/* ------------------------------------------------------------------------------------
 * TURNOS-M08d · Aviso emergente de llegada («Estoy en sala») en Inicio.
 *
 * - Nunca anuncia solo: ofrece «Estoy en sala» o «Ahora no».
 * - Una cita por vez, identificada por contexto (clínica:usuario:rol) + sesión + turno_id +
 *   instante de inicio. Reprogramar la cita (otro inicio) genera otra clave.
 * - Caduca si la cita deja de ser elegible (ventana cerrada, anunciada, en atención,
 *   cambió la cita, la cuenta o la clínica).
 * - Prioridad: llamado vigente («Ya voy») > aviso de asistencia (M07) > llegada. Ante uno
 *   prioritario se retira sin contarse como descartado.
 * - «Ahora no» se recuerda por sesión, cita e inicio: no insiste en cada sondeo o foco.
 * ---------------------------------------------------------------------------------- */

/** Estado de presentación (sin depender de turnoPaciente: este módulo no importa en tiempo de ejecución). */
function presentacion(t: Pick<Turno, 'estado' | 'estado_presentacion'>): string {
  return t.estado_presentacion || t.estado;
}

/** Hora argentina `HH:MM` de un ISO (independiente de la zona del teléfono). */
export function horaAR(iso: string): string {
  const ms = isoAMs(iso) ?? new Date(iso).getTime();
  if (!Number.isFinite(ms)) return '';
  const d = new Date(ms + OFFSET_AR_MS);
  return `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
}

export type CitaLlegada = {
  clave: string;
  turnoId: number;
  inicioIso: string;
  /** Solo hora argentina y profesional o estudio: sin importes, cuentas ni datos de terceros. */
  hora: string;
  etiqueta: string;
};

function inicioSegundos(iso: string): string {
  const ms = isoAMs(iso) ?? new Date(iso).getTime();
  return Number.isFinite(ms) ? String(Math.floor(ms / 1000)) : iso;
}

/** Prefijo de las claves de una sesión efectiva: contexto (clínica:usuario:rol) + n.º de sesión. */
export function prefijoSesionLlegada(ctx: string, sesion: number): string {
  return `${ctx}#${sesion}|`;
}

/**
 * Clave de una cita: contexto (clínica:usuario:rol) + número de sesión efectiva (lo da el
 * coordinador y cambia en cada login, logout, cuenta, rol o clínica, aunque el texto del
 * contexto se repita) + turno + instante de inicio (al segundo). La misma cita en otra
 * sesión tiene otra clave: un botón viejo nunca obtiene un envío válido.
 */
export function claveLlegada(ctx: string, sesion: number, turnoId: number, inicioIso: string): string {
  return `${prefijoSesionLlegada(ctx, sesion)}${turnoId}|${inicioSegundos(inicioIso)}`;
}

/**
 * Citas que hoy pueden anunciarse según `/recepcion/hoy/` (hora del servidor), ordenadas
 * por inicio. Excluye anunciadas, en atención, cerradas, las que no tienen su ítem y las
 * cuyo ítem es de otro horario del mismo id. Sin contexto o sin sesión: ninguna.
 */
export function citasParaAvisoLlegada(
  turnos: Turno[],
  recepcion: RecepcionHoy | null | undefined,
  ahoraServidorMs: number,
  telefonoMs: number,
  ctx: string,
  sesion: number
): CitaLlegada[] {
  if (!ctx || !(sesion > 0) || !recepcion) return [];
  return turnos
    .filter(
      (t) =>
        ['RESERVADO', 'CONFIRMADO'].includes(t.estado) &&
        ['RESERVADO', 'CONFIRMADO'].includes(presentacion(t)) &&
        puedeAnunciarse(recepcion, t.id, t.fecha_hora_inicio, ahoraServidorMs, telefonoMs)
    )
    .sort(
      (a, b) =>
        (isoAMs(a.fecha_hora_inicio) ?? new Date(a.fecha_hora_inicio).getTime()) -
          (isoAMs(b.fecha_hora_inicio) ?? new Date(b.fecha_hora_inicio).getTime()) || a.id - b.id
    )
    .map((t) => ({
      clave: claveLlegada(ctx, sesion, t.id, t.fecha_hora_inicio),
      turnoId: t.id,
      inicioIso: t.fecha_hora_inicio,
      hora: horaAR(t.fecha_hora_inicio),
      etiqueta:
        t.tipo === 'ESTUDIO'
          ? t.estudio_nombre || 'Estudio'
          : t.medico_nombre
            ? `Consulta con ${t.medico_nombre}`
            : 'Consulta',
    }));
}

export type Emergente = 'LLAMADO' | 'ASISTENCIA' | 'LLEGADA' | null;

/** Un solo emergente a la vez: llamado > asistencia (M07) > llegada. */
export function emergenteVigente(e: { llamado: boolean; asistencia: boolean; llegada: boolean }): Emergente {
  if (e.llamado) return 'LLAMADO';
  if (e.asistencia) return 'ASISTENCIA';
  return e.llegada ? 'LLEGADA' : null;
}

export type TokenLlegada = { clave: string; turnoId: number; sesion: number };

/**
 * Coordinador del emergente de llegada, ligado a la SESIÓN EFECTIVA: contexto
 * (clínica:usuario:rol) + identidad opaca de la sesión de la API (un objeto que cambia en cada
 * login o logout aunque el usuario y la clínica sean los mismos). Nunca decide solo por el
 * texto del contexto: A → B → A o salir y volver a entrar con la misma cuenta abren otra
 * sesión, con otro número, y todo lo anterior (visible, descartes, envío en vuelo) se olvida.
 *
 * Solo se sincroniza desde efectos o acciones (nunca durante el render).
 */
export function crearAvisoLlegada() {
  let ctx = '';
  let identidad: object | null = null;
  let sesion = 0;
  let contador = 0;
  let visible: CitaLlegada | null = null;
  let enviando: TokenLlegada | null = null;
  const descartadas = new Set<string>();

  const prefijo = () => (ctx && sesion > 0 ? prefijoSesionLlegada(ctx, sesion) : '');
  const deEstaSesion = (clave: string) => {
    const p = prefijo();
    return Boolean(p) && clave.startsWith(p);
  };

  /**
   * Fija la sesión efectiva y devuelve su número (0 = sin sesión). Si cambió el contexto o la
   * identidad, se olvida todo y se anula lo que estuviera en vuelo.
   */
  const sincronizar = (nuevoCtx: string, nuevaIdentidad: object | null): number => {
    const c = nuevoCtx && nuevaIdentidad ? nuevoCtx : '';
    const i = c ? nuevaIdentidad : null;
    if (c === ctx && i === identidad) return sesion;
    ctx = c;
    identidad = i;
    contador += 1;
    sesion = c ? contador : 0;
    visible = null;
    enviando = null;
    descartadas.clear();
    return sesion;
  };

  /** Cita a mostrar (sin efectos): la visible si sigue vigente; si no, la primera no descartada. */
  const calcular = (ctxActual: string, citas: CitaLlegada[], bloqueado: boolean): CitaLlegada | null => {
    if (!ctx || ctxActual !== ctx || bloqueado) return null;
    const vigentes = citas.filter((c) => deEstaSesion(c.clave));
    const previa = visible;
    if (previa && vigentes.some((c) => c.clave === previa.clave) && !descartadas.has(previa.clave)) return previa;
    if (enviando) return null;
    return vigentes.find((c) => !descartadas.has(c.clave)) ?? null;
  };

  return {
    sincronizar,
    contexto: () => ctx,
    sesion: () => sesion,
    enviando: () => enviando !== null,
    /**
     * Cita a mostrar ahora. `ctxActual` es el contexto que ve la pantalla: si no es el de la
     * sesión sincronizada (render atrasado) no se muestra nada; no cambia la sesión.
     * Solo cuentan las citas con la clave de ESTA sesión. `bloqueado` = hay un llamado o un
     * aviso de asistencia: se retira sin descartarse. Devuelve el mismo objeto mientras la
     * cita siga vigente (sin reabrirla en cada sondeo).
     */
    evaluar(ctxActual: string, citas: CitaLlegada[], bloqueado: boolean): CitaLlegada | null {
      visible = calcular(ctxActual, citas, bloqueado);
      return visible;
    },
    /**
     * Lo mismo que `evaluar` pero SIN modificar el coordinador: para el render. La reserva
     * del envío (`iniciarEnvio`) exige antes un `evaluar` desde la acción del usuario.
     */
    previsualizar: (ctxActual: string, citas: CitaLlegada[], bloqueado: boolean): CitaLlegada | null =>
      calcular(ctxActual, citas, bloqueado),
    /** «Ahora no» (o cierre): no vuelve a aparecer esa cita en esta sesión. Claves viejas: nada. */
    descartar(clave: string) {
      if (!deEstaSesion(clave)) return;
      descartadas.add(clave);
      if (visible?.clave === clave) visible = null;
    },
    /** La cita ya no se ofrece en esta sesión (descartada o enviada). */
    descartada: (clave: string) => !deEstaSesion(clave) || descartadas.has(clave),
    /**
     * Reserva el envío solo si esa cita es la visible de ESTA sesión y sigue en
     * `citasActuales` (recalculadas justo antes). Si caducó, la retira y devuelve `null`.
     */
    iniciarEnvio(clave: string, citasActuales: CitaLlegada[], bloqueado: boolean): TokenLlegada | null {
      if (!deEstaSesion(clave)) return null;
      const cita = citasActuales.find((c) => c.clave === clave);
      if (enviando || !visible || visible.clave !== clave || !cita || bloqueado) {
        if (visible?.clave === clave && (!cita || bloqueado)) visible = null;
        return null;
      }
      enviando = { clave, turnoId: cita.turnoId, sesion };
      return enviando;
    },
    /** La respuesta pertenece todavía a la misma sesión efectiva. */
    vigente(token: TokenLlegada): boolean {
      return token.sesion === sesion && deEstaSesion(token.clave);
    },
    /** Fin del envío (éxito, error o caducidad): esa cita no vuelve a ofrecerse como emergente. */
    terminarEnvio(token: TokenLlegada) {
      if (token.sesion !== sesion) return;
      if (enviando === token) enviando = null;
      descartadas.add(token.clave);
      if (visible?.clave === token.clave) visible = null;
    },
  };
}

export type AvisoLlegada = ReturnType<typeof crearAvisoLlegada>;

/**
 * Una carga de Inicio (`/turnos/` + `/recepcion/hoy/`). `ok` solo si las DOS respondieron en
 * esa misma carga; si una falló no se reutilizan datos de cargas anteriores. `gen` crece en
 * cada carga e `iniciadaMs` es la hora del teléfono al empezarla.
 */
export type CargaLlegada = {
  gen: number;
  /** Sesión efectiva del coordinador al empezar la carga. */
  sesion: number;
  ok: boolean;
  iniciadaMs: number;
  turnos: Turno[];
  recepcion: RecepcionHoy | null;
  desfaseMs: number;
};

/**
 * Última verificación antes del POST desde el emergente. Devuelve el turno a anunciar o
 * `null` (no se envía nada) si: la carga no es posterior al toque (`pedidoMs`), no es la
 * última, falló alguna de las dos consultas, la pantalla perdió el foco, cambió la sesión
 * (de la API o efectiva), hay un llamado/aviso de asistencia, o la cita ya no es elegible
 * con esos datos frescos (ventana, anunciada, en atención, otro horario del mismo id).
 */
export function turnoParaEnvioLlegada(e: {
  token: TokenLlegada;
  aviso: Pick<AvisoLlegada, 'vigente' | 'contexto' | 'sesion'>;
  carga: CargaLlegada | null | undefined;
  ultimaGen: number;
  pedidoMs: number;
  telefonoMs: number;
  enFoco: boolean;
  sesionApiVigente: boolean;
  bloqueado: boolean;
}): number | null {
  const { token, aviso, carga } = e;
  if (!carga || !carga.ok || carga.gen !== e.ultimaGen || carga.iniciadaMs < e.pedidoMs) return null;
  if (!e.enFoco || !e.sesionApiVigente || e.bloqueado || !aviso.vigente(token)) return null;
  if (carga.sesion !== token.sesion) return null;
  const citas = citasParaAvisoLlegada(
    carga.turnos,
    carga.recepcion,
    e.telefonoMs + carga.desfaseMs,
    e.telefonoMs,
    aviso.contexto(),
    aviso.sesion()
  );
  const cita = citas.find((c) => c.clave === token.clave);
  return cita && cita.turnoId === token.turnoId ? cita.turnoId : null;
}

/**
 * Resultado de un anuncio en pantalla, ligado al turno exacto (o al laboratorio con
 * `turnoId` null), a la sesión efectiva (`ctx`, p. ej. el prefijo de sesión) y al día
 * argentino.
 */
export type ResultadoLlegada = { turnoId: number | null; titulo: string; texto: string; ctx: string; dia: string };

/** `desfaseMs` = servidor − teléfono de `/recepcion/hoy/`; el día es el argentino del servidor. */
export function crearResultadoLlegada(
  turnoId: number | null,
  titulo: string,
  texto: string,
  ctx: string,
  desfaseMs: number,
  telefonoMs: number = Date.now()
): ResultadoLlegada {
  return { turnoId, titulo, texto, ctx, dia: fechaAR(telefonoMs + desfaseMs) };
}

/**
 * El resultado se muestra solo mientras sea de esta sesión y de este día y el turno siga
 * esperando: nunca «Esperá el llamado» con la consulta en atención, realizada, cancelada o
 * ausente, ni el de otro turno. Laboratorio: mientras siga en la fila.
 */
export function resultadoLlegadaVisible(
  r: ResultadoLlegada | null | undefined,
  ctx: string,
  ahoraServidorMs: number,
  turnos: Turno[],
  recepcion: RecepcionHoy | null | undefined
): boolean {
  if (!r || !ctx || r.ctx !== ctx || r.dia !== fechaAR(ahoraServidorMs)) return false;
  if (r.turnoId === null) return Boolean(recepcion?.lab);
  const t = turnos.find((x) => x.id === r.turnoId);
  if (!t || !['RESERVADO', 'CONFIRMADO'].includes(presentacion(t))) return false;
  return !itemDe(recepcion, t.id)?.en_curso;
}
