/**
 * TURNOS-M06: lógica pura de la reserva de consultas con transferencia al CBU del
 * médico (paciente) y de la bandeja de verificación (médico / secretaría).
 *
 * Sin imports de runtime (se prueba transpilado aislado). El servidor es la fuente
 * de verdad de permisos, estados, montos y plazos: acá solo se decide qué mostrar.
 */

// ------------------------------------------------------------------ tipos (API M05)

export type EstadoReservaCbu =
  | 'PENDIENTE_COMPROBANTE'
  | 'EN_REVISION'
  | 'CORRECCION'
  | 'CONFIRMADA'
  | 'DESCARTADA'
  | 'VENCIDA';

export interface MedicoCbu {
  id: number;
  nombre: string;
  especialidad_id: number | null;
  especialidad: string;
  importe: string;
  moneda: string;
  origen_precio: string;
  cobertura_no_atendida: boolean;
  /** TURNOS-M06c: días hábiles completos que pide el médico (≥ 2). */
  anticipacion_minima_dias_habiles?: number;
  /** Primera fecha permitida "YYYY-MM-DD" (hora de Argentina), calculada por el servidor. */
  fecha_minima_reserva?: string | null;
  /** Legado (servidores anteriores a M06c): solo para el texto de compatibilidad. */
  anticipacion_minima_horas?: number;
  /** 0 = lunes … 6 = domingo (mismo criterio que la agenda del servidor). */
  dias_semana: number[];
}

export interface MedicosCbuRespuesta {
  disponible: boolean;
  mensaje: string;
  fecha_servidor?: string;
  medicos: MedicoCbu[];
}

export interface SlotsCbuRespuesta {
  fecha: string;
  fecha_servidor?: string;
  anticipacion_minima_dias_habiles?: number;
  fecha_minima_reserva?: string | null;
  slots: SlotCbu[];
}

export interface SlotCbu {
  horario_id: number;
  inicio: string;
  fin: string;
  duracion_min: number;
}

export interface CondicionesCbu {
  version: string;
  hash: string;
  titulo: string;
  clausulas: { numero: number; texto: string }[];
  aviso_piloto: string;
  aviso_obra_social: string;
  requiere_aceptacion: boolean;
}

export interface CotizacionCbu {
  cotizacion: string;
  vence_en: string;
  medico_id: number;
  horario_id: number;
  inicio: string;
  fin: string;
  importe: string;
  moneda: string;
  origen_precio: string;
  cobertura_no_atendida: boolean;
  modalidad: string;
  medio_pago: string;
  pago_total: boolean;
  factura_obra_social: boolean;
  aviso_obra_social: string;
  plazo_comprobante_horas: number;
  condiciones: CondicionesCbu;
}

export interface ReservaPacienteCbu {
  id: number;
  estado: EstadoReservaCbu | string;
  medico: { id: number; nombre: string; especialidad: string };
  fecha_hora_inicio: string;
  fecha_hora_fin: string;
  importe: string;
  moneda: string;
  vence_en: string | null;
  fecha_servidor: string;
  motivo: string;
  /** Recibo: turno ORIGINAL de la confirmación. */
  turno_id: number | null;
  /** M06 (aditivo): turno vigente tras reprogramaciones; servidores M05 no lo envían. */
  turno_vigente_id?: number | null;
  puede_cargar_comprobante: boolean;
  comprobantes_cargados: number | null;
  condiciones_version: string;
  transferencia: { cbu: string; titular: string; importe: string; moneda: string } | null;
}

export interface ReservaVerificacionCbu {
  id: number;
  estado: EstadoReservaCbu | string;
  medico_id: number;
  /** M06 (aditivo). */
  medico_nombre?: string;
  paciente: string;
  fecha_hora_inicio: string;
  importe: string;
  moneda: string;
  sede: string;
  comprobantes: number;
  ultima_version: number | null;
  motivo: string;
  turno_id: number | null;
  fecha_servidor: string;
}

// ------------------------------------------------------------------ textos

export const MSG_SOLO_TRANSFERENCIA =
  'Durante el piloto, desde la app solo se acepta transferencia al CBU del profesional. ' +
  'No se aceptan efectivo, Mercado Pago ni otros medios.';
export const MSG_NO_FACTURA_OS =
  'La consulta es particular: no se factura a tu obra social ni se requiere su autorización.';
export const MSG_COBERTURA_NO_ATENDIDA =
  'Este profesional no atiende tu cobertura, pero podés atenderte como particular.';
export const MSG_PRECIO_ESPECIAL = 'Se aplica un precio especial según tu cobertura.';
export const MSG_HORARIO_RETENIDO =
  'Horario retenido: todavía NO es un turno confirmado. Se confirma cuando verifiquemos tu transferencia.';
export const MSG_TURNO_CONFIRMADO = 'Turno confirmado. Ya figura en «Mis turnos».';
export const MSG_EN_REVISION =
  'Recibimos tu comprobante y lo estamos revisando. No hagas otra transferencia: tu horario sigue retenido.';
