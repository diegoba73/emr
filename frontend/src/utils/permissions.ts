import type { Paciente, User } from '../types';
import {
  isLecturaOperativaRole,
  isOperadorLimsRole,
  isSecretariaEmrRole,
  isSecretariaInstitucionalRole,
  isSecretariaLabRole,
} from './roles';
import { userHasCapacidad } from './sedes';
import {
  canAccessLimsModule,
  canAccessMicrobiologia,
  canOperateLims,
  canOperateMicrobiologia,
  canValidarOrdenLims,
  canValidarInformeMicro,
  normalizeRol,
} from './limsAccess';

export { normalizeRol };
export {
  canAccessLimsModule as canAccessLims,
  canOperateLims,
  canValidarOrdenLims as canValidateLims,
  canAccessMicrobiologia,
  canOperateMicrobiologia,
  canValidarInformeMicro as canValidateMicrobiologia,
};

export type NormalizedAppRole =
  | 'admin'
  | 'medico'
  | 'secretaria'
  | 'secretaria_lab'
  | 'enfermeria'
  | 'laboratorio'
  | 'bioquimico'
  | 'kinesiologo'
  | 'radiologo'
  | 'ecografista'
  | 'fonoaudiologo'
  | 'paciente'
  | 'sin_rol';

export {
  isProfesionalEstudioRole,
  isLecturaOperativaRole,
  isOperadorLimsRole,
  isSecretariaEmrRole,
  isSecretariaInstitucionalRole,
  isSecretariaLabRole,
  isSecretariaEntregaInformeRole,
} from './roles';

/** Rol operador LIMS (puede tener `is_staff` para Django admin sin acceso EMR PHI). */
export function isLaboratorioRole(user: User | null | undefined): boolean {
  if (!user) return false;
  return isOperadorLimsRole(normalizeRol(user));
}

/**
 * Staff/admin con bypass EMR global. Excluye `rol=laboratorio` aunque `is_staff=true`.
 * Alineado con backend `emr_staff_or_admin_global`.
 */
export function isEmrStaffOrAdmin(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  if (isLaboratorioRole(user)) return false;
  return Boolean(user.is_superuser || user.is_staff || normalizeRol(user) === 'admin');
}

/** Alias de `isEmrStaffOrAdmin` para permisos EMR (no usar para LIMS). */
export function isStaffOrAdmin(user: User | null | undefined): boolean {
  return isEmrStaffOrAdmin(user);
}

/** Lectura global de pacientes (admin/staff/secretaría/enfermería/operativos). */
function hasPacientesLecturaGlobal(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isStaffOrAdmin(user)) return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || isSecretariaEmrRole(rol) || rol === 'enfermeria' || isLecturaOperativaRole(rol);
}

/** Lista / módulo pacientes (médico, operativos y roles administrativos; no paciente). */
export function canAccessPacientes(user: User | null | undefined): boolean {
  if (!user) return false;
  if (hasPacientesLecturaGlobal(user)) return true;
  return normalizeRol(user) === 'medico';
}

/**
 * Fusión de pacientes duplicados: admin y secretaría de laboratorio.
 * Alineado con backend `usuarios.roles.ROLES_FUSION_PACIENTES` (+ superuser).
 */
export function canFusionarPacientes(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  const rol = normalizeRol(user);
  return rol === 'admin' || rol === 'secretaria_lab';
}

/** Reclasificar una ficha existente es una acción exclusiva del rol administrador. */
export function canConvertirControlAmbiental(user: User | null | undefined): boolean {
  return !!user && user.is_active !== false && normalizeRol(user) === 'admin';
}

/** Alta de paciente: admin, secretaría / secretaría lab y médico. */
export function canCreatePaciente(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  const rol = normalizeRol(user);
  if (isOperadorLimsRole(rol) || isLecturaOperativaRole(rol)) return false;
  return isSecretariaEmrRole(rol) || rol === 'medico';
}

/** Listado / gestión de médicos: admin, secretaría y operadores LIMS. */
export function canAccessMedicos(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  const rol = normalizeRol(user);
  if (isOperadorLimsRole(rol)) return true;
  if (user.is_staff && !isLaboratorioRole(user)) return true;
  return isSecretariaEmrRole(rol);
}

/** Alta/edición de ficha médico (sin DELETE para lab/bio; API lo restringe). */
export function canCreateMedico(user: User | null | undefined): boolean {
  return canAccessMedicos(user);
}

