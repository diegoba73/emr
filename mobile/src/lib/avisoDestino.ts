/**
 * TURNOS-M07c: a dónde lleva tocar una notificación. Rutas internas FIJAS: nunca se usa
 * una ruta, URL o destino del payload. Se valida institución de la sesión, tipo, id
 * positivo, rol y capacidad; el servidor revalida todo al abrir la pantalla.
 * Lógica pura (sin red ni navegación) para poder probarla.
 */

export type DestinoAviso =
  | { tipo: 'turno'; turnoId: string }
  | { tipo: 'mis_pagos' }
  | { tipo: 'verificacion' };

/** Avisos de pago del paciente (M07b): abren «Mis pagos» y releen el estado. */
export const TIPOS_PAGO_PACIENTE = [
  'reserva_cbu_confirmada',
  'reserva_cbu_correccion',
  'reserva_cbu_descartada',
  'reserva_cbu_turno_cancelado',
  'reserva_cbu_devolucion_confirmada',
] as const;
/** Avisos al verificador (M07b): abren la bandeja de transferencias y releen la cola. */
export const TIPOS_PAGO_VERIFICADOR = [
  'reserva_cbu_nuevo_comprobante',
  'reserva_cbu_revision_pendiente',
  'reserva_cbu_devolucion_pedida',
] as const;

export type ContextoDestino = {
  clinicCode: string | null | undefined;
  rol: string | null | undefined;
  puedeVerificar: boolean | null | undefined;
};

/** Entero positivo (número o texto de dígitos, sin ceros a la izquierda). */
export function idPositivo(valor: unknown): string | null {
  if (typeof valor === 'number') {
    return Number.isSafeInteger(valor) && valor > 0 ? String(valor) : null;
  }
  if (typeof valor === 'string' && /^[1-9]\d{0,14}$/.test(valor)) return valor;
  return null;
}

function incluye(lista: readonly string[], v: unknown): boolean {
  return typeof v === 'string' && lista.includes(v);
}

export function esAvisoPago(data: unknown): boolean {
  if (!data || typeof data !== 'object') return false;
  const tipo = (data as { tipo?: unknown }).tipo;
  return incluye(TIPOS_PAGO_PACIENTE, tipo) || incluye(TIPOS_PAGO_VERIFICADOR, tipo);
}

/**
 * Destino seguro o `null` (descartar). Avisos de turno previos (asistencia_presencial,
 * recordatorio_turno, laboratorio, etc. con `turno_id`) conservan su destino: el detalle
 * del turno, que el servidor solo muestra a su titular.
 */
export function destinoNotificacion(data: unknown, ctx: ContextoDestino): DestinoAviso | null {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
  const d = data as Record<string, unknown>;
  if (!ctx.clinicCode || typeof d.institucion !== 'string' || d.institucion !== ctx.clinicCode) return null;
  const rol = String(ctx.rol || '').toLowerCase();

  if (incluye(TIPOS_PAGO_PACIENTE, d.tipo)) {
    if (!idPositivo(d.reserva_id) || rol !== 'paciente') return null;
    return { tipo: 'mis_pagos' };
  }
  if (incluye(TIPOS_PAGO_VERIFICADOR, d.tipo)) {
    if (!idPositivo(d.reserva_id)) return null;
    if ((rol !== 'medico' && rol !== 'secretaria') || ctx.puedeVerificar !== true) return null;
    return { tipo: 'verificacion' };
  }
  // Tipos `reserva_cbu_*` desconocidos: nunca caen al detalle del turno.
  if (typeof d.tipo === 'string' && d.tipo.startsWith('reserva_cbu')) return null;
  const turnoId = idPositivo(d.turno_id);
  return turnoId ? { tipo: 'turno', turnoId } : null;
}

/**
 * Clave en memoria para no abrir dos veces la misma notificación (arranque en frío +
 * listener, o reingreso tras iniciar sesión/cambiar de clínica). Solo identificador.
 */
export function crearRegistroAperturas(max = 50) {
  const vistos: string[] = [];
  return {
    /** `true` la primera vez que se ve la clave; luego `false`. */
    primeraVez(clave: string | null | undefined): boolean {
      if (!clave) return true;
      if (vistos.includes(clave)) return false;
      vistos.push(clave);
      if (vistos.length > max) vistos.shift();
      return true;
    },
  };
}
