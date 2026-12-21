"""
Lectura clínica de resultados de microbiología por el médico.

Los pedidos actuales de microbiología se crean sin ``SolicitudExamen``
(``crear_estudio_desde_pedido``). La visibilidad del detalle (siembras,
lecturas, aislados, informes) debe resolverse sobre el estudio, no solo
sobre la orden LIMS legado.
"""
from __future__ import annotations

import uuid
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.models_microbiologia import (
    AisladoMicrobiologico,
    EstudioMicrobiologia,
    InformeMicrobiologia,
    LecturaCultivo,
    MedioCultivo,
    SiembraMicrobiologia,
)
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()

BASE = "/api/lab/microbiologia"


@pytest.mark.django_db
class TestMedicoLeeMicroSinSolicitud(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:8]
        self.med_user = User.objects.create_user(
            username=f"med_ml_{suf}", email=f"mml{suf}@t.com",
            password="x", rol="medico",
        )
        self.otro_user = User.objects.create_user(
            username=f"med_ml2_{suf}", email=f"mml2{suf}@t.com",
            password="x", rol="medico",
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Dr", apellido="Pide", matricula=f"M{suf}",
            especialidad=esp, user=self.med_user,
        )
        self.otro_medico = Medico.objects.create(
            nombre="Dr", apellido="Otro", matricula=f"N{suf}",
            especialidad=esp, user=self.otro_user,
        )
        self.paciente = Paciente.objects.create(dni=f"D{suf}", nombre="P", apellido="X")
        medio = MedioCultivo.objects.create(codigo=f"AGS{suf}", nombre="Agar", activo=True)
        # Pedido clínico moderno: sin solicitud ni muestra LIMS.
        self.estudio = EstudioMicrobiologia.objects.create(
            paciente=self.paciente, medico_interno=self.medico
        )
        siembra = SiembraMicrobiologia.objects.create(estudio=self.estudio, medio=medio)
        lectura = LecturaCultivo.objects.create(
            siembra=siembra, estudio=self.estudio, crecimiento="MODERADO"
        )
        AisladoMicrobiologico.objects.create(estudio=self.estudio, lectura_origen=lectura)
        self.informe = InformeMicrobiologia.objects.create(
            estudio=self.estudio, tipo="FINAL", estado="VALIDADO", texto="Final OK"
        )
        EstudioMicrobiologia.objects.filter(pk=self.estudio.pk).update(estado="VALIDADO")
        self.client = APIClient(enforce_csrf_checks=False)

    def _ids(self, recurso):
        r = self.client.get(f"{BASE}/{recurso}/?estudio_id={self.estudio.pk}")
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        data = r.json()
        rows = data["results"] if isinstance(data, dict) else data
        return [row["id"] for row in rows]

    def test_medico_solicitante_ve_resultados(self):
        self.client.force_authenticate(self.med_user)
        self.assertEqual(self._ids("siembras"), list(self.estudio.siembras.values_list("pk", flat=True)))
        self.assertEqual(len(self._ids("lecturas")), 1)
        self.assertEqual(len(self._ids("aislados")), 1)
        self.assertEqual(self._ids("informes"), [self.informe.pk])
        r = self.client.get(f"{BASE}/informes/{self.informe.pk}/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertIn("Final OK", r.json().get("texto") or "")

    def test_medico_con_paciente_vinculado_ve_resultados(self):
        self.client.force_authenticate(self.otro_user)
        with mock.patch(
            "archivos_medicos.access.paciente_ids_vinculados_a_medico",
            return_value={self.paciente.pk},
        ):
            self.assertEqual(len(self._ids("aislados")), 1)
            self.assertEqual(self._ids("informes"), [self.informe.pk])

    def test_medico_sin_vinculo_ve_resultados(self):
        """Igual que lab clínico: cualquier médico lee el detalle micro."""
        self.client.force_authenticate(self.otro_user)
        self.assertEqual(len(self._ids("siembras")), 1)
        self.assertEqual(len(self._ids("aislados")), 1)
        self.assertEqual(self._ids("informes"), [self.informe.pk])

    def _estado_estudio(self, estado, *, tipo, estado_informe):
        EstudioMicrobiologia.objects.filter(pk=self.estudio.pk).update(
            estado=estado, examen_orina={"tira": {"leucocitos": "+++"}}
        )
        InformeMicrobiologia.objects.filter(pk=self.informe.pk).update(
            tipo=tipo, estado=estado_informe
        )

    def test_medico_no_ve_lo_cargado_sin_informar(self):
        """Estudio visible, pero sin siembras, lecturas, aislados ni informe."""
        for tipo, estado_informe in (("PRELIMINAR", "BORRADOR"), ("FINAL", "EMITIDO")):
            with self.subTest(tipo=tipo):
                self._estado_estudio("LISTO_PARA_VALIDAR", tipo=tipo, estado_informe=estado_informe)
                self.client.force_authenticate(self.med_user)
                for recurso in ("siembras", "lecturas", "aislados", "informes"):
                    self.assertEqual(self._ids(recurso), [])
                r = self.client.get(f"{BASE}/estudios/{self.estudio.pk}/")
                self.assertEqual(r.status_code, status.HTTP_200_OK)
                self.assertIs(r.json()["resultados_visibles"], False)
                self.assertNotIn("+++", r.content.decode())

    def test_medico_ve_con_preliminar_emitido(self):
        self._estado_estudio("LECTURA_PRELIMINAR", tipo="PRELIMINAR", estado_informe="EMITIDO")
        self.client.force_authenticate(self.med_user)
        self.assertEqual(len(self._ids("aislados")), 1)
        self.assertEqual(self._ids("informes"), [self.informe.pk])
        r = self.client.get(f"{BASE}/estudios/{self.estudio.pk}/")
        self.assertIs(r.json()["resultados_visibles"], True)
