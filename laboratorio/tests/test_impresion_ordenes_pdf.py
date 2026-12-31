"""Impresión desde bandeja de órdenes: listado del día y pedidos formato papel."""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from laboratorio.impresion_ordenes_pdf import (
    FORM_MICRO_DER,
    ImpresionOrdenesError,
    MICRO_CULTIVO_DE,
    MarcadorPrevioJustif,
    construir_pedido_clinico,
    construir_pedido_micro,
    construir_texto_justificacion_probnp,
    generar_listado_ordenes_dia_pdf_bytes,
    generar_pedidos_papel_pdf_bytes,
    parsear_items,
    parsear_resenas,
)
from laboratorio.resena_pedido import ContextoResena, construir_resena_reglas
from laboratorio.models import PanelExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_microbiologia import EstudioMicrobiologia, TipoCultivoMicrobiologia
from medicos.models import Especialidad, Medico
from pacientes.models import ObraSocial, Paciente

User = get_user_model()

URL_LISTADO = "/api/lab/ordenes/listado-dia-pdf/"
URL_PEDIDOS = "/api/lab/ordenes/pedidos-papel-pdf/"
URL_RESENAS = "/api/lab/ordenes/resenas-sugeridas/"


def _paginas(pdf: bytes) -> int:
    return pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")


def _examen(codigo: str, nombre: str, tm: TipoMuestra) -> TipoExamen:
    te, _ = TipoExamen.objects.get_or_create(
        codigo=codigo,
        defaults={"nombre": nombre, "tipo_muestra_requerida": tm, "precio": 1, "activo": True},
    )
    return te


def _cultivo(codigo: str, nombre: str) -> TipoCultivoMicrobiologia:
    tc, _ = TipoCultivoMicrobiologia.objects.get_or_create(
        codigo=codigo, defaults={"nombre": nombre, "activo": True}
    )
    return tc


