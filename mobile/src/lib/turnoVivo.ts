import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { api } from './api';
import { cruzoInstante, proximoInstante } from './avisoAsistencia';

/**
 * `getRevision` estable para `useLiveRefresh` (función de módulo): pasarla inline
 * reiniciaría el sondeo en cada render, p. ej. cuando el reloj del plazo actualiza.
 */
export async function revisionTurnos(): Promise<string> {
  const data = await api<{ revision: string }>('/turnos/revision/');
  return data.revision;
}

/**
 * Hora actual para decidir qué mostrar. `vencimientosMs`: instantes en que algo deja
 * de valer (p. ej. `vencimientosReprogramacion`). Se actualiza:
 * - justo después del próximo vencimiento (p. ej. límite de reprogramación),
 *   aunque la revisión del servidor no cambie;
 * - al volver la app al frente;
 * - cuando la pantalla llama a `tocar()` (p. ej. al refrescar datos).
 * Sin intervalos por segundo.
 */
export function useAhoraTurnos(vencimientosMs: (number | null)[]): [number, () => void] {
  const [now, setNow] = useState(() => Date.now());
  const tocar = useCallback(() => setNow(Date.now()), []);
  // Próximo vencimiento posterior a `now` (clave estable para el efecto).
  let proximo: number | null = null;
  for (const v of vencimientosMs) {
    if (v !== null && v > now && (proximo === null || v < proximo)) proximo = v;
  }

  useEffect(() => {
    if (proximo === null) return undefined;
    const espera = proximo - Date.now();
    if (espera > 2 ** 31 - 1) return undefined;
    // Margen chico: el temporizador puede adelantarse unos ms.
    const timer = setTimeout(() => setNow(Date.now()), Math.max(espera, 0) + 50);
    return () => clearTimeout(timer);
  }, [proximo]);

  useEffect(() => {
    const sub = AppState.addEventListener('change', (estado) => {
      if (estado === 'active') setNow(Date.now());
    });
    return () => sub.remove();
  }, []);

  return [now, tocar];
}

/**
 * TURNOS-M07c: vuelve a pedir datos al cruzar apertura/cierre de avisos y límites de
 * reagenda (instantes del teléfono ya corregidos con el desfase del servidor), aunque
 * la revisión no cambie. Solo con la pantalla en foco (`enabled`); al volver de segundo
 * plano refresca si algún instante pasó mientras tanto. Sin intervalos.
 */
export function useRefrescoPorInstantes(
  instantesMs: number[],
  enabled: boolean,
  refrescar: () => void
): void {
  const refrescarRef = useRef(refrescar);
  useEffect(() => {
    refrescarRef.current = refrescar;
  });
  const clave = instantesMs
    .filter((v) => Number.isFinite(v))
    .sort((a, b) => a - b)
    .join(',');

  useEffect(() => {
    if (!enabled) return undefined;
    const instantes = clave ? clave.split(',').map(Number) : [];
    let desde = Date.now();
    let timer: ReturnType<typeof setTimeout> | null = null;
    const programar = () => {
      if (timer) clearTimeout(timer);
      timer = null;
      const p = proximoInstante(instantes, Date.now());
      if (p === null) return;
      const espera = p - Date.now();
      if (espera > 2 ** 31 - 1) return;
      timer = setTimeout(() => {
        desde = Date.now();
        if (AppState.currentState === 'active') refrescarRef.current();
        programar();
      }, Math.max(espera, 0) + 50);
    };
    programar();
    const sub = AppState.addEventListener('change', (estado) => {
      if (estado !== 'active') return;
      const ahora = Date.now();
      if (cruzoInstante(instantes, desde, ahora)) refrescarRef.current();
      desde = ahora;
      programar();
    });
    return () => {
      if (timer) clearTimeout(timer);
      sub.remove();
    };
  }, [clave, enabled]);
}
