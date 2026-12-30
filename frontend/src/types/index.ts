// Tipos base
export interface BaseModel {
  id: number;
  created_at?: string;
  updated_at?: string;
}

/** Perfil extendido del usuario (UserProfile). */
export interface UserProfileData {
  fecha_nacimiento?: string | null;
  genero?: 'M' | 'F' | 'O' | null;
  direccion?: string | null;
  ciudad?: string | null;
  codigo_postal?: string | null;
  grupo_sanguineo?: string | null;
  alergias?: string | null;
  medicamentos_actuales?: string | null;
  contacto_emergencia_nombre?: string | null;
  contacto_emergencia_telefono?: string | null;
  contacto_emergencia_relacion?: string | null;
  edad?: number | null;
}

// Usuario
export interface User extends BaseModel {
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  nombre_completo?: string; // Nombre completo calculado (first_name + last_name)
  rol: 'ADMIN' | 'SECRETARIA' | 'SECRETARIA_LAB' | 'MEDICO' | 'PACIENTE' | 'ENFERMERIA' | 'LABORATORIO' | 'BIOQUIMICO' | 'KINESIOLOGO' | 'RADIOLOGO' | 'ECOGRAFISTA' | 'FONOAUDIOLOGO';
  telefono?: string;
  /** CEHTA / ICPL. Vacío = sin filtro de sede. */
  sedes?: Array<'CEHTA' | 'ICPL'>;
  is_active: boolean;
  is_staff?: boolean;
  is_superuser?: boolean;
  date_joined?: string;
  last_login?: string;
  profile?: UserProfileData | null;
  medico?: {
    id: number;
    matricula: string;
    nombre?: string;
    apellido?: string;
    ambito_atencion?: 'COMPLETO' | 'AMBULATORIO';
    duracion_slot_min?: number;
    especialidad?: {
      id: number;
      nombre: string;
    };
  };
  paciente?: {
    id: number;
    dni: string;
    fecha_nacimiento?: string;
    sexo?: 'M' | 'F';
  };
}

/** Payload para actualizar el propio perfil (self-service). */
export interface UpdateCurrentUserPayload {
  first_name?: string;
  last_name?: string;
  email?: string;
  telefono?: string;
  profile?: Partial<UserProfileData>;
  old_password?: string;
  new_password?: string;
  new_password_confirm?: string;
}

// Pacientes
export interface PacienteAfiliacion {
  id: number;
  obra_social: string;
  obra_social_id?: number | null;
  obra_social_nombre?: string | null;
  numero_afiliado?: string;
  plan?: string;
  es_principal: boolean;
  activo: boolean;
  creado_en?: string;
  actualizado_en?: string;
}

export interface Paciente extends BaseModel {
  /** Cuenta del portal vinculada (solo en la ficha completa; el listado liviano la omite). */
  user?: number | null;
  /** Años cumplidos, calculados por la API (solo lectura). */
  edad?: number | null;
  /** Ficha de control ambiental (UCO 4 / BOX), no una persona. */
  es_control_ambiental?: boolean;
  nombre: string;
  apellido: string;
  fecha_nacimiento: string;
  dni: string;
  telefono?: string;
  email?: string;
  direccion?: string;
  sexo?: 'M' | 'F' | 'O';
  estado_civil?: string;
  familiar_nombre?: string;
  familiar_telefono?: string;
  obra_social?: string;
  obra_social_id?: number | null;
  obra_social_nombre?: string | null;
  numero_afiliado?: string;
  plan_obra_social?: string;
  /** Afiliaciones activas (multi-OS). La principal se refleja en obra_social/numero_afiliado. */
  afiliaciones?: PacienteAfiliacion[];
  observaciones?: string;
  antecedentes_personales?: string;
  antecedentes_familiares?: string;
  genero?: 'M' | 'F' | 'O';
  grupo_sanguineo?: string;
  alergias?: string;
  antecedentes?: string;
}

