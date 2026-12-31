"""
Tests API B4.1 — cargar-resultados estructurados.
"""
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from auditoria.models import AuditEvent
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()


@pytest.mark.django_db
class TestResultadosClinicosAPI(APITestCase):
    def setUp(self):
        suf = "B41"
        self.tipo_muestra = TipoMuestra.objects.create(
            codigo=f"SNG{suf}", nombre="Sangre", activo=True
        )
        self.tipo_examen = TipoExamen.objects.create(
            codigo=f"GLU{suf}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tipo_muestra,
            tipo_resultado="NUMERICO",
            unidad_default="mg/dL",
            rango_min=Decimal("70"),
            rango_max=Decimal("110"),
            valor_critico_min=Decimal("40"),
            valor_critico_max=Decimal("400"),
            rango_referencia_texto="70-110 mg/dL",
            precio=1,
            activo=True,
        )
        self.paciente = Paciente.objects.create(
            dni="55667788", nombre="Ana", apellido="B41"
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.user_medico = User.objects.create_user(
            username="med_b41",
            email="med-b41@test.com",
            password="x",
            rol="medico",
            is_staff=True,
        )
        self.medico = Medico.objects.create(
            nombre="Dr",
            apellido="B41",
            matricula="M-B41",
            especialidad=esp,
            user=self.user_medico,
        )
        self.user_lab = User.objects.create_user(
            username="lab_b41",
            email="lab-b41@test.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.user_admin = User.objects.create_user(
            username="adm_b41",
            email="adm-b41@test.com",
            password="x",
            rol="admin",
            is_staff=True,
        )
        self.client.force_authenticate(user=self.user_lab)

    def _sol_y_res(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        res = ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="",
        )
        return sol, res

    def test_payload_viejo_sigue_funcionando(self):
        sol, res = self._sol_y_res()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "100", "es_patologico": False}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        res.refresh_from_db()
        self.assertEqual(res.valor_obtenido, "100")

    def test_valor_numerico_y_unidad_default(self):
        sol, res = self._sol_y_res()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {
                        "id": res.pk,
                        "valor": "90",
                        "valor_numerico": 90,
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        res.refresh_from_db()
        self.assertEqual(res.valor_numerico, Decimal("90"))
        self.assertEqual(res.unidad, "mg/dL")
        self.assertFalse(res.es_patologico)
        self.assertFalse(res.es_critico)
        self.assertEqual(res.rango_min_snapshot, Decimal("70"))

    def test_fuera_de_rango_patologico(self):
        sol, res = self._sol_y_res()
        self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "120", "valor_numerico": 120},
                ]
            },
            format="json",
        )
        res.refresh_from_db()
        self.assertTrue(res.es_patologico)

    def test_critico_alto(self):
        sol, res = self._sol_y_res()
        self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "500", "valor_numerico": 500},
                ]
            },
            format="json",
        )
        res.refresh_from_db()
        self.assertTrue(res.es_critico)

    def test_unidad_explicita_en_payload(self):
        sol, res = self._sol_y_res()
        self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {
                        "id": res.pk,
                        "valor": "5.0",
                        "valor_numerico": 5.0,
                        "unidad": "mmol/L",
                    }
                ]
            },
            format="json",
        )
        res.refresh_from_db()
        self.assertEqual(res.unidad, "mmol/L")

    def test_cargar_completo_no_finaliza_solo(self):
        sol, res = self._sol_y_res()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "95", "valor_numerico": 95},
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "LISTO_PARA_VALIDAR")

    def test_finalizar_falla_con_vacio(self):
        sol, res = self._sol_y_res()
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/finalizar/", {}, format="json")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

    def test_laboratorio_no_auto_finaliza_al_cargar(self):
        sol, res = self._sol_y_res()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "90", "valor_numerico": 90}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "LISTO_PARA_VALIDAR")

    def test_bioquimico_valida_y_bloquea(self):
        sol, res = self._sol_y_res()
        self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "90", "valor_numerico": 90}]},
            format="json",
        )
        user_bio = User.objects.create_user(
            username="bio_b41",
            email="bio-b41@test.com",
            password="x",
            rol="bioquimico",
            is_staff=True,
        )
        self.client.force_authenticate(user=self.user_lab)
        r_forbid = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/", {}, format="json")
        self.assertEqual(r_forbid.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=user_bio)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/", {}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "FINALIZADO")
        res.refresh_from_db()
        self.assertEqual(res.validado_por_id, user_bio.id)

        self.client.force_authenticate(user=self.user_lab)
        r_lock = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "91"}]},
            format="json",
        )
        self.assertEqual(r_lock.status_code, status.HTTP_400_BAD_REQUEST)

    def test_medico_no_puede_cargar(self):
        sol, res = self._sol_y_res()
        self.client.force_authenticate(user=self.user_medico)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "90"}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

    def test_respuesta_incluye_campos_estructurados(self):
        sol, res = self._sol_y_res()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "90", "valor_numerico": 90},
                ]
            },
            format="json",
        )
        data = r.json()
        resultado = data["resultados"][0]
        self.assertIn("valor_numerico", resultado)
        self.assertIn("unidad", resultado)
        self.assertIn("es_critico", resultado)
        self.assertIn("rango_referencia_snapshot", resultado)

    def test_cargar_resultados_metadata_sin_valor_clinico_crudo(self):
        sol, res = self._sol_y_res()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {
                    "resultados": [
                        {"id": res.pk, "valor": "145", "valor_numerico": 145},
                    ]
                },
                format="json",
            )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        ev = (
            AuditEvent.objects.filter(
                entity_type=ResultadoExamen._meta.label,
                entity_id=str(res.pk),
                action="UPDATE",
                module="laboratorio",
            )
            .order_by("-id")
            .first()
        )
        self.assertIsNotNone(ev)
        meta = ev.metadata or {}
        meta_raw = json.dumps(meta, ensure_ascii=False, default=str)
        self.assertNotIn("145", meta_raw)
        for forbidden in (
            "valor_anterior",
            "valor_nuevo",
            "valor_numerico_anterior",
            "valor_numerico_nuevo",
            "unidad_anterior",
            "unidad_nueva",
        ):
            self.assertNotIn(forbidden, meta)
        self.assertTrue(meta.get("valor_presente"))
        self.assertTrue(meta.get("valor_nuevo_presente"))


