import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import type {
  EstudioComplementario,
  SesionTurnoEstudio,
  TurnoModalidadCoberturaEstudio,
  TurnoOrigenEstudio,
} from '../types/estudios';

/** Navegación desde Estudios complementarios → calendario para elegir horario. */
export const AGENDAR_ESTUDIO_QUERY = 'agendarEstudio';
/** M08: sesión REAL a reasignar tras «No asistiré» (va junto con `agendarEstudio`). */
export const AGENDAR_ESTUDIO_SESION_QUERY = 'agendarSesion';

export function turnosAgendarEstudioPath(estudioId: number, sesionId?: number | null): string {
  const base = `/turnos?${AGENDAR_ESTUDIO_QUERY}=${estudioId}`;
  return sesionId ? `${base}&${AGENDAR_ESTUDIO_SESION_QUERY}=${sesionId}` : base;
}

/**
 * Valida un enlace de reasignación contra la orden RECARGADA del servidor: la sesión debe
 * existir en `sesiones_turno` y seguir con `reasignable_tras_no_asistencia`. No se usa el
 * turno espejo, `numero_sesion` ni el estado general del estudio. `null` = enlace obsoleto.
 */
export function sesionReasignable(
  estudio: Pick<EstudioComplementario, 'sesiones_turno'> | null | undefined,
  sesionId: number | null | undefined
): SesionTurnoEstudio | null {
  if (!estudio || !sesionId || !Number.isFinite(sesionId) || sesionId <= 0) return null;
  const fila = (estudio.sesiones_turno || []).find((s) => s.sesion_id === sesionId);
  return fila && fila.reasignable_tras_no_asistencia === true ? fila : null;
}

/** Sesiones de la orden que staff puede reasignar ahora (según el servidor). */
export function sesionesReasignables(
  estudio: Pick<EstudioComplementario, 'sesiones_turno'> | null | undefined
): SesionTurnoEstudio[] {
  return (estudio?.sesiones_turno || []).filter((s) => s.reasignable_tras_no_asistencia === true);
}

