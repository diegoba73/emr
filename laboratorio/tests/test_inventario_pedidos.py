"""Pedidos / alertas del inventario: reposición, vencidos, proveedores, pedidos y recepción."""
import threading
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from laboratorio.inventario_pedidos import PedidoConflicto, recibir_pedido
from laboratorio.inventario_service import (
    alertas,
    egresar_por_resultado,
    evaluar_reposicion,
)
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
)
from pacientes.models import Paciente

User = get_user_model()

URL = "/api/lab/inventario"


def _eval(**kw):
    base = dict(
        stock_util=10,
        disponible=10,
        por_envase=None,
        stock_min=0,
        consumo_30d=0,
        dias_consumo=None,
        pendiente=0,
        demora_dias=7,
        seguridad_dias=7,
    )
    base.update(kw)
    return evaluar_reposicion(**base)


class TestEvaluarReposicion(TestCase):
    """Reglas puras del cálculo (sin BD)."""

    def test_sin_historial_respeta_solo_el_minimo(self):
        r = _eval(stock_util=2, disponible=2, stock_min=5)
        self.assertFalse(r["con_estimacion"])
        self.assertIsNone(r["consumo_diario"])
        self.assertIsNone(r["autonomia_dias"])
        self.assertTrue(r["bajo_minimo"])
        self.assertEqual(r["cantidad_sugerida"], 3)
        ok = _eval(stock_util=6, disponible=6, stock_min=5)
        self.assertEqual((ok["nivel"], ok["cantidad_sugerida"]), ("OK", 0))
        self.assertIn("sin historial", ok["estado_texto"])

    def test_historia_corta_divide_por_dias_desde_el_primer_egreso(self):
        # 10 unidades en 2 días → 5/día; 100 disponibles → 20 días > 14: no repone.
        r = _eval(stock_util=100, disponible=100, consumo_30d=10, dias_consumo=2)
        self.assertEqual(r["consumo_diario"], 5.0)
        self.assertEqual(r["autonomia_dias"], 20)
        self.assertFalse(r["necesita_reposicion"])

    def test_defaults_combinados_14_dias_inclusive(self):
        # 1/día: 14 de stock dispara (≤ 7 + 7), 15 no.
        r = _eval(stock_util=14, disponible=14, consumo_30d=30, dias_consumo=30)
        self.assertEqual(r["plazo_reposicion_dias"], 14)
        self.assertTrue(r["por_autonomia"])
        self.assertEqual(r["nivel"], "REPONER")
        # Objetivo 30 días: 30 − 14 = 16.
        self.assertEqual(r["cantidad_sugerida"], 16)
        r = _eval(stock_util=15, disponible=15, consumo_30d=30, dias_consumo=30)
        self.assertFalse(r["necesita_reposicion"])
        self.assertEqual(r["cantidad_sugerida"], 0)

    def test_objetivo_es_el_plazo_si_supera_30_dias(self):
        r = _eval(
            stock_util=5, disponible=5, consumo_30d=30, dias_consumo=30,
            demora_dias=20, seguridad_dias=15,
        )
        self.assertEqual(r["objetivo_dias"], 35)
        self.assertEqual(r["cantidad_sugerida"], 30)

    def test_minimo_manda_si_pide_mas_que_el_consumo(self):
        r = _eval(stock_util=3, disponible=3, stock_min=50, consumo_30d=30, dias_consumo=30)
        self.assertEqual(r["cantidad_sugerida"], 47)

    def test_resta_pendientes_y_marca_en_curso(self):
        r = _eval(stock_util=2, disponible=2, stock_min=5, pendiente=1)
        self.assertEqual(r["cantidad_sugerida"], 2)
        r = _eval(stock_util=2, disponible=2, stock_min=5, pendiente=3)
        self.assertEqual((r["cantidad_sugerida"], r["nivel"]), (0, "EN_CURSO"))
        self.assertTrue(r["necesita_reposicion"])

    def test_envases_hacia_arriba_con_envase_abierto(self):
        # 100 det./envase, 150 det. disponibles (un envase abierto a medias), 10 det./día.
        r = _eval(
            stock_util=2, disponible=150, por_envase=100, consumo_30d=300, dias_consumo=30,
        )
        self.assertEqual(r["autonomia_dias"], 15)
        self.assertFalse(r["necesita_reposicion"])
        r = _eval(
            stock_util=2, disponible=140, por_envase=100, consumo_30d=300, dias_consumo=30,
        )
        # 300 − 140 = 160 det. → 2 envases (1,6 hacia arriba).
        self.assertEqual(r["cantidad_sugerida"], 2)

    def test_agotado_con_demanda_es_critico(self):
        r = _eval(stock_util=0, disponible=0, consumo_30d=3, dias_consumo=30)
        self.assertTrue(r["agotado_con_demanda"])
        self.assertEqual(r["nivel"], "CRITICO")
        self.assertEqual(r["cantidad_sugerida"], 3)
        sin_demanda = _eval(stock_util=0, disponible=0)
        self.assertEqual((sin_demanda["nivel"], sin_demanda["cantidad_sugerida"]), ("OK", 0))

    def test_autonomia_menor_que_la_demora_es_critico(self):
        r = _eval(stock_util=5, disponible=5, consumo_30d=30, dias_consumo=30)
        self.assertEqual((r["autonomia_dias"], r["nivel"]), (5, "CRITICO"))

    def test_disparo_en_el_limite_sin_faltante_avisa_sin_pedir(self):
        # Autonomía exacta = plazo = objetivo (40 días): alcanza, no se inventa un pedido.
        r = _eval(
            stock_util=40, disponible=40, consumo_30d=30, dias_consumo=30,
            demora_dias=20, seguridad_dias=20,
        )
        self.assertTrue(r["por_autonomia"])
        self.assertEqual(r["cantidad_sugerida"], 0)
        self.assertEqual(r["nivel"], "REPONER")
        self.assertIn("Al límite", r["estado_texto"])

    def test_autonomia_mostrada_coherente_con_el_umbral(self):
        # 20 det./día, plazo 14.
        casos = [(290, 14.5, False), (281, 14.1, False), (280, 14.0, True), (279, 13.9, True)]
        for disponible, esperado, dispara in casos:
            with self.subTest(disponible=disponible):
                r = _eval(
                    stock_util=disponible, disponible=disponible, consumo_30d=600, dias_consumo=30,
                )
                self.assertEqual(r["autonomia_dias"], esperado)
                self.assertEqual(r["por_autonomia"], dispara)
                self.assertEqual(r["autonomia_dias_enteros"], int(esperado))

    def test_dias_sin_consumo_cuentan(self):
        r = _eval(stock_util=100, disponible=100, consumo_30d=0, dias_consumo=30)
        self.assertEqual(r["consumo_diario"], 0.0)
        self.assertIsNone(r["autonomia_dias"])
        self.assertFalse(r["necesita_reposicion"])


