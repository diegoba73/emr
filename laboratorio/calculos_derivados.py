"""
Parametros clinicos derivados (informe / carga LIMS).

Perfil lipidico — se cargan COL_TOT, HDL, TG; el resto se calcula.
Hepatograma — BIL_I = BIL_T - BIL_D.
Hemograma — VCM, HCM, CHCM (y absolutos de formula leucocitaria).
Perfil ferrico — se cargan FERR, UIBC (, FERRIT); CF, SAT_FE y TRANS se calculan.
Clearance — se cargan CREATI, CREA_U, DIUR; CLEAR_CREA y CREA_U24 se calculan.
Orinas 24 hs — concentración + DIUR → excreción
(PROT_U_24, NA/K/CL_U24, MICROALB_24, CA/MG/P/AU/UREA_U24, CREA_U24).
RAC — se cargan MICROALB + CREA_U; RAC (mg/g) = (MICROALB / CREA_U) × 100.
RAR — se cargan ALDOS + ARPLA; RAR = aldosterona ÷ actividad de renina.
TFG — CREATI + edad/sexo del paciente; CKD-EPI 2021 (creatinina, sin raza).
Calcio iónico estimado (CAIE) — Zeisler desde CA + PROT_T (mg/dL → mmol/L).
CA_ION (K-ión / medido) no usa insumos Zeisler; con EAB viene del equipo.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable

from laboratorio.entrada_resultados import quantize_valor_numerico

TG_MAX_FRIEDEWALD = Decimal("400")
RESULTADO_NO_CALCULABLE = "No calculable con estos datos"
MINUTOS_24H = Decimal("1440")
# Factor clínico mg/dL → mmol/L para calcio iónico estimado.
FACTOR_CA_MG_DL_A_MMOL_L = Decimal("4.008")
# CKD-EPI 2021 creatinine (Inker et al.): adultos ≥18 años.
CKD_EPI_2021_EDAD_MIN = 18
# Aliases frecuentes (import / UI) → M/F. «O»/otro no aplican a CKD-EPI.
_SEXO_CKD_EPI_ALIASES: dict[str, str] = {
    "M": "M",
    "F": "F",
    "MASCULINO": "M",
    "FEMENINO": "F",
    "MALE": "M",
    "FEMALE": "F",
    "HOMBRE": "M",
    "MUJER": "F",
    "H": "M",  # a veces «Hombre»
    "1": "M",
    "2": "F",
}
CODIGOS_LIPIDO_MEDIDOS = frozenset({"COL_TOT", "HDL", "TG"})
CODIGOS_LIPIDO_CALCULADOS = frozenset(
    {"LDL", "VLDL", "COL_NO_LDL", "COL_RESID", "RATIO_CT_HDL"}
)
CODIGOS_HEPAT_CALCULADOS = frozenset({"BIL_I"})
CODIGOS_HEMO_INDICES = frozenset({"VCM", "HCM", "CHCM"})
# TIBC = FERR + UIBC; saturación = FERR/TIBC×100; transferrina ≈ TIBC×0.8
CODIGOS_FERRICO_CALCULADOS = frozenset({"CF", "SAT_FE", "TRANS"})
CODIGOS_CLEARANCE_CALCULADOS = frozenset({"CLEAR_CREA"})
# Conc. mg/dL (o mEq/L / mg/L) + DIUR → excreción /24 hs.
CODIGOS_ORINA_24H_CALCULADOS = frozenset(
    {
        "PROT_U_24",
        "NA_U24",
        "K_U24",
        "CL_U24",
        "MICROALB_24",
        "CA_U24",
        "MG_U24",
        "P_U24",
        "AU_U24",
        "UREA_U24",
        "CREA_U24",
    }
)
# Medido (mg/dL) → calculado (mg/24 hs): conc × DIUR / 100.
EXCRECION_MG_DL_A_24H: tuple[tuple[str, str], ...] = (
    ("PROT_U_EQ", "PROT_U_24"),
    ("CA_U", "CA_U24"),
    ("MG_U", "MG_U24"),
    ("P_U", "P_U24"),
    ("AU_U", "AU_U24"),
    ("UREA_U", "UREA_U24"),
    ("CREA_U", "CREA_U24"),
)
# Medido (por L / mEq/L) → calculado (/24 hs): conc × DIUR / 1000.
EXCRECION_POR_LITRO_A_24H: tuple[tuple[str, str, int], ...] = (
    ("NA_U", "NA_U24", 0),
    ("K_U", "K_U24", 0),
    ("CL_U", "CL_U24", 0),
    ("MICROALB", "MICROALB_24", 1),
)
CODIGOS_RAC_CALCULADOS = frozenset({"RAC"})
CODIGOS_RAR_CALCULADOS = frozenset({"RAR"})
CODIGOS_TFG_CALCULADOS = frozenset({"TFG"})
# Estimable Zeisler (CAIE). CA_ION medido no es overrideable por fórmula.
CODIGOS_OVERRIDEABLES_ESTIMADOS = frozenset({"CAIE"})
# Pedido suelto de CAIE → incluir CA + PROT_T para Zeisler.
# No aplica si la orden trae EAB (el iónico de equipo es CA_ION).
INSUMOS_POR_CODIGO_OVERRIDEABLE: dict[str, tuple[str, ...]] = {
    "CAIE": ("CA", "PROT_T"),
}
PANELES_SIN_INSUMOS_CA_ION = frozenset(
    {"PAN_EAB_ART", "PAN_EAB_VEN", "PAN_EAB_Q_ART", "PAN_EAB_Q_VEN"}
)
CODIGOS_CALCULADOS = (
    CODIGOS_LIPIDO_CALCULADOS
    | CODIGOS_HEPAT_CALCULADOS
    | CODIGOS_FERRICO_CALCULADOS
    | CODIGOS_CLEARANCE_CALCULADOS
    | CODIGOS_ORINA_24H_CALCULADOS
    | CODIGOS_RAC_CALCULADOS
    | CODIGOS_RAR_CALCULADOS
    | CODIGOS_TFG_CALCULADOS
)
# Pedido suelto del calculado → asegurar insumos medidos.
# Misma relación en informe: el calculado no se informa sin sus medidos en la orden.
INSUMOS_POR_CODIGO_CALCULADO: dict[str, tuple[str, ...]] = {
    # Clearance (mg/dL suero/orina + diuresis)
    "CLEAR_CREA": ("CREATI", "CREA_U", "DIUR"),
    # RAC (mg/g)
    "RAC": ("MICROALB", "CREA_U"),
    # RAR (relación aldosterona / actividad de renina)
    "RAR": ("ALDOS", "ARPLA"),
    # TFG / eGFR (CKD-EPI 2021); demografía desde ficha paciente
    "TFG": ("CREATI",),
    # Orinas 24 hs
    "MICROALB_24": ("MICROALB", "DIUR"),
    "PROT_U_24": ("PROT_U_EQ", "DIUR"),
    "NA_U24": ("NA_U", "DIUR"),
    "K_U24": ("K_U", "DIUR"),
    "CL_U24": ("CL_U", "DIUR"),
    "CA_U24": ("CA_U", "DIUR"),
    "MG_U24": ("MG_U", "DIUR"),
    "P_U24": ("P_U", "DIUR"),
    "AU_U24": ("AU_U", "DIUR"),
    "UREA_U24": ("UREA_U", "DIUR"),
    "CREA_U24": ("CREA_U", "DIUR"),
    # Perfil lipídico
    "LDL": ("COL_TOT", "HDL", "TG"),
    "VLDL": ("TG",),
    "COL_NO_LDL": ("COL_TOT", "HDL"),
    "COL_RESID": ("COL_TOT", "HDL", "TG"),
    "RATIO_CT_HDL": ("COL_TOT", "HDL"),
    # Hepatograma
    "BIL_I": ("BIL_T", "BIL_D"),
    # Perfil férrico
    "CF": ("FERR", "UIBC"),
    "SAT_FE": ("FERR", "UIBC"),
    "TRANS": ("FERR", "UIBC"),
}
FORMULA_LEUCO_CODIGOS = frozenset(
    {"NEUT_CAY", "NEUT_SEG", "EOS", "BAS", "LINF", "MONO"}
)
# Factor habitual: transferrina (mg/dL) ≈ TIBC (µg/dL) × 0.8
FACTOR_TRANS_DESDE_TIBC = Decimal("0.8")


def _dec(value: Any) -> Decimal | None:
    """Parsea número; acepta ``<0.1`` / ``>20`` usando el límite como valor de trabajo."""
    if value is None or value == "":
        return None
    from laboratorio.valor_operador import numero_para_calculo

    num = numero_para_calculo(value)
    if num is not None:
        return num
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _q(value: Decimal, places: int) -> Decimal:
    quant = Decimal(1).scaleb(-places)
    return value.quantize(quant, rounding=ROUND_HALF_UP)


def _fmt(value: Decimal, places: int) -> str:
    q = _q(value, places)
    if places == 0:
        return str(int(q))
    text = f"{q:.{places}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def calc_vldl(tg: Decimal) -> Decimal:
    return _q(tg / Decimal(5), 0)


def calc_ldl_friedewald(col_tot: Decimal, hdl: Decimal, tg: Decimal) -> Decimal | None:
    if tg >= TG_MAX_FRIEDEWALD:
        return None
    return _q(col_tot - hdl - (tg / Decimal(5)), 0)


def calc_col_no_hdl(col_tot: Decimal, hdl: Decimal) -> Decimal:
    return _q(col_tot - hdl, 0)


def calc_col_residual(col_tot: Decimal, hdl: Decimal, ldl: Decimal) -> Decimal:
    return _q(col_tot - hdl - ldl, 0)


def calc_ratio_ct_hdl(col_tot: Decimal, hdl: Decimal) -> Decimal | None:
    if hdl <= 0:
        return None
    return _q(col_tot / hdl, 2)


def calc_bil_indirecta(bil_t: Decimal, bil_d: Decimal) -> Decimal | None:
    if bil_t < bil_d:
        return None
    return _q(bil_t - bil_d, 2)


def calc_vcm(hto: Decimal, hematies: Decimal) -> Decimal | None:
    if hematies <= 0:
        return None
    return _q((hto / hematies) * Decimal(10), 2)


def calc_hcm(hgb: Decimal, hematies: Decimal) -> Decimal | None:
    if hematies <= 0:
        return None
    return _q((hgb / hematies) * Decimal(10), 2)


def calc_chcm(hgb: Decimal, hto: Decimal) -> Decimal | None:
    if hto <= 0:
        return None
    return _q((hgb / hto) * Decimal(100), 2)


def calc_absoluto_formula(pct: Decimal, leucos: Decimal) -> int | None:
    if leucos < 0 or pct < 0:
        return None
    return int(_q(pct * leucos / Decimal(100), 0))


def calc_tibc(ferremia: Decimal, uibc: Decimal) -> Decimal:
    """Capacidad total de fijación (µg/dL) = ferremia + UIBC."""
    return _q(ferremia + uibc, 0)


def calc_sat_transferrina(ferremia: Decimal, tibc: Decimal) -> Decimal | None:
    """% saturación = (ferremia / TIBC) × 100."""
    if tibc <= 0:
        return None
    return _q((ferremia / tibc) * Decimal(100), 1)


def calc_transferrina_desde_tibc(tibc: Decimal) -> Decimal:
    """Transferrina (mg/dL) ≈ TIBC (µg/dL) × 0.8."""
    return _q(tibc * FACTOR_TRANS_DESDE_TIBC, 0)


def calc_clearance_creatinina(
    creati: Decimal, crea_u: Decimal, diur: Decimal
) -> Decimal | None:
    """Clearance (mL/min) = (creatinuria × diuresis) / (creatininemia × 1440)."""
    if creati <= 0:
        return None
    return _q((crea_u * diur) / (creati * MINUTOS_24H), 1)


def calc_excrecion_mg_dl_a_24h(conc_mg_dl: Decimal, diur_ml: Decimal) -> Decimal | None:
    """mg/24 hs = concentración (mg/dL) × diuresis (mL) / 100."""
    if diur_ml <= 0:
        return None
    return _q((conc_mg_dl * diur_ml) / Decimal(100), 0)


def calc_excrecion_por_litro_a_24h(
    conc_por_l: Decimal, diur_ml: Decimal, *, places: int = 0
) -> Decimal | None:
    """Unidad/24 hs = concentración (por L) × diuresis (mL) / 1000."""
    if diur_ml <= 0:
        return None
    return _q((conc_por_l * diur_ml) / Decimal(1000), places)


def calc_rac(microalb_mg_l: Decimal, crea_u_mg_dl: Decimal) -> Decimal | None:
    """RAC (mg/g) = (microalbuminuria mg/L ÷ creatinuria mg/dL) × 100."""
    if crea_u_mg_dl <= 0:
        return None
    return _q((microalb_mg_l / crea_u_mg_dl) * Decimal(100), 1)


def calc_rar(aldosterona: Decimal, actividad_renina: Decimal) -> Decimal | None:
    """RAR = aldosterona ÷ actividad de renina plasmática (PRA)."""
    if actividad_renina <= 0:
        return None
    return _q(aldosterona / actividad_renina, 1)


def normalizar_sexo_ckd_epi(sexo: str | None) -> str | None:
    """Devuelve ``M``/``F`` o ``None`` si CKD-EPI no aplica (vacío, O, desconocido)."""
    raw = (sexo or "").strip().upper()
    if not raw:
        return None
    if raw in _SEXO_CKD_EPI_ALIASES:
        return _SEXO_CKD_EPI_ALIASES[raw]
    if raw.startswith("MASC") or raw.startswith("MALE") or raw.startswith("HOMB"):
        return "M"
    if raw.startswith("FEM") or raw.startswith("MUJ"):
        return "F"
    return None


def edad_anos_para_tfg(edad_anos: Any) -> int | None:
    """Coerce edad a int ≥0; ``None`` si no usable."""
    if edad_anos is None or edad_anos == "":
        return None
    try:
        n = int(edad_anos)
    except (TypeError, ValueError):
        try:
            n = int(Decimal(str(edad_anos)))
        except Exception:
            return None
    if n < 0:
        return None
    return n


def motivo_tfg_no_calculable(
    creati_mg_dl: Decimal | None,
    edad_anos: Any,
    sexo: str | None,
) -> str | None:
    """
    Texto corto de por qué TFG no se puede calcular, o ``None`` si sí se puede.
    No reemplaza ``RESULTADO_NO_CALCULABLE`` persistido; sirve para UI/diagnóstico.
    """
    if creati_mg_dl is None:
        return "Falta creatininemia (CREATI)"
    if creati_mg_dl <= 0:
        return "Creatininemia debe ser > 0"
    edad = edad_anos_para_tfg(edad_anos)
    if edad is None:
        return "Falta fecha de nacimiento en la ficha del paciente"
    if edad < CKD_EPI_2021_EDAD_MIN:
        return f"CKD-EPI solo aplica desde {CKD_EPI_2021_EDAD_MIN} años (edad {edad})"
    if normalizar_sexo_ckd_epi(sexo) is None:
        sexo_txt = (sexo or "").strip()
        if not sexo_txt:
            return "Falta sexo M/F en la ficha del paciente"
        if sexo_txt.upper() in ("O", "OTRO", "OTHER"):
            return "Sexo «Otro» no aplica a CKD-EPI (se requiere M o F)"
        return "Sexo de ficha no usable para CKD-EPI (se requiere M o F)"
    return None


def calc_tfg_ckd_epi_2021(
    creati_mg_dl: Decimal, edad_anos: int, sexo: str
) -> Decimal | None:
    """
    eGFR CKD-EPI 2021 (creatinina, sin factor de raza), mL/min/1.73 m².

    Solo adultos (≥18). Sexo ``M``/``F`` (y aliases); otros → no calculable.
    """
    sexo_n = normalizar_sexo_ckd_epi(sexo)
    if sexo_n is None:
        return None
    edad = edad_anos_para_tfg(edad_anos)
    if edad is None or edad < CKD_EPI_2021_EDAD_MIN:
        return None
    if creati_mg_dl <= 0:
        return None

    if sexo_n == "F":
        kappa = Decimal("0.7")
        alpha = Decimal("-0.241")
        sex_factor = Decimal("1.012")
    else:
        kappa = Decimal("0.9")
        alpha = Decimal("-0.302")
        sex_factor = Decimal("1")

    ratio = creati_mg_dl / kappa
    one = Decimal("1")
    min_term = min(ratio, one) ** alpha
    max_term = max(ratio, one) ** Decimal("-1.200")
    age_term = Decimal("0.9938") ** int(edad)
    egfr = Decimal("142") * min_term * max_term * age_term * sex_factor
    return _q(egfr, 0)


def calc_ca_ion_zeisler_mg_dl(ca_mg_dl: Decimal, prot_g_dl: Decimal) -> Decimal | None:
    """Ca iónico estimado (mg/dL) por Zeisler desde calcio total y proteínas."""
    denom = prot_g_dl + Decimal("6.5")
    if denom <= 0:
        return None
    num = Decimal("6.25") * ca_mg_dl - Decimal("0.375") * prot_g_dl
    return _q(num / denom, 2)


def calc_ca_ion_zeisler_mmol_l(ca_mg_dl: Decimal, prot_g_dl: Decimal) -> Decimal | None:
    """Ca iónico estimado en mmol/L (Zeisler mg/dL ÷ 4.008)."""
    mg = calc_ca_ion_zeisler_mg_dl(ca_mg_dl, prot_g_dl)
    if mg is None:
        return None
    return _q(mg / FACTOR_CA_MG_DL_A_MMOL_L, 2)


def format_absoluto_mm3(n: int) -> str:
    """Recuento absoluto de fórmula leucocitaria (junto al %): p. ej. «abs. 4.185/mm³»."""
    num = f"{n:,}".replace(",", ".")
    return f"abs. {num}/mm³"


def format_valor_formula_leuco_con_absoluto(pct_texto: str, absoluto: int) -> str:
    """Valor de fórmula para informe: «45%  ·  abs. 4.185/mm³» (% pegado al porcentaje)."""
    base = (pct_texto or "").strip()
    if not base:
        return format_absoluto_mm3(absoluto)
    con_pct = f"{base[:-1].rstrip()}%" if base.endswith("%") else f"{base}%"
    return f"{con_pct}  ·  {format_absoluto_mm3(absoluto)}"


def calcular_derivados(
    valores: dict[str, Decimal | None],
    *,
    edad_anos: int | None = None,
    sexo: str | None = None,
) -> dict[str, tuple[Decimal | None, str]]:
    out: dict[str, tuple[Decimal | None, str]] = {}

    col = _dec(valores.get("COL_TOT"))
    hdl = _dec(valores.get("HDL"))
    tg = _dec(valores.get("TG"))
    if col is not None and hdl is not None:
        no_hdl = calc_col_no_hdl(col, hdl)
        out["COL_NO_LDL"] = (quantize_valor_numerico(no_hdl), _fmt(no_hdl, 0))
        ratio = calc_ratio_ct_hdl(col, hdl)
        if ratio is not None:
            out["RATIO_CT_HDL"] = (quantize_valor_numerico(ratio), _fmt(ratio, 2))
        if tg is not None:
            vldl = calc_vldl(tg)
            out["VLDL"] = (quantize_valor_numerico(vldl), _fmt(vldl, 0))
            ldl = calc_ldl_friedewald(col, hdl, tg)
            if ldl is not None:
                out["LDL"] = (quantize_valor_numerico(ldl), _fmt(ldl, 0))
                resid = calc_col_residual(col, hdl, ldl)
                out["COL_RESID"] = (quantize_valor_numerico(resid), _fmt(resid, 0))
            else:
                # TG ≥ 400: Friedewald no aplicable — no dejar valor anterior.
                out["LDL"] = (None, RESULTADO_NO_CALCULABLE)
                out["COL_RESID"] = (None, RESULTADO_NO_CALCULABLE)
        else:
            # Falta TG: no inventar VLDL/LDL/residual.
            out["VLDL"] = (None, RESULTADO_NO_CALCULABLE)
            out["LDL"] = (None, RESULTADO_NO_CALCULABLE)
            out["COL_RESID"] = (None, RESULTADO_NO_CALCULABLE)

    bil_t = _dec(valores.get("BIL_T"))
    bil_d = _dec(valores.get("BIL_D"))
    if bil_t is not None and bil_d is not None:
        bil_i = calc_bil_indirecta(bil_t, bil_d)
        if bil_i is not None:
            out["BIL_I"] = (quantize_valor_numerico(bil_i), _fmt(bil_i, 2))
        else:
            out["BIL_I"] = (None, RESULTADO_NO_CALCULABLE)

    hgb = _dec(valores.get("HGB"))
    hto = _dec(valores.get("HTO"))
    rbc = _dec(valores.get("HEMATIES"))
    if hto is not None and rbc is not None:
        vcm = calc_vcm(hto, rbc)
        if vcm is not None:
            out["VCM"] = (quantize_valor_numerico(vcm), _fmt(vcm, 2))
    if hgb is not None and rbc is not None:
        hcm = calc_hcm(hgb, rbc)
        if hcm is not None:
            out["HCM"] = (quantize_valor_numerico(hcm), _fmt(hcm, 2))
    if hgb is not None and hto is not None:
        chcm = calc_chcm(hgb, hto)
        if chcm is not None:
            out["CHCM"] = (quantize_valor_numerico(chcm), _fmt(chcm, 2))

    ferr = _dec(valores.get("FERR"))
    uibc = _dec(valores.get("UIBC"))
    if ferr is not None and uibc is not None:
        tibc = calc_tibc(ferr, uibc)
        out["CF"] = (quantize_valor_numerico(tibc), _fmt(tibc, 0))
        sat = calc_sat_transferrina(ferr, tibc)
        if sat is not None:
            out["SAT_FE"] = (quantize_valor_numerico(sat), _fmt(sat, 1))
        else:
            out["SAT_FE"] = (None, RESULTADO_NO_CALCULABLE)
        trans = calc_transferrina_desde_tibc(tibc)
        out["TRANS"] = (quantize_valor_numerico(trans), _fmt(trans, 0))
    elif ferr is not None or uibc is not None:
        # Falta uno de los dos medidos: no inventar derivados férricos.
        out["CF"] = (None, RESULTADO_NO_CALCULABLE)
        out["SAT_FE"] = (None, RESULTADO_NO_CALCULABLE)
        out["TRANS"] = (None, RESULTADO_NO_CALCULABLE)

    creati = _dec(valores.get("CREATI"))
    crea_u = _dec(valores.get("CREA_U"))
    diur = _dec(valores.get("DIUR"))
    if creati is not None and crea_u is not None and diur is not None:
        clear = calc_clearance_creatinina(creati, crea_u, diur)
        if clear is not None:
            out["CLEAR_CREA"] = (quantize_valor_numerico(clear), _fmt(clear, 1))
        else:
            out["CLEAR_CREA"] = (None, RESULTADO_NO_CALCULABLE)
    elif creati is not None or crea_u is not None:
        # Falta alguno de los medidos de clearance (sin contar DIUR solo).
        out["CLEAR_CREA"] = (None, RESULTADO_NO_CALCULABLE)

    for medido, calculado in EXCRECION_MG_DL_A_24H:
        conc = _dec(valores.get(medido))
        if conc is not None and diur is not None:
            exc = calc_excrecion_mg_dl_a_24h(conc, diur)
            if exc is not None:
                out[calculado] = (quantize_valor_numerico(exc), _fmt(exc, 0))
            else:
                out[calculado] = (None, RESULTADO_NO_CALCULABLE)
        elif conc is not None:
            out[calculado] = (None, RESULTADO_NO_CALCULABLE)

    for medido, calculado, places in EXCRECION_POR_LITRO_A_24H:
        conc = _dec(valores.get(medido))
        if conc is not None and diur is not None:
            exc = calc_excrecion_por_litro_a_24h(conc, diur, places=places)
            if exc is not None:
                out[calculado] = (quantize_valor_numerico(exc), _fmt(exc, places))
            else:
                out[calculado] = (None, RESULTADO_NO_CALCULABLE)
        elif conc is not None:
            out[calculado] = (None, RESULTADO_NO_CALCULABLE)

    microalb = _dec(valores.get("MICROALB"))
    # RAC usa MICROALB + CREA_U (crea_u ya leído arriba para clearance).
    if microalb is not None and crea_u is not None:
        rac = calc_rac(microalb, crea_u)
        if rac is not None:
            out["RAC"] = (quantize_valor_numerico(rac), _fmt(rac, 1))
        else:
            out["RAC"] = (None, RESULTADO_NO_CALCULABLE)
    elif microalb is not None or crea_u is not None:
        # aplicar_* solo escribe si la orden tiene fila RAC.
        out["RAC"] = (None, RESULTADO_NO_CALCULABLE)

    aldos = _dec(valores.get("ALDOS"))
    arpla = _dec(valores.get("ARPLA"))
    if aldos is not None and arpla is not None:
        rar = calc_rar(aldos, arpla)
        if rar is not None:
            out["RAR"] = (quantize_valor_numerico(rar), _fmt(rar, 1))
        else:
            out["RAR"] = (None, RESULTADO_NO_CALCULABLE)
    elif aldos is not None or arpla is not None:
        out["RAR"] = (None, RESULTADO_NO_CALCULABLE)

    # TFG: creatininemia + demografía (edad/sexo) del paciente.
    if creati is not None:
        edad = edad_anos_para_tfg(edad_anos)
        tfg = (
            calc_tfg_ckd_epi_2021(creati, edad, sexo) if edad is not None else None
        )
        if tfg is not None:
            out["TFG"] = (quantize_valor_numerico(tfg), _fmt(tfg, 0))
        else:
            out["TFG"] = (None, RESULTADO_NO_CALCULABLE)

    ca = _dec(valores.get("CA"))
    prot_t = _dec(valores.get("PROT_T"))
    if ca is not None and prot_t is not None:
        ca_ion = calc_ca_ion_zeisler_mmol_l(ca, prot_t)
        if ca_ion is not None:
            out["CAIE"] = (quantize_valor_numerico(ca_ion), _fmt(ca_ion, 2))
        else:
            out["CAIE"] = (None, RESULTADO_NO_CALCULABLE)

    return out


def es_codigo_calculado(codigo: str | None) -> bool:
    return (codigo or "").strip().upper() in CODIGOS_CALCULADOS


def codigos_insumos_de_calculados(codigos: Iterable[str]) -> list[str]:
    """Insumos medidos faltantes en ``codigos`` requeridos por calculados presentes."""
    presentes = {(c or "").strip().upper() for c in codigos if c}
    faltan: list[str] = []
    vistos: set[str] = set()
    for calc in presentes:
        for insumo in INSUMOS_POR_CODIGO_CALCULADO.get(calc, ()):
            code = (insumo or "").strip().upper()
            if not code or code in presentes or code in vistos:
                continue
            vistos.add(code)
            faltan.append(code)
    return faltan


def codigos_insumos_de_overrideables(
    codigos: Iterable[str],
    *,
    paneles: Iterable[str] | None = None,
) -> list[str]:
    """Insumos de estimables editables (p. ej. CAIE → CA + PROT_T).

    Con panel EAB no se piden: el iónico medido (CA_ION) lo da el equipo.
    """
    presentes = {(c or "").strip().upper() for c in codigos if c}
    paneles_norm = {(p or "").strip().upper() for p in (paneles or []) if p}
    if paneles_norm & PANELES_SIN_INSUMOS_CA_ION:
        return []
    faltan: list[str] = []
    vistos: set[str] = set()
    for codigo in presentes:
        for insumo in INSUMOS_POR_CODIGO_OVERRIDEABLE.get(codigo, ()):
            code = (insumo or "").strip().upper()
            if not code or code in presentes or code in vistos:
                continue
            vistos.add(code)
            faltan.append(code)
    return faltan


def recalcular_derivados_ordenes_abiertas_paciente(
    paciente,
    *,
    actor=None,
    view: str = "paciente_demografia",
) -> int:
    """
    Recalcula parámetros derivados (p. ej. TFG) en órdenes abiertas del paciente.

    Útil cuando se completa/corrige sexo o fecha de nacimiento en la ficha y el
    TFG había quedado en «No calculable…». No toca órdenes FINALIZADO/CANCELADO
    ni resultados ya validados (misma guarda que ``aplicar_calculos_derivados_solicitud``).
    """
    from laboratorio.models import SolicitudExamen

    if paciente is None or getattr(paciente, "pk", None) is None:
        return 0
    estados_abiertos = ("EN_PROCESO", "INFORMADO_PARCIAL", "LISTO_PARA_VALIDAR")
    sols = (
        SolicitudExamen.objects.filter(paciente_id=paciente.pk, estado__in=estados_abiertos)
        .filter(resultados__tipo_examen__codigo="TFG")
        .distinct()
        .only("id", "paciente_id", "estado", "numero")
    )
    total = 0
    for sol in sols:
        total += aplicar_calculos_derivados_solicitud(
            sol, solo_calculados=True, actor=actor, view=view
        )
    return total


def aplicar_calculos_derivados_solicitud(
    solicitud, *, solo_calculados: bool = True, actor=None, view: str = "calculos_derivados"
) -> int:
    from auditoria.audit_service import log_update
    from auditoria.snapshot import safe_model_snapshot
    from laboratorio.models import ResultadoExamen
    from laboratorio.resultados_clinicos import aplicar_carga_estructurada

    rows = list(
        ResultadoExamen.objects.select_related("tipo_examen").filter(solicitud=solicitud)
    )
    if not rows:
        return 0

    by_codigo: dict[str, Any] = {}
    valores: dict[str, Decimal | None] = {}
    for res in rows:
        codigo = (getattr(res.tipo_examen, "codigo", None) or "").strip().upper()
        if not codigo:
            continue
        by_codigo[codigo] = res
        num = _dec(res.valor_numerico)
        if num is None:
            num = _dec(res.valor_obtenido)
        valores[codigo] = num

    # Releer ficha: evita demografía stale en cache FK tras refresh_from_db.
    paciente_id = getattr(solicitud, "paciente_id", None)
    paciente = None
    if paciente_id is not None:
        from pacientes.models import Paciente

        paciente = Paciente.objects.filter(pk=paciente_id).first()
    edad_anos = getattr(paciente, "edad", None) if paciente is not None else None
    sexo = getattr(paciente, "sexo", None) if paciente is not None else None
    derivados_all = calcular_derivados(valores, edad_anos=edad_anos, sexo=sexo)
    if solo_calculados:
        derivados = {k: v for k, v in derivados_all.items() if k in CODIGOS_CALCULADOS}
    else:
        derivados = dict(derivados_all)

    # CAIE: Zeisler. Solo rellenar si vacío o si el valor actual coincide con el estimado.
    if "CAIE" in derivados_all and "CAIE" in by_codigo:
        res_ca = by_codigo["CAIE"]
        num_est, texto_est = derivados_all["CAIE"]
        if not (res_ca.validado_por_id or res_ca.fecha_validacion):
            actual_txt = (res_ca.valor_obtenido or "").strip()
            actual_num = _dec(res_ca.valor_numerico)
            if actual_num is None:
                actual_num = _dec(res_ca.valor_obtenido)
            vacio = actual_num is None and not actual_txt
            mismo_estimado = False
            if num_est is not None and actual_num is not None:
                mismo_estimado = _q(actual_num, 2) == _q(num_est, 2)
            elif texto_est and actual_txt == texto_est:
                mismo_estimado = True
            if vacio or mismo_estimado:
                derivados["CAIE"] = (num_est, texto_est)

    actualizados = 0
    for codigo, (num, texto) in derivados.items():
        res = by_codigo.get(codigo)
        if res is None:
            continue
        if res.validado_por_id or res.fecha_validacion:
            continue
        before = safe_model_snapshot(res)
        item = {"valor": texto, "valor_obtenido": texto, "valor_numerico": num}
        aplicar_carga_estructurada(res, res.tipo_examen, item)
        res.save()
        log_update(
            actor=actor, entity=res, before=before, module="laboratorio",
            metadata={"accion": "recalcular_resultado", "view": view,
                      "solicitud_id": solicitud.pk, "tipo_examen_id": res.tipo_examen_id,
                      "calculable": num is not None},
        )
        actualizados += 1
    return actualizados