// Médicos
export interface Medico extends BaseModel {
  sedes?: Array<'CEHTA' | 'ICPL'>;
  nombre: string;
  apellido: string;
  matricula: string;
  /** Nested en retrieve/detail; ausente en listados light. */
  especialidad?: Especialidad | null;
  /** PK plano del listado light (`MedicoLightSerializer`) / escritura. */
  especialidad_id?: number | null;
  /** Campo plano del listado light (`MedicoLightSerializer`). */
  especialidad_nombre?: string | null;
  /** COMPLETO (default) o AMBULATORIO (solo consultorio). */
  ambito_atencion?: 'COMPLETO' | 'AMBULATORIO';
  /** Intervalo de cada turno en la agenda ambulatoria (10/15/20/30/45/60). */
  duracion_slot_min?: number;
  telefono?: string | null;
  email?: string | null;
  activo: boolean;
  nombre_completo?: string;
  /** True si el médico tiene firma digital cargada (asociada al médico). */
  tiene_firma?: boolean;
  /** Solo escritura (upload); lectura usa firma_download_url. */
  firma?: File | string | null;
  firma_nombre?: string | null;
  firma_size?: number | null;
  firma_download_url?: string | null;
}

/** Directorio de profesionales no médicos (nutrición, kinesiología, etc.). */
export interface Profesional extends BaseModel {
  nombre: string;
  apellido: string;
  matricula: string;
  especialidad?: Especialidad | null;
  especialidad_nombre?: string | null;
  telefono?: string;
  email?: string;
  nombre_completo?: string;
}

export interface Especialidad extends BaseModel {
  nombre: string;
  descripcion?: string;
}

// NUEVO: Centros Físicos
export interface CentroFisico extends BaseModel {
  codigo: 'CEHTA' | 'PUEBLO_DE_LUIS';
  nombre: string;
  descripcion?: string;
  direccion?: string;
  telefono?: string;
  activo: boolean;
}

// NUEVO: Tipos de Atención
export interface TipoAtencion extends BaseModel {
  codigo: 'AMBULATORIA' | 'GUARDIA_CARDIOLOGICA' | 'INTERNACION_UCO' | 'INTERNACION_UCE' | 'CIRUGIA_AMBULATORIA' | 'CIRUGIA_COMPLEJA';
  nombre: string;
  descripcion?: string;
  centro_fisico: CentroFisico;
  requiere_internacion: boolean;
  es_urgencia: boolean;
  activo: boolean;
}

// NUEVO: Áreas de Internación
export interface AreaInternacion extends BaseModel {
  codigo: 'UCO' | 'UCE' | 'PISO_GENERAL' | 'CIRUGIA';
  nombre: string;
  descripcion?: string;
  centro_fisico: CentroFisico;
  capacidad_camas: number;
  activo: boolean;
}

// NUEVO: Camas de Internación
export interface CamaInternacion extends BaseModel {
  numero: string;
  area: AreaInternacion;
  estado: 'DISPONIBLE' | 'OCUPADA' | 'MANTENIMIENTO' | 'RESERVADA';
  tipo_cama: 'ESTANDAR' | 'UCI' | 'UCE' | 'POST_QUIRURGICA';
  activa: boolean;
}

// NUEVO: Internaciones
export interface Internacion extends BaseModel {
  paciente: Paciente;
  medico_responsable?: Medico;
}

// NUEVO: Archivos Médicos
export interface ArchivoMedico extends BaseModel {
  titulo: string;
  descripcion?: string;
  tipo_archivo: 'DICOM' | 'NIFTI' | 'RAYOS_X' | 'TOMOGRAFIA' | 'RESONANCIA' | 'ULTRASONIDO' | 'FOTO_CLINICA' | 'PATOLOGIA' | 'PDF' | 'OTRO';
  archivo?: string; // solo escritura (upload); lectura usa download_url
  archivo_nombre?: string | null;
  archivo_size?: number | null;
  download_url?: string | null;
  paciente_id: number;
  paciente_nombre?: string; // Agregado para mostrar el nombre del paciente
  consulta_id?: number;
  atencion_id?: number;
  fecha_subida: string;
  fecha_estudio?: string;
  subido_por: string;
  es_urgente: boolean;
}