HOY = timezone.localdate()


def _en(dias):
    return HOY + timedelta(days=dias)


class TestProyeccionVencimientos(TestCase):
    """Anticipar vencimientos en la compra sin tocar el stock útil de hoy."""

    def test_cre_un_cartucho_que_vence_hoy_sin_historial(self):
        r = _eval(
            stock_util=1, disponible=200, por_envase=200, stock_min=1,
            lotes=[(200, HOY)], hoy=HOY,
        )
        self.assertFalse(r["bajo_minimo"])  # hoy todavía alcanza
        self.assertTrue(r["vence_bajo_minimo"])
        self.assertEqual(r["cantidad_sugerida"], 1)
        self.assertEqual(r["nivel"], "CRITICO")
        self.assertEqual(r["estado_texto"], "Vence hoy · pedir ya")

    def test_glu_50_tests_vencen_hoy_con_7_egresos(self):
        r = _eval(
            stock_util=50, disponible=50, stock_min=10, consumo_30d=7, dias_consumo=30,
            lotes=[(50, HOY)], hoy=HOY,
        )
        # Hoy se usan 7/30; el resto se pierde. Mínimo (10) manda sobre demanda (7): no se suman.
        self.assertEqual(r["cantidad_sugerida"], 10)
        self.assertEqual(r["nivel"], "CRITICO")
        self.assertEqual(r["estado_texto"], "Vence hoy · pedir ya")
        self.assertEqual(r["autonomia_dias"], 1.0)
        self.assertEqual(r["agota_fecha"], HOY.isoformat())

    def test_manana_y_fecha(self):
        r = _eval(stock_util=1, disponible=1, stock_min=1, lotes=[(1, _en(1))], hoy=HOY)
        self.assertEqual(r["estado_texto"], "Vence mañana · pedir ya")
        r = _eval(stock_util=1, disponible=1, stock_min=1, lotes=[(1, _en(10))], hoy=HOY)
        self.assertEqual(r["nivel"], "REPONER")
        self.assertEqual(r["estado_texto"], f"Vence el {_en(10):%d/%m} · reponer")

    def test_demanda_y_minimo_no_se_suman(self):
        r = _eval(
            stock_util=50, disponible=50, stock_min=10, consumo_30d=30, dias_consumo=30,
            lotes=[(50, HOY)], hoy=HOY,
        )
        # Mínimo: 10 − 50 + 49 = 9; demanda: 30 − 1 = 29 → 29, no 38.
        self.assertEqual(r["cantidad_sugerida"], 29)

    def test_lote_aprovechable_no_dispara(self):
        r = _eval(
            stock_util=104, disponible=104, stock_min=5, consumo_30d=30, dias_consumo=30,
            lotes=[(4, _en(5)), (100, None)], hoy=HOY,
        )
        self.assertFalse(r["necesita_reposicion"])
        self.assertEqual((r["nivel"], r["merma_vencimiento_aviso"]), ("OK", 0))

    def test_stock_posterior_suficiente_avisa_sin_pedir(self):
        r = _eval(
            stock_util=30, disponible=30, stock_min=5, lotes=[(10, HOY), (20, None)], hoy=HOY,
        )
        self.assertFalse(r["necesita_reposicion"])
        self.assertEqual((r["nivel"], r["cantidad_sugerida"]), ("AVISO", 0))

    def test_vencimiento_fuera_del_plazo_solo_avisa_hasta_30_dias(self):
        r = _eval(stock_util=10, disponible=10, stock_min=5, lotes=[(10, _en(20))], hoy=HOY)
        self.assertEqual((r["nivel"], r["cantidad_sugerida"]), ("AVISO", 0))
        r = _eval(stock_util=10, disponible=10, stock_min=5, lotes=[(10, _en(40))], hoy=HOY)
        self.assertEqual((r["nivel"], r["cantidad_sugerida"]), ("OK", 0))

    def test_varios_lotes_misma_fecha_comparten_capacidad(self):
        from fractions import Fraction

        from laboratorio.inventario_service import proyectar_lotes

        p = proyectar_lotes([(5, _en(2)), (5, _en(2)), (7, None)], Fraction(2), HOY)
        # 3 días (hoy a pasado mañana) × 2 = 6 consumibles entre ambos lotes.
        self.assertEqual([x["usable"] for x in p], [5, 1, 7])
        self.assertEqual(sum(x["merma"] for x in p), 4)

    def test_dos_abiertos_que_vencen_cuentan_dos_envases_para_el_minimo(self):
        # Dos lotes abiertos (50 de 100 det. cada uno) vencen hoy: son 2 envases físicos.
        r = _eval(
            stock_util=2, disponible=100, por_envase=100, stock_min=3,
            lotes=[(50, HOY), (50, HOY)], hoy=HOY,
        )
        self.assertEqual(r["stock_proyectado_plazo"], 0.0)
        self.assertEqual(r["cantidad_sugerida"], 3)

    def test_dos_abiertos_y_lote_posterior_bajo_minimo(self):
        # 3 envases: dos abiertos con 10 det. que vencen hoy y uno entero sin vencimiento.
        r = _eval(
            stock_util=3, disponible=220, por_envase=200, stock_min=2,
            lotes=[(10, HOY), (10, HOY), (200, None)], hoy=HOY,
        )
        # Mañana queda 1 envase (no 2,9): dispara y pide 1.
        self.assertEqual(r["stock_proyectado_plazo"], 1.0)
        self.assertTrue(r["vence_bajo_minimo"])
        self.assertEqual(r["cantidad_sugerida"], 1)
        self.assertEqual((r["nivel"], r["estado_texto"]), ("CRITICO", "Vence hoy · pedir ya"))
        self.assertEqual(r["merma_vencimiento_plazo"], 20.0)  # la demanda sigue exacta
        # Con el mínimo cubierto por el lote posterior no dispara: solo avisa.
        r = _eval(
            stock_util=3, disponible=220, por_envase=200, stock_min=1,
            lotes=[(10, HOY), (10, HOY), (200, None)], hoy=HOY,
        )
        self.assertEqual((r["nivel"], r["cantidad_sugerida"]), ("AVISO", 0))

    def test_unidades_sueltas_y_pendiente_con_la_misma_regla(self):
        # Sin rendimiento: 4 + 3 unidades que vencen hoy, sin consumo, más 2 sin fecha.
        r = _eval(
            stock_util=9, disponible=9, stock_min=5, lotes=[(4, HOY), (3, HOY), (2, None)],
            hoy=HOY,
        )
        self.assertEqual((r["stock_proyectado_plazo"], r["cantidad_sugerida"]), (2.0, 3))
        r = _eval(
            stock_util=9, disponible=9, stock_min=5, lotes=[(4, HOY), (3, HOY), (2, None)],
            hoy=HOY, pendiente=2,
        )
        self.assertEqual(r["cantidad_sugerida"], 1)

    def test_autonomia_enorme_no_desborda_la_fecha(self):
        r = _eval(
            stock_util=500, disponible=100000, por_envase=200, consumo_30d=1, dias_consumo=30,
            lotes=[(100000, None)], hoy=HOY,
        )
        self.assertIsNone(r["agota_fecha"])
        self.assertEqual(r["autonomia_dias"], 3000000.0)
        self.assertEqual(r["nivel"], "OK")

    def test_historial_corto_y_lote_sin_fecha(self):
        r = _eval(
            stock_util=120, disponible=120, consumo_30d=10, dias_consumo=2,
            lotes=[(20, _en(1)), (100, None)], hoy=HOY,
        )
        # 5/día: del lote de mañana se usan 10 y se pierden 10; autonomía 110/5 = 22 d.
        self.assertEqual(r["autonomia_dias"], 22.0)
        self.assertEqual(r["merma_vencimiento_plazo"], 10.0)
        self.assertEqual((r["nivel"], r["cantidad_sugerida"]), ("AVISO", 0))

    def test_pendiente_se_resta_una_vez(self):
        r = _eval(
            stock_util=1, disponible=200, por_envase=200, stock_min=1,
            lotes=[(200, HOY)], hoy=HOY, pendiente=1,
        )
        self.assertEqual((r["cantidad_sugerida"], r["nivel"]), (0, "EN_CURSO"))


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="lab_ped", password="x", rol="laboratorio")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.hoy = timezone.localdate()

    def producto(self, codigo, **kw):
        datos = dict(
            nombre=f"Producto {codigo}",
            tipo=InsumoLab.Tipo.OTRO,
            unidad="caja",
            stock_min=0,
            proveedor="Wiener Lab",
        )
        datos.update(kw)
        return InsumoLab.objects.create(codigo=codigo, **datos)

    def lote(self, insumo, codigo, cantidad, vence=None, **kw):
        return LoteInsumo.objects.create(
            insumo=insumo, codigo_lote=codigo, cantidad=cantidad, fecha_vencimiento=vence, **kw
        )

    def egreso(self, lote, cantidad, dias_atras=0, en_det=False):
        mov = MovimientoStock.objects.create(
            tipo=MovimientoStock.Tipo.EGRESO, lote=lote, cantidad=cantidad,
            en_determinaciones=en_det,
        )
        MovimientoStock.objects.filter(pk=mov.pk).update(
            created_at=timezone.now() - timedelta(days=dias_atras)
        )
        return mov

    def fila(self, insumo, data=None):
        data = data or alertas()
        return next(p for p in data["productos"] if p["insumo_id"] == insumo.id)


