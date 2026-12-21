"""Tests de evoluciones clínicas durante internación."""
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from internacion.models import Sector, Cama, Internacion
from internacion.services import InternacionClinicalService, InternacionClinicalError
from internacion.tests.helpers import unique_suffix
from medicos.models import Medico, Especialidad
from pacientes.models import Paciente
from turnos.models import Atencion, EvolucionInternacion

User = get_user_model()


class EvolucionInternacionTestCase(APITestCase):
    def setUp(self):
        suffix = unique_suffix()
        self.user = User.objects.create_user(
            username=f'med-int-{suffix}',
            password='testpass123',
            email=f'med-int-{suffix}@test.com',
            rol='medico',
        )
        esp, _ = Especialidad.objects.get_or_create(nombre=f'Cardio-{suffix}')
        self.medico = Medico.objects.create(
            matricula=f'MI-{suffix}',
            nombre='Carlos',
            apellido='Med',
            especialidad=esp,
            user=self.user,
        )
        self.paciente = Paciente.objects.create(
            dni=f'PI-{suffix}',
            nombre='Pedro',
            apellido='Lopez',
        )
        self.sector = Sector.objects.create(nombre=f'UCO-evo-{suffix}')
        self.cama = Cama.objects.create(
            nombre=f'C-evo-{suffix}',
            sector=self.sector,
            estado='DISPONIBLE',
        )
        self.internacion = Internacion.objects.create(
            paciente=self.paciente,
            cama=self.cama,
            medico=self.medico,
            diagnostico_ingreso='Insuficiencia cardíaca',
            activo=True,
        )

    def test_iniciar_evolucion_diaria_crea_atencion_y_registro(self):
        outcome = InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        self.assertEqual(outcome.atencion.contexto_atencion, Atencion.ContextoAtencion.INTERNACION)
        self.assertEqual(outcome.atencion.internacion_id, self.internacion.pk)
        self.assertIsNone(outcome.atencion.turno_id)
        self.assertEqual(
            outcome.evolucion.tipo_evolucion,
            EvolucionInternacion.TipoEvolucion.EVOLUCION_DIARIA,
        )

    def test_iniciar_evolucion_diaria_reutiliza_la_de_hoy(self):
        first = InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        second = InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        self.assertTrue(first.created_new)
        self.assertFalse(second.created_new)
        self.assertEqual(first.atencion.pk, second.atencion.pk)
        self.assertEqual(
            EvolucionInternacion.objects.filter(
                atencion__internacion=self.internacion,
                tipo_evolucion=EvolucionInternacion.TipoEvolucion.EVOLUCION_DIARIA,
            ).count(),
            1,
        )

    def test_interconsulta_sin_limite_diario(self):
        InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        outcome = InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
            tipo_evolucion=EvolucionInternacion.TipoEvolucion.INTERCONSULTA,
        )
        self.assertEqual(
            outcome.evolucion.tipo_evolucion,
            EvolucionInternacion.TipoEvolucion.INTERCONSULTA,
        )

    def test_api_iniciar_evolucion(self):
        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{self.internacion.pk}/iniciar-evolucion/'
        response = self.client.post(url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['contexto_atencion'], 'INTERNACION')
        self.assertIn('evolucion_internacion', response.data)
        second = self.client.post(url, {}, format='json')
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(second.data['id'], response.data['id'])

    def test_api_evoluciones_lista_por_internacion(self):
        InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{self.internacion.pk}/evoluciones/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['evolucion_diaria_hoy'])
        self.assertEqual(len(response.data['atenciones']), 1)

    def test_no_evolucion_en_internacion_inactiva(self):
        self.internacion.fecha_alta = timezone.now()
        self.internacion.save()
        with self.assertRaises(InternacionClinicalError):
            InternacionClinicalService.iniciar_evolucion_internacion(
                self.internacion,
                medico=self.medico,
            )

    def test_numero_internacion_autogenerado(self):
        self.assertTrue(self.internacion.numero_internacion)
        self.assertTrue(self.internacion.numero_internacion.startswith('INT-'))

    def test_filtro_atenciones_por_contexto(self):
        InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        self.client.force_authenticate(user=self.user)
        response = self.client.get(
            '/api/atenciones/',
            {'paciente': self.paciente.pk, 'contexto_atencion': 'INTERNACION'},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['contexto_atencion'], 'INTERNACION')

    def test_api_contexto_revista_incluye_labs_estudios_y_soap(self):
        from estudios.models import EstudioComplementario, TipoEstudioComplementario
        from laboratorio.models import TipoMuestra, TipoExamen, SolicitudExamen, ResultadoExamen
        from laboratorio.models_microbiologia import (
            EstudioMicrobiologia,
            TipoCultivoMicrobiologia,
            TipoMuestraMicrobiologia,
        )
        from laboratorio.origen_solicitud import AMBULATORIO_CEHTA, INTERNACION_UCO

        outcome = InternacionClinicalService.iniciar_evolucion_internacion(
            self.internacion,
            medico=self.medico,
        )
        outcome.evolucion.analisis = 'Mejora clínica'
        outcome.evolucion.save(update_fields=['analisis'])

        suffix = unique_suffix()
        tipo_muestra = TipoMuestra.objects.create(
            codigo=f'SNG{suffix}'[:20],
            nombre='Sangre',
        )
        tipo_examen = TipoExamen.objects.create(
            codigo=f'GLU{suffix}'[:20],
            nombre='Glucosa',
            tipo_muestra_requerida=tipo_muestra,
            precio=10,
            activo=True,
        )
        solicitud = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=INTERNACION_UCO,
            estado='EN_PROCESO',
        )
        solicitud.tipos_examen.add(tipo_examen)
        ResultadoExamen.objects.create(
            solicitud=solicitud,
            tipo_examen=tipo_examen,
            valor_obtenido='110',
            unidad='mg/dL',
        )
        solicitud.estado = 'FINALIZADO'
        solicitud.save(update_fields=['estado'])
        ambulatoria = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=AMBULATORIO_CEHTA,
            estado='FINALIZADO',
        )
        ambulatoria.tipos_examen.add(tipo_examen)
        cultivo = TipoCultivoMicrobiologia.objects.create(
            codigo=f'URO{suffix}'[:20],
            nombre='Urocultivo',
            activo=True,
        )
        muestra_micro = TipoMuestraMicrobiologia.objects.create(
            codigo=f'ORI{suffix}'[:20],
            nombre='Orina',
            activo=True,
        )
        estudio_micro = EstudioMicrobiologia.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=INTERNACION_UCO,
            tipo_cultivo=cultivo,
            tipo_muestra_micro=muestra_micro,
            tipo_estudio=cultivo.codigo,
            estado='PENDIENTE',
        )
        EstudioMicrobiologia.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=AMBULATORIO_CEHTA,
            tipo_cultivo=cultivo,
            tipo_muestra_micro=muestra_micro,
            tipo_estudio=cultivo.codigo,
            estado='PENDIENTE',
        )
        tipo_est = TipoEstudioComplementario.objects.create(
            nombre=f'RX torax {suffix}',
            practica=TipoEstudioComplementario.Modalidad.IMAGEN_RX,
        )
        EstudioComplementario.objects.create(
            paciente=self.paciente,
            tipo_estudio=tipo_est,
            practica=tipo_est.practica,
            estado=EstudioComplementario.Estado.SOLICITADO,
            medico_solicitante=self.medico,
        )

        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{self.internacion.pk}/contexto-revista/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['paciente_id'], self.paciente.pk)
        self.assertIsNotNone(response.data['evolucion_hoy'])
        self.assertEqual(response.data['evolucion_hoy']['analisis'], 'Mejora clínica')
        labs_por_id = {item['id']: item for item in response.data['laboratorio']}
        self.assertEqual(set(labs_por_id), {solicitud.pk, ambulatoria.pk})
        self.assertEqual(labs_por_id[ambulatoria.pk]['ambito'], 'AMBULATORIO')
        lab = labs_por_id[solicitud.pk]
        self.assertEqual(lab['ambito'], 'INTERNACION')
        self.assertTrue(lab['es_de_hoy'])
        self.assertIn('fecha_programada_toma', lab)
        self.assertEqual(
            lab['fecha_programada_toma'],
            solicitud.fecha_programada_toma.isoformat(),
        )
        self.assertIn('orden_grupos_informe', lab)
        self.assertIn('paneles_resumen', lab)
        self.assertTrue(lab['resultados_visibles'])
        # Cargado sin informar: el médico ve la orden, no los valores.
        SolicitudExamen.objects.filter(pk=solicitud.pk).update(estado='LISTO_PARA_VALIDAR')
        sin_informar = {
            item['id']: item for item in self.client.get(url).data['laboratorio']
        }[solicitud.pk]
        self.assertEqual(sin_informar['resultados'], [])
        self.assertFalse(sin_informar['tiene_resultados'])
        self.assertFalse(sin_informar['resultados_visibles'])
        self.assertIn('tipos_examen', lab)
        self.assertEqual(len(lab['resultados']), 1)
        self.assertEqual(lab['resultados'][0]['tipo_examen'], tipo_examen.id)
        self.assertEqual(lab['resultados'][0]['tipo_examen_codigo'], tipo_examen.codigo)
        self.assertEqual(lab['resultados'][0]['valor_obtenido'], '110')
        self.assertEqual(len(response.data['microbiologia']), 2)
        micro = next(m for m in response.data['microbiologia'] if m['id'] == estudio_micro.pk)
        self.assertEqual(micro['ambito'], 'INTERNACION')
        self.assertEqual(micro['estado'], 'PENDIENTE')
        self.assertEqual(micro['cultivo_nombre'], 'Urocultivo')
        self.assertEqual(len(response.data['estudios']), 1)

    def test_contexto_revista_incluye_labs_de_guardia_al_derivar(self):
        """Pedidos de la atención de guardia deben verse en la cama del mismo episodio."""
        from datetime import timedelta

        from historias_clinicas.models import Consulta, HistoriaClinica
        from laboratorio.models import TipoMuestra, TipoExamen, SolicitudExamen
        from laboratorio.origen_solicitud import GUARDIA

        suffix = unique_suffix()
        # setUp ya dejó al paciente internado: liberar para poder abrir guardia primero.
        self.internacion.activo = False
        self.internacion.fecha_alta = timezone.now()
        self.internacion.save(update_fields=['activo', 'fecha_alta'])
        self.cama.estado = 'DISPONIBLE'
        self.cama.save(update_fields=['estado'])

        atencion_guardia = Atencion.objects.create(
            paciente=self.paciente,
            medico_principal=self.medico,
            contexto_atencion=Atencion.ContextoAtencion.GUARDIA,
            tipo_atencion=Atencion.ContextoAtencion.GUARDIA,
            estado_clinico=Atencion.EstadoClinico.ABIERTA,
        )
        Atencion.objects.filter(pk=atencion_guardia.pk).update(
            fecha_admision=timezone.now() - timedelta(hours=6),
        )
        atencion_guardia.refresh_from_db()
        hc, _ = HistoriaClinica.objects.get_or_create(paciente=self.paciente)
        consulta = Consulta.objects.create(
            historia_clinica=hc,
            medico=self.medico,
            atencion=atencion_guardia,
            fecha_hora_consulta=atencion_guardia.fecha_admision,
            motivo_consulta_detalle='Dolor precordial',
        )
        tipo_muestra = TipoMuestra.objects.create(
            codigo=f'SGG{suffix}'[:20],
            nombre='Sangre',
        )
        tipo_examen = TipoExamen.objects.create(
            codigo=f'TRO{suffix}'[:20],
            nombre='Troponina',
            tipo_muestra_requerida=tipo_muestra,
            precio=10,
            activo=True,
        )
        solicitud_guardia = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=GUARDIA,
            estado='EN_PROCESO',
            consulta_hc=consulta,
        )
        solicitud_guardia.tipos_examen.add(tipo_examen)
        SolicitudExamen.objects.filter(pk=solicitud_guardia.pk).update(
            fecha_solicitud=timezone.now() - timedelta(hours=4),
        )

        internacion = Internacion.objects.create(
            paciente=self.paciente,
            cama=self.cama,
            medico=self.medico,
            diagnostico_ingreso='SCA',
            activo=True,
            atencion_origen=atencion_guardia,
        )
        self.cama.estado = 'OCUPADA'
        self.cama.save(update_fields=['estado'])

        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{internacion.pk}/contexto-revista/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        labs_por_id = {item['id']: item for item in response.data['laboratorio']}
        self.assertIn(solicitud_guardia.pk, labs_por_id)
        self.assertEqual(labs_por_id[solicitud_guardia.pk]['ambito'], 'GUARDIA')

    def test_contexto_revista_ambulatorio_solo_dentro_de_ventana(self):
        from datetime import timedelta

        from internacion.services import LAB_AMBULATORIO_DIAS_PREVIOS_INGRESO
        from laboratorio.models import TipoMuestra, TipoExamen, SolicitudExamen
        from laboratorio.origen_solicitud import AMBULATORIO_ICPL

        suffix = unique_suffix()
        tipo_muestra = TipoMuestra.objects.create(codigo=f'SNA{suffix}'[:20], nombre='Sangre')
        tipo_examen = TipoExamen.objects.create(
            codigo=f'TSH{suffix}'[:20],
            nombre='TSH',
            tipo_muestra_requerida=tipo_muestra,
            precio=10,
            activo=True,
        )
        ingreso = self.internacion.fecha_ingreso
        reciente = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=AMBULATORIO_ICPL,
            estado='FINALIZADO',
        )
        vieja = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=AMBULATORIO_ICPL,
            estado='FINALIZADO',
        )
        for sol in (reciente, vieja):
            sol.tipos_examen.add(tipo_examen)
        SolicitudExamen.objects.filter(pk=reciente.pk).update(
            fecha_solicitud=ingreso - timedelta(days=30),
        )
        SolicitudExamen.objects.filter(pk=vieja.pk).update(
            fecha_solicitud=ingreso - timedelta(days=LAB_AMBULATORIO_DIAS_PREVIOS_INGRESO + 5),
        )

        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{self.internacion.pk}/contexto-revista/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        labs_por_id = {item['id']: item for item in response.data['laboratorio']}
        self.assertIn(reciente.pk, labs_por_id)
        self.assertEqual(labs_por_id[reciente.pk]['ambito'], 'AMBULATORIO')
        self.assertNotIn(vieja.pk, labs_por_id)

    def test_contexto_revista_orden_manana_no_es_de_hoy(self):
        from datetime import timedelta

        from laboratorio.models import TipoMuestra, TipoExamen, SolicitudExamen
        from laboratorio.origen_solicitud import INTERNACION_UCO

        suffix = unique_suffix()
        tipo_muestra = TipoMuestra.objects.create(
            codigo=f'SNM{suffix}'[:20],
            nombre='Sangre',
        )
        tipo_examen = TipoExamen.objects.create(
            codigo=f'URE{suffix}'[:20],
            nombre='Urea',
            tipo_muestra_requerida=tipo_muestra,
            precio=10,
            activo=True,
        )
        manana = timezone.localdate() + timedelta(days=1)
        solicitud = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud=INTERNACION_UCO,
            estado='PENDIENTE',
            fecha_programada_toma=manana,
        )
        solicitud.tipos_examen.add(tipo_examen)

        self.client.force_authenticate(user=self.user)
        url = f'/api/internacion/internaciones/{self.internacion.pk}/contexto-revista/'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['laboratorio']), 1)
        lab = response.data['laboratorio'][0]
        self.assertEqual(lab['id'], solicitud.pk)
        self.assertEqual(lab['fecha_programada_toma'], manana.isoformat())
        self.assertFalse(lab['es_de_hoy'])
