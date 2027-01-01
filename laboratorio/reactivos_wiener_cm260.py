"""Reactivos Wiener del CM260: presentación y rendimiento por cartucho.

Fuente: planilla «Wiener_CM260_Rendimientos.xlsx» del laboratorio (dic 2026).
El stock se cuenta por cartucho (un juego R1 + R2), no por kit: el rendimiento es el de
un juego y descarta la fracción sobrante. No descuenta volumen muerto, blancos,
calibraciones, controles ni repeticiones.
"""
from __future__ import annotations

from dataclasses import dataclass

EQUIPO_CODIGO = "CM260"
PROVEEDOR = "Wiener"
UNIDAD = "cartucho"
DEDICADO = "DEDICADO"
ABIERTO = "ABIERTO"

# El código R-<REF> de estas REF dedicadas ya identifica a otra presentación (ver
# FICHAS_PRESERVADAS): usan siempre W-CM260-<REF>, aunque R-<REF> esté libre.
REFS_SKU_CM260 = frozenset({"1009804", "1008145", "1008123"})

# Código → REF de fichas del laboratorio que se reconocen pero nunca se escriben.
FICHAS_PRESERVADAS = {
    "R-1009804": "1008102",
    "R-1008145": "1580001",
    "R-1008123": "1492361",
}


@dataclass(frozen=True)
class ReactivoWiener:
    ref: str
    nombre: str
    muestra_ul: int
    r1_ul: int
    r2_ul: int
    juegos: int
    r1_ml: int
    r2_ml: int
    canal: str = DEDICADO
    nota: str = ""

    @property
    def sku_alternativo(self) -> bool:
        return self.ref in REFS_SKU_CM260

    @property
    def sku(self) -> str:
        return f"W-CM260-{self.ref}" if self.sku_alternativo else f"R-{self.ref}"

    @property
    def composicion(self) -> str:
        return "A_B" if self.r2_ul else "SOLO_A"

    @property
    def det_por_cartucho(self) -> int:
        """Determinaciones completas de un juego: limita el frasco que se agota antes."""
        rinde = self.r1_ml * 1000 // self.r1_ul
        if self.r2_ul:
            rinde = min(rinde, self.r2_ml * 1000 // self.r2_ul)
        return rinde


REF_INFERIDA = "REF inferida del catálogo: cotejar con la etiqueta"

# ref, nombre, muestra µL, R1 µL, R2 µL, juegos por kit, R1 mL, R2 mL
REACTIVOS_WIENER_CM260: tuple[ReactivoWiener, ...] = (
    ReactivoWiener("1008156", "Wiener Albúmina", 3, 400, 0, 3, 40, 0),
    ReactivoWiener("1008110", "Wiener Fosfatasa alcalina", 4, 160, 40, 2, 36, 9),
    ReactivoWiener("1008142", "Wiener Amilasa", 5, 200, 0, 1, 37, 0),
    ReactivoWiener("1008116", "Wiener Bilirrubina directa", 16, 200, 40, 4, 35, 7),
    ReactivoWiener("1008115", "Wiener Bilirrubina total", 6, 200, 40, 4, 35, 7),
    ReactivoWiener("1008162", "Wiener Calcio", 3, 300, 0, 2, 55, 0),
    ReactivoWiener("1008119", "Wiener CK-NAC", 6, 225, 45, 4, 35, 7),
    ReactivoWiener("1008157", "Wiener Colesterol", 3, 300, 0, 6, 55, 0),
    ReactivoWiener("1008100", "Wiener PCR ultrasensible", 5, 130, 130, 1, 22, 22),
    ReactivoWiener("1008122", "Wiener Hierro", 40, 200, 40, 3, 35, 7),
    ReactivoWiener("1008163", "Wiener Fósforo", 3, 300, 0, 1, 55, 0, nota=REF_INFERIDA),
    ReactivoWiener("1008152", "Wiener Lipasa", 4, 240, 120, 1, 20, 12, nota=REF_INFERIDA),
    ReactivoWiener("1008113", "Wiener GGT", 10, 160, 40, 2, 36, 9),
    ReactivoWiener("1008158", "Wiener Glucosa", 3, 400, 0, 6, 55, 0),
    ReactivoWiener("1008111", "Wiener GOT", 20, 160, 40, 4, 36, 9),
    ReactivoWiener("1008112", "Wiener GPT", 20, 160, 40, 4, 36, 9),
    ReactivoWiener("1008102", "Wiener HDL Fast (3 juegos)", 4, 300, 100, 3, 30, 10),
    ReactivoWiener(
        "1009804",
        "Wiener HDL Fast dedicado CM260 (2 juegos, 90 det./cartucho)",
        4, 300, 100, 2, 27, 9,
    ),
    ReactivoWiener("1008114", "Wiener LDH-P", 5, 160, 40, 2, 36, 9),
    ReactivoWiener(
        "1008145",
        "Wiener Magnesio dedicado CM260 (1 juego, 123 det./cartucho)",
        3, 300, 0, 1, 37, 0,
    ),
    ReactivoWiener("1008159", "Wiener Proteínas totales", 5, 250, 0, 3, 40, 0),
    ReactivoWiener("1008160", "Wiener Triglicéridos", 3, 300, 0, 6, 55, 0),
    ReactivoWiener(
        "1008123",
        "Wiener UIBC dedicado CM260 (1 juego, 140 det./cartucho)",
        19, 250, 50, 1, 35, 7,
    ),
    ReactivoWiener("1008108", "Wiener Urea", 4, 200, 50, 4, 36, 9),
    ReactivoWiener("1008109", "Wiener Ácido úrico", 4, 160, 40, 4, 36, 9),
    ReactivoWiener("1260360", "Wiener Creatinina Jaffé", 20, 160, 40, 2, 100, 25, ABIERTO),
    ReactivoWiener("1580001", "Wiener Magnesio (abierto)", 3, 300, 0, 2, 50, 0, ABIERTO),
    ReactivoWiener("1690007", "Wiener Proteínas en orina", 5, 200, 0, 1, 100, 0, ABIERTO),
    ReactivoWiener("1492361", "Wiener UIBC (abierto)", 19, 250, 50, 1, 50, 10, ABIERTO),
)
