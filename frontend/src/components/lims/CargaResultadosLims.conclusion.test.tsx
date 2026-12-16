import React, { useState } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import CargaResultadosLims from './CargaResultadosLims';
import {
  getIqcPrecheck,
  getTiposExamenMap,
  patchSolicitudExamenLims,
  postCargarResultados,
  postSugerirConclusionHemograma,
} from '../../services/limsApi';
import type { LimsTipoExamen, SolicitudExamenLims } from '../../types/lims';

jest.mock('../../services/limsApi');
jest.mock('./AnalisisLongitudinalPanel', () => () => null);
jest.mock('./SugerirInterpretacionPanel', () => () => null);
jest.mock('./useHistorialAnalitos', () => ({
  useHistorialAnalitos: () => ({
    previosPorTipo: new Map(),
    loading: false,
    error: '',
    actualizar: jest.fn(),
  }),
}));

const TEXTO = 'Anemia normocítica normocrómica.';

function crearOrden(vsg: string, observaciones = '', id = 1): SolicitudExamenLims {
  return {
    id,
    numero: `T-${id}`,
    paciente: 1,
    medico_interno: null,
    origen_solicitud: 'AMBULATORIO_CEHTA',
    fecha_solicitud: '2026-09-21',
    estado: 'EN_PROCESO',
    observaciones,
    paneles_resumen: [{ id: 7, codigo: 'PAN_HEMO', nombre: 'Hemograma', tipos_examen_ids: [1] }],
    resultados: [
      { codigo: 'VSG', valor: vsg },
      { codigo: 'GLU', valor: '90' },
    ].map(({ codigo, valor }, i) => ({
      id: id * 10 + i,
      tipo_examen: i + 1,
      tipo_examen_codigo: codigo,
      tipo_examen_nombre: codigo,
      valor_obtenido: valor,
      valor_numerico: valor,
    })),
  } as unknown as SolicitudExamenLims;
}

let mostrarOrden: (o: SolicitudExamenLims) => void;

/** Como OrdenLimsDetalle: cada guardado reemplaza la orden con la del servidor. */
function Pagina({ inicial }: { inicial: SolicitudExamenLims }) {
  const [orden, setOrden] = useState(inicial);
  mostrarOrden = setOrden;
  return <CargaResultadosLims orden={orden} muestras={[]} canOperate onGuardado={setOrden} />;
}

const conclusion = () =>
  screen.getByLabelText('Conclusión / observaciones del hemograma') as HTMLTextAreaElement;

async function abrir(orden: SolicitudExamenLims) {
  render(<Pagina inicial={orden} />);
  await waitFor(() => expect(getIqcPrecheck).toHaveBeenCalled());
  await screen.findByText('Sugerir conclusión');
}

beforeEach(() => {
  jest.clearAllMocks();
  (getTiposExamenMap as jest.Mock).mockResolvedValue(
    new Map<number, LimsTipoExamen>(
      ['VSG', 'GLU'].map((codigo, i) => [
        i + 1,
        {
          id: i + 1,
          codigo,
          nombre: codigo,
          tipo_muestra_requerida: 1,
          requiere_muestra: false,
          modo_entrada: 'ESTANDAR',
        },
      ])
    )
  );
  (getIqcPrecheck as jest.Mock).mockResolvedValue({ aplicable: false, ok: true });
  (postSugerirConclusionHemograma as jest.Mock).mockResolvedValue({
    texto: TEXTO,
    fuente: 'reglas',
    marcado_sugerencia: true,
  });
});

it('la conclusión sugerida sobrevive al autoguardado en curso y viaja en el siguiente', async () => {
  let responder!: () => void;
  (postCargarResultados as jest.Mock)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          responder = () => resolve(crearOrden('11'));
        })
    )
    .mockResolvedValue(crearOrden('11', TEXTO));
  await abrir(crearOrden('10'));

  const vsg = screen.getByDisplayValue('10');
  fireEvent.change(vsg, { target: { value: '11' } });
  fireEvent.keyDown(vsg, { key: 'Enter' });
  await waitFor(() => expect(postCargarResultados).toHaveBeenCalledTimes(1));

  fireEvent.click(screen.getByText('Sugerir conclusión'), { detail: 0 });
  await waitFor(() => expect(conclusion().value).toBe(TEXTO));

  // Llega la respuesta del Enter anterior, enviada antes de que hubiera conclusión.
  await act(async () => {
    responder();
  });
  expect(conclusion().value).toBe(TEXTO);

  const glu = screen.getByDisplayValue('90');
  fireEvent.change(glu, { target: { value: '95' } });
  fireEvent.keyDown(glu, { key: 'Enter' });
  await waitFor(() => expect(postCargarResultados).toHaveBeenCalledTimes(2));
  expect((postCargarResultados as jest.Mock).mock.calls[1][2].observaciones).toBe(TEXTO);
  expect(conclusion().value).toBe(TEXTO);
});

it('Guardar avance guarda la conclusión aunque no haya valores nuevos', async () => {
  (patchSolicitudExamenLims as jest.Mock).mockResolvedValue(crearOrden('10', TEXTO));
  await abrir(crearOrden('10'));

  fireEvent.change(conclusion(), { target: { value: TEXTO } });
  fireEvent.click(screen.getByText('Guardar avance'));

  await waitFor(() =>
    expect(patchSolicitudExamenLims).toHaveBeenCalledWith(1, { observaciones: TEXTO })
  );
  expect(postCargarResultados).not.toHaveBeenCalled();
  expect(conclusion().value).toBe(TEXTO);

  // Ya guardada: un segundo Guardar no la reenvía.
  await waitFor(() => expect(screen.getByText('Guardar avance')).toBeEnabled());
  fireEvent.click(screen.getByText('Guardar avance'));
  await act(async () => {
    await Promise.resolve();
  });
  expect(patchSolicitudExamenLims).toHaveBeenCalledTimes(1);
});

it('al cambiar de orden no arrastra la conclusión sin guardar', async () => {
  await abrir(crearOrden('10'));
  fireEvent.change(conclusion(), { target: { value: TEXTO } });
  await act(async () => {
    mostrarOrden(crearOrden('12', '', 2));
  });
  expect(conclusion().value).toBe('');
});

it('con lugar en la franja de la página, los botones se montan ahí y siguen guardando', async () => {
  (patchSolicitudExamenLims as jest.Mock).mockResolvedValue(crearOrden('10', TEXTO));
  const slot = document.createElement('div');
  document.body.appendChild(slot);
  render(
    <CargaResultadosLims
      orden={crearOrden('10')}
      muestras={[]}
      canOperate
      onGuardado={jest.fn()}
      guardarSlot={slot}
    />
  );
  await screen.findByText('Sugerir conclusión');
  const botones = within(slot).getAllByRole('button').map((b) => b.textContent);
  expect(botones).toEqual(['Guardar avance', 'Guardar e informar parcialmente']);
  expect(screen.getAllByText('Guardar avance')).toHaveLength(1);

  fireEvent.change(conclusion(), { target: { value: TEXTO } });
  fireEvent.keyDown(conclusion(), { key: 'Enter' });
  const guardar = within(slot).getByRole('button', { name: 'Guardar avance' });
  expect(guardar).toHaveFocus();
  fireEvent.keyDown(guardar, { key: 'Enter' });
  await waitFor(() => expect(patchSolicitudExamenLims).toHaveBeenCalledTimes(1));
  slot.remove();
});