/** Vista 360 / detalle de paciente (médico/admin o paciente sobre su ficha). */
export function canAccessPaciente360(user: User | null | undefined): boolean {
  if (!user) return false;
  if (hasPacientesLecturaGlobal(user)) return true;
  if (isStaffOrAdmin(user)) return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || rol === 'paciente';
}

/** Solicitudes genéricas EMR (PERM-01): laboratorio/bioquímico/secretaria_lab usan LIMS. */
export function canAccessSolicitudes(user: User | null | undefined): boolean {
  if (!user) return false;
  // Portal clínico /solicitudes: no para operadores LIMS ni secretaría lab (menú LIMS).
  if (isLaboratorioRole(user) || isSecretariaLabRole(normalizeRol(user))) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  const rol = normalizeRol(user);
  // Secretaría institucional: portal clínico para ver/entregar informes liberados.
  return isSecretariaInstitucionalRole(rol) || rol === 'enfermeria' || rol === 'medico' || rol === 'paciente';
}

/** Archivos médicos: lectura para admin, médico, secretaría institucional, enfermería y paciente.
 * Operadores LIMS (laboratorio/bioquímico) y secretaría lab: sin menú/acceso.
 */
export function canAccessArchivosMedicos(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isLaboratorioRole(user) || isSecretariaLabRole(normalizeRol(user))) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || isSecretariaInstitucionalRole(rol) || rol === 'enfermeria' || rol === 'paciente';
}

/** Crear/editar archivo médico (CanWriteArchivoMedico). Paciente: solo lectura. */
export function canWriteArchivoMedico(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  return normalizeRol(user) === 'medico';
}

/** Operadores de laboratorio: editan la ficha salvo antecedentes y observaciones. */
const ROLES_EDICION_LIMITADA_PACIENTE = ['laboratorio', 'bioquimico'];

/** Actualización demográfica de pacientes: secretarías, médico, laboratorio, bioquímico y admin. */
export function canUpdatePacienteDemographics(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  const rol = normalizeRol(user);
  return isSecretariaEmrRole(rol) || rol === 'medico' || ROLES_EDICION_LIMITADA_PACIENTE.includes(rol);
}

/** Antecedentes y observaciones de la ficha: quien edita, salvo laboratorio y bioquímico (solo lectura). */
export function canEditDatosClinicosPaciente(user: User | null | undefined): boolean {
  if (!canUpdatePacienteDemographics(user)) return false;
  return Boolean(user?.is_superuser) || !ROLES_EDICION_LIMITADA_PACIENTE.includes(normalizeRol(user ?? null));
}

/** Laboratorio y bioquímico (no superuser): editan la ficha con límites (espejo del backend). */
export function esEdicionLimitadaPaciente(user: User | null | undefined): boolean {
  return canUpdatePacienteDemographics(user) && !canEditDatosClinicosPaciente(user);
}

/**
 * DNI y email solo lectura para la edición limitada sobre una persona sin cuenta del portal:
 * el autovínculo usa esos datos. Si la ficha no trae `user` (listado liviano) se asume sin
 * cuenta, igual que el 403 del backend en el peor caso. Los sitios ambientales no se vinculan.
 */
export function identidadPacienteSoloLectura(
  user: User | null | undefined,
  paciente: Pick<Paciente, 'user' | 'es_control_ambiental'> | null | undefined
): boolean {
  if (!esEdicionLimitadaPaciente(user)) return false;
  if (paciente?.es_control_ambiental) return false;
  return paciente?.user == null;
}

const CAMPOS_CLINICOS_PACIENTE = ['antecedentes_personales', 'antecedentes_familiares', 'observaciones'];
const CAMPOS_IDENTIDAD_AUTOVINCULO = ['dni', 'email'];

/** Si un campo de la ficha se puede editar en línea (ficha 360 / vista integrada). */
export function campoPacienteEditable(
  user: User | null | undefined,
  paciente: Pick<Paciente, 'user' | 'es_control_ambiental'> | null | undefined,
  campo: string
): boolean {
  if (!canUpdatePacienteDemographics(user)) return false;
  if (CAMPOS_CLINICOS_PACIENTE.includes(campo)) return canEditDatosClinicosPaciente(user);
  if (CAMPOS_IDENTIDAD_AUTOVINCULO.includes(campo)) return !identidadPacienteSoloLectura(user, paciente);
  return true;
}

/** Diagnósticos / problemas clínicos: médico y admin. */
export function canEditProblemasClinicos(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  return normalizeRol(user) === 'medico';
}

