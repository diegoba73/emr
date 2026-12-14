import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import EstudioMicroExamenFrescoTab from './EstudioMicroExamenFrescoTab';
import { updateEstudioMicrobiologia } from '../../../services/limsMicroApi';
import type { EstudioMicrobiologia } from '../../../types/lims';

jest.mock('../../../services/limsMicroApi');

const estudioBase = {
  id: 7,
  tipo_estudio: 'VAGINAL',
  estado: 'SEMBRADO',
  updated_at: '2026-12-14T10:00:00Z',
  examen_fresco: {},
} as unknown as EstudioMicrobiologia;

function Wrapper() {
  const [estudio, setEstudio] = React.useState(estudioBase);
  return <EstudioMicroExamenFrescoTab estudio={estudio} canOperate onSaved={setEstudio} />;
}

beforeEach(() => jest.clearAllMocks());

it('Enter guarda el campo confirmado sin mandar ni pisar lo que se tipea después', async () => {
  let liberar!: () => void;
  (updateEstudioMicrobiologia as jest.Mock).mockImplementation(
    (_id: number, body: { examen_fresco: Record<string, string> }) =>
      new Promise((resolve) => {
        liberar = () =>
          resolve({
            ...estudioBase,
            updated_at: '2026-12-14T10:00:05Z',
            examen_fresco: body.examen_fresco,
          });
      })
  );
  render(<Wrapper />);

  const celulas = screen.getByLabelText('Células');
  const hematies = screen.getByLabelText('Hematíes');
  fireEvent.change(celulas, { target: { value: 'Escasas' } });
  await act(async () => {
    fireEvent.keyDown(celulas, { key: 'Enter' });
  });
  // Mientras guarda, el operador ya tipea el campo siguiente.
  fireEvent.change(hematies, { target: { value: '2-3' } });

  await waitFor(() => expect(updateEstudioMicrobiologia).toHaveBeenCalledTimes(1));
  const enviado = (updateEstudioMicrobiologia as jest.Mock).mock.calls[0][1].examen_fresco;
  expect(enviado.EXF_CEL).toBe('Escasas');
  expect(enviado.EXF_HEM).toBe('');

  await act(async () => {
    liberar();
  });
  expect(screen.getByLabelText('Hematíes')).toHaveValue('2-3');
  expect(screen.getByLabelText('Células')).toHaveValue('Escasas');
});

it('Enter sin cambios no guarda', async () => {
  render(<Wrapper />);
  await act(async () => {
    fireEvent.keyDown(screen.getByLabelText('Células'), { key: 'Enter' });
  });
  expect(updateEstudioMicrobiologia).not.toHaveBeenCalled();
});