// NUEVO: Internaciones (sistema antiguo)
export interface Internacion extends BaseModel {
  paciente: Paciente;
  medico_responsable?: Medico;
  cama: CamaInternacion;
  turno_origen?: Turno;
  fecha_ingreso: string;
  fecha_alta?: string;
  fecha_estimada_alta?: string;
  motivo_ingreso: string;
  diagnostico_ingreso?: string;
  plan_tratamiento?: string;
  estado: 'ACTIVA' | 'ALTA_MEDICA' | 'ALTA_VOLUNTARIA' | 'TRANSFERENCIA' | 'FALLECIMIENTO';
  observaciones?: string;
  numero_internacion: string;
  es_urgencia: boolean;
  duracion_dias?: number;
  centro_fisico?: CentroFisico;
  area_internacion?: AreaInternacion;
}

// NUEVO: Módulo de Gestión de Camas (Internación)
export interface Sector extends BaseModel {
  id: number;
  nombre: string;
  activo?: boolean;
}

export interface TipoDieta extends BaseModel {
  nombre: string;
  descripcion?: string;
  activo?: boolean;
}

export interface Cama extends BaseModel {
  id: number;
  nombre: string;
  activo?: boolean;
  sector: Sector | number; // Puede ser objeto o ID
  sector_nombre?: string; // Nombre del sector (solo lectura desde backend)
  estado: 'DISPONIBLE' | 'OCUPADA' | 'LIMPIEZA' | 'MANTENIMIENTO';
  aislada: boolean;
  internacion_actual?: {
    id_internacion: number;
    nombre_paciente: string;
    nombre_medico: string | null;
    diagnostico: string;
    fecha_ingreso: string;
    dias_internacion: number;
    tipo_dieta?: string | null;
  };
}

export interface PacienteCabeceraInternacion {
  paciente_id: number | null;
  nombre: string;
  apellido: string;
  dni: string;
  edad: number | null;
  estado_civil: string;
  obra_social?: string | null;
  numero_afiliado?: string | null;
  direccion?: string | null;
  telefono?: string | null;
  familiar_nombre: string;
  familiar_telefono: string;
  numero_internacion?: string | null;
  cama?: string | null;
  sector?: string | null;
  fecha_ingreso?: string | null;
  fecha_alta?: string | null;
}

export interface MedicacionHabitualInternacion {
  id: number;
  medicamento: string;
  dosis_mg_dia: string;
  fecha: string;
  registrado_por_nombre?: string | null;
}

export interface InternacionCama extends BaseModel {
  numero_internacion?: string | null;
  paciente: number;
  cama: number;
  medico: number | null;
  atencion_origen?: number | null;
  motivo_ingreso?: string | null;
  fecha_ingreso: string;
  fecha_alta: string | null;
  diagnostico_ingreso: string;
  diagnostico_cie?: DiagnosticoCIE10 | null;
  diagnostico_cie_id?: number | null;
  tipo_dieta?: TipoDieta | null;
  tipo_dieta_id?: number | null;
  /** Texto libre si la dieta no está en el catálogo. */
  dieta_texto?: string;
  /** Nombre a mostrar (texto libre o catálogo). */
  dieta_display?: string;
  alergias?: string;
  tiene_alergias?: boolean | null;
  anamnesis_ingreso?: string;
  examen_fisico_ingreso?: string;
  medicacion_habitual?: string;
  plan_estudio_tratamiento?: string;
  paciente_cabecera?: PacienteCabeceraInternacion;
  medicaciones_habituales?: MedicacionHabitualInternacion[];
  activo: boolean;
  nombre_paciente?: string;
  nombre_medico?: string | null;
  cama_nombre?: string;
  dias_internacion?: number;
}

// Recurso físico agendable
export interface Recurso extends BaseModel {
  nombre: string;
  ubicacion: 'CEHTA' | 'ICPL';
  ubicacion_display?: string;
  tipo_recurso:
    | 'CONSULTORIO'
    | 'GUARDIA'
    | 'SALA_PROCEDIMIENTO'
    | 'SALA_HEMODINAMIA'
    | 'QUIROFANO'
    | 'EXTRACCIONES';
  tipo_recurso_display?: string;
  activo: boolean;
}

export type ContextoAtencion = 'AMBULATORIA' | 'INTERNACION' | 'GUARDIA';
export type TipoEvolucionInternacion = 'EVOLUCION_DIARIA' | 'INTERCONSULTA' | 'NOTA_ENFERMERIA';
export type TipoIntervencion = 'CONSULTA' | 'ESTUDIO' | 'PROCEDIMIENTO' | 'CIRUGIA';
export type EstadoClinico = 'ABIERTA' | 'FINALIZADA' | 'EN_REVISION';

