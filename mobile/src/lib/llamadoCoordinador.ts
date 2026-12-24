/**
 * TURNOS-M08d · Coordinación de llamados («Te están llamando» / «Ya voy») en la app paciente.
 *
 * Lógica pura (sin React Native ni imports en tiempo de ejecución) para probarla con red y
 * relojes simulados:
 * - Push, sondeo, retorno a primer plano y arranque en frío solo *piden* una consulta;
 *   nunca muestran nada por sí mismos. La alerta sale únicamente tras un
 *   GET /llamado-activo/ autorizado de la sesión vigente (paciente, institución correcta).
 * - Un solo GET a la vez; si llega otro pedido mientras tanto se repite al terminar
 *   (no se pierde un llamado nuevo ni se solapan consultas).
 * - El destino sale del GET, nunca del push ni del `tipo`.
 * - Cada alerta mostrada tiene su ficha: un botón «Ya voy» de una alerta vieja no hace nada.
 * - Un GET inactivo, incompleto, de otra institución o sin autorización cierra la alerta
 *   (sonido, vibración y ficha); nunca queda visible un destino viejo.
 * - «Ya voy» envía `llegada_id` + `llamado_en` con el ISO ORIGINAL del GET (sin pasar
 *   por Date) y la institución configurada solo si el GET la confirmó; nunca un cuerpo vacío.
 * - Cambio de sesión, rol o clínica: se invalida todo (respuestas tardías se descartan).
 */

export type LlamadoActivoRespuesta = {
  activo?: boolean;
  llegada_id?: unknown;
  destino?: unknown;
  tipo?: unknown;
  llamado_en?: unknown;
  institucion?: unknown;
};

export type CuerpoYaVoy = { llegada_id: number; llamado_en: string; institucion?: string };

export type AlertaLlamado = {
  clave: string;
  llegadaId: number;
  /** ISO tal cual lo entregó el GET (precisión de microsegundos intacta). */
  llamadoEn: string;
  destino: string;
  /** Código de institución a enviar en «Ya voy» ('' = no se envía). */
  institucion: string;
};

export type OrigenConsulta = 'sondeo' | 'push' | 'foco' | 'arranque' | 'reintento';

export type DepsCoordinador = {
  consultar: () => Promise<LlamadoActivoRespuesta>;
  confirmar: (cuerpo: CuerpoYaVoy) => Promise<unknown>;
  /** Captura la vigencia de la sesión (api.capturarVigenciaSesion). */
  capturarVigencia: () => () => boolean;
  /** Código de la institución configurada en la app (o vacío si no hay). */
  institucion: () => string;
  /** Muestra la alerta (sonido, vibración y aviso en pantalla). `onYaVoy` confirma esa ficha. */
  mostrar: (alerta: AlertaLlamado, onYaVoy: () => void) => void;
  /** Detiene sonido y vibración y quita el aviso en pantalla. */
  detener: () => void;
};

const ISO_RE =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})$/;

/**
 * Instante canónico de un ISO con zona: `segundosUTC.microsegundos`. Compara el instante
 * exacto (incluye microsegundos) sin depender del texto ni de la precisión de `Date`.
 * `null` si el texto no es un ISO con zona válido.
 */
export function instanteCanonico(iso: unknown): string | null {
  if (typeof iso !== 'string' || iso.length > 64) return null;
  const m = ISO_RE.exec(iso);
  if (!m) return null;
  const [, y, mo, d, h, mi, s, frac, zona] = m;
  const anio = Number(y);
  const mes = Number(mo);
  const dia = Number(d);
  const hora = Number(h);
  const min = Number(mi);
  const seg = Number(s);
  if (mes < 1 || mes > 12 || dia < 1 || dia > 31 || hora > 23 || min > 59 || seg > 59) return null;
  const base = Date.UTC(anio, mes - 1, dia, hora, min, seg);
  const check = new Date(base);
  if (check.getUTCDate() !== dia || check.getUTCMonth() !== mes - 1) return null;
  let offsetMin = 0;
  if (zona !== 'Z') {
    const signo = zona[0] === '-' ? -1 : 1;
    const oh = Number(zona.slice(1, 3));
    const om = Number(zona.slice(4, 6));
    if (oh > 14 || om > 59) return null;
    offsetMin = signo * (oh * 60 + om);
  }
  const segundosUtc = (base - offsetMin * 60_000) / 1000;
  const micros = (frac || '').padEnd(6, '0');
  return `${segundosUtc}.${micros}`;
}