class TestAlertasProductos(_Base):
    def test_lista_todos_los_activos_incluso_ok_y_agrupa_por_proveedor_normalizado(self):
        a = self.producto("A", nombre="Zeta", proveedor="Wiener Lab")
        b = self.producto("B", nombre="Alfa", proveedor="  wiener   LAB ")
        c = self.producto("C", nombre="Beta", proveedor="")
        self.producto("D", activo=False)
        self.lote(a, "L1", 10)
        data = alertas()
        ids = [p["insumo_id"] for p in data["productos"]]
        self.assertEqual(sorted(ids), sorted([a.id, b.id, c.id]))
        self.assertEqual(self.fila(a, data)["nivel"], "OK")
        self.assertEqual(self.fila(a, data)["proveedor_clave"], self.fila(b, data)["proveedor_clave"])
        grupos = {g["clave"]: g for g in data["proveedores"]}
        self.assertEqual(grupos["wiener lab"]["productos"], 2)
        self.assertEqual(data["proveedores"][-1]["clave"], "")  # sin proveedor al final
        self.assertEqual(data["parametros"]["demora_dias_default"], 7)

    def test_demora_configurada_por_proveedor_y_seguridad_por_producto(self):
        p = self.producto("P", proveedor="WIENER LAB", seguridad_dias=3)
        lote = self.lote(p, "L1", 20)
        self.egreso(lote, 30, dias_atras=29)  # 1/día → 20 días de autonomía
        self.assertFalse(self.fila(p)["necesita_reposicion"])
        ProveedorInventario.objects.create(nombre="Wiener Lab", demora_dias=20)
        fila = self.fila(p)
        self.assertEqual((fila["demora_dias"], fila["seguridad_dias"]), (20, 3))
        self.assertTrue(fila["necesita_reposicion"])
        self.assertEqual(fila["proveedor"], "Wiener Lab")
        # Objetivo 30 días: 30 − 20 = 10.
        self.assertEqual(fila["cantidad_sugerida"], 10)
        self.assertIn(p.id, [x["insumo_id"] for x in alertas()["pedidos"]])

    def test_consumo_cuenta_desde_el_primer_egreso_en_la_unidad_vigente(self):
        p = self.producto("P")
        lote = self.lote(p, "L1", 100)
        self.egreso(lote, 10, dias_atras=4)
        self.egreso(lote, 10)
        # Un egreso en otra unidad (determinaciones) no se mezcla.
        self.egreso(lote, 500, dias_atras=10, en_det=True)
        fila = self.fila(p)
        self.assertEqual((fila["consumo_30d"], fila["dias_consumo"]), (20, 5))
        self.assertEqual(fila["consumo_diario"], 4.0)
        self.assertEqual(fila["unidad_consumo"], "caja")
        # Historia larga: se acota a 30 días y fuera de la ventana no suma.
        self.egreso(lote, 99, dias_atras=40)
        fila = self.fila(p)
        self.assertEqual((fila["consumo_30d"], fila["dias_consumo"]), (20, 30))

    def test_lotes_vencidos_no_cuentan_pero_se_alertan(self):
        p = self.producto("V", stock_min=5)
        venc = self.lote(p, "VENCIDO", 8, vence=self.hoy - timedelta(days=1))
        hoy = self.lote(p, "HOY", 2, vence=self.hoy)
        data = alertas()
        fila = self.fila(p, data)
        self.assertEqual((fila["stock_actual"], fila["stock_vencido"]), (2, 8))
        self.assertTrue(fila["bajo_minimo"])
        # Los 2 que vencen hoy sirven hoy, pero para comprar se pierden: 5 − 2 + 2.
        self.assertEqual(fila["cantidad_sugerida"], 5)
        self.assertEqual([v["lote_id"] for v in data["vencidos"]], [venc.id])
        self.assertEqual([v["lote_id"] for v in data["por_vencer"]], [hoy.id])
        self.assertEqual(data["por_vencer"][0]["dias_restantes"], 0)
        self.assertTrue(any("Vencido" in m for m in fila["motivos"]))
        # API de productos y lotes: stock útil, vencido visible.
        r = self.client.get(f"{URL}/insumos/{p.id}/")
        self.assertEqual((r.data["stock_actual"], r.data["stock_vencido"]), (2, 8))
        self.assertEqual(p.stock_actual, 2)
        r = self.client.get(f"{URL}/lotes/{venc.id}/")
        self.assertTrue(r.data["vencido"])
        self.assertFalse(self.client.get(f"{URL}/lotes/{hoy.id}/").data["vencido"])

    def test_casos_reales_cre_y_glu_que_vencen_hoy(self):
        cre = self.producto(
            "CRE", nombre="Creatinina", tipo=InsumoLab.Tipo.REACTIVO, unidad="cartucho",
            determinaciones_por_envase=200, stock_min=1,
        )
        self.lote(cre, "CRE-L", 1, vence=self.hoy)
        glu = self.producto(
            "GLU", nombre="Glucosa", tipo=InsumoLab.Tipo.REACTIVO, unidad="test", stock_min=10,
        )
        lote_glu = self.lote(glu, "GLU-L", 50, vence=self.hoy)
        for dias in (29, 25, 20, 15, 10, 5, 1):
            self.egreso(lote_glu, 1, dias_atras=dias)
        data = alertas()
        f_cre, f_glu = self.fila(cre, data), self.fila(glu, data)
        # Stock útil de hoy intacto: el lote que vence hoy sigue sirviendo hoy.
        self.assertEqual((f_cre["stock_actual"], f_glu["stock_actual"]), (1, 50))
        self.assertEqual((f_cre["cantidad_sugerida"], f_glu["cantidad_sugerida"]), (1, 10))
        for fila in (f_cre, f_glu):
            self.assertEqual(fila["nivel"], "CRITICO")
            self.assertEqual(fila["estado_texto"], "Vence hoy · pedir ya")
            self.assertTrue(any(m.startswith("Vence hoy: lote") for m in fila["motivos"]))
            self.assertTrue(any("Por vencimiento quedarían" in m for m in fila["motivos"]))
            self.assertNotRegex(fila["motivo"], r"(?<![\d,.])0 d\b")
        self.assertIn("alcanza hasta hoy", f_glu["motivo"])

    def test_pendientes_restan_y_no_duplican_la_sugerencia(self):
        p = self.producto("S", stock_min=10)
        self.lote(p, "L1", 4)
        self.assertEqual(self.fila(p)["cantidad_sugerida"], 6)
        r = self.client.post(
            f"{URL}/pedidos/",
            {"proveedor": "Wiener Lab", "lineas": [{"insumo": p.id, "cantidad": 6}]},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.data)
        fila = self.fila(p)
        self.assertEqual((fila["pendiente"], fila["cantidad_sugerida"]), (6, 0))
        self.assertEqual(fila["nivel"], "EN_CURSO")
        self.assertNotIn(p.id, [x["insumo_id"] for x in alertas()["pedidos"]])
        # Un pedido en otra unidad (el producto cambió de unidad) no cuenta como pendiente.
        InsumoLab.objects.filter(pk=p.pk).update(unidad="pack")
        self.assertEqual(self.fila(p)["pendiente"], 0)

    def test_api_alertas_conserva_claves_previas(self):
        p = self.producto("K", stock_min=3)
        r = self.client.get(f"{URL}/insumos/alertas/")
        self.assertEqual(r.status_code, 200)
        for clave in ("bajo_minimo", "por_vencer", "pedidos", "productos", "vencidos", "proveedores"):
            self.assertIn(clave, r.data)
        ped = next(x for x in r.data["pedidos"] if x["insumo_id"] == p.id)
        for campo in (
            "codigo", "nombre", "tipo", "unidad", "proveedor", "stock_actual",
            "determinaciones_disponibles", "stock_min", "consumo_7d", "consumo_30d",
            "cantidad_sugerida", "ritmo_alto", "dias_restantes_stock",
        ):
            self.assertIn(campo, ped)


