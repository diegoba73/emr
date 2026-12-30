import type { InventarioProductoReposicion } from '../../../services/limsApi';
import {
  SIN_PROVEEDOR,
  agruparPorProveedor,
  autonomiaDisplay,
  cantidadPedidoValida,
  consumoDiarioDisplay,
  diasConfigValidos,
  errorRecepcion,
  filtrarProductosReposicion,
  lineasDesdeSeleccion,
  normalizarProveedor,
  resumenPedido,
  seleccionSugerida,
  semaforo,
  stockUtilDisplay,
  cuandoDisplay,
  vencimientoDisplay,
} from './inventarioPedidos';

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
  necesita_reposicion: false,
  ...over,
});

describe('normalizarProveedor', () => {
  it('ignora espacios y mayúsculas como el backend', () => {
    expect(normalizarProveedor('  Wiener   LAB ')).toBe('wiener lab');
    expect(normalizarProveedor(null)).toBe('');
  });
});

describe('agruparPorProveedor', () => {
  it('agrupa por clave normalizada, sin proveedor al final y lo urgente primero', () => {
    const grupos = agruparPorProveedor([
      prod({ insumo_id: 1, nombre: 'Zeta', nivel: 'OK' }),
      prod({ insumo_id: 2, nombre: 'Alfa', nivel: 'OK', proveedor: 'WIENER  lab', proveedor_clave: undefined }),
      prod({ insumo_id: 3, nombre: 'Beta', nivel: 'CRITICO', cantidad_sugerida: 2 }),
      prod({ insumo_id: 4, nombre: 'Sin', proveedor: '', proveedor_clave: '' }),
      prod({ insumo_id: 5, nombre: 'Bio', proveedor: 'Biosystems', proveedor_clave: 'biosystems' }),
    ]);
    expect(grupos.map((g) => g.nombre)).toEqual(['Biosystems', 'Wiener Lab', SIN_PROVEEDOR]);
    expect(grupos[1].productos.map((p) => p.nombre)).toEqual(['Beta', 'Alfa', 'Zeta']);
    expect(grupos[1].aReponer).toBe(1);
  });
});

describe('filtrarProductosReposicion', () => {
  const lista = [
    prod({ insumo_id: 1, nombre: 'Glucosa', codigo: 'GLU', ref_comercial: 'W100', necesita_reposicion: true }),
    prod({ insumo_id: 2, nombre: 'Tubo rojo', codigo: 'TR', tipo: 'TUBO', proveedor: 'BD' }),
  ];
  it('busca por nombre, código, REF y proveedor', () => {
    const q = (texto: string) =>
      filtrarProductosReposicion(lista, { q: texto, estado: 'todos', tipo: 'todos' }).map((p) => p.insumo_id);
    expect(q('gluc')).toEqual([1]);
    expect(q('tr')).toEqual([2]);
    expect(q('w100')).toEqual([1]);
    expect(q('bd')).toEqual([2]);
    expect(q('')).toEqual([1, 2]);
  });
  it('filtra por estado y tipo; muestra también los OK', () => {
    const f = (estado: 'todos' | 'reponer' | 'ok', tipo: 'todos' | 'reactivos' | 'insumos') =>
      filtrarProductosReposicion(lista, { q: '', estado, tipo }).map((p) => p.insumo_id);
    expect(f('reponer', 'todos')).toEqual([1]);
    expect(f('ok', 'todos')).toEqual([2]);
    expect(f('todos', 'reactivos')).toEqual([1]);
    expect(f('todos', 'insumos')).toEqual([2]);
  });
});

describe('cantidades y días', () => {
  it('cantidad de pedido: entero positivo', () => {
    expect(cantidadPedidoValida('3')).toBe(3);
    expect(cantidadPedidoValida(' 12 ')).toBe(12);
    expect(cantidadPedidoValida('2147483647')).toBe(2147483647);
    expect(cantidadPedidoValida('2147483648')).toBeNull();
    for (const v of ['0', '-1', '1.5', '1,5', 'abc', '', null, undefined, '1e3']) {
      expect(cantidadPedidoValida(v as string)).toBeNull();
    }
  });
  it('días de configuración: 0..365', () => {
    expect(diasConfigValidos('0')).toBe(0);
    expect(diasConfigValidos(7)).toBe(7);
    expect(diasConfigValidos('-1')).toBeNull();
    expect(diasConfigValidos('366')).toBeNull();
    expect(diasConfigValidos('2.5')).toBeNull();
  });
});

describe('selección del pedido', () => {
  const lista = [
    prod({ insumo_id: 1, nombre: 'A', cantidad_sugerida: 4 }),
    prod({ insumo_id: 2, nombre: 'B', cantidad_sugerida: 0 }),
  ];
  it('arranca con lo sugerido y arma las líneas', () => {
    const sel = seleccionSugerida(lista);
    expect(sel).toEqual({ 1: '4' });
    expect(lineasDesdeSeleccion({ ...sel, 2: '2' }, lista)).toEqual({
      lineas: [
        { insumo: 1, cantidad: 4 },
        { insumo: 2, cantidad: 2 },
      ],
      error: null,
    });
  });
  it('resume lo que se envía con nombres y cantidades', () => {
    expect(
      resumenPedido(
        [
          { insumo: 1, cantidad: 4 },
          { insumo: 2, cantidad: 2 },
        ],
        lista
      )
    ).toBe('A × 4 caja; B × 2 caja');
  });
  it('rechaza cantidades inválidas o selección vacía', () => {
    expect(lineasDesdeSeleccion({ 1: '0' }, lista).error).toMatch(/Cantidad inválida en A/);
    expect(lineasDesdeSeleccion({ 1: '2.5' }, lista).lineas).toEqual([]);
    expect(lineasDesdeSeleccion({}, lista).error).toMatch(/al menos un producto/);
  });
});

