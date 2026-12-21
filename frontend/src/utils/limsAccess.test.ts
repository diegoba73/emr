import {
  ESTADOS_MICRO_CERRADOS,
  canAccessFiltrosAvanzados,
  canAccessMicrobiologia,
  canAccessMicrobiologiaLectura,
  canAccessMicrobiologiaListado,
  canCreatePedidoMicrobiologia,
  canCrearPedidoLabDesdeListado,
  canEditMicroCatalogos,
  canDownloadInformeClinicoPdf,
  canDownloadInformeLimsPdf,
  canDownloadInformeMicroPdf,
  canEnviarInformeLims,
  canEnviarInformeMicro,
  canMarcarMicroEstudioInformado,
  canOperateInformeMicro,
  canOperateMicrobiologia,
  canOperateMicroEstudioTecnico,
  canSeeInformeMicro,
  canSeeResultadosClinicos,
  canSelectMedicoPedidoLims,
  canValidarOrdenLims,
  isMicroEstudioCerrado,
  isSecretariaEntregaLab,
  canOpenDetalleOrdenLab,
  pathDetalleOrdenLab,
} from './limsAccess';
import type { User } from '../types';

const labUser: User = {
  id: 1,
  username: 'lab',
  email: 'lab@test.com',
  first_name: 'Lab',
  last_name: 'User',
  rol: 'LABORATORIO',
  is_active: true,
  is_superuser: false,
};

const bioUser: User = {
  ...labUser,
  id: 20,
  username: 'bio',
  rol: 'BIOQUIMICO',
};

describe('canAccessFiltrosAvanzados', () => {
  it('bloquea laboratorio técnico; permite bioquímico, admin y médico', () => {
    expect(canAccessFiltrosAvanzados(labUser)).toBe(false);
    expect(canAccessFiltrosAvanzados(bioUser)).toBe(true);
    expect(canAccessFiltrosAvanzados({ ...labUser, rol: 'ADMIN' })).toBe(true);
    expect(canAccessFiltrosAvanzados({ ...labUser, rol: 'MEDICO' })).toBe(true);
    expect(canAccessFiltrosAvanzados({ ...labUser, rol: 'SECRETARIA_LAB' })).toBe(true);
  });
});

describe('canSelectMedicoPedidoLims', () => {
  it('permite admin, laboratorio y bioquímico', () => {
    expect(canSelectMedicoPedidoLims({ ...labUser, rol: 'ADMIN' })).toBe(true);
    expect(canSelectMedicoPedidoLims(labUser)).toBe(true);
    expect(canSelectMedicoPedidoLims(bioUser)).toBe(true);
  });

  it('bloquea médico y secretaría', () => {
    expect(canSelectMedicoPedidoLims({ ...labUser, rol: 'MEDICO' })).toBe(false);
    expect(canSelectMedicoPedidoLims({ ...labUser, rol: 'SECRETARIA' })).toBe(false);
  });
});

describe('isMicroEstudioCerrado', () => {
  it.each(['CANCELADO', 'VALIDADO', 'INFORMADO'] as const)(
    'returns true for %s',
    (estado) => {
      expect(isMicroEstudioCerrado(estado)).toBe(true);
    }
  );

  it('returns false for EN_PROCESO-like open states', () => {
    expect(isMicroEstudioCerrado('EN_PROCESO')).toBe(false);
    expect(isMicroEstudioCerrado('SEMBRADO')).toBe(false);
    expect(isMicroEstudioCerrado('LISTO_PARA_VALIDAR')).toBe(false);
  });

  it('exports closed states constant', () => {
    expect(ESTADOS_MICRO_CERRADOS).toEqual(['CANCELADO', 'VALIDADO', 'INFORMADO']);
  });
});

describe('canOperateMicroEstudioTecnico', () => {
  it('blocks lab user on closed study', () => {
    expect(canOperateMicroEstudioTecnico(labUser, 'VALIDADO')).toBe(false);
  });

  it('allows lab user on open study', () => {
    expect(canOperateMicroEstudioTecnico(labUser, 'SEMBRADO')).toBe(true);
  });
});

describe('canMarcarMicroEstudioInformado', () => {
  it('allows marcar informado only from VALIDADO', () => {
    expect(canMarcarMicroEstudioInformado(labUser, 'VALIDADO')).toBe(true);
    expect(canMarcarMicroEstudioInformado(labUser, 'INFORMADO')).toBe(false);
    expect(canMarcarMicroEstudioInformado(labUser, 'SEMBRADO')).toBe(false);
  });
});

