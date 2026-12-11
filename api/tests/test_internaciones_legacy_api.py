"""Regresión: /api/internaciones/ (legacy historias_clinicas.Internacion)."""
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from catalogos.models import AreaInternacion, CamaInternacion, CentroFisico
from historias_clinicas.models import Internacion as InternacionLegacy
from pacientes.models import Paciente

User = get_user_model()


class InternacionesLegacyEnfermeriaTest(APITestCase):
    URL = '/api/internaciones/'

    def setUp(self):
        centro = CentroFisico.objects.create(codigo='PUEBLO_DE_LUIS', nombre='Centro test')
        area = AreaInternacion.objects.create(codigo='UCO', nombre='UCO test', centro_fisico=centro)
        cama_1 = CamaInternacion.objects.create(numero='L1', area=area)
        cama_2 = CamaInternacion.objects.create(numero='L2', area=area)
        paciente = Paciente.objects.create(
            nombre='Sintetico', apellido='Legacy', dni='90000001',
            fecha_nacimiento='1980-01-01', sexo='M',
        )
        self.activa = InternacionLegacy.objects.create(
            paciente=paciente, cama=cama_1, fecha_ingreso=timezone.now(),
            motivo_ingreso='Motivo sintético', numero_internacion='LEG-TEST-001',
        )
        self.alta = InternacionLegacy.objects.create(
            paciente=paciente, cama=cama_2, fecha_ingreso=timezone.now(),
            motivo_ingreso='Motivo sintético', numero_internacion='LEG-TEST-002',
            estado='ALTA_MEDICA', fecha_alta=timezone.now(),
        )
        self.enfermeria = User.objects.create_user(
            username='enf-legacy', password='x-test-123', rol='enfermeria',
        )
        self.admin = User.objects.create_user(
            username='admin-legacy', password='x-test-123', rol='admin',
        )

    @staticmethod
    def _ids(response):
        data = response.data
        items = data['results'] if isinstance(data, dict) and 'results' in data else data
        return {item['id'] for item in items}

    def test_enfermeria_lista_solo_internaciones_activas(self):
        self.client.force_authenticate(user=self.enfermeria)
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._ids(response), {self.activa.id})

    def test_enfermeria_no_accede_a_detalle_de_alta(self):
        self.client.force_authenticate(user=self.enfermeria)
        self.assertEqual(self.client.get(f'{self.URL}{self.activa.id}/').status_code, 200)
        self.assertEqual(self.client.get(f'{self.URL}{self.alta.id}/').status_code, 404)

    def test_admin_sigue_viendo_historicas(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._ids(response), {self.activa.id, self.alta.id})