export interface EstudioDiagnostico extends BaseModel {
  nombre: string;
  descripcion?: string;
  activo: boolean;
}

/** Clasificación del catálogo de procedimientos (Etapa A1). */
export type ClasificacionQuirurgicaProcedimiento =
  | 'SIN_ASIGNAR'
  | 'NO_QUIRURGICO'
  | 'QUIRURGICO';

export interface ProcedimientoCatalogo extends BaseModel {
  nombre: string;
  descripcion?: string;
  activo: boolean;
  /** Históricos: SIN_ASIGNAR. Nuevas solicitudes proc/cirugía exigirán valor explícito (A2+). */
  clasificacion_quirurgica?: ClasificacionQuirurgicaProcedimiento;
}

export type TipoDocumento = 'INFORME' | 'ESTUDIO' | 'ANALISIS' | 'DIAGNOSTICO' | 'IMAGEN' | 'CONSENTIMIENTO' | 'OTRO';

export interface Documento extends BaseModel {
  atencion_id: number;
  tipo_documento: TipoDocumento;
  archivo?: string; // solo escritura
  archivo_nombre?: string | null;
  archivo_size?: number | null;
  download_url?: string | null;
  descripcion?: string | null;
  fecha_subida: string;
  usuario_cargador_id?: number | null;
  usuario_cargador_nombre?: string | null;
}

export interface ConsultaAmbulatoriaRecord extends BaseModel {
  atencion_id: number;
  anamnesis?: string | null;
  examen_fisico?: string | null;
  diagnostico_presuntivo?: string | null;
  plan_manejo?: string | null;
  antecedentes_relevantes?: string | null;
  alergias?: string | null;
  medicacion_actual?: string | null;
  diagnostico_definitivo?: string | null;
  observaciones_medicas?: string | null;
}

export interface EvolucionInternacionRecord extends BaseModel {
  atencion_id: number;
  tipo_evolucion: TipoEvolucionInternacion;
  tipo_evolucion_display?: string;
  fecha_evolucion?: string;
  subjetivo?: string | null;
  objetivo?: string | null;
  analisis?: string | null;
  plan?: string | null;
  signos_vitales_resumen?: string | null;
  diagnostico_actualizado?: string | null;
  plan_manejo?: string | null;
  observaciones?: string | null;
}

export interface RegistroProcedimientoRecord extends BaseModel {
  atencion_id: number;
  estudio?: EstudioDiagnostico | null;
  estudio_id?: number | null;
  procedimiento?: ProcedimientoCatalogo | null;
  procedimiento_id?: number | null;
  descripcion_procedimiento?: string | null;
  tipo_procedimiento?: 'DIAGNOSTICO' | 'TERAPEUTICO' | null;
  informe_medico?: string | null;
  hallazgos?: string | null;
  profesional_asistente?: Medico | null;
  profesional_asistente_id?: number | null;
  complicaciones?: string | null;
  adjunto_resultado?: string | null;
}

export interface RegistroQuirurgicoRecord extends BaseModel {
  atencion_id: number;
  anestesista: Medico;
  anestesista_id: number;
  procedimiento?: ProcedimientoCatalogo | null;
  procedimiento_id?: number | null;
  diagnostico_preoperatorio: string;
  diagnostico_postoperatorio?: string | null;
  protocolo_quirurgico: string;
  protocolo_protegido_por_modulo?: boolean;
  hallazgos_operatorios?: string | null;
  complicaciones?: string | null;
  recuento_instrumental_ok: boolean;
  equipo_quirurgico?: Array<{ nombre: string; rol: string }> | null;
  consentimiento_informado?: string | null;
  documentos_adjuntos?: Documento[];
}

