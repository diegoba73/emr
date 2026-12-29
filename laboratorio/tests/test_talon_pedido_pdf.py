"""Talón PDF de respaldo — clínica y microbiología (sin mutar FSM)."""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.muestra_estado import crear_muestra
from medicos.models import Especialidad, Medico
from pacientes.models import ObraSocial, Paciente

User = get_user_model()


class TestTalonPedidoClinicoApi(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:6]
        self.client = APIClient()
        self.lab = User.objects.create_user(
            username=f"lab_tal_{suf}",
            email=f"lab-tal-{suf}@t.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.med = User.objects.create_user(
            username=f"med_tal_{suf}",
            email=f"med-tal-{suf}@t.com",
            password="x",
            rol="medico",
            is_staff=True,
        )
        self.paciente = Paciente.objects.create(
            dni=f"7{suf[:7]}", nombre="Juan", apellido="Pérez"
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Ana", apellido="García", matricula=f"M-{suf}", especialidad=esp
        )
        self.tm = TipoMuestra.objects.create(
            codigo=f"TM{suf}", nombre="Sangre", activo=True
        )
        self.te = TipoExamen.objects.create(
            codigo=f"GLU{suf}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tm,
            precio=1,
            activo=True,
        )
        self.sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="PENDIENTE",
        )
        self.sol.tipos_examen.add(self.te)
        ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.te, valor_obtenido=""
        )

    def test_talon_pdf_200_sin_mutar_estado(self):
        crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        self.sol.refresh_from_db()
        estado_antes = self.sol.estado
        self.client.force_authenticate(self.lab)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(f"/api/lab/solicitudes/{self.sol.pk}/talon-pdf/")
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertIn("talon-orden-", r.get("Content-Disposition", ""))
        self.sol.refresh_from_db()
        self.assertEqual(self.sol.estado, estado_antes)
        self.assertTrue(
            AuditEvent.objects.filter(
                metadata__accion="talon_pedido_pdf_download",
                metadata__solicitud_id=self.sol.pk,
            ).exists()
        )

    def test_talon_una_muestra_sin_copia_ni_borde_punteado(self):
        """Un tubo → una página por orden, sin línea de corte."""
        from laboratorio.talon_pedido_pdf import generar_talon_solicitud_pdf_bytes

        crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        pdf = generar_talon_solicitud_pdf_bytes(self.sol)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertNotIn(b"cortar", pdf)
        pages = pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")
        self.assertEqual(pages, 1)

    def test_talon_incluye_fecha_extraccion_en_datos(self):
        from laboratorio.orden_cabecera import (
            fecha_extraccion_display,
            fecha_solicitud_display,
        )
        from laboratorio.talon_pedido_pdf import (
            construir_talon_solicitud,
            generar_talon_solicitud_pdf_bytes,
        )

        self.sol.fecha_programada_toma = timezone.localdate()
        self.sol.save(update_fields=["fecha_programada_toma"])
        data = construir_talon_solicitud(self.sol)
        esperado = fecha_extraccion_display(self.sol)
        self.assertEqual(data.fecha_extraccion, esperado)
        self.assertNotEqual(data.fecha_extraccion, "—")
        self.assertEqual(data.fecha_solicitud, fecha_solicitud_display(self.sol))
        self.assertNotEqual(data.fecha_solicitud, "—")
        pdf = generar_talon_solicitud_pdf_bytes(self.sol)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_talon_incluye_obra_social(self):
        from laboratorio.talon_pedido_pdf import construir_talon_solicitud

        obra_social, _ = ObraSocial.objects.get_or_create(
            codigo="OSDE", defaults={"nombre": "OSDE", "activo": True}
        )
        self.paciente.obra_social = obra_social
        self.paciente.numero_afiliado = "99/1"
        self.paciente.save(update_fields=["obra_social", "numero_afiliado"])
        data = construir_talon_solicitud(self.sol)
        self.assertEqual(data.obra_social, "OSDE")
        self.assertEqual(data.afiliado, "99/1")

    def test_examenes_solicitud_no_anota_fecha_por_item(self):
        from datetime import timedelta

        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        m1 = crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        m2 = crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        t1 = timezone.now() - timedelta(hours=3)
        t2 = timezone.now() - timedelta(hours=1)
        type(m1).objects.filter(pk=m1.pk).update(fecha_toma=t1)
        type(m2).objects.filter(pk=m2.pk).update(fecha_toma=t2)
        listado = _examenes_solicitud(self.sol)
        self.assertTrue(listado)
        self.assertFalse(any("· ext." in (x or "") for x in listado))

    def test_talon_dos_muestras_una_pagina_por_orden(self):
        """Dos tubos → 1 página (un talón por orden, no por tubo)."""
        from laboratorio.talon_pedido_pdf import generar_talon_solicitud_pdf_bytes

        crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=self.lab,
            view="t",
        )
        pdf = generar_talon_solicitud_pdf_bytes(self.sol)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 500)
        self.assertNotIn(b"cortar", pdf)
        pages = pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")
        self.assertEqual(pages, 1)

    def test_talon_lista_todos_examenes_sin_truncar(self):
        """Con muchos exámenes no aparece “y N más”; se listan todos."""
        from laboratorio.talon_pedido_pdf import (
            _examenes_solicitud,
            columnas_examenes,
            generar_talon_solicitud_pdf_bytes,
        )

        nombres = []
        for i in range(20):
            te = TipoExamen.objects.create(
                codigo=f"EX{i}_{self.te.codigo[-4:]}",
                nombre=f"Examen Extra {i:02d}",
                tipo_muestra_requerida=self.tm,
                precio=1,
                activo=True,
            )
            self.sol.tipos_examen.add(te)
            ResultadoExamen.objects.create(
                solicitud=self.sol, tipo_examen=te, valor_obtenido=""
            )
            nombres.append(te.nombre)

        listado = _examenes_solicitud(self.sol)
        for n in nombres:
            self.assertIn(n, listado)
        self.assertIn("Glucosa", listado)
        self.assertGreaterEqual(len(listado), 21)

        cols = columnas_examenes(listado)
        self.assertEqual(len(cols), 2)
        self.assertEqual(len(cols[0]), 15)
        self.assertEqual(len(cols[1]), len(listado) - 15)

        from laboratorio.talon_pedido_pdf import construir_talon_solicitud

        data = construir_talon_solicitud(self.sol)
        self.assertIn("Examen Extra 00", data.examenes)
        self.assertIn("Examen Extra 19", data.examenes)
        self.assertNotEqual(data.fecha_solicitud, "—")

        pdf = generar_talon_solicitud_pdf_bytes(self.sol)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertNotRegex(pdf.decode("latin-1", errors="ignore"), r"y \d+ m.s")

    def test_columnas_examenes_max_15(self):
        from laboratorio.talon_pedido_pdf import columnas_examenes

        self.assertEqual(columnas_examenes([f"e{i}" for i in range(15)]), [[f"e{i}" for i in range(15)]])
        cols = columnas_examenes([f"e{i}" for i in range(16)])
        self.assertEqual(len(cols), 2)
        self.assertEqual(len(cols[0]), 15)
        self.assertEqual(cols[1], ["e15"])
        cols3 = columnas_examenes([f"e{i}" for i in range(45)])
        self.assertEqual(len(cols3), 3)
        self.assertTrue(all(len(c) == 15 for c in cols3))

    def test_filas_examenes_respetan_mitad_hoja(self):
        from laboratorio.talon_pedido_pdf import (
            EXAMEN_LINE_H,
            HALF_PAGE_Y,
            PAGE_H,
            filas_examenes_hasta_mitad,
        )

        list_top = PAGE_H - 80  # cabecera ya dibujada
        filas = filas_examenes_hasta_mitad(list_top)
        self.assertGreaterEqual(filas, 1)
        # No puede bajar de la mitad: filas * alto ≤ espacio hasta HALF_PAGE_Y
        self.assertLessEqual(filas * EXAMEN_LINE_H, list_top - HALF_PAGE_Y + EXAMEN_LINE_H)

    def test_talon_panel_sin_expandir_componentes(self):
        """Un perfil se muestra como ítem; no lista cada examen del panel."""
        from laboratorio.models import PanelExamen
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        te_a = TipoExamen.objects.create(
            codigo=f"HA_{self.te.codigo[-4:]}",
            nombre="Hematies Panel",
            tipo_muestra_requerida=self.tm,
            precio=1,
            activo=True,
        )
        te_b = TipoExamen.objects.create(
            codigo=f"HB_{self.te.codigo[-4:]}",
            nombre="Hemoglobina Panel",
            tipo_muestra_requerida=self.tm,
            precio=1,
            activo=True,
        )
        panel = PanelExamen.objects.create(
            codigo=f"PAN_HEMO_{self.te.codigo[-4:]}",
            nombre="Hemograma Completo",
            activo=True,
        )
        panel.tipos_examen.add(te_a, te_b)
        self.sol.paneles.add(panel)
        self.sol.tipos_examen.add(te_a, te_b)
        ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=te_a, valor_obtenido=""
        )
        ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=te_b, valor_obtenido=""
        )

        listado = _examenes_solicitud(self.sol)
        self.assertIn("Hemograma Completo", listado)
        self.assertNotIn("Hematies Panel", listado)
        self.assertNotIn("Hemoglobina Panel", listado)
        self.assertIn("Glucosa", listado)

    def test_talon_orden_presentacion_hemo_glu_hep_cpk_orina(self):
        from laboratorio.models import PanelExamen
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        tm_orina = TipoMuestra.objects.create(
            codigo=f"OR{self.te.codigo[-4:]}", nombre="Orina", activo=True
        )
        te_glu, _ = TipoExamen.objects.update_or_create(
            codigo="GLU",
            defaults={
                "nombre": "Glucemia",
                "tipo_muestra_requerida": self.tm,
                "precio": 1,
                "activo": True,
            },
        )
        te_cpk, _ = TipoExamen.objects.update_or_create(
            codigo="CPK",
            defaults={
                "nombre": "CPK",
                "tipo_muestra_requerida": self.tm,
                "precio": 1,
                "activo": True,
            },
        )
        te_got, _ = TipoExamen.objects.update_or_create(
            codigo="GOT",
            defaults={
                "nombre": "GOT (AST)",
                "tipo_muestra_requerida": self.tm,
                "precio": 1,
                "activo": True,
            },
        )
        te_ph = TipoExamen.objects.create(
            codigo=f"PH{self.te.codigo[-4:]}",
            nombre="pH orina",
            tipo_muestra_requerida=tm_orina,
            precio=1,
            activo=True,
        )
        panel_hemo, _ = PanelExamen.objects.update_or_create(
            codigo="PAN_HEMO",
            defaults={"nombre": "Hemograma", "activo": True},
        )
        te_wbc = TipoExamen.objects.create(
            codigo=f"WBC{self.te.codigo[-4:]}",
            nombre="Leucocitos Hemo",
            tipo_muestra_requerida=self.tm,
            precio=1,
            activo=True,
        )
        panel_hemo.tipos_examen.set([te_wbc])
        panel_hep, _ = PanelExamen.objects.update_or_create(
            codigo="PAN_HEP",
            defaults={"nombre": "Hepatograma", "activo": True},
        )
        panel_hep.tipos_examen.set([te_got])
        panel_ori, _ = PanelExamen.objects.update_or_create(
            codigo="PAN_ORI",
            defaults={"nombre": "Orina completa", "activo": True},
        )
        panel_ori.tipos_examen.set([te_ph])

        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="PENDIENTE",
        )
        sol.paneles.add(panel_ori, panel_hep, panel_hemo)
        sol.tipos_examen.add(te_cpk, te_glu, te_got, te_wbc, te_ph)

        listado = _examenes_solicitud(sol)
        self.assertEqual(
            listado,
            ["Hemograma", "Glucemia", "Hepatograma", "CPK", "Orina completa"],
        )
        self.assertNotIn("GOT (AST)", listado)

    def _orden_eab(self, *codigos_panel, con_lact=True, iono=()):
        """Orden de prueba con EAB(s) cuyo panel trae Na/K/CL/CA_ION/LACT como componentes.

        ``iono``: códigos de Na/K/CL/CA_ION que la orden registra en tipos_examen.
        """
        from laboratorio.models import PanelExamen

        def _te(codigo, nombre):
            te, _ = TipoExamen.objects.get_or_create(
                codigo=codigo,
                defaults={"nombre": nombre, "tipo_muestra_requerida": self.tm,
                          "precio": 1, "activo": True},
            )
            return te

        lact = _te("LACT", "Ácido láctico / Lactato")
        ph = _te("PH_EAB_T", "pH gases")
        ionos = {
            c: _te(c, n)
            for c, n in (("NA", "Sodio"), ("K", "Potasio"), ("CL", "Cloro"), ("CA_ION", "Calcio iónico"))
        }
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente, medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA", estado="PENDIENTE",
        )
        for cod in codigos_panel:
            pan, _ = PanelExamen.objects.get_or_create(
                codigo=cod, defaults={"nombre": f"Gases {cod}", "activo": True}
            )
            pan.tipos_examen.add(*ionos.values(), *([] if cod == "PAN_IONO" else [ph, lact]))
            sol.paneles.add(pan)
        sol.tipos_examen.add(ph, *([lact] if con_lact else []), *(ionos[c] for c in iono))
        return sol

    def test_talon_eab_completo_ionograma_cloro_calcio_una_vez(self):
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        nombres = ("Ionograma plasmático", "Cloro", "Calcio iónico", "Ácido láctico / Lactato")
        for paneles in [("PAN_EAB_Q_ART",), ("PAN_EAB_ART", "PAN_EAB_VEN")]:
            with self.subTest(paneles=paneles):
                listado = _examenes_solicitud(
                    self._orden_eab(*paneles, iono=("NA", "K", "CL", "CA_ION"))
                )
                self.assertEqual([listado.count(n) for n in nombres], [1, 1, 1, 1])
                for n in ("Sodio", "Potasio", "pH gases"):
                    self.assertNotIn(n, listado)
        # Con PAN_IONO explícito se respeta su nombre y no se agrega otro.
        listado = _examenes_solicitud(
            self._orden_eab("PAN_EAB_VEN", "PAN_IONO", iono=("NA", "K", "CL", "CA_ION"))
        )
        self.assertEqual(listado.count("Gases PAN_IONO"), 1)
        self.assertNotIn("Ionograma plasmático", listado)
        self.assertEqual([listado.count("Cloro"), listado.count("Calcio iónico")], [1, 1])

    def test_talon_eab_incompleto_no_infiere_ionograma(self):
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        listado = _examenes_solicitud(self._orden_eab("PAN_EAB_ART", iono=("NA", "K")))
        self.assertEqual(listado, ["Gases PAN_EAB_ART", "Ácido láctico / Lactato"])
        # Sin EAB, el trío suelto se lista como siempre (sin ionograma inferido).
        listado = _examenes_solicitud(self._orden_eab(con_lact=False, iono=("NA", "K", "CL")))
        self.assertNotIn("Ionograma plasmático", listado)
        self.assertTrue({"Sodio", "Potasio", "Cloro"} <= set(listado))

    def test_talon_lact_con_cada_eab_una_vez(self):
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        casos = [
            ("PAN_EAB_ART",), ("PAN_EAB_VEN",), ("PAN_EAB_Q_ART",), ("PAN_EAB_Q_VEN",),
            ("PAN_EAB_ART", "PAN_EAB_VEN"),
        ]
        for paneles in casos:
            with self.subTest(paneles=paneles):
                listado = _examenes_solicitud(self._orden_eab(*paneles))
                self.assertEqual(listado.count("Ácido láctico / Lactato"), 1)
                for cod in paneles:
                    self.assertEqual(listado.count(f"Gases {cod}"), 1)
                self.assertNotIn("pH gases", listado)

    def test_talon_eab_sin_lact_en_la_orden_no_lo_inventa(self):
        from laboratorio.talon_pedido_pdf import _examenes_solicitud

        listado = _examenes_solicitud(self._orden_eab("PAN_EAB_ART", con_lact=False))
        self.assertEqual(listado, ["Gases PAN_EAB_ART"])

    def test_talon_pdf_eab_con_lact_200(self):
        sol = self._orden_eab("PAN_EAB_ART", "PAN_EAB_VEN", iono=("NA", "K", "CL", "CA_ION"))
        self.client.force_authenticate(self.lab)
        r = self.client.get(f"/api/lab/solicitudes/{sol.pk}/talon-pdf/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_talon_pdf_medico_403(self):
        self.client.force_authenticate(self.med)
        r = self.client.get(f"/api/lab/solicitudes/{self.sol.pk}/talon-pdf/")
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)


