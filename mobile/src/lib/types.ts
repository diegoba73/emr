export type RolMovil =
  | 'paciente'
  | 'medico'
  | 'secretaria'
  | 'secretaria_lab'
  | 'laboratorio'
  | 'bioquimico';

export type ContextoLab = 'GUARDIA' | 'AMBULATORIO' | 'INTERNACION';

export interface Perfil {
  id: number;
  nombre: string;
  rol: RolMovil;
  medico_id: number | null;
  paciente_id: number | null;
  ambito_atencion?: 'COMPLETO' | 'AMBULATORIO' | null;
  contextos_lab_permitidos?: ContextoLab[];
  contextos_lab?: Array<{ id: ContextoLab; label: string }>;
  puede_turnos?: boolean;
  puede_informes?: boolean;
  puede_validar_informes?: boolean;
  puede_pedir_lab?: boolean;
  puede_guardia?: boolean;
  puede_internacion?: boolean;
  /** Ficha OS+afiliado+plan completa para reservar (solo paciente). */
  cobertura_completa?: boolean | null;
  cobertura_mensaje?: string;
  /** Cobertura cargada en la ficha (solo paciente; servidores anteriores no la envían). */
  cobertura?: {
    obra_social_codigo: string;
    obra_social_nombre: string;
    numero_afiliado: string;
    plan: string;
  } | null;
  /** Modo de reserva de consultas en la app (TURNOS-M03; servidores anteriores no lo envían). */
  reserva_consulta?: ReservaConsulta | null;
  /**
   * TURNOS-M06 (aditivo): médico con ficha o secretaría asignada que verifica
   * transferencias. Solo decide si se muestra el acceso; el servidor revalida todo.
   */
  puede_verificar_transferencias?: boolean;
}

export interface ReservaConsulta {
  /** `SIN_COBRO`: reserva actual. `PARTICULAR_PAGO_TOTAL`: consulta particular con pago total. */
  modo: string;
  /** Si la app puede enviar la reserva directa (no afecta lectura ni reprogramación). */
  disponible: boolean;
  mensaje?: string;
  /** TURNOS-M06: `TRANSFERENCIA_CBU` cuando el alta pasa por retención + transferencia. */
  circuito?: string;
}

export type ModalidadCobertura = 'PARTICULAR' | 'OBRA_SOCIAL';

export interface Turno {
  id: number;
  medico_id: number;
  medico_nombre: string;
  paciente_nombre: string;
  fecha_hora_inicio: string;
  fecha_hora_fin: string;
  estado: string;
  asistencia_confirmada_en: string | null;
  /** Secretaría reprogramó: hay que aceptar o rechazar el nuevo horario. */
  requiere_aceptacion_paciente?: boolean;
  reprogramaciones_paciente?: number;
  puede_cancelar?: boolean;
  puede_reprogramar?: boolean;
  motivo_bloqueo_reprogramar?: string;
  /** ISO del límite de reprogramación (consulta pagada por app). */
  reprogramar_hasta?: string | null;
  medico_especialidad_id?: number | null;
  /** Estado para el paciente (RESERVADO, CONFIRMADO, EN_ATENCION, REALIZADO, CANCELADO). */
  estado_presentacion?: string;
  motivo_reserva?: string | null;
  /** Vacío en turnos anteriores a la elección particular / obra social. */
  modalidad_cobertura?: ModalidadCobertura | '';
  /** Nombre del estudio (tipo / motivo), mismo criterio que el calendario web. */
  estudio_nombre?: string | null;
  tipo: 'CONSULTA' | 'ESTUDIO';
  viene_de_pedido_estudio?: boolean;
  estudio_complementario?: {
    id: number;
    tipo_estudio_id?: number | null;
    tipo_estudio_nombre?: string | null;
  } | null;
  /**
   * TURNOS-M07a (aditivo): aviso por origen para el paciente titular. Ausente en
   * servidores anteriores y `null` en legacy/otros roles: se conserva el flujo previo.
   */
  aviso_asistencia?: AvisoAsistencia | null;
}

export interface AvisoAsistencia {
  /** `PRESENCIAL`: sacado en ventanilla. `PAGADO_APP`: consulta abonada por la app. */
  tipo: 'PRESENCIAL' | 'PAGADO_APP';
  /** ISO (Buenos Aires). */
  apertura: string;
  cierre: string;
  /** Hora del servidor al armar la respuesta: base para el desfase del reloj del teléfono. */
  hora_referencia: string;
  elegible: boolean;
  /** `ASISTIRE`/`NO_ASISTIRE` (presencial) o `REAGENDAR` (pagado por app). */
  acciones: string[];
  respondido: boolean;
  /** Límite de reagenda (14:00:00 hábil anterior); distinto del cierre. */
  reagendar_hasta: string | null;
}

/** Respuesta de `POST /turnos/{id}/respuesta-asistencia/` (TURNOS-M07a). */
export interface RespuestaAsistenciaResultado {
  respuesta: 'ASISTIRE' | 'NO_ASISTIRE';
  applied: boolean;
  estado: string;
  turno: Turno | null;
}

