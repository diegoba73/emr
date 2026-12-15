import type { LimsTipoExamen } from '../../types/lims';
import { agruparBloquesCarga, buildCargaFocusOrder } from './CargaResultadosLims';

type Grupos = Parameters<typeof agruparBloquesCarga>[0];

const grupo = (key: string, ids: number[], codigo?: string) =>
  ({
    key,
    titulo: key,
    codigo,
    resultados: ids.map((id) => ({ id, tipo_examen: id, tipo_examen_codigo: `EX${id}` })),
  }) as unknown as Grupos[number];

const sinCatalogo = new Map<number, LimsTipoExamen>();

describe('agruparBloquesCarga', () => {
  it('une solo exámenes individuales consecutivos, sin cambiar el orden', () => {
    const grupos = [
      grupo('a', [1]),
      grupo('b', [2]),
      grupo('panel', [3, 4], 'PAN_X'),
      grupo('c', [5]),
      grupo('d', [6], 'PAN_UNO'),
    ];
    const bloques = agruparBloquesCarga(grupos, sinCatalogo);
    expect(bloques.map((b) => b.map((g) => g.key))).toEqual([['a', 'b'], ['panel'], ['c', 'd']]);
    expect(buildCargaFocusOrder(bloques.flat(), sinCatalogo)).toEqual(
      buildCargaFocusOrder(grupos, sinCatalogo)
    );
  });

  it('no une paneles ni devuelve bloques vacíos', () => {
    expect(agruparBloquesCarga([], sinCatalogo)).toEqual([]);
    const dos = [grupo('p1', [1, 2]), grupo('p2', [3, 4])];
    expect(agruparBloquesCarga(dos, sinCatalogo)).toHaveLength(2);
  });
});