/** Entero positivo estricto desde un parámetro de URL (`'12abc'`, `'0'`, `'1.5'` → null). */
export function idDeParametro(raw: string | null | undefined): number | null {
  if (!raw || !/^\d+$/.test(raw)) return null;
  const n = Number(raw);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

export interface ReasignacionDesdeEnlace {
  sesion_id: number;
  numero_sesion?: number;
  turno_origen?: TurnoOrigenEstudio | null;
  turno_modalidad_cobertura?: TurnoModalidadCoberturaEstudio | '' | null;
}

export const AVISO_ENLACE_REASIGNACION_VENCIDO =
  'Ese pedido de reasignación ya no está vigente. Volvé a abrir el estudio para ver su estado actual.';
export const AVISO_ENLACE_ESTUDIO_INVALIDO =
  'No se pudo abrir ese estudio para agendar. Volvé a abrirlo desde Estudios complementarios.';

interface EstadoEnlace {
  clave: string;
  estudio: EstudioComplementario;
  reasignacion: ReasignacionDesdeEnlace | null;
}

/**
 * Enlace `/turnos?agendarEstudio=<id>[&agendarSesion=<sesion_id>]` validado contra la orden
 * RECARGADA. Lo cargado queda atado a (usuario, estudio, sesión): al cambiar el enlace
 * (aun a uno inválido) o la cuenta, deja de exponerse en el mismo render, así no se puede
 * confirmar una orden/sesión anterior mientras se recarga. Respuestas viejas se descartan.
 * Enlaces inválidos, vencidos o sin permiso limpian ambos parámetros.
 */
export function useEnlaceAgendarEstudio(opts: {
  /** Identidad de la cuenta ('' = todavía sin usuario: no se decide nada). */
  usuarioKey: string;
  puedeAgendar: boolean;
  cargar: (id: number) => Promise<EstudioComplementario>;
}): {
  estudio: EstudioComplementario | null;
  reasignacion: ReasignacionDesdeEnlace | null;
  cargando: boolean;
  aviso: string | null;
  claveEnlace: string;
  limpiar: () => void;
  cerrarAviso: () => void;
} {
  const { usuarioKey, puedeAgendar, cargar } = opts;
  const [searchParams, setSearchParams] = useSearchParams();
  const raw = searchParams.get(AGENDAR_ESTUDIO_QUERY);
  const rawSesion = searchParams.get(AGENDAR_ESTUDIO_SESION_QUERY);
  const claveEnlace = `${usuarioKey}|${raw ?? ''}|${rawSesion ?? ''}`;
  const [estado, setEstado] = useState<EstadoEnlace | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);

  const quitarParametros = useCallback(() => {
    setSearchParams(
      (prev) => {
        if (!prev.has(AGENDAR_ESTUDIO_QUERY) && !prev.has(AGENDAR_ESTUDIO_SESION_QUERY)) return prev;
        const next = new URLSearchParams(prev);
        next.delete(AGENDAR_ESTUDIO_QUERY);
        next.delete(AGENDAR_ESTUDIO_SESION_QUERY);
        return next;
      },
      { replace: true }
    );
  }, [setSearchParams]);

  useEffect(() => {
    if (!raw && !rawSesion) return;
    if (!usuarioKey) return; // sesión todavía no cargada
    const descartar = (mensaje: string | null) => {
      setEstado(null);
      setAviso(mensaje);
      quitarParametros();
    };
    if (!puedeAgendar) {
      descartar(null);
      return;
    }
    const id = idDeParametro(raw);
    if (!id) {
      descartar(rawSesion && !raw ? null : AVISO_ENLACE_ESTUDIO_INVALIDO);
      return;
    }
    const sesionId = rawSesion !== null ? idDeParametro(rawSesion) : null;
    if (rawSesion !== null && !sesionId) {
      descartar(AVISO_ENLACE_REASIGNACION_VENCIDO);
      return;
    }
    let cancelado = false;
    const clave = claveEnlace;
    cargar(id)
      .then((est) => {
        if (cancelado) return;
        if (!est || est.id !== id) {
          descartar(AVISO_ENLACE_ESTUDIO_INVALIDO);
          return;
        }
        let reasignacion: ReasignacionDesdeEnlace | null = null;
        if (sesionId) {
          // Solo la sesión real que la orden recargada sigue marcando como reasignable.
          const fila = sesionReasignable(est, sesionId);
          if (!fila) {
            descartar(AVISO_ENLACE_REASIGNACION_VENCIDO);
            return;
          }
          reasignacion = {
            sesion_id: fila.sesion_id,
            numero_sesion: fila.numero_sesion,
            turno_origen: fila.turno_origen ?? null,
            turno_modalidad_cobertura: fila.turno_modalidad_cobertura ?? null,
          };
        }
        setAviso(null);
        setEstado({ clave, estudio: est, reasignacion });
      })
      .catch(() => {
        if (!cancelado) descartar(AVISO_ENLACE_ESTUDIO_INVALIDO);
      });
    return () => {
      cancelado = true;
    };
  }, [raw, rawSesion, usuarioKey, puedeAgendar, cargar, claveEnlace, quitarParametros]);

  const vigente = estado && estado.clave === claveEnlace && puedeAgendar ? estado : null;
  const limpiar = useCallback(() => {
    setEstado(null);
    setAviso(null);
    quitarParametros();
  }, [quitarParametros]);
  const cerrarAviso = useCallback(() => setAviso(null), []);

  return {
    estudio: vigente?.estudio ?? null,
    reasignacion: vigente?.reasignacion ?? null,
    cargando: Boolean(raw) && !vigente && Boolean(usuarioKey) && puedeAgendar,
    aviso,
    claveEnlace,
    limpiar,
    cerrarAviso,
  };
}
