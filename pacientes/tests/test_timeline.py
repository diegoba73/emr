"""Timeline clínica: eventos LIMS alineados con permiso de lectura del rol."""
from datetime import date

import pytest
from django.contrib.auth import get_user_model

from laboratorio.models import SolicitudExamen
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente
from pacientes.services_timeline import build_paciente_timeline
from turnos.models import Atencion

User = get_user_model()


@pytest.mark.django_db
class TestTimelineLimsVisibilidadMedico:
    def setup_method(self):
        self.paciente = Paciente.objects.create(
            dni="TL-LAB-001",
            nombre="Ana",
            apellido="Timeline",
            fecha_nacimiento=date(1990, 1, 1),
        )
        esp = Especialidad.objects.create(nombre="Esp Timeline Lab")
        self.user_medico = User.objects.create_user(
            username="medico.timeline.lab",
            email="medico.timeline@example.com",
            password="x",
            rol="medico",
        )
        self.medico = Medico.objects.create(
            user=self.user_medico,
            nombre="Dr",
            apellido="Propio",
            matricula="MAT-TL-OWN",
            especialidad=esp,
        )
        self.otro_medico = Medico.objects.create(
            nombre="Dr",
            apellido="Ajeno",
            matricula="MAT-TL-OTH",
            especialidad=esp,
        )
        self.sol_propia = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
        )
        self.sol_ajena = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.otro_medico,
            origen_solicitud="AMBULATORIO_CEHTA",
        )
        self.sol_externa = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=None,
            medico_externo_nombre="Dr Papel",
            origen_solicitud="AMBULATORIO_CEHTA",
        )

    def _lab_ids(self, events):
        return {
            ev["meta"]["solicitud_examen_id"]
            for ev in events
            if ev.get("type") == "solicitud" and ev.get("meta", {}).get("solicitud_examen_id")
        }

    def test_medico_sin_vinculo_ve_todas_las_ordenes_en_timeline(self):
        """Regla confirmada por el usuario (2026-12-10): todos los médicos leen todas
        las órdenes LIMS (usuario_puede_ver_solicitud_lims, desde d00daee)."""
        events = build_paciente_timeline(self.paciente.id, user=self.user_medico)
        assert self._lab_ids(events) == {
            self.sol_propia.id,
            self.sol_ajena.id,
            self.sol_externa.id,
        }

    def test_medico_con_vinculo_ve_labs_de_otros_en_timeline(self):
        Atencion.objects.create(
            paciente=self.paciente,
            medico_principal=self.medico,
            tipo_atencion="CONSULTORIO",
            tipo_intervencion="CONSULTA",
            estado_clinico="ABIERTA",
        )
        events = build_paciente_timeline(self.paciente.id, user=self.user_medico)
        assert self._lab_ids(events) == {
            self.sol_propia.id,
            self.sol_ajena.id,
            self.sol_externa.id,
        }

    def test_admin_ve_todas_las_ordenes_lims_en_timeline(self):
        admin = User.objects.create_user(
            username="admin.timeline.lab",
            email="admin.timeline@example.com",
            password="x",
            rol="admin",
            is_staff=True,
        )
        events = build_paciente_timeline(self.paciente.id, user=admin)
        assert self._lab_ids(events) == {
            self.sol_propia.id,
            self.sol_ajena.id,
            self.sol_externa.id,
        }

    def test_lab_event_incluye_date_lines_solicitud(self):
        events = build_paciente_timeline(self.paciente.id, user=self.user_medico)
        lab = next(
            ev
            for ev in events
            if ev.get("meta", {}).get("solicitud_examen_id") == self.sol_propia.id
        )
        assert lab.get("date_lines")
        assert lab["date_lines"][0].startswith("Solicitud:")
        assert lab["meta"]["date_lines"] == lab["date_lines"]

    def test_estudio_micro_aparece_en_timeline(self):
        from laboratorio.models_microbiologia import (
            EstudioMicrobiologia,
            TipoCultivoMicrobiologia,
        )

        cultivo = TipoCultivoMicrobiologia.objects.create(
            codigo="UROCULT_TL",
            nombre="Urocultivo",
            activo=True,
        )
        est = EstudioMicrobiologia.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            tipo_cultivo=cultivo,
            tipo_estudio="UROCULTIVO",
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="PENDIENTE",
            fecha_programada_toma=date.today(),
        )
        events = build_paciente_timeline(self.paciente.id, user=self.user_medico)
        micro = next(
            ev
            for ev in events
            if ev.get("meta", {}).get("estudio_microbiologia_id") == est.id
        )
        assert micro["title"].startswith("Microbiología")
        assert micro["navigate_to"] == f"/laboratorio/microbiologia/estudios/{est.id}"
        assert micro["date_lines"][0].startswith("Solicitud:")
        assert any(ln.startswith("Extracción:") for ln in micro["date_lines"])
