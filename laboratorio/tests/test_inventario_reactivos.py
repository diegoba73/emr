"""Consumo de reactivos al cargar resultados + recetas + alertas."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.inventario_service import (
    alertas,
    determinaciones_disponibles,
    egresar_por_resultado,
)
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
)
from pacientes.models import Paciente

User = get_user_model()


class TestEgresoPorResultado(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="lab_inv", password="x", rol="laboratorio"
        )
        self.tm = TipoMuestra.objects.create(codigo="SANG_INV", nombre="Sangre INV")
        self.ex = TipoExamen.objects.create(
            codigo="GLU_INV",
            nombre="Glucosa INV",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
        )
        self.ex2 = TipoExamen.objects.create(
            codigo="UREA_INV",
            nombre="Urea INV",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
        )
        self.pac = Paciente.objects.create(
            nombre="Inv", apellido="Test", dni="99112233"
        )
        self.sol = SolicitudExamen.objects.create(
            paciente=self.pac, estado="EN_PROCESO", origen_solicitud="GUARDIA"
        )
        self.sol.tipos_examen.add(self.ex, self.ex2)
        self.res = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.ex, valor_obtenido=""
        )
        self.res2 = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.ex2, valor_obtenido=""
        )

        self.cartucho = InsumoLab.objects.create(
            codigo="GLU-CART",
            nombre="GLU cartucho CM260",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho",
            stock_min=5,
            composicion=InsumoLab.Composicion.A_B,
            canal_analizador=InsumoLab.CanalAnalizador.DEDICADO,
            activo=True,
        )
        self.lote = LoteInsumo.objects.create(
            insumo=self.cartucho,
            codigo_lote="L-CART-1",
            cantidad=10,
            activo=True,
        )
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex,
            insumo=self.cartucho,
            cantidad_por_determinacion=Decimal("1"),
            rol="CARTUCHO",
            activo=True,
        )

    def test_una_linea_descuenta_uno(self):
        self.res.valor_obtenido = "100"
        self.res.save()
        out = egresar_por_resultado(self.res, user=self.user)
        self.assertTrue(out["ok"])
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 9)
        self.assertEqual(
            MovimientoStock.objects.filter(
                resultado_id=self.res.id, tipo=MovimientoStock.Tipo.EGRESO
            ).count(),
            1,
        )

    def _rinde(self, n, *, cantidad=4):
        self.cartucho.determinaciones_por_envase = n
        self.cartucho.save()
        self.lote.cantidad = cantidad
        self.lote.save()

    def _egresar(self, resultado=None):
        out = egresar_por_resultado(resultado or self.res, user=self.user)
        self.lote.refresh_from_db()
        return out

    def test_rendimiento_descuenta_una_determinacion(self):
        self._rinde(200)
        self.assertTrue(self._egresar()["ok"])
        self.assertEqual((self.lote.cantidad, self.lote.determinaciones_usadas), (4, 1))
        self.assertEqual(determinaciones_disponibles(self.cartucho), 799)
        mov = MovimientoStock.objects.get(resultado_id=self.res.id)
        self.assertEqual((mov.cantidad, mov.en_determinaciones), (1, True))
        # Idempotente también en determinaciones.
        self._egresar()
        self.assertEqual(determinaciones_disponibles(self.cartucho), 799)

    def test_rendimiento_agota_envase_y_lote(self):
        self._rinde(2, cantidad=2)
        self.lote.determinaciones_usadas = 1
        self.lote.save()
        self._egresar()
        self.assertEqual((self.lote.cantidad, self.lote.determinaciones_usadas), (1, 0))
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex2, insumo=self.cartucho, cantidad_por_determinacion=2
        )
        self._egresar(self.res2)
        self.assertEqual((self.lote.cantidad, self.lote.determinaciones_usadas), (0, 0))

    def test_rendimiento_fefo_reparte_entre_lotes(self):
        self._rinde(10, cantidad=1)
        self.lote.fecha_vencimiento = date(2030, 1, 1)
        self.lote.determinaciones_usadas = 9
        self.lote.save()
        otro = LoteInsumo.objects.create(
            insumo=self.cartucho, codigo_lote="L2", cantidad=1,
            fecha_vencimiento=date(2031, 1, 1),
        )
        ConsumoInsumoExamen.objects.filter(insumo=self.cartucho).update(
            cantidad_por_determinacion=3
        )
        self.assertEqual(len(self._egresar()["movimientos"]), 2)
        otro.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 0)
        self.assertEqual((otro.cantidad, otro.determinaciones_usadas), (1, 2))

    def test_rendimiento_insuficiente_no_descuenta(self):
        self._rinde(10, cantidad=0)
        out = self._egresar()
        self.assertFalse(out["ok"])
        self.assertIn("determinaciones", out["warnings"][0])

    def test_rendimiento_corregido_a_la_baja_no_resta_envases_cerrados(self):
        self._rinde(200, cantidad=3)
        self.lote.determinaciones_usadas = 180
        self.lote.save()
        self.cartucho.determinaciones_por_envase = 150
        self.cartucho.save()
        self.assertEqual(determinaciones_disponibles(self.cartucho), 300)
        self._egresar()
        self.assertEqual((self.lote.cantidad, self.lote.determinaciones_usadas), (2, 1))

    def test_alertas_ritmo_en_determinaciones(self):
        self._rinde(200, cantidad=6)
        self._egresar()
        # 1199 det. a 1/30 por día: sobra stock, no se sugiere pedir.
        self.assertNotIn(
            self.cartucho.id, [p["insumo_id"] for p in alertas()["pedidos"]]
        )
        MovimientoStock.objects.filter(resultado_id=self.res.id).update(cantidad=3000)
        ped = next(p for p in alertas()["pedidos"] if p["insumo_id"] == self.cartucho.id)
        self.assertEqual(ped["determinaciones_disponibles"], 1199)
        self.assertEqual(ped["dias_restantes_stock"], 11)
        self.assertEqual(ped["cantidad_sugerida"], 15)  # 3000 det. / 200

    def test_api_rendimiento_y_uso_del_envase_abierto(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        url_i = f"/api/lab/inventario/insumos/{self.cartucho.id}/"
        url_l = f"/api/lab/inventario/lotes/{self.lote.id}/"
        self.assertEqual(
            client.patch(url_l, {"determinaciones_usadas": 5}, format="json").status_code, 400
        )
        r = client.patch(url_i, {"determinaciones_por_envase": 100}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["determinaciones_disponibles"], 1000)
        r = client.patch(url_l, {"determinaciones_usadas": 5}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["determinaciones_disponibles"], 995)
        for url, body in (
            (url_l, {"determinaciones_usadas": 100}),
            (url_i, {"determinaciones_por_envase": 0}),
            (url_i, {"unidad": "test"}),
            (url_i, {"unidad": "ml"}),
        ):
            self.assertEqual(client.patch(url, body, format="json").status_code, 400, body)
        r = client.patch(url_l, {"cantidad": 0}, format="json")
        self.assertEqual(r.data["determinaciones_usadas"], 0)

    def test_idempotente_segunda_llamada(self):
        self.res.valor_obtenido = "100"
        self.res.save()
        egresar_por_resultado(self.res, user=self.user)
        egresar_por_resultado(self.res, user=self.user)
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 9)

    def test_sin_receta_no_descuenta(self):
        self.res2.valor_obtenido = "40"
        self.res2.save()
        out = egresar_por_resultado(self.res2, user=self.user)
        self.assertTrue(out.get("skipped"))
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 10)

    def test_dos_skus_descuenta_ambos(self):
        dil = InsumoLab.objects.create(
            codigo="CELL-PACK",
            nombre="Cellpack",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="test",
            stock_min=50,
            activo=True,
        )
        lote_dil = LoteInsumo.objects.create(
            insumo=dil, codigo_lote="CP-1", cantidad=100, activo=True
        )
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex,
            insumo=dil,
            cantidad_por_determinacion=Decimal("1"),
            rol="DILUYENTE",
            activo=True,
        )
        self.res.valor_obtenido = "12.3"
        self.res.save()
        egresar_por_resultado(self.res, user=self.user)
        self.lote.refresh_from_db()
        lote_dil.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 9)
        self.assertEqual(lote_dil.cantidad, 99)

    @override_settings(LAB_INVENTARIO_STRICT=False)
    def test_sin_stock_soft_warning(self):
        self.lote.cantidad = 0
        self.lote.save(update_fields=["cantidad"])
        self.res.valor_obtenido = "1"
        self.res.save()
        out = egresar_por_resultado(self.res, user=self.user)
        self.assertFalse(out["ok"])
        self.assertTrue(out["warnings"])

    def test_alertas_bajo_minimo_tras_egreso(self):
        self.cartucho.stock_min = 10
        self.cartucho.save(update_fields=["stock_min"])
        self.res.valor_obtenido = "90"
        self.res.save()
        egresar_por_resultado(self.res, user=self.user)
        data = alertas()
        ids = {x["insumo_id"] for x in data["bajo_minimo"]}
        self.assertIn(self.cartucho.id, ids)
        ped = {x["insumo_id"] for x in data["pedidos"]}
        self.assertIn(self.cartucho.id, ped)


class TestCargaResultadosDescuentaInventario(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="lab_carga_inv", password="x", rol="laboratorio"
        )
        self.client.force_authenticate(user=self.user)
        self.tm = TipoMuestra.objects.create(codigo="SANG_CI", nombre="Sangre CI")
        self.ex = TipoExamen.objects.create(
            codigo="CREA_CI",
            nombre="Creatinina CI",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
            requiere_muestra=False,
        )
        self.pac = Paciente.objects.create(
            nombre="Carga", apellido="Inv", dni="88112233"
        )
        self.sol = SolicitudExamen.objects.create(
            paciente=self.pac, estado="EN_PROCESO", origen_solicitud="GUARDIA"
        )
        self.sol.tipos_examen.add(self.ex)
        self.res = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.ex, valor_obtenido=""
        )
        self.insumo = InsumoLab.objects.create(
            codigo="CREA-CART",
            nombre="CREA abierto",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho",
            canal_analizador=InsumoLab.CanalAnalizador.ABIERTO,
            composicion=InsumoLab.Composicion.SOLO_A,
            stock_min=2,
            activo=True,
        )
        self.lote = LoteInsumo.objects.create(
            insumo=self.insumo, codigo_lote="AB-1", cantidad=5, activo=True
        )
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex,
            insumo=self.insumo,
            cantidad_por_determinacion=1,
            rol="CARTUCHO",
            activo=True,
        )

    def test_cargar_primera_vez_descuenta(self):
        r = self.client.post(
            f"/api/lab/solicitudes/{self.sol.id}/cargar-resultados/",
            {"resultados": [{"id": self.res.id, "valor": "1.2"}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 4)
        self.assertEqual(
            MovimientoStock.objects.filter(resultado_id=self.res.id).count(), 1
        )

    def test_segunda_carga_no_vuelve_a_descontar(self):
        self.client.post(
            f"/api/lab/solicitudes/{self.sol.id}/cargar-resultados/",
            {"resultados": [{"id": self.res.id, "valor": "1.2"}]},
            format="json",
        )
        self.client.post(
            f"/api/lab/solicitudes/{self.sol.id}/cargar-resultados/",
            {"resultados": [{"id": self.res.id, "valor": "1.4"}]},
            format="json",
        )
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.cantidad, 4)


class TestConsumoInsumoApi(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="lab_receta", password="x", rol="laboratorio"
        )
        self.client.force_authenticate(user=self.user)
        self.tm = TipoMuestra.objects.create(codigo="SANG_RC", nombre="Sangre RC")
        self.ex = TipoExamen.objects.create(
            codigo="TSH_RC",
            nombre="TSH RC",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
        )
        self.insumo = InsumoLab.objects.create(
            codigo="TSH-CART",
            nombre="TSH Finecare",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho",
            determinaciones_por_envase=25,
            activo=True,
        )

    def test_crud_receta(self):
        r = self.client.post(
            "/api/lab/inventario/consumos-examen/",
            {
                "tipo_examen": self.ex.id,
                "insumo": self.insumo.id,
                "cantidad_por_determinacion": "1",
                "rol": "CARTUCHO",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        cid = r.data["id"]
        lst = self.client.get(
            "/api/lab/inventario/consumos-examen/",
            {"tipo_examen_id": self.ex.id},
        )
        self.assertEqual(lst.status_code, status.HTTP_200_OK)
        results = lst.data.get("results", lst.data)
        self.assertTrue(any(x["id"] == cid for x in results))
        d = self.client.delete(f"/api/lab/inventario/consumos-examen/{cid}/")
        self.assertEqual(d.status_code, status.HTTP_204_NO_CONTENT)

    def test_consumo_exige_rendimiento_si_cuenta_en_envases(self):
        self.insumo.determinaciones_por_envase = None
        for unidad, esperado in (("caja", 400), ("test", 201)):
            with self.subTest(unidad=unidad):
                self.insumo.unidad = unidad
                self.insumo.save()
                r = self.client.post(
                    "/api/lab/inventario/consumos-examen/",
                    {"tipo_examen": self.ex.id, "insumo": self.insumo.id},
                    format="json",
                )
                self.assertEqual(r.status_code, esperado, r.data)

    def test_alta_exige_rendimiento_si_cuenta_en_envases(self):
        url = "/api/lab/inventario/insumos/"
        for unidad, det, tipo, esperado in (
            ("cartucho", None, "REACTIVO", 400),
            ("caja", None, "REACTIVO", 400),
            ("pack", None, "REACTIVO", 400),
            ("kit", None, "REACTIVO", 400),
            ("caja", 60, "REACTIVO", 201),
            ("test", None, "REACTIVO", 201),
            ("ml", None, "REACTIVO", 201),
            ("caja", None, "TUBO", 201),
        ):
            with self.subTest(unidad=unidad, det=det, tipo=tipo):
                r = self.client.post(
                    url,
                    {
                        "codigo": f"{tipo}-{unidad}-{det}",
                        "nombre": "X",
                        "tipo": tipo,
                        "unidad": unidad,
                        "determinaciones_por_envase": det,
                    },
                    format="json",
                )
                self.assertEqual(r.status_code, esperado, r.data)

    def test_reactivo_previo_sin_rendimiento_admite_otros_cambios(self):
        InsumoLab.objects.filter(pk=self.insumo.pk).update(determinaciones_por_envase=None)
        url = f"/api/lab/inventario/insumos/{self.insumo.id}/"
        for body, esperado in (
            ({"ref_comercial": "W1"}, 200),
            ({"unidad": "kit"}, 400),
            ({"activo": False}, 200),
        ):
            with self.subTest(body=body):
                r = self.client.patch(url, body, format="json")
                self.assertEqual(r.status_code, esperado, r.data)

    def test_consumo_solo_reactivo_permitido(self):
        r = self.client.post(
            "/api/lab/inventario/consumos-examen/",
            {
                "tipo_examen": self.ex.id,
                "insumo": self.insumo.id,
                "cantidad_por_determinacion": "1",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)

    def test_consumo_rechaza_insumo_no_reactivo(self):
        for tipo, codigo in (
            (InsumoLab.Tipo.TUBO, "TUBO-RC"),
            (InsumoLab.Tipo.MEDIO, "MEDIO-RC"),
            (InsumoLab.Tipo.OTRO, "OTRO-RC"),
        ):
            with self.subTest(tipo=tipo):
                otro = InsumoLab.objects.create(
                    codigo=codigo,
                    nombre=f"No reactivo {tipo}",
                    tipo=tipo,
                    unidad="u",
                    activo=True,
                )
                r = self.client.post(
                    "/api/lab/inventario/consumos-examen/",
                    {
                        "tipo_examen": self.ex.id,
                        "insumo": otro.id,
                        "cantidad_por_determinacion": "1",
                        "activo": True,
                    },
                    format="json",
                )
                self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST, r.data)
                self.assertIn("insumo", r.data)

    def test_consumo_cantidad_positiva_ok(self):
        r = self.client.post(
            "/api/lab/inventario/consumos-examen/",
            {
                "tipo_examen": self.ex.id,
                "insumo": self.insumo.id,
                "cantidad_por_determinacion": "0.5",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)

    def test_consumo_rechaza_cantidad_cero(self):
        r = self.client.post(
            "/api/lab/inventario/consumos-examen/",
            {
                "tipo_examen": self.ex.id,
                "insumo": self.insumo.id,
                "cantidad_por_determinacion": "0",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST, r.data)
        self.assertIn("cantidad_por_determinacion", r.data)

    def test_consumo_rechaza_cantidad_negativa(self):
        r = self.client.post(
            "/api/lab/inventario/consumos-examen/",
            {
                "tipo_examen": self.ex.id,
                "insumo": self.insumo.id,
                "cantidad_por_determinacion": "-1",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST, r.data)
        self.assertIn("cantidad_por_determinacion", r.data)


class TestInsumoRefComercial(TestCase):
    """Ticket A: REF comercial opcional; no toca CRE/GLU legacy ni QC."""

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="lab_ref", password="x", rol="laboratorio"
        )
        self.client.force_authenticate(user=self.user)

    def test_crear_reactivo_con_ref_comercial(self):
        r = self.client.post(
            "/api/lab/inventario/insumos/",
            {
                "codigo": "R-1008149",
                "nombre": "Wiener Creatinina enzimática",
                "tipo": "REACTIVO",
                "unidad": "cartucho",
                "determinaciones_por_envase": 200,
                "ref_comercial": "1008149",
                "proveedor": "Wiener",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        self.assertEqual(r.data["ref_comercial"], "1008149")
        self.assertEqual(r.data["codigo"], "R-1008149")
        obj = InsumoLab.objects.get(pk=r.data["id"])
        self.assertEqual(obj.ref_comercial, "1008149")

    def test_ref_comercial_vacio_en_legacy(self):
        legacy = InsumoLab.objects.create(
            codigo="CRE",
            nombre="CREATININA COLORIMETRICA",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho",
            proveedor="PHARMACORP",
            activo=True,
        )
        self.assertEqual(legacy.ref_comercial, "")
        r = self.client.get(f"/api/lab/inventario/insumos/{legacy.id}/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertEqual(r.data.get("ref_comercial") or "", "")

    def test_patch_ref_sin_cambiar_codigo(self):
        ins = InsumoLab.objects.create(
            codigo="R-W216",
            nombre="Finecare panel cardíaco",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="test",
            activo=True,
        )
        r = self.client.patch(
            f"/api/lab/inventario/insumos/{ins.id}/",
            {"ref_comercial": "W216"},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        ins.refresh_from_db()
        self.assertEqual(ins.codigo, "R-W216")
        self.assertEqual(ins.ref_comercial, "W216")

    def test_permite_misma_ref_en_dos_skus_sin_unique_global(self):
        InsumoLab.objects.create(
            codigo="R-W216-A",
            nombre="Panel W216 A",
            tipo=InsumoLab.Tipo.REACTIVO,
            ref_comercial="W216",
            activo=True,
        )
        InsumoLab.objects.create(
            codigo="R-W216-B",
            nombre="Panel W216 B",
            tipo=InsumoLab.Tipo.REACTIVO,
            ref_comercial="W216",
            activo=True,
        )
        self.assertEqual(
            InsumoLab.objects.filter(ref_comercial="W216").count(), 2
        )
