import React from 'react';
import { render, screen } from '@testing-library/react';
import InformesMicrobiologiaPanel from './InformesMicrobiologiaPanel';
import type { EstudioMicrobiologia, InformeMicrobiologia } from '../../../types/lims';

jest.mock('../../../services/limsApi', () => ({
  listFrasesRapidasMicro: async () => [],
}));
jest.mock('../EnviarInformeMicroDialog', () => () => null);

/** Texto ficticio de más de 200 caracteres. */
const textoLargo = `${'Desarrollo de prueba. '.repeat(12)}FIN DEL INFORME`;

const renderizar = (canValidar: boolean) =>
  render(
    <InformesMicrobiologiaPanel
      estudio={{ id: 1, estado: 'VALIDADO' } as EstudioMicrobiologia}
      informes={[
        { id: 7, tipo: 'FINAL', estado: 'VALIDADO', texto: textoLargo } as InformeMicrobiologia,
      ]}
      canOperate={false}
      canValidar={canValidar}
      onRefresh={jest.fn()}
    />
  );

describe('InformesMicrobiologiaPanel: texto del informe', () => {
  it('en solo lectura (médico) se ve completo', () => {
    renderizar(false);
    expect(screen.getByText(/FIN DEL INFORME/)).toBeInTheDocument();
  });

  it('para quien valida sigue resumido en la tabla', () => {
    renderizar(true);
    expect(screen.queryByText(/FIN DEL INFORME/)).not.toBeInTheDocument();
    expect(screen.getByText(/…$/)).toBeInTheDocument();
  });
});
