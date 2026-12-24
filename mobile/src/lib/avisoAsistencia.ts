import type { AvisoAsistencia, Turno } from './types';

/**
 * TURNOS-M07c: avisos de asistencia del paciente según `aviso_asistencia` (M07a).
 * Lógica pura (sin red ni React) para Inicio, Mis turnos, detalle y estudios.
 * El servidor decide elegibilidad y acciones; la app solo las muestra mientras la
 * ventana siga abierta según la hora del SERVIDOR (`hora_referencia`) y Buenos Aires,
 * aunque el celular tenga otro reloj o huso. Servidores anteriores (sin el objeto)
 * conservan el comportamiento previo.
 */

export type TipoAviso = 'PRESENCIAL' | 'PAGADO_APP';
export type RespuestaAsistencia = 'ASISTIRE' | 'NO_ASISTIRE';

/** Argentina no tiene horario de verano: UTC−3 fijo. */
const OFFSET_BA_MS = -3 * 3600 * 1000;

function ms(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const v = Date.parse(iso);
  return Number.isFinite(v) ? v : null;
}

/** Objeto de aviso válido (tipo conocido y fechas legibles); `null` = legacy o servidor anterior. */
export function avisoDe(t: Turno | null | undefined): AvisoAsistencia | null {
  const a = t?.aviso_asistencia;
  if (!a || typeof a !== 'object') return null;
  if (a.tipo !== 'PRESENCIAL' && a.tipo !== 'PAGADO_APP') return null;
  if (ms(a.apertura) === null || ms(a.cierre) === null) return null;
  return a;
}

export function tipoAviso(t: Turno | null | undefined): TipoAviso | null {
  return avisoDe(t)?.tipo ?? null;
}

/**
 * Desfase servidor − teléfono (ms) a partir de `hora_referencia` del primer aviso.
 * Sin avisos (legacy/servidor anterior) → 0: se usa el reloj del teléfono como antes.
 */
export function desfaseAvisos(turnos: (Turno | null | undefined)[], recibidoEnMs: number): number {
  for (const t of turnos) {
    const ref = ms(avisoDe(t)?.hora_referencia);
    if (ref !== null) return ref - recibidoEnMs;
  }
  return 0;
}

/** Fecha calendario de Buenos Aires (`AAAA-MM-DD`) de un instante. */
export function fechaBA(instanteMs: number): string {
  return new Date(instanteMs + OFFSET_BA_MS).toISOString().slice(0, 10);
}

/** «10:30» en hora de Buenos Aires, sin depender del huso del teléfono. */
export function horaBA(iso: string): string {
  const v = ms(iso);
  if (v === null) return '';
  return new Date(v + OFFSET_BA_MS).toISOString().slice(11, 16);
}

/** El turno es mañana (calendario de Buenos Aires) respecto de `ahoraServidorMs`. */
export function esVisperaBA(inicioIso: string, ahoraServidorMs: number): boolean {
  const inicio = ms(inicioIso);
  if (inicio === null) return false;
  return fechaBA(inicio) === fechaBA(ahoraServidorMs + 24 * 3600 * 1000);
}

/** Ventana abierta: `apertura <= ahora < cierre` (hora del servidor, al segundo). */
export function enVentana(a: AvisoAsistencia, ahoraServidorMs: number): boolean {
  const ap = ms(a.apertura);
  const ci = ms(a.cierre);
  if (ap === null || ci === null) return false;
  const ahora = Math.floor(ahoraServidorMs / 1000) * 1000;
  return ap <= ahora && ahora < ci;
}

function cerradaParaPaciente(t: Turno): boolean {
  const e = t.estado_presentacion || t.estado;
  return e === 'EN_ATENCION' || e === 'REALIZADO' || e === 'CANCELADO' || e === 'NO_ASISTIO';
}

