import {
  ABREVIATURAS_FRASE_SIN_DESARROLLO,
  TEXTO_INFORME_FINAL_SIN_DESARROLLO,
  cultivoNegativoElegibleParaInformeFinal,
  resolverFraseInformeFinalSinDesarrollo,
  textoInformeFinalSinDesarrollo,
  todasLecturasSinDesarrollo,
} from './limsMicroCultivoNegativo';
import type { FraseRapidaMicrobiologia, LecturaCultivo } from '../types/lims';

function lec(crecimiento: string, id = 1, recuento = ''): LecturaCultivo {
  return {
    id,
    estudio: 1,
    siembra: 1,
    crecimiento,
    recuento_bacteriano: recuento,
  } as LecturaCultivo;
}

function frase(
  partial: Partial<FraseRapidaMicrobiologia> & Pick<FraseRapidaMicrobiologia, 'abreviatura' | 'texto'>
): FraseRapidaMicrobiologia {
  return {
    id: 1,
    activo: true,
    ...partial,
  };
}

describe('limsMicroCultivoNegativo', () => {
  it('texto base menciona ausencia de desarrollo', () => {
    expect(TEXTO_INFORME_FINAL_SIN_DESARROLLO).toMatch(/desarrollo bacteriano/i);
    expect(ABREVIATURAS_FRASE_SIN_DESARROLLO[0]).toBe('SIN_DESARROLLO');
  });

  it('elegible con SIN_DESARROLLO y sin aislados', () => {
    expect(cultivoNegativoElegibleParaInformeFinal([lec('SIN_DESARROLLO')], [])).toBe(true);
  });

  it('no elegible sin lectura SIN_DESARROLLO', () => {
    expect(cultivoNegativoElegibleParaInformeFinal([lec('ESCASO')], [])).toBe(false);
  });

  it('bloquea si hay aislado SOSPECHADO significativo', () => {
    expect(
      cultivoNegativoElegibleParaInformeFinal(
        [lec('SIN_DESARROLLO')],
        [{ id: 1, estudio: 1, estado: 'SOSPECHADO', significancia: 'SIGNIFICATIVO' } as never]
      )
    ).toBe(false);
  });

  it('bloquea IDENTIFICADO que requiere AB', () => {
    expect(
      cultivoNegativoElegibleParaInformeFinal(
        [lec('SIN_DESARROLLO')],
        [
          {
            id: 1,
            estudio: 1,
            estado: 'IDENTIFICADO',
            requiere_antibiograma: true,
          } as never,
        ]
      )
    ).toBe(false);
  });

  it('todasLecturasSinDesarrollo', () => {
    expect(todasLecturasSinDesarrollo([lec('SIN_DESARROLLO'), lec('SIN_DESARROLLO', 2)])).toBe(
      true
    );
    expect(todasLecturasSinDesarrollo([lec('SIN_DESARROLLO'), lec('ESCASO', 2)])).toBe(false);
  });

  it('sin frases usa fallback hardcodeado', () => {
    expect(textoInformeFinalSinDesarrollo([lec('SIN_DESARROLLO', 1, '<10³ UFC/ml')])).toBe(
      TEXTO_INFORME_FINAL_SIN_DESARROLLO
    );
    expect(textoInformeFinalSinDesarrollo([lec('SIN_DESARROLLO')], [])).toBe(
      TEXTO_INFORME_FINAL_SIN_DESARROLLO
    );
  });

  it('usa frase por abreviatura canónica SIN_DESARROLLO', () => {
    const rows = [
      frase({
        id: 9,
        abreviatura: 'SIN_DESARROLLO',
        texto: 'Cultivo negativo: sin desarrollo de gérmenes patógenos.',
      }),
      frase({ id: 2, abreviatura: 'OTRA', texto: 'Otra frase' }),
    ];
    expect(resolverFraseInformeFinalSinDesarrollo(rows)?.abreviatura).toBe('SIN_DESARROLLO');
    expect(textoInformeFinalSinDesarrollo([], rows)).toBe(
      'Cultivo negativo: sin desarrollo de gérmenes patógenos.'
    );
  });

  it('omite frases inactivas y resuelve por texto si no hay abreviatura canónica', () => {
    const rows = [
      frase({
        id: 1,
        abreviatura: 'SIN_DESARROLLO',
        texto: 'Inactiva',
        activo: false,
      }),
      frase({
        id: 3,
        abreviatura: 'NEG_URO',
        texto: 'No se obtuvo desarrollo bacteriano a las 48 hs.',
      }),
    ];
    expect(resolverFraseInformeFinalSinDesarrollo(rows)?.abreviatura).toBe('NEG_URO');
    expect(textoInformeFinalSinDesarrollo([], rows)).toBe(
      'No se obtuvo desarrollo bacteriano a las 48 hs.'
    );
  });
});
