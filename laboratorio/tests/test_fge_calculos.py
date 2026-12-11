"""Unit tests FGe: CKD-EPI 2021 + CKiD U25 (edad a extracción, talla, unidades)."""
from datetime import date
from decimal import Decimal

import pytest

from laboratorio.fge_calculos import (
    CODIGO_TFG,
    CODIGO_TFG_U25,
    ECUACION_CKD_EPI_2021,
    ECUACION_CKID_U25,
    RESULTADO_FGE_MENOR_1,
    RESULTADO_FGE_SIN_TALLA,
    RESULTADO_NO_CALCULABLE,
    calc_ckd_epi_2021,
    calc_ckid_u25,
    calcular_fge,
    categoria_kdigo_adulto,
    creatinina_a_mg_dl,
    edad_anos_a_fecha,
    kappa_ckid_u25,
    ofrece_ckid_complementario,
    requiere_talla_para_fge,
    talla_a_metros,
)


def test_edad_anos_a_fecha_aprox():
    edad = edad_anos_a_fecha(date(2010, 6, 15), date(2020, 6, 15))
    assert edad is not None
    assert Decimal("9.99") <= edad <= Decimal("10.01")


def test_creatinina_umol_a_mg_dl():
    # 88.4 µmol/L ≈ 1.0 mg/dL
    assert creatinina_a_mg_dl(Decimal("88.4"), unidad="µmol/L") == Decimal("1")
    assert creatinina_a_mg_dl(Decimal("0"), unidad="mg/dL") is None
    assert creatinina_a_mg_dl(Decimal("-1"), unidad="mg/dL") is None


def test_talla_cm_y_m():
    assert talla_a_metros(Decimal("145"), unidad="cm") == Decimal("1.450")
    assert talla_a_metros(Decimal("1.45"), unidad="m") == Decimal("1.450")
    assert talla_a_metros(Decimal("145")) == Decimal("1.450")  # >3 → cm
    assert talla_a_metros(Decimal("0.1"), unidad="m") is None
    assert talla_a_metros(Decimal("3.5"), unidad="m") is None


def test_requiere_talla_solo_pediatrico():
    assert requiere_talla_para_fge(Decimal("0.5")) is False
    assert requiere_talla_para_fge(Decimal("1")) is True
    assert requiere_talla_para_fge(Decimal("17.9")) is True
    assert requiere_talla_para_fge(Decimal("18")) is False
    assert ofrece_ckid_complementario(Decimal("18")) is True
    assert ofrece_ckid_complementario(Decimal("25")) is True
    assert ofrece_ckid_complementario(Decimal("26")) is False


def test_ckd_epi_mujer_50_cr_1():
    assert calc_ckd_epi_2021(Decimal("1.0"), 50, "F") == Decimal("69")


def test_ckd_epi_hombre_50_cr_1():
    assert calc_ckd_epi_2021(Decimal("1.0"), 50, "M") == Decimal("92")


def test_ckd_epi_menor_18_none():
    assert calc_ckd_epi_2021(Decimal("1.0"), 17, "F") is None


@pytest.mark.parametrize(
    "edad,sexo,ht,cr,esperado",
    [
        (1, "M", "0.75", "0.4", 67),
        (8, "F", "1.20", "0.6", 70),
        (12, "M", "1.50", "0.7", 84),
        (17, "F", "1.60", "0.8", 81),
        (20, "M", "1.75", "1.0", 89),
    ],
)
def test_ckid_u25_casos(edad, sexo, ht, cr, esperado):
    val = calc_ckid_u25(Decimal(cr), Decimal(edad), sexo, Decimal(ht))
    assert val == Decimal(esperado)
    assert kappa_ckid_u25(Decimal(edad), sexo) is not None


def test_menor_1_ano_no_calcula():
    out = calcular_fge(
        creatinina=Decimal("0.5"),
        fecha_nacimiento=date(2025, 6, 1),
        fecha_extraccion=date(2025, 12, 1),
        sexo="M",
        talla=Decimal("0.7"),
        unidad_talla="m",
    )
    assert CODIGO_TFG in out
    assert out[CODIGO_TFG].valor_numerico is None
    assert out[CODIGO_TFG].valor_texto == RESULTADO_FGE_MENOR_1
    assert CODIGO_TFG_U25 not in out


def test_pediatrico_sin_talla():
    out = calcular_fge(
        creatinina=Decimal("0.6"),
        fecha_nacimiento=date(2014, 1, 1),
        fecha_extraccion=date(2026, 1, 1),
        sexo="F",
    )
    assert out[CODIGO_TFG].valor_texto == RESULTADO_FGE_SIN_TALLA
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKID_U25
    assert out[CODIGO_TFG].meta["motivo"] == "talla requerida para CKiD U25"


