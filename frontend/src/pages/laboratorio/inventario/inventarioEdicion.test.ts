import type { InsumoLab, LoteInsumo } from '../../../services/limsApi';
import {
  avisoCambioUnidad,
  cambiosLote,
  cambiosReactivo,
  consumoPorResultadoDisplay,
  errorFormLote,
  exigeDeterminacionesPorEnvase,
  isStockObsoletoError,
  lotesInactivosConEnvaseAbierto,
  type LoteFormValues,
} from './inventarioEdicion';

const lote = (over: Partial<LoteInsumo> = {}): LoteInsumo =>
  ({
    id: 1,
    insumo: 10,
    insumo_codigo: 'GLU',
    insumo_nombre: 'Glucosa',
    codigo_lote: 'L1',
    cantidad: 1,
    determinaciones_usadas: 99,
    fecha_vencimiento: '2030-01-01',
    ubicacion: '',
    activo: true,
    ...over,
  }) as LoteInsumo;

const formDe = (l: LoteInsumo, over: Partial<LoteFormValues> = {}): LoteFormValues => ({
  producto: String(l.insumo),
  codigo_lote: l.codigo_lote,
  cantidad: String(l.cantidad),
  determinaciones_usadas: String(l.determinaciones_usadas ?? 0),
  fecha_vencimiento: l.fecha_vencimiento || '',
  ...over,
});

describe('cambiosLote (PATCH mínimo contra la copia al abrir)', () => {
  it('cambiar solo la fecha no manda cantidad: no repone el envase que se agotó', () => {
    const alAbrir = lote({ cantidad: 1, determinaciones_usadas: 99 });
    // Entretanto se consumió la última det. (la lista viva tendría cantidad 0).
    expect(cambiosLote(alAbrir, formDe(alAbrir, { fecha_vencimiento: '2031-05-01' }), 100)).toEqual({
      fecha_vencimiento: '2031-05-01',
    });
  });

  it('no reenvía det. usadas aunque la lista se refresque con otro valor', () => {
    const alAbrir = lote({ cantidad: 4, determinaciones_usadas: 5 });
    // La lista refrescada (filtro de equipo) traería usadas=6; el form sigue en 5.
    expect(cambiosLote(alAbrir, formDe(alAbrir, { codigo_lote: 'L1-B' }), 100)).toEqual({
      codigo_lote: 'L1-B',
    });
  });

  it('una corrección de stock manda lo visto al abrir para detectar conflictos', () => {
    const alAbrir = lote({ cantidad: 4, determinaciones_usadas: 5 });
    expect(cambiosLote(alAbrir, formDe(alAbrir, { determinaciones_usadas: '8' }), 100)).toEqual({
      determinaciones_usadas: 8,
      cantidad_leida: 4,
      determinaciones_usadas_leidas: 5,
    });
    expect(cambiosLote(alAbrir, formDe(alAbrir, { cantidad: '3' }), 100)).toEqual({
      cantidad: 3,
      cantidad_leida: 4,
      determinaciones_usadas_leidas: 5,
    });
  });

  it('sin rendimiento ignora det. usadas y sin cambios no manda nada', () => {
    const alAbrir = lote({ determinaciones_usadas: 0 });
    expect(cambiosLote(alAbrir, formDe(alAbrir, { determinaciones_usadas: '3' }), null)).toEqual({});
    expect(cambiosLote(alAbrir, formDe(alAbrir), 100)).toEqual({});
  });
});

describe('cambiosReactivo y exigencia de Det. / envase', () => {
  const previo = {
    id: 3,
    codigo: 'CRE',
    nombre: 'Creatinina',
    tipo: 'REACTIVO',
    unidad: 'cartucho',
    stock_min: 2,
    proveedor: '',
    ref_comercial: '',
    determinaciones_por_envase: null,
    composicion: '',
    canal_analizador: '',
    equipo: null,
    activo: true,
  } as unknown as InsumoLab;

  it('reactivo previo sin rendimiento: cambiar la REF manda solo la REF', () => {
    const body = {
      codigo: 'CRE',
      nombre: 'Creatinina',
      tipo: 'REACTIVO' as const,
      unidad: 'cartucho',
      stock_min: 2,
      proveedor: '',
      ref_comercial: 'W-1',
      determinaciones_por_envase: null,
      composicion: '' as const,
      canal_analizador: '' as const,
      equipo: null,
      activo: true,
    };
    expect(cambiosReactivo(previo, body)).toEqual({ ref_comercial: 'W-1' });
    expect(exigeDeterminacionesPorEnvase(previo, 'cartucho', '')).toBe(false);
  });

  it('exige el dato en alta, cambio real de unidad o si se borra', () => {
    expect(exigeDeterminacionesPorEnvase(null, 'caja', '')).toBe(true);
    expect(exigeDeterminacionesPorEnvase(previo, 'kit', '')).toBe(true);
    expect(exigeDeterminacionesPorEnvase(previo, ' Cartucho ', '')).toBe(false);
    expect(exigeDeterminacionesPorEnvase({ ...previo, unidad: 'test' }, 'caja', null)).toBe(true);
    expect(
      exigeDeterminacionesPorEnvase({ ...previo, determinaciones_por_envase: 200 }, 'cartucho', '')
    ).toBe(true);
    expect(exigeDeterminacionesPorEnvase(previo, 'kit', '60')).toBe(false);
    expect(exigeDeterminacionesPorEnvase(null, 'test', '')).toBe(false);
  });
});