/** Mismo instante (al microsegundo), aunque uno venga en -03:00 y otro en Z. */
export function mismoInstante(a: unknown, b: unknown): boolean {
  const ca = instanteCanonico(a);
  return ca !== null && ca === instanteCanonico(b);
}

function idPositivo(raw: unknown): number | null {
  return typeof raw === 'number' && Number.isInteger(raw) && raw > 0 && raw <= 2_147_483_647
    ? raw
    : null;
}

function normalizarInstitucion(v: string): string {
  return v.trim().toUpperCase();
}

/**
 * Datos mínimos de un push de llamado. Solo sirve para descartar avisos de otra
 * institución; nunca decide destino ni confirma nada.
 */
export function pushLlamadoDeOtraInstitucion(
  data: Record<string, unknown> | undefined,
  institucionConfigurada: string
): boolean {
  const inst = data?.institucion;
  if (typeof inst !== 'string' || !inst.trim() || !institucionConfigurada.trim()) return false;
  return normalizarInstitucion(inst) !== normalizarInstitucion(institucionConfigurada);
}

/**
 * Convierte la respuesta del GET en alerta válida o `null` (inactivo, incompleto o ajeno).
 * Contrato M08b (movil/views.py): `institucion` puede venir vacía si el servidor no tiene
 * código; entonces la alerta vale pero «Ya voy» no envía institución (el servidor rechaza
 * una institución que no puede comparar). Si ambos códigos existen y difieren: ajeno.
 */
export function alertaDesdeRespuesta(
  data: LlamadoActivoRespuesta | null | undefined,
  institucionConfigurada: string
): AlertaLlamado | null {
  if (!data || typeof data !== 'object' || data.activo !== true) return null;
  const llegadaId = idPositivo(data.llegada_id);
  const canon = instanteCanonico(data.llamado_en);
  if (!llegadaId || !canon || typeof data.llamado_en !== 'string') return null;
  const instGet = typeof data.institucion === 'string' ? normalizarInstitucion(data.institucion) : '';
  const instApp = normalizarInstitucion(institucionConfigurada || '');
  if (instGet && instApp && instGet !== instApp) return null;
  const destino = typeof data.destino === 'string' ? data.destino.trim().slice(0, 120) : '';
  return {
    clave: `${llegadaId}:${canon}`,
    llegadaId,
    llamadoEn: data.llamado_en,
    destino,
    // Solo si el GET confirmó la misma institución configurada.
    institucion: instGet && instApp ? institucionConfigurada.trim() : '',
  };
}

/** Cuerpo de «Ya voy»: siempre `llegada_id` + ISO original; nunca vacío. */
export function cuerpoYaVoy(alerta: AlertaLlamado): CuerpoYaVoy {
  const cuerpo: CuerpoYaVoy = { llegada_id: alerta.llegadaId, llamado_en: alerta.llamadoEn };
  if (alerta.institucion) cuerpo.institucion = alerta.institucion;
  return cuerpo;
}

export type CoordinadorLlamados = {
  /** Pide una consulta autorizada; se agrupa con la que esté en curso. */
  solicitar: (origen: OrigenConsulta) => Promise<void>;
  /** Cambio de sesión, rol o clínica: descarta todo lo anterior. */
  reiniciar: () => void;
  /** Hay una alerta de llamado en pantalla. */
  alertaActiva: () => boolean;
  /** Clave del llamado en pantalla (pruebas y diagnóstico). */
  claveActual: () => string | null;
};

function estadoHttp(error: unknown): number | null {
  const s = (error as { status?: unknown } | null)?.status;
  return typeof s === 'number' ? s : null;
}