def test_pediatrico_con_talla_ckid():
    out = calcular_fge(
        creatinina=Decimal("0.6"),
        fecha_nacimiento=date(2018, 1, 1),
        fecha_extraccion=date(2026, 1, 1),  # ~8 años
        sexo="F",
        talla=Decimal("120"),
        unidad_talla="cm",
    )
    assert out[CODIGO_TFG].valor_numerico == Decimal("70")
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKID_U25
    assert out[CODIGO_TFG].meta["talla_m"] == "1.200"
    assert CODIGO_TFG_U25 not in out


def test_adolescente_17_ckid():
    out = calcular_fge(
        creatinina=Decimal("0.8"),
        fecha_nacimiento=date(2009, 1, 1),
        fecha_extraccion=date(2026, 1, 1),  # ~17 años
        sexo="F",
        talla=Decimal("1.60"),
        unidad_talla="m",
    )
    assert out[CODIGO_TFG].valor_numerico == Decimal("81")
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKID_U25


def test_banda_18_25_ckd_epi_y_u25():
    out = calcular_fge(
        creatinina=Decimal("1.0"),
        fecha_nacimiento=date(2006, 1, 1),
        fecha_extraccion=date(2026, 1, 1),  # ~20 años
        sexo="M",
        talla=Decimal("175"),
        unidad_talla="cm",
    )
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKD_EPI_2021
    assert out[CODIGO_TFG].valor_numerico == calc_ckd_epi_2021(Decimal("1.0"), 20, "M")
    assert out[CODIGO_TFG].meta["kdigo_g"] in {"G1", "G2", "G3a", "G3b", "G4", "G5"}
    assert CODIGO_TFG_U25 in out
    assert out[CODIGO_TFG_U25].valor_numerico == Decimal("89")
    assert out[CODIGO_TFG_U25].ecuacion == ECUACION_CKID_U25


def test_banda_18_25_sin_talla_solo_epi():
    out = calcular_fge(
        creatinina=Decimal("0.8"),
        fecha_nacimiento=date(2008, 1, 1),
        fecha_extraccion=date(2026, 6, 1),  # ~18.4 años (días/365.25)
        sexo="F",
    )
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKD_EPI_2021
    assert out[CODIGO_TFG].valor_numerico == Decimal("109")
    assert CODIGO_TFG_U25 not in out


def test_adulto_26_solo_ckd_epi():
    out = calcular_fge(
        creatinina=Decimal("0.9"),
        fecha_nacimiento=date(2000, 1, 1),
        fecha_extraccion=date(2026, 1, 1),  # 26 años
        sexo="F",
        talla=Decimal("1.65"),
        unidad_talla="m",
    )
    assert out[CODIGO_TFG].valor_numerico == Decimal("90")
    assert out[CODIGO_TFG].ecuacion == ECUACION_CKD_EPI_2021
    assert CODIGO_TFG_U25 not in out


def test_adulto_mayor():
    out = calcular_fge(
        creatinina=Decimal("1.5"),
        fecha_nacimiento=date(1956, 1, 1),
        fecha_extraccion=date(2026, 1, 1),  # 70 años
        sexo="M",
    )
    assert out[CODIGO_TFG].valor_numerico == Decimal("50")
    assert out[CODIGO_TFG].meta["kdigo_g"] == "G3a"


def test_creatinina_umol_en_calcular_fge():
    out = calcular_fge(
        creatinina=Decimal("88.4"),
        unidad_creatinina="umol/L",
        fecha_nacimiento=date(1976, 1, 1),
        fecha_extraccion=date(2026, 1, 1),
        sexo="F",
    )
    assert out[CODIGO_TFG].valor_numerico == Decimal("69")


def test_sexo_incompleto():
    out = calcular_fge(
        creatinina=Decimal("1.0"),
        fecha_nacimiento=date(1980, 1, 1),
        fecha_extraccion=date(2026, 1, 1),
        sexo="",
    )
    assert out[CODIGO_TFG].valor_texto == RESULTADO_NO_CALCULABLE
    assert out[CODIGO_TFG].meta["motivo"]


def test_sin_creatinina_vacio():
    assert calcular_fge(
        creatinina=None,
        fecha_nacimiento=date(1980, 1, 1),
        fecha_extraccion=date(2026, 1, 1),
        sexo="M",
    ) == {}


def test_kdigo_categorias():
    assert categoria_kdigo_adulto(Decimal("95")) == "G1"
    assert categoria_kdigo_adulto(Decimal("75")) == "G2"
    assert categoria_kdigo_adulto(Decimal("50")) == "G3a"
    assert categoria_kdigo_adulto(Decimal("35")) == "G3b"
    assert categoria_kdigo_adulto(Decimal("20")) == "G4"
    assert categoria_kdigo_adulto(Decimal("10")) == "G5"
    assert categoria_kdigo_adulto(None) is None
