"""Acompañamiento clínico: coag→hemograma y EAB estándar→iono/CA_ION/LACT."""
from io import StringIO

import pytest
from django.core.management import call_command

from laboratorio.acompanamiento_pedido import (
    EXAMENES_ACOMPANAN_EAB,
    codigos_acompanamiento_pedido,
    paneles_acompanamiento_pedido,
)
from laboratorio.hemograma_resultados import asegurar_resultados_paneles_derivados
from laboratorio.models import PanelExamen, ResultadoExamen, SolicitudExamen
from laboratorio.solicitud_orden_abierta import agregar_examenes_a_solicitud
from pacientes.models import Paciente
from usuarios.models import User


def test_coag_sin_hemo_pide_panel_hemo():
    assert paneles_acompanamiento_pedido(codigos_panel={"PAN_COAG"}) == ["PAN_HEMO"]
    assert (
        codigos_acompanamiento_pedido(
            codigos_examen=set(),
            codigos_panel={"PAN_COAG"},
        )
        == []
    )


def test_coag_con_hemo_no_pide_panel():
    assert (
        paneles_acompanamiento_pedido(codigos_panel={"PAN_COAG", "PAN_HEMO"})
        == []
    )


def test_eab_estandar_pide_iono_ca_lact():
    assert codigos_acompanamiento_pedido(
        codigos_examen=set(),
        codigos_panel={"PAN_EAB_ART"},
    ) == list(EXAMENES_ACOMPANAN_EAB)
    assert codigos_acompanamiento_pedido(
        codigos_examen=set(),
        codigos_panel={"PAN_EAB_VEN"},
    ) == list(EXAMENES_ACOMPANAN_EAB)
    assert "HTO" not in EXAMENES_ACOMPANAN_EAB
    assert "GLU" not in EXAMENES_ACOMPANAN_EAB


def test_eab_con_paquete_ya_presente():
    assert (
        codigos_acompanamiento_pedido(
            codigos_examen=set(EXAMENES_ACOMPANAN_EAB),
            codigos_panel={"PAN_EAB_VEN"},
        )
        == []
    )


def test_eab_quirofano_no_pide_acompanamiento():
    assert (
        codigos_acompanamiento_pedido(
            codigos_examen=set(),
            codigos_panel={"PAN_EAB_Q_ART"},
        )
        == []
    )
    assert (
        codigos_acompanamiento_pedido(
            codigos_examen=set(),
            codigos_panel={"PAN_EAB_ART", "PAN_EAB_Q_ART"},
        )
        == []
    )


def test_eab_y_coag_pide_hemo_y_paquete_eab():
    assert paneles_acompanamiento_pedido(
        codigos_panel={"PAN_COAG", "PAN_EAB_ART"}
    ) == ["PAN_HEMO"]
    assert codigos_acompanamiento_pedido(
        codigos_examen=set(),
        codigos_panel={"PAN_COAG", "PAN_EAB_ART"},
    ) == list(EXAMENES_ACOMPANAN_EAB)


@pytest.mark.django_db
def test_agregar_coag_suelto_trae_hemograma(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-COAG1", nombre="Prueba", apellido="Coag"
    )
    actor = User.objects.create_user(username="prueba-coag1", rol="bioquimico")
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="PENDIENTE",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    coag = PanelExamen.objects.get(codigo="PAN_COAG")
    agregar_examenes_a_solicitud(sol, paneles_ids=[coag.pk], user=actor)
    sol.refresh_from_db()
    assert sol.paneles.filter(codigo="PAN_COAG").exists()
    assert sol.paneles.filter(codigo="PAN_HEMO").exists()
    codigos = set(sol.resultados.values_list("tipo_examen__codigo", flat=True))
    assert "PLAQ" in codigos
    assert "HGB" in codigos


