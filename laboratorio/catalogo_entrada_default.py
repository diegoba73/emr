"""
Defaults de modo de entrada de resultados por código de examen (seed / migración).

Usado al cargar el catálogo de solicitud en papel y al migrar exámenes existentes.
"""
from __future__ import annotations

from decimal import Decimal

# modo_entrada, ticket_decimales, multiplicador_clinico, formato_informe_entrada
EntradaDefault = tuple[str, int, str, str]

ENTRADA_DEFAULTS_POR_CODIGO: dict[str, EntradaDefault] = {
    "LEUCO": ("TICKET_ENTERO", 1, "1000", "absolute_int"),
    "PLAQ": ("TICKET_ENTERO", 0, "1000", "absolute_int"),
    "HEMATIES": ("TICKET_ENTERO", 2, "1", "absolute_millions"),
    "HGB": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "HTO": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "VCM": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "HCM": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "CHCM": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "RDW": ("TICKET_ENTERO", 1, "1", "decimal1"),
    "NEUT_CAY": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    "NEUT_SEG": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    "EOS": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    "BAS": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    "LINF": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    "MONO": ("FORMULA_PORCENTAJE", 0, "1", "integer"),
    # Perfil lipídico / hepatograma: solo se tipan CT, HDL, TG / BIL_T, BIL_D
    "LDL": ("CALCULADO", 0, "1", ""),
    "VLDL": ("CALCULADO", 0, "1", ""),
    "COL_NO_LDL": ("CALCULADO", 0, "1", ""),
    "COL_RESID": ("CALCULADO", 0, "1", ""),
    "RATIO_CT_HDL": ("CALCULADO", 0, "1", ""),
    "BIL_I": ("CALCULADO", 0, "1", ""),
    # Perfil férrico: medidos FERR/UIBC(/FERRIT); CF=TIBC, SAT_FE y TRANS calculados
    "CF": ("CALCULADO", 0, "1", ""),
    "SAT_FE": ("CALCULADO", 0, "1", ""),
    "TRANS": ("CALCULADO", 0, "1", ""),
    # Clearance: medidos CREATI/CREA_U/DIUR; CLEAR_CREA calculado (mL/min, 1 decimal)
    "CLEAR_CREA": ("CALCULADO", 1, "1", ""),
    # Orinas 24 hs: concentración + DIUR → excreción
    "PROT_U_24": ("CALCULADO", 0, "1", ""),
    "NA_U24": ("CALCULADO", 0, "1", ""),
    "K_U24": ("CALCULADO", 0, "1", ""),
    "CL_U24": ("CALCULADO", 0, "1", ""),
    "MICROALB_24": ("CALCULADO", 1, "1", ""),
    "CA_U24": ("CALCULADO", 0, "1", ""),
    "MG_U24": ("CALCULADO", 0, "1", ""),
    "P_U24": ("CALCULADO", 0, "1", ""),
    "AU_U24": ("CALCULADO", 0, "1", ""),
    "UREA_U24": ("CALCULADO", 0, "1", ""),
    "CREA_U24": ("CALCULADO", 0, "1", ""),
    # RAC: medidos MICROALB + CREA_U; RAC = (MICROALB / CREA_U) × 100 (mg/g, 1 decimal)
    "RAC": ("CALCULADO", 1, "1", ""),
    # RAR: medidos ALDOS + ARPLA; RAR = ALDOS / ARPLA (1 decimal)
    "RAR": ("CALCULADO", 1, "1", ""),
    # TFG: FGe principal (CKD-EPI 2021 o CKiD U25); mL/min/1.73 m², 0 decimales
    "TFG": ("CALCULADO", 0, "1", ""),
    # TFG_U25: complementario 18–25 años (CKiD U25) si hay talla
    "TFG_U25": ("CALCULADO", 0, "1", ""),
}


def entrada_defaults_dict(codigo: str) -> dict:
    row = ENTRADA_DEFAULTS_POR_CODIGO.get((codigo or "").strip().upper())
    if not row:
        return {}
    modo, dec, mult, fmt = row
    return {
        "modo_entrada": modo,
        "ticket_decimales": dec,
        "multiplicador_clinico": Decimal(mult),
        "formato_informe_entrada": fmt,
    }