describe('errorRecepcion', () => {
  const lineas = [
    { id: 10, nombre: 'Tubo', tipo: 'TUBO' },
    { id: 11, nombre: 'Kit', tipo: 'REACTIVO' },
  ];
  const hoy = '2026-12-30';
  it('exige lote en todas y vencimiento en reactivos', () => {
    expect(errorRecepcion(lineas, {}, hoy)).toMatch(/lote de Tubo/);
    expect(
      errorRecepcion(
        lineas,
        { 10: { codigo_lote: 'T1', fecha_vencimiento: '' }, 11: { codigo_lote: 'K1', fecha_vencimiento: '' } },
        hoy
      )
    ).toMatch(/vencimiento de Kit/);
  });
  it('rechaza vencidos y acepta hoy', () => {
    const datos = (fecha: string) => ({
      10: { codigo_lote: 'T1', fecha_vencimiento: '' },
      11: { codigo_lote: 'K1', fecha_vencimiento: fecha },
    });
    expect(errorRecepcion(lineas, datos('2026-12-29'), hoy)).toMatch(/vencido/);
    expect(errorRecepcion(lineas, datos(hoy), hoy)).toBeNull();
  });
});

describe('presentación', () => {
  it('semáforo con texto', () => {
    expect(semaforo('CRITICO')).toEqual({ color: 'error', label: 'Crítico' });
    expect(semaforo('REPONER').color).toBe('warning');
    expect(semaforo('EN_CURSO').color).toBe('info');
    expect(semaforo(undefined).label).toBe('OK');
  });
  it('consumo diario y autonomía en unidad clara', () => {
    const p = prod({ consumo_diario: 2.5, unidad_consumo: 'det.', autonomia_dias: 12 });
    expect(consumoDiarioDisplay(p)).toBe('2,5 det./día');
    expect(autonomiaDisplay(p)).toBe('12 d');
    expect(autonomiaDisplay(prod({ consumo_diario: 2, autonomia_dias: 14.5 }))).toBe('14,5 d');
    const sin = prod({ consumo_diario: null });
    expect(consumoDiarioDisplay(sin)).toBe('Sin estimación');
    expect(autonomiaDisplay(sin)).toBe('Sin estimación');
    expect(autonomiaDisplay(prod({ consumo_diario: 0, autonomia_dias: null }))).toBe('Sin consumo');
  });
  it('semáforo de aviso y orden tras lo urgente', () => {
    expect(semaforo('AVISO')).toEqual({ color: 'info', label: 'Vigilar' });
    const [g] = agruparPorProveedor([
      prod({ insumo_id: 1, nombre: 'A', nivel: 'OK' }),
      prod({ insumo_id: 2, nombre: 'B', nivel: 'AVISO' }),
      prod({ insumo_id: 3, nombre: 'C', nivel: 'CRITICO' }),
    ]);
    expect(g.productos.map((p) => p.nombre)).toEqual(['C', 'B', 'A']);
  });
  it('autonomía con fecha, hoy/mañana y nunca "0 d"', () => {
    const base = { hoy: '2026-12-30', consumo_diario: 1 };
    expect(cuandoDisplay('2026-12-30', '2026-12-30')).toBe('hoy');
    expect(cuandoDisplay('2026-12-31', '2026-12-30')).toBe('mañana');
    expect(cuandoDisplay('2027-01-05', '2026-12-30')).toBe('el 05/01');
    expect(cuandoDisplay(null, '2026-12-30')).toBeNull();
    expect(autonomiaDisplay(prod({ ...base, autonomia_dias: 1, agota_fecha: '2026-12-30' }))).toBe(
      '1 d · hasta hoy'
    );
    expect(autonomiaDisplay(prod({ ...base, autonomia_dias: 0.4, agota_fecha: '2026-12-30' }))).toBe(
      'Menos de 1 d · hasta hoy'
    );
    expect(autonomiaDisplay(prod({ ...base, autonomia_dias: 0, agota_fecha: null }))).toBe('Agotado');
    expect(autonomiaDisplay(prod({ ...base, autonomia_dias: 7, agota_fecha: '2027-01-05' }))).toBe(
      '7 d · hasta el 05/01'
    );
  });
  it('vencimiento próximo con lote', () => {
    expect(
      vencimientoDisplay(
        prod({ hoy: '2026-12-30', proximo_vencimiento: '2026-12-30', proximo_vencimiento_lote: 'L1' })
      )
    ).toBe('Vence hoy · lote L1');
    expect(vencimientoDisplay(prod({ proximo_vencimiento: null }))).toBeNull();
  });
  it('stock útil con determinaciones', () => {
    expect(stockUtilDisplay(prod({ stock_actual: 3, determinaciones_disponibles: 250, unidad: 'cartucho' }))).toBe(
      '3 cartucho · 250 det.'
    );
    expect(stockUtilDisplay(prod({ stock_actual: 0, unidad: 'tubo' }))).toBe('0 tubo');
  });
});
