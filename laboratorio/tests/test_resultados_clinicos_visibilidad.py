"""Visibilidad de resultados LIMS: fuera del laboratorio, solo lo ya informado."""
from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()


@pytest.mark.django_db
class TestResultadosClinicosVisibilidad:
    def setup_method(self):
        self.suf = uuid.uuid4().hex[:8]
        self.client = APIClient(enforce_csrf_checks=False)
        self.esp = Especialidad.objects.create(nombre=f"Esp RV {self.suf}")
        self.paciente = Paciente.objects.create(
            dni=f"RV{self.suf[:8]}",
            nombre="Pac",
            apellido="ResVis",
        )
        self.med_user = User.objects.create_user(
            username=f"med_rv_{self.suf}",
            email=f"mrv{self.suf}@test.invalid",
            password="x",
            rol="medico",
        )
        self.medico = Medico.objects.create(
            nombre="Dr",
            apellido="RV",
            matricula=f"MR{self.suf}",
            especialidad=self.esp,
            user=self.med_user,
        )
        self.lab = User.objects.create_user(
            username=f"lab_rv_{self.suf}",
            email=f"lrv{self.suf}@test.invalid",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.sec = User.objects.create_user(
            username=f"sec_rv_{self.suf}",
            email=f"srv{self.suf}@test.invalid",
            password="x",
            rol="secretaria_lab",
        )
        # Secretaría institucional: sin valores clínicos (solo PDF/envío de informes liberados).
        self.sec_inst = User.objects.create_user(
            username=f"seci_rv_{self.suf}",
            email=f"sirv{self.suf}@test.invalid",
            password="x",
            rol="secretaria",
        )
        self.tm = TipoMuestra.objects.create(
            codigo=f"TMR{self.suf[:6]}",
            nombre="Sangre",
            activo=True,
        )
        self.te = TipoExamen.objects.create(
            codigo=f"GLR{self.suf[:6]}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tm,
            precio=1,
            activo=True,
        )
        self.sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        self.sol.tipos_examen.add(self.te)
        ResultadoExamen.objects.create(
            solicitud=self.sol,
            tipo_examen=self.te,
            valor_obtenido="99.9",
            es_patologico=False,
        )

    def _url(self):
        return f"/api/lab/solicitudes/{self.sol.pk}/"

    def _poner_estado(self, estado):
        SolicitudExamen.objects.filter(pk=self.sol.pk).update(
            estado=estado, observaciones="Conclusión del laboratorio"
        )

    @pytest.mark.parametrize("rol", ["medico", "enfermeria", "secretaria", "paciente"])
    @pytest.mark.parametrize(
        "estado,visible",
        [
            ("EN_PROCESO", False),
            ("LISTO_PARA_VALIDAR", False),
            ("INFORMADO_PARCIAL", True),
            ("FINALIZADO", True),
        ],
    )
    def test_fuera_del_laboratorio_solo_informado(self, rol, estado, visible):
        user = User.objects.create_user(
            username=f"ext_{rol}_{self.suf}", email=f"e{rol}{self.suf}@t.invalid",
            password="x", rol=rol,
        )
        if rol == "paciente":
            Paciente.objects.filter(pk=self.paciente.pk).update(user=user)
        self._poner_estado(estado)
        self.client.force_authenticate(user)
        r = self.client.get(self._url())
        # La orden y su estado se ven siempre; los valores, solo si se informaron.
        assert r.status_code == status.HTTP_200_OK, r.content
        body = r.json()
        assert body["estado"] == estado
        assert body["resultados_visibles"] is visible
        assert ("99.9" in r.content.decode()) is visible
        assert bool(body["observaciones"]) is visible
        esperado = status.HTTP_200_OK if visible else status.HTTP_403_FORBIDDEN
        for accion in ("analisis-longitudinal", "historial-analitos"):
            assert self.client.get(f"{self._url()}{accion}/").status_code == esperado

    @pytest.mark.parametrize("rol", ["laboratorio", "bioquimico", "secretaria_lab", "admin"])
    def test_laboratorio_ve_lo_guardado_sin_informar(self, rol):
        user = User.objects.create_user(
            username=f"int_{rol}_{self.suf}", email=f"i{rol}{self.suf}@t.invalid",
            password="x", rol=rol,
        )
        self.client.force_authenticate(user)
        body = self.client.get(self._url()).json()
        assert body["resultados"][0]["valor_obtenido"] == "99.9"
        assert body["resultados_visibles"] is True

    def test_medico_ve_resultados_si_finalizado(self):
        self.sol.estado = "FINALIZADO"
        self.sol.save(update_fields=["estado"])
        self.client.force_authenticate(self.med_user)
        r = self.client.get(self._url())
        assert r.status_code == status.HTTP_200_OK
        body = r.json()
        assert len(body["resultados"]) == 1
        assert body["resultados"][0]["valor_obtenido"] == "99.9"
        assert body.get("resultados_visibles") is True

    def test_lab_ve_resultados_aunque_en_proceso(self):
        self.client.force_authenticate(self.lab)
        r = self.client.get(self._url())
        assert r.status_code == status.HTTP_200_OK
        body = r.json()
        assert len(body["resultados"]) == 1
        assert body["resultados"][0]["valor_obtenido"] == "99.9"

    def test_secretaria_lista_incluye_en_proceso(self):
        self.client.force_authenticate(self.sec)
        r = self.client.get("/api/lab/solicitudes/")
        assert r.status_code == status.HTTP_200_OK
        data = r.json()
        results = data["results"] if isinstance(data, dict) else data
        ids = {row["id"] for row in results}
        assert self.sol.pk in ids
        row = next(item for item in results if item["id"] == self.sol.pk)
        # Listado no serializa valores clínicos (y no debe 500 por re-bind DRF).
        assert row.get("resultados") == []
        assert row.get("resultados_visibles") is False

    def test_lab_lista_no_falla_con_resultados_existentes(self):
        """Regresión: pop+restore de 'resultados' en list rompía DRF (AssertionError)."""
        self.client.force_authenticate(self.lab)
        r = self.client.get("/api/lab/solicitudes/")
        assert r.status_code == status.HTTP_200_OK
        data = r.json()
        results = data["results"] if isinstance(data, dict) else data
        assert any(row["id"] == self.sol.pk for row in results)

    def test_secretaria_institucional_detalle_ve_resultados(self):
        """Secretaría institucional lee los valores ya informados."""
        self._poner_estado("FINALIZADO")
        self.client.force_authenticate(self.sec_inst)
        r = self.client.get(self._url())
        assert r.status_code == status.HTTP_200_OK
        body = r.json()
        assert len(body["resultados"]) == 1
        assert body.get("resultados_visibles") is True

    def test_secretaria_lab_ve_resultados(self):
        """secretaria_lab es ROLES_LIMS_WRITE (carga resultados): ve los valores como laboratorio."""
        self.client.force_authenticate(self.sec)
        r = self.client.get(self._url())
        assert r.status_code == status.HTTP_200_OK
        body = r.json()
        assert len(body["resultados"]) == 1
        assert body["resultados"][0]["valor_obtenido"] == "99.9"

    def test_secretaria_institucional_lee_analisis_longitudinal(self):
        """Misma regla que el detalle: lectura clínica habilitada (usuario_puede_ver_resultados_lims)."""
        self._poner_estado("FINALIZADO")
        self.client.force_authenticate(self.sec_inst)
        r = self.client.get(f"/api/lab/solicitudes/{self.sol.pk}/analisis-longitudinal/")
        assert r.status_code == status.HTTP_200_OK
