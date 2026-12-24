/** TURNOS-M09d — caja de un turno. Solicitudes simuladas, datos ficticios. */
import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import CajaTurnoDialog from './CajaTurnoDialog';
import { cobrarCaja, getCajaTurno, type CajaResumen } from '../../services/cajaApi';

jest.mock('../../services/cajaApi', () => ({
  __esModule: true,
  abrirCajaTurno: jest.fn(),
  cobrarCaja: jest.fn(),
  cobrarGarantiaCaja: jest.fn(),
  devolverGarantiaCaja: jest.fn(),
  fijarValorCaja: jest.fn(),
  getCajaTurno: jest.fn(),
}));

const resumen = (over: Partial<CajaResumen> = {}): CajaResumen => ({
  tipo_prestacion: 'CONSULTA',
  modalidad: 'PARTICULAR',
  sede: 'CEHTA',
  cuenta_abierta: true,
  importe_total: '100.00',
  cobrado: '0.00',
  saldo: '100.00',
  garantia: { estado: 'NO_APLICA', importe: null },
  cobros: [],
  ...over,
});

beforeEach(() => jest.clearAllMocks());

const abrir = () => render(<CajaTurnoDialog turnoId={5} paciente="Pérez, Ana" onClose={jest.fn()} />);

const cobrar = async (monto: string) => {
  fireEvent.change(await screen.findByLabelText('Importe recibido en efectivo'), {
    target: { value: monto },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Registrar cobro' }));
};

test('un reintento del mismo cobro usa la misma referencia', async () => {
  (getCajaTurno as jest.Mock).mockResolvedValue(resumen());
  (cobrarCaja as jest.Mock)
    .mockRejectedValueOnce(new Error('Network Error'))
    .mockResolvedValue(resumen({ cobrado: '40.00', saldo: '60.00' }));
  abrir();
  await cobrar('40,00');
  await screen.findByText('No se pudo registrar la operación de caja.');
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Registrar cobro' })).toBeEnabled()
  );
  fireEvent.click(screen.getByRole('button', { name: 'Registrar cobro' }));
  await screen.findByText('Cobro registrado.');
  const [primero, segundo] = (cobrarCaja as jest.Mock).mock.calls;
  expect(primero).toEqual(segundo);
  expect(primero[1]).toBe('40.00');
  expect(primero[2]).toMatch(/^[A-Za-z0-9][A-Za-z0-9-]{7,39}$/);
});

test('obra social con garantía cobrada ofrece registrar la devolución', async () => {
  (getCajaTurno as jest.Mock).mockResolvedValue(
    resumen({
      modalidad: 'OBRA_SOCIAL',
      importe_total: null,
      saldo: null,
      garantia: { estado: 'PENDIENTE_RESOLUCION', importe: '50.00' },
    })
  );
  abrir();
  expect(
    await screen.findByRole('button', { name: 'Registrar devolución entregada' })
  ).toBeInTheDocument();
  expect(screen.queryByLabelText('Importe recibido en efectivo')).not.toBeInTheDocument();
});
