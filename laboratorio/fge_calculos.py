"""
Filtrado glomerular estimado (FGe / eGFR) — motor único (NIDDK).

Selección por edad a la fecha de extracción:

- < 1 año: no calcular
- 1 ≤ edad < 18: CKiD U25 (creatinina; requiere talla)
- 18 ≤ edad ≤ 25: CKD-EPI 2021 principal; CKiD U25 complementario si hay talla
- edad > 25: CKD-EPI 2021

CKD-EPI 2021: sin coeficiente racial.
CKiD U25 creatinina: eGFR = κ × talla(m) / Cr(mg/dL); Cr enzimática IDMS recomendada.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.utils import timezone

# --- Constantes / mensajes -------------------------------------------------

RESULTADO_NO_CALCULABLE = "No calculable con estos datos"
RESULTADO_FGE_SIN_TALLA = (
    "No calculado. Se requiere conocer la talla del paciente "
    "para aplicar la ecuación pediátrica CKiD U25."
)
RESULTADO_FGE_MENOR_1 = (
    "No calculado. Filtrado glomerular estimado no se calcula automáticamente "
    "en menores de 1 año."
)

ECUACION_CKD_EPI_2021 = "CKD-EPI 2021"
ECUACION_CKID_U25 = "CKiD U25"
CODIGO_TFG = "TFG"
CODIGO_TFG_U25 = "TFG_U25"

UNIDAD_FGE = "mL/min/1.73 m²"
FACTOR_CREATI_UMOL_A_MG_DL = Decimal("88.4")

CKD_EPI_EDAD_MIN = 18
CKID_EDAD_MIN = 1
CKID_EDAD_MAX_INCL = 25  # inclusive

_SEXO_ALIASES: dict[str, str] = {
    "M": "M",
    "F": "F",
    "MASCULINO": "M",
    "FEMENINO": "F",
    "MALE": "M",
    "FEMALE": "F",
    "HOMBRE": "M",
    "MUJER": "F",
    "H": "M",
    "1": "M",
    "2": "F",
}


def _q(value: Decimal, places: int) -> Decimal:
    quant = Decimal(1).scaleb(-places)
    return value.quantize(quant, rounding=ROUND_HALF_UP)


def _fmt_entero(value: Decimal) -> str:
    return str(int(_q(value, 0)))


def normalizar_sexo_fge(sexo: str | None) -> str | None:
    raw = (sexo or "").strip().upper()
    if not raw:
        return None
    if raw in _SEXO_ALIASES:
        return _SEXO_ALIASES[raw]
    if raw.startswith("MASC") or raw.startswith("MALE") or raw.startswith("HOMB"):
        return "M"
    if raw.startswith("FEM") or raw.startswith("MUJ"):
        return "F"
    return None


def as_date(value: datetime | date | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        local = timezone.localtime(value) if timezone.is_aware(value) else value
        return local.date()
    return value


def edad_anos_a_fecha(
    fecha_nacimiento: date | None, fecha_ref: date | None
) -> Decimal | None:
    """Edad en años (fraccionaria, /365.25) a ``fecha_ref``."""
    fn = as_date(fecha_nacimiento)
    fr = as_date(fecha_ref)
    if fn is None or fr is None or fr < fn:
        return None
    return Decimal((fr - fn).days) / Decimal("365.25")


def creatinina_a_mg_dl(
    valor: Decimal | None, *, unidad: str | None = None
) -> Decimal | None:
    """Normaliza creatinina a mg/dL. µmol/L → ÷ 88.4."""
    if valor is None:
        return None
    if valor <= 0:
        return None
    u = (unidad or "").strip().lower().replace("μ", "u").replace("µ", "u")
    if "umol" in u or "µmol" in (unidad or "").lower() or "μmol" in (unidad or "").lower():
        return valor / FACTOR_CREATI_UMOL_A_MG_DL
    if "mmol" in u and "l" in u:
        # mmol/L creatinina → mg/dL: × 11.312 (equiv. µmol/L / 88.4)
        return (valor * Decimal("1000")) / FACTOR_CREATI_UMOL_A_MG_DL
    return valor


def talla_a_metros(talla: Decimal | None, *, unidad: str | None = None) -> Decimal | None:
    """
    Talla en metros. Si unidad es cm, o el valor es > 3 sin unidad, interpreta cm.
    No acepta estimaciones: None si inválida.
    """
    if talla is None:
        return None
    if talla <= 0:
        return None
    u = (unidad or "").strip().lower()
    if u in ("cm", "centimetros", "centímetros", "centimeter", "centimeters"):
        metros = talla / Decimal("100")
    elif u in ("m", "metros", "meter", "meters"):
        metros = talla
    elif talla > Decimal("3"):
        metros = talla / Decimal("100")
    else:
        metros = talla
    if metros < Decimal("0.4") or metros > Decimal("2.5"):
        return None
    return _q(metros, 3)


def kappa_ckid_u25(edad_anos: Decimal, sexo: str) -> Decimal | None:
    """κ CKiD U25 creatinina (NIDDK Table 1)."""
    sexo_n = normalizar_sexo_fge(sexo)
    if sexo_n is None:
        return None
    if edad_anos < CKID_EDAD_MIN or edad_anos > CKID_EDAD_MAX_INCL:
        return None
    # 18–25 inclusive: constante
    if edad_anos >= CKD_EPI_EDAD_MIN:
        return Decimal("41.4") if sexo_n == "F" else Decimal("50.8")
    exp_base = edad_anos - Decimal("12")
    if edad_anos < Decimal("12"):
        factor = Decimal("1.008") ** exp_base
        base = Decimal("36.1") if sexo_n == "F" else Decimal("39.0")
        return base * factor
    # 12 ≤ edad < 18
    if sexo_n == "F":
        return Decimal("36.1") * (Decimal("1.023") ** exp_base)
    return Decimal("39.0") * (Decimal("1.045") ** exp_base)


def calc_ckd_epi_2021(
    creati_mg_dl: Decimal, edad_anos: Decimal | int, sexo: str
) -> Decimal | None:
    """eGFR CKD-EPI 2021 (creatinina, sin raza), mL/min/1.73 m². Solo ≥18."""
    sexo_n = normalizar_sexo_fge(sexo)
    if sexo_n is None:
        return None
    edad_i = int(edad_anos)
    if edad_i < CKD_EPI_EDAD_MIN:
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
    age_term = Decimal("0.9938") ** edad_i
    return _q(Decimal("142") * min_term * max_term * age_term * sex_factor, 0)


def calc_ckid_u25(
    creati_mg_dl: Decimal,
    edad_anos: Decimal,
    sexo: str,
    talla_m: Decimal,
) -> Decimal | None:
    """eGFR CKiD U25 creatinina: κ × ht(m) / SCr. Redondeo entero al presentar."""
    if creati_mg_dl <= 0 or talla_m <= 0:
        return None
    kappa = kappa_ckid_u25(edad_anos, sexo)
    if kappa is None:
        return None
    return _q(kappa * talla_m / creati_mg_dl, 0)


def requiere_talla_para_fge(edad_anos: Decimal | None) -> bool:
    """True si hay que pedir talla (CKiD obligatorio: 1 ≤ edad < 18)."""
    if edad_anos is None:
        return False
    return CKID_EDAD_MIN <= edad_anos < CKD_EPI_EDAD_MIN


def ofrece_ckid_complementario(edad_anos: Decimal | None) -> bool:
    """18 ≤ edad ≤ 25: U25 opcional si hay talla."""
    if edad_anos is None:
        return False
    return CKD_EPI_EDAD_MIN <= edad_anos <= CKID_EDAD_MAX_INCL


@dataclass(frozen=True)
class FgeResultado:
    codigo: str  # TFG | TFG_U25
    valor_numerico: Decimal | None
    valor_texto: str
    ecuacion: str | None
    calculable: bool
    meta: dict[str, Any]

    def as_tuple(self) -> tuple[Decimal | None, str]:
        return self.valor_numerico, self.valor_texto


def _meta_base(
    *,
    ecuacion: str | None,
    creati_mg_dl: Decimal | None,
    edad_anos: Decimal | None,
    sexo: str | None,
    talla_m: Decimal | None,
    fecha_extraccion: date | None,
    unidad_creati: str | None,
    motivo: str | None = None,
    kdigo_g: str | None = None,
) -> dict[str, Any]:
    return {
        "ecuacion": ecuacion,
        "version": "NIDDK-2025",
        "creatinina_mg_dl": str(creati_mg_dl) if creati_mg_dl is not None else None,
        "unidad_creatinina_origen": unidad_creati,
        "edad_anos_extraccion": str(edad_anos) if edad_anos is not None else None,
        "sexo": normalizar_sexo_fge(sexo),
        "talla_m": str(talla_m) if talla_m is not None else None,
        "fecha_extraccion": fecha_extraccion.isoformat() if fecha_extraccion else None,
        "calculado_en": timezone.now().isoformat(),
        "motivo": motivo,
        "unidad": UNIDAD_FGE,
        "kdigo_g": kdigo_g,
    }


def calcular_fge(
    *,
    creatinina: Decimal | None,
    unidad_creatinina: str | None = None,
    fecha_nacimiento: date | None,
    fecha_extraccion: date | None,
    sexo: str | None,
    talla: Decimal | None = None,
    unidad_talla: str | None = None,
) -> dict[str, FgeResultado]:
    """
    Calcula FGe principal (TFG) y, si corresponde, complementario (TFG_U25).

    Retorna dict codigo → FgeResultado. Siempre incluye TFG si hay creatinina;
    TFG_U25 solo en banda 18–25 cuando hay talla válida (o vacío omitido).
    """
    out: dict[str, FgeResultado] = {}
    creati = creatinina_a_mg_dl(creatinina, unidad=unidad_creatinina)
    fecha_ref = as_date(fecha_extraccion) or as_date(timezone.localdate())
    edad = edad_anos_a_fecha(fecha_nacimiento, fecha_ref)
    sexo_n = normalizar_sexo_fge(sexo)
    talla_m = talla_a_metros(talla, unidad=unidad_talla)

    def pack(
        codigo: str,
        *,
        numerico: Decimal | None,
        texto: str,
        ecuacion: str | None,
        motivo: str | None = None,
        kdigo_g: str | None = None,
    ) -> FgeResultado:
        meta = _meta_base(
            ecuacion=ecuacion,
            creati_mg_dl=creati,
            edad_anos=edad,
            sexo=sexo,
            talla_m=talla_m,
            fecha_extraccion=fecha_ref,
            unidad_creati=unidad_creatinina,
            motivo=motivo,
            kdigo_g=kdigo_g,
        )
        return FgeResultado(
            codigo=codigo,
            valor_numerico=numerico,
            valor_texto=texto,
            ecuacion=ecuacion,
            calculable=numerico is not None,
            meta=meta,
        )

    if creati is None:
        # Sin creatinina numérica: no emitir filas FGe (el caller no pisa).
        return out

    if edad is None:
        out[CODIGO_TFG] = pack(
            CODIGO_TFG,
            numerico=None,
            texto=RESULTADO_NO_CALCULABLE,
            ecuacion=None,
            motivo="Falta fecha de nacimiento o fecha de extracción",
        )
        return out

    if edad < CKID_EDAD_MIN:
        out[CODIGO_TFG] = pack(
            CODIGO_TFG,
            numerico=None,
            texto=RESULTADO_FGE_MENOR_1,
            ecuacion=None,
            motivo="edad < 1 año",
        )
        return out

    if sexo_n is None:
        out[CODIGO_TFG] = pack(
            CODIGO_TFG,
            numerico=None,
            texto=RESULTADO_NO_CALCULABLE,
            ecuacion=None,
            motivo="Falta sexo M/F en la ficha del paciente",
        )
        return out

    # --- Pediátrico / adolescente: CKiD U25 obligatorio ---
    if edad < CKD_EPI_EDAD_MIN:
        if talla_m is None:
            out[CODIGO_TFG] = pack(
                CODIGO_TFG,
                numerico=None,
                texto=RESULTADO_FGE_SIN_TALLA,
                ecuacion=ECUACION_CKID_U25,
                motivo="talla requerida para CKiD U25",
            )
            return out
        val = calc_ckid_u25(creati, edad, sexo_n, talla_m)
        if val is None:
            out[CODIGO_TFG] = pack(
                CODIGO_TFG,
                numerico=None,
                texto=RESULTADO_NO_CALCULABLE,
                ecuacion=ECUACION_CKID_U25,
                motivo="CKiD U25 no calculable",
            )
        else:
            out[CODIGO_TFG] = pack(
                CODIGO_TFG,
                numerico=val,
                texto=_fmt_entero(val),
                ecuacion=ECUACION_CKID_U25,
            )
        return out

    # --- Adulto joven 18–25: CKD-EPI principal + U25 complementario ---
    if edad <= CKID_EDAD_MAX_INCL:
        val_epi = calc_ckd_epi_2021(creati, edad, sexo_n)
        out[CODIGO_TFG] = pack(
            CODIGO_TFG,
            numerico=val_epi,
            texto=_fmt_entero(val_epi) if val_epi is not None else RESULTADO_NO_CALCULABLE,
            ecuacion=ECUACION_CKD_EPI_2021,
            motivo=None if val_epi is not None else "CKD-EPI 2021 no calculable",
            kdigo_g=categoria_kdigo_adulto(val_epi) if val_epi is not None else None,
        )
        if talla_m is not None:
            val_u25 = calc_ckid_u25(creati, edad, sexo_n, talla_m)
            if val_u25 is not None:
                out[CODIGO_TFG_U25] = pack(
                    CODIGO_TFG_U25,
                    numerico=val_u25,
                    texto=_fmt_entero(val_u25),
                    ecuacion=ECUACION_CKID_U25,
                )
        return out

    # --- Adulto > 25: solo CKD-EPI ---
    val_epi = calc_ckd_epi_2021(creati, edad, sexo_n)
    out[CODIGO_TFG] = pack(
        CODIGO_TFG,
        numerico=val_epi,
        texto=_fmt_entero(val_epi) if val_epi is not None else RESULTADO_NO_CALCULABLE,
        ecuacion=ECUACION_CKD_EPI_2021,
        motivo=None if val_epi is not None else "CKD-EPI 2021 no calculable",
        kdigo_g=categoria_kdigo_adulto(val_epi) if val_epi is not None else None,
    )
    return out


def categoria_kdigo_adulto(fge: Decimal | None) -> str | None:
    """Categorías KDIGO G1–G5. Solo adultos; no diagnosticar ERC."""
    if fge is None:
        return None
    if fge >= 90:
        return "G1"
    if fge >= 60:
        return "G2"
    if fge >= 45:
        return "G3a"
    if fge >= 30:
        return "G3b"
    if fge >= 15:
        return "G4"
    return "G5"


def es_resultado_fge_no_calculable(valor: str | None) -> bool:
    texto = (valor or "").strip()
    if not texto:
        return False
    if texto == RESULTADO_NO_CALCULABLE:
        return True
    if texto == RESULTADO_FGE_SIN_TALLA:
        return True
    if texto == RESULTADO_FGE_MENOR_1:
        return True
    return texto.startswith("No calculable") or texto.startswith("No calculado")


def fge_meta_dict(res: FgeResultado) -> dict[str, Any]:
    return dict(res.meta)
