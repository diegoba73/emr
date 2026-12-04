"""PROBNP/DDIM: una determinación por internación activa; aviso soft, no bloqueo."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from internacion.models import Cama, Internacion, Sector
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.restricciones_frecuencia import (
    alertas_frecuencia_para_solicitud,
    assert_puede_agregar_ensayos,
    origen_exige_bloqueo_frecuencia,
    paciente_tiene_codigo_en_internacion_activa,
    paciente_tiene_probnp_reciente,
)
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()


class TestRestriccionProbnpFrecuencia(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="adm_probnp",
            email="adm-probnp@t.com",
            password="x",
            rol="admin",
            is_staff=True,
        )
        self.medico_user = User.objects.create_user(
            username="med_probnp",
            email="med-probnp@t.com",
            password="x",
            rol="medico",
        )
        self.lab = User.objects.create_user(
            username="lab_probnp",
            email="lab-probnp@t.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.bio = User.objects.create_user(
            username="bio_probnp",
            email="bio-probnp@t.com",
            password="x",
            rol="bioquimico",
            is_staff=True,
        )
        self.paciente = Paciente.objects.create(
            dni="9012001", nombre="P", apellido="Probnp"
        )
        esp = Especialidad.objects.create(nombre="Esp Probnp")
        self.medico = Medico.objects.create(
            user=self.medico_user,
            nombre="Dr",
            apellido="Probnp",
            matricula="M-PBNP",
            especialidad=esp,
            ambito_atencion=Medico.AMBITO_COMPLETO,
        )
        tm, _ = TipoMuestra.objects.get_or_create(
            codigo="SANGRE_EDTA",
            defaults={"nombre": "Sangre EDTA", "activo": True},
        )
        self.probnp, _ = TipoExamen.objects.get_or_create(
            codigo="PROBNP",
            defaults={
                "nombre": "Pro-BNP",
                "unidad_default": "pg/mL",
                "tipo_muestra_requerida": tm,
                "precio": 1,
                "activo": True,
            },
        )
        if self.probnp.tipo_muestra_requerida_id != tm.pk:
            self.probnp.tipo_muestra_requerida = tm
            self.probnp.save(update_fields=["tipo_muestra_requerida"])
        self.ddim, _ = TipoExamen.objects.get_or_create(
            codigo="DDIM",
            defaults={
                "nombre": "Dímero D",
                "unidad_default": "ng/mL",
                "tipo_muestra_requerida": tm,
                "precio": 1,
                "activo": True,
            },
        )
        self.glu = TipoExamen.objects.create(
            codigo="GLU_PBNP",
            nombre="Glucosa PBNP",
            unidad_default="mg/dL",
            tipo_muestra_requerida=tm,
            precio=1,
            activo=True,
        )
        self._sector_n = 0

    def _crear_internacion(self, *, ingreso_hace_dias=2, activa=True):
        self._sector_n += 1
        sector = Sector.objects.create(
            nombre=f"UCE-PBNP-{self._sector_n}", activo=True
        )
        cama = Cama.objects.create(
            nombre=f"C-PBNP-{self._sector_n}",
            sector=sector,
            estado="DISPONIBLE",
            activo=True,
        )
        internacion = Internacion.objects.create(
            paciente=self.paciente,
            cama=cama,
            activo=True,
        )
        ingreso = timezone.now() - timedelta(days=ingreso_hace_dias)
        updates = {"fecha_ingreso": ingreso}
        if not activa:
            updates["activo"] = False
            updates["fecha_alta"] = timezone.now() - timedelta(days=1)
        Internacion.objects.filter(pk=internacion.pk).update(**updates)
        if not activa:
            Cama.objects.filter(pk=cama.pk).update(estado="DISPONIBLE")
        internacion.refresh_from_db()
        return internacion

    def _cerrar_internacion(self, internacion):
        Internacion.objects.filter(pk=internacion.pk).update(
            activo=False,
            fecha_alta=timezone.now() - timedelta(hours=1),
        )
        if internacion.cama_id:
            Cama.objects.filter(pk=internacion.cama_id).update(estado="DISPONIBLE")
        internacion.refresh_from_db()
        return internacion

    def _orden_con(self, tipo, *, dias_atras=0, origen="INTERNACION_UCO"):
        dias = dias_atras or 1
        fecha_toma = timezone.localdate() - timedelta(days=dias)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=origen,
            estado="PENDIENTE",
            fecha_programada_toma=fecha_toma,
            material_pedido="SANGRE",
        )
        sol.tipos_examen.add(tipo)
        ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=tipo, valor_obtenido=""
        )
        if dias_atras:
            SolicitudExamen.objects.filter(pk=sol.pk).update(
                fecha_solicitud=timezone.now() - timedelta(days=dias_atras)
            )
            sol.refresh_from_db()
        return sol

    def _orden_actual(self, tipo, *, origen="INTERNACION_UCO"):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=origen,
            estado="PENDIENTE",
            fecha_programada_toma=timezone.localdate(),
            material_pedido="SANGRE",
        )
        sol.tipos_examen.add(tipo)
        ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=tipo, valor_obtenido=""
        )
        return sol

    def _pedido_completo(self, user, examenes_ids, *, origen="GUARDIA"):
        self.client.force_authenticate(user=user)
        return self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.paciente.pk,
                "medico_id": self.medico.pk,
                "origen_solicitud": origen,
                "fecha_programada_toma": timezone.localdate().isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": examenes_ids,
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )

    def test_origen_clasificacion_conservada(self):
        self.assertTrue(origen_exige_bloqueo_frecuencia("GUARDIA"))
        self.assertTrue(origen_exige_bloqueo_frecuencia("INTERNACION_UCO"))
        self.assertFalse(origen_exige_bloqueo_frecuencia("AMBULATORIO_CEHTA"))
        self.assertFalse(origen_exige_bloqueo_frecuencia("EXTERNO_ICPL"))

    def test_helper_detecta_pedido_en_misma_internacion(self):
        self._crear_internacion(ingreso_hace_dias=5)
        self._orden_con(self.probnp, dias_atras=2)
        self.assertTrue(paciente_tiene_probnp_reciente(self.paciente.pk))
        self.assertTrue(
            paciente_tiene_codigo_en_internacion_activa(self.paciente.pk, "PROBNP")
        )

    def test_helper_sin_internacion_activa_no_alerta(self):
        self._orden_con(self.probnp, dias_atras=2, origen="AMBULATORIO_CEHTA")
        self.assertFalse(paciente_tiene_probnp_reciente(self.paciente.pk))

    def test_assert_no_bloquea_medico_guardia(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        assert_puede_agregar_ensayos(
            self.medico_user,
            self.paciente.pk,
            [self.probnp.pk],
            origen_solicitud="GUARDIA",
        )

    def test_assert_ambulatorio_no_bloquea(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        assert_puede_agregar_ensayos(
            self.medico_user,
            self.paciente.pk,
            [self.probnp.pk],
            origen_solicitud="AMBULATORIO_CEHTA",
        )

    def test_assert_lab_exento_guardia(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        assert_puede_agregar_ensayos(
            self.lab,
            self.paciente.pk,
            [self.probnp.pk],
            origen_solicitud="GUARDIA",
        )

    def test_medico_pedido_completo_guardia_rechaza_por_catalogo_no_frecuencia(self):
        """PROBNP no está en el modal/allowlist de guardia; eso sí bloquea (no la OS)."""
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        r = self._pedido_completo(self.medico_user, [self.probnp.pk], origen="GUARDIA")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        detail = str(r.data).lower()
        self.assertIn("guardia solo se pueden pedir", detail)
        self.assertNotIn("obra social", detail)

    def test_medico_pedido_completo_ambulatorio_ok(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        r = self._pedido_completo(
            self.medico_user, [self.probnp.pk], origen="AMBULATORIO_CEHTA"
        )
        self.assertIn(r.status_code, (status.HTTP_200_OK, status.HTTP_201_CREATED), r.data)

    def test_agregar_examenes_medico_internacion_ok(self):
        self._crear_internacion()
        abierta = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="INTERNACION_UCO",
            estado="PENDIENTE",
            fecha_programada_toma=timezone.localdate(),
            material_pedido="SANGRE",
        )
        abierta.tipos_examen.add(self.glu)
        ResultadoExamen.objects.create(
            solicitud=abierta, tipo_examen=self.glu, valor_obtenido=""
        )
        self._orden_con(self.probnp, dias_atras=1)
        self.client.force_authenticate(user=self.medico_user)
        r = self.client.post(
            f"/api/lab/solicitudes/{abierta.pk}/agregar-examenes/",
            {"examenes_ids": [self.probnp.pk], "paneles_ids": []},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)

    def test_alerta_probnp_segunda_en_misma_internacion(self):
        self._crear_internacion(ingreso_hace_dias=5)
        self._orden_con(self.probnp, dias_atras=2)
        actual = self._orden_actual(self.probnp, origen="INTERNACION_UCE")
        alertas = alertas_frecuencia_para_solicitud(actual)
        self.assertTrue(
            any(
                a["codigo"] == "PROBNP"
                and "internación" in (a["mensaje"] or "").lower()
                for a in alertas
            )
        )

    def test_sin_alerta_probnp_en_internacion_distinta(self):
        previa = self._crear_internacion(ingreso_hace_dias=10)
        self._orden_con(self.probnp, dias_atras=8)
        self._cerrar_internacion(previa)
        self._crear_internacion(ingreso_hace_dias=1)
        actual = self._orden_actual(self.probnp, origen="INTERNACION_UCO")
        self.assertFalse(
            any(a["codigo"] == "PROBNP" for a in alertas_frecuencia_para_solicitud(actual))
        )

    def test_alerta_ddim_segunda_en_misma_internacion(self):
        self._crear_internacion(ingreso_hace_dias=4)
        self._orden_con(self.ddim, dias_atras=1)
        actual = self._orden_actual(self.ddim, origen="INTERNACION_UCE")
        alertas = alertas_frecuencia_para_solicitud(actual)
        self.assertTrue(
            any(
                a["codigo"] == "DDIM"
                and "internación" in (a["mensaje"] or "").lower()
                for a in alertas
            )
        )

    def test_sin_alerta_ddim_en_internacion_distinta(self):
        previa = self._crear_internacion(ingreso_hace_dias=12)
        self._orden_con(self.ddim, dias_atras=10)
        self._cerrar_internacion(previa)
        self._crear_internacion(ingreso_hace_dias=1)
        actual = self._orden_actual(self.ddim, origen="INTERNACION_UCO")
        self.assertFalse(
            any(a["codigo"] == "DDIM" for a in alertas_frecuencia_para_solicitud(actual))
        )

    def test_endpoint_restricciones_nunca_bloquea_pero_avisa_con_internacion(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        self.client.force_authenticate(user=self.medico_user)
        for origen in ("GUARDIA", "AMBULATORIO_CEHTA", "INTERNACION_UCO"):
            r = self.client.get(
                "/api/lab/solicitudes/restricciones-ensayos/",
                {"paciente_id": self.paciente.pk, "origen_solicitud": origen},
            )
            self.assertEqual(r.status_code, status.HTTP_200_OK)
            self.assertFalse(r.data["PROBNP"]["bloqueado"])
            self.assertTrue(r.data["PROBNP"]["aviso"])
            self.assertIn("internación", (r.data["PROBNP"]["mensaje"] or "").lower())
            self.assertIn("DDIM", r.data)
            self.assertFalse(r.data["DDIM"]["aviso"])

    def test_alertas_frecuencia_origenes_con_internacion(self):
        self._crear_internacion()
        self._orden_con(self.probnp, dias_atras=1)
        for origen in ("AMBULATORIO_ICPL", "GUARDIA", "INTERNACION_UCO"):
            sol = self._orden_actual(self.probnp, origen=origen)
            alertas = alertas_frecuencia_para_solicitud(sol, user=self.medico_user)
            self.assertTrue(
                any(a["codigo"] == "PROBNP" for a in alertas),
                msg=f"origen={origen}",
            )
            self.assertEqual(
                alertas_frecuencia_para_solicitud(sol, user=self.lab), []
            )
            self.client.force_authenticate(user=self.lab)
            r = self.client.get(f"/api/lab/solicitudes/{sol.pk}/alertas-frecuencia/")
            self.assertEqual(r.status_code, status.HTTP_200_OK)
            self.assertFalse(r.data["aplica_revision_etiquetas"])
            self.assertEqual(r.data["alertas"], [])
