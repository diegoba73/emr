import {
  armarSerieTendencia,
  fechaTendenciaMs,
  parseValorNumerico,
  puntosNumericos,
} from './tendenciaAnalitoSerie';

describe('parseValorNumerico', () => {
  it('parsea número, string y coma decimal', () => {
    expect(parseValorNumerico(12.5)).toBe(12.5);
    expect(parseValorNumerico('3.2')).toBe(3.2);
    expect(parseValorNumerico('1,5')).toBe(1.5);
  });

  it('devuelve null si no es numérico', () => {
    expect(parseValorNumerico(null)).toBeNull();
    expect(parseValorNumerico('')).toBeNull();
    expect(parseValorNumerico('Positivo')).toBeNull();
  });

  it('usa el límite cuando hay operador', () => {
    expect(parseValorNumerico('<0.1')).toBe(0.1);
    expect(parseValorNumerico('>20')).toBe(20);
  });
});

describe('armarSerieTendencia', () => {
  const previos = [
    {
      valor: '30',
      valor_numerico: '30',
      unidad: 'ng/L',
      fecha: '2026-03-10T10:00:00Z',
      solicitud_id: 3,
      solicitud_numero: 'LAB-3',
    },
    {
      valor: '10',
      valor_numerico: '10',
      unidad: 'ng/L',
      fecha: '2026-01-01T10:00:00Z',
      solicitud_id: 1,
      solicitud_numero: 'LAB-1',
    },
  ];

  it('ordena por fecha decreciente con el actual primero si es más reciente', () => {
    const serie = armarSerieTendencia({
      previos,
      actual: {
        valor: '50',
        valor_numerico: 50,
        unidad: 'ng/L',
        fecha: '2026-04-01T12:00:00Z',
        solicitudId: 9,
        solicitudNumero: 'LAB-9',
      },
    });
    expect(serie.map((p) => p.valor)).toEqual(['50', '30', '10']);
    expect(serie[0].esActual).toBe(true);
  });

  it('ordena por fecha y no por valor', () => {
    const serie = armarSerieTendencia({
      previos: [
        { valor: '5', fecha: '2026-02-01T10:00:00Z', solicitud_id: 2, solicitud_numero: 'B' },
        { valor: '90', fecha: '2026-01-01T10:00:00Z', solicitud_id: 1, solicitud_numero: 'A' },
        { valor: '40', fecha: '2026-03-01T10:00:00Z', solicitud_id: 3, solicitud_numero: 'C' },
      ],
    });
    expect(serie.map((p) => p.valor)).toEqual(['40', '5', '90']);
  });

  it('interpreta dd/mm/aaaa como día-mes (no mes-día)', () => {
    // 03/02/2026 = 3 de febrero, anterior al 10 de marzo.
    const serie = armarSerieTendencia({
      previos,
      actual: { valor: '20', fecha: '03/02/2026 08:15' },
    });
    expect(serie.map((p) => p.valor)).toEqual(['30', '20', '10']);
    expect(fechaTendenciaMs('03/02/2026 08:15')).toBe(new Date(2026, 1, 3, 8, 15).getTime());
  });

  it('omite actual vacío', () => {
    const serie = armarSerieTendencia({ previos, actual: { valor: '  ' } });
    expect(serie).toHaveLength(2);
    expect(serie.every((p) => !p.esActual)).toBe(true);
  });
});

describe('puntosNumericos', () => {
  it('filtra solo puntos con valor numérico', () => {
    const serie = armarSerieTendencia({
      previos: [
        {
          valor: 'Positivo',
          valor_numerico: null,
          fecha: '2026-01-01T00:00:00Z',
          solicitud_id: 1,
          solicitud_numero: 'A',
        },
        {
          valor: '2.1',
          valor_numerico: '2.1',
          fecha: '2026-02-01T00:00:00Z',
          solicitud_id: 2,
          solicitud_numero: 'B',
        },
      ],
    });
    expect(puntosNumericos(serie)).toHaveLength(1);
    expect(puntosNumericos(serie)[0].valor).toBe('2.1');
  });
});
