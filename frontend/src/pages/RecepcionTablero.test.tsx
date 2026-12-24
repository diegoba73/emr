/**
 * M08c — Tablero privado de recepción: distintivo «PARTICULAR PAGADO ONLINE» solo si el
 * servidor lo envía, «A cola médico» en un clic (pendiente: checkin-turno con
 * pasar_a_medico; llegada: derivar-espera), bloqueo de doble clic y descarte de respuestas
 * obsoletas (sondeo / foco / cambio de usuario). Todas las solicitudes están simuladas.
 */
import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import RecepcionTablero from './RecepcionTablero';
import {
  accionLlegada,
  checkinTurnoRecepcion,
  getCoberturaHoy,
  getTableroRecepcion,
  listPuestosRecepcion,
} from '../services/recepcionApi';
import type { LlegadaRecepcion, TableroRecepcion, TurnoPendienteCheckin } from '../types/recepcion';

const mockState: { user: Record<string, unknown> } = {
  user: { id: 1, rol: 'SECRETARIA', is_staff: true },
};

jest.mock('../contexts/DataContext', () => ({
  useData: () => ({ currentUser: mockState.user }),
}));

jest.mock('../services/recepcionApi', () => ({
  __esModule: true,
  accionLlegada: jest.fn(),
  checkinTurnoRecepcion: jest.fn(),
  getCoberturaHoy: jest.fn(),
  getTableroRecepcion: jest.fn(),
  listPuestosRecepcion: jest.fn(),
  moverPuestoLlegada: jest.fn(),
  putCoberturaHoy: jest.fn(),
}));

jest.mock('../services/api', () => ({
  apiService: { iniciarAtencionTurno: jest.fn() },
}));

jest.mock('../modules/atenciones/components/AtencionDetailDrawer', () => ({
  __esModule: true,
  default: () => null,
}));

const DISTINTIVO = 'PARTICULAR PAGADO ONLINE';

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const pendiente = (over: Partial<TurnoPendienteCheckin> = {}): TurnoPendienteCheckin => ({
  turno_id: 100,
  paciente_id: 1,
  paciente_nombre: 'Pérez, Ana',
  paciente_dni: '1',
  medico_nombre: 'Gómez, Luis',
  recurso_nombre: 'Consultorio 1',
  tipo_actividad: 'CONSULTA',
  inicio: '2026-12-21T10:00:00-03:00',
  estado: 'CONFIRMADO',
  puesto_sugerido_id: 7,
  puesto_sugerido_label: 'Ventanilla 1',
  mensaje: '',
  ...over,
});

const llegada = (over: Partial<LlegadaRecepcion> = {}): LlegadaRecepcion => ({
  id: 500,
  paciente: 2,
  paciente_nombre: 'López, Bruno',
  paciente_dni: '2',
  puesto: 7,
  turno: 200,
  turno_inicio: '2026-12-21T10:20:00-03:00',
  tipo_actividad: 'CONSULTA',
  estado_flujo: 'EN_ESPERA_RECEPCION',
  fecha: '2026-12-21',
  medico_nombre: 'Gómez, Luis',
  ...over,
});

const tablero = (over: Partial<TableroRecepcion> = {}): TableroRecepcion => ({
  fecha: '2026-12-21',
  llegadas: [],
  turnos_pendientes_checkin: [],
  ...over,
});

const conPago = { pagado_online: true, distintivo_pago: DISTINTIVO };
const sinPago = { pagado_online: false, distintivo_pago: null };

const escaparRegex = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Fila de la tabla por su nombre accesible (contenido), sin recorrer el DOM. */
function filaDe(texto: string): HTMLElement {
  return screen.getByRole('row', { name: new RegExp(escaparRegex(texto)) });
}

const puesto = (id: number, nombre: string) => ({
  id,
  codigo: `p-${id}`,
  nombre,
  label_publico: nombre,
  activo: true,
  modo: 'VENTANILLA',
  es_fallback: false,
  orden: id,
});

const coberturaDe = (puestoId: number | null, puestos = [puesto(7, 'Ventanilla 1')]) => ({
  fecha: '2026-12-21',
  cobertura:
    puestoId === null
      ? null
      : { id: 1, usuario: 1, fecha: '2026-12-21', puesto: puestoId, tipos: ['CONSULTA'] },
  puestos_disponibles: puestos,
  tipos_disponibles: [],
});

