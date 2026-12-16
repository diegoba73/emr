import React from 'react';
import { render, screen } from '@testing-library/react';
import CargaResultadosLims from './CargaResultadosLims';
import { getIqcPrecheck, getTiposExamenMap } from '../../services/limsApi';
import type { LimsTipoExamen, SolicitudExamenLims } from '../../types/lims';

const previo = (valor: string, fecha: string, unidad = 'mg/dL') => ({
  resultado_id: 1,
  valor,
  unidad,
  fecha,
  solicitud_id: 9,
  solicitud_numero: 'T-9',
});
const mockPrevios = new Map([
  [1, [previo('110', '2026-08-10'), previo('85', '2026-05-02')]],
  [2, [previo('131', '2026-08-10')]],
  [3, [previo('73', '2026-08-10', 'g/L')]],
  [4, []],
]);

jest.mock('../../services/limsApi');
jest.mock('./AnalisisLongitudinalPanel', () => () => null);
jest.mock('./SugerirInterpretacionPanel', () => () => null);
jest.mock('./useHistorialAnalitos', () => ({
  useHistorialAnalitos: () => ({
    previosPorTipo: mockPrevios,
    loading: false,
    error: '',
    actualizar: jest.fn(),
  }),
}));

const EXAMENES: Array<[string, LimsTipoExamen['modo_entrada']]> = [
  ['GLU', 'ESTANDAR'],
  ['LDL', 'CALCULADO'],
  ['LEUCO', 'TICKET_ENTERO'],
  ['UREA', 'ESTANDAR'],
];

it('muestra solo el análisis inmediatamente anterior en cada fila', async () => {
  (getTiposExamenMap as jest.Mock).mockResolvedValue(
    new Map(
      EXAMENES.map(([codigo, modo_entrada], i) => [
        i + 1,
        { id: i + 1, codigo, nombre: codigo, tipo_muestra_requerida: 1, modo_entrada },
      ])
    )
  );
  (getIqcPrecheck as jest.Mock).mockResolvedValue({ aplicable: false, ok: true });
  const orden = {
    id: 1,
    numero: 'T-10',
    paciente: 1,
    medico_interno: null,
    fecha_solicitud: '2026-09-21',
    estado: 'EN_PROCESO',
    observaciones: '',
    paneles_resumen: [],
    resultados: EXAMENES.map(([codigo], i) => ({
      id: i + 1,
      tipo_examen: i + 1,
      tipo_examen_codigo: codigo,
      tipo_examen_nombre: `Examen ${codigo}`,
      unidad: 'mg/dL',
      valor_obtenido: '',
      valor_numerico: null,
    })),
  } as unknown as SolicitudExamenLims;

  render(<CargaResultadosLims orden={orden} muestras={[]} canOperate onGuardado={jest.fn()} />);
  await screen.findByText('Calculado');

  const textos = screen.getAllByTestId('valor-anterior').map((el) => el.textContent);
  expect(textos).toHaveLength(3);
  expect(textos).toEqual(
    expect.arrayContaining(['Ant. 11010/08/2026', 'Ant. 13110/08/2026', 'Ant. 73 g/L10/08/2026'])
  );
  // El historial completo sigue disponible.
  expect(screen.getByLabelText('Ver historial de Examen GLU')).toBeInTheDocument();
});