/**
 * Respuestas que se ofrecen («Sí, asistiré» / «No asistiré»): solo PRESENCIAL, si el
 * servidor informó elegibilidad y acciones, la ventana sigue abierta, no hay propuesta
 * de secretaría pendiente y la consulta no está en curso.
 */
export function respuestasDisponibles(t: Turno, ahoraServidorMs: number): RespuestaAsistencia[] {
  const a = avisoDe(t);
  if (!a || a.tipo !== 'PRESENCIAL' || !a.elegible || a.respondido) return [];
  if (t.requiere_aceptacion_paciente || cerradaParaPaciente(t)) return [];
  if (!enVentana(a, ahoraServidorMs)) return [];
  const acciones = Array.isArray(a.acciones) ? a.acciones : [];
  return (['ASISTIRE', 'NO_ASISTIRE'] as const).filter((x) => acciones.includes(x));
}

/** Recordatorio de la víspera de una consulta abonada por la app (nunca el día del turno). */
export function recordatorioPagado(t: Turno, ahoraServidorMs: number): boolean {
  const a = avisoDe(t);
  if (!a || a.tipo !== 'PAGADO_APP' || !a.elegible) return false;
  if (cerradaParaPaciente(t)) return false;
  return enVentana(a, ahoraServidorMs) && esVisperaBA(t.fecha_hora_inicio, ahoraServidorMs);
}

/**
 * «Cambiar horario» desde el recordatorio de la víspera: solo si el servidor lo ofreció
 * (`REAGENDAR`), la consulta sigue reprogramable y no venció `reagendar_hasta`
 * (14:00:00 hábil anterior, inclusive). Sin propuesta de secretaría pendiente.
 */
export function puedeReagendarDesdeAviso(t: Turno, ahoraServidorMs: number): boolean {
  const a = avisoDe(t);
  if (!a || !recordatorioPagado(t, ahoraServidorMs)) return false;
  if (t.requiere_aceptacion_paciente || !t.puede_reprogramar) return false;
  if (!(Array.isArray(a.acciones) && a.acciones.includes('REAGENDAR'))) return false;
  const limite = ms(a.reagendar_hasta);
  if (limite === null) return false;
  return Math.floor(ahoraServidorMs / 1000) * 1000 <= limite;
}

/** Hay que avisar (emergente) por este turno ahora. */
export function avisoPresentable(t: Turno, ahoraServidorMs: number): boolean {
  return respuestasDisponibles(t, ahoraServidorMs).length > 0 || recordatorioPagado(t, ahoraServidorMs);
}

/** Turno de estudio (la indicación se conserva al liberar el horario). */
export function esTurnoEstudio(t: Turno): boolean {
  return t.tipo === 'ESTUDIO' || Boolean(t.viene_de_pedido_estudio) || Boolean(t.estudio_complementario?.id);
}

/**
 * Instantes del TELÉFONO en que hay que volver a pedir datos aunque la revisión del
 * servidor no cambie: apertura y cierre de cada aviso, primer segundo fuera de
 * `reagendar_hasta` y de `reprogramar_hasta`. Se convierten con el desfase del servidor.
 */
export function instantesRefresco(turnos: (Turno | null | undefined)[], desfaseMs: number): number[] {
  const out: number[] = [];
  for (const t of turnos) {
    if (!t) continue;
    const a = avisoDe(t);
    if (a) {
      for (const v of [ms(a.apertura), ms(a.cierre)]) if (v !== null) out.push(v - desfaseMs);
      const r = ms(a.reagendar_hasta);
      if (r !== null) out.push(r + 1000 - desfaseMs);
    }
    const lim = ms(t.reprogramar_hasta);
    if (lim !== null) out.push(lim + 1000 - desfaseMs);
  }
  return out;
}

/** Próximo instante estrictamente posterior a `desdeMs` (o `null`). */
export function proximoInstante(instantes: number[], desdeMs: number): number | null {
  let p: number | null = null;
  for (const v of instantes) if (Number.isFinite(v) && v > desdeMs && (p === null || v < p)) p = v;
  return p;
}

