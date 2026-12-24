import { AppState } from 'react-native';
import { api, capturarVigenciaSesion } from './api';
import {
  type AlertaLlamado,
  crearCoordinadorLlamados,
  type CuerpoYaVoy,
  type LlamadoActivoRespuesta,
  type OrigenConsulta,
  pushLlamadoDeOtraInstitucion,
} from './llamadoCoordinador';
import { detenerAlertaLlamado, iniciarAlertaLlamado } from './notifications';

export type LlamadoActivo = LlamadoActivoRespuesta;

/** Consulta si el médico ya llamó (LAN, sin Expo Push). Única fuente para mostrar un llamado. */
export function fetchLlamadoActivo(): Promise<LlamadoActivo> {
  return api<LlamadoActivo>('/llamado-activo/');
}

/**
 * Aviso en pantalla (no un diálogo nativo): se puede quitar en cualquier momento, así un
 * llamado invalidado nunca queda visible ni se apilan diálogos. Uno solo a la vez.
 */
export type VistaLlamado = { ficha: number; destino: string; yaVoy: () => void };

let vista: VistaLlamado | null = null;
let fichaVista = 0;
const oyentes = new Set<(v: VistaLlamado | null) => void>();

function publicar(v: VistaLlamado | null) {
  vista = v;
  for (const oyente of oyentes) oyente(v);
}

/** La raíz de la app escucha el llamado vigente para dibujar el aviso. */
export function suscribirLlamado(oyente: (v: VistaLlamado | null) => void): () => void {
  oyentes.add(oyente);
  oyente(vista);
  return () => {
    oyentes.delete(oyente);
  };
}

let institucionSesion = '';
let sesionActiva = false;

const coordinador = crearCoordinadorLlamados({
  consultar: fetchLlamadoActivo,
  // Nunca un cuerpo vacío: siempre el llamado exacto que confirmó el GET.
  confirmar: (cuerpo: CuerpoYaVoy) => api('/llamado-activo/', 'POST', cuerpo),
  capturarVigencia: () => {
    const vigente = capturarVigenciaSesion();
    return () => sesionActiva && vigente();
  },
  institucion: () => institucionSesion,
  mostrar: (alerta: AlertaLlamado, onYaVoy: () => void) => {
    iniciarAlertaLlamado(alerta.destino);
    const ficha = ++fichaVista;
    publicar({
      ficha,
      destino: alerta.destino,
      // Un toque sobre un aviso ya reemplazado no hace nada.
      yaVoy: () => {
        if (vista?.ficha === ficha) onYaVoy();
      },
    });
  },
  detener: () => {
    detenerAlertaLlamado();
    fichaVista++;
    publicar(null);
  },
});

/** Push, toque de notificación, foco o arranque: solo pide confirmar con el servidor. */
export function solicitarLlamado(origen: OrigenConsulta, data?: Record<string, unknown>): void {
  // Antes del login (apertura en frío) o con otro rol: no se ejecuta nada.
  if (!sesionActiva) return;
  if (data && pushLlamadoDeOtraInstitucion(data, institucionSesion)) return;
  void coordinador.solicitar(origen);
}

export function institucionLlamados(): string {
  return institucionSesion;
}

/**
 * Sondeo mientras la app esté abierta, solo para la sesión paciente vigente.
 * Un «Ya voy» silencia ese llamado en la sesión; un nuevo Llamar (nuevo `llamado_en`)
 * vuelve a alertar. Al detenerse (logout, cambio de rol o clínica) se descarta todo.
 */
export function startLlamadoPolling(opts: {
  enabled: boolean;
  institucion: string;
  intervalMs?: number;
}): () => void {
  coordinador.reiniciar();
  if (!opts.enabled) {
    sesionActiva = false;
    institucionSesion = '';
    return () => undefined;
  }
  sesionActiva = true;
  institucionSesion = opts.institucion || '';
  const intervalMs = opts.intervalMs ?? 4000;
  void coordinador.solicitar('arranque');
  const id = setInterval(() => void coordinador.solicitar('sondeo'), intervalMs);
  const sub = AppState.addEventListener('change', (estado) => {
    if (estado === 'active') void coordinador.solicitar('foco');
  });
  return () => {
    clearInterval(id);
    sub.remove();
    sesionActiva = false;
    institucionSesion = '';
    coordinador.reiniciar();
  };
}
