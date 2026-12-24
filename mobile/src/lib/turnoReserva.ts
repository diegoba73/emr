import type { Perfil } from './types';

/**
 * Modo de reserva de consultas nuevas en la app (TURNOS-M03), según `/me/`.
 * Solo afecta el alta de turnos nuevos: nunca la lectura, el detalle, los estudios
 * ni la reprogramación de un turno ya otorgado (que no vuelve a cobrarse).
 */
export type DecisionReserva =
  /** Reserva actual (sin cobro): servidor anterior, sin campo o modo SIN_COBRO. */
  | { tipo: 'actual' }
  /** La reserva exige pago total y la app todavía no puede cobrarlo: no se envía el POST. */
  | { tipo: 'pago_no_disponible'; mensaje: string }
  /**
   * TURNOS-M06: piloto con transferencia al CBU del médico. Alta SOLO por el circuito
   * cotizar → retener → comprobante (nunca el POST directo). Se detecta por `circuito`
   * aunque `disponible` sea `false` (ese campo es del POST directo).
   */
  | { tipo: 'cbu'; mensaje: string };

export const CIRCUITO_TRANSFERENCIA_CBU = 'TRANSFERENCIA_CBU';

export const MSG_RESERVA_CBU =
  'Desde la app las consultas se reservan como particulares, con pago total por transferencia ' +
  'al CBU del profesional. Elegí profesional y horario, retenelo por 2 horas y enviá el comprobante.';

export const MSG_RESERVA_PAGO_NO_DISPONIBLE =
  'Desde la app las consultas se reservan como particulares, con pago total. ' +
  'El pago desde la app todavía no está disponible: para sacar un turno, comunicate con secretaría.';

export const MSG_SIN_URGENCIAS =
  'Los turnos son para consultas programadas. Este servicio no atiende urgencias.';

export function decisionReservaConsulta(perfil?: Pick<Perfil, 'reserva_consulta'> | null): DecisionReserva {
  const rc = perfil?.reserva_consulta;
  if (!rc || rc.modo === 'SIN_COBRO') return { tipo: 'actual' };
  if (rc.modo === 'PARTICULAR_PAGO_TOTAL' && rc.circuito === CIRCUITO_TRANSFERENCIA_CBU) {
    return { tipo: 'cbu', mensaje: MSG_RESERVA_CBU };
  }
  // Pago total sin circuito conocido (o un modo desconocido): la app no cobra, así que
  // no ofrece obra social ni pago en recepción ni retiene horarios.
  return { tipo: 'pago_no_disponible', mensaje: rc.mensaje || MSG_RESERVA_PAGO_NO_DISPONIBLE };
}

/** ¿Se ofrece el alta con transferencia CBU (pantalla /reserva-online)? */
export function puedeReservarConCbu(perfil?: Pick<Perfil, 'reserva_consulta'> | null): boolean {
  return decisionReservaConsulta(perfil).tipo === 'cbu';
}

/** ¿Se ofrece el flujo de alta DIRECTA de turno nuevo? (la reprogramación no depende de esto). */
export function puedeSacarTurnoNuevo(perfil?: Pick<Perfil, 'reserva_consulta'> | null): boolean {
  return decisionReservaConsulta(perfil).tipo === 'actual';
}
