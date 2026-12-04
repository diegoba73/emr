import { buildCargaFocusOrder, resolveFirstEmptyCargaFocusKey } from './CargaResultadosLims';
import type { LimsTipoExamen, ResultadoExamenLims } from '../../types/lims';
import type { GrupoResultadosOrden } from '../../utils/limsResultadosPanel';
import type { DraftCargaRow } from '../../utils/limsCargaMuestra';

function te(
  id: number,
  codigo: string,
  modo: LimsTipoExamen['modo_entrada'] = 'ESTANDAR'
): LimsTipoExamen {
  return {
    id,
    codigo,
    nombre: codigo,
    tipo_muestra_requerida: 1,
    modo_entrada: modo,
  };
}

function res(id: number, tipoId: number, codigo: string): ResultadoExamenLims {
  return {
    id,
    tipo_examen: tipoId,
    tipo_examen_codigo: codigo,
    tipo_examen_nombre: codigo,
  } as ResultadoExamenLims;
}

describe('buildCargaFocusOrder', () => {
  it('tras monocitos va a sugerir-conclusión y luego al próximo panel (sin campo conclusión)', () => {
    const map = new Map<number, LimsTipoExamen>([
      [1, te(1, 'LEUCO', 'TICKET_ENTERO')],
      [2, te(2, 'MONO', 'FORMULA_PORCENTAJE')],
      [3, te(3, 'PH_ART')],
      [4, te(4, 'PO2_ART')],
      [5, te(5, 'HCO3_ART')],
    ]);
    const grupos: GrupoResultadosOrden[] = [
      {
        key: 'hemo',
        titulo: 'Hemograma',
        codigo: 'PAN_HEMO',
        resultados: [res(10, 1, 'LEUCO'), res(11, 2, 'MONO')],
      },
      {
        key: 'eab',
        titulo: 'EAB arterial',
        codigo: 'PAN_EAB_ART',
        resultados: [res(20, 3, 'PH_ART'), res(21, 4, 'PO2_ART'), res(22, 5, 'HCO3_ART')],
      },
    ];

    const order = buildCargaFocusOrder(grupos, map);

    expect(order).toEqual([
      'sysmex-10',
      'sysmex-11',
      'sugerir-conclusion',
      'valor-20',
      'valor-21',
      'valor-22',
    ]);
    expect(order).not.toContain('observaciones');
    const monoIdx = order.indexOf('sysmex-11');
    expect(order[monoIdx + 1]).toBe('sugerir-conclusion');
    expect(order[monoIdx + 2]).toBe('valor-20');
  });

  it('solo hemograma: sin conclusión en el recorrido (tras sugerir → Guardar)', () => {
    const map = new Map<number, LimsTipoExamen>([
      [1, te(1, 'LEUCO', 'TICKET_ENTERO')],
      [2, te(2, 'MONO', 'FORMULA_PORCENTAJE')],
    ]);
    const grupos: GrupoResultadosOrden[] = [
      {
        key: 'hemo',
        titulo: 'Hemograma',
        codigo: 'PAN_HEMO',
        resultados: [res(10, 1, 'LEUCO'), res(11, 2, 'MONO')],
      },
    ];
    const order = buildCargaFocusOrder(grupos, map);
    expect(order).toEqual(['sysmex-10', 'sysmex-11', 'sugerir-conclusion']);
    expect(order).not.toContain('observaciones');
  });

  it('al terminar gases pasa al próximo examen, no vuelve al primero del mismo panel', () => {
    const map = new Map<number, LimsTipoExamen>([
      [1, te(1, 'PH_ART')],
      [2, te(2, 'PO2_ART')],
      [3, te(3, 'BE_ART')],
      [4, te(4, 'NA')],
      [5, te(5, 'K')],
    ]);
    const grupos: GrupoResultadosOrden[] = [
      {
        key: 'eab',
        titulo: 'EAB arterial',
        codigo: 'PAN_EAB_ART',
        resultados: [res(1, 1, 'PH_ART'), res(2, 2, 'PO2_ART'), res(3, 3, 'BE_ART')],
      },
      {
        key: 'iono',
        titulo: 'Ionograma',
        codigo: 'PAN_IONO',
        resultados: [res(4, 4, 'NA'), res(5, 5, 'K')],
      },
    ];

    const order = buildCargaFocusOrder(grupos, map);
    const lastGas = order.indexOf('valor-3');
    expect(order[lastGas + 1]).toBe('valor-4');
    expect(order[0]).toBe('valor-1');
    expect(order[lastGas + 1]).not.toBe(order[0]);
  });

  it('FiO2 compartido art+ven: UI puede repetirlo; Enter no vuelve a FiO2 al salir de arterial', () => {
    // Mismo resultado FIO2 en ambos grupos (esperado); la clave de foco se deduplica.
    const fio2 = res(50, 10, 'FIO2');
    const map = new Map<number, LimsTipoExamen>([
      [10, te(10, 'FIO2')],
      [1, te(1, 'PH_ART')],
      [2, te(2, 'BE_ART')],
      [3, te(3, 'PH_VEN')],
      [4, te(4, 'BE_VEN')],
    ]);
    const grupos: GrupoResultadosOrden[] = [
      {
        key: 'art',
        titulo: 'EAB arterial',
        codigo: 'PAN_EAB_ART',
        resultados: [fio2, res(1, 1, 'PH_ART'), res(2, 2, 'BE_ART')],
      },
      {
        key: 'ven',
        titulo: 'EAB venoso',
        codigo: 'PAN_EAB_VEN',
        resultados: [fio2, res(3, 3, 'PH_VEN'), res(4, 4, 'BE_VEN')],
      },
    ];

    const order = buildCargaFocusOrder(grupos, map);
    expect(order).toEqual([
      'valor-50',
      'valor-1',
      'valor-2',
      'valor-3',
      'valor-4',
    ]);
    const lastArt = order.indexOf('valor-2');
    expect(order[lastArt + 1]).toBe('valor-3');
    expect(order[lastArt + 1]).not.toBe('valor-50');
    expect(order.filter((k) => k === 'valor-50')).toHaveLength(1);
  });

  it('omite calculados del recorrido Enter', () => {
    const map = new Map<number, LimsTipoExamen>([
      [1, te(1, 'COL_TOT')],
      [2, te(2, 'LDL', 'CALCULADO')],
      [3, te(3, 'TG')],
    ]);
    const grupos: GrupoResultadosOrden[] = [
      {
        key: 'lip',
        titulo: 'Lípidos',
        codigo: 'PAN_LIP',
        resultados: [res(1, 1, 'COL_TOT'), res(2, 2, 'LDL'), res(3, 3, 'TG')],
      },
    ];
    expect(buildCargaFocusOrder(grupos, map)).toEqual(['valor-1', 'valor-3']);
  });
});