/** Eliminación física de pacientes: solo admin/superuser (duplicados sin historia). */
export function canDeletePaciente(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return normalizeRol(user) === 'admin';
}

/** Descarga de archivo (misma política de módulo; objeto validado en backend). */
export function canDownloadArchivoMedico(user: User | null | undefined): boolean {
  return canAccessArchivosMedicos(user);
}

/** Auditoría (IsAuditAdmin): superuser, staff o rol admin; laboratorio excluido. */
export function canAccessAuditoria(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  if (isLaboratorioRole(user)) return false;
  if (user.is_superuser || user.is_staff) return true;
  return normalizeRol(user) === 'admin';
}

/** Médico con ámbito solo ambulatorio (sin guardia ni internación). */
export function isMedicoSoloAmbulatorio(user: User | null | undefined): boolean {
  if (!user) return false;
  if (normalizeRol(user) !== 'medico') return false;
  return user.medico?.ambito_atencion === 'AMBULATORIO';
}

/**
 * Módulo /atenciones (QA-ROLE-01): admin/staff, médico, enfermería (lectura), paciente (lectura propia).
 * Secretaría, laboratorio, bioquímico y sin rol: bloqueados (secretaría opera Guardia por separado).
 */
export function canAccessAtenciones(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isLaboratorioRole(user)) return false;
  if (isStaffOrAdmin(user)) return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || rol === 'enfermeria' || rol === 'paciente';
}

/**
 * Guardia: médico (no solo ambulatorio), enfermería (lectura), ambas secretarías
 * y admin/staff. Requiere capacidad de sede (CEHTA no tiene guardia).
 */
export function canAccessGuardia(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isMedicoSoloAmbulatorio(user)) return false;
  if (!userHasCapacidad(user, 'guardia')) return false;
  if (isStaffOrAdmin(user)) return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || rol === 'enfermeria' || isSecretariaEmrRole(rol);
}

/**
 * Mutaciones clínicas en atenciones/guardia: admin/staff, médico y ambas secretarías
 * (objeto y alcance validados en backend).
 */
export function canOperateAtenciones(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isStaffOrAdmin(user)) return true;
  const rol = normalizeRol(user);
  return rol === 'medico' || isSecretariaEmrRole(rol);
}

/** Catálogos clínicos (CIE-10, estudios, etc.): lectura admin/médico (sin secretaría/enfermería/LIMS). */
export function canAccessCatalogosClinicos(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  if (isLaboratorioRole(user)) return false;
  if (isStaffOrAdmin(user)) return true;
  return normalizeRol(user) === 'medico';
}

/** Edición de catálogos clínicos (secretaría: solo lectura). */
export function canEditCatalogosClinicos(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  if (isLaboratorioRole(user)) return false;
  if (isStaffOrAdmin(user)) return true;
  return normalizeRol(user) === 'medico';
}

/** Catálogo quirúrgico jerárquico: escritura solo admin/superuser. */
export function canEditCirugiaCatalogo(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return normalizeRol(user) === 'admin';
}

/** Dashboard BI / indicadores de calidad — solo bioquímico. */
export function canAccessBiDashboard(user: User | null | undefined): boolean {
  if (!user) return false;
  return normalizeRol(user) === 'bioquimico';
}

/** Panel de internación: lectura de camas/internados.
 * Médico/enfermería/secretaría/kine/admin; operadores LIMS (laboratorio/bioquímico) solo lectura.
 * Requiere capacidad de sede (`internacion`: CEHTA e ICPL). Escritura: `internacion_escritura` (solo ICPL).
 */
export function canAccessInternacion(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (isMedicoSoloAmbulatorio(user)) return false;
  if (!userHasCapacidad(user, 'internacion')) return false;
  const rol = normalizeRol(user);
  return (
    rol === 'medico' ||
    rol === 'enfermeria' ||
    isSecretariaEmrRole(rol) ||
    rol === 'kinesiologo' ||
    isOperadorLimsRole(rol)
  );
}

/** Infraestructura de camas/sectores: sin secretaría. Requiere escritura de sede. */
export function canManageInternacionInfra(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (isLaboratorioRole(user)) return false;
  if (isMedicoSoloAmbulatorio(user)) return false;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  const rol = normalizeRol(user);
  return rol === 'medico' || rol === 'enfermeria';
}

/** Ingreso, edición y evoluciones de internación: médico, enfermería y admin. */
export function canOperateInternacionClinica(user: User | null | undefined): boolean {
  return canManageInternacionInfra(user);
}