/** Algún instante cayó en `(desdeMs, hastaMs]` (p. ej. mientras la app estuvo en segundo plano). */
export function cruzoInstante(instantes: number[], desdeMs: number, hastaMs: number): boolean {
  return instantes.some((v) => Number.isFinite(v) && v > desdeMs && v <= hastaMs);
}

/** Cuerpo exacto del POST `respuesta-asistencia/`. `NO_ASISTIRE` exige confirmación explícita. */
export function cuerpoRespuesta(
  t: Turno,
  respuesta: RespuestaAsistencia,
  liberacionConfirmada: boolean
): { respuesta: RespuestaAsistencia; inicio: string; confirmar_liberacion: boolean } {
  if (respuesta === 'NO_ASISTIRE' && !liberacionConfirmada) {
    throw new Error('Confirmá que querés liberar el horario.');
  }
  return {
    respuesta,
    // Hora ISO original del turno tal como la informó el servidor (detecta cambios de horario).
    inicio: t.fecha_hora_inicio,
    confirmar_liberacion: respuesta === 'NO_ASISTIRE',
  };
}

/** Texto de confirmación antes de liberar (aclara que la indicación del estudio se conserva). */
export function textoConfirmarLiberacion(t: Turno): string {
  const base =
    'Si confirmás, el turno se cancela y el horario queda libre para otra persona. Esta acción no se puede deshacer desde la app.';
  return esTurnoEstudio(t)
    ? `${base}\n\nLa indicación del estudio se conserva: podés pedir un nuevo turno a secretaría.`
    : base;
}

/** Mensaje tras una respuesta aceptada (también si ya estaba aplicada). */
export function textoRespuestaOk(t: Turno, respuesta: RespuestaAsistencia): { titulo: string; texto: string } {
  if (respuesta === 'ASISTIRE') {
    return { titulo: '¡Gracias!', texto: 'Tu asistencia quedó confirmada. Te esperamos.' };
  }
  return {
    titulo: 'Horario liberado',
    texto: esTurnoEstudio(t)
      ? 'Avisaste que no vas a asistir. La indicación del estudio sigue vigente: pedí un nuevo turno cuando puedas.'
      : 'Avisaste que no vas a asistir. Si querés otro turno, podés sacarlo cuando quieras.',
  };
}

/** Título del emergente sin decir «mañana» el día del turno. */
export function tituloAviso(t: Turno, ahoraServidorMs: number): string {
  const consulta = tipoAviso(t) === 'PAGADO_APP' ? 'tu consulta' : esTurnoEstudio(t) ? 'un estudio' : 'un turno';
  if (esVisperaBA(t.fecha_hora_inicio, ahoraServidorMs)) return `Mañana tenés ${consulta}`;
  const inicio = ms(t.fecha_hora_inicio);
  if (inicio !== null && fechaBA(inicio) === fechaBA(ahoraServidorMs)) return `Hoy tenés ${consulta}`;
  return `Tenés ${consulta} próximamente`;
}

/**
 * Qué decir en la tarjeta del próximo turno para turnos con aviso (M07a). `null` = legacy:
 * la pantalla conserva su lógica previa. Nunca pide «Confirmar turno» ni «Confirmar
 * asistencia» por los endpoints genéricos para estos turnos.
 */