export const MSG_VENCIDA =
  'Venció el plazo para enviar el comprobante y el horario se liberó. Si querés, elegí otro horario.';
export const MSG_DESCARTADA = 'La reserva fue descartada y el horario se liberó.';
export const MSG_CORRECCION =
  'Revisá el motivo y enviá un nuevo comprobante de la misma transferencia. No transfieras de nuevo: tu horario sigue retenido.';
export const MSG_ACEPTAR_CONDICIONES = 'Para retener el horario tenés que leer y aceptar las condiciones.';
export const MSG_RECOTIZAR = 'El precio o las condiciones cambiaron. Revisá la nueva cotización.';
export const MSG_PLAZO_ACTUALIZADO =
  'El plazo para reservar con este profesional cambió. Actualizamos los días disponibles: elegí de nuevo.';
export const MSG_PUSH_NO_GARANTIZADO =
  'El estado se actualiza en esta pantalla y en «Mis pagos». Los avisos de la app pueden demorarse o no llegar.';
export const MSG_SESION_CAMBIO = 'La sesión cambió. Volvé a consultar.';
export const MSG_COPIAR = 'Mantené presionado el CBU o el titular para copiarlos.';

export const MAX_BYTES_COMPROBANTE = 8 * 1024 * 1024;
export const MIN_LADO_COMPROBANTE = 200;
export const TIPOS_COMPROBANTE = ['image/jpeg', 'image/png'] as const;
export const INTERVALO_SYNC_MS = 15000;

// ------------------------------------------------------------------ importes y fechas

/** Importe decimal del servidor ("10000.50") → "$ 10.000,50" (sin centavos si son 0). */
export function importeArs(valor: string | number | null | undefined): string {
  const texto = String(valor ?? '').trim();
  const m = /^(\d{1,12})(?:\.(\d{1,2}))?$/.exec(texto);
  if (!m) return '—';
  const entero = m[1].replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const dec = (m[2] || '').padEnd(2, '0');
  return dec === '00' ? `$ ${entero}` : `$ ${entero},${dec}`;
}

const ARG_OFFSET_MS = -3 * 60 * 60 * 1000; // Argentina: UTC−3 sin horario de verano.
const DIAS = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const dos = (n: number) => String(n).padStart(2, '0');

function partesArg(iso: string) {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  const d = new Date(ms + ARG_OFFSET_MS);
  return {
    dia: d.getUTCDay(),
    fecha: d.getUTCDate(),
    mes: d.getUTCMonth(),
    anio: d.getUTCFullYear(),
    hh: d.getUTCHours(),
    mm: d.getUTCMinutes(),
  };
}

/** "martes 12 mar · 09:00 h" en horario de Argentina, sin depender del huso del teléfono. */
export function fechaHoraArg(iso: string | null | undefined): string {
  const p = iso ? partesArg(iso) : null;
  if (!p) return '—';
  return `${DIAS[p.dia]} ${p.fecha} ${MESES[p.mes]} · ${dos(p.hh)}:${dos(p.mm)} h`;
}

/** "09:00" en horario de Argentina. */
export function horaArg(iso: string | null | undefined): string {
  const p = iso ? partesArg(iso) : null;
  return p ? `${dos(p.hh)}:${dos(p.mm)}` : '—';
}

/** Desfase reloj del servidor − reloj del teléfono, medido al recibir la respuesta. */
export function desfaseServidor(fechaServidor: string | null | undefined, recibidoEnMs: number): number {
  const srv = Date.parse(String(fechaServidor ?? ''));
  return Number.isFinite(srv) ? srv - recibidoEnMs : 0;
}

/** Milisegundos que faltan para ``venceEn`` según la hora del servidor (≥ 0). */
export function restanteMs(venceEn: string | null | undefined, desfaseMs: number, ahoraTelefonoMs: number): number {
  const vence = Date.parse(String(venceEn ?? ''));
  if (!Number.isFinite(vence)) return 0;
  return Math.max(0, vence - (ahoraTelefonoMs + desfaseMs));
}