export interface AtencionSummary {
  id: number;
  fecha_admision: string;
  tipo_atencion: 'CONSULTORIO' | 'SALA_PROCEDIMIENTO' | 'SALA_HEMODINAMIA' | 'QUIROFANO' | 'INTERNACION' | 'GUARDIA';
  tipo_intervencion?: TipoIntervencion;
  contexto_atencion?: ContextoAtencion;
  contexto_atencion_display?: string;
  internacion_id?: number | null;
  estado_clinico?: EstadoClinico;
  /** True si la consulta ambulatoria tiene al menos un campo de texto con contenido (API turnos) */
  consulta_cargada?: boolean;
  consulta_ambulatoria?: { id: number } | null;
  registro_procedimiento?: { id: number } | null;
  registro_quirurgico?: { id: number } | null;
}

export interface Atencion extends BaseModel {
  turno?: Turno | null;
  turno_id?: number | null;
  paciente: Paciente;
  paciente_id?: number | null;
  medico_principal: Medico;
  medico_principal_id?: number | null;
  fecha_admision: string;
  fecha_cierre?: string | null;
  tipo_atencion: 'CONSULTORIO' | 'SALA_PROCEDIMIENTO' | 'SALA_HEMODINAMIA' | 'QUIROFANO' | 'INTERNACION' | 'GUARDIA';
  tipo_intervencion: TipoIntervencion;
  contexto_atencion?: ContextoAtencion;
  contexto_atencion_display?: string;
  internacion_id?: number | null;
  /** True si existe Internacion con atencion_origen = esta atención (típico guardia). */
  derivada_a_internacion?: boolean;
  estado_clinico: EstadoClinico;
  observaciones_generales?: string | null;
  consulta_ambulatoria?: ConsultaAmbulatoriaRecord | null;
  evolucion_internacion?: EvolucionInternacionRecord | null;
  consulta_hc_id?: number | null;
  /** Órdenes LIMS de la consulta HC aún no FINALIZADO. */
  pedidos_lab_pendientes?: number;
  /** Estudios complementarios aún no informados/cerrados. */
  pedidos_estudios_pendientes?: number;
  registro_procedimiento?: RegistroProcedimientoRecord | null;
  registro_quirurgico?: RegistroQuirurgicoRecord | null;
  documentos: Documento[];
  signos_vitales?: SignosVitales[];
  ultimo_signo_vital?: SignosVitales | null;
  documentos_count?: number;
}

export interface SignosVitales extends BaseModel {
  atencion_id: number;
  rol_registrador?: string;
  fecha_registro: string;
  tension_arterial?: string | null;
  frecuencia_cardiaca?: number | null;
  frecuencia_respiratoria?: number | null;
  temperatura?: number | string | null;
  saturacion_oxigeno?: number | string | null;
  indice_masa_corporal?: number | string | null;
  peso?: number | string | null;
  talla?: number | string | null;
  registrado_por_id?: number | null;
  registrado_por_nombre?: string | null;
}

export interface PacienteTimelineEvent {
  id: string;
  type: string;
  title: string;
  subtitle?: string | null;
  date: string;
  /** Líneas de fecha ya etiquetadas (p. ej. Solicitud / Extracción sangre|orina). */
  date_lines?: string[] | null;
  critical?: boolean;
  nested?: boolean;
  episode_group_id?: string | null;
  episode_group_title?: string | null;
  atencion_id?: number | null;
  consulta_hc_id?: number | null;
  navigate_to?: string | null;
  meta?: Record<string, unknown>;
}

// Tipo para crear una atención
// El backend resuelve automáticamente paciente, medico_principal, tipo_atencion
// y tipo_intervencion desde el turno. Solo se requiere turno.
export interface CreateAtencionPayload {
  turno: number;  // ID del turno - el backend obtiene todo desde aquí
  // Campos opcionales (el backend los ignora si están presentes)
  observaciones_generales?: string | null;
}

