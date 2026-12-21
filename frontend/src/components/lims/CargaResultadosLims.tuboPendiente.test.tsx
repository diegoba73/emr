import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import toast from 'react-hot-toast';
import CargaResultadosLims from './CargaResultadosLims';
import { getIqcPrecheck, getTiposExamenMap, postCargarResultados } from '../../services/limsApi';
import type { LimsTipoExamen, MuestraTransaccional, SolicitudExamenLims } from '../../types/lims';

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

// Suero recibido; orina con el tubo sin recibir.
const EXAMENES = [
  { id: 1, codigo: 'AAA', tipo_muestra_requerida: 1, tipo_muestra_codigo: 'SUERO' },
  { id: 2, codigo: 'BBB', tipo_muestra_requerida: 2, tipo_muestra_codigo: 'ORINA' },
];

const tubos = (orina: string) =>
  [
    { id: 11, estado: 'RECIBIDA', tipo_muestra: 1, tipo_muestra_codigo: 'SUERO' },
    { id: 12, estado: orina, tipo_muestra: 2, tipo_muestra_codigo: 'ORINA' },
  ] as unknown as MuestraTransaccional[];

let ordenId = 100;

function armarOrden(valores: [string, string] = ['', '']): SolicitudExamenLims {
  return {
    id: ordenId,
    numero: 'T-1',
    paciente: 1,
    estado: 'EN_PROCESO',
    observaciones: '',
    paneles_resumen: [],
    resultados: EXAMENES.map((e, i) => ({
      id: e.id,
      tipo_examen: e.id,
      tipo_examen_codigo: e.codigo,
      tipo_examen_nombre: e.codigo,
      valor_obtenido: valores[i],
      valor_numerico: null,
    })),
  } as unknown as SolicitudExamenLims;
}

const pantalla = (
  orden: SolicitudExamenLims,
  muestras: MuestraTransaccional[],
  usuarioId = 7,
  onGuardado: () => void = jest.fn()
) => (
  <CargaResultadosLims
    orden={orden}
    muestras={muestras}
    canOperate
    usuarioId={usuarioId}
    onGuardado={onGuardado}
  />
);

const campos = () =>
  // eslint-disable-next-line testing-library/no-node-access
  Array.from(document.querySelectorAll<HTMLInputElement>('tbody input'));

const esperar = () => act(async () => void (await new Promise((r) => setTimeout(r, 0))));

async function tipear(i: number, value: string) {
  await act(async () => void fireEvent.change(campos()[i], { target: { value } }));
}

async function guardar() {
  await act(async () => void fireEvent.click(screen.getByRole('button', { name: 'Guardar avance' })));
  await esperar();
}

const idsEnviados = (n = 0) =>
  (postCargarResultados as jest.Mock).mock.calls[n][1].map((p: { id: number }) => p.id);

let error: jest.SpyInstance;

beforeEach(() => {
  jest.clearAllMocks();
  ordenId += 1;
  error = jest.spyOn(toast, 'error');
  (getTiposExamenMap as jest.Mock).mockResolvedValue(
    new Map(
      EXAMENES.map((e) => [
        e.id,
        { ...e, nombre: e.codigo, requiere_muestra: true, modo_entrada: 'ESTANDAR' } as unknown as LimsTipoExamen,
      ])
    )
  );
  (getIqcPrecheck as jest.Mock).mockResolvedValue({ aplicable: false, ok: true });
  (postCargarResultados as jest.Mock).mockImplementation(async () => armarOrden(['111', '']));
});

