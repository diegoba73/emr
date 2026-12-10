"""Integración: carga de hemograma completo (ticket Sysmex) vía API."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.models import PanelExamen, SolicitudExamen
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()

# Ticket → valor_sysmex (mínimo para cerrar orden)
HEMO_TICKETS = {
    "HEMATIES": "237",
    "HTO": "217",
    "HGB": "73",
    "RDW": "139",
    "LEUCO": "93",
    "NEUT_CAY": "70",
    "NEUT_SEG": "70",
    "EOS": "20",
    "BAS": "10",
    "LINF": "204",
    "MONO": "50",
    "PLAQ": "158",
}


@pytest.mark.django_db
class TestCargaHemogramaCompletoAPI:
    def setup_method(self):
        call_command("seed_catalogo_solicitud_papel")

        self.client = APIClient()
        self.user_lab = User.objects.create_user(
            username="lab_hemo_int",
            email="lab-hemo@test.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.client.force_authenticate(user=self.user_lab)

        esp = Especialidad.objects.create(nombre="Clínica Hemo")
        med = Medico.objects.create(
            nombre="Med",
            apellido="Test",
            matricula="M-HEMO",
            especialidad=esp,
        )
        self.paciente = Paciente.objects.create(dni="99887766", nombre="Pac", apellido="Hemo")

        panel = PanelExamen.objects.get(codigo="PAN_HEMO")
        r = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.paciente.id,
                "medico_id": med.id,
                "origen_solicitud": "AMBULATORIO_CEHTA",
                "paneles_ids": [panel.id],
                "material_pedido": "SANGRE",
                "fecha_programada_toma": timezone.localdate().isoformat(),
            },
            format="json",
        )
        assert r.status_code == status.HTTP_201_CREATED, r.data
        self.sol = SolicitudExamen.objects.get(pk=r.data["id"])

    def _tomar_y_recibir(self):
        """Imprime tubos (PENDIENTE_TOMA) y los escanea en recepción → orden EN_PROCESO."""
        from laboratorio.models import Muestra

        r = self.client.post(f"/api/lab/solicitudes/{self.sol.pk}/tomar-muestra/", {}, format="json")
        assert r.status_code == status.HTTP_200_OK, r.data
        for m in Muestra.objects.filter(solicitud=self.sol):
            rr = self.client.post(
                "/api/lab/muestras-transaccionales/recibir-por-codigo/",
                {"codigo_barra": m.codigo_barra},
                format="json",
            )
            assert rr.status_code == status.HTTP_200_OK, rr.data
        self.sol.refresh_from_db()
        assert self.sol.estado == "EN_PROCESO"
        # Hemograma = un tubo EDTA; la carga real envía muestra_id (como la UI).
        self.muestra_id = Muestra.objects.get(solicitud=self.sol).pk

    def _payload_item(self, resultado):
        codigo = resultado.tipo_examen.codigo
        ticket = HEMO_TICKETS[codigo]
        return {
            "id": resultado.id,
            "valor_sysmex": ticket,
            "muestra_id": self.muestra_id,
        }

    def test_guardar_avance_parcial_y_completo(self):
        self._tomar_y_recibir()
        todos = list(self.sol.resultados.select_related("tipo_examen").order_by("id"))
        # 12 medidos (ticket) + 3 índices calculados (VCM, HCM, CHCM).
        assert len(todos) == 15
        resultados = [x for x in todos if x.tipo_examen.codigo in HEMO_TICKETS]
        assert len(resultados) == 12

        parcial = resultados[:3]
        r1 = self.client.post(
            f"/api/lab/solicitudes/{self.sol.pk}/cargar-resultados/",
            {"resultados": [self._payload_item(x) for x in parcial]},
            format="json",
        )
        assert r1.status_code == status.HTTP_200_OK, r1.data
        self.sol.refresh_from_db()
        assert self.sol.estado == "EN_PROCESO"

        r2 = self.client.post(
            f"/api/lab/solicitudes/{self.sol.pk}/cargar-resultados/",
            {"resultados": [self._payload_item(x) for x in resultados]},
            format="json",
        )
        assert r2.status_code == status.HTTP_200_OK, r2.data
        self.sol.refresh_from_db()
        assert self.sol.estado == "EN_PROCESO"

    def test_guardar_e_informar_parcial(self):
        self._tomar_y_recibir()
        resultados = [
            x for x in self.sol.resultados.select_related("tipo_examen")
            if x.tipo_examen.codigo in HEMO_TICKETS
        ]
        parcial = resultados[:4]
        r = self.client.post(
            f"/api/lab/solicitudes/{self.sol.pk}/cargar-resultados/",
            {
                "informar_parcial": True,
                "resultados": [self._payload_item(x) for x in parcial],
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        self.sol.refresh_from_db()
        assert self.sol.estado == "INFORMADO_PARCIAL"
