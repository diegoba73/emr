import type { User } from '../types';
import {
  canManageHorarios,
  canAccessRecepcion,
  canAccessArchivosMedicos,
  canAccessAtenciones,
  canAccessAuditoria,
  canAccessPacientes,
  canAccessPaciente360,
  canAccessSolicitudes,
  canAccessInternacion,
  canAccessGuardia,
  canManageInternacionInfra,
  canOperateInternacionClinica,
  canAdmitirInternacion,
  canDarAltaInternacion,
  canWriteHcMedico,
  canWriteHcEnfermeria,
  canWriteHcKinesiologia,
  canCreatePaciente,
  canConvertirControlAmbiental,
  canFusionarPacientes,
  canCreateMedico,
  canAccessMedicos,
  canDeletePaciente,
  campoPacienteEditable,
  canEditDatosClinicosPaciente,
  canUpdatePacienteDemographics,
  identidadPacienteSoloLectura,
  canDownloadArchivoMedico,
  canWriteArchivoMedico,
  canAccessLims,
  canValidateLims,
  canAccessMicrobiologia,
  canValidateMicrobiologia,
  canOperateAtenciones,
  isEmrStaffOrAdmin,
  isLaboratorioRole,
} from './permissions';
import { canViewTurnosAgenda, canMutateTurnosGlobally } from './turnoPermissions';

function user(overrides: Partial<User> & Pick<User, 'rol'>): User {
  return {
    id: 1,
    username: 'u',
    email: 'u@test.com',
    first_name: 'U',
    last_name: 'Test',
    is_active: true,
    is_superuser: false,
    is_staff: false,
    ...overrides,
  };
}

describe('canAccessPacientes', () => {
  it('permite roles clínicos/administrativos y médico en listado', () => {
    expect(canAccessPacientes(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'MEDICO' }))).toBe(true);
  });

  it('no permite paciente en listado /pacientes', () => {
    expect(canAccessPacientes(user({ rol: 'PACIENTE' }))).toBe(false);
  });

  it('permite paciente en vista 360 propia', () => {
    expect(canAccessPaciente360(user({ rol: 'PACIENTE' }))).toBe(true);
  });

  it('permite laboratorio, bioquímico y profesionales de estudio en listado operativo', () => {
    expect(canAccessPacientes(user({ rol: 'LABORATORIO' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'BIOQUIMICO' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'RADIOLOGO' }))).toBe(true);
    expect(canAccessPacientes(user({ rol: 'KINESIOLOGO' }))).toBe(true);
    expect(canAccessPacientes(null)).toBe(false);
  });

  it('permite staff aunque rol no sea admin', () => {
    expect(canAccessPacientes(user({ rol: 'MEDICO', is_staff: true }))).toBe(true);
  });
});

it('solo el rol administrador activo puede convertir una ficha en sitio ambiental', () => {
  expect(canConvertirControlAmbiental(user({ rol: 'ADMIN' }))).toBe(true);
  expect(canConvertirControlAmbiental(user({ rol: 'ADMIN', is_active: false }))).toBe(false);
  expect(canConvertirControlAmbiental(user({ rol: 'SECRETARIA_LAB', is_staff: true }))).toBe(false);
  expect(canConvertirControlAmbiental(user({ rol: 'MEDICO', is_superuser: true }))).toBe(false);
  expect(canConvertirControlAmbiental(null)).toBe(false);
});