const medUser: User = { ...labUser, id: 2, username: 'med', rol: 'MEDICO' };
const pacUser: User = { ...labUser, id: 3, username: 'pac', rol: 'PACIENTE' };

describe('canEditMicroCatalogos', () => {
  it('allows laboratorio, bioquímico and admin', () => {
    expect(canEditMicroCatalogos(labUser)).toBe(true);
    expect(canEditMicroCatalogos(bioUser)).toBe(true);
    expect(canEditMicroCatalogos({ ...labUser, id: 99, username: 'adm', rol: 'ADMIN' })).toBe(true);
  });

  it('blocks medico, paciente and anonymous', () => {
    expect(canEditMicroCatalogos(medUser)).toBe(false);
    expect(canEditMicroCatalogos(pacUser)).toBe(false);
    expect(canEditMicroCatalogos(null)).toBe(false);
  });
});

describe('micro LIMS role matrix', () => {
  it('lab can access and operate open study', () => {
    expect(canAccessMicrobiologia(labUser)).toBe(true);
    expect(canOperateMicrobiologia(labUser)).toBe(true);
    expect(canOperateMicroEstudioTecnico(labUser, 'SEMBRADO')).toBe(true);
  });

  it('medico no ve listado micro; puede pedir, sin operar ni módulo LIMS completo', () => {
    expect(canAccessMicrobiologia(medUser)).toBe(false);
    expect(canAccessMicrobiologiaListado(medUser)).toBe(false);
    expect(canCreatePedidoMicrobiologia(medUser)).toBe(true);
    expect(canOperateMicrobiologia(medUser)).toBe(false);
    expect(canOperateMicroEstudioTecnico(medUser, 'SEMBRADO')).toBe(false);
  });

  it('paciente cannot access micro', () => {
    expect(canAccessMicrobiologia(pacUser)).toBe(false);
    expect(canOperateMicrobiologia(pacUser)).toBe(false);
  });
});

const adminUser: User = { ...labUser, id: 10, username: 'admin', rol: 'ADMIN', is_superuser: true };
const secUser: User = { ...labUser, id: 11, username: 'sec', rol: 'SECRETARIA' };
const enfUser: User = { ...labUser, id: 12, username: 'enf', rol: 'ENFERMERIA' };

