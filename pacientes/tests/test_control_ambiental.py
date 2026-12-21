"""Fichas de control ambiental (``Paciente.es_control_ambiental``)."""
from datetime import date
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from laboratorio.models import SolicitudExamen
from pacientes.fusion import FusionPacienteError, ejecutar_fusion
from pacientes.models import ObraSocial, Paciente, PacienteAfiliacion
from pacientes.obras_sociales import ensure_seed_obras_sociales
from pacientes.services import ensure_paciente_linked_to_user

User = get_user_model()


def _client(username, rol="admin"):
    user = User.objects.create_user(
        username=username, email=f"{username}@example.com", password="x",
        rol=rol, is_staff=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestAltaControlAmbiental:
    def setup_method(self):
        ensure_seed_obras_sociales()

    def test_persona_con_numero_en_nombre_sigue_rechazada(self):
        client = _client("amb.persona")
        resp = client.post("/api/pacientes/", {
            "dni": "30111222", "nombre": "UCO 4", "apellido": "BOX",
            "fecha_nacimiento": "2000-01-01", "obra_social": "PARTICULAR",
        }, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "nombre" in resp.data

    def test_control_minimo_genera_dni_y_particular(self):
        client = _client("amb.min")
        resp = client.post("/api/pacientes/", {
            "nombre": "uco 4", "apellido": "box", "es_control_ambiental": True,
        }, format="json")
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        p = Paciente.objects.get(pk=resp.data["id"])
        assert p.es_control_ambiental is True
        assert p.nombre == "UCO 4"
        assert p.apellido == "BOX"
        assert p.dni == "AMB-000001"
        assert p.fecha_nacimiento is None
        assert p.obra_social.codigo == "PARTICULAR"

        resp2 = client.post("/api/pacientes/", {
            "nombre": "UCO 5", "es_control_ambiental": True,
        }, format="json")
        assert resp2.status_code == status.HTTP_201_CREATED, resp2.data
        assert resp2.data["dni"] == "AMB-000002"

    def test_control_con_codigo_propio(self):
        client = _client("amb.cod")
        resp = client.post("/api/pacientes/", {
            "nombre": "HELADERA 2", "dni": "amb-hel2", "es_control_ambiental": True,
        }, format="json")
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["dni"] == "AMB-HEL2"

    def test_control_sin_nombre_400(self):
        client = _client("amb.sinnom")
        resp = client.post("/api/pacientes/", {"es_control_ambiental": True}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "nombre" in resp.data

    def test_persona_sin_dni_400(self):
        client = _client("amb.sindni")
        resp = client.post("/api/pacientes/", {
            "nombre": "Juan", "apellido": "Perez",
            "fecha_nacimiento": "1990-01-01", "obra_social": "PARTICULAR",
        }, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "dni" in resp.data

    def test_editar_control_admite_numeros_y_no_cambia_flag(self):
        client = _client("amb.edit")
        p = Paciente.objects.create(dni="AMB-000010", nombre="UCO 4", es_control_ambiental=True)
        resp = client.patch(f"/api/pacientes/{p.pk}/", {"nombre": "UCO 4 B"}, format="json")
        assert resp.status_code == status.HTTP_200_OK, resp.data
        resp = client.patch(f"/api/pacientes/{p.pk}/", {"es_control_ambiental": False}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_edicion_comun_no_convierte_ni_siendo_admin(self):
        client = _client("amb.toggle")
        p = Paciente.objects.create(dni="30111223", nombre="JUAN", apellido="PEREZ")
        resp = client.patch(f"/api/pacientes/{p.pk}/", {"es_control_ambiental": True}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_alta_desde_formulario_sin_cobertura_ni_demografia(self):
        resp = _client("amb.form", "secretaria_lab").post("/api/pacientes/", {
            "nombre": "UCO 4", "apellido": "", "dni": "", "observaciones": "Box vacío",
            "es_control_ambiental": True,
        }, format="json")
        assert resp.status_code == 201, resp.data
        assert resp.data["dni"].startswith("AMB-")
        assert resp.data["obra_social"] == "PARTICULAR"
        assert resp.data["observaciones"] == "Box vacío"
        assert not resp.data["sexo"] and not resp.data["fecha_nacimiento"]


def _duplicar_sin_flag(origen, dni):
    """INSERT ... SELECT que omite PK y ``es_control_ambiental``, como un backend anterior."""
    from django.db import connection

    q = connection.ops.quote_name
    columnas = [
        f.column for f in Paciente._meta.concrete_fields
        if not f.primary_key and f.name not in {"es_control_ambiental", "dni"}
    ]
    lista = ", ".join(q(c) for c in columnas)
    tabla, pk = q(Paciente._meta.db_table), q(Paciente._meta.pk.column)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {tabla} ({q('dni')}, {lista}) SELECT %s, {lista} FROM {tabla} WHERE {pk} = %s",
            [dni, origen.pk],
        )
    return Paciente.objects.get(dni=dni)


@pytest.mark.django_db
def test_insert_sin_columna_usa_default_de_bd_y_conserva_true_explicito():
    persona = Paciente.objects.create(nombre="ANA", apellido="PRUEBA", dni="TEST-DBDEF-1")
    sitio = Paciente.objects.create(nombre="UCO 4", dni="TEST-DBDEF-2", es_control_ambiental=True)

    copia = _duplicar_sin_flag(sitio, "TEST-DBDEF-3")
    assert copia.es_control_ambiental is False
    assert copia.pk not in {persona.pk, sitio.pk}
    assert _duplicar_sin_flag(persona, "TEST-DBDEF-4").es_control_ambiental is False
    assert Paciente.objects.get(pk=sitio.pk).es_control_ambiental is True


@pytest.mark.django_db
class TestConversionAmbiental:
    def setup_method(self):
        self.ficha = Paciente.objects.create(
            nombre="SALA", apellido="BOX", dni="76543210", sexo="O",
            fecha_nacimiento=date(1990, 2, 1), email="sitio@example.com",
            observaciones="Conservar", antecedentes_personales="Dato anterior",
        )
        self.url = f"/api/pacientes/{self.ficha.pk}/convertir-control-ambiental/"

    def test_solo_cambia_tipo_y_trazabilidad(self, django_capture_on_commit_callbacks):
        admin = User.objects.create_user(username="amb.admin", rol="admin", is_staff=False)
        client = APIClient()
        client.force_authenticate(user=admin)
        cobertura = ObraSocial.objects.create(codigo="TEST-AMB", nombre="Cobertura de prueba")
        self.ficha.obra_social = cobertura
        self.ficha.save()
        afil = PacienteAfiliacion.objects.create(paciente=self.ficha, obra_social=cobertura, es_principal=True)
        orden = SolicitudExamen.objects.create(paciente=self.ficha, estado="FINALIZADO")
        antes = Paciente.objects.filter(pk=self.ficha.pk).values().get()
        with patch("laboratorio.calculos_derivados.recalcular_derivados_ordenes_abiertas_paciente") as recalcular:
            with django_capture_on_commit_callbacks(execute=True):
                resp = client.post(self.url, {"confirmar": True}, format="json")
            recalcular.assert_not_called()
        assert resp.status_code == 200, resp.data
        assert resp.data["es_control_ambiental"] is True
        despues = Paciente.objects.filter(pk=self.ficha.pk).values().get()
        assert despues["modificado_por_id"] == admin.pk
        assert despues["es_control_ambiental"] is True
        assert all(antes[k] == despues[k] for k in antes if k not in {
            "es_control_ambiental", "modificado_por_id", "ultima_actualizacion",
        })
        assert PacienteAfiliacion.objects.filter(pk=afil.pk, paciente=self.ficha, es_principal=True).exists()
        assert SolicitudExamen.objects.filter(pk=orden.pk, paciente=self.ficha, estado="FINALIZADO").exists()
        evento = AuditEvent.objects.get(
            module="pacientes", action="UPDATE", actor=admin, entity_id=str(self.ficha.pk),
        )
        assert evento.before_state == {"es_control_ambiental": False}
        assert evento.after_state == {"es_control_ambiental": True}
        assert evento.metadata == {"accion": "convertir_control_ambiental"}
        assert client.post(self.url, {"confirmar": True}, format="json").status_code == 409

    @pytest.mark.parametrize("rol", ["medico", "secretaria", "secretaria_lab", "laboratorio", "paciente"])
    def test_staff_no_admin_denegado(self, rol):
        client = _client("amb.staff", rol)
        assert client.post(self.url, {"confirmar": True}, format="json").status_code == 403
        self.ficha.refresh_from_db()
        assert not self.ficha.es_control_ambiental

    @pytest.mark.parametrize("datos", [{}, {"confirmar": False}, {"confirmar": 1}, {"confirmar": True, "sexo": ""}])
    def test_requiere_confirmacion_exclusiva(self, datos):
        assert _client("amb.invalid").post(self.url, datos, format="json").status_code == 400
        self.ficha.refresh_from_db()
        assert not self.ficha.es_control_ambiental

    def test_bloquea_ficha_con_cuenta(self):
        self.ficha.user = User.objects.create_user(username="amb.cuenta", rol="paciente")
        self.ficha.save()
        assert _client("amb.link").post(self.url, {"confirmar": True}, format="json").status_code == 409
        self.ficha.refresh_from_db()
        assert not self.ficha.es_control_ambiental

    def test_alta_no_vincula_una_cuenta_con_booleano_normalizado(self):
        cuenta = User.objects.create_user(username="amb.portal", rol="paciente")
        resp = _client("amb.alta").post("/api/pacientes/", {
            "nombre": "SALA", "es_control_ambiental": "yes", "user": cuenta.pk,
        }, format="json")
        assert resp.status_code == 400 and "user" in resp.data

    def test_no_se_vincula_por_correo_dni_edicion_ni_fusion(self):
        client = _client("amb.isolated")
        assert client.post(self.url, {"confirmar": True}, format="json").status_code == 200
        user = User.objects.create_user(username=self.ficha.dni, email=self.ficha.email, rol="paciente")
        assert ensure_paciente_linked_to_user(user) is None
        resp = client.patch(f"/api/pacientes/{self.ficha.pk}/", {"user": user.pk}, format="json")
        assert resp.status_code == 400
        persona = Paciente.objects.create(nombre="ANA", apellido="TEST", dni="TEST-PERSONA")
        with pytest.raises(FusionPacienteError, match="sitio de control ambiental"):
            ejecutar_fusion(conservar_id=self.ficha.pk, duplicado_id=persona.pk)
        assert Paciente.objects.filter(pk=persona.pk).exists()


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_dos_conversiones_simultaneas_generan_un_solo_evento():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    ficha = Paciente.objects.create(nombre="SALA", dni="TEST-CONCURRENCIA")
    admin = User.objects.create_user(username="amb.concurrente", rol="admin")
    inicio = Barrier(2, timeout=10)

    def convertir():
        try:
            client = APIClient()
            client.force_authenticate(user=admin)
            inicio.wait()
            return client.post(
                f"/api/pacientes/{ficha.pk}/convertir-control-ambiental/",
                {"confirmar": True}, format="json",
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        peticiones = [pool.submit(convertir) for _ in range(2)]
        assert sorted(p.result(timeout=20) for p in peticiones) == [200, 409]
    assert AuditEvent.objects.filter(
        actor=admin, module="pacientes", entity_id=str(ficha.pk), metadata__accion="convertir_control_ambiental",
    ).count() == 1
