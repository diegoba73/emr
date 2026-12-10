"""Un médico solo puede pedir laboratorio / microbiología a su nombre (usuario logueado)."""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.models import SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_microbiologia import (
    EstudioMicrobiologia,
    TipoCultivoMicrobiologia,
    TipoMuestraMicrobiologia,
)
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()

URL_PEDIDO = "/api/lab/pedidos-completos/"
URL_MICRO = "/api/lab/microbiologia/estudios/"
URL_MICRO_BATCH = "/api/lab/microbiologia/estudios/batch/"


class TestPedidoMedicoASuNombre(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:8]
        self.client = APIClient()
        self.med_user = User.objects.create_user(
            username=f"med_sn_{suf}", password="x", rol="medico"
        )
        self.otro_user = User.objects.create_user(
            username=f"med_sn2_{suf}", password="x", rol="medico"
        )
        self.sin_ficha_user = User.objects.create_user(
            username=f"med_sn3_{suf}", password="x", rol="medico"
        )
        self.lab_user = User.objects.create_user(
            username=f"lab_sn_{suf}", password="x", rol="laboratorio", is_staff=True
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Ana", apellido="Propia", matricula=f"M{suf}",
            especialidad=esp, user=self.med_user,
        )
        self.otro_medico = Medico.objects.create(
            nombre="Beto", apellido="Ajeno", matricula=f"N{suf}",
            especialidad=esp, user=self.otro_user,
        )
        self.pac = Paciente.objects.create(
            dni=f"7{suf[:7]}", nombre="Paula", apellido="Pedido"
        )
        tm, _ = TipoMuestra.objects.get_or_create(
            codigo="SUERO", defaults={"nombre": "Suero", "activo": True}
        )
        self.glu, _ = TipoExamen.objects.get_or_create(
            codigo="GLU",
            defaults={
                "nombre": "Glucemia",
                "tipo_muestra_requerida": tm,
                "tipo_resultado": "NUMERICO",
                "activo": True,
            },
        )
        self.cultivo, _ = TipoCultivoMicrobiologia.objects.get_or_create(
            codigo="HEMOCULTIVO", defaults={"nombre": "Hemocultivo", "activo": True}
        )
        self.muestra_micro, _ = TipoMuestraMicrobiologia.objects.get_or_create(
            codigo="SANGRE", defaults={"nombre": "Sangre", "activo": True}
        )
        self.hoy = timezone.localdate().isoformat()

    def _pedido(self, **extra):
        body = {
            "paciente_id": self.pac.pk,
            "fecha_programada_toma": self.hoy,
            "origen_solicitud": "AMBULATORIO_ICPL",
            "solicitudes_lab": [
                {"material_pedido": "SANGRE", "examenes_ids": [self.glu.pk], "paneles_ids": []}
            ],
            "estudios_micro": [],
        }
        body.update(extra)
        return self.client.post(URL_PEDIDO, body, format="json")

    # --- POST /lab/pedidos-completos/ ---

    def test_medico_sin_medico_id_queda_a_su_nombre(self):
        self.client.force_authenticate(self.med_user)
        r = self._pedido()
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.medico_interno_id, self.medico.pk)

    def test_medico_con_su_propio_medico_id_ok(self):
        self.client.force_authenticate(self.med_user)
        r = self._pedido(medico_id=self.medico.pk)
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.medico_interno_id, self.medico.pk)

    def test_medico_no_puede_pedir_a_nombre_de_otro(self):
        self.client.force_authenticate(self.med_user)
        antes = SolicitudExamen.objects.count()
        r = self._pedido(medico_id=self.otro_medico.pk)
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("medico_id", r.data)
        self.assertEqual(SolicitudExamen.objects.count(), antes)

    def test_medico_no_puede_cargar_medico_externo(self):
        self.client.force_authenticate(self.med_user)
        antes = SolicitudExamen.objects.count()
        r = self._pedido(medico_externo_nombre="Dr. Fulano Externo")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("medico_externo_nombre", r.data)
        self.assertEqual(SolicitudExamen.objects.count(), antes)

    def test_medico_sin_ficha_puede_pedir_pero_no_a_nombre_de_otro(self):
        self.client.force_authenticate(self.sin_ficha_user)
        r = self._pedido(medico_id=self.otro_medico.pk)
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        r = self._pedido()
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertIsNone(sol.medico_interno_id)

    def test_laboratorio_sigue_eligiendo_medico_solicitante(self):
        self.client.force_authenticate(self.lab_user)
        r = self._pedido(medico_id=self.otro_medico.pk)
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.medico_interno_id, self.otro_medico.pk)

    # --- Microbiología (simple y batch) ---

    def _micro(self, **extra):
        body = {
            "paciente_id": self.pac.pk,
            "tipo_cultivo_id": self.cultivo.pk,
            "tipo_muestra_micro_id": self.muestra_micro.pk,
        }
        body.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(URL_MICRO, body, format="json")

    def _micro_batch(self, **extra):
        body = {
            "paciente_id": self.pac.pk,
            "items": [
                {
                    "tipo_cultivo_id": self.cultivo.pk,
                    "tipo_muestra_micro_id": self.muestra_micro.pk,
                }
            ],
        }
        body.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(URL_MICRO_BATCH, body, format="json")

    def test_micro_directo_sigue_cerrado_al_medico(self):
        """El médico pide micro solo vía pedidos-completos (create/batch → 403)."""
        self.client.force_authenticate(self.med_user)
        antes = EstudioMicrobiologia.objects.count()
        self.assertEqual(
            self._micro(medico_id=self.otro_medico.pk).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self._micro_batch(medico_id=self.otro_medico.pk).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(EstudioMicrobiologia.objects.count(), antes)

    def test_pedido_completo_con_micro_queda_a_su_nombre(self):
        self.client.force_authenticate(self.med_user)
        micro = [
            {
                "material_pedido": "SANGRE",
                "tipo_cultivo_id": self.cultivo.pk,
                "tipo_muestra_micro_id": self.muestra_micro.pk,
            }
        ]
        antes = EstudioMicrobiologia.objects.count()
        r = self._pedido(solicitudes_lab=[], estudios_micro=micro, medico_id=self.otro_medico.pk)
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(EstudioMicrobiologia.objects.count(), antes)
        r = self._pedido(solicitudes_lab=[], estudios_micro=micro)
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        estudio = EstudioMicrobiologia.objects.get(pk=r.data["estudios_micro_ids"][0])
        medico_estudio = getattr(estudio, "medico_interno_id", None) or getattr(
            getattr(estudio, "solicitud", None), "medico_interno_id", None
        )
        self.assertEqual(medico_estudio, self.medico.pk)