describe('canDownloadInformeLimsPdf / canEnviarInformeLims', () => {
  it('LIMS: FINALIZADO o INFORMADO_PARCIAL; envío parcial por roles parcial', () => {
    expect(canDownloadInformeLimsPdf(adminUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canDownloadInformeLimsPdf(labUser, 'EN_PROCESO')).toBe(false);
    expect(canDownloadInformeLimsPdf(bioUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canDownloadInformeLimsPdf(labUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canDownloadInformeLimsPdf(adminUser, 'FINALIZADO')).toBe(true);
    expect(canDownloadInformeLimsPdf(labUser, 'FINALIZADO')).toBe(true);
    expect(canDownloadInformeLimsPdf(bioUser, 'FINALIZADO')).toBe(true);
    expect(canEnviarInformeLims(labUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canEnviarInformeLims(labUser, 'FINALIZADO')).toBe(true);
    expect(canEnviarInformeLims(labUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canEnviarInformeLims(bioUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canEnviarInformeLims(secUser, 'EN_PROCESO')).toBe(false);
    expect(canEnviarInformeLims(secUser, 'FINALIZADO')).toBe(true);
    // Secretaría común no es rol de parcial (sí secretaria_lab / médico / LIMS).
    expect(canEnviarInformeLims(secUser, 'INFORMADO_PARCIAL')).toBe(false);
    expect(canEnviarInformeLims(enfUser, 'FINALIZADO')).toBe(false);
    expect(canEnviarInformeLims(enfUser, 'INFORMADO_PARCIAL')).toBe(false);
  });

  it('médico, secretaría y enfermería no descargan desde módulo LIMS', () => {
    expect(canDownloadInformeLimsPdf(medUser)).toBe(false);
    expect(canDownloadInformeLimsPdf(secUser, 'FINALIZADO')).toBe(false);
    expect(canDownloadInformeLimsPdf(enfUser, 'FINALIZADO')).toBe(false);
  });

  it('paciente no puede descargar desde módulo LIMS', () => {
    expect(canDownloadInformeLimsPdf(pacUser)).toBe(false);
    expect(canDownloadInformeLimsPdf(null)).toBe(false);
  });
});

describe('canOperateInformeMicro / canSeeInformeMicro / canDownloadInformeMicroPdf', () => {
  it('solo bioquímico y admin operan informes', () => {
    expect(canOperateInformeMicro(bioUser)).toBe(true);
    expect(canOperateInformeMicro(adminUser)).toBe(true);
    expect(canOperateInformeMicro(labUser)).toBe(false);
    expect(canOperateInformeMicro(medUser)).toBe(false);
  });

  it('lab y médico ven VALIDADO; preliminar EMITIDO sí para roles parcial', () => {
    expect(canSeeInformeMicro(labUser, 'EMITIDO')).toBe(false);
    expect(canSeeInformeMicro(labUser, 'EMITIDO', 'PRELIMINAR')).toBe(true);
    expect(canSeeInformeMicro(medUser, 'BORRADOR')).toBe(false);
    expect(canSeeInformeMicro(medUser, 'EMITIDO', 'PRELIMINAR')).toBe(true);
    expect(canSeeInformeMicro(labUser, 'VALIDADO')).toBe(true);
    expect(canSeeInformeMicro(medUser, 'VALIDADO')).toBe(true);
    expect(canSeeInformeMicro(bioUser, 'BORRADOR')).toBe(true);
    expect(canSeeInformeMicro(secUser, 'VALIDADO')).toBe(true);
    expect(canSeeInformeMicro(secUser, 'BORRADOR')).toBe(false);
    expect(canSeeInformeMicro(enfUser, 'EMITIDO', 'PRELIMINAR')).toBe(false);
  });

  it('PDF: bio con emitido; lab/médico validado o preliminar emitido', () => {
    expect(canDownloadInformeMicroPdf(bioUser, 'LISTO_PARA_VALIDAR')).toBe(true);
    expect(canDownloadInformeMicroPdf(labUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canDownloadInformeMicroPdf(medUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canDownloadInformeMicroPdf(labUser, 'VALIDADO')).toBe(true);
    expect(canDownloadInformeMicroPdf(medUser, 'VALIDADO')).toBe(true);
    expect(
      canDownloadInformeMicroPdf(medUser, 'RECIBIDO', { tienePreliminarEmitido: true })
    ).toBe(true);
  });

  it('enviar tras VALIDADO/INFORMADO o preliminar emitido', () => {
    expect(canEnviarInformeMicro(labUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canEnviarInformeMicro(labUser, 'VALIDADO')).toBe(true);
    expect(canEnviarInformeMicro(secUser, 'VALIDADO')).toBe(true);
    expect(canEnviarInformeMicro(enfUser, 'VALIDADO')).toBe(false);
    expect(
      canEnviarInformeMicro(medUser, 'RECIBIDO', { tienePreliminarEmitido: true })
    ).toBe(true);
  });
});

describe('pathDetalleOrdenLab / canOpenDetalleOrdenLab', () => {
  it('médico, secretaría y enfermería abren el portal clínico', () => {
    expect(canOpenDetalleOrdenLab(medUser)).toBe(true);
    expect(pathDetalleOrdenLab(medUser, 42)).toBe('/solicitudes/42');
    expect(pathDetalleOrdenLab(secUser, 7)).toBe('/solicitudes/7');
    expect(pathDetalleOrdenLab(enfUser, 3)).toBe('/solicitudes/3');
  });

  it('operadores LIMS y admin abren el detalle operativo', () => {
    expect(canOpenDetalleOrdenLab(labUser)).toBe(true);
    expect(pathDetalleOrdenLab(labUser, 42)).toBe('/laboratorio/ordenes/42');
    expect(pathDetalleOrdenLab(bioUser, 42)).toBe('/laboratorio/ordenes/42');
    expect(pathDetalleOrdenLab(adminUser, 42)).toBe('/laboratorio/ordenes/42');
  });

  it('kinesiólogo y anónimo no abren detalle de orden', () => {
    const kine: User = { ...labUser, id: 30, username: 'kine', rol: 'KINESIOLOGO' };
    expect(canOpenDetalleOrdenLab(kine)).toBe(false);
    expect(canOpenDetalleOrdenLab(null)).toBe(false);
    expect(pathDetalleOrdenLab(kine, 1)).toBe('/solicitudes/1');
  });
});

describe('canSeeResultadosClinicos / canDownloadInformeClinicoPdf', () => {
  it('operadores LIMS ven resultados aunque no esté finalizada', () => {
    expect(canSeeResultadosClinicos(labUser, 'EN_PROCESO')).toBe(true);
    expect(canSeeResultadosClinicos(bioUser, 'LISTO_PARA_VALIDAR')).toBe(true);
    expect(canSeeResultadosClinicos(adminUser, 'PENDIENTE')).toBe(true);
  });

  it('médico/secretaría: PDF en FINALIZADO o INFORMADO_PARCIAL; enfermería/paciente no parcial', () => {
    expect(canSeeResultadosClinicos(medUser, 'EN_PROCESO')).toBe(false);
    expect(canSeeResultadosClinicos(medUser, 'LISTO_PARA_VALIDAR')).toBe(false);
    expect(canSeeResultadosClinicos(medUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canSeeResultadosClinicos(medUser, 'FINALIZADO')).toBe(true);
    expect(canSeeResultadosClinicos(secUser, 'EN_PROCESO')).toBe(false);
    expect(canSeeResultadosClinicos(secUser, 'INFORMADO_PARCIAL')).toBe(true);
    expect(canSeeResultadosClinicos(secUser, 'FINALIZADO')).toBe(true);
    expect(isSecretariaEntregaLab(secUser)).toBe(false);
    expect(isSecretariaEntregaLab(medUser)).toBe(false);

    expect(canDownloadInformeClinicoPdf(medUser, 'INFORMADO_PARCIAL')).toBe(true);
    // Secretaría común: PDF definitivo sí; parcial no.
    expect(canDownloadInformeClinicoPdf(secUser, 'INFORMADO_PARCIAL')).toBe(false);
    expect(canDownloadInformeClinicoPdf(medUser, 'FINALIZADO')).toBe(true);
    expect(canDownloadInformeClinicoPdf(secUser, 'FINALIZADO')).toBe(true);
    expect(canDownloadInformeClinicoPdf(enfUser, 'INFORMADO_PARCIAL')).toBe(false);
    expect(canDownloadInformeClinicoPdf(pacUser, 'INFORMADO_PARCIAL')).toBe(false);
    expect(canDownloadInformeClinicoPdf(pacUser, 'EN_PROCESO')).toBe(false);
  });
});

describe('canAccessMicrobiologiaLectura', () => {
  it('permite médico, operadores LIMS, secretaría y enfermería', () => {
    expect(canAccessMicrobiologiaLectura(labUser)).toBe(true);
    expect(canAccessMicrobiologiaLectura(medUser)).toBe(true);
    expect(canAccessMicrobiologiaLectura(secUser)).toBe(true);
    expect(canAccessMicrobiologiaLectura(enfUser)).toBe(true);
    expect(canAccessMicrobiologia(medUser)).toBe(false);
  });

  it('niega paciente', () => {
    expect(canAccessMicrobiologiaLectura(pacUser)).toBe(false);
  });
});

describe('canAccessMicrobiologiaListado', () => {
  it('solo operadores LIMS; no médico/secretaría/enfermería/paciente', () => {
    expect(canAccessMicrobiologiaListado(labUser)).toBe(true);
    expect(canAccessMicrobiologiaListado(bioUser)).toBe(true);
    expect(canAccessMicrobiologiaListado(adminUser)).toBe(true);
    expect(canAccessMicrobiologiaListado(medUser)).toBe(false);
    expect(canAccessMicrobiologiaListado(secUser)).toBe(false);
    expect(canAccessMicrobiologiaListado(enfUser)).toBe(false);
    expect(canAccessMicrobiologiaListado(pacUser)).toBe(false);
    expect(canAccessMicrobiologiaListado(null)).toBe(false);
  });
});

describe('canCrearPedidoLabDesdeListado', () => {
  it('solo médico con ficha vinculada ve «Nuevo pedido» en el listado', () => {
    const medConFicha = { ...labUser, rol: 'MEDICO', medico: { id: 7 } } as unknown as User;
    expect(canCrearPedidoLabDesdeListado(medConFicha)).toBe(true);
    expect(canCrearPedidoLabDesdeListado({ ...labUser, rol: 'MEDICO' })).toBe(false);
    expect(canCrearPedidoLabDesdeListado(labUser)).toBe(false);
    expect(canCrearPedidoLabDesdeListado({ ...labUser, rol: 'SECRETARIA' })).toBe(false);
    expect(canCrearPedidoLabDesdeListado({ ...labUser, rol: 'PACIENTE' })).toBe(false);
    expect(canCrearPedidoLabDesdeListado(null)).toBe(false);
  });
});
