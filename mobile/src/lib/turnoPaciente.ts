import type { Medico, RecepcionHoy, Turno } from './types';

/**
 * Reglas de presentación de turnos del paciente en la app (TURNOS-M01/M02).
 * El servidor valida siempre; esto solo decide qué mostrar.
 */

/** Estado a mostrar: presentación del servidor si existe (compatibilidad con servidores previos). */
export function estadoVisible(t: Turno): string {
  return t.estado_presentacion || t.estado;
}

/** La consulta ya pasó a la cola del médico o está siendo atendida. */
export function consultaEnAtencion(t: Turno): boolean {
  return estadoVisible(t) === 'EN_ATENCION';
}

/** En atención o realizada: sin cambios, cancelaciones ni check-in desde la app. */
export function consultaCerrada(t: Turno): boolean {
  const e = estadoVisible(t);
  return e === 'EN_ATENCION' || e === 'REALIZADO';
}

/**
 * Turno vigente (Próximos): reservado/confirmado a futuro, o en atención aunque
 * ya haya pasado el horario (no va al historial hasta el cierre del médico).
 */
export function turnoVigente(t: Turno, nowMs: number): boolean {
  if (consultaEnAtencion(t)) return true;
  const e = estadoVisible(t);
  return (e === 'RESERVADO' || e === 'CONFIRMADO') && new Date(t.fecha_hora_inicio).getTime() > nowMs;
}

/** Límite de reprogramación (ms) si el servidor lo informó. */
export function limiteReprogramacionMs(t: Turno): number | null {
  if (!t.reprogramar_hasta) return null;
  const ms = new Date(t.reprogramar_hasta).getTime();
  return Number.isNaN(ms) ? null : ms;
}

/** Límite ISO vencido a `nowMs` (inclusive hasta el segundo exacto; desde el siguiente, vencido). */
export function plazoVencido(iso: string | null | undefined, nowMs: number): boolean {
  if (!iso) return false;
  const limite = new Date(iso).getTime();
  if (Number.isNaN(limite)) return false;
  return Math.floor(nowMs / 1000) * 1000 > limite;
}

/** Mismo instante (no mismo texto): `10:00-03:00` y `13:00Z` coinciden. */
export function mismoInstante(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false;
  const x = new Date(a).getTime();
  const y = new Date(b).getTime();
  if (Number.isNaN(x) || Number.isNaN(y)) return false;
  return Math.floor(x / 1000) === Math.floor(y / 1000);
}

/**
 * Instantes (ms) en que vence cada plazo de reprogramación (primer segundo fuera
 * del límite), para refrescar la UI aunque la revisión del servidor no cambie.
 */
export function vencimientosReprogramacion(turnos: (Turno | null | undefined)[]): number[] {
  const out: number[] = [];
  for (const t of turnos) {
    if (!t) continue;
    const limite = limiteReprogramacionMs(t);
    if (limite !== null) out.push(limite + 1000);
  }
  return out;
}

/**
 * Anuncio en recepción de ESTE turno (por id). Con dos turnos el mismo día,
 * `turno_hoy_id` puede ser el elegible B mientras el anuncio/código es de A:
 * nunca se muestra el código de otro turno, ni «esperá el llamado» si la
 * consulta ya está en atención o terminó.
 */
export function anuncioDeTurno(
  recepcion: RecepcionHoy | null | undefined,
  t: Turno
): { anunciado: boolean; codigo: string; esperaLlamado: boolean } {
  const vacio = { anunciado: false, codigo: '', esperaLlamado: false };
  if (!recepcion) return vacio;
  const item = recepcion.turnos_estoy_en_sala?.find((x) => x.turno_id === t.id);
  let anunciado = false;
  let codigo = '';
  let enCurso = false;
  if (item) {
    anunciado = Boolean(item.anunciado);
    codigo = anunciado ? item.codigo_llamado || '' : '';
    enCurso = Boolean(item.en_curso);
  } else if (recepcion.estoy_en_sala && recepcion.estoy_en_sala.turno_id === t.id) {
    anunciado = true;
    codigo = recepcion.estoy_en_sala.codigo_llamado || '';
  }
  const cerrada = enCurso || consultaCerrada(t);
  return { anunciado, codigo: cerrada ? '' : codigo, esperaLlamado: anunciado && !cerrada };
}

/**
 * Se puede ofrecer «Reprogramar» ahora. Oculta la acción al vencer el plazo
 * (14:00:00 inclusive) aunque la revisión del servidor no haya cambiado.
 */
export function puedeReprogramarAhora(t: Turno, nowMs: number): boolean {
  if (!t.puede_reprogramar || consultaCerrada(t)) return false;
  const limite = limiteReprogramacionMs(t);
  if (limite === null) return true;
  return Math.floor(nowMs / 1000) * 1000 <= limite;
}

/** «12/03/2027 a las 14:00» leyendo el ISO del servidor (hora de la clínica, sin depender del huso del teléfono). */
export function formatoLimite(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return iso;
  return `${m[3]}/${m[2]}/${m[1]} a las ${m[4]}:${m[5]}`;
}

/** Texto del plazo para la pantalla del turno. Vacío si no aplica. */
export function textoPlazoReprogramacion(t: Turno, nowMs: number): string {
  if (!t.reprogramar_hasta || consultaCerrada(t)) return '';
  const cuando = formatoLimite(t.reprogramar_hasta);
  if (puedeReprogramarAhora(t, nowMs)) {
    return `Podés cambiar el horario una sola vez, con el mismo profesional, hasta el ${cuando} h (día hábil anterior al turno).`;
  }
  if (t.motivo_bloqueo_reprogramar) return t.motivo_bloqueo_reprogramar;
  return `El plazo para cambiar el horario venció el ${cuando} h. Comunicate con secretaría.`;
}

/**
 * Especialidades con una consulta vigente del paciente (solo ids informados por el
 * servidor; si falta el id no se adivina y decide el servidor).
 */
export function especialidadesOcupadas(turnos: Turno[], nowMs: number): Set<number> {
  const ids = new Set<number>();
  for (const t of turnos) {
    if (t.tipo === 'ESTUDIO' || t.viene_de_pedido_estudio || t.estudio_complementario?.id) continue;
    if (typeof t.medico_especialidad_id !== 'number') continue;
    const e = estadoVisible(t);
    if ((e === 'RESERVADO' || e === 'CONFIRMADO') && new Date(t.fecha_hora_inicio).getTime() > nowMs) {
      ids.add(t.medico_especialidad_id);
    }
  }
  return ids;
}

/** El profesional es de una especialidad en la que ya hay turno vigente. */
export function medicoEnEspecialidadOcupada(m: Medico, ocupadas: Set<number>): boolean {
  return typeof m.especialidad_id === 'number' && ocupadas.has(m.especialidad_id);
}

export const MSG_ESPECIALIDAD_OCUPADA =
  'Ya tenés un turno con esta especialidad. Se puede tener un turno por especialidad: elegí un profesional de otra especialidad o revisá ese turno en «Mis turnos».';
