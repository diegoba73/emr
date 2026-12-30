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
        # Defensa del cálculo ante datos previos: la API ya no deja guardar este estado.
        self._rinde(200, cantidad=3)
        self.lote.determinaciones_usadas = 180
        self.lote.save()
        InsumoLab.objects.filter(pk=self.cartucho.pk).update(determinaciones_por_envase=150)
        self.cartucho.refresh_from_db()
        self.assertEqual(determinaciones_disponibles(self.cartucho), 300)
        self._egresar()
        self.assertEqual((self.lote.cantidad, self.lote.determinaciones_usadas), (2, 1))

    def test_fraccion_de_receta_redondea_hacia_arriba(self):
        # La receta se conserva; el descuento efectivo es entero (0,5 det. → 1 det.).
        self._rinde(100)
        ConsumoInsumoExamen.objects.filter(insumo=self.cartucho).update(
            cantidad_por_determinacion=Decimal("0.5")
        )
        self._egresar()
        self.assertEqual(MovimientoStock.objects.get(resultado_id=self.res.id).cantidad, 1)
        self.assertEqual(self.lote.determinaciones_usadas, 1)

    def test_alertas_ritmo_en_determinaciones(self):
        self._rinde(200, cantidad=6)
        self._egresar()
        # 1199 det. a 1/30 por día: sobra stock, no se sugiere pedir.
        self.assertNotIn(
            self.cartucho.id, [p["insumo_id"] for p in alertas()["pedidos"]]
        )
        # 3000 det. desde hace 30 días (primer egreso incluido): 100 det./día.
        from datetime import timedelta

        from django.utils import timezone

        MovimientoStock.objects.filter(resultado_id=self.res.id).update(
            cantidad=3000, created_at=timezone.now() - timedelta(days=29)
        )
        ped = next(p for p in alertas()["pedidos"] if p["insumo_id"] == self.cartucho.id)
        self.assertEqual(ped["determinaciones_disponibles"], 1199)
        self.assertEqual(ped["dias_restantes_stock"], 11)
        self.assertEqual(ped["dias_consumo"], 30)
        # Cubrir 30 días: 3000 − 1199 = 1801 det. → 10 envases de 200 (hacia arriba).
        self.assertEqual(ped["cantidad_sugerida"], 10)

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


