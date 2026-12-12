"""Fusión de fichas de paciente duplicadas (P5)."""
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from historias_clinicas.models import Consulta, HistoriaClinica
from laboratorio.models import SolicitudExamen
from medicos.models import Especialidad, Medico
from pacientes.fusion import FusionPacienteError, ejecutar_fusion, planificar_fusion
from pacientes.models import Paciente, ProblemaClinico

User = get_user_model()

URL_PREVIEW = "/api/pacientes/fusion/previsualizar/"
URL_EJECUTAR = "/api/pacientes/fusion/ejecutar/"
URL_SOSPECHOSOS = "/api/pacientes/fusion/sospechosos/"


def _user(username, rol):
    return User.objects.create_user(username=username, password="x", rol=rol)


def _pac(dni, **kw):
    datos = {"nombre": "JUAN", "apellido": "PEREZ", "fecha_nacimiento": date(1980, 5, 5)}
    datos.update(kw)
    return Paciente.objects.create(dni=dni, **datos)


def _medico():
    esp, _ = Especialidad.objects.get_or_create(nombre="Clínica fusión")
    return Medico.objects.create(
        user=_user("med.fusion", "medico"),
        nombre="Dr",
        apellido="Fusion",
        matricula="MFU-001",
        especialidad=esp,
    )


def _consulta(paciente, medico):
    hc, _ = HistoriaClinica.objects.get_or_create(paciente=paciente)
    return Consulta.objects.create(
        historia_clinica=hc,
        medico=medico,
        fecha_hora_consulta=timezone.now(),
        motivo_consulta_detalle="control",
    )


@pytest.mark.django_db
class TestServicioFusion:
    def test_mueve_registros_y_borra_duplicado(self):
        conservar = _pac("111", telefono=None)
        duplicado = _pac("1110", telefono="2994001122")
        sol = SolicitudExamen.objects.create(paciente=duplicado, estado="FINALIZADO")
        problema = ProblemaClinico.objects.create(paciente=duplicado, texto="ASMA", estado="ACTIVO")

        resultado = ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)

        assert not Paciente.objects.filter(pk=duplicado.pk).exists()
        sol.refresh_from_db()
        assert sol.paciente_id == conservar.pk
        problema.refresh_from_db()
        assert problema.paciente_id == conservar.pk
        assert resultado["registros_movidos"]["laboratorio.solicitudexamen"] == 1
        conservar.refresh_from_db()
        assert conservar.telefono == "2994001122"
        assert "telefono" in resultado["campos_completados"]
        assert conservar.dni == "111"

    def test_no_completa_si_se_pide(self):
        conservar = _pac("222", telefono=None)
        duplicado = _pac("2220", telefono="123")
        ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk, completar_datos=False)
        conservar.refresh_from_db()
        assert conservar.telefono is None

    def test_adopta_dni_del_duplicado(self):
        conservar = _pac("3330")
        duplicado = _pac("333")
        ejecutar_fusion(
            conservar_id=conservar.pk, duplicado_id=duplicado.pk, usar_dni_duplicado=True
        )
        conservar.refresh_from_db()
        assert conservar.dni == "333"

    def test_une_historias_clinicas(self):
        medico = _medico()
        conservar = _pac("444")
        duplicado = _pac("4440")
        c1 = _consulta(conservar, medico)
        c2 = _consulta(duplicado, medico)

        plan = planificar_fusion(conservar, duplicado)
        assert plan.puede_fusionar
        assert any("historia clínica" in a for a in plan.avisos)

        ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)

        assert not HistoriaClinica.objects.filter(pk=duplicado.pk).exists()
        hc = HistoriaClinica.objects.get(paciente=conservar)
        assert set(hc.consultas.values_list("pk", flat=True)) == {c1.pk, c2.pk}

    def test_hc_solo_en_duplicado_pasa_a_conservado(self):
        medico = _medico()
        conservar = _pac("555")
        duplicado = _pac("5550")
        c = _consulta(duplicado, medico)

        ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)

        c.refresh_from_db()
        assert c.historia_clinica_id == conservar.pk

    def test_bloquea_ordenes_abiertas_mismo_dia_y_material(self):
        conservar = _pac("666")
        duplicado = _pac("6660")
        hoy = timezone.localdate()
        SolicitudExamen.objects.create(
            paciente=conservar, estado="PENDIENTE", fecha_programada_toma=hoy, material_pedido="SANGRE"
        )
        sol_dup = SolicitudExamen.objects.create(
            paciente=duplicado, estado="PENDIENTE", fecha_programada_toma=hoy, material_pedido="SANGRE"
        )

        with pytest.raises(FusionPacienteError) as exc:
            ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)
        assert "mismo día" in str(exc.value)
        assert Paciente.objects.filter(pk=duplicado.pk).exists()
        sol_dup.refresh_from_db()
        assert sol_dup.paciente_id == duplicado.pk

    def test_bloquea_dos_cuentas_de_usuario(self):
        conservar = _pac("777", user=_user("pac.a", "paciente"))
        duplicado = _pac("7770", user=_user("pac.b", "paciente"))
        with pytest.raises(FusionPacienteError):
            ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)

    def test_mueve_cuenta_de_usuario(self):
        cuenta = _user("pac.c", "paciente")
        conservar = _pac("888")
        duplicado = _pac("8880", user=cuenta)
        ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)
        conservar.refresh_from_db()
        assert conservar.user_id == cuenta.pk

    def test_problema_principal_no_rompe_constraint(self):
        conservar = _pac("999")
        duplicado = _pac("9990")
        ProblemaClinico.objects.create(paciente=conservar, texto="HTA", es_principal=True, estado="ACTIVO")
        p2 = ProblemaClinico.objects.create(paciente=duplicado, texto="DBT", es_principal=True, estado="ACTIVO")
        ejecutar_fusion(conservar_id=conservar.pk, duplicado_id=duplicado.pk)
        p2.refresh_from_db()
        assert p2.paciente_id == conservar.pk
        assert p2.es_principal is False

    def test_misma_ficha_bloquea(self):
        p = _pac("1010")
        with pytest.raises(FusionPacienteError):
            ejecutar_fusion(conservar_id=p.pk, duplicado_id=p.pk)