class TestImpresionOrdenes(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:6]
        self.client = APIClient()
        self.lab = User.objects.create_user(
            username=f"lab_imp_{suf}", email=f"lab-imp-{suf}@t.com",
            password="x", rol="laboratorio", is_staff=True,
        )
        self.med_user = User.objects.create_user(
            username=f"med_imp_{suf}", email=f"med-imp-{suf}@t.com",
            password="x", rol="medico", is_staff=True,
        )
        obra_social, _ = ObraSocial.objects.get_or_create(
            codigo="OSDE", defaults={"nombre": "OSDE", "activo": True}
        )
        self.paciente = Paciente.objects.create(
            dni=f"6{suf[:7]}", nombre="Juan", apellido="Pérez",
            obra_social=obra_social, numero_afiliado="123/45",
        )
        self.paciente2 = Paciente.objects.create(
            dni=f"5{suf[:7]}", nombre="Ana", apellido="López",
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Ana", apellido="García", matricula=f"M-{suf}", especialidad=esp
        )
        tm = TipoMuestra.objects.create(codigo=f"TM{suf}", nombre="Sangre", activo=True)
        self.glu = _examen("GLU", "Glucemia", tm)
        self.hgb = _examen("HGB", "Hemoglobina", tm)
        self.extra = _examen(f"X{suf}", "Examen fuera de formulario", tm)
        self.hemo, _ = PanelExamen.objects.get_or_create(
            codigo="PAN_HEMO", defaults={"nombre": "Hemograma", "activo": True}
        )
        self.hemo.tipos_examen.add(self.hgb)

        self.sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        self.sol.paneles.add(self.hemo)
        self.sol.tipos_examen.add(self.glu, self.hgb, self.extra)

        uro = _cultivo("UROCULTIVO", "Urocultivo")
        hemo_c = _cultivo("HEMOCULTIVO", "Hemocultivo")
        uretral = _cultivo("URETRAL", "Cultivo uretral")
        base = dict(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="RECIBIDO",
        )
        self.uro = EstudioMicrobiologia.objects.create(tipo_cultivo=uro, tipo_estudio="UROCULTIVO", **base)
        self.hemoc = EstudioMicrobiologia.objects.create(tipo_cultivo=hemo_c, tipo_estudio="HEMOCULTIVO", **base)
        self.uretral = EstudioMicrobiologia.objects.create(tipo_cultivo=uretral, tipo_estudio="URETRAL", **base)
        self.uro_otro_pac = EstudioMicrobiologia.objects.create(
            paciente=self.paciente2, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="RECIBIDO",
            tipo_cultivo=uro, tipo_estudio="UROCULTIVO",
        )

    def _items(self, *pares):
        return [{"tipo": t, "id": i} for t, i in pares]

    def test_pedido_clinico_marca_panel_y_examen_y_otros(self):
        ped = construir_pedido_clinico(self.sol)
        self.assertIn("PAN_HEMO", ped.marcados)
        self.assertIn("GLU", ped.marcados)
        # Componente del panel: no se marca suelto ni va a "Otro".
        self.assertNotIn("HGB", ped.marcados)
        self.assertEqual(ped.otros, ["Examen fuera de formulario"])
        self.assertIn("Hemograma", ped.solicitados)
        self.assertIn("Glucemia", ped.solicitados)
        self.assertIn("Examen fuera de formulario", ped.solicitados)
        self.assertNotIn("Hemoglobina", ped.solicitados)
        self.assertEqual(ped.datos.obra_social, "OSDE")
        self.assertEqual(ped.datos.afiliado, "123/45")
        self.assertIn("García", ped.datos.medico)

    def test_pedido_clinico_diagnostico_desde_paciente_ambulatorio(self):
        self.paciente.antecedentes_personales = "HTA + DBT2"
        self.paciente.save(update_fields=["antecedentes_personales"])
        ped = construir_pedido_clinico(self.sol)
        self.assertEqual(ped.datos.diagnostico, "HTA + DBT2")

    def test_pedido_clinico_diagnostico_desde_internacion(self):
        from datetime import timedelta

        from catalogos.models import DiagnosticoCIE10
        from django.utils import timezone
        from internacion.models import Cama, Internacion, Sector

        suf = uuid.uuid4().hex[:6]
        sector = Sector.objects.create(nombre=f"UCE {suf}", activo=True)
        cama = Cama.objects.create(
            nombre=f"C-{suf}", sector=sector, estado="DISPONIBLE", activo=True
        )
        cie = DiagnosticoCIE10.objects.create(
            codigo=f"I{suf[:3]}",
            descripcion="Insuficiencia cardíaca",
            categoria="Cardio",
        )
        internacion = Internacion.objects.create(
            paciente=self.paciente,
            cama=cama,
            activo=True,
            diagnostico_cie=cie,
        )
        Internacion.objects.filter(pk=internacion.pk).update(
            fecha_ingreso=timezone.now() - timedelta(hours=2)
        )
        ped = construir_pedido_clinico(self.sol)
        self.assertIn("Insuficiencia cardíaca", ped.datos.diagnostico)
        self.assertIn(cie.codigo, ped.datos.diagnostico)

    def test_pedido_clinico_incluye_observaciones_y_pdf(self):
        self.sol.observaciones = "Ayuno 8 hs. Control post operatorio."
        self.sol.save(update_fields=["observaciones"])
        ped = construir_pedido_clinico(self.sol)
        self.assertIn("Ayuno 8 hs", ped.datos.observaciones)
        self.assertIn("García", ped.datos.medico)
        pdf, n = generar_pedidos_papel_pdf_bytes(
            parsear_items(self._items(("LAB_CLINICO", self.sol.pk)))
        )
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pedido_clinico_fecha_es_extraccion_no_pedido(self):
        from datetime import timedelta

        from django.utils import timezone
        from laboratorio.muestra_estado import crear_muestra

        pedido_dt = timezone.now() - timedelta(days=3)
        extraccion_dt = timezone.now() - timedelta(hours=5)
        SolicitudExamen.objects.filter(pk=self.sol.pk).update(fecha_solicitud=pedido_dt)
        self.sol.refresh_from_db()
        tm = self.glu.tipo_muestra_requerida
        m = crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="t",
        )
        type(m).objects.filter(pk=m.pk).update(fecha_toma=extraccion_dt)
        ped = construir_pedido_clinico(self.sol)
        self.assertEqual(
            ped.datos.fecha,
            timezone.localtime(extraccion_dt).strftime("%d/%m/%Y"),
        )
        self.assertNotEqual(
            ped.datos.fecha,
            timezone.localtime(pedido_dt).strftime("%d/%m/%Y"),
        )

    def test_pedido_clinico_marca_cl_ca_ion_e_inr_con_sus_paneles(self):
        tm = self.glu.tipo_muestra_requerida
        cl = _examen("CL", "Cloro", tm)
        ca_ion = _examen("CA_ION", "Calcio ionico", tm)
        inr = _examen("INR", "R.I.N.", tm)
        iono, _ = PanelExamen.objects.get_or_create(
            codigo="PAN_IONO", defaults={"nombre": "Ionograma plasmático", "activo": True}
        )
        coag, _ = PanelExamen.objects.get_or_create(
            codigo="PAN_COAG", defaults={"nombre": "Coagulograma básico", "activo": True}
        )
        iono.tipos_examen.add(cl, ca_ion)
        coag.tipos_examen.add(inr)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol.paneles.add(iono, coag)
        sol.tipos_examen.add(cl, ca_ion, inr)
        ped = construir_pedido_clinico(sol)
        self.assertIn("PAN_IONO", ped.marcados)
        self.assertIn("CL", ped.marcados)
        self.assertIn("CA_ION", ped.marcados)
        self.assertIn("PAN_COAG", ped.marcados)
        self.assertIn("INR", ped.marcados)
        # Listado a firmar: casillas del formulario junto al panel.
        self.assertTrue(any("Ionograma" in s for s in ped.solicitados))
        self.assertTrue(any("Cloro" in s for s in ped.solicitados))
        self.assertTrue(any("Calcio" in s for s in ped.solicitados))
        self.assertTrue(any("Coagulograma" in s for s in ped.solicitados))
        self.assertTrue(any("R.I.N" in s or "INR" in s or "RIN" in s.upper() for s in ped.solicitados))

    IONO_EAB = ("NA", "K", "CL", "CA_ION")

    def _orden_eab(self, *codigos_panel, con_lact=True, sueltos=(), iono=()):
        """Orden de prueba: EAB(s) con Na/K/CL/CA_ION/LACT como componentes; opcional ionograma.

        ``iono``: códigos de Na/K/CL/CA_ION que la orden registra en tipos_examen.
        """
        tm = self.glu.tipo_muestra_requerida
        lact = _examen("LACT", "Ácido láctico / Lactato", tm)
        ph = _examen("PH_EAB_T", "pH gases", tm)
        ionos = {
            c: _examen(c, n, tm)
            for c, n in (("NA", "Sodio"), ("K", "Potasio"), ("CL", "Cloro"), ("CA_ION", "Calcio iónico"))
        }
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        for cod in codigos_panel:
            pan, _ = PanelExamen.objects.get_or_create(
                codigo=cod, defaults={"nombre": f"Gases {cod}", "activo": True}
            )
            if cod == "PAN_IONO":
                pan.tipos_examen.add(*ionos.values())
            else:
                pan.tipos_examen.add(ph, lact, *ionos.values())
                sol.tipos_examen.add(ph)
            sol.paneles.add(pan)
        if con_lact:
            sol.tipos_examen.add(lact)
        sol.tipos_examen.add(*(ionos[c] for c in iono), *sueltos)
        return sol

    def _conteos(self, sol, *nombres):
        """(veces en pedido/talón, veces en listado diario) por nombre."""
        ped, texto, _n_ped, _n_lis = self._conteo_lact(sol)
        return {n: (ped.solicitados.count(n), texto.count(n)) for n in nombres}

    def _conteo_lact(self, sol):
        from laboratorio.impresion_ordenes_pdf import _estudios_texto_lab

        ped = construir_pedido_clinico(sol)
        texto = _estudios_texto_lab(sol)
        return ped, texto, ped.solicitados.count("Ácido láctico / Lactato"), texto.count("Lactato")

    def test_lact_con_cada_eab_una_vez_en_pedido_y_listado(self):
        casos = [
            ("PAN_EAB_ART",), ("PAN_EAB_VEN",), ("PAN_EAB_Q_ART",), ("PAN_EAB_Q_VEN",),
            ("PAN_EAB_ART", "PAN_EAB_VEN"),
            ("PAN_EAB_Q_ART", "PAN_EAB_Q_VEN"),
            ("PAN_EAB_ART", "PAN_IONO"),
        ]
        for paneles in casos:
            with self.subTest(paneles=paneles):
                ped, texto, n_ped, n_lis = self._conteo_lact(self._orden_eab(*paneles))
                self.assertEqual((n_ped, n_lis), (1, 1))
                self.assertEqual(texto.count("Ácido láctico / Lactato"), 1)
                self.assertIn("LACT", ped.marcados)
                self.assertNotIn("pH gases", ped.solicitados)
                self.assertNotIn("pH gases", ped.otros)
                for cod in paneles:
                    self.assertIn(cod, ped.marcados)

    def test_lact_marcado_aparte_con_eab_sigue_una_vez(self):
        lact = _examen("LACT", "Ácido láctico / Lactato", self.glu.tipo_muestra_requerida)
        sol = self._orden_eab("PAN_EAB_ART", "PAN_EAB_VEN", sueltos=[lact])
        _ped, _texto, n_ped, n_lis = self._conteo_lact(sol)
        self.assertEqual((n_ped, n_lis), (1, 1))

    def test_eab_con_ionograma_no_duplica_cl_ni_ca_ion(self):
        sol = self._orden_eab("PAN_EAB_ART", "PAN_IONO", iono=self.IONO_EAB)
        ped, texto, _n_ped, _n_lis = self._conteo_lact(sol)
        self.assertEqual(ped.solicitados.count("Cloro"), 1)
        self.assertEqual(ped.solicitados.count("Calcio iónico"), 1)
        self.assertEqual(texto.count("Cloro"), 1)
        self.assertEqual(texto.count("Calcio iónico"), 1)

    def test_eab_completo_ionograma_cloro_y_calcio_una_vez(self):
        nombres = ("Ionograma plasmático", "Cloro", "Calcio iónico", "Ácido láctico / Lactato")
        casos = [
            ("PAN_EAB_ART",), ("PAN_EAB_VEN",), ("PAN_EAB_Q_ART",), ("PAN_EAB_Q_VEN",),
            ("PAN_EAB_ART", "PAN_EAB_VEN"), ("PAN_EAB_Q_ART", "PAN_EAB_Q_VEN"),
        ]
        for paneles in casos:
            with self.subTest(paneles=paneles):
                sol = self._orden_eab(*paneles, iono=self.IONO_EAB)
                ped = construir_pedido_clinico(sol)
                self.assertEqual(self._conteos(sol, *nombres), {n: (1, 1) for n in nombres})
                for cod in paneles:
                    self.assertEqual(ped.solicitados.count(f"Gases {cod}"), 1)
                    self.assertIn(cod, ped.marcados)
                for n in ("Sodio", "Potasio", "pH gases"):
                    self.assertNotIn(n, ped.solicitados)
                    self.assertNotIn(n, ped.otros)
                self.assertFalse(sol.paneles.filter(codigo="PAN_IONO").exists())

    def test_eab_con_pan_iono_explicito_no_agrega_otro(self):
        sol = self._orden_eab("PAN_EAB_VEN", "PAN_IONO", iono=self.IONO_EAB)
        ped = construir_pedido_clinico(sol)
        # PAN_IONO con nombre propio ("Gases PAN_IONO"): se respeta y no se suma otro.
        self.assertEqual(ped.solicitados.count("Gases PAN_IONO"), 1)
        self.assertNotIn("Ionograma plasmático", ped.solicitados)
        conteo = self._conteos(sol, "Ionograma plasmático", "Cloro", "Calcio iónico")
        self.assertEqual(conteo["Ionograma plasmático"][1], 1)
        self.assertEqual(conteo["Cloro"], (1, 1))
        self.assertEqual(conteo["Calcio iónico"], (1, 1))

    def test_eab_incompleto_no_infiere_ionograma_ni_marca_ausentes(self):
        nombres = ("Ionograma plasmático", "Cloro", "Calcio iónico")
        casos = [
            (("PAN_EAB_ART",), ("NA", "K"), {"Ionograma plasmático": (0, 0), "Cloro": (0, 0), "Calcio iónico": (0, 0)}),
            (("PAN_EAB_Q_VEN",), ("K", "CL"), {"Ionograma plasmático": (0, 0), "Cloro": (1, 1), "Calcio iónico": (0, 0)}),
            (("PAN_EAB_VEN",), ("NA", "K", "CA_ION"), {"Ionograma plasmático": (0, 0), "Cloro": (0, 0), "Calcio iónico": (1, 1)}),
            # EAB + PAN_IONO incompleto: el panel se marca, CL/CA_ION ausentes no.
            (("PAN_EAB_ART", "PAN_IONO"), ("NA", "K"), {"Ionograma plasmático": (0, 1), "Cloro": (0, 0), "Calcio iónico": (0, 0)}),
        ]
        for paneles, iono, esperado in casos:
            with self.subTest(paneles=paneles, iono=iono):
                sol = self._orden_eab(*paneles, iono=iono)
                self.assertEqual(self._conteos(sol, *nombres), esperado)
                self.assertNotIn("Sodio", construir_pedido_clinico(sol).solicitados)

    def test_sin_eab_trio_e_ionograma_sin_cambios(self):
        # Trío suelto sin EAB: no se infiere ionograma, Na/K siguen como renglones.
        ped = construir_pedido_clinico(self._orden_eab(iono=("NA", "K", "CL"), con_lact=False))
        self.assertNotIn("Ionograma plasmático", ped.solicitados)
        self.assertNotIn("PAN_IONO", ped.marcados)
        self.assertTrue({"Sodio", "Potasio", "Cloro"} <= set(ped.solicitados))
        # PAN_IONO sin EAB conserva las casillas CL/CA_ION del formulario.
        ped = construir_pedido_clinico(self._orden_eab("PAN_IONO", iono=("NA", "K"), con_lact=False))
        self.assertTrue({"PAN_IONO", "CL", "CA_ION"} <= ped.marcados)

    def test_eab_sin_lact_en_la_orden_no_lo_inventa(self):
        for paneles in [("PAN_EAB_ART",), ("PAN_EAB_Q_VEN",), ("PAN_EAB_ART", "PAN_EAB_VEN")]:
            with self.subTest(paneles=paneles):
                ped, _texto, n_ped, n_lis = self._conteo_lact(
                    self._orden_eab(*paneles, con_lact=False)
                )
                self.assertEqual((n_ped, n_lis), (0, 0))
                self.assertNotIn("LACT", ped.marcados)

    def test_lact_en_panel_personalizado_no_se_lista(self):
        tm = self.glu.tipo_muestra_requerida
        lact = _examen("LACT", "Ácido láctico / Lactato", tm)
        pan = PanelExamen.objects.create(codigo="PAN_GAS_CUSTOM_T", nombre="Gases custom", activo=True)
        pan.tipos_examen.add(lact)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol.paneles.add(pan)
        sol.tipos_examen.add(lact)
        _ped, _texto, n_ped, n_lis = self._conteo_lact(sol)
        self.assertEqual((n_ped, n_lis), (0, 0))

    def test_lact_suelto_sale_una_vez(self):
        lact = _examen("LACT", "Ácido láctico / Lactato", self.glu.tipo_muestra_requerida)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol.tipos_examen.add(lact)
        _ped, _texto, n_ped, n_lis = self._conteo_lact(sol)
        self.assertEqual((n_ped, n_lis), (1, 1))

    def test_lact_con_eab_no_agrega_consultas(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        con = self._orden_eab("PAN_EAB_ART", "PAN_EAB_VEN")
        sin = self._orden_eab("PAN_EAB_ART", "PAN_EAB_VEN", con_lact=False)
        with CaptureQueriesContext(connection) as q_con:
            construir_pedido_clinico(con)
        with CaptureQueriesContext(connection) as q_sin:
            construir_pedido_clinico(sin)
        self.assertEqual(len(q_con), len(q_sin))

    def test_pdfs_eab_con_lact_se_generan(self):
        sol = self._orden_eab("PAN_EAB_ART", "PAN_EAB_VEN")
        pdf, n = generar_pedidos_papel_pdf_bytes(parsear_items(self._items(("LAB_CLINICO", sol.pk))))
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pedido_micro_mapea_cultivos_y_cultivo_de(self):
        ped = construir_pedido_micro([self.uro, self.hemoc, self.uretral])
        self.assertIn("UROCULTIVO", ped.marcados)
        self.assertIn("HEMOCULTIVO", ped.marcados)
        self.assertIn(MICRO_CULTIVO_DE, ped.marcados)
        self.assertEqual(ped.cultivo_de, ["uretral"])

    def test_pedido_micro_incluye_hisopado_anal(self):
        from laboratorio.micro_catalogos_seed import TIPOS_CULTIVO_MICRO_SEED

        self.assertIn(
            ("Cultivo Hisopado Anal", frozenset({"HISOPADO_ANAL"})),
            FORM_MICRO_DER,
        )
        self.assertTrue(
            any(c == "HISOPADO_ANAL" for c, _n, _o in TIPOS_CULTIVO_MICRO_SEED)
        )
        hisop = _cultivo("HISOPADO_ANAL", "Cultivo Hisopado Anal")
        est = EstudioMicrobiologia.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="RECIBIDO",
            tipo_cultivo=hisop,
            tipo_estudio="HISOPADO_ANAL",
        )
        ped = construir_pedido_micro([est])
        self.assertIn("HISOPADO_ANAL", ped.marcados)
        self.assertNotIn(MICRO_CULTIVO_DE, ped.marcados)

    def test_micro_agrupado_por_paciente_dos_pedidos_por_hoja(self):
        items = parsear_items(self._items(
            ("LAB_CLINICO", self.sol.pk),
            ("MICROBIOLOGIA", self.uro.pk),
            ("MICROBIOLOGIA", self.uro_otro_pac.pk),
            ("MICROBIOLOGIA", self.hemoc.pk),
        ))
        pdf, pedidos = generar_pedidos_papel_pdf_bytes(items)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(pedidos, 3)
        self.assertEqual(_paginas(pdf), 2)

    def test_parsear_items_valida(self):
        with self.assertRaises(ImpresionOrdenesError):
            parsear_items([])
        with self.assertRaises(ImpresionOrdenesError):
            parsear_items([{"tipo": "OTRO", "id": 1}])
        items = parsear_items(self._items(("LAB_CLINICO", 3), ("LAB_CLINICO", 3)))
        self.assertEqual(len(items), 1)

    def test_api_pedidos_pdf_200_y_auditoria_sin_mutar_estado(self):
        self.client.force_authenticate(self.lab)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                URL_PEDIDOS,
                {"items": self._items(("LAB_CLINICO", self.sol.pk), ("MICROBIOLOGIA", self.uro.pk))},
                format="json",
            )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.sol.refresh_from_db()
        self.assertEqual(self.sol.estado, "EN_PROCESO")
        self.assertTrue(
            AuditEvent.objects.filter(metadata__accion="lims_pedidos_papel_pdf").exists()
        )

    def test_api_listado_dia_pdf_200(self):
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            URL_LISTADO,
            {
                "fecha": "2026-09-30",
                "items": self._items(("LAB_CLINICO", self.sol.pk), ("MICROBIOLOGIA", self.uro.pk)),
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertTrue(r.content.startswith(b"%PDF"))
        # Columnas Origen/sin Tipo: ver test_origen_listado_* (texto PDF comprimido).

    def test_listado_dia_omite_ordenes_canceladas(self):
        cancelada = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="CANCELADO",
        )
        cancelada.tipos_examen.add(self.glu)
        micro_cancelado = EstudioMicrobiologia.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="CANCELADO",
            tipo_estudio="UROCULTIVO",
        )
        pdf, total = generar_listado_ordenes_dia_pdf_bytes(
            parsear_items(
                self._items(
                    ("LAB_CLINICO", cancelada.pk),
                    ("LAB_CLINICO", self.sol.pk),
                    ("MICROBIOLOGIA", micro_cancelado.pk),
                    ("MICROBIOLOGIA", self.uro.pk),
                )
            ),
            fecha_label="03/10/2026",
        )
        self.assertEqual(total, 2)
        self.assertTrue(pdf.startswith(b"%PDF"))

        with self.assertRaises(ImpresionOrdenesError):
            generar_listado_ordenes_dia_pdf_bytes(
                parsear_items(self._items(("LAB_CLINICO", cancelada.pk))),
                fecha_label="03/10/2026",
            )

    def test_api_listado_dia_omite_canceladas(self):
        cancelada = SolicitudExamen.objects.create(
            paciente=self.paciente2, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="CANCELADO",
        )
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            URL_LISTADO,
            {
                "fecha": "2026-09-30",
                "items": self._items(
                    ("LAB_CLINICO", cancelada.pk),
                    ("LAB_CLINICO", self.sol.pk),
                ),
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertTrue(r.content.startswith(b"%PDF"))

        r_solo = self.client.post(
            URL_LISTADO,
            {"fecha": "2026-09-30", "items": self._items(("LAB_CLINICO", cancelada.pk))},
            format="json",
        )
        self.assertEqual(r_solo.status_code, status.HTTP_400_BAD_REQUEST)

    def test_listado_dia_genera_pdf_con_orden_de_items(self):
        """Listado del día: índice visual en celda Pedido (sin columna # aparte)."""
        pdf, total = generar_listado_ordenes_dia_pdf_bytes(
            parsear_items(
                self._items(("LAB_CLINICO", self.sol.pk), ("MICROBIOLOGIA", self.uro.pk))
            ),
            fecha_label="03/10/2026",
        )
        self.assertEqual(total, 2)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_origen_listado_usa_lugar_extraccion_o_procedencia(self):
        from laboratorio.impresion_ordenes_pdf import _origen_extraccion_listado
        from laboratorio.muestra_estado import crear_muestra
        from laboratorio.models import TipoMuestra

        tm = TipoMuestra.objects.filter(activo=True).first()
        self.assertIsNotNone(tm)
        m = crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        m.lugar_extraccion = "UCO CAMA 3"
        m.save(update_fields=["lugar_extraccion"])
        self.assertEqual(_origen_extraccion_listado(self.sol), "UCO CAMA 3")
        m.lugar_extraccion = ""
        m.save(update_fields=["lugar_extraccion"])
        origen = _origen_extraccion_listado(self.sol)
        self.assertTrue(origen)
        self.assertNotEqual(origen, "—")
        # Micro: label de origen (Ambulatorio — CEHTA)
        origen_micro = _origen_extraccion_listado(self.uro)
        self.assertIn("CEHTA", origen_micro)

    def test_api_sin_items_400(self):
        self.client.force_authenticate(self.lab)
        r = self.client.post(URL_PEDIDOS, {"items": []}, format="json")
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)

    def test_resena_solo_para_examenes_fuera_del_listado_basico(self):
        ped = construir_pedido_clinico(self.sol)
        self.assertEqual([n for _, n in ped.resena_examenes], ["Examen fuera de formulario"])
        sol_basica = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol_basica.tipos_examen.add(self.glu, self.hgb)
        self.assertEqual(construir_pedido_clinico(sol_basica).resena_examenes, [])

    def test_resena_reglas_usa_sexo_edad_antecedentes_y_dx(self):
        texto = construir_resena_reglas(ContextoResena(
            sexo="F", edad=70, antecedentes="hipertensión arterial",
            diagnostico="Fibrilación auricular",
            examenes=[("TSH", "TSH"), ("T4L", "T4L"), ("PSA", "PSA")],
        ))
        self.assertIn("Paciente femenina de 70 años", texto)
        self.assertIn("antecedentes de hipertensión arterial", texto)
        self.assertIn("diagnóstico de Fibrilación auricular", texto)
        self.assertIn("TSH y T4L para descartar disfunción tiroidea", texto)
        self.assertIn("PSA para control prostático", texto)

    def test_probnp_agrega_dos_formularios_en_hoja_propia(self):
        tm = self.glu.tipo_muestra_requerida
        probnp = _examen("PROBNP", "Pro-BNP", tm)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente2, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.glu, probnp)
        ped = construir_pedido_clinico(sol)
        self.assertTrue(ped.incluye_probnp)
        self.assertEqual(ped.resena_examenes, [])
        pdf, pedidos = generar_pedidos_papel_pdf_bytes(parsear_items(self._items(("LAB_CLINICO", sol.pk))))
        self.assertEqual(pedidos, 1)
        # Pedido solo en la 1ª hoja; los 2 de proBNP juntos en la 2ª.
        self.assertEqual(_paginas(pdf), 2)

    def test_justificacion_probnp_mismo_dx_varia_por_perfil_labs(self):
        """Mismo diagnóstico + labs distintos → textos distintos; sin valores impresos."""
        dx = "Insuficiencia cardíaca descompensada"
        t_alto = construir_texto_justificacion_probnp(
            diagnostico=dx,
            marcadores=[MarcadorPrevioJustif(codigo="PROBNP", alterado=True)],
        )
        t_dano = construir_texto_justificacion_probnp(
            diagnostico=dx,
            marcadores=[MarcadorPrevioJustif(codigo="TROP_US", alterado=True)],
        )
        t_ok = construir_texto_justificacion_probnp(
            diagnostico=dx,
            marcadores=[MarcadorPrevioJustif(codigo="PROBNP", alterado=False)],
        )
        self.assertNotEqual(t_alto, t_dano)
        self.assertNotEqual(t_alto, t_ok)
        self.assertIn(dx, t_alto)
        self.assertIn(dx, t_dano)
        self.assertIn("péptido natriurético", t_alto.lower())
        self.assertIn("daño miocárdico", t_dano.lower())
        self.assertIn("dentro de rango", t_ok.lower())
        for texto in (t_alto, t_dano, t_ok):
            self.assertNotRegex(texto, r"\d+\s*(pg|ng|U)/")
            self.assertNotIn("Controles previos:", texto)
            # No concatenar abertura de dx + "Ingresa…" (redacción duplicada).
            self.assertNotIn("Ingresa", texto)
            self.assertEqual(texto.lower().count("ante diagnóstico"), 1)

    def test_justificacion_probnp_dx_ic_no_repite_sospecha(self):
        """Si el dx ya nombra IC, no vuelve a decir 'sospecha de insuficiencia…'."""
        dx = "Insuficiencia cardíaca descompensada"
        t = construir_texto_justificacion_probnp(diagnostico=dx, marcadores=[])
        self.assertEqual(
            t,
            "Ante diagnóstico de Insuficiencia cardíaca descompensada se solicita Pro-BNP.",
        )
        self.assertNotIn("sospecha", t.casefold())
        self.assertEqual(t.casefold().count("insuficiencia card"), 1)

    def test_justificacion_probnp_dx_otro_agrega_contexto_sin_duplicar_ingresa(self):
        dx = "Disnea de esfuerzo"
        t = construir_texto_justificacion_probnp(diagnostico=dx, marcadores=[])
        self.assertTrue(t.startswith("Ante diagnóstico de Disnea de esfuerzo"))
        self.assertIn("se solicita Pro-BNP", t)
        self.assertIn("congestión", t.casefold())
        self.assertNotIn("Ingresa", t)

    def test_dimero_d_requiere_resena(self):
        tm = self.glu.tipo_muestra_requerida
        ddim = _examen("DDIM", "Dímero D", tm)
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente2, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.glu, ddim)
        ped = construir_pedido_clinico(sol)
        self.assertEqual([c for c, _ in ped.resena_examenes], ["DDIM"])
        texto = construir_resena_reglas(ContextoResena(
            sexo="F", edad=55, diagnostico="Sospecha de TVP",
            examenes=list(ped.resena_examenes),
        ))
        self.assertIn("Dímero D", texto)
        self.assertIn("tromboembólica", texto)

    def test_api_resenas_sugeridas_y_pdf_con_texto_revisado(self):
        self.client.force_authenticate(self.lab)
        items = self._items(("LAB_CLINICO", self.sol.pk), ("MICROBIOLOGIA", self.uro.pk))
        with self.settings(MEDGEMMA_ENABLED=False):
            r = self.client.post(URL_RESENAS, {"items": items}, format="json")
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        resenas = r.json()["resenas"]
        self.assertEqual(len(resenas), 1)
        self.assertEqual(resenas[0]["solicitud_id"], self.sol.pk)
        self.assertEqual(resenas[0]["fuente"], "reglas")
        self.assertIn("Examen fuera de formulario", resenas[0]["texto"])

        r = self.client.post(
            URL_PEDIDOS,
            {"items": items, "resenas": [{"solicitud_id": self.sol.pk, "texto": "Texto revisado."}]},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_parsear_resenas_valida(self):
        self.assertEqual(parsear_resenas(None), {})
        self.assertEqual(parsear_resenas([{"solicitud_id": 4, "texto": " a "}]), {4: "a"})
        with self.assertRaises(ImpresionOrdenesError):
            parsear_resenas([{"solicitud_id": "x", "texto": "a"}])
        with self.assertRaises(ImpresionOrdenesError):
            parsear_resenas([{"solicitud_id": 1, "texto": "a" * 2001}])

    def test_api_medico_403(self):
        self.client.force_authenticate(self.med_user)
        r = self.client.post(
            URL_LISTADO,
            {"items": self._items(("LAB_CLINICO", self.sol.pk))},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_medico_puede_pedidos_papel(self):
        """Médico imprime pedido institucional (firma) desde guardia/atención."""
        self.client.force_authenticate(self.med_user)
        r = self.client.post(
            URL_PEDIDOS,
            {"items": self._items(("LAB_CLINICO", self.sol.pk))},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_pedido_guardia_incluye_atencion_en_cabecera(self):
        """Pedidos de GUARDIA llevan Atención: GUARDIA (elevación a obra social)."""
        from laboratorio.impresion_ordenes_pdf import _atencion_para_impresion

        self.assertEqual(_atencion_para_impresion(self.sol), "")
        ped_amb = construir_pedido_clinico(self.sol)
        self.assertEqual(ped_amb.datos.atencion, "")

        sol_g = SolicitudExamen.objects.create(
            paciente=self.paciente2,
            medico_interno=self.medico,
            origen_solicitud="GUARDIA",
            estado="EN_PROCESO",
        )
        sol_g.tipos_examen.add(self.glu)
        self.assertEqual(_atencion_para_impresion(sol_g), "GUARDIA")
        ped = construir_pedido_clinico(sol_g)
        self.assertEqual(ped.datos.atencion, "GUARDIA")

        pdf, n = generar_pedidos_papel_pdf_bytes(
            parsear_items(self._items(("LAB_CLINICO", sol_g.pk)))
        )
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_pedido_incluye_firma_digital_del_medico(self):
        """Si el médico tiene firma cargada, el pedido la resuelve y el PDF se genera."""
        from io import BytesIO

        from django.core.files.base import ContentFile
        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (240, 80), (255, 255, 255)).save(buf, format="PNG")
        self.medico.firma.save(
            f"firma_test_{uuid.uuid4().hex[:6]}.png",
            ContentFile(buf.getvalue()),
            save=True,
        )
        ped = construir_pedido_clinico(self.sol)
        self.assertTrue(ped.datos.firma_path)
        self.assertTrue(ped.datos.firma_path.endswith(".png"))

        pdf, n = generar_pedidos_papel_pdf_bytes(
            parsear_items(self._items(("LAB_CLINICO", self.sol.pk)))
        )
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1500)