export function accionTarjetaAviso(
  t: Turno,
  ahoraServidorMs: number
): { texto: string; boton: string; secundario: boolean } | null {
  const a = avisoDe(t);
  if (!a) return null;
  if (t.requiere_aceptacion_paciente) {
    return { texto: 'Secretaría propuso un nuevo horario: aceptalo o rechazalo.', boton: 'Ver nuevo horario', secundario: false };
  }
  if (a.tipo === 'PRESENCIAL') {
    if (respuestasDisponibles(t, ahoraServidorMs).length) {
      return { texto: 'Avisanos si vas a asistir: «Sí, asistiré» o «No asistiré».', boton: 'Responder asistencia', secundario: false };
    }
    if (a.respondido || t.asistencia_confirmada_en) {
      return { texto: 'Ya confirmaste tu asistencia. Te esperamos.', boton: 'Ver detalle', secundario: true };
    }
    const ap = ms(a.apertura);
    if (ap !== null && Math.floor(ahoraServidorMs / 1000) * 1000 < ap) {
      return {
        texto: 'Desde las 12:00 del día anterior vas a poder avisar si asistís. Para cambiarlo, comunicate con secretaría.',
        boton: 'Ver detalle',
        secundario: true,
      };
    }
    return { texto: 'Te esperamos. Para cambiar este turno, comunicate con secretaría.', boton: 'Ver detalle', secundario: true };
  }
  if (recordatorioPagado(t, ahoraServidorMs)) {
    return { texto: 'Mañana es tu consulta. Ya está abonada y confirmada: no hace falta que confirmes.', boton: 'Ver detalle', secundario: true };
  }
  return { texto: 'Tu consulta está abonada y confirmada. Te vamos a recordar el turno.', boton: 'Ver detalle', secundario: true };
}

// ---------------------------------------------------------------------------
// Coordinación de avisos (en memoria; nada se persiste).
// ---------------------------------------------------------------------------

export type CandidatoAviso = { clave: string; turno: Turno; clase: 'PRESENCIAL' | 'PAGADO_APP' | 'LEGACY' };
export type TokenRespuesta = { clave: string; contexto: string; epoca: number };

/** Clave: contexto (clínica:usuario:rol) + sesión + turno + horario (normalizado al segundo) + clase. */
export function claveAviso(contexto: string, sesion: number, t: Turno, clase: string): string {
  const inicio = ms(t.fecha_hora_inicio);
  const seg = inicio === null ? t.fecha_hora_inicio : String(Math.floor(inicio / 1000));
  return `${contexto}|${sesion}|${t.id}|${seg}|${clase}`;
}

/**
 * Coordina los emergentes de asistencia: de a uno, sin repetir por sesión/usuario/
 * clínica/turno/horario, sin superponerse con respuestas en vuelo y descartando
 * respuestas que vuelven en otro contexto (cambio de sesión, usuario o clínica).
 */