class TestTalonPedidoMicroApi(TestCase):
    def setUp(self):
        from laboratorio.models_microbiologia import (
            EstudioMicrobiologia,
            TipoCultivoMicrobiologia,
            TipoMuestraMicrobiologia,
        )

        suf = uuid.uuid4().hex[:6]
        self.client = APIClient()
        self.lab = User.objects.create_user(
            username=f"lab_mt_{suf}",
            email=f"lab-mt-{suf}@t.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.med = User.objects.create_user(
            username=f"med_mt_{suf}",
            email=f"med-mt-{suf}@t.com",
            password="x",
            rol="medico",
            is_staff=True,
        )
        self.paciente = Paciente.objects.create(
            dni=f"8{suf[:7]}", nombre="Luis", apellido="Sosa"
        )
        esp = Especialidad.objects.create(nombre=f"EspM {suf}")
        self.medico = Medico.objects.create(
            nombre="Eva", apellido="Ruiz", matricula=f"MM-{suf}", especialidad=esp
        )
        cultivo, _ = TipoCultivoMicrobiologia.objects.get_or_create(
            codigo="UROCULTIVO",
            defaults={"nombre": "Urocultivo", "activo": True},
        )
        if not cultivo.activo:
            cultivo.activo = True
            cultivo.save(update_fields=["activo"])
        tm, _ = TipoMuestraMicrobiologia.objects.get_or_create(
            codigo=f"ORINA_{suf}",
            defaults={"nombre": "Orina", "activo": True},
        )
        self.estudio = EstudioMicrobiologia.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            tipo_cultivo=cultivo,
            tipo_muestra_micro=tm,
            tipo_estudio=cultivo.codigo,
            estado="PENDIENTE",
        )

    def test_talon_micro_sin_mutar_etiquetas_ni_estado(self):
        self.assertIsNone(self.estudio.etiquetas_impresas_at)
        self.client.force_authenticate(self.lab)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(
                f"/api/lab/microbiologia/estudios/{self.estudio.pk}/talon-pdf/"
            )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.estudio.refresh_from_db()
        self.assertEqual(self.estudio.estado, "PENDIENTE")
        self.assertIsNone(self.estudio.etiquetas_impresas_at)
        self.assertTrue(
            AuditEvent.objects.filter(
                metadata__accion="talon_pedido_pdf_download",
                metadata__estudio_id=self.estudio.pk,
            ).exists()
        )

    def test_talon_micro_medico_403(self):
        self.client.force_authenticate(self.med)
        r = self.client.get(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/talon-pdf/"
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)