class TestEgresoFefoSinVencidos(_Base):
    def setUp(self):
        super().setUp()
        tm = TipoMuestra.objects.create(codigo="SANG_PED", nombre="Sangre PED")
        self.ex = TipoExamen.objects.create(
            codigo="GLU_PED", nombre="Glucosa PED", tipo_muestra_requerida=tm,
            tipo_resultado="NUMERICO",
        )
        pac = Paciente.objects.create(nombre="Ped", apellido="Test", dni="99112255")
        self.sol = SolicitudExamen.objects.create(
            paciente=pac, estado="EN_PROCESO", origen_solicitud="GUARDIA"
        )
        self.sol.tipos_examen.add(self.ex)
        self.reactivo = self.producto(
            "R", tipo=InsumoLab.Tipo.REACTIVO, unidad="cartucho", determinaciones_por_envase=10
        )
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex, insumo=self.reactivo, cantidad_por_determinacion=Decimal("1")
        )

    def _cargar(self):
        res = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.ex, valor_obtenido="90"
        )
        return egresar_por_resultado(res, user=self.user)

    def test_no_consume_lote_vencido_y_usa_el_que_vence_hoy(self):
        venc = self.lote(self.reactivo, "VENC", 3, vence=self.hoy - timedelta(days=2))
        hoy = self.lote(self.reactivo, "HOY", 1, vence=self.hoy)
        out = self._cargar()
        self.assertTrue(out["ok"], out)
        venc.refresh_from_db()
        hoy.refresh_from_db()
        self.assertEqual((venc.cantidad, venc.determinaciones_usadas), (3, 0))
        self.assertEqual((hoy.cantidad, hoy.determinaciones_usadas), (1, 1))

    def test_solo_vencidos_es_stock_insuficiente_sin_tocarlos(self):
        venc = self.lote(self.reactivo, "VENC", 3, vence=self.hoy - timedelta(days=1))
        out = self._cargar()
        self.assertFalse(out["ok"])
        self.assertTrue(out["warnings"])
        venc.refresh_from_db()
        self.assertEqual(venc.cantidad, 3)
        self.assertFalse(MovimientoStock.objects.filter(lote=venc).exists())


