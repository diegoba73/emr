"""Tests para tipos de dieta en internación."""
from django.core.management import call_command
from rest_framework import status
from rest_framework.test import APITestCase
from django.contrib.auth import get_user_model

from internacion.models import Sector, Cama, Internacion, TipoDieta
from internacion.management.commands.poblar_tipos_dieta import TIPOS_DIETA
from internacion.tests.helpers import unique_suffix
from pacientes.models import Paciente

User = get_user_model()


def _list_payload(response):
    data = response.data
    if isinstance(data, dict) and 'results' in data:
        return data['results']
    return data


class TiposDietaAPITestCase(APITestCase):
    def setUp(self):
        suffix = unique_suffix()

        self.user_medico = User.objects.create_user(
            username=f'medico-dieta-{suffix}',
            password='testpass123',
            email=f'medico-dieta-{suffix}@test.com',
            rol='medico',
        )
        self.user_secretaria = User.objects.create_user(
            username=f'sec-dieta-{suffix}',
            password='testpass123',
            email=f'sec-dieta-{suffix}@test.com',
            rol='secretaria',
        )

        self.sector = Sector.objects.create(nombre=f'UCO-dieta-{suffix}')
        self.cama_disponible = Cama.objects.create(
            nombre=f'Cama-disp-dieta-{suffix}',
            sector=self.sector,
            estado='DISPONIBLE',
        )
        self.cama_ocupada = Cama.objects.create(
            nombre=f'Cama-ocup-dieta-{suffix}',
            sector=self.sector,
            estado='DISPONIBLE',
        )
        self.paciente_libre = Paciente.objects.create(
            nombre='Luis',
            apellido='Dieta',
            dni=f'11111111-{suffix}',
            fecha_nacimiento='1990-01-01',
            sexo='M',
            telefono='1234567890',
            email=f'luis-dieta-{suffix}@test.com',
        )
        self.paciente_internado = Paciente.objects.create(
            nombre='Ana',
            apellido='Dieta',
            dni=f'22222222-{suffix}',
            fecha_nacimiento='1988-02-02',
            sexo='F',
            telefono='0987654321',
            email=f'ana-dieta-{suffix}@test.com',
        )
        self.tipo_hiposodica = TipoDieta.objects.create(
            nombre=f'Hiposódica-{suffix}',
            descripcion='Para hipertensión / restricción de sodio',
            activo=True,
        )
        self.tipo_diabetica = TipoDieta.objects.create(
            nombre=f'Diabética-{suffix}',
            activo=True,
        )
        self.tipo_inactiva = TipoDieta.objects.create(
            nombre=f'Obsoleta-{suffix}',
            activo=False,
        )
        self.internacion_activa = Internacion.objects.create(
            paciente=self.paciente_internado,
            cama=self.cama_ocupada,
            diagnostico_ingreso='Diagnóstico de prueba',
            tipo_dieta=self.tipo_hiposodica,
            activo=True,
        )
        self.cama_ocupada.refresh_from_db()

    def test_admitir_con_tipo_dieta(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.post(
            '/api/internacion/internaciones/',
            {
                'paciente': self.paciente_libre.id,
                'cama': self.cama_disponible.id,
                'diagnostico_ingreso': 'Ingreso con dieta',
                'tipo_dieta_id': self.tipo_diabetica.id,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertEqual(internacion.tipo_dieta_id, self.tipo_diabetica.id)
        self.assertEqual(response.data['tipo_dieta']['id'], self.tipo_diabetica.id)

    def test_admitir_sin_tipo_dieta_sigue_opcional(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.post(
            '/api/internacion/internaciones/',
            {
                'paciente': self.paciente_libre.id,
                'cama': self.cama_disponible.id,
                'diagnostico_ingreso': 'Ingreso sin dieta',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertIsNone(internacion.tipo_dieta)

    def test_admitir_con_dieta_texto_libre(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.post(
            '/api/internacion/internaciones/',
            {
                'paciente': self.paciente_libre.id,
                'cama': self.cama_disponible.id,
                'diagnostico_ingreso': 'Ingreso con dieta libre',
                'dieta_texto': 'Blanda sin lactosa',
                'tipo_dieta_id': None,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertIsNone(internacion.tipo_dieta_id)
        self.assertEqual(internacion.dieta_texto, 'Blanda sin lactosa')
        self.assertEqual(response.data['dieta_display'], 'Blanda sin lactosa')
        self.assertEqual(response.data['dieta_texto'], 'Blanda sin lactosa')

    def test_admitir_dieta_texto_que_coincide_con_catalogo_vincula_fk(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.post(
            '/api/internacion/internaciones/',
            {
                'paciente': self.paciente_libre.id,
                'cama': self.cama_disponible.id,
                'diagnostico_ingreso': 'Ingreso con match de dieta',
                'dieta_texto': self.tipo_diabetica.nombre,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertEqual(internacion.tipo_dieta_id, self.tipo_diabetica.id)
        self.assertEqual(internacion.dieta_texto, '')
        self.assertEqual(response.data['dieta_display'], self.tipo_diabetica.nombre)

    def test_patch_dieta_texto_libre_limpia_catalogo(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.patch(
            f'/api/internacion/internaciones/{self.internacion_activa.id}/',
            {'dieta_texto': 'Cetogénica personalizada', 'tipo_dieta_id': None},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.internacion_activa.refresh_from_db()
        self.assertIsNone(self.internacion_activa.tipo_dieta_id)
        self.assertEqual(self.internacion_activa.dieta_texto, 'Cetogénica personalizada')
        self.assertEqual(response.data['dieta_display'], 'Cetogénica personalizada')

    def _admitir(self, **dieta):
        self.client.force_authenticate(user=self.user_medico)
        payload = {
            'paciente': self.paciente_libre.id,
            'cama': self.cama_disponible.id,
            'diagnostico_ingreso': 'Ingreso dieta',
            **dieta,
        }
        return self.client.post('/api/internacion/internaciones/', payload, format='json')

    def _patch_activa(self, payload, user=None):
        self.client.force_authenticate(user=user or self.user_medico)
        response = self.client.patch(
            f'/api/internacion/internaciones/{self.internacion_activa.id}/',
            payload,
            format='json',
        )
        self.internacion_activa.refresh_from_db()
        return response

    def test_admitir_dieta_texto_normaliza_espacios(self):
        response = self._admitir(dieta_texto='  Blanda   ')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertIsNone(internacion.tipo_dieta_id)
        self.assertEqual(internacion.dieta_texto, 'Blanda')

    def test_admitir_dieta_texto_coincide_sin_distinguir_mayusculas(self):
        # Nombre ASCII: SQLite no pliega mayúsculas fuera de ASCII en iexact.
        tipo = TipoDieta.objects.create(nombre=f'Blanda-gastrica-{unique_suffix()}', activo=True)
        response = self._admitir(dieta_texto=f'  {tipo.nombre.upper()} ')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertEqual(internacion.tipo_dieta_id, tipo.id)
        self.assertEqual(internacion.dieta_texto, '')

    def test_admitir_dieta_texto_de_tipo_inactivo_queda_libre(self):
        response = self._admitir(dieta_texto=self.tipo_inactiva.nombre)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertIsNone(internacion.tipo_dieta_id)
        self.assertEqual(internacion.dieta_texto, self.tipo_inactiva.nombre)

    def test_admitir_fk_y_texto_prevalece_catalogo(self):
        response = self._admitir(tipo_dieta_id=self.tipo_diabetica.id, dieta_texto='Otra cosa')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        internacion = Internacion.objects.get(paciente=self.paciente_libre, activo=True)
        self.assertEqual(internacion.tipo_dieta_id, self.tipo_diabetica.id)
        self.assertEqual(internacion.dieta_texto, '')
        self.assertEqual(response.data['dieta_display'], self.tipo_diabetica.nombre)

    def test_admitir_sigue_validando_diagnostico_y_cama(self):
        self.client.force_authenticate(user=self.user_medico)
        sin_dx = self.client.post(
            '/api/internacion/internaciones/',
            {'paciente': self.paciente_libre.id, 'cama': self.cama_disponible.id,
             'dieta_texto': 'Blanda'},
            format='json',
        )
        self.assertEqual(sin_dx.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('diagnostico_ingreso', sin_dx.data)
        cama_ocupada = self.client.post(
            '/api/internacion/internaciones/',
            {'paciente': self.paciente_libre.id, 'cama': self.cama_ocupada.id,
             'diagnostico_ingreso': 'X', 'tipo_dieta_id': self.tipo_diabetica.id},
            format='json',
        )
        self.assertEqual(cama_ocupada.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cama', cama_ocupada.data)

    def test_patch_texto_coincidente_vincula_catalogo(self):
        response = self._patch_activa({'dieta_texto': self.tipo_diabetica.nombre})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(self.internacion_activa.tipo_dieta_id, self.tipo_diabetica.id)
        self.assertEqual(self.internacion_activa.dieta_texto, '')

    def test_patch_borrado_explicito_de_ambos(self):
        response = self._patch_activa({'tipo_dieta_id': None, 'dieta_texto': ''})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIsNone(self.internacion_activa.tipo_dieta_id)
        self.assertEqual(self.internacion_activa.dieta_texto, '')
        self.assertEqual(response.data['dieta_display'], '')

    def test_patch_fk_null_conserva_texto_y_no_revincula(self):
        Internacion.objects.filter(pk=self.internacion_activa.pk).update(
            dieta_texto=self.tipo_diabetica.nombre,
        )
        response = self._patch_activa({'tipo_dieta_id': None})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIsNone(self.internacion_activa.tipo_dieta_id)
        self.assertEqual(self.internacion_activa.dieta_texto, self.tipo_diabetica.nombre)

    def test_patch_texto_vacio_sin_fk_solo_limpia_texto(self):
        Internacion.objects.filter(pk=self.internacion_activa.pk).update(dieta_texto='Nota')
        response = self._patch_activa({'dieta_texto': '   '})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(self.internacion_activa.tipo_dieta_id, self.tipo_hiposodica.id)
        self.assertEqual(self.internacion_activa.dieta_texto, '')

    def test_patch_sin_campos_de_dieta_no_los_modifica(self):
        Internacion.objects.filter(pk=self.internacion_activa.pk).update(dieta_texto='Nota libre')
        response = self._patch_activa({'diagnostico_ingreso': 'Dx actualizado'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(self.internacion_activa.tipo_dieta_id, self.tipo_hiposodica.id)
        self.assertEqual(self.internacion_activa.dieta_texto, 'Nota libre')

    def test_secretaria_puede_editar_dieta_texto(self):
        self.client.force_authenticate(user=self.user_secretaria)
        url = f'/api/internacion/internaciones/{self.internacion_activa.id}/'
        response = self.client.patch(
            url,
            {'dieta_texto': 'Licuados fríos', 'tipo_dieta_id': None},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.internacion_activa.refresh_from_db()
        self.assertIsNone(self.internacion_activa.tipo_dieta_id)
        self.assertEqual(self.internacion_activa.dieta_texto, 'Licuados fríos')

    def test_patch_cambia_tipo_dieta(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.patch(
            f'/api/internacion/internaciones/{self.internacion_activa.id}/',
            {'tipo_dieta_id': self.tipo_diabetica.id},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.internacion_activa.refresh_from_db()
        self.assertEqual(self.internacion_activa.tipo_dieta_id, self.tipo_diabetica.id)
        self.assertEqual(response.data['tipo_dieta']['nombre'], self.tipo_diabetica.nombre)

    def test_secretaria_solo_edita_dieta(self):
        self.client.force_authenticate(user=self.user_secretaria)
        url = f'/api/internacion/internaciones/{self.internacion_activa.id}/'
        for dieta in [self.tipo_diabetica.id, None]:
            response = self.client.patch(url, {'tipo_dieta_id': dieta}, format='json')
            self.assertEqual(response.status_code, 200, response.data)
            self.internacion_activa.refresh_from_db()
            self.assertEqual(self.internacion_activa.tipo_dieta_id, dieta)

    def test_secretaria_no_puede_agregar_campos_a_dieta(self):
        self.client.force_authenticate(user=self.user_secretaria)
        url = f'/api/internacion/internaciones/{self.internacion_activa.id}/'
        for campo, valor in [('diagnostico_ingreso', 'Cambio'), ('activo', False),
                             ('medico', None), ('anamnesis_ingreso', 'Cambio')]:
            response = self.client.patch(url, {
                'tipo_dieta_id': self.tipo_diabetica.id, campo: valor,
            }, format='json')
            self.assertEqual(response.status_code, 403, response.data)
        self.internacion_activa.refresh_from_db()
        self.assertEqual(self.internacion_activa.tipo_dieta_id, self.tipo_hiposodica.id)
        response = self.client.put(url, {'tipo_dieta_id': self.tipo_diabetica.id}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_secretaria_no_edita_dieta_de_internacion_finalizada(self):
        self.client.force_authenticate(user=self.user_secretaria)
        Internacion.objects.filter(pk=self.internacion_activa.pk).update(activo=False)
        url = f'/api/internacion/internaciones/{self.internacion_activa.id}/?historico=1'
        response = self.client.patch(url, {'tipo_dieta_id': self.tipo_diabetica.id}, format='json')
        self.assertEqual(response.status_code, 403, response.data)

    def test_secretaria_dieta_inexistente_no_guarda(self):
        self.client.force_authenticate(user=self.user_secretaria)
        url = f'/api/internacion/internaciones/{self.internacion_activa.id}/'
        response = self.client.patch(url, {'tipo_dieta_id': 99999999}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    def test_internacion_actual_incluye_nombre_dieta(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.get(f'/api/internacion/camas/{self.cama_ocupada.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        actual = response.data.get('internacion_actual') or {}
        self.assertEqual(actual.get('tipo_dieta'), self.tipo_hiposodica.nombre)

    def test_internacion_actual_muestra_dieta_texto_libre(self):
        Internacion.objects.filter(pk=self.internacion_activa.pk).update(
            tipo_dieta=None,
            dieta_texto='Sin gluten casera',
        )
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.get(f'/api/internacion/camas/{self.cama_ocupada.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        actual = response.data.get('internacion_actual') or {}
        self.assertEqual(actual.get('tipo_dieta'), 'Sin gluten casera')

    def test_listado_default_omite_inactivos(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.get('/api/internacion/tipos-dieta/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, list)
        nombres = {item['nombre'] for item in _list_payload(response)}
        self.assertIn(self.tipo_hiposodica.nombre, nombres)
        self.assertNotIn(self.tipo_inactiva.nombre, nombres)

    def test_listado_todos_incluye_inactivos(self):
        self.client.force_authenticate(user=self.user_medico)
        response = self.client.get('/api/internacion/tipos-dieta/?todos=1&page_size=100')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        nombres = {item['nombre'] for item in _list_payload(response)}
        self.assertIn(self.tipo_inactiva.nombre, nombres)

    def test_crud_tipo_dieta(self):
        self.client.force_authenticate(user=self.user_medico)
        nombre = f'Hepática-{unique_suffix()}'
        created = self.client.post(
            '/api/internacion/tipos-dieta/',
            {'nombre': nombre, 'descripcion': 'Hepática'},
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        tipo_id = created.data['id']

        patched = self.client.patch(
            f'/api/internacion/tipos-dieta/{tipo_id}/',
            {'activo': False},
            format='json',
        )
        self.assertEqual(patched.status_code, status.HTTP_200_OK)
        self.assertFalse(patched.data['activo'])

        listed = self.client.get('/api/internacion/tipos-dieta/?page_size=100')
        nombres = {item['nombre'] for item in _list_payload(listed)}
        self.assertNotIn(nombre, nombres)

        deleted = self.client.delete(f'/api/internacion/tipos-dieta/{tipo_id}/')
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(TipoDieta.objects.filter(id=tipo_id).exists())

    def test_secretaria_no_puede_crear_tipo_dieta(self):
        self.client.force_authenticate(user=self.user_secretaria)
        response = self.client.post(
            '/api/internacion/tipos-dieta/',
            {'nombre': f'Sec-{unique_suffix()}'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_poblar_tipos_dieta_es_idempotente(self):
        call_command('poblar_tipos_dieta')
        call_command('poblar_tipos_dieta')
        nombres = {nombre for nombre, _ in TIPOS_DIETA}
        self.assertEqual(
            TipoDieta.objects.filter(nombre__in=nombres).count(),
            len(nombres),
        )