export function crearCoordinadorAvisos() {
  let contexto = '';
  let sesion = 0;
  let epoca = 0;
  let activa: string | null = null;
  const mostrados = new Set<string>();
  const enVuelo = new Set<string>();

  return {
    /** Nuevo contexto (login, cambio de usuario o clínica): olvida todo y anula lo en vuelo. */
    cambiarContexto(nuevo: string) {
      if (nuevo === contexto) return;
      contexto = nuevo;
      sesion += 1;
      epoca += 1;
      activa = null;
      mostrados.clear();
      enVuelo.clear();
    },
    contexto: () => contexto,
    hayActiva: () => activa !== null,
    ocupado: () => activa !== null || enVuelo.size > 0,
    /**
     * Próximo aviso a mostrar (el turno más cercano), o `null` si hay uno abierto, una
     * respuesta en vuelo, falta contexto o ya se mostraron todos.
     * `legacy`: turno de mañana del flujo anterior (servidores/turnos sin aviso).
     */
    siguiente(turnos: Turno[], ahoraServidorMs: number, legacy?: Turno | null): CandidatoAviso | null {
      if (!contexto || activa !== null || enVuelo.size > 0) return null;
      const candidatos: CandidatoAviso[] = [];
      for (const t of turnos) {
        if (respuestasDisponibles(t, ahoraServidorMs).length) {
          candidatos.push({ clave: claveAviso(contexto, sesion, t, 'PRESENCIAL'), turno: t, clase: 'PRESENCIAL' });
        } else if (recordatorioPagado(t, ahoraServidorMs)) {
          candidatos.push({ clave: claveAviso(contexto, sesion, t, 'PAGADO_APP'), turno: t, clase: 'PAGADO_APP' });
        }
      }
      if (legacy && !avisoDe(legacy)) {
        candidatos.push({ clave: claveAviso(contexto, sesion, legacy, 'LEGACY'), turno: legacy, clase: 'LEGACY' });
      }
      candidatos.sort(
        (a, b) => (ms(a.turno.fecha_hora_inicio) ?? 0) - (ms(b.turno.fecha_hora_inicio) ?? 0) || a.turno.id - b.turno.id
      );
      return candidatos.find((c) => !mostrados.has(c.clave)) ?? null;
    },
    /** Marca el aviso como abierto (y ya mostrado en esta sesión). */
    abrir(clave: string): boolean {
      if (activa !== null || !clave.startsWith(`${contexto}|${sesion}|`)) return false;
      mostrados.add(clave);
      activa = clave;
      return true;
    },
    cerrar(clave?: string) {
      if (clave === undefined || clave === activa) activa = null;
    },
    /**
     * M08d: el aviso quedó tapado por un llamado posterior (o caducó) y sus botones no se
     * usan: se cierra y vuelve a ofrecerse más tarde en esta sesión.
     */
    olvidar(clave: string) {
      mostrados.delete(clave);
      if (clave === activa) activa = null;
    },
    /** Reserva el envío; `null` si ya hay uno en vuelo para ese aviso (evita doble envío). */
    iniciarRespuesta(clave: string): TokenRespuesta | null {
      if (!contexto || enVuelo.has(clave)) return null;
      enVuelo.add(clave);
      return { clave, contexto, epoca };
    },
    /** La respuesta pertenece todavía al mismo contexto/sesión. */
    vigente(token: TokenRespuesta): boolean {
      return token.contexto === contexto && token.epoca === epoca;
    },
    terminarRespuesta(token: TokenRespuesta) {
      if (token.epoca === epoca) enVuelo.delete(token.clave);
    },
  };
}

export type CoordinadorAvisos = ReturnType<typeof crearCoordinadorAvisos>;

// ---------------------------------------------------------------------------
// TURNOS-M08d: aviso de asistencia en Inicio controlado por React (no Alert nativo),
// para que el llamado validado («Ya voy») siempre lo retire. Lógica pura, en memoria.
// ---------------------------------------------------------------------------

/**
 * El candidato sigue vigente con los datos más nuevos: mismo turno y mismo horario y, según
 * la clase, todavía se puede responder (PRESENCIAL, opcionalmente con esa respuesta), sigue
 * el recordatorio pagado o sigue siendo el turno de mañana sin respuesta (LEGACY).
 */
export function candidatoVigente(
  c: CandidatoAviso,
  turnos: Turno[],
  ahoraServidorMs: number,
  legacy?: Turno | null,
  respuesta?: RespuestaAsistencia
): boolean {
  const mismo = (t: Turno | null | undefined) =>
    Boolean(t) && t!.id === c.turno.id && ms(t!.fecha_hora_inicio) === ms(c.turno.fecha_hora_inicio);
  if (c.clase === 'LEGACY') return mismo(legacy) && !avisoDe(legacy);
  const t = turnos.find((x) => x.id === c.turno.id);
  if (!t || !mismo(t)) return false;
  if (c.clase === 'PAGADO_APP') return recordatorioPagado(t, ahoraServidorMs);
  const disponibles = respuestasDisponibles(t, ahoraServidorMs);
  return respuesta ? disponibles.includes(respuesta) : disponibles.length > 0;
}

export type BotonPanel = {
  id: string;
  texto: string;
  variante?: 'primary' | 'secondary' | 'ghost' | 'danger';
};

/** PREGUNTA y CONFIRMACION exigen respuesta del paciente; RESULTADO solo informa. */
export type ClasePanel = 'PREGUNTA' | 'CONFIRMACION' | 'RESULTADO';

