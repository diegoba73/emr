"""Actualización del catálogo Wiener CM260: rendimientos, idempotencia y conflictos."""
from io import StringIO

import pytest
from django.core.management import call_command

from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
)
from laboratorio.models_qc import EquipoAnalizador
from laboratorio.reactivos_wiener_cm260 import REACTIVOS_WIENER_CM260

# Columna I («Por juego») de la planilla del laboratorio.
POR_JUEGO = {
    "1008156": 100, "1008110": 225, "1008142": 185, "1008116": 175, "1008115": 175,
    "1008162": 183, "1008119": 155, "1008157": 183, "1008100": 169, "1008122": 175,
    "1008163": 183, "1008152": 83, "1008113": 225, "1008158": 137, "1008111": 225,
    "1008112": 225, "1008102": 100, "1009804": 90, "1008114": 225, "1008145": 123,
    "1008159": 160, "1008160": 183, "1008123": 140, "1008108": 180, "1008109": 225,
    "1260360": 625, "1580001": 166, "1690007": 500, "1492361": 200,
}


def correr(*args) -> str:
    out = StringIO()
    call_command("actualizar_reactivos_wiener_cm260", *args, stdout=out)
    return out.getvalue()


def test_rendimientos_coinciden_con_la_planilla():
    assert len(REACTIVOS_WIENER_CM260) == len(POR_JUEGO)
    assert {i.ref: i.det_por_cartucho for i in REACTIVOS_WIENER_CM260} == POR_JUEGO


@pytest.fixture
def equipo(db):
    return EquipoAnalizador.objects.create(codigo="CM260", nombre="CM260", activo=True)


@pytest.fixture
def glucosa(equipo):
    return InsumoLab.objects.create(
        codigo="R-1008158",
        nombre="Nombre del lab",
        tipo=InsumoLab.Tipo.REACTIVO,
        ref_comercial="1008158",
        equipo=equipo,
        proveedor="Wiener",
        unidad="cartucho",
        stock_min=2,
    )


def test_simulacion_no_escribe(glucosa):
    salida = correr()
    glucosa.refresh_from_db()
    assert "cero escrituras" in salida
    assert InsumoLab.objects.count() == 1
    assert glucosa.determinaciones_por_envase is None


def test_aplica_actualiza_y_crea_sin_tocar_stock_ni_vinculos(glucosa):
    lote = LoteInsumo.objects.create(insumo=glucosa, codigo_lote="L1", cantidad=4)
    correr("--apply")
    glucosa.refresh_from_db()
    lote.refresh_from_db()
    assert InsumoLab.objects.count() == len(POR_JUEGO)
    assert (glucosa.determinaciones_por_envase, glucosa.unidades_por_caja) == (137, 6)
    assert (glucosa.nombre, glucosa.stock_min) == ("Nombre del lab", 2)
    assert (lote.cantidad, lote.determinaciones_usadas) == (4, 0)
    crea = InsumoLab.objects.get(codigo="R-1260360")
    assert (crea.canal_analizador, crea.composicion) == ("ABIERTO", "A_B")
    assert not MovimientoStock.objects.exists()
    assert not ConsumoInsumoExamen.objects.exists()
    assert "nuevos: 0 · actualizados: 0 · sin cambios: 29 · conflictos: 0" in correr("--apply")