class _BaseInventarioApi(TestCase):
    """Reactivo de 100 det. / envase con un lote de 4 envases y un ensayo vinculado."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="lab_conc", password="x", rol="laboratorio"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.tm = TipoMuestra.objects.create(codigo="SANG_CONC", nombre="Sangre CONC")
        self.ex = TipoExamen.objects.create(
            codigo="GLU_CONC",
            nombre="Glucosa CONC",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
        )
        self.ex_otro = TipoExamen.objects.create(
            codigo="URE_CONC",
            nombre="Urea CONC",
            tipo_muestra_requerida=self.tm,
            tipo_resultado="NUMERICO",
        )
        self.pac = Paciente.objects.create(nombre="Conc", apellido="Test", dni="99112244")
        self.sol = SolicitudExamen.objects.create(
            paciente=self.pac, estado="EN_PROCESO", origen_solicitud="GUARDIA"
        )
        self.sol.tipos_examen.add(self.ex)
        self.reactivo = InsumoLab.objects.create(
            codigo="GLU-100",
            nombre="Glucosa 100 det.",
            tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho",
            stock_min=2,
            determinaciones_por_envase=100,
            activo=True,
        )
        self.lote = LoteInsumo.objects.create(
            insumo=self.reactivo, codigo_lote="L-100", cantidad=4, activo=True
        )
        ConsumoInsumoExamen.objects.create(
            tipo_examen=self.ex, insumo=self.reactivo, cantidad_por_determinacion=1
        )
        self.url_lote = f"/api/lab/inventario/lotes/{self.lote.id}/"
        self.url_reactivo = f"/api/lab/inventario/insumos/{self.reactivo.id}/"

    def _resultado_cargado(self):
        res = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.ex, valor_obtenido="90"
        )
        egresar_por_resultado(res, user=self.user)
        self.lote.refresh_from_db()
        return res

    def _estado(self):
        self.lote.refresh_from_db()
        return (self.lote.cantidad, self.lote.determinaciones_usadas)

    def _set_lote(self, **campos):
        LoteInsumo.objects.filter(pk=self.lote.pk).update(**campos)
        self.lote.refresh_from_db()


class TestEdicionLoteSinPisarConsumos(_BaseInventarioApi):
    def test_patch_de_fecha_no_repone_el_envase_agotado(self):
        # 1 envase con 99/100: la última det. agota el lote mientras alguien edita la fecha.
        self._set_lote(cantidad=1, determinaciones_usadas=99)
        self._resultado_cargado()
        self.assertEqual(self._estado(), (0, 0))
        r = self.client.patch(self.url_lote, {"fecha_vencimiento": "2031-01-01"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self._estado(), (0, 0))
        self.assertEqual(str(self.lote.fecha_vencimiento), "2031-01-01")
        # Sin cambio de stock no hay ajuste.
        self.assertFalse(MovimientoStock.objects.filter(tipo=MovimientoStock.Tipo.AJUSTE).exists())

    def test_guardado_con_instancia_vieja_solo_escribe_lo_enviado(self):
        from laboratorio.serializers_inventario import LoteInsumoSerializer

        vieja = LoteInsumo.objects.get(pk=self.lote.pk)  # leída antes del egreso
        self._resultado_cargado()
        ser = LoteInsumoSerializer(vieja, data={"ubicacion": "Heladera 2"}, partial=True)
        self.assertTrue(ser.is_valid(), ser.errors)
        ser.save()
        self.assertEqual(self._estado(), (4, 1))
        self.assertEqual(self.lote.ubicacion, "Heladera 2")

    def test_edicion_manual_con_stock_obsoleto_da_409(self):
        self._set_lote(determinaciones_usadas=5)
        self._resultado_cargado()  # ahora 6 usadas
        r = self.client.patch(
            self.url_lote,
            {"determinaciones_usadas": 5, "cantidad_leida": 4, "determinaciones_usadas_leidas": 5},
            format="json",
        )
        self.assertEqual(r.status_code, 409, r.data)
        self.assertEqual(self._estado(), (4, 6))

    def test_edicion_manual_vigente_queda_como_ajuste_sin_tocar_historial(self):
        res = self._resultado_cargado()
        egreso = MovimientoStock.objects.get(resultado_id=res.id)
        r = self.client.patch(
            self.url_lote,
            {
                "cantidad": 3,
                "determinaciones_usadas": 10,
                "cantidad_leida": 4,
                "determinaciones_usadas_leidas": 1,
            },
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self._estado(), (3, 10))
        ajuste = MovimientoStock.objects.get(tipo=MovimientoStock.Tipo.AJUSTE)
        self.assertEqual(ajuste.cantidad, 3)
        self.assertEqual(ajuste.usuario, self.user)
        self.assertIn("envases 4→3, det. usadas 1→10", ajuste.motivo)
        egreso_db = MovimientoStock.objects.get(pk=egreso.pk)
        self.assertEqual(
            (egreso_db.cantidad, egreso_db.en_determinaciones, egreso_db.lote_id),
            (1, True, self.lote.id),
        )

    def test_usadas_en_lote_vacio_no_se_aceptan(self):
        self._set_lote(cantidad=0)
        r = self.client.patch(self.url_lote, {"determinaciones_usadas": 5}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertEqual(self._estado(), (0, 0))
        # Reset al agotar: cantidad 0 explícita deja el envase abierto en 0.
        self._set_lote(cantidad=2, determinaciones_usadas=7)
        r = self.client.patch(
            self.url_lote, {"cantidad": 0, "determinaciones_usadas": 5}, format="json"
        )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self._estado(), (0, 0))
        # Un envase nuevo rinde completo.
        r = self.client.post(
            "/api/lab/inventario/movimientos/",
            {"lote_id": self.lote.id, "tipo": "INGRESO", "cantidad": 1},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(determinaciones_disponibles(self.reactivo), 100)

    def test_reasignar_lote_con_envase_abierto_a_producto_sin_rendimiento(self):
        sin_rend = InsumoLab.objects.create(
            codigo="ML-1", nombre="Diluyente", tipo=InsumoLab.Tipo.REACTIVO, unidad="ml"
        )
        otro_rend = InsumoLab.objects.create(
            codigo="GLU-50", nombre="Glucosa 50", tipo=InsumoLab.Tipo.REACTIVO,
            unidad="kit", determinaciones_por_envase=50,
        )
        self._set_lote(determinaciones_usadas=60)
        for insumo, esperado in ((sin_rend, 400), (otro_rend, 400)):
            with self.subTest(insumo=insumo.codigo):
                # Det. usadas omitida: se valida la que ya tiene el lote.
                r = self.client.patch(self.url_lote, {"insumo": insumo.id}, format="json")
                self.assertEqual(r.status_code, esperado, r.data)
        self._set_lote(determinaciones_usadas=20)
        r = self.client.patch(self.url_lote, {"insumo": otro_rend.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)


class TestReasignacionYAltaDeLotes(_BaseInventarioApi):
    def setUp(self):
        super().setUp()
        self.otro = InsumoLab.objects.create(
            codigo="GLU-B", nombre="Glucosa B", tipo=InsumoLab.Tipo.REACTIVO,
            unidad="cartucho", determinaciones_por_envase=200,
        )

    def test_lote_con_movimientos_no_cambia_de_producto(self):
        res = self._resultado_cargado()
        r = self.client.patch(self.url_lote, {"insumo": self.otro.id}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn("insumo", r.data)
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.insumo_id, self.reactivo.id)
        mov = MovimientoStock.objects.get(resultado_id=res.id)
        self.assertEqual((mov.lote_id, mov.cantidad), (self.lote.id, 1))
        # Otros cambios del mismo lote siguen permitidos.
        r = self.client.patch(self.url_lote, {"ubicacion": "Heladera"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def test_lote_sin_movimientos_se_reasigna_con_validaciones(self):
        r = self.client.patch(self.url_lote, {"insumo": self.otro.id}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.lote.refresh_from_db()
        self.assertEqual(self.lote.insumo_id, self.otro.id)

    def test_rendimiento_bajado_rechaza_alta_y_reasignacion_con_180_usadas(self):
        # B bajó a 150 (confirmado antes de validar): un lote con 180 usadas no entra en B.
        r = self.client.patch(
            f"/api/lab/inventario/insumos/{self.otro.id}/",
            {"determinaciones_por_envase": 150}, format="json",
        )
        self.assertEqual(r.status_code, 200, r.data)
        r = self.client.post(
            "/api/lab/inventario/lotes/",
            {"insumo": self.otro.id, "codigo_lote": "B-1", "cantidad": 2,
             "determinaciones_usadas": 180},
            format="json",
        )
        self.assertEqual(r.status_code, 400, r.data)
        InsumoLab.objects.filter(pk=self.reactivo.pk).update(determinaciones_por_envase=200)
        self._set_lote(determinaciones_usadas=180)
        r = self.client.patch(self.url_lote, {"insumo": self.otro.id}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertFalse(LoteInsumo.objects.filter(insumo=self.otro).exists())

    def test_alta_y_edicion_bloquean_producto_antes_que_lote(self):
        from unittest import mock

        from laboratorio import views_inventario

        with mock.patch.object(
            views_inventario, "_bloquear_insumos", wraps=views_inventario._bloquear_insumos
        ) as bloqueo:
            self.client.post(
                "/api/lab/inventario/lotes/",
                {"insumo": self.otro.id, "codigo_lote": "B-2", "cantidad": 1},
                format="json",
            )
            self.client.patch(self.url_lote, {"insumo": self.otro.id}, format="json")
        self.assertEqual(bloqueo.call_args_list[0].args, (self.otro.id,))
        self.assertEqual(bloqueo.call_args_list[1].args, (self.reactivo.id, self.otro.id))


class TestCambioDeRendimientoConEnvaseAbierto(_BaseInventarioApi):
    def setUp(self):
        super().setUp()
        InsumoLab.objects.filter(pk=self.reactivo.pk).update(determinaciones_por_envase=200)
        self._set_lote(cantidad=3, determinaciones_usadas=180)

    def test_bajar_rendimiento_debajo_de_lo_usado_se_rechaza(self):
        antes = alertas()
        r = self.client.patch(self.url_reactivo, {"determinaciones_por_envase": 150}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn("L-100", str(r.data["determinaciones_por_envase"]))
        self.reactivo.refresh_from_db()
        self.assertEqual(self.reactivo.determinaciones_por_envase, 200)
        # Disponibilidad, stock mínimo y pedidos siguen como antes.
        self.assertEqual(determinaciones_disponibles(self.reactivo), 420)
        self.assertEqual(alertas(), antes)
        # FEFO sigue descontando del envase abierto.
        self._resultado_cargado()
        self.assertEqual(self._estado(), (3, 181))

    def test_conciliado_el_envase_abierto_se_puede_bajar(self):
        r = self.client.patch(
            self.url_lote,
            {"cantidad": 2, "determinaciones_usadas": 0, "cantidad_leida": 3,
             "determinaciones_usadas_leidas": 180},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.data)
        r = self.client.patch(self.url_reactivo, {"determinaciones_por_envase": 150}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["determinaciones_disponibles"], 300)

    def test_cambio_compatible_conserva_lo_usado(self):
        self._set_lote(determinaciones_usadas=100)
        r = self.client.patch(self.url_reactivo, {"determinaciones_por_envase": 150}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self._estado(), (3, 100))
        self.assertEqual(r.data["determinaciones_disponibles"], 350)

    def test_sin_rendimiento_no_deja_usadas_huerfanas(self):
        for body in (
            {"unidad": "test", "determinaciones_por_envase": None},
            {"unidad": "ml", "determinaciones_por_envase": None},
            {"tipo": "OTRO", "determinaciones_por_envase": None},
        ):
            with self.subTest(body=body):
                r = self.client.patch(self.url_reactivo, body, format="json")
                self.assertEqual(r.status_code, 400, r.data)
        self.reactivo.refresh_from_db()
        self.assertEqual(
            (self.reactivo.unidad, self.reactivo.determinaciones_por_envase), ("cartucho", 200)
        )
        # Sin envase abierto, pasar a test es un cambio de unidad permitido.
        self._set_lote(determinaciones_usadas=0)
        r = self.client.patch(
            self.url_reactivo, {"unidad": "test", "determinaciones_por_envase": None}, format="json"
        )
        self.assertEqual(r.status_code, 200, r.data)

    def test_lote_inactivo_tambien_cuenta(self):
        self._set_lote(activo=False)
        r = self.client.patch(self.url_reactivo, {"determinaciones_por_envase": 150}, format="json")
        self.assertEqual(r.status_code, 400, r.data)


class TestReactivoPrevioSinRendimiento(_BaseInventarioApi):
    def setUp(self):
        super().setUp()
        InsumoLab.objects.filter(pk=self.reactivo.pk).update(determinaciones_por_envase=None)
        self.reactivo.refresh_from_db()
        self.vinculo = ConsumoInsumoExamen.objects.get(insumo=self.reactivo)
        self.url_vinculo = f"/api/lab/inventario/consumos-examen/{self.vinculo.id}/"

    def test_reenviar_el_formulario_completo_con_otra_ref(self):
        r = self.client.patch(
            self.url_reactivo,
            {
                "codigo": "GLU-100",
                "nombre": "Glucosa (nueva REF)",
                "tipo": "REACTIVO",
                "unidad": "cartucho",
                "determinaciones_por_envase": None,
                "ref_comercial": "W-NUEVA",
                "activo": True,
            },
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["ref_comercial"], "W-NUEVA")

    def test_cambio_real_de_unidad_a_envases_exige_rendimiento(self):
        for unidad, esperado in (("Cartucho", 200), ("kit", 400)):
            with self.subTest(unidad=unidad):
                r = self.client.patch(self.url_reactivo, {"unidad": unidad}, format="json")
                self.assertEqual(r.status_code, esperado, r.data)
        test = InsumoLab.objects.create(
            codigo="T-1", nombre="Tests sueltos", tipo=InsumoLab.Tipo.REACTIVO, unidad="test"
        )
        r = self.client.patch(
            f"/api/lab/inventario/insumos/{test.id}/", {"unidad": "caja"}, format="json"
        )
        self.assertEqual(r.status_code, 400, r.data)

    def test_reactivar_reactivo_con_vinculos_exige_rendimiento(self):
        InsumoLab.objects.filter(pk=self.reactivo.pk).update(activo=False)
        r = self.client.patch(self.url_reactivo, {"activo": True}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.vinculo.delete()
        r = self.client.patch(self.url_reactivo, {"activo": True}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def test_vinculo_previo_admite_cambios_inocuos_y_sigue_descontando(self):
        for body in (
            {"cantidad_por_determinacion": "2", "rol": "CARTUCHO"},
            # React reenvía ensayo e insumo sin cambiarlos.
            {"tipo_examen": self.ex.id, "insumo": self.reactivo.id, "rol": "X"},
            {"activo": False},
        ):
            with self.subTest(body=body):
                r = self.client.patch(self.url_vinculo, body, format="json")
                self.assertEqual(r.status_code, 200, r.data)
        ConsumoInsumoExamen.objects.filter(pk=self.vinculo.pk).update(activo=True)
        self._resultado_cargado()
        self.assertEqual(self._estado(), (2, 0))  # receta 2 → dos envases enteros

    def test_vinculo_previo_no_se_reasigna_ni_reactiva_sin_rendimiento(self):
        # Insumo omitido: se valida el reactivo que ya tiene el vínculo.
        r = self.client.patch(self.url_vinculo, {"tipo_examen": self.ex_otro.id}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.assertIn("insumo", r.data)
        ConsumoInsumoExamen.objects.filter(pk=self.vinculo.pk).update(activo=False)
        r = self.client.patch(self.url_vinculo, {"activo": True}, format="json")
        self.assertEqual(r.status_code, 400, r.data)
        self.vinculo.refresh_from_db()
        self.assertEqual((self.vinculo.tipo_examen_id, self.vinculo.activo), (self.ex.id, False))


class TestMigracion0081Retrocompatible(TestCase):
    """El código previo a 0081 inserta filas sin las columnas nuevas (DEFAULT por 0082)."""

    @staticmethod
    def _campos(modulo, operacion):
        import importlib

        mig = importlib.import_module(f"laboratorio.migrations.{modulo}")
        return mig.Migration, {
            op.name: op.field
            for op in mig.Migration.operations
            if op.__class__.__name__ == operacion
        }

    def test_0081_queda_como_se_aplico(self):
        # Ya aplicada en bases locales: no se edita; el DEFAULT lo agrega 0082.
        _, campos = self._campos("0081_determinaciones_por_envase", "AddField")
        self.assertTrue(campos["determinaciones_por_envase"].null)
        for nombre in ("determinaciones_usadas", "en_determinaciones"):
            self.assertFalse(campos[nombre].has_db_default(), nombre)

    def test_0082_agrega_default_en_bd_sin_tocar_datos(self):
        mig, campos = self._campos("0082_db_default_determinaciones", "AlterField")
        self.assertEqual(
            mig.dependencies, [("laboratorio", "0081_determinaciones_por_envase")]
        )
        # Solo AlterField de esquema: ni RunPython ni RunSQL.
        self.assertEqual(
            {op.__class__.__name__ for op in mig.operations}, {"AlterField"}
        )
        self.assertEqual(campos["determinaciones_usadas"].db_default, 0)
        self.assertIs(campos["en_determinaciones"].db_default, False)

    def test_modelos_sin_migracion_pendiente(self):
        from io import StringIO

        from django.conf import settings
        from django.core.management import call_command

        modulos = getattr(settings, "MIGRATION_MODULES", {}) or {}
        if "laboratorio" in modulos and modulos["laboratorio"] is None:
            self.skipTest("Corrida con --nomigrations: no hay grafo de migraciones.")
        out = StringIO()
        try:
            call_command(
                "makemigrations", "laboratorio", check=True, dry_run=True, stdout=out
            )
        except SystemExit:
            self.fail(f"Modelos de laboratorio sin migración: {out.getvalue()}")

    def test_insert_sin_columnas_nuevas(self):
        from django.db import connection
        from django.utils import timezone

        insumo = InsumoLab.objects.create(
            codigo="OLD-1", nombre="Previo", tipo=InsumoLab.Tipo.REACTIVO, unidad="cartucho"
        )
        ahora = timezone.now()
        lote_t = LoteInsumo._meta.db_table
        mov_t = MovimientoStock._meta.db_table
        with connection.cursor() as cur:
            cur.execute(
                f"INSERT INTO {lote_t} (insumo_id, codigo_lote, cantidad, fecha_vencimiento, "
                "ubicacion, activo, created_at, updated_at) VALUES (%s, %s, %s, NULL, '', %s, %s, %s)",
                [insumo.id, "OLD-L", 3, True, ahora, ahora],
            )
        lote = LoteInsumo.objects.get(codigo_lote="OLD-L")
        self.assertEqual(lote.determinaciones_usadas, 0)
        with connection.cursor() as cur:
            cur.execute(
                f"INSERT INTO {mov_t} (tipo, lote_id, cantidad, motivo, usuario_id, muestra_id, "
                "siembra_id, resultado_id, created_at) VALUES (%s, %s, %s, '', NULL, NULL, NULL, "
                "NULL, %s)",
                ["EGRESO", lote.id, 1, ahora],
            )
        self.assertIs(MovimientoStock.objects.get(lote=lote).en_determinaciones, False)
