"""EAB estándar con iono/Ca iónico/lactato en el panel: tubo único y agrupado."""
from __future__ import annotations

from importlib import import_module
from io import StringIO

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command

from laboratorio.hemograma_resultados import asegurar_resultados_paneles_derivados
from laboratorio.models import PanelExamen, SolicitudExamen, TipoExamen
from laboratorio.orden_grupos_informe import construir_grupos_informe
from laboratorio.serializers import SolicitudExamenSerializer
from laboratorio.solicitud_orden_abierta import agregar_examenes_a_solicitud
from laboratorio.solicitud_resumen_informe import paneles_resumen_solicitud
from laboratorio.tubos_orden import resolver_tubos_para_solicitud
from pacientes.models import Paciente

EXTRAS = {"NA", "K", "CL", "CA_ION", "LACT"}

pytestmark = pytest.mark.django_db


@pytest.fixture
def pedir(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    actor = get_user_model().objects.create_user(username="prueba-gases", rol="bioquimico")
    paciente = Paciente.objects.create(dni="PRUEBA-GASES", nombre="Prueba", apellido="Gases")

    def _pedir(*paneles, examenes=()):
        sol = SolicitudExamen.objects.create(
            paciente=paciente, estado="PENDIENTE", origen_solicitud="AMBULATORIO_CEHTA"
        )
        agregar_examenes_a_solicitud(
            sol,
            paneles_ids=[PanelExamen.objects.get(codigo=c).pk for c in paneles],
            examenes_ids=[TipoExamen.objects.get(codigo=c).pk for c in examenes],
            user=actor,
        )
        return SolicitudExamen.objects.get(pk=sol.pk)

    return _pedir


def _grupos(sol):
    grupos = construir_grupos_informe(sol, list(sol.resultados.select_related("tipo_examen")))
    return {g.panel_codigo or g.titulo: [r.tipo_examen.codigo for r in g.resultados] for g in grupos}


def _material(sol):
    return SolicitudExamenSerializer().get_tipos_muestra_display(sol)


@pytest.mark.parametrize("lado,material", [
    ("ART", "Sangre heparina arterial"),
    ("VEN", "Sangre heparina venosa"),
])
def test_gas_solo_una_jeringa_y_un_solo_grupo(pedir, lado, material):
    sol = pedir(f"PAN_EAB_{lado}")
    tubos = resolver_tubos_para_solicitud(sol)
    assert [(t.tipo_contenedor_codigo, t.cantidad) for t in tubos] == [("HEPARINA", 1)]
    assert _material(sol) == material
    grupos = _grupos(sol)
    assert list(grupos) == [f"PAN_EAB_{lado}"]
    assert EXTRAS <= set(grupos[f"PAN_EAB_{lado}"])


def test_quirofano_solo_una_jeringa(pedir):
    sol = pedir("PAN_EAB_Q_ART")
    assert [t.tipo_contenedor_codigo for t in resolver_tubos_para_solicitud(sol)] == ["HEPARINA"]
    assert _material(sol) == "Sangre heparina arterial"


def test_gas_con_creatinina_y_hemograma_muestra_los_tres_materiales(pedir):
    sol = pedir("PAN_EAB_ART", "PAN_HEMO", examenes=["CREATI"])
    assert sorted(t.tipo_contenedor_codigo for t in resolver_tubos_para_solicitud(sol)) == [
        "EDTA", "HEPARINA", "SUERO",
    ]
    assert len(_material(sol).split(" · ")) == 3


def test_ionograma_sin_gas_sigue_en_suero(pedir):
    sol = pedir("PAN_IONO")
    assert [t.tipo_contenedor_codigo for t in resolver_tubos_para_solicitud(sol)] == ["SUERO"]
    assert _material(sol) == "Suero"


def test_gas_mas_ionograma_no_repite_resultados(pedir):
    sol = pedir("PAN_EAB_ART", "PAN_IONO")
    grupos = _grupos(sol)
    assert set(grupos["PAN_IONO"]) == {"NA", "K", "CL", "CA_ION"}
    assert EXTRAS & set(grupos["PAN_EAB_ART"]) == {"LACT"}
    resumen = {p["codigo"]: p["tipos_examen_ids"] for p in paneles_resumen_solicitud(sol)}
    assert not set(resumen["PAN_IONO"]) & set(resumen["PAN_EAB_ART"])


def test_gas_arterial_y_venoso_no_repite_los_extras(pedir):
    grupos = _grupos(pedir("PAN_EAB_ART", "PAN_EAB_VEN"))
    assert EXTRAS <= set(grupos["PAN_EAB_ART"])
    assert not EXTRAS & set(grupos["PAN_EAB_VEN"])
    assert "PH_VEN" in grupos["PAN_EAB_VEN"]


def test_sueltos_sin_gas_no_se_titulan_eab(pedir):
    """Glucemia + hematocrito + láctico sueltos no son un EAB de quirófano."""
    grupos = _grupos(pedir(examenes=["GLU", "HTO", "LACT"]))
    assert not [g for g in grupos if g.startswith("PAN_EAB")]


@pytest.mark.parametrize("codigo_panel", ["PAN_EAB_ART", "PAN_EAB_VEN"])
def test_determinacion_sacada_a_mano_del_panel_no_vuelve(pedir, codigo_panel):
    """El laboratorio edita el panel en el catálogo: no hace falta tocar código."""
    PanelExamen.objects.get(codigo=codigo_panel).tipos_examen.remove(
        TipoExamen.objects.get(codigo="LACT")
    )
    sol = pedir(codigo_panel)
    asegurar_resultados_paneles_derivados(sol)
    codigos = set(sol.resultados.values_list("tipo_examen__codigo", flat=True))
    assert "LACT" not in codigos
    assert EXTRAS - {"LACT"} <= codigos
    assert list(_grupos(sol)) == [codigo_panel]
    assert [t.tipo_contenedor_codigo for t in resolver_tubos_para_solicitud(sol)] == ["HEPARINA"]


def test_migracion_agrega_y_revierte_sin_tocar_lo_demas(pedir):
    mig = import_module("laboratorio.migrations.0080_eab_iono_calcio_lactato")
    panel = PanelExamen.objects.get(codigo="PAN_EAB_ART")
    quirofano = PanelExamen.objects.get(codigo="PAN_EAB_Q_ART")
    antes_q = set(quirofano.tipos_examen.values_list("codigo", flat=True))

    def codigos():
        return set(panel.tipos_examen.values_list("codigo", flat=True))

    completo = codigos()
    mig.quitar(apps, None)
    assert codigos() == completo - EXTRAS
    mig.agregar(apps, None)
    assert codigos() == completo
    assert set(quirofano.tipos_examen.values_list("codigo", flat=True)) == antes_q