@pytest.mark.django_db
class TestApiFusion:
    @pytest.mark.parametrize("rol", ["admin", "secretaria_lab"])
    def test_roles_autorizados_fusionan(self, rol):
        conservar = _pac("A1")
        duplicado = _pac("A10")
        client = APIClient()
        client.force_authenticate(user=_user(f"u.{rol}", rol))

        r = client.get(URL_PREVIEW, {"conservar_id": conservar.pk, "duplicado_id": duplicado.pk})
        assert r.status_code == status.HTTP_200_OK
        assert r.data["puede_fusionar"] is True

        r = client.post(
            URL_EJECUTAR,
            {
                "conservar_id": conservar.pk,
                "duplicado_id": duplicado.pk,
                "confirmar_dni_duplicado": "A10",
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        assert not Paciente.objects.filter(pk=duplicado.pk).exists()

    @pytest.mark.parametrize("rol", ["secretaria", "medico", "laboratorio", "bioquimico", "enfermeria", "paciente"])
    def test_otros_roles_no_pueden(self, rol):
        conservar = _pac("B1")
        duplicado = _pac("B10")
        client = APIClient()
        client.force_authenticate(user=_user(f"u.{rol}", rol))
        for r in (
            client.get(URL_SOSPECHOSOS),
            client.get(URL_PREVIEW, {"conservar_id": conservar.pk, "duplicado_id": duplicado.pk}),
            client.post(
                URL_EJECUTAR,
                {"conservar_id": conservar.pk, "duplicado_id": duplicado.pk, "confirmar_dni_duplicado": "B10"},
                format="json",
            ),
        ):
            assert r.status_code == status.HTTP_403_FORBIDDEN
        assert Paciente.objects.filter(pk=duplicado.pk).exists()

    def test_dni_de_confirmacion_incorrecto(self):
        conservar = _pac("C1")
        duplicado = _pac("C10")
        client = APIClient()
        client.force_authenticate(user=_user("u.adm.c", "admin"))
        r = client.post(
            URL_EJECUTAR,
            {"conservar_id": conservar.pk, "duplicado_id": duplicado.pk, "confirmar_dni_duplicado": "C1"},
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        assert Paciente.objects.filter(pk=duplicado.pk).exists()

    def test_bloqueo_devuelve_409(self):
        conservar = _pac("D1")
        duplicado = _pac("D10")
        hoy = timezone.localdate()
        for p in (conservar, duplicado):
            SolicitudExamen.objects.create(
                paciente=p, estado="EN_PROCESO", fecha_programada_toma=hoy, material_pedido="ORINA"
            )
        client = APIClient()
        client.force_authenticate(user=_user("u.adm.d", "admin"))
        r = client.post(
            URL_EJECUTAR,
            {"conservar_id": conservar.pk, "duplicado_id": duplicado.pk, "confirmar_dni_duplicado": "D10"},
            format="json",
        )
        assert r.status_code == status.HTTP_409_CONFLICT
        assert r.data["bloqueos"]

    def test_sospechosos_agrupa_por_nombre(self):
        _pac("E1")
        _pac("E10")
        _pac("E2", nombre="OTRO", apellido="DISTINTO")
        client = APIClient()
        client.force_authenticate(user=_user("u.adm.e", "admin"))
        r = client.get(URL_SOSPECHOSOS)
        assert r.status_code == status.HTTP_200_OK
        dnis = [{p["dni"] for p in g} for g in r.data["grupos"]]
        assert {"E1", "E10"} in dnis
        assert all("E2" not in g for g in dnis)
