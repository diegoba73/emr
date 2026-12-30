"""Tests de integración API para el bloque ``pacientes``.

Cubren:

- Identidad mínima al crear vía POST (dni, nombre, apellido, fecha_nacimiento, obra_social).
- Normalización de nombre/apellido al crear vía POST.
- Búsqueda inteligente respetando filtros de rol (admin vs médico vs paciente).
- Lectura global para médicos/secretaría/enfermería; portal paciente restringido.
- DELETE físico bloqueado para todos.
"""
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient

from pacientes.models import Paciente

User = get_user_model()


def _payload_create(**overrides):
    base = {
        "dni": "API-BASE-0",
        "nombre": "Juan",
        "apellido": "Pérez",
        "fecha_nacimiento": "1990-05-15",
        "obra_social": "PARTICULAR",
    }
    base.update(overrides)
    return base


def _admin(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="x",
        rol="admin",
        is_staff=True,
    )


def _medico_user(username, *, vincular_medico=False):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="x",
        rol="medico",
    )
    if vincular_medico:
        from medicos.models import Especialidad, Medico

        especialidad, _ = Especialidad.objects.get_or_create(
            nombre=f"Esp Pacientes Test {username}"
        )
        Medico.objects.create(
            user=user,
            nombre="Dr. Test",
            apellido="Médico",
            matricula=f"MAT-{username[:8]}",
            especialidad=especialidad,
        )
    return user


def _paciente_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="x",
        rol="paciente",
    )


def _laboratorio_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="x",
        rol="laboratorio",
        is_staff=False,
    )


def _bioquimico_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="x",
        rol="bioquimico",
        is_staff=False,
    )


