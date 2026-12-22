import { apiClient as api } from './apiClient';

const BASE = '/caja-presencial';

export interface CajaResumen {
  tipo_prestacion: 'CONSULTA' | 'ESTUDIO';
  modalidad: 'PARTICULAR' | 'OBRA_SOCIAL';
  sede: string;
  cuenta_abierta: boolean;
  importe_total: string | null;
  cobrado: string;
  saldo: string | null;
  garantia: { estado: string | null; importe: string | null };
  cobros: { id: number; concepto: string; importe: string; fecha: string }[];
}

export interface GarantiaPendiente {
  turno_id: number;
  paciente_nombre: string;
  medico_nombre: string;
  inicio: string;
  importe: string;
  puede_devolver: boolean;
}

export const getCajaHabilitada = async (): Promise<boolean> =>
  (await api.get(`${BASE}/estado/`)).data?.habilitada === true;

export const getCajaTurno = async (turnoId: number): Promise<CajaResumen> =>
  (await api.get(`${BASE}/turnos/${turnoId}/`)).data;

export const abrirCajaTurno = async (turnoId: number): Promise<CajaResumen> =>
  (await api.post(`${BASE}/turnos/${turnoId}/abrir/`, {})).data;

export const fijarValorCaja = async (turnoId: number, importe: string): Promise<CajaResumen> =>
  (await api.post(`${BASE}/turnos/${turnoId}/valor/`, { importe })).data;

export const cobrarCaja = async (
  turnoId: number,
  importe: string,
  clave: string
): Promise<CajaResumen> =>
  (await api.post(`${BASE}/turnos/${turnoId}/cobros/`, { importe, clave })).data;

export const cobrarGarantiaCaja = async (turnoId: number, clave: string): Promise<CajaResumen> =>
  (await api.post(`${BASE}/turnos/${turnoId}/garantia/`, { clave })).data;

export const devolverGarantiaCaja = async (turnoId: number): Promise<void> => {
  await api.post(`${BASE}/turnos/${turnoId}/garantia/devolver/`, {});
};

export const listarGarantiasPendientes = async (): Promise<GarantiaPendiente[]> =>
  (await api.get(`${BASE}/garantias-pendientes/`)).data?.garantias || [];
