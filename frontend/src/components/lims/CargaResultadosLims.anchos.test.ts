import {
  CARGA_COL_MIN_STD,
  CARGA_COL_MIN_TICKET,
  CARGA_COL_WIDTHS_STD,
  CARGA_COL_WIDTHS_TICKET,
} from './CargaResultadosLims';

/**
 * Teléfono 360/390 px: AppLayout deja 12 px por lado y el panel tiene borde; el área útil
 * de la tabla ronda los 330 px a 360. Las tres primeras columnas estándar deben caber juntas.
 */
const ANCHO_UTIL_360 = 360 - 2 * 12 - 2 * 2 - 24;

describe('CargaResultadosLims — anchos de columnas', () => {
  it('Examen + Valor + Unidad caben juntas a 360 px; el resto va por scroll interno', () => {
    const [examen, valor, unidad, referencia, informe] = CARGA_COL_MIN_STD;
    expect(examen + valor + unidad).toBeLessThanOrEqual(ANCHO_UTIL_360);
    // La celda y el campo reservan 6 px a cada lado. El ejemplo de Valor necesita unos 104 px.
    expect(unidad - 12).toBeGreaterThanOrEqual(48);
    expect(valor - 12 - 12).toBeGreaterThanOrEqual(104);
    // En 320 px quedan 294 px de tabla. La unidad corta se lee antes del margen derecho.
    expect(examen + valor + unidad - 6).toBeLessThanOrEqual(320 - 2 * 12 - 2);
    expect(referencia).toBeGreaterThan(0);
    // La tabla completa es más ancha que la pantalla: hay scroll interno, no columnas pisadas.
    expect(CARGA_COL_MIN_STD.reduce((a, b) => a + b, 0)).toBeGreaterThan(ANCHO_UTIL_360);
    expect(informe).toBeGreaterThanOrEqual(64);
  });

  it('la columna Informe alcanza para el título en escritorio y angosto', () => {
    expect(CARGA_COL_WIDTHS_STD[CARGA_COL_WIDTHS_STD.length - 1]).toBe('72px');
    expect(CARGA_COL_WIDTHS_TICKET[CARGA_COL_WIDTHS_TICKET.length - 1]).toBe('72px');
    expect(CARGA_COL_MIN_TICKET[CARGA_COL_MIN_TICKET.length - 1]).toBeGreaterThanOrEqual(64);
    expect(CARGA_COL_MIN_TICKET).toHaveLength(CARGA_COL_WIDTHS_TICKET.length);
    expect(CARGA_COL_MIN_STD).toHaveLength(CARGA_COL_WIDTHS_STD.length);
  });
});