@pytest.mark.django_db
class TestPacienteAPICreacionIdentidadMinima:
    def test_post_sin_nombre_400(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.noname"))
        data = _payload_create(dni="API-NONAME-0")
        del data["nombre"]
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "nombre" in response.data

    def test_post_sin_apellido_400(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.noape"))
        data = _payload_create(dni="API-NOAPE-0")
        del data["apellido"]
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "apellido" in response.data

    def test_post_sin_fecha_nacimiento_400(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.nofnac"))
        data = _payload_create(dni="API-NOFNAC-0")
        del data["fecha_nacimiento"]
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "fecha_nacimiento" in response.data

    def test_post_sin_obra_social_400(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.noos"))
        data = _payload_create(dni="API-NOOS-0")
        del data["obra_social"]
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "obra_social" in response.data

    def test_post_obra_social_vacia_400(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.osempty"))
        data = _payload_create(dni="API-OSEMPTY-0", obra_social="   ")
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "obra_social" in response.data

    def test_post_valido_201(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.ok"))
        data = _payload_create(dni="API-OK-0")
        response = client.post("/api/pacientes/", data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        paciente = Paciente.objects.get(dni="API-OK-0")
        assert paciente.nombre == "JUAN"
        assert paciente.fecha_nacimiento == date(1990, 5, 15)

    def test_patch_legacy_sin_reenviar_identidad(self):
        paciente = Paciente.objects.create(dni="API-LEG-0")
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.patchleg"))
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"telefono": "555"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        paciente.refresh_from_db()
        assert paciente.telefono == "555"

    def test_retrieve_legacy_con_nulos_200(self):
        paciente = Paciente.objects.create(dni="API-LEG-RET-0")
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.retleg"))
        response = client.get(f"/api/pacientes/{paciente.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["dni"] == "API-LEG-RET-0"


@pytest.mark.django_db
class TestPacienteAPINormalizacion:
    def test_normalizacion_nombre_apellido(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.norm"))

        data = _payload_create(
            dni="API-NRM-0",
            nombre="  juan  ",
            apellido="  perez  ",
        )
        response = client.post("/api/pacientes/", data, format="json")

        assert response.status_code == status.HTTP_201_CREATED, response.data
        paciente = Paciente.objects.get(dni="API-NRM-0")
        assert paciente.nombre == "JUAN"
        assert paciente.apellido == "PEREZ"


@pytest.mark.django_db
class TestPacienteAPIBusquedaPermisos:
    """La búsqueda debe respetar ``get_queryset()``: nunca expone más datos
    que el rol permite.
    """

    def setup_method(self):
        Paciente.objects.create(dni="API-BUSQ-12345", nombre="Juan", apellido="Perez")
        Paciente.objects.create(dni="API-BUSQ-22222", nombre="Pedro", apellido="Perez")
        Paciente.objects.create(dni="API-BUSQ-33333", nombre="Carlos", apellido="Perez")

    def test_admin_ve_todos_los_resultados_por_apellido(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.busq"))

        response = client.get("/api/pacientes/buscar/?q=Perez")

        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]
        assert len(results) >= 3
        assert all("PEREZ" in r["apellido"].upper() for r in results)

    def test_admin_busca_por_dni_parcial(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.dni"))

        # ``q`` numérico activa la rama por DNI; usamos solo dígitos del DNI.
        response = client.get("/api/pacientes/buscar/?q=22222")

        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]
        assert any(r["dni"] == "API-BUSQ-22222" for r in results)

    def test_busqueda_no_encontrada_devuelve_lista_vacia(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.zero"))

        response = client.get("/api/pacientes/buscar/?q=NoExisteApellido")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    def test_busqueda_sin_parametro_q(self):
        client = APIClient()
        client.force_authenticate(user=_admin("admin.api.req"))

        response = client.get("/api/pacientes/buscar/")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "error" in response.data


@pytest.mark.django_db
class TestPacienteAPIPrivacidad:
    """Reglas de privacidad por rol."""

    def test_medico_sin_vinculos_ve_todos_los_pacientes(self):
        Paciente.objects.create(dni="PRIV-MED-0", nombre="A", apellido="B")
        Paciente.objects.create(dni="PRIV-MED-1", nombre="C", apellido="D")
        user = _medico_user("medico.priv.solo", vincular_medico=True)

        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/pacientes/")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 2

    def test_medico_lectura_global_no_depende_de_all(self):
        """El médico ya tiene lectura global por rol."""
        Paciente.objects.create(dni="PRIV-ALL-0", nombre="A", apellido="B")
        user = _medico_user("medico.priv.all", vincular_medico=True)

        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/pacientes/?all=true")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1

    def test_paciente_solo_ve_su_propia_ficha(self):
        propio_user = _paciente_user("paciente.priv.self")
        propia = Paciente.objects.create(
            dni="PRIV-PAC-0", nombre="Yo", apellido="Mismo", user=propio_user
        )
        Paciente.objects.create(dni="PRIV-PAC-1", nombre="Otro", apellido="Persona")

        client = APIClient()
        client.force_authenticate(user=propio_user)
        response = client.get("/api/pacientes/")

        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"]
        assert len(results) == 1
        assert results[0]["id"] == propia.id

    def test_usuario_sin_rol_relevante_recibe_lista_vacia(self):
        Paciente.objects.create(dni="PRIV-NONE-0", nombre="A", apellido="B")
        user = User.objects.create_user(
            username="rol.desconocido",
            email="raro@example.com",
            password="x",
            rol="otro",
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/pacientes/")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    def test_laboratorio_lista_pacientes(self):
        Paciente.objects.create(dni="PRIV-LAB-0", nombre="A", apellido="B")
        client = APIClient()
        client.force_authenticate(user=_laboratorio_user("lab.priv.list"))
        response = client.get("/api/pacientes/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1

    def test_laboratorio_no_puede_crear_paciente(self):
        client = APIClient()
        client.force_authenticate(user=_laboratorio_user("lab.alta.create"))
        response = client.post(
            "/api/pacientes/",
            _payload_create(dni="LAB-ALTA-1", fecha_nacimiento="1988-01-02"),
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not Paciente.objects.filter(dni="LAB-ALTA-1").exists()

    def test_bioquimico_no_puede_crear_paciente(self):
        client = APIClient()
        client.force_authenticate(user=_bioquimico_user("bio.alta.create"))
        response = client.post(
            "/api/pacientes/",
            _payload_create(dni="BIO-ALTA-1", fecha_nacimiento="1988-03-04"),
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not Paciente.objects.filter(dni="BIO-ALTA-1").exists()

    @pytest.mark.parametrize("crear_user", [_laboratorio_user, _bioquimico_user])
    def test_operador_lab_edita_datos_personales(self, crear_user):
        paciente = Paciente.objects.create(
            dni="30111222", nombre="B", apellido="Ab", observaciones="Previa"
        )
        client = APIClient()
        user = crear_user("op.patch.ok")
        client.force_authenticate(user=user)
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            # Reenviar el dato clínico sin cambios no es modificarlo.
            {"telefono": "2995551212", "sexo": "F", "observaciones": "Previa"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        paciente.refresh_from_db()
        assert paciente.telefono == "2995551212"
        assert paciente.sexo == "F"
        assert paciente.modificado_por_id == user.id

    @pytest.mark.parametrize("crear_user", [_laboratorio_user, _bioquimico_user])
    @pytest.mark.parametrize(
        "campo", ["antecedentes_personales", "antecedentes_familiares", "observaciones", "user"]
    )
    def test_operador_lab_no_edita_campos_clinicos_ni_cuenta(self, campo, crear_user):
        paciente = Paciente.objects.create(dni="30111223", nombre="B", apellido="Ab")
        user = crear_user("op.patch.no")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"telefono": "2995551212", campo: user.id if campo == "user" else "Cambio"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        paciente.refresh_from_db()
        assert not paciente.telefono
        assert not getattr(paciente, campo)

    @pytest.mark.parametrize("crear_user", [_laboratorio_user, _bioquimico_user])
    @pytest.mark.parametrize(
        "cambio",
        [{"dni": "30999888"}, {"email": "otra@example.com"}, {"email": ""}],
    )
    @pytest.mark.parametrize("metodo", ["patch", "put"])
    def test_operador_lab_no_cambia_dni_ni_email_sin_cuenta(self, metodo, cambio, crear_user):
        """El autovínculo portal usa DNI y correo de fichas sin cuenta."""
        paciente = Paciente.objects.create(
            dni="30111224", nombre="BEA", apellido="ABAD", email="ana@example.com"
        )
        client = APIClient()
        client.force_authenticate(user=crear_user("op.autovinculo"))
        body = {"telefono": "2995551212", **cambio}
        if metodo == "put":
            body = {"dni": "30111224", "nombre": "BEA", "apellido": "ABAD",
                    "email": "ana@example.com", **body}
        response = getattr(client, metodo)(f"/api/pacientes/{paciente.id}/", body, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN, response.data
        paciente.refresh_from_db()
        assert (paciente.dni, paciente.email) == ("30111224", "ana@example.com")
        assert not paciente.telefono

    @pytest.mark.parametrize("crear_user", [_laboratorio_user, _bioquimico_user])
    def test_operador_lab_reenvia_dni_y_email_identicos_sin_cuenta(
        self, crear_user, django_capture_on_commit_callbacks
    ):
        from auditoria.models import AuditEvent

        paciente = Paciente.objects.create(
            dni="30111225", nombre="B", apellido="AB", email="ana@example.com"
        )
        user = crear_user("op.reenvio")
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/pacientes/{paciente.id}/"
        for body in (
            {"dni": " 30111225 ", "email": "ANA@example.com ", "telefono": "299"},
            {"telefono": "2995551212"},  # omitidos
        ):
            with django_capture_on_commit_callbacks(execute=True):
                response = client.patch(url, body, format="json")
            assert response.status_code == status.HTTP_200_OK, response.data
        paciente.refresh_from_db()
        # Lo equivalente no se reescribe: queda el dato guardado (sin mayúsculas ni espacios).
        assert (paciente.dni, paciente.email, paciente.telefono, paciente.modificado_por_id) == (
            "30111225", "ana@example.com", "2995551212", user.id
        )
        assert AuditEvent.objects.filter(
            module="pacientes", action="UPDATE", entity_id=str(paciente.id), actor=user
        ).count() == 2

    @pytest.mark.parametrize("crear_user", [_laboratorio_user, _bioquimico_user])
    def test_operador_lab_edita_dni_y_email_con_cuenta_o_control_ambiental(self, crear_user):
        cuenta = _paciente_user("portal.ana")
        con_cuenta = Paciente.objects.create(
            dni="30111226", nombre="B", apellido="AB", email="ana@example.com", user=cuenta
        )
        sitio = Paciente.objects.create(
            dni="AMB-000901", nombre="UCO 4", apellido="", es_control_ambiental=True
        )
        client = APIClient()
        client.force_authenticate(user=crear_user("op.con.cuenta"))
        r = client.patch(
            f"/api/pacientes/{con_cuenta.id}/",
            {"dni": "30111227", "email": "ana.nueva@example.com"},
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        r = client.patch(f"/api/pacientes/{sitio.id}/", {"dni": "AMB-000902"}, format="json")
        assert r.status_code == status.HTTP_200_OK, r.data
        con_cuenta.refresh_from_db()
        sitio.refresh_from_db()
        assert (con_cuenta.dni, con_cuenta.user_id) == ("30111227", cuenta.id)
        assert sitio.dni == "AMB-000902"

    @pytest.mark.parametrize(
        "crear_user",
        [
            _admin,
            lambda u: User.objects.create_user(username=u, password="x", rol="secretaria"),
            lambda u: User.objects.create_user(
                username=u, password="x", rol="laboratorio", is_superuser=True
            ),
        ],
    )
    def test_editor_pleno_cambia_dni_y_email_sin_cuenta(self, crear_user):
        paciente = Paciente.objects.create(
            dni="30111228", nombre="B", apellido="AB", email="ana@example.com"
        )
        client = APIClient()
        client.force_authenticate(user=crear_user("editor.pleno"))
        r = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"dni": "30111229", "email": "otra@example.com"},
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        paciente.refresh_from_db()
        assert (paciente.dni, paciente.email) == ("30111229", "otra@example.com")

    def test_laboratorio_is_staff_lista_pacientes_sin_bypass_emr(self):
        """Operadores LIMS con is_staff no escalan a PHI vía staff; lectura operativa por rol."""
        Paciente.objects.create(dni="PRIV-LAB-ST-0", nombre="Ana", apellido="Demo")
        user = User.objects.create_user(
            username="lab.staff.phi",
            email="lab.staff@example.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/pacientes/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1

    def test_laboratorio_is_staff_buscar_pacientes(self):
        Paciente.objects.create(dni="PRIV-LAB-ST-1", nombre="Juan", apellido="Perez")
        user = User.objects.create_user(
            username="lab.staff.busq",
            email="lab.staff.busq@example.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/pacientes/buscar/?q=Perez")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1

    def test_laboratorio_is_staff_retrieve_paciente(self):
        paciente = Paciente.objects.create(dni="PRIV-LAB-ST-2", nombre="X", apellido="Y")
        user = User.objects.create_user(
            username="lab.staff.det",
            email="lab.staff.det@example.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get(f"/api/pacientes/{paciente.id}/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == paciente.id


@pytest.mark.django_db
class TestPacienteAPIDelete:
    def test_delete_fisico_bloqueado_para_admin(self):
        paciente = Paciente.objects.create(dni="DEL-ADM-0", nombre="X", apellido="Y")
        client = APIClient()
        client.force_authenticate(user=_admin("admin.delete.block"))

        response = client.delete(f"/api/pacientes/{paciente.id}/")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert Paciente.objects.filter(pk=paciente.pk).exists()

    def test_delete_fisico_bloqueado_para_medico(self):
        paciente = Paciente.objects.create(dni="DEL-MED-0", nombre="X", apellido="Y")
        client = APIClient()
        client.force_authenticate(
            user=_medico_user("medico.delete.block", vincular_medico=True)
        )

        response = client.delete(f"/api/pacientes/{paciente.id}/")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert Paciente.objects.filter(pk=paciente.pk).exists()


@pytest.mark.django_db
class TestPacienteAPIReadOnlyDemographics:
    def test_paciente_no_puede_patch_propio_perfil(self):
        user = _paciente_user("pac.readonly.patch")
        paciente = Paciente.objects.create(
            dni="PAC-RO-1",
            nombre="Ana",
            apellido="Paciente",
            user=user,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"telefono": "1111111111"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        paciente.refresh_from_db()
        assert paciente.telefono != "1111111111"

    def test_paciente_no_puede_crear_paciente(self):
        user = _paciente_user("pac.readonly.create")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.post("/api/pacientes/", _payload_create(dni="PAC-RO-2"), format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_enfermeria_no_puede_patch_paciente(self):
        paciente = Paciente.objects.create(
            dni="ENF-RO-1",
            nombre="Eva",
            apellido="Enfer",
        )
        enf = User.objects.create_user(
            username="enf.readonly.patch",
            email="enf.readonly.patch@example.com",
            password="x",
            rol="enfermeria",
        )
        client = APIClient()
        client.force_authenticate(user=enf)
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"telefono": "2222222222"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_secretaria_puede_patch_paciente(self):
        paciente = Paciente.objects.create(
            dni="SEC-ED-1",
            nombre="Sara",
            apellido="Secre",
        )
        sec = User.objects.create_user(
            username="sec.edit.patch",
            email="sec.edit.patch@example.com",
            password="x",
            rol="secretaria",
        )
        client = APIClient()
        client.force_authenticate(user=sec)
        response = client.patch(
            f"/api/pacientes/{paciente.id}/",
            {"telefono": "3333333333"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        paciente.refresh_from_db()
        assert paciente.telefono == "3333333333"


@pytest.mark.django_db
@pytest.mark.parametrize("rol", ["admin", "medico", "secretaria", "enfermeria"])
def test_listado_y_busqueda_global_sin_vinculo_clinico(rol):
    user = User.objects.create_user(username=f"global_{rol}", password="x", rol=rol)
    paciente = Paciente.objects.create(dni="GLOBAL-123", nombre="Ana", apellido="Global")
    client = APIClient()
    client.force_authenticate(user=user)
    for url in ("/api/pacientes/", "/api/pacientes/?search=GLOBAL-123"):
        response = client.get(url)
        assert response.status_code == 200
        assert paciente.pk in {row["id"] for row in response.data["results"]}
    assert client.get(f"/api/pacientes/{paciente.pk}/").status_code == 200
