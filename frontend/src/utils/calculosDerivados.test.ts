import {
  RESULTADO_NO_CALCULABLE,
  calcAbsolutoFormula,
  calcCaIonZeislerMgDl,
  calcCaIonZeislerMmolL,
  calcClearanceCreatinina,
  calcExcrecionMgDlA24h,
  calcExcrecionPorLitroA24h,
  calcLdlFriedewald,
  calcRac,
  calcRar,
  calcTfgCkdEpi2021,
  calcularDerivados,
  esCodigoCalculado,
  formatAbsolutoMm3,
  formatValorFormulaLeucoConAbsoluto,
} from './calculosDerivados';

describe('calculosDerivados Corte A', () => {
  it('no calcula LDL con TG >= 400', () => {
    expect(calcLdlFriedewald(200, 50, 400)).toBeNull();
    const out = calcularDerivados({ COL_TOT: 200, HDL: 50, TG: 450 });
    expect(out.LDL?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.COL_RESID?.informe).toBe(RESULTADO_NO_CALCULABLE);
  });

  it('sin TG no inventa LDL/VLDL', () => {
    const out = calcularDerivados({ COL_TOT: 200, HDL: 50 });
    expect(out.LDL?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.VLDL?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.COL_NO_LDL?.numerico).toBe(150);
  });

  it('sin COL/HDL no emite lipídicos', () => {
    const out = calcularDerivados({ TG: 150 });
    expect(out.LDL).toBeUndefined();
    expect(out.VLDL).toBeUndefined();
  });

  it('BIL_I inválida cuando BD > BT', () => {
    const out = calcularDerivados({ BIL_T: 0.5, BIL_D: 0.8 });
    expect(out.BIL_I?.informe).toBe(RESULTADO_NO_CALCULABLE);
  });

  it('perfil férrico calcula TIBC, saturación y transferrina', () => {
    const out = calcularDerivados({ FERR: 100, UIBC: 250 });
    expect(out.CF?.numerico).toBe(350);
    expect(out.SAT_FE?.numerico).toBe(28.6);
    expect(out.TRANS?.numerico).toBe(280);
  });

  it('perfil férrico incompleto marca no calculable', () => {
    const out = calcularDerivados({ FERR: 100 });
    expect(out.CF?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.SAT_FE?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.TRANS?.informe).toBe(RESULTADO_NO_CALCULABLE);
  });

  it('clearance calcula (CREA_U × DIUR) / (CREATI × 1440)', () => {
    expect(calcClearanceCreatinina(1.0, 100, 1500)).toBe(104.2);
    const out = calcularDerivados({ CREATI: 1.0, CREA_U: 100, DIUR: 1500 });
    expect(out.CLEAR_CREA?.numerico).toBe(104.2);
    expect(out.CLEAR_CREA?.informe).toBe('104.2');
  });

  it('clearance incompleto o creatininemia 0 marca no calculable', () => {
    expect(calcClearanceCreatinina(0, 100, 1500)).toBeNull();
    expect(calcularDerivados({ CREATI: 1.0, CREA_U: 100 }).CLEAR_CREA?.informe).toBe(
      RESULTADO_NO_CALCULABLE
    );
    expect(
      calcularDerivados({ CREATI: 0, CREA_U: 100, DIUR: 1500 }).CLEAR_CREA?.informe
    ).toBe(RESULTADO_NO_CALCULABLE);
  });

  it('orina 24 hs: proteinuria / ionograma / microalbúmina / química', () => {
    expect(calcExcrecionMgDlA24h(80, 1500)).toBe(1200);
    expect(calcExcrecionPorLitroA24h(100, 1500)).toBe(150);
    const out = calcularDerivados({
      PROT_U_EQ: 80,
      NA_U: 100,
      K_U: 40,
      CL_U: 90,
      MICROALB: 20,
      CA_U: 10,
      CREA_U: 100,
      DIUR: 1500,
    });
    expect(out.PROT_U_24?.numerico).toBe(1200);
    expect(out.NA_U24?.numerico).toBe(150);
    expect(out.K_U24?.numerico).toBe(60);
    expect(out.CL_U24?.numerico).toBe(135);
    expect(out.MICROALB_24?.numerico).toBe(30);
    expect(out.CA_U24?.numerico).toBe(150);
    expect(out.CREA_U24?.numerico).toBe(1500);
  });

  it('orina 24 hs sin diuresis marca no calculable', () => {
    const out = calcularDerivados({ PROT_U_EQ: 80, NA_U: 100, MICROALB: 25 });
    expect(out.PROT_U_24?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.NA_U24?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(out.MICROALB_24?.informe).toBe(RESULTADO_NO_CALCULABLE);
  });

  it('RAC = (MICROALB / CREA_U) × 100', () => {
    expect(calcRac(30, 100)).toBe(30);
    const out = calcularDerivados({ MICROALB: 30, CREA_U: 100 });
    expect(out.RAC?.numerico).toBe(30);
    expect(out.RAC?.informe).toBe('30');
  });

  it('TFG CKD-EPI 2021: mujer 50 a Cr 1.0 → 69', () => {
    expect(calcTfgCkdEpi2021(1.0, 50, 'F')).toBe(69);
    const out = calcularDerivados({ CREATI: 1.0 }, { edadAnos: 50, sexo: 'F' });
    expect(out.TFG?.numerico).toBe(69);
    expect(out.TFG?.informe).toBe('69');
    expect(esCodigoCalculado('TFG')).toBe(true);
  });

  it('TFG sin demografía o menor de edad no calculable', () => {
    expect(calcularDerivados({ CREATI: 1.0 }).TFG?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(calcTfgCkdEpi2021(1.0, 12, 'M')).toBeNull();
    expect(calcTfgCkdEpi2021(1.0, 40, 'O')).toBeNull();
  });

  it('TFG acepta aliases de sexo (Masculino/Femenino)', () => {
    expect(calcTfgCkdEpi2021(1.0, 50, 'Femenino')).toBe(69);
    expect(calcTfgCkdEpi2021(1.0, 50, 'masculino')).toBe(
      calcTfgCkdEpi2021(1.0, 50, 'M')
    );
  });

  it('RAC incompleto o creatinuria cero no calculable', () => {
    expect(calcularDerivados({ MICROALB: 30 }).RAC?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(calcularDerivados({ MICROALB: 30, CREA_U: 0 }).RAC?.informe).toBe(
      RESULTADO_NO_CALCULABLE
    );
  });

  it('RAR = ALDOS / ARPLA', () => {
    expect(calcRar(20, 1)).toBe(20);
    const out = calcularDerivados({ ALDOS: 20, ARPLA: 1 });
    expect(out.RAR?.numerico).toBe(20);
    expect(out.RAR?.informe).toBe('20');
  });

  it('RAR incompleto o renina cero no calculable', () => {
    expect(calcularDerivados({ ALDOS: 20 }).RAR?.informe).toBe(RESULTADO_NO_CALCULABLE);
    expect(calcularDerivados({ ALDOS: 20, ARPLA: 0 }).RAR?.informe).toBe(
      RESULTADO_NO_CALCULABLE
    );
  });

  it('Zeisler CAIE: CA 7.3 + PROT 5.8 → 0.88 mmol/L', () => {
    expect(calcCaIonZeislerMgDl(7.3, 5.8)).toBe(3.53);
    expect(calcCaIonZeislerMmolL(7.3, 5.8)).toBe(0.88);
    const out = calcularDerivados({ CA: 7.3, PROT_T: 5.8 });
    expect(out.CAIE?.numerico).toBe(0.88);
    expect(out.CAIE?.informe).toBe('0.88');
    expect(esCodigoCalculado('CAIE')).toBe(false);
    expect(out.CA_ION).toBeUndefined();
  });

  it('Zeisler no emite CAIE si falta insumo', () => {
    expect(calcularDerivados({ CA: 7.3 }).CAIE).toBeUndefined();
    expect(calcularDerivados({ PROT_T: 5.8 }).CAIE).toBeUndefined();
  });

  it('absoluto de fórmula leucocitaria se etiqueta con abs./mm³', () => {
    expect(calcAbsolutoFormula(45, 9300)).toBe(4185);
    expect(formatAbsolutoMm3(4185)).toBe('abs. 4.185/mm³');
  });

  it('fórmula con absoluto pone el % pegado al porcentaje cargado', () => {
    expect(formatValorFormulaLeucoConAbsoluto('45', 4185)).toBe('45%  ·  abs. 4.185/mm³');
    expect(formatValorFormulaLeucoConAbsoluto('45%', 4185)).toBe('45%  ·  abs. 4.185/mm³');
  });
});