@pytest.mark.django_db
class TestRefrescoRangosAlEditarCatalogo(APITestCase):
    """Editar el rango de un examen impacta resultados sin validar, no validados."""

    setUp = TestResultadosClinicosAPI.setUp
    _sol_y_res = TestResultadosClinicosAPI._sol_y_res

    def _cargar(self, sol, res, valor):
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": str(valor), "valor_numerico": valor}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        res.refresh_from_db()

    def _patch_rango(self, **data):
        r = self.client.patch(
            f"/api/lab/examenes/{self.tipo_examen.pk}/", data, format="json"
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)

    def test_resultado_sin_validar_toma_rango_nuevo(self):
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 105)
        self.assertFalse(res.es_patologico)
        self.assertEqual(res.rango_referencia_snapshot, "70-110 mg/dL")

        self._patch_rango(rango_max="100", rango_referencia_texto="70-100 mg/dL")

        res.refresh_from_db()
        self.assertEqual(res.rango_referencia_snapshot, "70-100 mg/dL")
        self.assertEqual(res.rango_max_snapshot, Decimal("100"))
        self.assertTrue(res.es_patologico)

    def test_resultado_validado_conserva_rango_informado(self):
        from django.utils import timezone

        sol, res = self._sol_y_res()
        self._cargar(sol, res, 105)
        ResultadoExamen.objects.filter(pk=res.pk).update(
            validado_por=self.user_lab, fecha_validacion=timezone.now()
        )

        self._patch_rango(rango_max="100", rango_referencia_texto="70-100 mg/dL")

        res.refresh_from_db()
        self.assertEqual(res.rango_referencia_snapshot, "70-110 mg/dL")
        self.assertEqual(res.rango_max_snapshot, Decimal("110"))
        self.assertFalse(res.es_patologico)

    def test_resultado_pendiente_sigue_sin_snapshot(self):
        sol, res = self._sol_y_res()
        self._patch_rango(rango_max="100", rango_referencia_texto="70-100 mg/dL")
        res.refresh_from_db()
        self.assertEqual(res.rango_referencia_snapshot, "")

    def test_orden_cerrada_no_cambia(self):
        for estado in ("FINALIZADO", "CANCELADO"):
            with self.subTest(estado=estado):
                sol, res = self._sol_y_res()
                self._cargar(sol, res, 105)
                SolicitudExamen.objects.filter(pk=sol.pk).update(estado=estado)
                self._patch_rango(rango_max="100")
                res.refresh_from_db()
                self.assertEqual(res.rango_max_snapshot, Decimal("110"))
                self.assertFalse(res.es_patologico)
                self._patch_rango(rango_max="110")

    def test_critico_se_recalcula(self):
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 300)
        self.assertFalse(res.es_critico)
        self._patch_rango(valor_critico_max="250")
        res.refresh_from_db()
        self.assertTrue(res.es_critico)

    def test_resultado_en_otra_unidad_no_se_compara_con_el_rango_nuevo(self):
        """100 mg/dL no es comparable con un rango en mmol/L: conserva el suyo."""
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 100)
        self._patch_rango(unidad_default="mmol/L")
        self._patch_rango(
            rango_min="3.9", rango_max="6.1", rango_referencia_texto="3,9-6,1 mmol/L",
            valor_critico_min="2.2", valor_critico_max="22",
        )
        res.refresh_from_db()
        self.assertEqual(res.unidad, "mg/dL")
        self.assertEqual(res.rango_referencia_snapshot, "70-110 mg/dL")
        self.assertFalse(res.es_patologico)
        self.assertFalse(res.es_critico)

    def test_quitar_el_rango_quita_la_marca(self):
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 120)
        self.assertTrue(res.es_patologico)
        self._patch_rango(rango_min=None, rango_max=None, rango_referencia_texto="")
        res.refresh_from_db()
        self.assertIsNone(res.rango_max_snapshot)
        self.assertFalse(res.es_patologico)

    def test_marca_manual_sin_rango_se_conserva(self):
        TipoExamen.objects.filter(pk=self.tipo_examen.pk).update(rango_min=None, rango_max=None)
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 120)
        ResultadoExamen.objects.filter(pk=res.pk).update(es_patologico=True)
        self._patch_rango(rango_referencia_texto="Según contexto")
        res.refresh_from_db()
        self.assertEqual(res.rango_referencia_snapshot, "Según contexto")
        self.assertTrue(res.es_patologico)

    def test_editar_otro_dato_no_toca_resultados(self):
        sol, res = self._sol_y_res()
        self._cargar(sol, res, 105)
        ResultadoExamen.objects.filter(pk=res.pk).update(rango_referencia_snapshot="previo")
        self._patch_rango(nombre="Glucemia")
        res.refresh_from_db()
        self.assertEqual(res.rango_referencia_snapshot, "previo")