describe('RecepcionTablero — M08c pago online privado', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockState.user = { id: 1, rol: 'SECRETARIA', is_staff: true };
    // mockReset: ni implementaciones ni respuestas «Once» pendientes de otra prueba.
    (getCoberturaHoy as jest.Mock).mockReset().mockResolvedValue(coberturaDe(null));
    (getTableroRecepcion as jest.Mock).mockReset().mockResolvedValue(tablero());
    (listPuestosRecepcion as jest.Mock).mockResolvedValue([]);
    (checkinTurnoRecepcion as jest.Mock).mockResolvedValue({});
    (accionLlegada as jest.Mock).mockResolvedValue({});
  });

  it('muestra el distintivo solo donde el servidor lo indica, en pendientes y llegadas, sin datos monetarios', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [
          pendiente({ ...conPago }),
          pendiente({ turno_id: 101, paciente_nombre: 'Ruiz, Carla', ...sinPago }),
        ],
        llegadas: [
          llegada({ ...conPago }),
          llegada({ id: 501, turno: 201, paciente_nombre: 'Sosa, Dario', ...sinPago }),
        ],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');

    const distintivos = screen.getAllByTestId('distintivo-pagado-online');
    expect(distintivos).toHaveLength(2);
    expect(within(filaDe('Pérez, Ana')).getByText(DISTINTIVO)).toBeInTheDocument();
    expect(within(filaDe('López, Bruno')).getByText(DISTINTIVO)).toBeInTheDocument();
    expect(within(filaDe('Ruiz, Carla')).queryByText(DISTINTIVO)).not.toBeInTheDocument();
    expect(within(filaDe('Sosa, Dario')).queryByText(DISTINTIVO)).not.toBeInTheDocument();
    // Accesible (role=status) y sin importes ni datos bancarios en el tablero.
    expect(screen.getAllByRole('status', { name: /PARTICULAR PAGADO ONLINE/ })).toHaveLength(2);
    expect(document.body.textContent || '').not.toMatch(/\$|CBU|alias|importe/i);
    // Pendiente no pagado: circuito normal.
    expect(within(filaDe('Ruiz, Carla')).getByRole('button', { name: 'Registrar llegada' })).toBeInTheDocument();
  });

  it('pendiente pagado: un solo checkin-turno con pasar_a_medico y bloquea el doble clic', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] })
    );
    const d = deferred<unknown>();
    (checkinTurnoRecepcion as jest.Mock).mockReturnValue(d.promise);
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');

    const boton = within(filaDe('Pérez, Ana')).getByRole('button', { name: /A cola médico/ });
    expect(within(filaDe('Pérez, Ana')).queryByRole('button', { name: 'Registrar llegada' })).toBeNull();
    fireEvent.click(boton);
    fireEvent.click(boton);
    fireEvent.click(boton);
    expect(checkinTurnoRecepcion).toHaveBeenCalledTimes(1);
    expect(checkinTurnoRecepcion).toHaveBeenCalledWith(100, 7, { pasarAMedico: true });
    expect(accionLlegada).not.toHaveBeenCalled();
    await act(async () => {
      d.resolve({});
    });
    await waitFor(() => expect((getTableroRecepcion as jest.Mock).mock.calls.length).toBeGreaterThanOrEqual(2));
  });

  it('pendiente sin pago: «Registrar llegada» sin pasar_a_medico', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ ...sinPago })] })
    );
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    expect(within(filaDe('Pérez, Ana')).queryByRole('button', { name: /A cola médico/ })).toBeNull();
    fireEvent.click(within(filaDe('Pérez, Ana')).getByRole('button', { name: 'Registrar llegada' }));
    await waitFor(() => expect(checkinTurnoRecepcion).toHaveBeenCalledTimes(1));
    expect(checkinTurnoRecepcion).toHaveBeenCalledWith(100, 7, undefined);
  });

  it('llegada pagada: solo derivar-espera, una vez aunque se haga doble clic', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ llegadas: [llegada({ ...conPago })] })
    );
    const d = deferred<unknown>();
    (accionLlegada as jest.Mock).mockReturnValue(d.promise);
    render(<RecepcionTablero />);
    await screen.findByText('López, Bruno');
    const boton = within(filaDe('López, Bruno')).getByRole('button', {
      name: /A cola médico \(particular pagado online\)/,
    });
    fireEvent.click(boton);
    fireEvent.click(boton);
    expect(accionLlegada).toHaveBeenCalledTimes(1);
    expect(accionLlegada).toHaveBeenCalledWith(500, 'derivar-espera');
    expect(checkinTurnoRecepcion).not.toHaveBeenCalled();
    await act(async () => {
      d.resolve({});
    });
  });

  it('llegada pagada ya en cola del médico: sin botón de pase (no se repite)', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ llegadas: [llegada({ ...conPago, estado_flujo: 'EN_ESPERA' })] })
    );
    render(<RecepcionTablero />);
    await screen.findByText('López, Bruno');
    expect(within(filaDe('López, Bruno')).getByText(DISTINTIVO)).toBeInTheDocument();
    expect(within(filaDe('López, Bruno')).queryByRole('button', { name: /A cola médico/ })).toBeNull();
  });

  it('error del servidor al pasar: mensaje seguro y tabla refrescada', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] })
    );
    (checkinTurnoRecepcion as jest.Mock).mockRejectedValue({
      response: { status: 500, data: { detail: 'Traceback Pérez DNI 1' } },
    });
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    const llamadasAntes = (getTableroRecepcion as jest.Mock).mock.calls.length;
    fireEvent.click(within(filaDe('Pérez, Ana')).getByRole('button', { name: /A cola médico/ }));
    expect(await screen.findByText('No se pudo pasar a la cola del médico.')).toBeInTheDocument();
    expect(screen.queryByText(/Traceback/)).toBeNull();
    expect((getTableroRecepcion as jest.Mock).mock.calls.length).toBeGreaterThan(llamadasAntes);
  });

  it('sede sin puesto sugerido: turno visible, sin elegir puesto y error en lenguaje sencillo', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [
          pendiente({ puesto_sugerido_id: null, puesto_sugerido_label: null, ...sinPago }),
        ],
      })
    );
    (checkinTurnoRecepcion as jest.Mock).mockRejectedValue({
      response: { status: 400, data: { puesto_id: 'Puesto inválido.' } },
    });
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    expect(within(filaDe('Pérez, Ana')).getByText('Sin puesto para esta sede')).toBeInTheDocument();
    fireEvent.click(within(filaDe('Pérez, Ana')).getByRole('button', { name: 'Registrar llegada' }));
    await waitFor(() => expect(checkinTurnoRecepcion).toHaveBeenCalledWith(100, null, undefined));
    expect(
      await screen.findByText(/No hay un puesto de recepción disponible para la sede de este turno/)
    ).toBeInTheDocument();
    expect(screen.getByText('Pérez, Ana')).toBeInTheDocument();
  });

  it('médico: ni distintivo ni pase directo aunque el servidor mandara los campos', async () => {
    mockState.user = { id: 9, rol: 'MEDICO' };
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [pendiente({ ...conPago })],
        llegadas: [llegada({ ...conPago, estado_flujo: 'EN_ESPERA_RECEPCION' })],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(screen.queryByRole('button', { name: /A cola médico/ })).toBeNull();
  });

  it('laboratorio: no ve pendientes ni distintivo aunque llegara una llegada', async () => {
    mockState.user = { id: 5, rol: 'LABORATORIO' };
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [pendiente({ ...conPago })],
        llegadas: [llegada({ ...conPago, tipo_actividad: 'EXTRACCION' })],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('López, Bruno');
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(screen.queryByRole('button', { name: /A cola médico/ })).toBeNull();
  });

  it('descarta la respuesta obsoleta al volver al foco (el pedido nuevo gana)', async () => {
    const viejo = deferred<TableroRecepcion>();
    (getTableroRecepcion as jest.Mock)
      .mockReturnValueOnce(viejo.promise)
      .mockResolvedValue(tablero({ turnos_pendientes_checkin: [pendiente({ ...sinPago })] }));
    render(<RecepcionTablero />);
    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    await screen.findByText('Pérez, Ana');
    await act(async () => {
      viejo.resolve(tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] }));
    });
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(within(filaDe('Pérez, Ana')).queryByRole('button', { name: /A cola médico/ })).toBeNull();
  });

  it('cambio de usuario: no arrastra datos ni acciones de la sesión anterior', async () => {
    const deA = deferred<TableroRecepcion>();
    (getTableroRecepcion as jest.Mock).mockReturnValueOnce(deA.promise);
    const { rerender } = render(<RecepcionTablero />);

    // Llega otro usuario (médico) antes de que responda el pedido del anterior.
    mockState.user = { id: 2, rol: 'MEDICO' };
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ paciente_nombre: 'Otro, Paciente' })] })
    );
    rerender(<RecepcionTablero />);
    await screen.findByText('Otro, Paciente');

    await act(async () => {
      deA.resolve(
        tablero({
          turnos_pendientes_checkin: [pendiente({ ...conPago })],
          llegadas: [llegada({ ...conPago })],
        })
      );
    });
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByText('López, Bruno')).toBeNull();
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(screen.queryByRole('button', { name: /A cola médico/ })).toBeNull();
  });

  it.each([
    ['rol desconocido', { id: 4, rol: 'FARMACIA' }],
    ['secretaria de laboratorio', { id: 5, rol: 'SECRETARIA_LAB' }],
    ['cuenta inactiva', { id: 6, rol: 'SECRETARIA', is_active: false }],
  ])('%s: sin autorización explícita no hay distintivo ni pase pagado aunque lleguen los campos', async (_n, user) => {
    mockState.user = user;
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [pendiente({ ...conPago })],
        llegadas: [llegada({ ...conPago })],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('López, Bruno');
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(screen.queryByText(DISTINTIVO)).toBeNull();
    expect(screen.queryByRole('button', { name: /particular pagado online/ })).toBeNull();
  });

  it('sin cuenta: no pide el tablero ni muestra datos', () => {
    mockState.user = null as unknown as Record<string, unknown>;
    render(<RecepcionTablero />);
    expect(screen.getByText('Iniciá sesión para ver el tablero de recepción.')).toBeInTheDocument();
    expect(getTableroRecepcion).not.toHaveBeenCalled();
    expect(getCoberturaHoy).not.toHaveBeenCalled();
  });

  it('pendiente pagado con puesto sugerido null: un checkin-turno sin puesto y con pasar_a_medico', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({
        turnos_pendientes_checkin: [
          pendiente({ ...conPago, puesto_sugerido_id: null, puesto_sugerido_label: null }),
        ],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    fireEvent.click(within(filaDe('Pérez, Ana')).getByRole('button', { name: /A cola médico/ }));
    await waitFor(() => expect(checkinTurnoRecepcion).toHaveBeenCalledTimes(1));
    expect(checkinTurnoRecepcion).toHaveBeenCalledWith(100, null, { pasarAMedico: true });
  });

  it('cobertura en un puesto de otra sede: se manda el puesto sugerido para la sede del turno', async () => {
    (getCoberturaHoy as jest.Mock).mockResolvedValue(
      coberturaDe(9, [puesto(7, 'Ventanilla 1'), puesto(9, 'Ventanilla Sede B')])
    );
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] })
    );
    render(<RecepcionTablero />);
    await screen.findByText(/Hoy estoy en: Ventanilla Sede B/);
    await screen.findByText('Pérez, Ana');
    fireEvent.click(within(filaDe('Pérez, Ana')).getByRole('button', { name: /A cola médico/ }));
    await waitFor(() => expect(checkinTurnoRecepcion).toHaveBeenCalledTimes(1));
    expect(checkinTurnoRecepcion).toHaveBeenCalledWith(100, 7, { pasarAMedico: true });
    expect(checkinTurnoRecepcion).not.toHaveBeenCalledWith(100, 9, expect.anything());
  });

  it('llegada pagada ya llamada a ventanilla: solo derivar-espera', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ llegadas: [llegada({ ...conPago, estado_flujo: 'LLAMADO' })] })
    );
    render(<RecepcionTablero />);
    await screen.findByText('López, Bruno');
    fireEvent.click(
      within(filaDe('López, Bruno')).getByRole('button', { name: /A cola médico \(particular pagado online\)/ })
    );
    await waitFor(() => expect(accionLlegada).toHaveBeenCalledTimes(1));
    expect(accionLlegada).toHaveBeenCalledWith(500, 'derivar-espera');
    expect(checkinTurnoRecepcion).not.toHaveBeenCalled();
  });

  it('403 tras perder el acceso: no quedan datos, cobertura ni acciones', async () => {
    (getTableroRecepcion as jest.Mock).mockResolvedValueOnce(
      tablero({
        turnos_pendientes_checkin: [pendiente({ ...conPago })],
        llegadas: [llegada({ ...conPago })],
      })
    );
    render(<RecepcionTablero />);
    await screen.findByText('Pérez, Ana');
    (getTableroRecepcion as jest.Mock).mockRejectedValue({
      response: { status: 403, data: { detail: 'Forbidden: rol X' } },
    });
    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });
    expect(await screen.findByText('No tenés acceso al tablero de recepción con esta cuenta.')).toBeInTheDocument();
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByText('López, Bruno')).toBeNull();
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
    expect(screen.queryByRole('button', { name: /A cola médico|Registrar llegada/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Guardar cobertura' })).toBeNull();
    expect(screen.queryByText(/Forbidden/)).toBeNull();
  });

  it('dos secretarias con el mismo rol: cobertura, puesto y tabla se reinician (sin un render de la anterior)', async () => {
    (getCoberturaHoy as jest.Mock).mockResolvedValueOnce(coberturaDe(7));
    // Al tomar el puesto de la cobertura, el tablero se vuelve a pedir: misma respuesta.
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] })
    );
    const { rerender } = render(<RecepcionTablero />);
    await screen.findByText(/Hoy estoy en: Ventanilla 1/);
    await screen.findByText('Pérez, Ana');

    const cobB = deferred<unknown>();
    const tabB = deferred<TableroRecepcion>();
    (getCoberturaHoy as jest.Mock).mockReturnValueOnce(cobB.promise);
    (getTableroRecepcion as jest.Mock).mockReturnValueOnce(tabB.promise);
    mockState.user = { id: 3, rol: 'SECRETARIA', is_staff: true };
    rerender(<RecepcionTablero />);
    // Mismo render del cambio: nada de la secretaria anterior.
    expect(screen.queryByText(/Hoy estoy en: Ventanilla 1/)).toBeNull();
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByRole('button', { name: /A cola médico/ })).toBeNull();
    await act(async () => {
      cobB.resolve(coberturaDe(null));
      tabB.resolve(tablero({ turnos_pendientes_checkin: [pendiente({ paciente_nombre: 'Vera, Eva', ...sinPago })] }));
    });
    expect(screen.getByText('Vera, Eva')).toBeInTheDocument();
    expect(screen.queryByText(/Hoy estoy en: Ventanilla 1/)).toBeNull();
    expect(screen.getByText('Hoy estoy en…')).toBeInTheDocument();
  });

  it('A→B→A: las respuestas pendientes de la primera sesión de A no se aplican', async () => {
    const cobA1 = deferred<unknown>();
    const tabA1 = deferred<TableroRecepcion>();
    (getCoberturaHoy as jest.Mock).mockReturnValueOnce(cobA1.promise);
    (getTableroRecepcion as jest.Mock).mockReturnValueOnce(tabA1.promise);
    const { rerender } = render(<RecepcionTablero />);

    mockState.user = { id: 3, rol: 'SECRETARIA', is_staff: true };
    (getCoberturaHoy as jest.Mock).mockResolvedValueOnce(coberturaDe(null));
    (getTableroRecepcion as jest.Mock).mockResolvedValueOnce(tablero());
    rerender(<RecepcionTablero />);

    mockState.user = { id: 1, rol: 'SECRETARIA', is_staff: true };
    const cobA2 = deferred<unknown>();
    const tabA2 = deferred<TableroRecepcion>();
    (getCoberturaHoy as jest.Mock).mockReturnValueOnce(cobA2.promise);
    (getTableroRecepcion as jest.Mock).mockReturnValueOnce(tabA2.promise);
    rerender(<RecepcionTablero />);

    await act(async () => {
      cobA1.resolve(coberturaDe(7));
      tabA1.resolve(tablero({ turnos_pendientes_checkin: [pendiente({ ...conPago })] }));
    });
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByText(/Hoy estoy en: Ventanilla 1/)).toBeNull();

    await act(async () => {
      cobA2.resolve(coberturaDe(null));
      tabA2.resolve(tablero({ turnos_pendientes_checkin: [pendiente({ paciente_nombre: 'Nueva, Lista', ...sinPago })] }));
    });
    expect(screen.getByText('Nueva, Lista')).toBeInTheDocument();
    expect(screen.queryByText('Pérez, Ana')).toBeNull();
    expect(screen.queryByTestId('distintivo-pagado-online')).toBeNull();
  });

  it('puesto 7 con puestos_disponibles vacío: sin advertencia de valor fuera de rango', async () => {
    (getCoberturaHoy as jest.Mock).mockResolvedValue(coberturaDe(null, []));
    (getTableroRecepcion as jest.Mock).mockResolvedValue(
      tablero({ llegadas: [llegada({ puesto_label: 'Ventanilla 1' })] })
    );
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
    const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      render(<RecepcionTablero />);
      await screen.findByText('López, Bruno');
      expect(within(filaDe('López, Bruno')).getByText('Ventanilla 1')).toBeInTheDocument();
      const mensajes = [...warn.mock.calls, ...err.mock.calls].map((c) => String(c[0]));
      expect(mensajes.filter((m) => /out-of-range|fuera de rango/i.test(m))).toEqual([]);
    } finally {
      warn.mockRestore();
      err.mockRestore();
    }
  });
});
