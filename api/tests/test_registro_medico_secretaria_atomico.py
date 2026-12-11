"""A03: altas legacy de médico y secretaría atómicas (sin perfil duplicado ni usuarios huérfanos)."""
from unittest import mock

import pytest
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from auditoria.tests.compat import capture_on_commit_callbacks
from medicos.models import Especialidad, Medico
from usuarios.models import Secretaria, User, UserProfile

PASS = "Clave-Segura-2026!"


def _payload_medico(esp_id, **extra):
    base = {
        "username": "dra.alta",
        "email": "dra.alta@test.invalid",
        "password": PASS,
        "first_name": "Ana",
        "last_name": "Alta",
        "matricula": "MP-ALTA-1",
        "especialidad_id": esp_id,
        "ciudad": "Rosario",
    }
    base.update(extra)
    return base


def _payload_secretaria(**extra):
    base = {
        "username": "sec.alta",
        "email": "sec.alta@test.invalid",
        "password": PASS,
        "first_name": "Sara",
        "last_name": "Alta",
        "legajo": "LEG-ALTA-1",
        "sector": "Recepción",
    }
    base.update(extra)
    return base


@pytest.fixture
def admin_client(db):
    admin = User.objects.create_user(username="admin_alta", password=PASS, rol="admin")
    c = APIClient()
    c.force_authenticate(admin)
    return c, admin


@pytest.fixture
def secretaria_client(db):
    sec = User.objects.create_user(username="sec_operadora", password=PASS, rol="secretaria")
    c = APIClient()
    c.force_authenticate(sec)
    return c


@pytest.fixture
def especialidad(db):
    return Especialidad.objects.create(nombre="Clínica Alta")


@pytest.mark.django_db
def test_alta_medico_ok_reutiliza_perfil_y_audita(admin_client, especialidad):
    client, admin = admin_client
    with capture_on_commit_callbacks(execute=True):
        r = client.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    assert r.status_code == 201, r.data
    user = User.objects.get(username="dra.alta")
    assert user.rol == "medico"
    assert user.check_password(PASS)
    assert UserProfile.objects.filter(user=user).count() == 1
    assert user.profile.ciudad == "Rosario"
    medico = Medico.objects.get(user=user)
    assert medico.matricula == "MP-ALTA-1"
    assert medico.especialidad_id == especialidad.pk
    ev = AuditEvent.objects.filter(action="CREATE", actor=admin, entity_id=str(user.pk)).first()
    assert ev is not None
    assert PASS not in str(ev.after_state) and PASS not in str(ev.metadata)


@pytest.mark.django_db
def test_alta_secretaria_ok(admin_client):
    client, _ = admin_client
    r = client.post("/api/auth/register/secretary/", _payload_secretaria(), format="json")
    assert r.status_code == 201, r.data
    user = User.objects.get(username="sec.alta")
    assert user.rol == "secretaria"
    assert UserProfile.objects.filter(user=user).count() == 1
    assert Secretaria.objects.get(user=user).legajo == "LEG-ALTA-1"


@pytest.mark.django_db
def test_secretaria_conserva_permiso_de_alta(secretaria_client, especialidad):
    """Permiso vigente (IsSecretariaOrAdmin) se conserva: secretaría puede dar altas."""
    r1 = secretaria_client.post(
        "/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json"
    )
    assert r1.status_code == 201, r1.data
    r2 = secretaria_client.post("/api/auth/register/secretary/", _payload_secretaria(), format="json")
    assert r2.status_code == 201, r2.data


@pytest.mark.django_db
def test_medico_sin_permiso_de_alta(db, especialidad):
    med = User.objects.create_user(username="medico_x", password=PASS, rol="medico")
    c = APIClient()
    c.force_authenticate(med)
    r = c.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    assert r.status_code == 403
    assert not User.objects.filter(username="dra.alta").exists()


@pytest.mark.django_db
def test_especialidad_inexistente_400_sin_usuario(admin_client):
    client, _ = admin_client
    r = client.post("/api/auth/register/doctor/", _payload_medico(999999), format="json")
    assert r.status_code == 400
    assert not User.objects.filter(username="dra.alta").exists()


@pytest.mark.django_db
def test_falla_al_crear_ficha_hace_rollback_y_no_expone_excepcion(admin_client, especialidad):
    client, _ = admin_client
    with mock.patch.object(Medico.objects, "create", side_effect=RuntimeError("detalle interno XYZ")):
        r = client.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    assert r.status_code == 500
    assert "XYZ" not in str(r.data)
    assert not User.objects.filter(username="dra.alta").exists()
    # Reintento con el mismo payload funciona (no quedó nada a medias).
    r2 = client.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    assert r2.status_code == 201, r2.data


@pytest.mark.django_db
def test_validaciones_previas_conservan_mensajes(admin_client, especialidad):
    client, _ = admin_client
    r = client.post("/api/auth/register/doctor/", {"username": "x"}, format="json")
    assert r.status_code == 400
    assert r.data["error"] == "El campo email es requerido"
    client.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    dup = client.post("/api/auth/register/doctor/", _payload_medico(especialidad.pk), format="json")
    assert dup.status_code == 400
    assert dup.data["error"] == "El nombre de usuario ya existe"
