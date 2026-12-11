"""
Proyección ConsultaAmbulatoria → Consulta HC: propiedad de campos y propagación de borrados.
Datos sintéticos.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from historias_clinicas.models import Consulta
from historias_clinicas.services import (
    proyeccion_previa_ambulatoria,
    sync_consulta_hc_desde_ambulatoria,
)
from medicos.models import Medico
from pacientes.models import Paciente
from turnos.models import Atencion, ConsultaAmbulatoria, Recurso, Turno

User = get_user_model()


class SyncConsultaHcDesdeAmbulatoriaTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.medico_user = User.objects.create_user(
            username='medico_sync', password='x', rol='medico',
        )
        self.medico = Medico.objects.create(
            user=self.medico_user, nombre='Ana', apellido='Sync', matricula='S-001',
        )
        self.paciente = Paciente.objects.create(
            nombre='Sintetico', apellido='Sync', dni='90000001', fecha_nacimiento='1990-01-01',
        )
        recurso = Recurso.objects.create(
            nombre='Consultorio Sync',
            ubicacion=Recurso.Ubicacion.CEHTA,
            tipo_recurso=Recurso.TipoRecurso.CONSULTORIO,
            activo=True,
        )
        turno = Turno.objects.create(
            paciente=self.paciente,
            medico=self.medico,
            recurso=recurso,
            fecha_hora_inicio=timezone.now(),
            fecha_hora_fin=timezone.now() + timedelta(hours=1),
            estado=Turno.Estado.CONFIRMADO,
        )
        self.atencion = Atencion.objects.create(
            turno=turno,
            paciente=self.paciente,
            medico_principal=self.medico,
            tipo_atencion=Recurso.TipoRecurso.CONSULTORIO,
            tipo_intervencion=Atencion.TipoIntervencion.CONSULTA,
            estado_clinico=Atencion.EstadoClinico.ABIERTA,
        )
        self.url = f'/api/atenciones/{self.atencion.id}/registrar-consulta/'
        self.client.force_authenticate(user=self.medico_user)

    def _registrar(self, data):
        response = self.client.post(self.url, data, format='json')
        self.assertIn(response.status_code, (200, 201), response.data)
        return Consulta.objects.get(atencion=self.atencion)

    def _inicial(self):
        return self._registrar({
            'anamnesis': 'Dolor torácico',
            'diagnostico_presuntivo': 'Angina estable',
            'alergias': 'Penicilina',
            'observaciones_medicas': 'Control en 7 días',
        })

    def test_alta_proyecta_dx_y_notas(self):
        hc = self._inicial()
        self.assertEqual(hc.diagnostico_presuntivo, 'Angina estable')
        self.assertEqual(hc.notas_medicas, 'Alergias: Penicilina\n\nControl en 7 días')

    def test_borrar_dx_en_ambulatoria_limpia_hc(self):
        hc = self._inicial()
        hc2 = self._registrar({'diagnostico_presuntivo': ''})
        self.assertEqual(hc2.pk, hc.pk)
        self.assertEqual(hc2.diagnostico_presuntivo, '')
        self.assertEqual(hc2.notas_medicas, 'Alergias: Penicilina\n\nControl en 7 días')

    def test_dx_null_tambien_limpia(self):
        self._inicial()
        hc = self._registrar({'diagnostico_presuntivo': None})
        self.assertEqual(hc.diagnostico_presuntivo, '')

    def test_vaciar_todas_las_notas_limpia_hc(self):
        self._inicial()
        hc = self._registrar({'alergias': '', 'observaciones_medicas': None})
        self.assertEqual(hc.notas_medicas, '')
        self.assertEqual(hc.diagnostico_presuntivo, 'Angina estable')

    def test_borrado_parcial_de_notas_reproyecta(self):
        self._inicial()
        hc = self._registrar({'alergias': ''})
        self.assertEqual(hc.notas_medicas, 'Control en 7 días')

    def test_campos_omitidos_no_cambian(self):
        self._inicial()
        hc = self._registrar({'examen_fisico': 'Normal'})
        self.assertEqual(hc.diagnostico_presuntivo, 'Angina estable')
        self.assertEqual(hc.notas_medicas, 'Alergias: Penicilina\n\nControl en 7 días')
        self.assertEqual(hc.anamnesis, 'Dolor torácico')
        self.assertEqual(hc.examen_fisico, 'Normal')

    def test_definitivo_prevalece_y_al_borrarlo_vuelve_presuntivo(self):
        self._inicial()
        hc = self._registrar({'diagnostico_definitivo': 'IAM sin elevación ST'})
        self.assertEqual(hc.diagnostico_presuntivo, 'IAM sin elevación ST')
        hc = self._registrar({'diagnostico_definitivo': ''})
        self.assertEqual(hc.diagnostico_presuntivo, 'Angina estable')

    def test_reintento_del_borrado_es_idempotente(self):
        self._inicial()
        self._registrar({'diagnostico_presuntivo': '', 'alergias': '', 'observaciones_medicas': ''})
        hc = self._registrar({'diagnostico_presuntivo': '', 'alergias': '', 'observaciones_medicas': ''})
        self.assertEqual(hc.diagnostico_presuntivo, '')
        self.assertEqual(hc.notas_medicas, '')
        self.assertEqual(Consulta.objects.filter(atencion=self.atencion).count(), 1)

    def test_no_borra_contenido_editado_directamente_en_hc(self):
        hc = self._inicial()
        Consulta.objects.filter(pk=hc.pk).update(
            diagnostico_presuntivo='Dx editado en HC',
            notas_medicas='Nota propia de HC',
        )
        hc = self._registrar({'diagnostico_presuntivo': '', 'alergias': '', 'observaciones_medicas': ''})
        self.assertEqual(hc.diagnostico_presuntivo, 'Dx editado en HC')
        self.assertEqual(hc.notas_medicas, 'Nota propia de HC')

    def test_no_borra_signos_vitales_agregados_por_evolucion(self):
        hc = self._inicial()
        Consulta.objects.filter(pk=hc.pk).update(
            notas_medicas=f'{hc.notas_medicas}\nSV: TA 120/80',
        )
        hc = self._registrar({'alergias': '', 'observaciones_medicas': ''})
        self.assertIn('SV: TA 120/80', hc.notas_medicas)

    def test_alta_sobre_consulta_hc_preexistente_no_borra(self):
        hc = Consulta.objects.create(
            historia_clinica=self._historia(),
            medico=self.medico,
            turno=self.atencion.turno,
            fecha_hora_consulta=timezone.now(),
            diagnostico_presuntivo='Dx previo del turno',
            notas_medicas='Notas previas',
        )
        hc2 = self._registrar({'anamnesis': 'Algo'})
        self.assertEqual(hc2.pk, hc.pk)
        self.assertEqual(hc2.diagnostico_presuntivo, 'Dx previo del turno')
        self.assertEqual(hc2.notas_medicas, 'Notas previas')

    def test_servicio_sin_previo_conserva_comportamiento_historico(self):
        hc = self._inicial()
        amb = ConsultaAmbulatoria.objects.get(atencion=self.atencion)
        amb.diagnostico_presuntivo = ''
        amb.save()
        sync_consulta_hc_desde_ambulatoria(amb)
        hc.refresh_from_db()
        self.assertEqual(hc.diagnostico_presuntivo, 'Angina estable')

    def test_proyeccion_previa_de_instancia_nueva_es_none(self):
        self.assertIsNone(proyeccion_previa_ambulatoria(None))
        self.assertIsNone(proyeccion_previa_ambulatoria(ConsultaAmbulatoria(atencion=self.atencion)))

    def _historia(self):
        from historias_clinicas.models import HistoriaClinica
        historia, _ = HistoriaClinica.objects.get_or_create(paciente=self.paciente)
        return historia