@pytest.mark.django_db
def test_agregar_coag_con_hemo_no_duplica(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-COAG2", nombre="Prueba", apellido="Coag2"
    )
    actor = User.objects.create_user(username="prueba-coag2", rol="bioquimico")
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="PENDIENTE",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    coag = PanelExamen.objects.get(codigo="PAN_COAG")
    hemo = PanelExamen.objects.get(codigo="PAN_HEMO")
    agregar_examenes_a_solicitud(
        sol, paneles_ids=[coag.pk, hemo.pk], user=actor
    )
    sol.refresh_from_db()
    assert sol.paneles.filter(codigo="PAN_HEMO").count() == 1
    assert sol.resultados.filter(tipo_examen__codigo="PLAQ").exists()


@pytest.mark.django_db
def test_asegurar_agrega_hemo_a_orden_coag_abierta(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-COAG3", nombre="Prueba", apellido="Coag3"
    )
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="EN_PROCESO",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    coag = PanelExamen.objects.get(codigo="PAN_COAG")
    sol.paneles.add(coag)
    for te in coag.tipos_examen.all():
        ResultadoExamen.objects.create(solicitud=sol, tipo_examen=te)
        sol.tipos_examen.add(te)
    assert not sol.paneles.filter(codigo="PAN_HEMO").exists()
    assert asegurar_resultados_paneles_derivados(sol) >= 1
    assert sol.paneles.filter(codigo="PAN_HEMO").exists()
    assert sol.resultados.filter(tipo_examen__codigo="PLAQ").exists()


@pytest.mark.django_db
def test_agregar_eab_estandar_trae_iono_ca_lact_sin_hto(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-EAB1", nombre="Prueba", apellido="Eab"
    )
    actor = User.objects.create_user(username="prueba-eab1", rol="bioquimico")
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="PENDIENTE",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    eab = PanelExamen.objects.get(codigo="PAN_EAB_ART")
    agregar_examenes_a_solicitud(sol, paneles_ids=[eab.pk], user=actor)
    sol.refresh_from_db()
    codigos = set(sol.resultados.values_list("tipo_examen__codigo", flat=True))
    assert {"NA", "K", "CL", "CA_ION", "LACT"} <= codigos
    assert "HTO" not in codigos
    assert "GLU" not in codigos
    assert sol.paneles.filter(codigo="PAN_EAB_ART").exists()


@pytest.mark.django_db
def test_agregar_eab_quirofano_trae_paquete_completo(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-EABQ1", nombre="Prueba", apellido="EabQ"
    )
    actor = User.objects.create_user(username="prueba-eabq1", rol="bioquimico")
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="PENDIENTE",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    eab = PanelExamen.objects.get(codigo="PAN_EAB_Q_ART")
    agregar_examenes_a_solicitud(sol, paneles_ids=[eab.pk], user=actor)
    sol.refresh_from_db()
    codigos = set(sol.resultados.values_list("tipo_examen__codigo", flat=True))
    assert {"PH_ART", "NA", "K", "CL", "CA_ION", "LACT", "HTO", "GLU"} <= codigos
    assert sol.paneles.filter(codigo="PAN_EAB_Q_ART").exists()


@pytest.mark.django_db
def test_asegurar_agrega_paquete_eab_a_orden_abierta(db):
    call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
    paciente = Paciente.objects.create(
        dni="PRUEBA-EAB3", nombre="Prueba", apellido="Eab3"
    )
    sol = SolicitudExamen.objects.create(
        paciente=paciente,
        estado="EN_PROCESO",
        origen_solicitud="AMBULATORIO_CEHTA",
    )
    eab = PanelExamen.objects.get(codigo="PAN_EAB_ART")
    sol.paneles.add(eab)
    for te in eab.tipos_examen.all():
        ResultadoExamen.objects.create(solicitud=sol, tipo_examen=te)
        sol.tipos_examen.add(te)
    assert not sol.resultados.filter(tipo_examen__codigo="LACT").exists()
    assert asegurar_resultados_paneles_derivados(sol) >= 1
    codigos = set(sol.resultados.values_list("tipo_examen__codigo", flat=True))
    assert {"NA", "K", "CL", "CA_ION", "LACT"} <= codigos
    assert "HTO" not in codigos