it('guarda lo que tiene tubo recibido y avisa lo que falta', async () => {
  render(pantalla(armarOrden(), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(0, '111');
  await tipear(1, '222');
  await guardar();

  expect(postCargarResultados).toHaveBeenCalledTimes(1);
  expect(idsEnviados()).toEqual([1]);
  const mensaje = error.mock.calls[0][0];
  expect(mensaje).toContain('Se guardó 1 resultado');
  expect(mensaje).toContain('Falta recibir el tubo de: BBB');
  expect(campos().map((c) => c.value)).toEqual(['111', '222']);
});

it('al salir a recibir el tubo y volver, lo tipeado sigue y se puede guardar', async () => {
  const v = render(pantalla(armarOrden(), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(0, '111');
  await tipear(1, '222');
  v.unmount();

  render(pantalla(armarOrden(), tubos('RECIBIDA')));
  await esperar();
  expect(campos().map((c) => c.value)).toEqual(['111', '222']);
  expect(screen.getByText(/Recuperamos 2 resultados/)).toBeInTheDocument();

  await guardar();
  expect(idsEnviados()).toEqual([1, 2]);
  expect(error).not.toHaveBeenCalled();
});

it('no pisa un resultado que otro guardó mientras tanto', async () => {
  const v = render(pantalla(armarOrden(), tubos('RECIBIDA')));
  await esperar();
  await tipear(0, '111');
  v.unmount();

  render(pantalla(armarOrden(['999', '']), tubos('RECIBIDA')));
  await esperar();
  expect(campos()[0].value).toBe('999');
  expect(screen.getByText(/no se repuso/)).toBeInTheDocument();
});

it('otro usuario en la misma PC no recupera lo tipeado', async () => {
  const v = render(pantalla(armarOrden(), tubos('RECIBIDA')));
  await esperar();
  await tipear(0, '111');
  v.unmount();

  render(pantalla(armarOrden(), tubos('RECIBIDA'), 8));
  await esperar();
  expect(campos().map((c) => c.value)).toEqual(['', '']);
});

it('corregir un valor guardado sin tubo recibido avisa en vez de omitirlo', async () => {
  render(pantalla(armarOrden(['', '20']), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(1, '25');
  await guardar();
  expect(postCargarResultados).not.toHaveBeenCalled();
  expect(error.mock.calls[0][0]).toContain('No se guardó ningún resultado');
});

it('Enter en una fila sin tubo avisa y no envía nada', async () => {
  render(pantalla(armarOrden(), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(1, '222');
  await act(async () => void fireEvent.keyDown(campos()[1], { key: 'Enter' }));
  await waitFor(() => expect(error).toHaveBeenCalled());
  expect(postCargarResultados).not.toHaveBeenCalled();
});

it('avisa antes de recargar solo si hay algo sin guardar', async () => {
  render(pantalla(armarOrden(), tubos('RECIBIDA')));
  await esperar();
  const salir = () => {
    const ev = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(ev);
    return ev.defaultPrevented;
  };
  expect(salir()).toBe(false);
  await tipear(0, '111');
  expect(salir()).toBe(true);
});

const LIPIDOS = ['COL_TOT', 'HDL', 'TG', 'LDL'];

/** Perfil lipídico con TG en orina (tubo aparte) y LDL calculado. */
function ordenLipidos(valores: string[] = ['', '', '', '']): SolicitudExamenLims {
  (getTiposExamenMap as jest.Mock).mockResolvedValue(
    new Map(
      LIPIDOS.map((codigo, i) => [
        i + 1,
        {
          id: i + 1,
          codigo,
          nombre: codigo,
          requiere_muestra: i < 3,
          tipo_muestra_requerida: codigo === 'TG' ? 2 : 1,
          tipo_muestra_codigo: codigo === 'TG' ? 'ORINA' : 'SUERO',
          modo_entrada: i === 3 ? 'CALCULADO' : 'ESTANDAR',
        } as unknown as LimsTipoExamen,
      ])
    )
  );
  return {
    ...armarOrden(),
    resultados: LIPIDOS.map((codigo, i) => ({
      id: i + 1,
      tipo_examen: i + 1,
      tipo_examen_codigo: codigo,
      tipo_examen_nombre: codigo,
      valor_obtenido: valores[i],
      valor_numerico: null,
    })),
  } as unknown as SolicitudExamenLims;
}

async function enter(i: number) {
  await act(async () => void fireEvent.keyDown(campos()[i], { key: 'Enter' }));
  await waitFor(() => expect(postCargarResultados).toHaveBeenCalled());
}

it('un calculado que depende de una fila sin tubo no se guarda', async () => {
  render(pantalla(ordenLipidos(), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(0, '200');
  await tipear(1, '50');
  await tipear(2, '100');
  await guardar();
  expect(idsEnviados()).toEqual([1, 2]);
});

it('Enter en HDL no manda el LDL calculado con un TG tipeado cuyo tubo falta', async () => {
  render(pantalla(ordenLipidos(['200', '', '', '']), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(2, '100');
  await tipear(1, '50');
  await enter(1);
  expect(idsEnviados()).toEqual([2]);
  expect(campos()[2].value).toBe('100');
});

it('Enter en HDL sí manda el LDL si el TG ya estaba guardado', async () => {
  render(pantalla(ordenLipidos(['200', '', '100', '']), tubos('PENDIENTE_TOMA')));
  await esperar();
  await tipear(1, '50');
  await enter(1);
  expect(idsEnviados()).toEqual([2, 4]);
});

describe('observaciones sin guardar al volver', () => {
  const textarea = () =>
    screen.getByLabelText('Observaciones de la muestra / orden') as HTMLTextAreaElement;
  const conObs = (observaciones: string) =>
    ({ ...armarOrden(), observaciones } as SolicitudExamenLims);

  async function dejarBorrador() {
    const v = render(pantalla(conObs('base'), tubos('RECIBIDA')));
    await esperar();
    await act(async () => void fireEvent.change(textarea(), { target: { value: 'MI BORRADOR' } }));
    v.unmount();
  }

  it('si otro las cambió, manda el servidor, avisa sin mostrar el borrador y Enter no lo pisa', async () => {
    await dejarBorrador();
    render(pantalla(conObs('DE OTRO'), tubos('RECIBIDA')));
    await esperar();
    expect(textarea().value).toBe('DE OTRO');
    expect(screen.getByText(/otro operador las cambió/)).toBeInTheDocument();
    expect(screen.queryByText(/MI BORRADOR/)).not.toBeInTheDocument();

    await tipear(0, '111');
    await enter(0);
    expect(idsEnviados()).toEqual([1]);
    expect((postCargarResultados as jest.Mock).mock.calls[0][2].observaciones).toBe('DE OTRO');
  });

  it('si nadie las cambió, se reponen y se guardan', async () => {
    await dejarBorrador();
    render(pantalla(conObs('base'), tubos('RECIBIDA')));
    await esperar();
    expect(textarea().value).toBe('MI BORRADOR');
    expect(screen.queryByText(/otro operador/)).not.toBeInTheDocument();

    await tipear(0, '111');
    await enter(0);
    expect((postCargarResultados as jest.Mock).mock.calls[0][2].observaciones).toBe(
      'MI BORRADOR'
    );
  });
});
