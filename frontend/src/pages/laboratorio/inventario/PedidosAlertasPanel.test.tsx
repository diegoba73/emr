import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import PedidosAlertasPanel from './PedidosAlertasPanel';
import * as api from '../../../services/limsApi';
import { confirmar } from '../../../components/common/ConfirmDialog';
import type { InventarioAlertas, InventarioProductoReposicion, PedidoCompra } from '../../../services/limsApi';

jest.mock('../../../services/limsApi', () => ({
  listPedidosCompra: jest.fn(),
  createPedidoCompra: jest.fn(),
  recibirPedidoCompra: jest.fn(),
  anularPedidoCompra: jest.fn(),
  descargarExcelPedidoCompra: jest.fn(),
  guardarDemoraProveedor: jest.fn(),
  patchInsumoLab: jest.fn(),
}));
jest.mock('../../../components/common/ConfirmDialog', () => ({
  confirmar: jest.fn(() => Promise.resolve(true)),
}));
jest.mock('react-hot-toast', () => ({ __esModule: true, default: { success: jest.fn(), error: jest.fn() } }));

const mocked = api as jest.Mocked<typeof api>;

const prod = (over: Partial<InventarioProductoReposicion>): InventarioProductoReposicion => ({
  insumo_id: 1,
  codigo: 'C1',
  ref_comercial: '',
  nombre: 'Producto',
  tipo: 'REACTIVO',
  unidad: 'caja',
  proveedor: 'Wiener Lab',
  proveedor_clave: 'wiener lab',
  canal_analizador: '',
  composicion: '',
  equipo_codigo: null,
  stock_actual: 0,
  stock_min: 0,
  consumo_7d: 0,
  consumo_30d: 0,
  cantidad_sugerida: 0,
  ritmo_alto: false,
  dias_restantes_stock: null,
  nivel: 'OK',
  estado_texto: 'OK',
  seguridad_dias: 7,
  demora_dias: 7,
  plazo_reposicion_dias: 14,
  ...over,
});

const alertas: InventarioAlertas = {
  bajo_minimo: [],
  por_vencer: [],
  vencidos: [
    {
      lote_id: 9,
      codigo_lote: 'LV-1',
      insumo_codigo: 'GLU',
      insumo_nombre: 'Glucosa',
      cantidad: 2,
      unidad: 'caja',
      fecha_vencimiento: '2026-12-01',
      dias_restantes: -29,
    },
  ],
  productos: [
    prod({
      insumo_id: 1,
      nombre: 'Glucosa',
      codigo: 'GLU',
      stock_actual: 1,
      stock_min: 5,
      cantidad_sugerida: 4,
      necesita_reposicion: true,
      nivel: 'REPONER',
      estado_texto: 'Reponer',
      motivo: 'Bajo mínimo: 1 de 5 caja',
      stock_vencido: 2,
    }),
    prod({ insumo_id: 2, nombre: 'Urea', codigo: 'URE', stock_actual: 20, consumo_diario: 1, autonomia_dias: 20 }),
    prod({ insumo_id: 3, nombre: 'Tubo rojo', codigo: 'TR', tipo: 'TUBO', proveedor: 'BD', proveedor_clave: 'bd' }),
  ],
  proveedores: [
    { clave: 'bd', nombre: 'BD', proveedor_id: null, demora_dias: 7, configurado: false, productos: 1, a_reponer: 0 },
    {
      clave: 'wiener lab',
      nombre: 'Wiener Lab',
      proveedor_id: 4,
      demora_dias: 10,
      configurado: true,
      productos: 2,
      a_reponer: 1,
    },
  ],
  parametros: {
    hoy: '2026-12-30',
    demora_dias_default: 7,
    seguridad_dias_default: 7,
    dias_cobertura_min: 30,
    dias_ventana_consumo: 30,
    dias_aviso_vencimiento: 30,
  },
};

