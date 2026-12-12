import { api } from './apiService';
import type { Paciente } from '../types';

export interface RegistroFusion {
  clave: string;
  etiqueta: string;
  duplicado: number;
  conservar: number;
}

export interface PrevisualizacionFusion {
  conservar: Paciente;
  duplicado: Paciente;
  registros: RegistroFusion[];
  campos_completables: string[];
  bloqueos: string[];
  avisos: string[];
  puede_fusionar: boolean;
}

export interface ResultadoFusion {
  paciente_conservado_id: number;
  paciente_eliminado_id: number;
  registros_movidos: Record<string, number>;
  consultas_hc_movidas: number;
  campos_completados: string[];
  dni_reemplazado: boolean;
  cuenta_usuario_movida: boolean;
  paciente: Paciente;
}

export async function getGruposSospechosos(): Promise<Paciente[][]> {
  const { data } = await api.get('/pacientes/fusion/sospechosos/');
  return (data?.grupos ?? []) as Paciente[][];
}

export async function previsualizarFusion(
  conservarId: number,
  duplicadoId: number
): Promise<PrevisualizacionFusion> {
  const { data } = await api.get('/pacientes/fusion/previsualizar/', {
    params: { conservar_id: conservarId, duplicado_id: duplicadoId },
  });
  return data as PrevisualizacionFusion;
}

export async function ejecutarFusion(args: {
  conservarId: number;
  duplicadoId: number;
  confirmarDniDuplicado: string;
  completarDatos: boolean;
  usarDniDuplicado: boolean;
}): Promise<ResultadoFusion> {
  const { data } = await api.post('/pacientes/fusion/ejecutar/', {
    conservar_id: args.conservarId,
    duplicado_id: args.duplicadoId,
    confirmar_dni_duplicado: args.confirmarDniDuplicado,
    completar_datos: args.completarDatos,
    usar_dni_duplicado: args.usarDniDuplicado,
  });
  return data as ResultadoFusion;
}

/** Bloqueos que devuelve el backend (409) — mensajes propios, sin datos crudos. */
export function bloqueosDeError(error: unknown): string[] {
  const data = (error as { response?: { status?: number; data?: { bloqueos?: unknown } } })?.response;
  if (data?.status === 409 && Array.isArray(data.data?.bloqueos)) {
    return data.data!.bloqueos as string[];
  }
  return [];
}
