"""Cambiar paciente de una orden LIMS: orden + tubos + micro juntos."""
from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.cambio_paciente_orden import CambioPacienteOrdenError, cambiar_paciente_orden
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_catalog import Muestra
from laboratorio.muestra_estado import crear_muestra
from pacientes.models import Paciente

User = get_user_model()


def _pac(nombre):
    return Paciente.objects.create(dni=str(uuid.uuid4().int)[-8:], nombre=nombre, apellido="PRUEBA")


@pytest.fixture
def base(db):
    suf = uuid.uuid4().hex[:6]
    viejo = _pac("EQUIVOCADO")
    nuevo = _pac("CORRECTO")
    tm = TipoMuestra.objects.create(codigo=f"TMC{suf}", nombre="Sangre", activo=True)
    te = TipoExamen.objects.create(
        codigo=f"GC{suf}", nombre="Glucemia", tipo_muestra_requerida=tm, tipo_resultado="NUMERICO"
    )
    sol = SolicitudExamen.objects.create(
        paciente=viejo, estado="PENDIENTE", origen_solicitud="AMBULATORIO_CEHTA"
    )
    res = ResultadoExamen.objects.create(solicitud=sol, tipo_examen=te, valor_obtenido="")
    tubo = crear_muestra(
        solicitud=sol, tipo_muestra_id=tm.pk, tipo_contenedor_id=None,
        observaciones="", actor=None, view="test",
    )
    return {"viejo": viejo, "nuevo": nuevo, "sol": sol, "res": res, "tubo": tubo, "tm": tm}


def _user(rol):
    return User.objects.create_user(username=f"u_{rol}_{uuid.uuid4().hex[:6]}", password="x", rol=rol)


class TestServicio:
    def test_mueve_orden_y_tubos(self, base):
        r = cambiar_paciente_orden(solicitud_id=base["sol"].pk, paciente_nuevo_id=base["nuevo"].pk)
        base["sol"].refresh_from_db()
        base["tubo"].refresh_from_db()
        assert base["sol"].paciente_id == base["nuevo"].pk
        assert base["tubo"].paciente_id == base["nuevo"].pk
        assert r["muestras_actualizadas"] == 1
        assert r["reimprimir_etiquetas"] is True
        # El tubo vuelve a poder guardarse (antes fallaba Muestra.clean()).
        base["tubo"].full_clean()

    def test_bloquea_resultado_validado(self, base):
        base["res"].valor_obtenido = "90"
        base["res"].validado_por = _user("bioquimico")
        base["res"].fecha_validacion = timezone.now()
        base["res"].save()
        with pytest.raises(CambioPacienteOrdenError) as exc:
            cambiar_paciente_orden(solicitud_id=base["sol"].pk, paciente_nuevo_id=base["nuevo"].pk)
        assert "validados" in str(exc.value)
        base["tubo"].refresh_from_db()
        assert base["tubo"].paciente_id == base["viejo"].pk

    @pytest.mark.parametrize("estado", ["FINALIZADO", "CANCELADO", "INFORMADO_PARCIAL"])
    def test_bloquea_estados_cerrados(self, base, estado):
        SolicitudExamen.objects.filter(pk=base["sol"].pk).update(estado=estado)
        with pytest.raises(CambioPacienteOrdenError):
            cambiar_paciente_orden(solicitud_id=base["sol"].pk, paciente_nuevo_id=base["nuevo"].pk)

    def test_bloquea_choque_o6(self, base):
        SolicitudExamen.objects.create(
            paciente=base["nuevo"], estado="PENDIENTE", origen_solicitud="AMBULATORIO_CEHTA",
            fecha_programada_toma=base["sol"].fecha_programada_toma,
            material_pedido=base["sol"].material_pedido,
        )
        with pytest.raises(CambioPacienteOrdenError) as exc:
            cambiar_paciente_orden(solicitud_id=base["sol"].pk, paciente_nuevo_id=base["nuevo"].pk)
        assert "mismo día" in str(exc.value)

    def test_mismo_paciente(self, base):
        with pytest.raises(CambioPacienteOrdenError):
            cambiar_paciente_orden(solicitud_id=base["sol"].pk, paciente_nuevo_id=base["viejo"].pk)


class TestApi:
    @pytest.mark.parametrize("rol", ["admin", "laboratorio", "bioquimico", "secretaria_lab"])
    def test_roles_lims_write(self, base, rol):
        c = APIClient()
        c.force_authenticate(user=_user(rol))
        r = c.post(
            f"/api/lab/solicitudes/{base['sol'].pk}/cambiar-paciente/",
            {"paciente_id": base["nuevo"].pk, "motivo": "cargada al paciente equivocado"},
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        assert r.data["orden"]["paciente"] == base["nuevo"].pk
        assert Muestra.objects.get(pk=base["tubo"].pk).paciente_id == base["nuevo"].pk

    @pytest.mark.parametrize("rol", ["medico", "secretaria", "enfermeria"])
    def test_otros_roles_no(self, base, rol):
        c = APIClient()
        c.force_authenticate(user=_user(rol))
        r = c.post(
            f"/api/lab/solicitudes/{base['sol'].pk}/cambiar-paciente/",
            {"paciente_id": base["nuevo"].pk},
            format="json",
        )
        assert r.status_code in (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND)
        base["sol"].refresh_from_db()
        assert base["sol"].paciente_id == base["viejo"].pk

    def test_bloqueo_409(self, base):
        SolicitudExamen.objects.filter(pk=base["sol"].pk).update(estado="FINALIZADO")
        c = APIClient()
        c.force_authenticate(user=_user("laboratorio"))
        r = c.post(
            f"/api/lab/solicitudes/{base['sol'].pk}/cambiar-paciente/",
            {"paciente_id": base["nuevo"].pk},
            format="json",
        )
        assert r.status_code == status.HTTP_409_CONFLICT
        assert r.data["bloqueos"]