class TestConfiguracionPlazos(_Base):
    def test_proveedor_alta_actualiza_por_nombre_normalizado(self):
        r = self.client.post(
            f"{URL}/proveedores/", {"nombre": "  Wiener   Lab ", "demora_dias": 10}, format="json"
        )
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["nombre"], r.data["nombre_normalizado"]), ("Wiener Lab", "wiener lab"))
        r = self.client.post(
            f"{URL}/proveedores/", {"nombre": "WIENER LAB", "demora_dias": 0}, format="json"
        )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(ProveedorInventario.objects.count(), 1)
        self.assertEqual(ProveedorInventario.objects.get().demora_dias, 0)
        self.assertEqual(ProveedorInventario.objects.get().actualizado_por, self.user)

    def test_proveedor_rechaza_dias_invalidos_y_renombrar(self):
        for demora in (-1, "abc", 1.5, None, 366):
            with self.subTest(demora=demora):
                r = self.client.post(
                    f"{URL}/proveedores/", {"nombre": "X", "demora_dias": demora}, format="json"
                )
                self.assertEqual(r.status_code, 400, r.data)
        self.assertEqual(
            self.client.post(f"{URL}/proveedores/", {"nombre": "  ", "demora_dias": 3}, format="json").status_code,
            400,
        )
        prov = ProveedorInventario.objects.create(nombre="Wiener", demora_dias=5)
        url = f"{URL}/proveedores/{prov.id}/"
        self.assertEqual(self.client.patch(url, {"nombre": "Otro"}, format="json").status_code, 400)
        r = self.client.patch(url, {"nombre": "WIENER", "demora_dias": 9}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["nombre"], r.data["demora_dias"]), ("WIENER", 9))
        self.assertEqual(self.client.patch(url, {"demora_dias": -2}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 405)

    def test_seguridad_por_producto(self):
        r = self.client.post(
            f"{URL}/insumos/",
            {"codigo": "T1", "nombre": "Tubo", "tipo": "TUBO", "unidad": "tubo"},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["seguridad_dias"], 7)
        url = f"{URL}/insumos/{r.data['id']}/"
        for valor in (-1, None, "x", 400):
            with self.subTest(valor=valor):
                self.assertEqual(
                    self.client.patch(url, {"seguridad_dias": valor}, format="json").status_code, 400
                )
        r = self.client.patch(url, {"seguridad_dias": 0}, format="json")
        self.assertEqual((r.status_code, r.data["seguridad_dias"]), (200, 0))

    def test_proveedor_del_producto_se_guarda_sin_espacios_sobrantes(self):
        p = self.producto("E")
        r = self.client.patch(
            f"{URL}/insumos/{p.id}/", {"proveedor": "  Biosystems   SA "}, format="json"
        )
        self.assertEqual(r.data["proveedor"], "Biosystems SA")


class TestPedidosApi(_Base):
    def setUp(self):
        super().setUp()
        self.a = self.producto("A1", nombre="Alfa", ref_comercial="W100", stock_min=5)
        self.b = self.producto(
            "B1", nombre="Beta", tipo=InsumoLab.Tipo.REACTIVO, unidad="cartucho",
            determinaciones_por_envase=50, proveedor="wiener  lab",
        )
        self.otro = self.producto("O1", proveedor="Biosystems")

    def crear(self, lineas=None, **extra):
        body = {
            "proveedor": "Wiener Lab",
            "lineas": lineas or [{"insumo": self.a.id, "cantidad": 3}, {"insumo": self.b.id, "cantidad": 2}],
            **extra,
        }
        return self.client.post(f"{URL}/pedidos/", body, format="json")

    def test_registra_pedido_con_snapshot_y_usuario(self):
        r = self.crear(observaciones="Urgente")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["numero"].startswith("PC-"))
        self.assertEqual(r.data["estado"], "PENDIENTE")
        self.assertEqual(r.data["proveedor_nombre"], "Wiener Lab")
        self.assertEqual(r.data["creado_por_nombre"], "lab_ped")
        self.assertEqual(r.data["total_unidades"], 5)
        linea = next(l for l in r.data["lineas"] if l["insumo"] == self.a.id)
        self.assertEqual(
            (linea["codigo"], linea["ref_comercial"], linea["nombre"], linea["unidad"], linea["cantidad"]),
            ("A1", "W100", "Alfa", "caja", 3),
        )
        self.assertEqual(linea["cantidad_sugerida"], 5)
        # El snapshot no cambia si después se edita el producto.
        InsumoLab.objects.filter(pk=self.a.pk).update(nombre="Alfa nuevo")
        r = self.client.get(f"{URL}/pedidos/{r.data['id']}/")
        self.assertEqual(next(l for l in r.data["lineas"] if l["insumo"] == self.a.id)["nombre"], "Alfa")
        # Pedir no toca stock.
        self.assertFalse(MovimientoStock.objects.exists())

    def test_idempotencia_por_clave(self):
        r1 = self.crear(clave_idempotencia="k-1")
        r2 = self.crear(clave_idempotencia="k-1")
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.data["id"], r2.data["id"])
        self.assertEqual(PedidoCompra.objects.count(), 1)
        r3 = self.crear([{"insumo": self.a.id, "cantidad": 9}], clave_idempotencia="k-1")
        self.assertEqual(r3.status_code, 409, r3.data)
        r4 = self.crear(clave_idempotencia="k-1", observaciones="Otra nota")
        self.assertEqual(r4.status_code, 409, r4.data)
        self.assertEqual(PedidoCompra.objects.count(), 1)
        r5 = self.crear(clave_idempotencia="k-2", observaciones=" Nota ")
        r6 = self.crear(clave_idempotencia="k-2", observaciones="Nota")
        self.assertEqual((r5.status_code, r6.status_code), (201, 200))

    def test_cantidad_maxima_postgres(self):
        maximo = 2147483647
        for valor in (maximo + 1, str(maximo + 1), 10**30):
            with self.subTest(valor=valor):
                self.assertEqual(self.crear([{"insumo": self.a.id, "cantidad": valor}]).status_code, 400)
        self.assertFalse(PedidoCompra.objects.exists())
        r = self.crear([{"insumo": self.a.id, "cantidad": maximo}])
        self.assertEqual(r.status_code, 201, r.data)

    def test_rechaza_cantidades_y_lineas_invalidas(self):
        casos = [
            [{"insumo": self.a.id, "cantidad": 0}],
            [{"insumo": self.a.id, "cantidad": -1}],
            [{"insumo": self.a.id, "cantidad": 1.5}],
            [{"insumo": self.a.id, "cantidad": "abc"}],
            [{"insumo": self.a.id, "cantidad": True}],
            [{"insumo": self.a.id}],
            [{"insumo": self.a.id, "cantidad": 1}, {"insumo": self.a.id, "cantidad": 2}],
            [{"insumo": self.otro.id, "cantidad": 1}],
            [{"insumo": 999999, "cantidad": 1}],
            ["x"],
        ]
        for lineas in casos:
            with self.subTest(lineas=lineas):
                self.assertEqual(self.crear(lineas).status_code, 400)
        self.assertEqual(
            self.client.post(f"{URL}/pedidos/", {"proveedor": "Wiener Lab", "lineas": []}, format="json").status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"{URL}/pedidos/", {"proveedor": " ", "lineas": [{"insumo": self.a.id, "cantidad": 1}]},
                format="json",
            ).status_code,
            400,
        )
        InsumoLab.objects.filter(pk=self.a.pk).update(activo=False)
        self.assertEqual(self.crear([{"insumo": self.a.id, "cantidad": 1}]).status_code, 400)
        self.assertFalse(PedidoCompra.objects.exists())
        self.assertFalse(PedidoCompraLinea.objects.exists())

    def test_cantidad_en_texto_entero_se_acepta(self):
        r = self.crear([{"insumo": self.a.id, "cantidad": "4"}])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["lineas"][0]["cantidad"], 4)

    def test_sin_edicion_ni_borrado(self):
        pid = self.crear().data["id"]
        for metodo in ("put", "patch", "delete"):
            r = getattr(self.client, metodo)(f"{URL}/pedidos/{pid}/", {}, format="json")
            self.assertEqual(r.status_code, 405, metodo)

    def test_listado_por_estado(self):
        p1 = self.crear().data["id"]
        p2 = self.crear([{"insumo": self.a.id, "cantidad": 1}]).data["id"]
        self.client.post(f"{URL}/pedidos/{p2}/anular/")
        r = self.client.get(f"{URL}/pedidos/", {"estado": "PENDIENTE"})
        ids = [x["id"] for x in (r.data["results"] if isinstance(r.data, dict) else r.data)]
        self.assertEqual(ids, [p1])
        r = self.client.get(f"{URL}/pedidos/", {"estado": "RECIBIDO,ANULADO"})
        ids = [x["id"] for x in (r.data["results"] if isinstance(r.data, dict) else r.data)]
        self.assertEqual(ids, [p2])

    def test_excel_solo_datos(self):
        import openpyxl

        InsumoLab.objects.filter(pk=self.a.pk).update(nombre='=HYPERLINK("http://x","y")')
        pid = self.crear().data["id"]
        r = self.client.get(f"{URL}/pedidos/{pid}/excel/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])
        self.assertIn(".xlsx", r["Content-Disposition"])
        wb = openpyxl.load_workbook(BytesIO(r.content))
        ws = wb.active
        celdas = [c for fila in ws.iter_rows() for c in fila if c.value is not None]
        self.assertTrue(celdas)
        self.assertFalse([c.coordinate for c in celdas if c.data_type == "f"])
        valores = {(c.row, c.column): c.value for c in celdas}
        self.assertEqual(valores[(2, 1)], "Proveedor")
        self.assertEqual(valores[(2, 2)], "Wiener Lab")
        self.assertEqual(valores[(3, 2)], PedidoCompra.objects.get().numero)
        self.assertEqual(valores[(4, 2)], timezone.localdate().strftime("%d/%m/%Y"))
        filas = [
            [c.value for c in fila]
            for fila in ws.iter_rows(min_row=6, values_only=False)
        ]
        self.assertEqual(filas[0], ["Código", "REF", "Nombre", "Unidad", "Cantidad"])
        datos = sorted(filas[1:], key=lambda f: f[0])
        self.assertEqual(datos[0], ["A1", "W100", '=HYPERLINK("http://x","y")', "caja", 3])
        self.assertEqual(datos[1], ["B1", None, "Beta", "cartucho", 2])
        self.assertFalse(MovimientoStock.objects.exists())


class TestRecepcion(_Base):
    def setUp(self):
        super().setUp()
        self.a = self.producto("A1", nombre="Alfa", tipo=InsumoLab.Tipo.TUBO, unidad="tubo")
        self.b = self.producto(
            "B1", nombre="Beta", tipo=InsumoLab.Tipo.REACTIVO, unidad="cartucho",
            determinaciones_por_envase=50,
        )
        r = self.client.post(
            f"{URL}/pedidos/",
            {
                "proveedor": "Wiener Lab",
                "lineas": [{"insumo": self.a.id, "cantidad": 3}, {"insumo": self.b.id, "cantidad": 2}],
            },
            format="json",
        )
        self.pedido = PedidoCompra.objects.get(pk=r.data["id"])
        self.la = self.pedido.lineas.get(insumo=self.a)
        self.lb = self.pedido.lineas.get(insumo=self.b)
        self.url = f"{URL}/pedidos/{self.pedido.id}/recibir/"
        self.vence = (self.hoy + timedelta(days=200)).isoformat()

    def recibir(self, lineas=None):
        lineas = lineas if lineas is not None else [
            {"linea": self.la.id, "codigo_lote": "TA-1", "fecha_vencimiento": None},
            {"linea": self.lb.id, "codigo_lote": "RB-1", "fecha_vencimiento": self.vence},
        ]
        return self.client.post(self.url, {"lineas": lineas}, format="json")

    def sin_cambios(self):
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "PENDIENTE")
        self.assertFalse(MovimientoStock.objects.exists())
        self.assertFalse(LoteInsumo.objects.filter(codigo_lote__in=["TA-1", "RB-1"]).exists())

    def test_recepcion_completa_suma_stock_una_vez(self):
        r = self.recibir()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["estado"], "RECIBIDO")
        self.assertEqual(r.data["recibido_por_nombre"], "lab_ped")
        self.assertIsNotNone(r.data["recibido_at"])
        lote_b = LoteInsumo.objects.get(insumo=self.b, codigo_lote="RB-1")
        self.assertEqual((lote_b.cantidad, lote_b.fecha_vencimiento.isoformat()), (2, self.vence))
        self.assertEqual(LoteInsumo.objects.get(insumo=self.a, codigo_lote="TA-1").cantidad, 3)
        movs = MovimientoStock.objects.filter(tipo="INGRESO")
        self.assertEqual(movs.count(), 2)
        self.assertTrue(all(self.pedido.numero in m.motivo and m.usuario == self.user for m in movs))
        self.lb.refresh_from_db()
        self.assertEqual((self.lb.lote, self.lb.movimiento.lote), (lote_b, lote_b))
        # Segundo intento: 409 y el stock no vuelve a sumar.
        r = self.recibir()
        self.assertEqual(r.status_code, 409, r.data)
        self.assertEqual(MovimientoStock.objects.count(), 2)
        self.assertEqual(LoteInsumo.objects.get(insumo=self.b, codigo_lote="RB-1").cantidad, 2)
        # Ya no figura como pendiente.
        self.assertEqual(self.fila(self.b)["pendiente"], 0)
        self.assertEqual(self.fila(self.b)["stock_actual"], 2)

    def test_recepcion_parcial_o_invalida_no_toca_nada(self):
        casos = [
            [{"linea": self.la.id, "codigo_lote": "TA-1"}],
            [
                {"linea": self.la.id, "codigo_lote": "TA-1"},
                {"linea": self.lb.id, "codigo_lote": "RB-1"},  # reactivo sin vencimiento
            ],
            [
                {"linea": self.la.id, "codigo_lote": "TA-1"},
                {"linea": self.lb.id, "codigo_lote": "", "fecha_vencimiento": self.vence},
            ],
            [
                {"linea": self.la.id, "codigo_lote": "TA-1"},
                {
                    "linea": self.lb.id,
                    "codigo_lote": "RB-1",
                    "fecha_vencimiento": (self.hoy - timedelta(days=1)).isoformat(),
                },
            ],
            [
                {"linea": self.la.id, "codigo_lote": "TA-1"},
                {"linea": self.lb.id, "codigo_lote": "RB-1", "fecha_vencimiento": "31/12/2027"},
            ],
            [
                {"linea": self.la.id, "codigo_lote": "TA-1"},
                {"linea": self.la.id, "codigo_lote": "TA-2"},
            ],
            [{"linea": 999999, "codigo_lote": "X"}],
            [],
        ]
        for lineas in casos:
            with self.subTest(lineas=lineas):
                self.assertEqual(self.recibir(lineas).status_code, 400)
                self.sin_cambios()

    def test_vence_hoy_es_utilizable(self):
        r = self.recibir([
            {"linea": self.la.id, "codigo_lote": "TA-1"},
            {"linea": self.lb.id, "codigo_lote": "RB-1", "fecha_vencimiento": self.hoy.isoformat()},
        ])
        self.assertEqual(r.status_code, 200, r.data)

    def test_rollback_si_falla_una_linea_al_validar_lotes(self):
        # El lote del reactivo existe inactivo: falla después de validar el tubo.
        self.lote(self.b, "RB-1", 0, vence=self.hoy + timedelta(days=200), activo=False)
        r = self.recibir()
        self.assertEqual(r.status_code, 400, r.data)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "PENDIENTE")
        self.assertFalse(MovimientoStock.objects.exists())
        self.assertFalse(LoteInsumo.objects.filter(codigo_lote="TA-1").exists())

    def test_reusa_lote_existente_con_igual_vencimiento(self):
        lote = self.lote(self.b, "RB-1", 1, vence=self.hoy + timedelta(days=200))
        self.assertEqual(self.recibir().status_code, 200)
        lote.refresh_from_db()
        self.assertEqual(lote.cantidad, 3)

    def test_falla_a_mitad_de_la_escritura_revierte_todo(self):
        from unittest import mock

        from laboratorio import inventario_pedidos

        real = inventario_pedidos.registrar_ingreso
        llamadas = []

        def falla_en_la_segunda(**kw):
            llamadas.append(1)
            if len(llamadas) == 2:
                raise RuntimeError("corte simulado")
            return real(**kw)

        with mock.patch.object(inventario_pedidos, "registrar_ingreso", falla_en_la_segunda):
            with self.assertRaises(RuntimeError):
                recibir_pedido(
                    pedido_id=self.pedido.id,
                    lineas=[
                        {"linea": self.la.id, "codigo_lote": "TA-1"},
                        {"linea": self.lb.id, "codigo_lote": "RB-1", "fecha_vencimiento": self.vence},
                    ],
                    user=self.user,
                )
        self.sin_cambios()
        self.la.refresh_from_db()
        self.assertIsNone(self.la.movimiento)

    def test_lote_existente_con_otro_vencimiento_se_rechaza(self):
        self.lote(self.b, "RB-1", 1, vence=self.hoy + timedelta(days=10))
        self.assertEqual(self.recibir().status_code, 400)
        self.assertFalse(MovimientoStock.objects.exists())

    def test_cambio_de_unidad_o_proveedor_bloquea_recepcion(self):
        InsumoLab.objects.filter(pk=self.b.pk).update(unidad="caja")
        self.assertEqual(self.recibir().status_code, 400)
        InsumoLab.objects.filter(pk=self.b.pk).update(unidad=" Cartucho ")
        InsumoLab.objects.filter(pk=self.a.pk).update(proveedor="Otro")
        self.assertEqual(self.recibir().status_code, 400)
        self.sin_cambios()

    def test_presentacion_distinta_no_cuenta_como_pendiente_ni_se_recibe(self):
        self.assertEqual(self.fila(self.b)["pendiente"], 2)
        cambios = [
            {"proveedor": "Biosystems"},
            {"determinaciones_por_envase": 100},
            {"tipo": InsumoLab.Tipo.OTRO, "determinaciones_por_envase": None},
        ]
        for cambio in cambios:
            with self.subTest(cambio=cambio):
                InsumoLab.objects.filter(pk=self.b.pk).update(**cambio)
                self.assertEqual(self.fila(self.b)["pendiente"], 0)
                r = self.recibir()
                self.assertEqual(r.status_code, 400, r.data)
                self.assertIn("Anulá el pedido", str(r.data))
                self.sin_cambios()
                InsumoLab.objects.filter(pk=self.b.pk).update(
                    proveedor="Wiener Lab", determinaciones_por_envase=50,
                    tipo=InsumoLab.Tipo.REACTIVO,
                )
        self.assertEqual(self.fila(self.b)["pendiente"], 2)

    def test_lote_existente_no_desborda(self):
        lote = self.lote(self.b, "RB-1", 2147483647 - 1, vence=self.hoy + timedelta(days=200))
        r = self.recibir()
        self.assertEqual(r.status_code, 400, r.data)
        lote.refresh_from_db()
        self.assertEqual(lote.cantidad, 2147483646)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, "PENDIENTE")
        self.assertFalse(MovimientoStock.objects.exists())
        self.assertFalse(LoteInsumo.objects.filter(codigo_lote="TA-1").exists())

    def test_anular(self):
        r = self.client.post(f"{URL}/pedidos/{self.pedido.id}/anular/")
        self.assertEqual((r.status_code, r.data["estado"]), (200, "ANULADO"))
        self.assertEqual(r.data["anulado_por_nombre"], "lab_ped")
        self.assertEqual(self.recibir().status_code, 409)
        self.assertEqual(self.client.post(f"{URL}/pedidos/{self.pedido.id}/anular/").status_code, 409)
        self.assertFalse(MovimientoStock.objects.exists())

    def test_no_se_anula_un_recibido(self):
        self.assertEqual(self.recibir().status_code, 200)
        self.assertEqual(self.client.post(f"{URL}/pedidos/{self.pedido.id}/anular/").status_code, 409)

    def test_servicio_doble_recepcion_lanza_conflicto(self):
        datos = [
            {"linea": self.la.id, "codigo_lote": "TA-1"},
            {"linea": self.lb.id, "codigo_lote": "RB-1", "fecha_vencimiento": self.vence},
        ]
        recibir_pedido(pedido_id=self.pedido.id, lineas=datos, user=self.user)
        with self.assertRaises(PedidoConflicto):
            recibir_pedido(pedido_id=self.pedido.id, lineas=datos, user=self.user)
        self.assertEqual(MovimientoStock.objects.count(), 2)