def test_reutiliza_producto_con_otro_codigo_y_misma_ref(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(codigo="GLUCO-W")
    correr("--apply")
    glucosa.refresh_from_db()
    assert glucosa.determinaciones_por_envase == 137
    assert not InsumoLab.objects.filter(codigo="R-1008158").exists()


def test_ref_duplicada_es_conflicto(glucosa, equipo):
    InsumoLab.objects.create(
        codigo="OTRO", nombre="x", tipo="REACTIVO", ref_comercial="1008158", unidad="cartucho"
    )
    assert "más de un producto" in correr("--apply")
    glucosa.refresh_from_db()
    assert glucosa.determinaciones_por_envase is None


def test_otra_unidad_con_lotes_es_conflicto(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(unidad="kit", determinaciones_por_envase=822)
    LoteInsumo.objects.create(insumo=glucosa, codigo_lote="L1", cantidad=0)
    assert "conflictos: 1" in correr("--apply")
    glucosa.refresh_from_db()
    assert (glucosa.unidad, glucosa.determinaciones_por_envase) == ("kit", 822)


def test_otra_unidad_con_pedido_es_conflicto(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(unidad="kit")
    proveedor = ProveedorInventario.objects.create(nombre="Wiener", nombre_normalizado="wiener")
    pedido = PedidoCompra.objects.create(
        proveedor=proveedor, clave_idempotencia="k2", estado=PedidoCompra.Estado.ANULADO
    )
    PedidoCompraLinea.objects.create(
        pedido=pedido, insumo=glucosa, cantidad=1, tipo="REACTIVO", unidad="kit"
    )
    assert "conflictos: 1" in correr("--apply")
    glucosa.refresh_from_db()
    assert glucosa.unidad == "kit"


def test_otra_unidad_sin_lotes_ni_pedidos_pasa_a_cartucho(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(unidad="kit")
    assert "unidad: kit → cartucho" in correr("--apply")
    glucosa.refresh_from_db()
    assert (glucosa.unidad, glucosa.determinaciones_por_envase) == ("cartucho", 137)


def test_unidad_con_mayusculas_no_se_reescribe(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(unidad="Cartucho")
    correr("--apply")
    glucosa.refresh_from_db()
    assert (glucosa.unidad, glucosa.determinaciones_por_envase) == ("Cartucho", 137)


def test_envase_abierto_incompatible_es_conflicto(glucosa):
    InsumoLab.objects.filter(pk=glucosa.pk).update(determinaciones_por_envase=200)
    LoteInsumo.objects.create(
        insumo=glucosa, codigo_lote="L1", cantidad=1, determinaciones_usadas=150
    )
    assert "conciliar" in correr("--apply")
    glucosa.refresh_from_db()
    assert glucosa.determinaciones_por_envase == 200


def test_pedido_pendiente_con_otro_rendimiento_es_conflicto(glucosa, django_user_model):
    proveedor = ProveedorInventario.objects.create(nombre="Wiener", nombre_normalizado="wiener")
    pedido = PedidoCompra.objects.create(proveedor=proveedor, clave_idempotencia="k1")
    PedidoCompraLinea.objects.create(
        pedido=pedido, insumo=glucosa, cantidad=2, tipo="REACTIVO", unidad="cartucho"
    )
    assert "pedidos pendientes" in correr("--apply")
    glucosa.refresh_from_db()
    assert glucosa.determinaciones_por_envase is None


def test_fuera_de_planilla_se_informa_y_no_se_toca(equipo):
    viejo = InsumoLab.objects.create(
        codigo="R-1008149",
        nombre="Wiener Creatinina enzimática",
        tipo="REACTIVO",
        ref_comercial="1008149",
        equipo=equipo,
        proveedor="Wiener",
        unidad="cartucho",
    )
    antes = viejo.updated_at
    assert "? R-1008149" in correr("--apply")
    viejo.refresh_from_db()
    assert viejo.activo and viejo.updated_at == antes


# REF nueva, REF de la ficha existente R-<REF nueva>, nombre de la ficha, juegos y det.
COLISIONES = [
    ("1009804", "1008102", "Wiener HDL Cholesterol fast", 2, 90),
    ("1008145", "1580001", "Wiener Mg-color AA", 1, 123),
    ("1008123", "1492361", "Wiener UIBC/TIBC AA líquida", 1, 140),
]
REFS_NUEVAS = [c[0] for c in COLISIONES]


def foto():
    """Todas las columnas de los productos, para comprobar que no se escribió nada."""
    return {fila["codigo"]: fila for fila in InsumoLab.objects.values()}


def crear_insumo(codigo, ref, **extra):
    datos = {"nombre": codigo, "tipo": "REACTIVO", "unidad": "cartucho", "proveedor": "Wiener"}
    return InsumoLab.objects.create(codigo=codigo, ref_comercial=ref, **{**datos, **extra})


def test_solo_las_tres_ref_usan_sku_alternativo():
    for item in REACTIVOS_WIENER_CM260:
        prefijo = "W-CM260-" if item.ref in REFS_NUEVAS else "R-"
        assert item.sku == f"{prefijo}{item.ref}"
    assert len({i.nombre for i in REACTIVOS_WIENER_CM260}) == len(REACTIVOS_WIENER_CM260)


@pytest.mark.parametrize("ref,_ref_vieja,_nombre,juegos,det", COLISIONES)
def test_nombre_nuevo_informa_presentacion(ref, _ref_vieja, _nombre, juegos, det):
    item = next(i for i in REACTIVOS_WIENER_CM260 if i.ref == ref)
    plural = "s" if juegos > 1 else ""
    assert (item.juegos, item.det_por_cartucho) == (juegos, det)
    assert item.nombre.endswith(
        f"dedicado CM260 ({juegos} juego{plural}, {det} det./cartucho)"
    )


def test_colisiones_crean_sku_nuevo_y_preservan_fichas(equipo):
    for ref, ref_vieja, nombre, *_ in COLISIONES:
        ficha = crear_insumo(f"R-{ref}", ref_vieja, nombre=nombre, equipo=equipo, stock_min=3)
        LoteInsumo.objects.create(insumo=ficha, codigo_lote="L1", cantidad=4)
    antes = foto()
    lotes = list(LoteInsumo.objects.order_by("pk").values())

    assert "conflictos: 0" in correr()
    assert foto() == antes

    salida = correr("--apply")
    assert "nuevos: 26 · actualizados: 0 · sin cambios: 3 · conflictos: 0" in salida
    assert salida.count("ficha preservada") == 3
    despues = foto()
    assert {codigo: despues[codigo] for codigo in antes} == antes
    for ref, _ref_vieja, _nombre, juegos, det in COLISIONES:
        nuevo = InsumoLab.objects.get(ref_comercial=ref)
        assert nuevo.codigo == f"W-CM260-{ref}"
        assert (nuevo.unidades_por_caja, nuevo.determinaciones_por_envase) == (juegos, det)
        assert (nuevo.canal_analizador, nuevo.equipo_id) == ("DEDICADO", equipo.pk)
    assert list(LoteInsumo.objects.order_by("pk").values()) == lotes
    assert not MovimientoStock.objects.exists()
    assert not ConsumoInsumoExamen.objects.exists()

    assert "nuevos: 0 · actualizados: 0 · sin cambios: 29 · conflictos: 0" in correr("--apply")
    assert foto() == despues


@pytest.mark.parametrize("ref", REFS_NUEVAS)
def test_sku_alternativo_aunque_el_habitual_este_libre(equipo, ref):
    correr("--apply")
    assert InsumoLab.objects.get(ref_comercial=ref).codigo == f"W-CM260-{ref}"
    assert not InsumoLab.objects.filter(codigo=f"R-{ref}").exists()


@pytest.mark.parametrize("ref", REFS_NUEVAS)
@pytest.mark.parametrize(
    "ref_ocupante,mensaje", [("9999999", "ya se usa para la REF"), ("", "ya existe sin REF")]
)
def test_sku_alternativo_ocupado_es_conflicto(equipo, ref, ref_ocupante, mensaje):
    sku = f"W-CM260-{ref}"
    crear_insumo(sku, ref_ocupante)
    antes = foto()[sku]
    salida = correr("--apply")
    assert mensaje in salida and "conflictos: 1" in salida
    assert foto()[sku] == antes
    assert not InsumoLab.objects.filter(ref_comercial=ref).exists()


@pytest.mark.parametrize("ref", REFS_NUEVAS)
def test_ref_nueva_duplicada_es_conflicto(equipo, ref):
    crear_insumo(f"W-CM260-{ref}", ref)
    crear_insumo("OTRO", ref)
    antes = foto()
    salida = correr("--apply")
    assert "más de un producto" in salida and "conflictos: 1" in salida
    despues = foto()
    assert {codigo: despues[codigo] for codigo in antes} == antes


@pytest.mark.parametrize("ref", REFS_NUEVAS)
@pytest.mark.parametrize("patron", ["R-{}", "PROPIO-{}"])
def test_ref_nueva_ya_cargada_se_reutiliza(equipo, ref, patron):
    ficha = crear_insumo(patron.format(ref), ref, nombre="Nombre del lab")
    assert "conflictos: 0" in correr("--apply")
    ficha.refresh_from_db()
    assert (ficha.codigo, ficha.nombre) == (patron.format(ref), "Nombre del lab")
    assert ficha.determinaciones_por_envase == POR_JUEGO[ref]
    assert not InsumoLab.objects.filter(codigo=f"W-CM260-{ref}").exists()