describe('resolveFirstEmptyCargaFocusKey', () => {
  const empty = (): DraftCargaRow => ({
    valor: '',
    valor_sysmex: '',
    valor_numerico: '',
    unidad: '',
    muestra_id: null,
  });

  it('salta exámenes ya cargados y apunta al primer vacío', () => {
    const map = new Map<number, LimsTipoExamen>([
      [1, te(1, 'LEUCO', 'TICKET_ENTERO')],
      [2, te(2, 'HGB', 'TICKET_ENTERO')],
      [3, te(3, 'NA')],
    ]);
    const resultados = [res(10, 1, 'LEUCO'), res(11, 2, 'HGB'), res(20, 3, 'NA')];
    const order = ['sysmex-10', 'sysmex-11', 'sugerir-conclusion', 'valor-20'];
    const draft: Record<number, DraftCargaRow> = {
      10: { ...empty(), valor_sysmex: '9.3' },
      11: empty(),
      20: empty(),
    };
    expect(resolveFirstEmptyCargaFocusKey(order, draft, resultados, map)).toBe('sysmex-11');
  });

  it('ignora sugerir-conclusión y devuelve null si no hay vacíos', () => {
    const map = new Map<number, LimsTipoExamen>([[1, te(1, 'NA')]]);
    const resultados = [res(1, 1, 'NA')];
    const order = ['valor-1', 'sugerir-conclusion'];
    const draft: Record<number, DraftCargaRow> = {
      1: { ...empty(), valor: '140' },
    };
    expect(resolveFirstEmptyCargaFocusKey(order, draft, resultados, map)).toBeNull();
  });
});