// Turnos - ACTUALIZADO con recurso
export interface Turno extends BaseModel {
  paciente?: Paciente;
  paciente_id?: number;
  medico?: Medico;
  medico_id?: number;
  recurso?: Recurso;
  recurso_id?: number;
  fecha_hora?: string;
  fecha_hora_inicio: string;
  fecha_hora_fin?: string;
  motivo_reserva?: string;
  motivo_consulta?: string; // Mantener para compatibilidad
  /** Cómo se agendó: SISTEMA (online), TELEFONO o PRESENCIAL. */
  origen?: 'SISTEMA' | 'TELEFONO' | 'PRESENCIAL';
  /** M08: cobertura del turno (logística; no implica pago). */
  modalidad_cobertura?: 'PARTICULAR' | 'OBRA_SOCIAL' | '' | null;
  /** Secretaría reprogramó: el paciente debe aceptar o rechazar el nuevo horario. */
  requiere_aceptacion_paciente?: boolean;
  /** Sobreturno creado por secretaría sobre un slot ya ocupado. */
  es_sobreturno?: boolean;
  /** Turno agendado desde pedido de estudio del paciente (app/portal). */
  viene_de_pedido_estudio?: boolean;
  pedido_estudio_id?: number | null;
  estado: 'DISPONIBLE' | 'RESERVADO' | 'CONFIRMADO' | 'REALIZADO' | 'CANCELADO' | 'REAGENDADO';
  prioridad?: 'NORMAL' | 'ALTA' | 'URGENTE';
  notas_administrativas?: string;
  fecha_creacion?: string;
  ultima_modificacion?: string;
  atencion?: AtencionSummary | null;
  estudio_complementario?: {
    id: number;
    estado: string;
    practica?: string;
    tipo_actividad?: string | null;
    tipo_estudio_nombre?: string | null;
    procedimiento_catalogo_nombre?: string | null;
    medico_solicitante_id?: number | null;
  } | null;
}

// Historias Clínicas
export interface HistoriaClinica extends BaseModel {
  paciente: Paciente;
  numero_historia: string;
  fecha_apertura: string;
  activa: boolean;
}

export interface Consulta extends BaseModel {
  historia_clinica: HistoriaClinica;
  medico: Medico;
  turno?: Turno;
  fecha_hora_consulta: string;
  motivo_consulta_detalle: string;
  anamnesis?: string;
  examen_fisico?: string;
  diagnostico_presuntivo?: string;
  plan_manejo?: string;
  notas_medicas?: string;
  fecha_registro?: string;
  ultima_actualizacion?: string;
  // Campos optimizados del serializer (para evitar N+1 queries)
  paciente_nombre?: string;
  paciente_apellido?: string;
  paciente_dni?: string;
  paciente_id?: number;
}

export interface ConsultaArchivoResumen {
  id: number;
  titulo: string;
  tipo_archivo: string;
  descripcion?: string | null;
  fecha_subida: string;
  archivo_nombre?: string | null;
  download_url?: string | null;
}

export interface ConsultaEstudioResumen {
  id: number;
  practica: string;
  estado: string;
  tipo_estudio_nombre?: string | null;
  fecha_solicitud?: string | null;
  descripcion_clinica?: string;
}

export interface ConsultaResultadoLabResumen {
  id: number;
  tipo_examen?: number | null;
  tipo_examen_nombre?: string | null;
  tipo_examen_codigo?: string | null;
  tipo_examen_muestra_codigo?: string | null;
  valor_obtenido?: string | null;
  unidad?: string | null;
  estado?: string | null;
  es_patologico?: boolean | null;
  /** Compat revista / legacy. */
  examen?: string | null;
  valor?: string | null;
}

export interface ConsultaPanelLabResumen {
  id: number;
  codigo?: string | null;
  nombre: string;
  tipos_examen_ids: number[];
}

export interface ConsultaSolicitudLabResumen {
  id: number;
  numero?: string | null;
  estado: string;
  fecha_solicitud: string;
  material_pedido?: string;
  tipos_examen?: number[];
  tipos_examen_nombres: string[];
  paneles_nombres: string[];
  paneles_resumen?: ConsultaPanelLabResumen[];
  orden_grupos_informe?: string[];
  resultados: ConsultaResultadoLabResumen[];
  resultados_visibles?: boolean;
}

export interface ConsultaEstudioMicroResumen {
  id: number;
  numero?: string | null;
  estado: string;
  estado_general: string;
  fecha_solicitud?: string | null;
  material_pedido?: string;
  tipo_cultivo_nombre?: string | null;
  tipo_muestra_micro_nombre?: string | null;
  fecha_programada_toma?: string | null;
  tiene_informe_preliminar: boolean;
  tiene_informe_final: boolean;
}

export interface ConsultaDetalle extends Consulta {
  archivos?: ConsultaArchivoResumen[];
  estudios_complementarios?: ConsultaEstudioResumen[];
  solicitudes_laboratorio?: ConsultaSolicitudLabResumen[];
  estudios_microbiologia?: ConsultaEstudioMicroResumen[];
}

