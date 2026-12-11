"""Tests unitarios puros (sin DB) de frases de conclusión de hemograma."""
from decimal import Decimal

from laboratorio.conclusion_hemograma import (
    _frase_anemia_morfologia,
    _frase_plaquetas,
    _frase_rdw,
)


def test_frase_anemia_normocitica_normocromica():
    frase = _frase_anemia_morfologia(
        Decimal("7.3"),
        "bajo",
        Decimal("92.8"),
        Decimal("33.2"),
    )
    # HGB 7.3 g/dL → grado moderada (7–<10).
    assert frase == "Anemia moderada normocítica normocrómica"


def test_frase_microcitica_hipocromica():
    frase = _frase_anemia_morfologia(
        Decimal("9.0"),
        "bajo",
        Decimal("72"),
        Decimal("28"),
    )
    assert frase == "Anemia moderada microcítica hipocrómica"


def test_frase_trombocitopenia_leve_y_anisocitosis():
    assert _frase_plaquetas(Decimal("120000"), "bajo") == "trombocitopenia leve"
    # RDW graduado: leve ≤16; moderada ≤18; severa >18.
    assert _frase_rdw(Decimal("15.5"), "alto") == "anisocitosis leve"
    assert _frase_rdw(Decimal("17"), "alto") == "anisocitosis moderada"
    assert _frase_rdw(Decimal("13"), "normal") is None


def test_frase_anemia_leve():
    frase = _frase_anemia_morfologia(
        Decimal("11.0"),
        "bajo",
        Decimal("92.8"),
        Decimal("33.2"),
    )
    assert frase == "Anemia leve normocítica normocrómica"