const pedido: PedidoCompra = {
  id: 50,
  numero: 'PC-000050',
  proveedor: 4,
  proveedor_nombre: 'Wiener Lab',
  estado: 'PENDIENTE',
  observaciones: '',
  created_at: '2026-12-30T10:00:00-03:00',
  creado_por_nombre: 'lab',
  recibido_at: null,
  recibido_por_nombre: null,
  anulado_at: null,
  anulado_por_nombre: null,
  total_unidades: 4,
  lineas: [
    {
      id: 70,
      insumo: 1,
      tipo: 'REACTIVO',
      codigo: 'GLU',
      ref_comercial: '',
      nombre: 'Glucosa',
      unidad: 'caja',
      determinaciones_por_envase: null,
      cantidad: 4,
      cantidad_sugerida: 4,
      codigo_lote: '',
      fecha_vencimiento: null,
      lote: null,
      lote_codigo: null,
      movimiento: null,
    },
  ],
};

const confirmarMock = confirmar as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  // CRA usa resetMocks: las implementaciones de jest.mock se borran antes de cada test.
  confirmarMock.mockResolvedValue(true);
  mocked.listPedidosCompra.mockResolvedValue([]);
});

/** Dos productos sugeridos del mismo proveedor (caso reproducido en revisión). */
const alertasDemo: InventarioAlertas = {
  ...alertas,
  vencidos: [],
  productos: [
    prod({
      insumo_id: 11,
      nombre: 'Creatinina',
      codigo: 'CRE',
      proveedor: 'Demo 1',
      proveedor_clave: 'demo 1',
      cantidad_sugerida: 3,
      necesita_reposicion: true,
      nivel: 'REPONER',
    }),
    prod({
      insumo_id: 12,
      nombre: 'Urea',
      codigo: 'URE',
      proveedor: 'Demo 1',
      proveedor_clave: 'demo 1',
      cantidad_sugerida: 5,
      necesita_reposicion: true,
      nivel: 'REPONER',
    }),
  ],
  proveedores: [],
};

