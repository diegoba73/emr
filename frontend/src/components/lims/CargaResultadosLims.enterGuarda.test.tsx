import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import CargaResultadosLims from './CargaResultadosLims';
import { getIqcPrecheck, getTiposExamenMap, postCargarResultados } from '../../services/limsApi';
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

const CODIGOS = ['COL_TOT', 'HDL', 'TG', 'LDL', 'COL_RESID'];

function setup() {
  const catalog = new Map<number, LimsTipoExamen>(
    CODIGOS.map((codigo, i) => [
      i + 1,
      {
        id: i + 1,
        codigo,
        nombre: codigo,
        tipo_muestra_requerida: 1,
        requiere_muestra: false,
        modo_entrada: i >= 3 ? 'CALCULADO' : 'ESTANDAR',
      },
    ])
  );
  const orden = {
    id: 1,
    numero: 'T-1',
    paciente: 1,
    medico_interno: null,
    origen_solicitud: 'AMBULATORIO_CEHTA',
    fecha_solicitud: '2026-09-21',
    estado: 'EN_PROCESO',
    observaciones: '',
    paneles_resumen: [],
    resultados: CODIGOS.map((codigo, i) => ({
      id: i + 1,
      tipo_examen: i + 1,
      tipo_examen_codigo: codigo,
      tipo_examen_nombre: codigo,
      valor_obtenido: i < 3 ? ['101', '33', '99'][i] : '',
      valor_numerico: i < 3 ? ['101', '33', '99'][i] : null,
    })),
  } as unknown as SolicitudExamenLims;
  (getTiposExamenMap as jest.Mock).mockResolvedValue(catalog);
  (getIqcPrecheck as jest.Mock).mockResolvedValue({ aplicable: false, ok: true });
  return orden;
}

beforeEach(() => jest.clearAllMocks());

it('Enter en un resultado guarda esa fila y su calculado, sin tocar el resto', async () => {
  const orden = setup();
  (postCargarResultados as jest.Mock).mockResolvedValue(orden);
  render(<CargaResultadosLims orden={orden} muestras={[]} canOperate onGuardado={jest.fn()} />);
  await waitFor(() => expect(screen.getAllByText('Calculado')).toHaveLength(2));

  const tg = screen.getByDisplayValue('99');
  await act(async () => {
    fireEvent.change(tg, { target: { value: '150' } });
  });
  await act(async () => {
    fireEvent.keyDown(tg, { key: 'Enter' });
  });

  await waitFor(() => expect(postCargarResultados).toHaveBeenCalledTimes(1));
  const ids = (postCargarResultados as jest.Mock).mock.calls[0][1].map((p: { id: number }) => p.id);
  expect(ids).toContain(3);
  expect(ids).not.toContain(1);
  expect(ids).not.toContain(2);
  expect(ids.every((id: number) => [3, 4, 5].includes(id))).toBe(true);
});

it('Enter sin cambios no guarda nada', async () => {
  const orden = setup();
  (postCargarResultados as jest.Mock).mockResolvedValue(orden);
  render(<CargaResultadosLims orden={orden} muestras={[]} canOperate onGuardado={jest.fn()} />);
  await waitFor(() => expect(screen.getAllByText('Calculado')).toHaveLength(2));

  await act(async () => {
    fireEvent.keyDown(screen.getByDisplayValue('101'), { key: 'Enter' });
  });
  await act(async () => {
    await Promise.resolve();
  });
  expect(postCargarResultados).not.toHaveBeenCalled();
});

it('dos Enter seguidos guardan en fila (uno espera al otro)', async () => {
  const orden = setup();
  let liberarPrimero!: () => void;
  (postCargarResultados as jest.Mock)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          liberarPrimero = () => resolve(orden);
        })
    )
    .mockResolvedValue(orden);
  render(<CargaResultadosLims orden={orden} muestras={[]} canOperate onGuardado={jest.fn()} />);
  await waitFor(() => expect(screen.getAllByText('Calculado')).toHaveLength(2));

  const col = screen.getByDisplayValue('101');
  const hdl = screen.getByDisplayValue('33');
  await act(async () => {
    fireEvent.change(col, { target: { value: '180' } });
    fireEvent.keyDown(col, { key: 'Enter' });
  });
  await act(async () => {
    fireEvent.change(hdl, { target: { value: '40' } });
    fireEvent.keyDown(hdl, { key: 'Enter' });
  });

  await waitFor(() => expect(postCargarResultados).toHaveBeenCalledTimes(1));
  await act(async () => {
    liberarPrimero();
  });
  await waitFor(() => expect(postCargarResultados).toHaveBeenCalledTimes(2));
  const segundo = (postCargarResultados as jest.Mock).mock.calls[1][1];
  expect(segundo).toEqual(expect.arrayContaining([expect.objectContaining({ id: 2, valor: '40' })]));
});