describe('canFusionarPacientes', () => {
  it('solo admin, secretaría de laboratorio y superuser', () => {
    expect(canFusionarPacientes(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canFusionarPacientes(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canFusionarPacientes(user({ rol: 'PACIENTE', is_superuser: true }))).toBe(true);
    expect(canFusionarPacientes(user({ rol: 'SECRETARIA' }))).toBe(false);
    expect(canFusionarPacientes(user({ rol: 'MEDICO' }))).toBe(false);
    expect(canFusionarPacientes(user({ rol: 'LABORATORIO', is_staff: true }))).toBe(false);
    expect(canFusionarPacientes(null)).toBe(false);
  });
});

describe('canCreatePaciente', () => {
  it('permite admin, secretaría, secretaría lab y médico', () => {
    expect(canCreatePaciente(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canCreatePaciente(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canCreatePaciente(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canCreatePaciente(user({ rol: 'MEDICO' }))).toBe(true);
  });

  it('no permite laboratorio, bioquímico, paciente ni enfermería', () => {
    expect(canCreatePaciente(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canCreatePaciente(user({ rol: 'BIOQUIMICO' }))).toBe(false);
    expect(canCreatePaciente(user({ rol: 'PACIENTE' }))).toBe(false);
    expect(canCreatePaciente(user({ rol: 'ENFERMERIA' }))).toBe(false);
  });
});

describe('canCreateMedico / canAccessMedicos', () => {
  it('permite admin, secretaría, laboratorio y bioquímico', () => {
    expect(canCreateMedico(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessMedicos(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canCreateMedico(user({ rol: 'LABORATORIO' }))).toBe(true);
    expect(canCreateMedico(user({ rol: 'BIOQUIMICO' }))).toBe(true);
  });

  it('bloquea enfermería y paciente', () => {
    expect(canAccessMedicos(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canCreateMedico(user({ rol: 'PACIENTE' }))).toBe(false);
  });
});

describe('canEditDatosClinicosPaciente', () => {
  it('laboratorio y bioquímico editan la ficha pero no antecedentes ni observaciones', () => {
    expect(canEditDatosClinicosPaciente(user({ rol: 'BIOQUIMICO' }))).toBe(false);
    expect(canEditDatosClinicosPaciente(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canEditDatosClinicosPaciente(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canEditDatosClinicosPaciente(user({ rol: 'MEDICO' }))).toBe(true);
  });
});

describe('identidadPacienteSoloLectura / campoPacienteEditable', () => {
  const sinCuenta = { user: null };
  const conCuenta = { user: 44 };
  const sitio = { es_control_ambiental: true };
  const liviana = {}; // listado liviano: no trae `user`

  it('laboratorio y bioquímico no cambian DNI ni email de personas sin cuenta', () => {
    (['LABORATORIO', 'BIOQUIMICO'] as const).forEach((rol) => {
      const u = user({ rol });
      expect(identidadPacienteSoloLectura(u, sinCuenta)).toBe(true);
      expect(identidadPacienteSoloLectura(u, liviana)).toBe(true);
      expect(identidadPacienteSoloLectura(u, conCuenta)).toBe(false);
      expect(identidadPacienteSoloLectura(u, sitio)).toBe(false);
      expect(campoPacienteEditable(u, sinCuenta, 'email')).toBe(false);
      expect(campoPacienteEditable(u, sinCuenta, 'dni')).toBe(false);
      expect(campoPacienteEditable(u, conCuenta, 'email')).toBe(true);
      expect(campoPacienteEditable(u, sinCuenta, 'telefono')).toBe(true);
      expect(campoPacienteEditable(u, conCuenta, 'observaciones')).toBe(false);
    });
  });

  it('editores plenos y superuser no tienen esos límites', () => {
    [user({ rol: 'SECRETARIA' }), user({ rol: 'ADMIN' }), user({ rol: 'LABORATORIO', is_superuser: true })].forEach(
      (u) => {
        expect(identidadPacienteSoloLectura(u, sinCuenta)).toBe(false);
        expect(campoPacienteEditable(u, sinCuenta, 'email')).toBe(true);
        expect(campoPacienteEditable(u, sinCuenta, 'observaciones')).toBe(true);
      }
    );
    expect(campoPacienteEditable(user({ rol: 'ENFERMERIA' }), conCuenta, 'telefono')).toBe(false);
  });
});

describe('canUpdatePacienteDemographics', () => {
  it('permite secretarías, médico, admin, laboratorio y bioquímico', () => {
    expect(canUpdatePacienteDemographics(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canUpdatePacienteDemographics(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canUpdatePacienteDemographics(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canUpdatePacienteDemographics(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canUpdatePacienteDemographics(user({ rol: 'BIOQUIMICO' }))).toBe(true);
    expect(canUpdatePacienteDemographics(user({ rol: 'LABORATORIO' }))).toBe(true);
  });

  it('bloquea enfermería y paciente', () => {
    expect(canUpdatePacienteDemographics(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canUpdatePacienteDemographics(user({ rol: 'PACIENTE' }))).toBe(false);
  });
});

describe('canDeletePaciente', () => {
  it('permite admin y superuser', () => {
    expect(canDeletePaciente(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canDeletePaciente(user({ rol: 'SECRETARIA', is_superuser: true }))).toBe(true);
  });

  it('bloquea secretaría, médico y paciente', () => {
    expect(canDeletePaciente(user({ rol: 'SECRETARIA' }))).toBe(false);
    expect(canDeletePaciente(user({ rol: 'MEDICO' }))).toBe(false);
    expect(canDeletePaciente(user({ rol: 'PACIENTE' }))).toBe(false);
  });
});

describe('canAccessSolicitudes', () => {
  it('permite admin, secretaría, enfermería, médico y paciente', () => {
    expect(canAccessSolicitudes(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessSolicitudes(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canAccessSolicitudes(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessSolicitudes(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessSolicitudes(user({ rol: 'PACIENTE' }))).toBe(true);
  });

  it('bloquea laboratorio, bioquímico y anónimo', () => {
    expect(canAccessSolicitudes(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canAccessSolicitudes(user({ rol: 'BIOQUIMICO' }))).toBe(false);
    expect(canAccessSolicitudes(user({ rol: 'LABORATORIO', is_staff: true }))).toBe(false);
    expect(canAccessSolicitudes(user({ rol: 'BIOQUIMICO', is_staff: true }))).toBe(false);
    expect(canAccessSolicitudes(null)).toBe(false);
  });
});

describe('canAccessArchivosMedicos', () => {
  it('permite admin, médico y paciente', () => {
    expect(canAccessArchivosMedicos(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessArchivosMedicos(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessArchivosMedicos(user({ rol: 'PACIENTE' }))).toBe(true);
  });

  it('permite lectura a secretaría y enfermería; bloquea laboratorio y bioquímico', () => {
    expect(canAccessArchivosMedicos(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canAccessArchivosMedicos(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessArchivosMedicos(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canAccessArchivosMedicos(user({ rol: 'BIOQUIMICO' }))).toBe(false);
  });
});

describe('canWriteArchivoMedico / canDownloadArchivoMedico', () => {
  it('escritura solo admin y médico; paciente solo descarga', () => {
    expect(canWriteArchivoMedico(user({ rol: 'SECRETARIA' }))).toBe(false);
    expect(canWriteArchivoMedico(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canWriteArchivoMedico(user({ rol: 'PACIENTE' }))).toBe(false);
    expect(canDownloadArchivoMedico(user({ rol: 'PACIENTE' }))).toBe(true);
    expect(canDownloadArchivoMedico(user({ rol: 'MEDICO' }))).toBe(true);
  });
});

describe('LIMS permissions (re-export)', () => {
  const lab = user({ rol: 'LABORATORIO' });
  const med = user({ rol: 'MEDICO' });
  const pac = user({ rol: 'PACIENTE' });
  const sec = user({ rol: 'SECRETARIA' });
  const enf = user({ rol: 'ENFERMERIA' });
  const adm = user({ rol: 'ADMIN', is_superuser: true });

  it('LIMS rutas: admin, laboratorio, bioquímico y secretaría lab', () => {
    expect(canAccessLims(adm)).toBe(true);
    expect(canAccessLims(lab)).toBe(true);
    expect(canAccessLims(user({ rol: 'BIOQUIMICO' }))).toBe(true);
    expect(canAccessLims(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canAccessLims(med)).toBe(false);
    expect(canAccessLims(pac)).toBe(false);
    expect(canAccessLims(sec)).toBe(false);
    expect(canAccessLims(enf)).toBe(false);
  });

  it('validar LIMS solo admin y bioquímico', () => {
    expect(canValidateLims(adm)).toBe(true);
    expect(canValidateLims(user({ rol: 'BIOQUIMICO' }))).toBe(true);
    expect(canValidateLims(lab)).toBe(false);
    expect(canValidateLims(med)).toBe(false);
  });

  it('microbiología alinea con LIMS lectura', () => {
    expect(canAccessMicrobiologia(lab)).toBe(true);
    expect(canAccessMicrobiologia(pac)).toBe(false);
    expect(canValidateMicrobiologia(lab)).toBe(false);
    expect(canValidateMicrobiologia(user({ rol: 'BIOQUIMICO' }))).toBe(true);
    expect(canValidateMicrobiologia(adm)).toBe(true);
  });
});

describe('canAccessAuditoria', () => {
  it('permite superuser, staff y rol admin', () => {
    expect(canAccessAuditoria(user({ rol: 'ADMIN', is_superuser: true }))).toBe(true);
    expect(canAccessAuditoria(user({ rol: 'MEDICO', is_staff: true }))).toBe(true);
    expect(canAccessAuditoria(user({ rol: 'ADMIN' }))).toBe(true);
  });

  it('bloquea médico y laboratorio sin staff', () => {
    expect(canAccessAuditoria(user({ rol: 'MEDICO' }))).toBe(false);
    expect(canAccessAuditoria(user({ rol: 'LABORATORIO' }))).toBe(false);
  });
});

describe('canAccessAtenciones / canOperateAtenciones (QA-ROLE-01)', () => {
  it('permite admin, médico, enfermería y paciente', () => {
    expect(canAccessAtenciones(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessAtenciones(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessAtenciones(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessAtenciones(user({ rol: 'PACIENTE' }))).toBe(true);
  });

  it('bloquea secretaría, laboratorio, bioquímico y anónimo', () => {
    expect(canAccessAtenciones(user({ rol: 'SECRETARIA' }))).toBe(false);
    expect(canAccessAtenciones(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canAccessAtenciones(user({ rol: 'BIOQUIMICO' }))).toBe(false);
    expect(canAccessAtenciones(null)).toBe(false);
  });

  it('operación admin/staff, médico y secretaría', () => {
    expect(canOperateAtenciones(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canOperateAtenciones(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canOperateAtenciones(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canOperateAtenciones(user({ rol: 'PACIENTE' }))).toBe(false);
    expect(canOperateAtenciones(user({ is_staff: true, rol: 'ENFERMERIA' }))).toBe(true);
    expect(canOperateAtenciones(user({ is_superuser: true, rol: 'PACIENTE' }))).toBe(true);
  });
});

/** laboratorio1 seed: rol LABORATORIO + is_staff (PERM-FE-LAB-01 / QA-SMOKE-02 N1). */
describe('laboratorio + is_staff — sin bypass EMR', () => {
  const labStaff = user({ rol: 'LABORATORIO', is_staff: true });

  it('identifica rol laboratorio', () => {
    expect(isLaboratorioRole(labStaff)).toBe(true);
    expect(isEmrStaffOrAdmin(labStaff)).toBe(false);
  });

  it('lectura operativa de pacientes; sin agenda ni módulos clínicos EMR', () => {
    expect(canAccessPacientes(labStaff)).toBe(true);
    expect(canViewTurnosAgenda(labStaff)).toBe(false);
    expect(canMutateTurnosGlobally(labStaff)).toBe(false);
    expect(canAccessAtenciones(labStaff)).toBe(false);
    expect(canOperateAtenciones(labStaff)).toBe(false);
    expect(canAccessAuditoria(labStaff)).toBe(false);
    expect(canCreatePaciente(labStaff)).toBe(false);
    expect(canAccessSolicitudes(labStaff)).toBe(false);
    expect(canAccessArchivosMedicos(labStaff)).toBe(false);
  });

  it('conserva acceso LIMS operativo; validar solo bioquímico/admin', () => {
    expect(canAccessLims(labStaff)).toBe(true);
    expect(canAccessMicrobiologia(labStaff)).toBe(true);
    expect(canValidateLims(labStaff)).toBe(false);
    expect(canValidateLims(user({ rol: 'BIOQUIMICO', is_staff: true }))).toBe(true);
    expect(canValidateMicrobiologia(labStaff)).toBe(false);
  });

  it('staff no laboratorio sigue con bypass EMR', () => {
    const enfStaff = user({ rol: 'ENFERMERIA', is_staff: true });
    expect(isEmrStaffOrAdmin(enfStaff)).toBe(true);
    expect(canAccessPacientes(enfStaff)).toBe(true);
    expect(canAccessAtenciones(enfStaff)).toBe(true);
    expect(canAccessAuditoria(enfStaff)).toBe(true);
  });
});

describe('canAccessInternacion', () => {
  it('permite médico, enfermería, admin y secretaría', () => {
    expect(canAccessInternacion(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessInternacion(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessInternacion(user({ rol: 'ADMIN' }))).toBe(true);
    expect(canAccessInternacion(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canAccessInternacion(user({ rol: 'KINESIOLOGO' }))).toBe(true);
  });

  it('permite operadores LIMS (laboratorio/bioquímico) en lectura, sin escritura clínica', () => {
    const lab = user({ rol: 'LABORATORIO' });
    const bio = user({ rol: 'BIOQUIMICO' });
    expect(canAccessInternacion(lab)).toBe(true);
    expect(canAccessInternacion(bio)).toBe(true);
    expect(canOperateInternacionClinica(lab)).toBe(false);
    expect(canOperateInternacionClinica(bio)).toBe(false);
    expect(canManageInternacionInfra(lab)).toBe(false);
    expect(canDarAltaInternacion(lab)).toBe(false);
  });

  it('bloquea paciente, anónimo y médico solo ambulatorio', () => {
    expect(canAccessInternacion(user({ rol: 'PACIENTE' }))).toBe(false);
    expect(canAccessInternacion(null)).toBe(false);
    expect(
      canAccessInternacion(
        user({
          rol: 'MEDICO',
          medico: { id: 1, matricula: 'M1', ambito_atencion: 'AMBULATORIO' },
        })
      )
    ).toBe(false);
  });

  it('secretaría no gestiona infraestructura ni evoluciones clínicas', () => {
    const sec = user({ rol: 'SECRETARIA' });
    expect(canManageInternacionInfra(sec)).toBe(false);
    expect(canOperateInternacionClinica(sec)).toBe(false);
    expect(canAdmitirInternacion(sec)).toBe(false);
    expect(canDarAltaInternacion(sec)).toBe(false);
    expect(canManageInternacionInfra(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canOperateInternacionClinica(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAdmitirInternacion(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canDarAltaInternacion(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canDarAltaInternacion(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canDarAltaInternacion(user({ rol: 'ADMIN' }))).toBe(true);
    const amb = user({
      rol: 'MEDICO',
      medico: { id: 2, matricula: 'M2', ambito_atencion: 'AMBULATORIO' },
    });
    expect(canManageInternacionInfra(amb)).toBe(false);
    expect(canDarAltaInternacion(amb)).toBe(false);
    expect(canWriteHcMedico(amb)).toBe(false);
  });

  it('CEHTA: acceso lectura a Internación, sin escritura clínica', () => {
    const secCehta = user({ rol: 'SECRETARIA', sedes: ['CEHTA'] });
    const medCehta = user({ rol: 'MEDICO', sedes: ['CEHTA'] });
    expect(canAccessInternacion(secCehta)).toBe(true);
    expect(canAccessInternacion(medCehta)).toBe(true);
    expect(canOperateInternacionClinica(medCehta)).toBe(false);
    expect(canAdmitirInternacion(medCehta)).toBe(false);
    expect(canDarAltaInternacion(medCehta)).toBe(false);
    expect(canWriteHcMedico(medCehta)).toBe(false);
    expect(canWriteHcEnfermeria(user({ rol: 'ENFERMERIA', sedes: ['CEHTA'] }))).toBe(false);
    expect(canAccessGuardia(secCehta)).toBe(false);
  });

  it('escritura de formularios HC según rol', () => {
    expect(canWriteHcMedico(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canWriteHcMedico(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canWriteHcEnfermeria(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canWriteHcEnfermeria(user({ rol: 'MEDICO' }))).toBe(false);
    expect(canWriteHcKinesiologia(user({ rol: 'KINESIOLOGO' }))).toBe(true);
    expect(canWriteHcKinesiologia(user({ rol: 'MEDICO' }))).toBe(false);
    expect(canOperateInternacionClinica(user({ rol: 'KINESIOLOGO' }))).toBe(false);
  });
});

describe('canAccessGuardia', () => {
  it('permite médico completo, enfermería y secretaría; bloquea solo ambulatorio', () => {
    expect(canAccessGuardia(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessGuardia(user({ rol: 'ENFERMERIA' }))).toBe(true);
    expect(canAccessGuardia(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(
      canAccessGuardia(
        user({
          rol: 'MEDICO',
          medico: { id: 1, matricula: 'M1', ambito_atencion: 'AMBULATORIO' },
        })
      )
    ).toBe(false);
  });
});

describe('canManageHorarios', () => {
  it('habilita secretaría y administración', () => {
    expect(canManageHorarios(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canManageHorarios(user({ rol: 'ADMIN' }))).toBe(true);
  });
  it('bloquea al médico aunque tenga is_staff y a los demás roles', () => {
    expect(canManageHorarios(user({ rol: 'MEDICO', is_staff: true }))).toBe(false);
    expect(canManageHorarios(user({ rol: 'PACIENTE' }))).toBe(false);
    expect(canManageHorarios(user({ rol: 'ENFERMERIA' }))).toBe(false);
    expect(canManageHorarios(user({ rol: 'BIOQUIMICO' }))).toBe(false);
    expect(canManageHorarios(user({ rol: 'LABORATORIO' }))).toBe(false);
    expect(canManageHorarios(null)).toBe(false);
  });
});

describe('canAccessRecepcion', () => {
  it('permite laboratorio y secretaría lab (cola extracciones), no bioquímico', () => {
    expect(canAccessRecepcion(user({ rol: 'LABORATORIO' }))).toBe(true);
    expect(canAccessRecepcion(user({ rol: 'SECRETARIA_LAB' }))).toBe(true);
    expect(canAccessRecepcion(user({ rol: 'BIOQUIMICO' }))).toBe(false);
  });
  it('permite secretaría institucional, médico y admin', () => {
    expect(canAccessRecepcion(user({ rol: 'SECRETARIA' }))).toBe(true);
    expect(canAccessRecepcion(user({ rol: 'MEDICO' }))).toBe(true);
    expect(canAccessRecepcion(user({ rol: 'ADMIN' }))).toBe(true);
  });
});