/** Ingresar paciente a cama: médico, enfermería y admin. */
export function canAdmitirInternacion(user: User | null | undefined): boolean {
  return canOperateInternacionClinica(user);
}

/** Alta de internación: solo médico y admin. Requiere escritura de sede. */
export function canDarAltaInternacion(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (isLaboratorioRole(user)) return false;
  if (isMedicoSoloAmbulatorio(user)) return false;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  return normalizeRol(user) === 'medico';
}

/** Alta de gestión (administrativa, obra social): secretarías y admin. Requiere escritura de sede. */
export function canRegistrarAltaGestion(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  return isSecretariaEmrRole(normalizeRol(user));
}

/** Corregir o anular un alta de gestión ya registrada: solo admin. */
export function canCorregirAltaGestion(user: User | null | undefined): boolean {
  return Boolean(user && (user.is_superuser || normalizeRol(user) === 'admin'));
}

/** Hojas médicas de internación (indicaciones, medicación, ingreso, SOAP). */
export function canWriteHcMedico(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (isMedicoSoloAmbulatorio(user)) return false;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  return normalizeRol(user) === 'medico';
}

/** Controles, balance y notas de enfermería. */
export function canWriteHcEnfermeria(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  return normalizeRol(user) === 'enfermeria';
}

/** Hoja de kinesiología. */
export function canWriteHcKinesiologia(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser || normalizeRol(user) === 'admin') return true;
  if (!userHasCapacidad(user, 'internacion_escritura')) return false;
  return normalizeRol(user) === 'kinesiologo';
}

/** Pestaña inicial del modal Gestionar Paciente (0=datos, 1=HC, 2=revista, 3=lab, 4=estudios). */
export function getDefaultInternacionModalTab(user: User | null | undefined): number {
  if (canWriteHcEnfermeria(user) || canWriteHcKinesiologia(user)) {
    return 2;
  }
  return 0;
}

/** Portal del paciente — acceso base. */
export function canAccessPortal(user: User | null | undefined): boolean {
  return normalizeRol(user ?? null) === 'paciente';
}

export function canAccessPortalTurnos(user: User | null | undefined): boolean {
  return canAccessPortal(user);
}

export function canAccessPortalResultados(user: User | null | undefined): boolean {
  return canAccessPortal(user);
}

export function canAccessPortalDocumentos(user: User | null | undefined): boolean {
  return canAccessPortal(user);
}

export function canAccessPortalHistoria(user: User | null | undefined): boolean {
  return canAccessPortal(user);
}

export { isPacienteRole } from './navLabels';


/** Estadísticas LIMS (volúmenes / %): admin, bioquímico, secretaría lab. */
export function canAccessEstadisticasLims(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  const rol = normalizeRol(user);
  return rol === 'admin' || rol === 'bioquimico' || isSecretariaLabRole(rol);
}

export function canManageHorarios(user: User | null | undefined): boolean {
  if (!user) return false;
  if (isLaboratorioRole(user)) return false;
  if (user.is_superuser) return true;
  const rol = normalizeRol(user);
  return rol === 'admin' || isSecretariaInstitucionalRole(rol);
}

/** Tablero de recepción del día (secretaria, médico, lab cola L, admin, enfermería).
 * Bioquímico no usa recepción/cola de extracciones.
 */
export function canAccessRecepcion(user: User | null | undefined): boolean {
  if (!user) return false;
  const rol = normalizeRol(user);
  if (rol === 'bioquimico') return false;
  // Laboratorio / secretaria_lab: solo cola L (extracciones) en el mismo tablero.
  if (isSecretariaLabRole(rol) || rol === 'laboratorio') return true;
  if (user.is_superuser || user.is_staff) return true;
  return (
    rol === 'admin' ||
    rol === 'enfermeria' ||
    rol === 'medico' ||
    isSecretariaInstitucionalRole(rol)
  );
}

/**
 * @deprecated La cola del médico se unificó en `/recepcion`.
 * Se mantiene por compatibilidad de imports/tests; siempre false.
 */
export function canAccessMedicoCola(_user: User | null | undefined): boolean {
  return false;
}

/** CRUD puestos/reglas de recepción. */
export function canConfigRecepcion(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return normalizeRol(user) === 'admin';
}

/** ABM de novedades del home: solo admin / superuser. */
export function canManageNovedades(user: User | null | undefined): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return normalizeRol(user) === 'admin';
}