export interface PedidoEstudio {
  id: number;
  estado: 'PENDIENTE' | 'AGENDADO' | 'CANCELADO';
  origen_canal?: string;
  notas?: string;
  turno: number | null;
  estudio?: number | null;
  created_at: string;
  agendado_en?: string | null;
}

export interface AnuncioRecepcion {
  ok: boolean;
  modo: string;
  mensaje: string;
  llegada_id: number;
  turno_id?: number | null;
  codigo_llamado: string;
  numero_orden_dia?: number | null;
  tipo_actividad: string;
  puesto?: string;
  estado_flujo?: string;
  /** M08b (opcional): consulta pagada por la app; espera sin fila administrativa. */
  pagado_online?: boolean;
  mensaje_pago?: string;
}

export interface TurnoEstoyEnSalaEstado {
  turno_id: number;
  tipo_actividad: string;
  en_ventana: boolean;
  puedo_estoy_en_sala: boolean;
  anunciado: boolean;
  /** La consulta ya pasó con el médico o terminó (servidores nuevos). */
  en_curso?: boolean;
  codigo_llamado?: string;
  /** M08b (opcional, solo titular): pagada por la app. Ausente si un bloqueo lo impide. */
  pagado_online?: boolean;
  mensaje_pago?: string;
  /** M08b (opcional): ventana «Estoy en sala» [desde, hasta) en ISO con zona. */
  ventana_desde?: string;
  ventana_hasta?: string;
}

export interface RecepcionHoy {
  /** M08b (opcional): hora del servidor (ISO con zona) con la que se calculó la respuesta. */
  servidor_ahora?: string;
  turno_hoy_id: number | null;
  puedo_estoy_en_sala: boolean;
  /** Estado por turno de hoy (consulta/estudio) para badges/botones. */
  turnos_estoy_en_sala?: TurnoEstoyEnSalaEstado[];
  estoy_en_sala: AnuncioRecepcion | null;
  lab: AnuncioRecepcion | null;
}

export interface Medico {
  id: number;
  nombre: string;
  apellido: string;
  nombre_completo?: string;
  especialidad_nombre?: string;
  especialidad_id?: number | null;
}

export interface Slot {
  horario_id: number;
  inicio: string;
  fin: string;
  duracion_min: number;
  tipo: 'CONSULTA' | 'ESTUDIO';
  recurso_id?: number | null;
  recurso_nombre?: string | null;
}

export interface InformeResumen {
  id: number;
  numero: string | null;
  paciente_nombre: string;
  estado: string;
  estado_display: string;
  es_parcial: boolean;
  fecha_solicitud: string | null;
  puede_descargar_pdf: boolean;
  puede_validar: boolean;
  puede_desvalidar?: boolean;
  puede_informar_parcial: boolean;
}

export interface ConsultaResumen {
  id: number;
  fecha: string | null;
  medico_nombre: string;
  tipo_intervencion: string;
  tipo_intervencion_display: string;
  contexto_atencion: string;
  contexto_display: string;
  estado_clinico: string;
}

export interface EstudioInformeResumen {
  id: number;
  titulo: string;
  estado: string;
  estado_display?: string;
  version?: number;
  es_vigente?: boolean;
  puede_descargar_pdf: boolean;
}

export interface EstudioResumen {
  id: number;
  paciente_nombre: string;
  paciente_dni: string;
  tipo_nombre: string;
  tipo_actividad: string;
  estado: string;
  estado_display: string;
  fecha_solicitud: string | null;
  informes: EstudioInformeResumen[];
}

export interface ResultadoMovil {
  id: number;
  tipo_examen: number;
  tipo_examen_nombre?: string;
  tipo_examen_codigo?: string;
  tipo_examen_muestra_codigo?: string | null;
  valor_obtenido?: string | null;
  valor_numerico?: number | null;
  unidad?: string | null;
  tipo_examen_rango_referencia?: string | null;
  rango_referencia_snapshot?: string | null;
  fuera_de_rango?: boolean;
  critico?: boolean;
  es_patologico?: boolean;
  es_critico?: boolean;
}

export interface PanelResumenOrdenMovil {
  id: number;
  codigo?: string | null;
  nombre: string;
  tipos_examen_ids: number[];
}

export interface OrdenInformeMovil {
  resultados?: ResultadoMovil[];
  estado?: string;
  paneles_resumen?: PanelResumenOrdenMovil[];
  orden_grupos_informe?: string[];
}

export interface PacienteLabMovil {
  id: number;
  dni: string;
  nombre: string;
  apellido: string;
  nombre_completo: string;
  internacion_activa: boolean;
  sector_internacion?: string | null;
  contexto_sugerido: ContextoLab;
}

export interface LabCatalogItem {
  kind: 'examen' | 'panel';
  id: number;
  codigo: string;
  nombre: string;
  favorito?: boolean;
  examenes_ids?: number[];
}

export interface PaqueteLabMovil {
  id: number;
  codigo: string;
  nombre: string;
  contexto: ContextoLab;
  descripcion: string;
  paneles: LabCatalogItem[];
  examenes: LabCatalogItem[];
}

export interface OrdenLabMovilResumen {
  id: number;
  numero: string | null;
  estado: string;
  origen_solicitud: string;
  origen_display: string;
  paciente_nombre: string;
  paciente_dni: string;
  fecha_programada_toma: string | null;
}