export interface DiagnosticoCIE10 extends BaseModel {
  codigo: string;
  descripcion: string;
  categoria?: string;
  capitulo?: string;
  enfermedad?: string;
  tipo_enfermedad?: string;
  activo?: boolean;
}

// Solicitudes
export interface Solicitud extends BaseModel {
  paciente: number;
  paciente_info?: {
    id: number;
    nombre: string;
    apellido: string;
    dni: string;
    nombre_completo: string;
  };
  medico_solicitante?: number;
  medico_solicitante_info?: {
    id: number;
    nombre: string;
    apellido: string;
    especialidad: string;
    nombre_completo: string;
  };
  medicos_asignados: number[];
  medicos_asignados_info?: {
    id: number;
    nombre: string;
    apellido: string;
    especialidad: string;
    nombre_completo: string;
  }[];
  tipo_solicitud: 'EXAMEN_LABORATORIO' | 'ESTUDIO_IMAGEN' | 'CONSULTA_ESPECIALISTA' | 'PROCEDIMIENTO' | 'OTRO';
  descripcion?: string;
  observaciones?: string;
  fecha_solicitud: string;
  fecha_limite?: string;
  fecha_completada?: string;
  estado: 'PENDIENTE' | 'EN_PROCESO' | 'COMPLETADA' | 'CANCELADA' | 'ERROR';
  prioridad: 'BAJA' | 'NORMAL' | 'ALTA' | 'URGENTE';
  lims_id?: string;
  sincronizado_lims: boolean;
  ultima_sincronizacion?: string;
  dias_pendiente?: number;
  esta_vencida?: boolean;
  medicos_asignados_display?: string;
  creado_por?: string;
  modificado_por?: string;
  fecha_creacion?: string;
  fecha_modificacion?: string;
}



export interface Medicamento extends BaseModel {
  nombre: string;
  principio_activo?: string;
  codigo_atc?: string;
  descripcion?: string;
  presentacion?: string;
  concentracion?: string;
  via_administracion?: string;
  activo: boolean;
}

// Laboratorio
export interface TipoExamen extends BaseModel {
  id: number;
  codigo: string;
  nombre: string;
  precio: string; // String para mantener compatibilidad con formato del backend
  unidad_medida?: string;
  activo: boolean;
  // Campos adicionales del backend (opcionales)
  abreviatura?: string;
  tipo_muestra_requerida?: number;
  tipo_muestra_nombre?: string;
  tipo_muestra_codigo?: string;
  rango_referencia_texto?: string;
}

export interface PanelExamen extends BaseModel {
  nombre: string;
  codigo: string;
  descripcion?: string;
  precio: number;
  examenes_componentes: TipoExamen[];
  activo: boolean;
}

export interface SolicitudExamen extends BaseModel {
  paciente: Paciente;
  medico: Medico;
  fecha_solicitud: string;
  fecha_programada?: string;
  numero_solicitud: string;
  examenes: TipoExamen[];
  paneles: PanelExamen[];
  total: number;
  estado: 'PENDIENTE' | 'EN_PROGRESO' | 'COMPLETADO' | 'CANCELADO';
  observaciones?: string;
  urgencia: boolean;
}

export interface ResultadoExamen extends BaseModel {
  solicitud_examen: SolicitudExamen;
  tipo_examen: TipoExamen;
  valor_numerico?: number;
  valor_texto?: string;
  valor_normal_min?: number;
  valor_normal_max?: number;
  valor_normal_texto?: string;
  unidad?: string;
  es_normal?: boolean;
  interpretacion_ia?: string;
  validado_por?: Medico;
  fecha_resultado: string;
  observaciones?: string;
}

// Panel
export interface DashboardStats {
  total_pacientes: number;
  total_medicos: number;
  turnos_hoy: number;
  consultas_hoy: number;
  solicitudes_pendientes: number;
  resultados_pendientes: number;
}

// API Responses
export interface ApiResponse<T> {
  count: number;
  next?: string;
  previous?: string;
  results: T[];
}

export interface ApiError {
  detail: string;
  code?: string;
}

export * from './estudios';