/** "1 h 05 min" / "4 min 09 s" / "0 s". */
export function formatoRestante(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h} h ${dos(m)} min`;
  if (m > 0) return `${m} min ${dos(s)} s`;
  return `${s} s`;
}

// ------------------------------------------------------------------ elegibilidad y agenda

/** Día de semana del servidor (0 = lunes) para una fecha "YYYY-MM-DD". */
export function diaSemanaServidor(fechaKey: string): number {
  const [y, mo, d] = fechaKey.split('-').map(Number);
  const js = new Date(Date.UTC(y, (mo || 1) - 1, d || 1)).getUTCDay();
  return (js + 6) % 7;
}

export function fechaHabilitada(medico: Pick<MedicoCbu, 'dias_semana'> | null | undefined, fechaKey: string): boolean {
  if (!medico || !/^\d{4}-\d{2}-\d{2}$/.test(fechaKey)) return false;
  return Array.isArray(medico.dias_semana) && medico.dias_semana.includes(diaSemanaServidor(fechaKey));
}

/** Próximas ``n`` fechas habilitadas desde ``desdeKey`` (inclusive), hasta ``maxDias``. */
export function proximasFechasHabilitadas(
  medico: Pick<MedicoCbu, 'dias_semana'> | null | undefined,
  desdeKey: string,
  n = 14,
  maxDias = 60,
): string[] {
  const out: string[] = [];
  const [y, mo, d] = desdeKey.split('-').map(Number);
  if (!y || !mo || !d) return out;
  for (let i = 0; i < maxDias && out.length < n; i++) {
    const dt = new Date(Date.UTC(y, mo - 1, d + i));
    const key = `${dt.getUTCFullYear()}-${dos(dt.getUTCMonth() + 1)}-${dos(dt.getUTCDate())}`;
    if (fechaHabilitada(medico, key)) out.push(key);
  }
  return out;
}

// ------------------------------------------------------------------ anticipación (M06c)

const FECHA_KEY = /^\d{4}-\d{2}-\d{2}$/;

export type PlazoCbu = { dias: number; fechaMinima: string };

/**
 * Plazo informado por el servidor (respuesta de médicos/horarios o campos de un error
 * ``anticipacion_minima``). ``null`` si no viene completo y válido.
 */
export function plazoDeRespuesta(data: unknown): PlazoCbu | null {
  if (!data || typeof data !== 'object') return null;
  const d = data as Record<string, unknown>;
  const fecha = typeof d.fecha_minima_reserva === 'string' ? d.fecha_minima_reserva : '';
  const dias = Number(d.anticipacion_minima_dias_habiles);
  if (!FECHA_KEY.test(fecha) || !Number.isSafeInteger(dias) || dias < 2) return null;
  return { dias, fechaMinima: fecha };
}

/** Primera fecha desde la que se buscan días: la del servidor (nunca antes que hoy). */
export function inicioBusquedaReserva(
  medico: Pick<MedicoCbu, 'fecha_minima_reserva'> | null | undefined,
  hoyKey: string,
): string {
  const fm = medico?.fecha_minima_reserva;
  return typeof fm === 'string' && FECHA_KEY.test(fm) && fm > hoyKey ? fm : hoyKey;
}

/** La fecha es elegible: no es previa a la fecha mínima y el médico atiende online ese día. */
export function fechaPermitida(
  medico: Pick<MedicoCbu, 'dias_semana' | 'fecha_minima_reserva'> | null | undefined,
  fechaKey: string,
  hoyKey: string,
): boolean {
  return fechaKey >= inicioBusquedaReserva(medico, hoyKey) && fechaHabilitada(medico, fechaKey);
}

/**
 * Días a ofrecer: la ventana arranca en la primera fecha permitida por el servidor y se
 * mantiene desde allí (aunque el plazo supere 60 días). Nunca ofrece días previos.
 */
export function fechasReserva(
  medico: Pick<MedicoCbu, 'dias_semana' | 'fecha_minima_reserva'> | null | undefined,
  hoyKey: string,
  n = 14,
  maxDias = 60,
): string[] {
  return proximasFechasHabilitadas(medico, inicioBusquedaReserva(medico, hoyKey), n, maxDias);
}

/** Copia del médico con el plazo vigente del servidor. */
export function aplicarPlazo(medico: MedicoCbu, plazo: PlazoCbu | null): MedicoCbu {
  if (!plazo) return medico;
  return { ...medico, anticipacion_minima_dias_habiles: plazo.dias, fecha_minima_reserva: plazo.fechaMinima };
}

/** True si el plazo informado difiere del que tenía la pantalla (hay que invalidar). */
export function plazoCambio(medico: Pick<MedicoCbu, 'anticipacion_minima_dias_habiles' | 'fecha_minima_reserva'> | null | undefined, plazo: PlazoCbu | null): boolean {
  if (!medico || !plazo) return false;
  return medico.anticipacion_minima_dias_habiles !== plazo.dias || medico.fecha_minima_reserva !== plazo.fechaMinima;
}

/** Error del servidor por plazo de anticipación (plazo desactualizado en la app). */
export function esErrorPlazo(error: unknown): boolean {
  const f = (error as { fields?: Record<string, unknown> } | null)?.fields;
  return Boolean(f && f.code === 'anticipacion_minima');
}

/**
 * Médico con el plazo que informa un error ``anticipacion_minima`` (si trae fecha y días
 * válidos). Permite recuperar los días elegibles aunque la recarga posterior falle.
 */
export function medicoTrasErrorPlazo(medico: MedicoCbu | null, error: unknown): MedicoCbu | null {
  if (!medico || !esErrorPlazo(error)) return medico;
  return aplicarPlazo(medico, plazoDeRespuesta((error as { fields?: unknown }).fields));
}

// ------------------------------------------------------------------ pedidos en vuelo (M06c)

/** carga = /me/ + oferta de médicos; slots = horarios de un día; coti = cotización. */
export type TipoPedido = 'carga' | 'slots' | 'coti';
export type Ocupados = Record<TipoPedido, boolean>;
export interface TicketPedido {
  tipo: TipoPedido;
  n: number;
  seleccion: number;
  contexto: string;
}
export interface ControlPedidos {
  /** Inicia un pedido (descarta el anterior del mismo tipo) y prende su indicador. */
  iniciar(tipo: TipoPedido): TicketPedido;
  /**
   * La respuesta todavía corresponde a la pantalla: último pedido de su tipo, mismo
   * contexto (clínica/usuario/rol) y, salvo la carga general, la misma selección.
   */
  vigente(t: TicketPedido): boolean;
  /** Misma selección y contexto que al iniciar (aunque haya otra carga más nueva). */
  mismaSeleccion(t: Pick<TicketPedido, 'seleccion' | 'contexto'>): boolean;
  /** Apaga el indicador solo si el pedido sigue vigente (una respuesta vieja no cierra uno nuevo). */
  terminar(t: TicketPedido): void;
  /** Foto de la selección actual (para acciones sin pedido propio, como retener). */
  instantanea(): { seleccion: number; contexto: string };
  /** Cambió día, médico o paso: se descartan horarios y cotización en vuelo y se apagan sus indicadores. */
  nuevaSeleccion(): void;
  /** Cambió clínica, usuario o rol: se descarta TODO lo que esté en vuelo. */
  cambiarContexto(contexto: string): void;
  ocupados(): Ocupados;
}

export function crearControlPedidos(
  contextoInicial: string,
  alCambiar: (o: Ocupados) => void = () => {},
  inicial: Partial<Ocupados> = {},
): ControlPedidos {
  const ultimo: Record<TipoPedido, number> = { carga: 0, slots: 0, coti: 0 };
  const activo: Ocupados = { carga: false, slots: false, coti: false, ...inicial };
  let seleccion = 0;
  let contexto = contextoInicial;
  const avisar = () => alCambiar({ ...activo });
  const fijar = (tipo: TipoPedido, valor: boolean) => {
    if (activo[tipo] === valor) return false;
    activo[tipo] = valor;
    return true;
  };
  const cancelar = (tipos: TipoPedido[]) => {
    let cambio = false;
    for (const tipo of tipos) {
      ultimo[tipo]++;
      cambio = fijar(tipo, false) || cambio;
    }
    if (cambio) avisar();
  };
  const mismaSeleccion = (t: Pick<TicketPedido, 'seleccion' | 'contexto'>) =>
    t.seleccion === seleccion && t.contexto === contexto;
  const vigente = (t: TicketPedido) =>
    t.n === ultimo[t.tipo] && t.contexto === contexto && (t.tipo === 'carga' || t.seleccion === seleccion);
  return {
    iniciar(tipo) {
      ultimo[tipo]++;
      if (fijar(tipo, true)) avisar();
      return { tipo, n: ultimo[tipo], seleccion, contexto };
    },
    vigente,
    mismaSeleccion,
    terminar(t) {
      if (vigente(t) && fijar(t.tipo, false)) avisar();
    },
    instantanea: () => ({ seleccion, contexto }),
    nuevaSeleccion() {
      seleccion++;
      cancelar(['slots', 'coti']);
    },
    cambiarContexto(nuevo) {
      if (nuevo === contexto) return;
      contexto = nuevo;
      seleccion++;
      cancelar(['carga', 'slots', 'coti']);
    },
    ocupados: () => ({ ...activo }),
  };
}

/** Texto para el paciente con el plazo del médico. */
export function textoPlazo(
  medico: Pick<MedicoCbu, 'anticipacion_minima_dias_habiles' | 'fecha_minima_reserva' | 'anticipacion_minima_horas'>,
): string {
  const dias = medico.anticipacion_minima_dias_habiles;
  if (typeof dias === 'number' && dias >= 2) {
    const base = `Este profesional pide reservar con al menos ${dias} días hábiles completos de anticipación, para poder verificar la transferencia.`;
    const fm = medico.fecha_minima_reserva;
    return typeof fm === 'string' && FECHA_KEY.test(fm) ? `${base} Podés elegir turnos desde el ${etiquetaFecha(fm)}.` : base;
  }
  // Servidor anterior (sin M06c): texto previo en horas.
  return typeof medico.anticipacion_minima_horas === 'number'
    ? `Reservá con al menos ${medico.anticipacion_minima_horas} h de anticipación.`
    : '';
}

/** Fecha de hoy "YYYY-MM-DD" en horario de Argentina. */
export function hoyArgKey(ahoraMs: number): string {
  const d = new Date(ahoraMs + ARG_OFFSET_MS);
  return `${d.getUTCFullYear()}-${dos(d.getUTCMonth() + 1)}-${dos(d.getUTCDate())}`;
}

export function etiquetaFecha(fechaKey: string): string {
  const p = partesArg(`${fechaKey}T12:00:00-03:00`);
  return p ? `${DIAS[p.dia].slice(0, 3)} ${p.fecha} ${MESES[p.mes]}` : fechaKey;
}

/** Aviso de precio para la cotización (precio especial / cobertura no atendida / sin OS). */
export function avisosPrecio(c: Pick<CotizacionCbu, 'origen_precio' | 'cobertura_no_atendida' | 'aviso_obra_social'>): string[] {
  const out: string[] = [];
  if (c.origen_precio === 'REGLA_PLAN' || c.origen_precio === 'REGLA_OBRA') out.push(MSG_PRECIO_ESPECIAL);
  if (c.cobertura_no_atendida) out.push(MSG_COBERTURA_NO_ATENDIDA);
  out.push(c.aviso_obra_social || MSG_NO_FACTURA_OS);
  return out;
}

// ------------------------------------------------------------------ consentimiento

export interface Consentimiento {
  cotizacion: string;
  version: string;
  hash: string;
}

/** La aceptación vale SOLO para la cotización y las condiciones mostradas. */
export function consentimientoVigente(
  consentimiento: Consentimiento | null | undefined,
  cotizacion: Pick<CotizacionCbu, 'cotizacion' | 'condiciones'> | null | undefined,
): boolean {
  return Boolean(
    consentimiento &&
      cotizacion &&
      consentimiento.cotizacion === cotizacion.cotizacion &&
      consentimiento.version === cotizacion.condiciones?.version &&
      consentimiento.hash === cotizacion.condiciones?.hash,
  );
}

export function cotizacionVencida(
  cotizacion: Pick<CotizacionCbu, 'vence_en'> | null | undefined,
  desfaseMs: number,
  ahoraTelefonoMs: number,
): boolean {
  return !cotizacion || restanteMs(cotizacion.vence_en, desfaseMs, ahoraTelefonoMs) <= 0;
}

export function puedeRetener(args: {
  cotizacion: CotizacionCbu | null;
  consentimiento: Consentimiento | null;
  desfaseMs: number;
  ahoraMs: number;
  enviando: boolean;
}): boolean {
  return (
    !args.enviando &&
    !!args.cotizacion &&
    consentimientoVigente(args.consentimiento, args.cotizacion) &&
    !cotizacionVencida(args.cotizacion, args.desfaseMs, args.ahoraMs)
  );
}

// ------------------------------------------------------------------ estados (paciente)

export type Tono = 'info' | 'success' | 'warn' | 'danger' | 'neutral';

export interface VistaReserva {
  estado: EstadoReservaCbu;
  titulo: string;
  tono: Tono;
  descripcion: string;
  /** CBU, titular e importe SOLO con retención vigente y sin comprobante. */
  mostrarTransferencia: boolean;
  puedeEnviarComprobante: boolean;
  /** La reserva terminó sin turno: ofrecer volver a la agenda. */
  volverAgenda: boolean;
  enTramite: boolean;
  turnoVigenteId: number | null;
}

const ESTADOS: EstadoReservaCbu[] = [
  'PENDIENTE_COMPROBANTE', 'EN_REVISION', 'CORRECCION', 'CONFIRMADA', 'DESCARTADA', 'VENCIDA',
];

/** Enlace al turno vigente (nunca otro id): M06 usa ``turno_vigente_id``; M05 el original. */
export function enlaceTurnoVigente(r: Pick<ReservaPacienteCbu, 'estado' | 'turno_id' | 'turno_vigente_id'>): number | null {
  if (r.estado !== 'CONFIRMADA') return null;
  const id = r.turno_vigente_id === undefined ? r.turno_id : r.turno_vigente_id;
  return typeof id === 'number' && Number.isInteger(id) && id > 0 ? id : null;
}

/** Estado a mostrar con la hora del servidor: una pendiente vencida se trata como VENCIDA. */
export function vistaReserva(r: ReservaPacienteCbu, desfaseMs: number, ahoraTelefonoMs: number): VistaReserva {
  let estado: EstadoReservaCbu = (ESTADOS as string[]).includes(r.estado) ? (r.estado as EstadoReservaCbu) : 'DESCARTADA';
  if (estado === 'PENDIENTE_COMPROBANTE' && restanteMs(r.vence_en, desfaseMs, ahoraTelefonoMs) <= 0) {
    estado = 'VENCIDA';
  }
  const base = {
    estado,
    mostrarTransferencia: false,
    puedeEnviarComprobante: false,
    volverAgenda: false,
    enTramite: false,
    turnoVigenteId: null as number | null,
  };
  switch (estado) {
    case 'PENDIENTE_COMPROBANTE':
      return {
        ...base,
        titulo: 'Horario retenido · falta el comprobante',
        tono: 'warn',
        descripcion: MSG_HORARIO_RETENIDO,
        mostrarTransferencia: Boolean(r.transferencia),
        puedeEnviarComprobante: true,
        enTramite: true,
      };
    case 'EN_REVISION':
      return { ...base, titulo: 'Comprobante en revisión', tono: 'info', descripcion: MSG_EN_REVISION, enTramite: true };
    case 'CORRECCION':
      return {
        ...base,
        titulo: 'Corregí el comprobante',
        tono: 'warn',
        descripcion: MSG_CORRECCION,
        puedeEnviarComprobante: true,
        enTramite: true,
      };
    case 'CONFIRMADA':
      return {
        ...base,
        titulo: 'Turno confirmado',
        tono: 'success',
        descripcion: MSG_TURNO_CONFIRMADO,
        turnoVigenteId: enlaceTurnoVigente(r),
      };
    case 'VENCIDA':
      return { ...base, titulo: 'Reserva vencida', tono: 'neutral', descripcion: MSG_VENCIDA, volverAgenda: true };
    default:
      return { ...base, titulo: 'Reserva descartada', tono: 'danger', descripcion: MSG_DESCARTADA, volverAgenda: true };
  }
}

export function reservasEnTramite(reservas: ReservaPacienteCbu[], desfaseMs: number, ahoraMs: number): ReservaPacienteCbu[] {
  return reservas.filter((r) => vistaReserva(r, desfaseMs, ahoraMs).enTramite);
}

/** Especialidades con reserva en trámite (una por especialidad, como el servidor). */
export function especialidadesEnTramite(
  reservas: ReservaPacienteCbu[],
  medicos: Pick<MedicoCbu, 'id' | 'especialidad_id'>[],
  desfaseMs: number,
  ahoraMs: number,
): Set<number> {
  const porMedico = new Map(medicos.map((m) => [m.id, m.especialidad_id]));
  const out = new Set<number>();
  for (const r of reservasEnTramite(reservas, desfaseMs, ahoraMs)) {
    const esp = porMedico.get(r.medico?.id);
    if (typeof esp === 'number') out.add(esp);
  }
  return out;
}

// ------------------------------------------------------------------ archivo del comprobante

export type ArchivoElegido = { uri: string; tipo: (typeof TIPOS_COMPROBANTE)[number]; bytes: number | null };
export type ResultadoSelector =
  | { tipo: 'cancelado' }
  | { tipo: 'archivo'; archivo: ArchivoElegido }
  | { tipo: 'invalido'; mensaje: string };

export const MSG_ARCHIVO_TIPO = 'Elegí una imagen JPG o PNG del comprobante (no se aceptan PDF).';
export const MSG_ARCHIVO_GRANDE = 'La imagen supera los 8 MB. Elegí otra o una captura más liviana.';
export const MSG_ARCHIVO_CHICO = 'La imagen es muy chica para leerse (mínimo 200 píxeles por lado).';

function tipoDesde(mime: unknown, uri: string): ArchivoElegido['tipo'] | null {
  const m = String(mime ?? '').toLowerCase().split(';')[0].trim();
  if (m === 'image/jpeg' || m === 'image/jpg') return 'image/jpeg';
  if (m === 'image/png') return 'image/png';
  if (m) return null;
  const ext = /\.([a-z0-9]+)(?:\?.*)?$/i.exec(uri)?.[1]?.toLowerCase();
  if (ext === 'jpg' || ext === 'jpeg') return 'image/jpeg';
  if (ext === 'png') return 'image/png';
  return null;
}

/**
 * Normaliza la respuesta de ``File.pickFileAsync`` (``{ canceled, result }``) sin
 * guardar ni registrar nada. La cancelación no es un error.
 */
export function interpretarSelector(res: unknown): ResultadoSelector {
  if (!res || typeof res !== 'object') return { tipo: 'cancelado' };
  const r = res as { canceled?: unknown; result?: unknown };
  if (r.canceled === true) return { tipo: 'cancelado' };
  const elegido = Array.isArray(r.result) ? r.result[0] : r.result;
  if (!elegido || typeof elegido !== 'object') return { tipo: 'cancelado' };
  const f = elegido as { uri?: unknown; type?: unknown; mimeType?: unknown; size?: unknown };
  const uri = typeof f.uri === 'string' ? f.uri : '';
  if (!/^(file|content):\/\//i.test(uri)) return { tipo: 'invalido', mensaje: MSG_ARCHIVO_TIPO };
  const tipo = tipoDesde(f.type ?? f.mimeType, uri);
  if (!tipo) return { tipo: 'invalido', mensaje: MSG_ARCHIVO_TIPO };
  const bytes = typeof f.size === 'number' && Number.isFinite(f.size) ? f.size : null;
  if (bytes !== null && bytes > MAX_BYTES_COMPROBANTE) return { tipo: 'invalido', mensaje: MSG_ARCHIVO_GRANDE };
  if (bytes === 0) return { tipo: 'invalido', mensaje: MSG_ARCHIVO_TIPO };
  return { tipo: 'archivo', archivo: { uri, tipo, bytes } };
}

export function validarDimensiones(ancho: number, alto: number): string | null {
  if (!(ancho > 0 && alto > 0)) return MSG_ARCHIVO_TIPO;
  return Math.min(ancho, alto) < MIN_LADO_COMPROBANTE ? MSG_ARCHIVO_CHICO : null;
}

/** Nombre genérico: nunca el nombre original del archivo del teléfono. */
export function nombreGenerico(tipo: ArchivoElegido['tipo']): string {
  return tipo === 'image/png' ? 'comprobante.png' : 'comprobante.jpg';
}

// ------------------------------------------------------------------ verificación

export const MSG_MOTIVO = 'Indicá el motivo (entre 5 y 500 caracteres).';
export const MSG_REFERENCIA = 'Indicá la referencia bancaria de la transferencia (4 a 40 letras o números).';

export function motivoValido(motivo: string): boolean {
  const t = String(motivo ?? '').split(/\s+/).filter(Boolean).join(' ');
  return t.length >= 5 && t.length <= 500;
}

/** Mismo criterio que el servidor: ASCII alfanumérico o guion, 4–40, ≥ 4 alfanuméricos. */
export function normalizarReferencia(referencia: string): string | null {
  const t = String(referencia ?? '').replace(/\s+/g, '').toUpperCase();
  if (t.length < 4 || t.length > 40 || !/^[A-Z0-9-]+$/.test(t)) return null;
  return t.replace(/-/g, '').length >= 4 ? t : null;
}

export type AccionVerificacion = 'confirmar' | 'corregir' | 'descartar';

export function accionesPermitidas(r: Pick<ReservaVerificacionCbu, 'estado' | 'comprobantes'>): AccionVerificacion[] {
  if (r.estado === 'EN_REVISION') return r.comprobantes > 0 ? ['confirmar', 'corregir', 'descartar'] : [];
  if (r.estado === 'CORRECCION') return r.comprobantes > 0 ? ['descartar'] : [];
  return [];
}

export interface CheckConfirmacion {
  acreditada: boolean;
  referencia: string;
  confirmoExplicito: boolean;
}

/** Confirmar exige acreditación verificada, referencia válida y confirmación explícita. */
export function puedeConfirmar(c: CheckConfirmacion): boolean {
  return c.acreditada && c.confirmoExplicito && normalizarReferencia(c.referencia) !== null;
}

// ------------------------------------------------------------------ M06b: revisión ligada a la versión

/** Lo que el verificador revisó: si cualquiera de estos datos cambia, la revisión ya no vale. */
export interface RevisionCbu {
  id: number;
  estado: string;
  version: number;
}

const enteroPositivo = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 1 && v <= 32767;

/** Revisión de una fila de la bandeja; `null` si no hay un comprobante identificable. */
export function revisionDe(
  r: Pick<ReservaVerificacionCbu, 'id' | 'estado' | 'ultima_version' | 'comprobantes'> | null | undefined,
): RevisionCbu | null {
  if (!r || !enteroPositivo(r.id) || !enteroPositivo(r.ultima_version) || !(r.comprobantes > 0)) return null;
  return { id: r.id, estado: String(r.estado), version: r.ultima_version };
}

export function mismaRevision(a: RevisionCbu | null | undefined, b: RevisionCbu | null | undefined): boolean {
  return Boolean(a && b && a.id === b.id && a.estado === b.estado && a.version === b.version);
}

/** ¿La revisión sigue igual en la bandeja recién traída? (desaparecida, otro estado u otra versión → no). */
export function revisionVigente(rev: RevisionCbu | null | undefined, lista: ReservaVerificacionCbu[]): boolean {
  if (!rev) return false;
  return mismaRevision(rev, revisionDe(lista.find((r) => r.id === rev.id)));
}

/**
 * Cuerpo de la acción con la versión EXPLÍCITA del comprobante revisado. Sin revisión
 * válida no hay cuerpo: la app nunca envía una decisión sin versión.
 */
export function cuerpoAccion(
  tipo: AccionVerificacion,
  rev: RevisionCbu | null | undefined,
  datos: { motivo: string; referencia: string },
): Record<string, string | number> | null {
  if (!rev || !enteroPositivo(rev.version)) return null;
  if (tipo === 'confirmar') {
    const referencia = normalizarReferencia(datos.referencia);
    return referencia ? { referencia, version_comprobante: rev.version } : null;
  }
  return motivoValido(datos.motivo) ? { motivo: datos.motivo.trim(), version_comprobante: rev.version } : null;
}

export const MSG_REVISION_CAMBIO =
  'La reserva cambió mientras la revisabas (nuevo comprobante o estado). Volvé a abrirla y revisá el último comprobante.';

// ------------------------------------------------------------------ M06b: envío del comprobante incierto

export const MSG_ENVIO_INCIERTO =
  'No pudimos confirmar si tu comprobante llegó. NO transfieras de nuevo: estamos consultando el estado de la reserva.';
export const MSG_ENVIO_NO_LLEGO =
  'Tu comprobante no figura recibido. No hace falta transferir otra vez: reintentá el envío de la misma imagen.';

/**
 * ¿El resultado del POST es desconocido? Sin respuesta (red/timeout) o error del
 * servidor/proxy: pudo haberse guardado. Un cambio de sesión no es incierto (se descarta).
 */
export function envioIncierto(error: unknown): boolean {
  const m = mensajeSeguro(error, 'subir');
  if (m.sesion) return false;
  const status = typeof (error as { status?: unknown })?.status === 'number' ? (error as { status: number }).status : -1;
  return status === 0 || status >= 500;
}

/**
 * Reconciliación tras un envío incierto, con el estado del servidor:
 * - `recibido`: el comprobante llegó (en revisión/confirmada o hay más comprobantes).
 * - `pendiente`: sigue esperando comprobante; se ofrece reintentar el MISMO envío.
 * - `terminal`: ya no admite comprobante (vencida/descartada/desaparecida).
 */
export function reconciliarEnvio(
  r: Pick<ReservaPacienteCbu, 'estado' | 'comprobantes_cargados' | 'puede_cargar_comprobante'> | null | undefined,
  comprobantesAntes: number | null,
): 'recibido' | 'pendiente' | 'terminal' {
  if (!r) return 'terminal';
  const n = typeof r.comprobantes_cargados === 'number' ? r.comprobantes_cargados : null;
  if (r.estado === 'EN_REVISION' || r.estado === 'CONFIRMADA') return 'recibido';
  if (n !== null && comprobantesAntes !== null && n > comprobantesAntes) return 'recibido';
  if (r.puede_cargar_comprobante && (r.estado === 'PENDIENTE_COMPROBANTE' || r.estado === 'CORRECCION')) return 'pendiente';
  return 'terminal';
}

/** Instrucciones de pago: nunca mientras el resultado de un envío es incierto (evita doble pago). */
export function mostrarInstruccionesPago(vista: Pick<VistaReserva, 'mostrarTransferencia'> | null, incierto: boolean): boolean {
  return Boolean(vista?.mostrarTransferencia) && !incierto;
}

/** Nombre del médico de la reserva (M06 lo informa; M05 no: se muestra solo si hay uno). */
export function etiquetaMedico(r: Pick<ReservaVerificacionCbu, 'medico_nombre' | 'medico_id'>, varios: boolean): string {
  if (r.medico_nombre) return r.medico_nombre;
  return varios ? `Profesional #${r.medico_id}` : '';
}

