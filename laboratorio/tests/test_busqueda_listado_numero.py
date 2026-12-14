"""
Búsqueda libre en listados LIMS (pantalla Laboratorio / Solicitudes):

- Solo dígitos ("1612") busca por DNI **o** por número de orden/estudio.
- Médico buscando ve estudios de micro en todos los estados; sin búsqueda
  (bandeja del día) sigue viendo solo los liberados.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from laboratorio.models import SolicitudExamen
from laboratorio.models_microbiologia import EstudioMicrobiologia
from pacientes.models import Paciente

User = get_user_model()

LAB_URL = "/api/lab/solicitudes/"
MICRO_URL = "/api/lab/microbiologia/estudios/"


def _ids(response):
    data = response.data
    rows = data["results"] if isinstance(data, dict) else data
    return {row["id"] for row in rows}


class TestBusquedaNumericaListados(TestCase):
    def setUp(self):
        self.medico = User.objects.create_user(username="med_busq", password="x", rol="medico")
        self.client = APIClient()
        self.client.force_authenticate(self.medico)

        self.pac_dni = Paciente.objects.create(dni="16125367", nombre="Claudio", apellido="Diz")
        self.pac_otro = Paciente.objects.create(dni="30999888", nombre="Ana", apellido="Perez")

        self.orden_dni = SolicitudExamen.objects.create(paciente=self.pac_dni, estado="FINALIZADO")
        self.orden_num = SolicitudExamen.objects.create(paciente=self.pac_otro, estado="PENDIENTE")
        SolicitudExamen.objects.filter(pk=self.orden_num.pk).update(numero="LAB-2026-01612")

        self.micro_pend = EstudioMicrobiologia.objects.create(paciente=self.pac_otro)
        EstudioMicrobiologia.objects.filter(pk=self.micro_pend.pk).update(
            numero="LAB-2026-01613", codigo_barra="LAB-2026-01613", estado="RECIBIDO"
        )
        self.micro_val = EstudioMicrobiologia.objects.create(paciente=self.pac_otro)
        EstudioMicrobiologia.objects.filter(pk=self.micro_val.pk).update(
            numero="LAB-2026-01614", codigo_barra="LAB-2026-01614", estado="VALIDADO"
        )

    def test_lab_digitos_busca_dni_y_numero(self):
        r = self.client.get(LAB_URL, {"search": "1612"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(_ids(r), {self.orden_dni.pk, self.orden_num.pk})

    def test_lab_numero_con_ceros(self):
        r = self.client.get(LAB_URL, {"search": "01612"})
        self.assertEqual(_ids(r), {self.orden_num.pk})

    def test_micro_digitos_busca_numero(self):
        r = self.client.get(MICRO_URL, {"search": "01614"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(_ids(r), {self.micro_val.pk})

    def test_medico_buscando_ve_micro_no_liberado(self):
        r = self.client.get(MICRO_URL, {"search": "1613"})
        self.assertEqual(_ids(r), {self.micro_pend.pk})
        r = self.client.get(MICRO_URL, {"search": "LAB-2026-01613"})
        self.assertEqual(_ids(r), {self.micro_pend.pk})

    def test_medico_bandeja_sin_busqueda_solo_liberados(self):
        r = self.client.get(MICRO_URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(_ids(r), {self.micro_val.pk})