export type PanelAsistencia = {
  /** Único por aparición: un botón de un panel anterior nunca coincide. */
  id: number;
  clase: ClasePanel;
  /** Aviso del coordinador (null en resultados del flujo anterior). */
  clave: string | null;
  contexto: string;
  titulo: string;
  texto: string;
  botones: BotonPanel[];
  /** Botón equivalente a cerrar el aviso (atrás de Android). */
  cancelar: string;
};

export type TomaPanel =
  | { tipo: 'EJECUTAR'; panel: PanelAsistencia }
  | { tipo: 'RETIRADO'; clave: string | null };

/**
 * Un solo aviso de asistencia visible a la vez en Inicio. Cede siempre al llamado: retira
 * pregunta o confirmación (devuelve su clave para olvidarla y volver a ofrecerla) sin
 * enviar nada; un resultado (respuesta ya enviada) se conserva y se muestra después.
 */
export function crearPanelAsistencia() {
  let seq = 0;
  let actual: PanelAsistencia | null = null;
  const retirarPregunta = (): string | null => {
    if (!actual || actual.clase === 'RESULTADO') return null;
    const clave = actual.clave;
    actual = null;
    seq += 1;
    return clave;
  };
  return {
    actual: () => actual,
    mostrar(p: Omit<PanelAsistencia, 'id'>): PanelAsistencia {
      seq += 1;
      actual = { ...p, id: seq };
      return actual;
    },
    /**
     * Toque de un botón. `null`: botón de un panel ya retirado o segundo toque (nada).
     * RETIRADO: el panel visible ya no vale (llamado, sesión, clínica o caducado): se quita
     * sin ejecutar. EJECUTAR: se consume el panel (el doble toque queda inerte).
     */
    tomar(id: number, contexto: string, vigente: boolean): TomaPanel | null {
      if (!actual || actual.id !== id) return null;
      if (!vigente || actual.contexto !== contexto) {
        const clave = actual.clase === 'RESULTADO' ? null : actual.clave;
        actual = null;
        seq += 1;
        return { tipo: 'RETIRADO', clave };
      }
      const panel = actual;
      actual = null;
      seq += 1;
      return { tipo: 'EJECUTAR', panel };
    },
    /** Llegó un llamado validado (o Inicio perdió el foco). */
    ceder: retirarPregunta,
    /** Pregunta o confirmación caducada con datos nuevos (`vigente(clave)` falso): se retira. */
    revalidar(vigente: (clave: string | null) => boolean): string | null {
      if (!actual || actual.clase === 'RESULTADO' || vigente(actual.clave)) return null;
      return retirarPregunta();
    },
    /** Cambio de sesión, usuario o clínica: nada del aviso anterior sobrevive. */
    limpiar() {
      actual = null;
      seq += 1;
    },
  };
}

export type PanelAsistenciaCtl = ReturnType<typeof crearPanelAsistencia>;

/**
 * Evita superponer refrescos: si hay uno en curso, encola UNO más al terminar (para no
 * aplicar datos anteriores a una acción) y devuelve esa promesa. El encolado corre la
 * función del último pedido.
 */
export function crearCoalescedor<T>() {
  let actual: Promise<T> | null = null;
  let siguiente: Promise<T> | null = null;
  let ultimaFn: (() => Promise<T>) | null = null;
  const correr = (fn: () => Promise<T>): Promise<T> => {
    const p = fn().finally(() => {
      if (actual === p) actual = null;
    });
    actual = p;
    return p;
  };
  return (fn: () => Promise<T>): Promise<T> => {
    ultimaFn = fn;
    if (siguiente) return siguiente;
    if (!actual) return correr(fn);
    siguiente = actual
      .catch(() => undefined)
      .then(() => {
        siguiente = null;
        return correr(ultimaFn ?? fn);
      });
    return siguiente;
  };
}
