"""Alta de gestión (obra social): independiente del alta que libera la cama."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from auditoria.models import AuditEvent
from internacion.models import Cama, Internacion, Sector
from internacion.tests.helpers import unique_suffix
from pacientes.models import Paciente

User = get_user_model()
URL = '/api/internacion/gestion-altas/'


class AltaGestionTestCase(APITestCase):
    def setUp(self):
        self.suf = unique_suffix()
        self.sector = Sector.objects.create(nombre=f'GES-{self.suf}')
        self.secretaria = self._user('secretaria')
        self.admin = self._user('admin')
        self.medico = self._user('medico')

    def _user(self, rol, **extra):
        return User.objects.create_user(
            username=f'{rol}-{unique_suffix()}', password='x', rol=rol, **extra
        )

    def _internacion(self, nombre='Ana'):
        s = unique_suffix()
        return Internacion.objects.create(
            paciente=Paciente.objects.create(nombre=nombre, apellido=f'G{self.suf}', dni=f'G-{s}'),
            cama=Cama.objects.create(nombre=f'C{s}', sector=self.sector, estado='DISPONIBLE'),
            diagnostico_ingreso='Dato clínico reservado',
        )

    def _dejar_cama(self, internacion, dias=0):
        internacion.fecha_alta = timezone.now() - timedelta(days=dias)
        internacion.save()
        return internacion

    def _anterior(self):
        """Alta previa al circuito: ya estaba cerrada y sin la marca de seguimiento."""
        internacion = self._dejar_cama(self._internacion(), dias=30)
        Internacion.objects.filter(pk=internacion.pk).update(seguimiento_gestion=False)
        return internacion

    def _accion(self, internacion):
        return f'{URL}{internacion.pk}/alta-gestion/'

    def _listar(self, **params):
        r = self.client.get(URL, {'search': f'G{self.suf}', **params})
        self.assertEqual(r.status_code, 200, r.content)
        return r.data

    def _hoy(self, dias=0):
        return (timezone.localdate() - timedelta(days=dias)).isoformat()

    def test_circuito_completo(self):
        internacion = self._internacion()
        self.client.force_authenticate(self.secretaria)
        self.assertEqual(self._listar()['results'][0]['estado_gestion'], 'INTERNADO')

        # El alta existente (médico) libera la cama y abre el trámite.
        self.client.force_authenticate(self.medico)
        r = self.client.post(
            f'/api/internacion/internaciones/{internacion.pk}/alta/', {}, format='json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        internacion.refresh_from_db()
        self.assertEqual(internacion.cama.estado, 'LIMPIEZA')

        self.client.force_authenticate(self.secretaria)
        self.assertEqual(self._listar()['results'][0]['estado_gestion'], 'EN_TRAMITE')

        Cama.objects.filter(pk=internacion.cama_id).update(estado='DISPONIBLE')
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                self._accion(internacion),
                {'fecha_alta_gestion': self._hoy(), 'observacion': 'Expte 12'},
                format='json',
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['estado_gestion'], 'DE_ALTA')
        self.assertEqual(r.data['registrada_por_nombre'], self.secretaria.username)
        internacion.refresh_from_db()
        self.assertEqual(internacion.cama.estado, 'DISPONIBLE')  # no toca la cama

        evento = AuditEvent.objects.get(
            entity_type='internacion.Internacion', entity_id=str(internacion.pk)
        )
        self.assertEqual(evento.actor, self.secretaria)
        self.assertEqual(evento.metadata['accion'], 'registrar_alta_gestion')
        self.assertNotIn('reservado', str((evento.before_state, evento.after_state)))

    def test_filtros_resumen_y_anteriores(self):
        self._internacion()
        self._dejar_cama(self._internacion(), dias=1)
        viejo = self._dejar_cama(self._internacion(), dias=5)
        anterior = self._anterior()
        self.client.force_authenticate(self.secretaria)

        data = self._listar()
        self.assertEqual(data['count'], 3)  # el anterior no aparece de entrada
        self.assertEqual(
            dict(data['resumen']), {'INTERNADO': 1, 'EN_TRAMITE': 2, 'DE_ALTA': 0, 'ANTERIOR': 1}
        )
        tramite = self._listar(estado='EN_TRAMITE')['results']
        self.assertEqual(tramite[0]['id'], viejo.pk)  # el que más espera, primero
        self.assertEqual(tramite[0]['dias_tramite'], 5)
        self.assertNotIn('diagnostico_ingreso', tramite[0])
        previos = self._listar(estado='ANTERIOR')['results']
        self.assertEqual([p['id'] for p in previos], [anterior.pk])
        self.assertIsNone(previos[0]['dias_tramite'])
        self.assertEqual(self.client.get(URL, {'estado': 'X'}).status_code, 400)

    def test_agrupa_por_sector_uco_primero(self):
        uco, _ = Sector.objects.get_or_create(nombre='UCO')
        uce, _ = Sector.objects.get_or_create(nombre='UCE')
        for sector in (uco, uce, self.sector, uce, uco):
            internacion = self._internacion()
            Cama.objects.filter(pk=internacion.cama_id).update(sector=sector)
        self.client.force_authenticate(self.secretaria)
        sectores = [
            fila['sector_nombre']
            for page in (1, 2, 3)
            for fila in self._listar(page=page, page_size=2)['results']
        ]
        self.assertEqual(sectores, ['UCO', 'UCO', 'UCE', 'UCE', self.sector.nombre])

    def test_anterior_puede_recibir_alta_de_gestion(self):
        anterior = self._anterior()
        self.client.force_authenticate(self.secretaria)
        r = self.client.post(
            self._accion(anterior), {'fecha_alta_gestion': self._hoy()}, format='json'
        )
        self.assertEqual(r.data['estado_gestion'], 'DE_ALTA')

    def test_validaciones(self):
        self.client.force_authenticate(self.secretaria)
        internado = self._internacion()
        datos = {'fecha_alta_gestion': self._hoy()}
        self.assertEqual(
            self.client.post(self._accion(internado), datos, format='json').status_code, 400
        )
        tramite = self._dejar_cama(self._internacion(), dias=2)
        for invalida in (self._hoy(-1), self._hoy(3), 'x', None):
            r = self.client.post(
                self._accion(tramite), {'fecha_alta_gestion': invalida}, format='json'
            )
            self.assertEqual(r.status_code, 400, invalida)
        self.assertEqual(
            self.client.post(self._accion(tramite), datos, format='json').status_code, 200
        )
        self.assertEqual(  # no se registra dos veces
            self.client.post(self._accion(tramite), datos, format='json').status_code, 400
        )

    def test_corregir_y_anular_solo_admin(self):
        internacion = self._dejar_cama(self._internacion(), dias=4)
        url = self._accion(internacion)
        self.client.force_authenticate(self.secretaria)
        self.client.post(
            url, {'fecha_alta_gestion': self._hoy(), 'observacion': 'nota'}, format='json'
        )
        nueva = {'fecha_alta_gestion': self._hoy(1)}
        self.assertEqual(self.client.patch(url, nueva, format='json').status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)

        self.client.force_authenticate(self.admin)
        r = self.client.patch(url, nueva, format='json')
        self.assertEqual(r.data['fecha_alta_gestion'], self._hoy(1))
        self.assertEqual(r.data['alta_gestion_observacion'], 'nota')
        r = self.client.delete(url)
        self.assertEqual(r.data['estado_gestion'], 'EN_TRAMITE')
        self.assertIsNone(r.data['registrada_por_nombre'])
        self.assertEqual(self.client.delete(url).status_code, 400)

    def test_permisos_por_rol_y_sede(self):
        datos = {'fecha_alta_gestion': self._hoy()}
        for rol, lee, escribe in (
            ('secretaria_lab', 200, 200), ('medico', 200, 403), ('enfermeria', 200, 403),
            ('laboratorio', 200, 403), ('paciente', 403, 403), ('radiologo', 403, 403),
        ):
            internacion = self._dejar_cama(self._internacion())
            self.client.force_authenticate(self._user(rol))
            self.assertEqual(self.client.get(URL).status_code, lee, rol)
            self.assertEqual(
                self.client.post(self._accion(internacion), datos, format='json').status_code,
                escribe, rol,
            )
        # CEHTA: Internación solo lectura.
        internacion = self._dejar_cama(self._internacion())
        self.client.force_authenticate(self._user('secretaria', sedes=['CEHTA']))
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(
            self.client.post(self._accion(internacion), datos, format='json').status_code, 403
        )

    def test_patch_generico_no_modifica_alta_de_gestion(self):
        internacion = self._internacion()
        self.client.force_authenticate(self.admin)
        self.client.patch(
            f'/api/internacion/internaciones/{internacion.pk}/',
            {'fecha_alta_gestion': self._hoy(), 'seguimiento_gestion': True}, format='json',
        )
        internacion.refresh_from_db()
        self.assertIsNone(internacion.fecha_alta_gestion)
        self.assertFalse(internacion.seguimiento_gestion)
