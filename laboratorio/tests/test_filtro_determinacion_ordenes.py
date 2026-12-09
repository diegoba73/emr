"""
Filtro de listado de órdenes LIMS por determinación (?tipo_examen= / ?panel=).
"""
import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from laboratorio.models import PanelExamen, SolicitudExamen, TipoExamen, TipoMuestra
from pacientes.models import Paciente

User = get_user_model()

URL = '/api/lab/solicitudes/'


def _ids(response):
    data = response.data
    rows = data['results'] if isinstance(data, dict) else data
    return {row['id'] for row in rows}


@pytest.mark.django_db
class TestFiltroDeterminacionOrdenes(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='lab_filtro_det', password='x', rol='laboratorio'
        )
        self.client.force_authenticate(user=self.user)
        _p = 'FDET'
        muestra = TipoMuestra.objects.create(codigo=f'SNG{_p}', nombre='Sangre', activo=True)
        self.glu = TipoExamen.objects.create(
            codigo=f'GLU{_p}', nombre='Glucosa', tipo_muestra_requerida=muestra, precio=1, activo=True
        )
        self.tsh = TipoExamen.objects.create(
            codigo=f'TSH{_p}', nombre='TSH', tipo_muestra_requerida=muestra, precio=1, activo=True
        )
        self.hb = TipoExamen.objects.create(
            codigo=f'HB{_p}', nombre='Hemoglobina', tipo_muestra_requerida=muestra, precio=1, activo=True
        )
        self.panel = PanelExamen.objects.create(codigo=f'HEMO{_p}', nombre='Hemograma', activo=True)
        self.panel.tipos_examen.add(self.hb)

        self.garcia = Paciente.objects.create(dni='30111222', nombre='Ana', apellido='Garcia')
        self.lopez = Paciente.objects.create(dni='30333444', nombre='Luis', apellido='Lopez')

        self.garcia_glu = self._orden(self.garcia, examenes=[self.glu])
        self.garcia_tsh = self._orden(self.garcia, examenes=[self.tsh])
        self.lopez_glu = self._orden(self.lopez, examenes=[self.glu, self.tsh])
        self.lopez_panel = self._orden(self.lopez, paneles=[self.panel])

    @staticmethod
    def _orden(paciente, examenes=(), paneles=()):
        sol = SolicitudExamen.objects.create(paciente=paciente, estado='FINALIZADO')
        sol.tipos_examen.add(*examenes)
        sol.paneles.add(*paneles)
        return sol

    def test_filtra_por_ensayo_en_todos_los_pacientes(self):
        response = self.client.get(URL, {'tipo_examen': self.glu.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(_ids(response), {self.garcia_glu.pk, self.lopez_glu.pk})

    def test_combina_ensayo_con_paciente(self):
        response = self.client.get(URL, {'tipo_examen': self.glu.pk, 'search': 'Garcia'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(_ids(response), {self.garcia_glu.pk})

    def test_combina_ensayo_con_numero(self):
        response = self.client.get(
            URL, {'tipo_examen': self.tsh.pk, 'numero': self.lopez_glu.numero}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(_ids(response), {self.lopez_glu.pk})
        response = self.client.get(
            URL, {'tipo_examen': self.tsh.pk, 'numero': self.garcia_glu.numero}
        )
        self.assertEqual(_ids(response), set())

    def test_ensayo_dentro_de_panel(self):
        response = self.client.get(URL, {'tipo_examen': self.hb.pk})
        self.assertEqual(_ids(response), {self.lopez_panel.pk})

    def test_filtra_por_panel(self):
        response = self.client.get(URL, {'panel': self.panel.pk})
        self.assertEqual(_ids(response), {self.lopez_panel.pk})

    def test_sin_parametro_no_filtra(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            {self.garcia_glu.pk, self.garcia_tsh.pk, self.lopez_glu.pk, self.lopez_panel.pk}
            <= _ids(response)
        )

    def test_valor_invalido_400(self):
        for raw in ('abc', '0', '-3', ''):
            with self.subTest(raw=raw):
                response = self.client.get(URL, {'tipo_examen': raw})
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.get(URL, {'panel': 'x'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