export function crearCoordinadorLlamados(deps: DepsCoordinador): CoordinadorLlamados {
  let generacion = 0;
  let enCurso: Promise<void> | null = null;
  let repetir = false;
  let fichas = 0;
  let actual: { alerta: AlertaLlamado; ficha: number } | null = null;
  /** POST «Ya voy» en vuelo: el token evita que un `finally` viejo toque uno nuevo. */
  let confirmando: { clave: string; token: object } | null = null;
  /** Claves ya confirmadas en esta sesión (p. ej. ventanilla sigue en LLAMADO tras «Ya voy»). */
  let silenciadas = new Set<string>();

  /** Quita la alerta visible y anula su ficha (el botón viejo deja de funcionar). */
  const cerrarActual = () => {
    if (!actual) return;
    actual = null;
    deps.detener();
  };

  const yaVoy = (ficha: number, gen: number, vigente: () => boolean) => {
    // Ficha vieja (otro llamado, alerta cerrada u otra sesión): no hace nada.
    if (gen !== generacion || !actual || actual.ficha !== ficha) return;
    if (!vigente()) {
      cerrarActual();
      return;
    }
    const alerta = actual.alerta;
    if (confirmando?.clave === alerta.clave) return;
    const token = {};
    confirmando = { clave: alerta.clave, token };
    deps.detener();
    const terminar = (silenciar: boolean) => {
      if (gen !== generacion || !vigente()) return;
      if (silenciar) silenciadas.add(alerta.clave);
      if (actual?.ficha === ficha) actual = null;
    };
    void deps
      .confirmar(cuerpoYaVoy(alerta))
      .then(
        () => terminar(true),
        (error: unknown) => {
          const estado = estadoHttp(error);
          // Ese llamado ya no está vigente: no se insiste. Otro fallo (red, servidor)
          // no silencia: la próxima consulta lo vuelve a mostrar para reintentar.
          terminar(estado === 409 || estado === 400);
        }
      )
      .finally(() => {
        if (confirmando?.token === token) confirmando = null;
        // Puede haber un llamado nuevo, o reintentar el que falló (solo esta sesión).
        if (gen === generacion) void solicitar('reintento');
      });
  };

  const consultarUnaVez = async () => {
    const gen = generacion;
    const vigente = deps.capturarVigencia();
    if (!vigente()) {
      cerrarActual();
      return;
    }
    let data: LlamadoActivoRespuesta;
    try {
      data = await deps.consultar();
    } catch (error) {
      if (gen !== generacion) return;
      const estado = estadoHttp(error);
      // Sin autorización o sesión cambiada: nada del llamado anterior queda visible.
      // Fallo de red: se conserva y el próximo pedido reintenta.
      if (!vigente() || estado === 401 || estado === 403 || estado === 0) cerrarActual();
      return;
    }
    // Respuesta de otra sesión, rol o clínica: se descarta.
    if (gen !== generacion) return;
    if (!vigente()) {
      cerrarActual();
      return;
    }
    const alerta = alertaDesdeRespuesta(data, deps.institucion());
    // Inactivo, incompleto u otra institución: se cierra lo que hubiera en pantalla.
    if (!alerta) {
      cerrarActual();
      return;
    }
    if (confirmando?.clave === alerta.clave) return;
    // Ya confirmado en esta sesión: no vuelve a sonar, y ningún otro destino queda visible.
    if (silenciadas.has(alerta.clave)) {
      cerrarActual();
      return;
    }
    if (actual && actual.alerta.clave === alerta.clave && actual.alerta.destino === alerta.destino) {
      return; // ya está en pantalla
    }
    // Llamado distinto: se cortan sonido y vibración del anterior antes del nuevo.
    cerrarActual();
    const ficha = ++fichas;
    actual = { alerta, ficha };
    deps.mostrar(alerta, () => yaVoy(ficha, gen, vigente));
  };

  const solicitar = (_origen: OrigenConsulta): Promise<void> => {
    if (enCurso) {
      repetir = true;
      return enCurso;
    }
    enCurso = (async () => {
      try {
        do {
          repetir = false;
          await consultarUnaVez();
        } while (repetir);
      } finally {
        enCurso = null;
      }
    })();
    return enCurso;
  };

  return {
    solicitar,
    reiniciar: () => {
      generacion++;
      repetir = false;
      confirmando = null;
      silenciadas = new Set();
      cerrarActual();
    },
    alertaActiva: () => actual !== null,
    claveActual: () => actual?.alerta.clave ?? null,
  };
}