class TestPermisos(_Base):
    def test_solo_roles_de_inventario(self):
        p = self.producto("P")
        pedido = self.client.post(
            f"{URL}/pedidos/", {"proveedor": "Wiener Lab", "lineas": [{"insumo": p.id, "cantidad": 1}]},
            format="json",
        ).data["id"]
        medico = User.objects.create_user(username="med_ped", password="x", rol="medico")
        anon = APIClient()
        cli = APIClient()
        cli.force_authenticate(user=medico)
        llamadas = [
            ("get", f"{URL}/insumos/alertas/", None),
            ("get", f"{URL}/proveedores/", None),
            ("post", f"{URL}/proveedores/", {"nombre": "X", "demora_dias": 1}),
            ("get", f"{URL}/pedidos/", None),
            ("get", f"{URL}/pedidos/{pedido}/", None),
            ("post", f"{URL}/pedidos/", {"proveedor": "Wiener Lab", "lineas": [{"insumo": p.id, "cantidad": 1}]}),
            ("get", f"{URL}/pedidos/{pedido}/excel/", None),
            ("post", f"{URL}/pedidos/{pedido}/recibir/", {"lineas": []}),
            ("post", f"{URL}/pedidos/{pedido}/anular/", None),
        ]
        for metodo, url, body in llamadas:
            with self.subTest(url=url, metodo=metodo):
                self.assertEqual(getattr(cli, metodo)(url, body, format="json").status_code, 403)
                self.assertIn(getattr(anon, metodo)(url, body, format="json").status_code, (401, 403))
        self.assertEqual(PedidoCompra.objects.get().estado, "PENDIENTE")
        self.assertEqual(PedidoCompra.objects.count(), 1)
        self.assertFalse(ProveedorInventario.objects.filter(nombre="X").exists())
        bioq = User.objects.create_user(username="bioq_ped", password="x", rol="bioquimico")
        cli.force_authenticate(user=bioq)
        self.assertEqual(cli.get(f"{URL}/pedidos/").status_code, 200)