// ------------------------------------------------------------------ errores y sesión

const TECNICO = /traceback|exception|error:|stack|sql|mobile_|enabled|token|undefined|null|http|\bat\s+\w+\.|<\/?\w+>/i;

/** Mensaje seguro para el usuario: nunca texto técnico ni datos del comprobante o del CBU. */
export function mensajeSeguro(
  error: unknown,
  accion: 'cargar' | 'enviar' | 'subir' | 'ver' = 'enviar',
): { mensaje: string; conflicto: boolean; sesion: boolean; noEncontrada: boolean; sinAcceso: boolean } {
  const status = typeof (error as { status?: unknown })?.status === 'number' ? (error as { status: number }).status : -1;
  const texto = error instanceof Error ? error.message.trim() : '';
  const generico =
    accion === 'cargar'
      ? 'No se pudo cargar la información. Intentá nuevamente.'
      : accion === 'subir'
        ? 'No se pudo enviar el comprobante. Intentá nuevamente.'
        : accion === 'ver'
          ? 'No se pudo mostrar el comprobante. Intentá nuevamente.'
          : 'No se pudo completar la operación. Intentá nuevamente.';
  const r = { conflicto: false, sesion: false, noEncontrada: false, sinAcceso: false };
  if (texto === MSG_SESION_CAMBIO || /La institución cambió/.test(texto)) {
    return { ...r, sesion: true, mensaje: MSG_SESION_CAMBIO };
  }
  if (status === 0) return { ...r, mensaje: 'No se pudo conectar. Verificá tu conexión e intentá nuevamente.' };
  if (status === 401) return { ...r, sesion: true, mensaje: 'La sesión venció. Iniciá sesión nuevamente.' };
  if (status === 403) return { ...r, sinAcceso: true, mensaje: 'No tenés permiso para realizar esta acción.' };
  if (status === 404) return { ...r, noEncontrada: true, mensaje: 'No encontramos esa reserva. Actualizamos la lista.' };
  const seguro = texto && texto.length <= 300 && !TECNICO.test(texto) && !/\d{22}/.test(texto) ? texto : '';
  if (status === 409) return { ...r, conflicto: true, mensaje: seguro || 'La reserva cambió mientras tanto. Actualizamos la información.' };
  if (status >= 400 && status < 500) return { ...r, mensaje: seguro || generico };
  return { ...r, mensaje: generico };
}

/** Clave de contexto: si cambia (clínica, usuario o rol), se descarta todo lo cargado. */
export function claveContexto(
  clinicCode: string | null | undefined,
  user: { id?: number | null; rol?: string | null } | null | undefined,
): string {
  if (!clinicCode || !user?.id || !user.rol) return '';
  return `${clinicCode}:${user.id}:${String(user.rol).toLowerCase()}`;
}