const deferred = <T,>() => {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

it('lista todos los productos agrupados por proveedor, incluidos los OK, y los vencidos', async () => {
  render(<PedidosAlertasPanel alertas={alertas} onCambio={jest.fn()} />);
  expect(await screen.findByText('Sin pedidos en este estado.')).toBeInTheDocument();
  expect(screen.getByText('Wiener Lab')).toBeInTheDocument();
  expect(screen.getByText('BD')).toBeInTheDocument();
  expect(screen.getByText('Urea')).toBeInTheDocument();
  expect(screen.getByText('Tubo rojo')).toBeInTheDocument();
  expect(screen.getByText('Bajo mínimo: 1 de 5 caja')).toBeInTheDocument();
  expect(screen.getByText(/venció hace 29 d/)).toBeInTheDocument();
  expect(screen.getByText('Vencido: 2 caja')).toBeInTheDocument();
  expect(screen.getByLabelText('Demora de Wiener Lab')).toHaveValue('10');

  fireEvent.change(screen.getByLabelText('Buscar pedidos y alertas'), { target: { value: 'tubo' } });
  expect(screen.queryByText('Urea')).not.toBeInTheDocument();
  expect(screen.getByText('Tubo rojo')).toBeInTheDocument();
});

it('arma y registra el pedido del proveedor con cantidades editables y clave única', async () => {
  const onCambio = jest.fn();
  mocked.createPedidoCompra.mockResolvedValue(pedido);
  render(<PedidosAlertasPanel alertas={alertas} onCambio={onCambio} />);
  const grupo = (await screen.findByText('Wiener Lab')).closest('.MuiPaper-root') as HTMLElement;
  fireEvent.click(within(grupo).getByRole('button', { name: 'Armar pedido' }));

  const cantidad = within(grupo).getByLabelText('Cantidad a pedir de Glucosa');
  expect(cantidad).toHaveValue('4');
  fireEvent.change(cantidad, { target: { value: '1.5' } });
  fireEvent.click(within(grupo).getByRole('button', { name: 'Registrar pedido (1)' }));
  await waitFor(() => expect(mocked.createPedidoCompra).not.toHaveBeenCalled());

  fireEvent.change(cantidad, { target: { value: '6' } });
  fireEvent.click(within(grupo).getByLabelText('Pedir Urea'));
  fireEvent.change(within(grupo).getByLabelText('Cantidad a pedir de Urea'), { target: { value: '2' } });
  fireEvent.click(within(grupo).getByRole('button', { name: 'Registrar pedido (2)' }));

  await waitFor(() => expect(mocked.createPedidoCompra).toHaveBeenCalledTimes(1));
  const body = mocked.createPedidoCompra.mock.calls[0][0];
  expect(body.proveedor).toBe('Wiener Lab');
  expect(body.lineas).toEqual([
    { insumo: 1, cantidad: 6 },
    { insumo: 2, cantidad: 2 },
  ]);
  expect(body.clave_idempotencia).toBeTruthy();
  expect(confirmarMock.mock.calls[0][0]).toContain('Glucosa × 6 caja; Urea × 2 caja');
  await waitFor(() => expect(onCambio).toHaveBeenCalled());
  expect(await screen.findByText(/Pedido PC-000050 a Wiener Lab registrado/)).toBeInTheDocument();
});

it('recibe un pedido pendiente con lote y vencimiento', async () => {
  mocked.listPedidosCompra.mockResolvedValue([pedido]);
  mocked.recibirPedidoCompra.mockResolvedValue({ ...pedido, estado: 'RECIBIDO' });
  render(<PedidosAlertasPanel alertas={alertas} onCambio={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Recibir' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirmar recepción' }));
  expect(mocked.recibirPedidoCompra).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText('Lote de Glucosa'), { target: { value: ' L-1 ' } });
  fireEvent.change(screen.getByLabelText('Vencimiento de Glucosa'), { target: { value: '2027-06-30' } });
  fireEvent.click(screen.getByRole('button', { name: 'Confirmar recepción' }));
  await waitFor(() =>
    expect(mocked.recibirPedidoCompra).toHaveBeenCalledWith(50, [
      { linea: 70, codigo_lote: 'L-1', fecha_vencimiento: '2027-06-30' },
    ])
  );
});

it('guarda la seguridad del producto al salir del campo', async () => {
  const onCambio = jest.fn();
  mocked.patchInsumoLab.mockResolvedValue({} as api.InsumoLab);
  render(<PedidosAlertasPanel alertas={alertas} onCambio={onCambio} />);
  const campo = await screen.findByLabelText('Seguridad en días de Urea');
  fireEvent.change(campo, { target: { value: '-3' } });
  fireEvent.blur(campo);
  expect(mocked.patchInsumoLab).not.toHaveBeenCalled();
  fireEvent.change(campo, { target: { value: '10' } });
  fireEvent.blur(campo);
  await waitFor(() => expect(mocked.patchInsumoLab).toHaveBeenCalledWith(2, { seguridad_dias: 10 }));
  await waitFor(() => expect(onCambio).toHaveBeenCalled());
});

