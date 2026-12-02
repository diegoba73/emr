import {
  esFueraDeValoresReferencia,
  evaluarAvisoHistorialCarga,
  parseValorReferencia,
  refsEfectivasParaCarga,
} from './valoresReferencia';

describe('parseValorReferencia', () => {
  it('acepta número y texto con coma', () => {
    expect(parseValorReferencia(12.5)).toBe(12.5);
    expect(parseValorReferencia('70')).toBe(70);
    expect(parseValorReferencia('1,5')).toBe(1.5);
  });

  it('null si vacío o no numérico', () => {
    expect(parseValorReferencia(null)).toBeNull();
    expect(parseValorReferencia('')).toBeNull();
    expect(parseValorReferencia('Positivo')).toBeNull();
  });
});

describe('esFueraDeValoresReferencia', () => {
  it('fuera por debajo del mínimo o por encima del máximo', () => {
    expect(esFueraDeValoresReferencia(60, 70, 110)).toBe(true);
    expect(esFueraDeValoresReferencia(120, 70, 110)).toBe(true);
  });

  it('dentro de los valores de referencia (inclusive)', () => {
    expect(esFueraDeValoresReferencia(70, 70, 110)).toBe(false);
    expect(esFueraDeValoresReferencia(90, 70, 110)).toBe(false);
    expect(esFueraDeValoresReferencia(110, 70, 110)).toBe(false);
  });

  it('soporta solo mínimo o solo máximo', () => {
    expect(esFueraDeValoresReferencia(5, 10, null)).toBe(true);
    expect(esFueraDeValoresReferencia(15, 10, null)).toBe(false);
    expect(esFueraDeValoresReferencia(200, null, 100)).toBe(true);
    expect(esFueraDeValoresReferencia(50, null, 100)).toBe(false);
  });

  it('null si no hay valor numérico o no hay referencias', () => {
    expect(esFueraDeValoresReferencia(null, 70, 110)).toBeNull();
    expect(esFueraDeValoresReferencia(90, null, null)).toBeNull();
    expect(esFueraDeValoresReferencia(Number.NaN, 70, 110)).toBeNull();
  });
});

describe('refsEfectivasParaCarga', () => {
  it('usa snapshot si existe; si no, cae al catálogo (caso pre-guardar)', () => {
    expect(
      refsEfectivasParaCarga(
        { rango_min_snapshot: null, rango_max_snapshot: null },
        { rango_min: '4.0', rango_max: '5.5' }
      )
    ).toEqual({ min: '4.0', max: '5.5' });
    expect(
      refsEfectivasParaCarga(
        { rango_min_snapshot: '4.0', rango_max_snapshot: '5.5' },
        { rango_min: '1', rango_max: '2' }
      )
    ).toEqual({ min: '4.0', max: '5.5' });
  });

  it('hematíes ticket 720 → 7.20 fuera de 4.0–5.5', () => {
    const refs = refsEfectivasParaCarga(
      { rango_min_snapshot: null, rango_max_snapshot: null },
      { rango_min: 4, rango_max: 5.5 }
    );
    expect(esFueraDeValoresReferencia(7.2, refs.min, refs.max)).toBe(true);
  });
});

describe('evaluarAvisoHistorialCarga', () => {
  it('HTO 20 con previo 41 → por debajo del histórico', () => {
    const r = evaluarAvisoHistorialCarga(20, [{ valor: '41', valor_numerico: '41' }]);
    expect(r.mostrar).toBe(true);
    expect(r.motivo).toBe('bajo_historico');
    expect(r.etiqueta).toBe('Valor por debajo del histórico');
  });

  it('hematíes 8 con previos 4,75 y 6 → supera el histórico', () => {
    const r = evaluarAvisoHistorialCarga(8, [
      { valor: '6', valor_numerico: '6' },
      { valor: '4.75', valor_numerico: '4.75' },
    ]);
    expect(r.mostrar).toBe(true);
    expect(r.motivo).toBe('supera_historico');
    expect(r.etiqueta).toBe('Valor supera la tendencia histórica');
  });

  it('dentro del min–max histórico → sin aviso', () => {
    const r = evaluarAvisoHistorialCarga(5.5, [
      { valor: '6', valor_numerico: '6' },
      { valor: '4.75', valor_numerico: '4.75' },
    ]);
    expect(r.mostrar).toBe(false);
  });

  it('igual al mínimo o máximo histórico → sin aviso', () => {
    expect(evaluarAvisoHistorialCarga(41, [{ valor: '41' }]).mostrar).toBe(false);
    expect(
      evaluarAvisoHistorialCarga(6, [
        { valor: '6' },
        { valor: '4.75' },
      ]).mostrar
    ).toBe(false);
  });

  it('sin previos o sin valor → sin aviso', () => {
    expect(evaluarAvisoHistorialCarga(20, []).mostrar).toBe(false);
    expect(evaluarAvisoHistorialCarga(null, [{ valor: '41' }]).mostrar).toBe(false);
  });
});