@pytest.mark.postgres
class TestRecepcionConcurrente(TransactionTestCase):
    """Dos recepciones simultáneas del mismo pedido: una sola suma stock."""

    def test_doble_recepcion_simultanea(self):
        user = User.objects.create_user(username="lab_conc_ped", password="x", rol="laboratorio")
        insumo = InsumoLab.objects.create(
            codigo="C1", nombre="Conc", tipo=InsumoLab.Tipo.TUBO, unidad="tubo", proveedor="P"
        )
        prov = ProveedorInventario.objects.create(nombre="P")
        pedido = PedidoCompra.objects.create(proveedor=prov, proveedor_nombre="P", numero="PC-T1")
        linea = PedidoCompraLinea.objects.create(
            pedido=pedido, insumo=insumo, tipo="TUBO", codigo="C1", nombre="Conc",
            unidad="tubo", cantidad=5,
        )
        barrier = threading.Barrier(2)
        resultados: list[str] = []

        def worker():
            try:
                barrier.wait(timeout=10)
                recibir_pedido(
                    pedido_id=pedido.pk,
                    lineas=[{"linea": linea.pk, "codigo_lote": "L-C"}],
                    user=user,
                )
                resultados.append("ok")
            except PedidoConflicto:
                resultados.append("conflicto")
            finally:
                connection.close()

        hilos = [threading.Thread(target=worker) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(timeout=30)
        self.assertEqual(sorted(resultados), ["conflicto", "ok"])
        self.assertEqual(LoteInsumo.objects.get(codigo_lote="L-C").cantidad, 5)
        self.assertEqual(MovimientoStock.objects.filter(tipo="INGRESO").count(), 1)