it('con búsqueda activa solo pide lo visible y bloquea filtros mientras arma', async () => {
  mocked.createPedidoCompra.mockResolvedValue({ ...pedido, proveedor_nombre: 'Demo 1' });
  render(<PedidosAlertasPanel alertas={alertasDemo} onCambio={jest.fn()} />);
  await screen.findByText('Sin pedidos en este estado.');
  // Se estaba mirando otra pestaña de pedidos: tras registrar debe volver a Pendientes.
  fireEvent.click(screen.getByText('Recibidos'));
  await waitFor(() => expect(mocked.listPedidosCompra).toHaveBeenLastCalledWith({ estado: 'RECIBIDO' }));

  const buscar = screen.getByLabelText('Buscar pedidos y alertas');
  fireEvent.change(buscar, { target: { value: 'Creatinina' } });
  expect(screen.queryByText('Urea')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Armar pedido' }));

  expect(screen.getByTestId('resumen-pedido')).toHaveTextContent('Se envía: Creatinina × 3 caja');
  expect(buscar).toBeDisabled();
  expect(screen.queryByText('Urea')).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Registrar pedido (1)' }));
  await waitFor(() => expect(mocked.createPedidoCompra).toHaveBeenCalledTimes(1));
  expect(mocked.createPedidoCompra.mock.calls[0][0].lineas).toEqual([{ insumo: 11, cantidad: 3 }]);
  expect(confirmarMock.mock.calls[0][0]).toContain('Creatinina × 3 caja');
  expect(confirmarMock.mock.calls[0][0]).not.toContain('Urea');
  await waitFor(() => expect(mocked.listPedidosCompra).toHaveBeenLastCalledWith({ estado: 'PENDIENTE' }));
  expect(screen.getByLabelText('Buscar pedidos y alertas')).not.toBeDisabled();
});

it('cancelar la confirmación no registra y deja el borrador editable', async () => {
  confirmarMock.mockResolvedValue(false);
  render(<PedidosAlertasPanel alertas={alertasDemo} onCambio={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Armar pedido' }));
  fireEvent.click(screen.getByRole('button', { name: 'Registrar pedido (2)' }));
  await waitFor(() => expect(confirmarMock).toHaveBeenCalledTimes(1));
  expect(mocked.createPedidoCompra).not.toHaveBeenCalled();
  expect(await screen.findByRole('button', { name: 'Registrar pedido (2)' })).toBeEnabled();
  expect(screen.getByLabelText('Cantidad a pedir de Urea')).toBeEnabled();
});

it('cantidad por encima del tope de PostgreSQL no se envía', async () => {
  render(<PedidosAlertasPanel alertas={alertasDemo} onCambio={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Armar pedido' }));
  fireEvent.change(screen.getByLabelText('Cantidad a pedir de Urea'), {
    target: { value: '2147483648' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Registrar pedido (2)' }));
  await waitFor(() => expect(confirmarMock).not.toHaveBeenCalled());
  expect(mocked.createPedidoCompra).not.toHaveBeenCalled();
});

it('al cambiar de estado descarta respuestas viejas y muestra el error sin filas ajenas', async () => {
  const pendientes = deferred<PedidoCompra[]>();
  const recibidos = deferred<PedidoCompra[]>();
  const anulados = deferred<PedidoCompra[]>();
  mocked.listPedidosCompra
    .mockReturnValueOnce(pendientes.promise)
    .mockReturnValueOnce(recibidos.promise)
    .mockReturnValueOnce(anulados.promise);
  render(<PedidosAlertasPanel alertas={alertas} onCambio={jest.fn()} />);
  fireEvent.click(screen.getByText('Recibidos'));
  recibidos.resolve([{ ...pedido, id: 51, numero: 'PC-000051', estado: 'RECIBIDO' }]);
  expect(await screen.findByText('PC-000051')).toBeInTheDocument();
  // Llega tarde la respuesta de Pendientes: no debe pisar la pestaña actual.
  pendientes.resolve([pedido]);
  await waitFor(() => expect(screen.getByText('PC-000051')).toBeInTheDocument());
  expect(screen.queryByText('PC-000050')).not.toBeInTheDocument();

  fireEvent.click(screen.getByText('Anulados'));
  expect(screen.queryByText('PC-000051')).not.toBeInTheDocument();
  anulados.reject(new Error('caída'));
  expect(await screen.findByText('caída')).toBeInTheDocument();
  expect(screen.queryByText('PC-000051')).not.toBeInTheDocument();
  expect(screen.queryByText('Sin pedidos en este estado.')).not.toBeInTheDocument();
});

it('sin sugeridos guía la selección manual: marcar da 1 editable y se envía', async () => {
  mocked.createPedidoCompra.mockResolvedValue({ ...pedido, proveedor_nombre: 'BD' });
  render(<PedidosAlertasPanel alertas={alertas} onCambio={jest.fn()} />);
  const grupo = (await screen.findByText('BD')).closest('.MuiPaper-root') as HTMLElement;
  fireEvent.click(within(grupo).getByRole('button', { name: 'Armar pedido' }));
  expect(within(grupo).getByTestId('guia-pedido-manual')).toHaveTextContent(
    'No hay reposiciones sugeridas. Marcá un producto para pedirlo manualmente e indicá la cantidad'
  );
  expect(within(grupo).getByRole('button', { name: 'Registrar pedido (0)' })).toBeDisabled();
  fireEvent.click(within(grupo).getByLabelText('Pedir Tubo rojo'));
  const cantidad = within(grupo).getByLabelText('Cantidad a pedir de Tubo rojo');
  expect(cantidad).toHaveValue('1');
  fireEvent.change(cantidad, { target: { value: '3' } });
  fireEvent.click(within(grupo).getByRole('button', { name: 'Registrar pedido (1)' }));
  await waitFor(() => expect(mocked.createPedidoCompra).toHaveBeenCalledTimes(1));
  expect(mocked.createPedidoCompra.mock.calls[0][0].lineas).toEqual([{ insumo: 3, cantidad: 3 }]);
});

it('con sugeridos no muestra la guía manual', async () => {
  render(<PedidosAlertasPanel alertas={alertasDemo} onCambio={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Armar pedido' }));
  expect(screen.queryByTestId('guia-pedido-manual')).not.toBeInTheDocument();
});

it('si el recálculo saca al proveedor, el borrador sigue visible y se puede cancelar', async () => {
  const { rerender } = render(<PedidosAlertasPanel alertas={alertasDemo} onCambio={jest.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Armar pedido' }));
  rerender(<PedidosAlertasPanel alertas={{ ...alertasDemo, productos: [] }} onCambio={jest.fn()} />);
  expect(screen.getByText('Demo 1')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Registrar pedido (0)' })).toBeDisabled();
  expect(screen.getByText(/Ningún producto de este proveedor queda a la vista/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
  expect(screen.queryByText('Demo 1')).not.toBeInTheDocument();
  expect(screen.getByLabelText('Buscar pedidos y alertas')).not.toBeDisabled();
});

it('muestra el vencimiento de hoy como crítico con la fecha de autonomía', async () => {
  const conVence: InventarioAlertas = {
    ...alertasDemo,
    productos: [
      prod({
        insumo_id: 21,
        nombre: 'Glucosa test',
        codigo: 'GLU',
        unidad: 'test',
        stock_actual: 50,
        stock_min: 10,
        cantidad_sugerida: 10,
        necesita_reposicion: true,
        nivel: 'CRITICO',
        estado_texto: 'Vence hoy · pedir ya',
        consumo_diario: 0.23,
        autonomia_dias: 1,
        hoy: '2026-12-30',
        agota_fecha: '2026-12-30',
        proximo_vencimiento: '2026-12-30',
        proximo_vencimiento_dias: 0,
        proximo_vencimiento_lote: 'GLU-L',
      }),
    ],
  };
  render(<PedidosAlertasPanel alertas={conVence} onCambio={jest.fn()} />);
  expect(await screen.findByText('Vence hoy · pedir ya')).toBeInTheDocument();
  expect(screen.getByText('Vence hoy · lote GLU-L')).toBeInTheDocument();
  expect(screen.getByText('1 d · hasta hoy')).toBeInTheDocument();
  expect(screen.queryByText(/^0 d/)).not.toBeInTheDocument();
});