describe('consumoPorResultadoDisplay', () => {
  it('aclara el redondeo de fracciones sin cambiar la receta', () => {
    expect(consumoPorResultadoDisplay('1.0000', 'cartucho', 100)).toBe('1 det.');
    expect(consumoPorResultadoDisplay('0.5000', 'cartucho', 100)).toBe('0.5 det. (descuenta 1)');
    expect(consumoPorResultadoDisplay('1.5', 'ml', null)).toBe('1.5 ml (descuenta 2)');
  });
});

describe('validación del formulario de lote', () => {
  const base = { producto: '10', codigo_lote: 'L1', cantidad: '3', determinaciones_usadas: '0', fecha_vencimiento: '' };

  it('al editar admite 0 envases explícito y metadatos de un lote agotado', () => {
    const agotado = lote({ cantidad: 0, determinaciones_usadas: 0 });
    const form = formDe(agotado, { fecha_vencimiento: '2032-01-01' });
    expect(errorFormLote(form, { edicion: true, usadasVisible: true })).toBeNull();
    expect(cambiosLote(agotado, form, 100)).toEqual({ fecha_vencimiento: '2032-01-01' });
    const aCero = lote({ cantidad: 2, determinaciones_usadas: 5 });
    expect(cambiosLote(aCero, formDe(aCero, { cantidad: '0' }), 100)).toEqual({
      cantidad: 0,
      cantidad_leida: 2,
      determinaciones_usadas_leidas: 5,
    });
  });

  it.each(['', '  ', '-1', '1.5', 'abc'])('rechaza cantidad %p sin convertirla en 0', (v) => {
    expect(errorFormLote({ ...base, cantidad: v }, { edicion: true, usadasVisible: false })).not.toBeNull();
    expect(cambiosLote(lote({ cantidad: 2 }), formDe(lote({ cantidad: 2 }), { cantidad: v }), 100)).not.toHaveProperty(
      'cantidad'
    );
  });

  it.each(['', '-2', '0.5'])('rechaza det. usadas %p cuando el campo se muestra', (v) => {
    const form = { ...base, determinaciones_usadas: v };
    expect(errorFormLote(form, { edicion: true, usadasVisible: true })).not.toBeNull();
    expect(errorFormLote(form, { edicion: true, usadasVisible: false })).toBeNull();
  });

  it('el alta exige más de 0 envases', () => {
    expect(errorFormLote({ ...base, cantidad: '0' }, { edicion: false, usadasVisible: false })).toMatch(/mayor que 0/);
    expect(errorFormLote(base, { edicion: false, usadasVisible: false })).toBeNull();
    expect(errorFormLote({ ...base, codigo_lote: ' ' }, { edicion: false, usadasVisible: false })).not.toBeNull();
  });
});

describe('cambio de unidad y lotes inactivos', () => {
  it('avisa que no convierte la existencia solo si hay stock y la unidad cambia de verdad', () => {
    const r = { unidad: 'cartucho', stock_actual: 10 };
    expect(avisoCambioUnidad(r, 'caja')).toMatch(/no convierte.*10 cartucho.*10 caja/);
    expect(avisoCambioUnidad(r, ' Cartucho ')).toBeNull();
    expect(avisoCambioUnidad({ ...r, stock_actual: 0 }, 'caja')).toBeNull();
    expect(avisoCambioUnidad(null, 'caja')).toBeNull();
  });

  it('identifica los inactivos con envase abierto (los activos no)', () => {
    const lotes = [
      lote({ id: 1, activo: false, determinaciones_usadas: 180 }),
      lote({ id: 2, activo: false, determinaciones_usadas: 0 }),
      lote({ id: 3, activo: true, determinaciones_usadas: 50 }),
    ];
    expect(lotesInactivosConEnvaseAbierto(lotes).map((l) => l.id)).toEqual([1]);
  });
});

it('reconoce el 409 de stock obsoleto', () => {
  expect(isStockObsoletoError({ response: { status: 409 } })).toBe(true);
  expect(isStockObsoletoError({ response: { status: 400 } })).toBe(false);
});
