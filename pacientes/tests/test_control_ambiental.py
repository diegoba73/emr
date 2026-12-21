"""Fichas de control ambiental (``Paciente.es_control_ambiental``)."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient

from pacientes.models import Paciente
from pacientes.obras_sociales import ensure_seed_obras_sociales

User = get_user_model()


def _client(username):
    user = User.objects.create_user(
        username=username, email=f"{username}@example.com", password="x",
        rol="admin", is_staff=True,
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

    def test_persona_no_puede_volverse_control(self):
        client = _client("amb.toggle")
        p = Paciente.objects.create(dni="30111223", nombre="JUAN", apellido="PEREZ")
        resp = client.patch(f"/api/pacientes/{p.pk}/", {"es_control_ambiental": True}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
