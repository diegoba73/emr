"""Remediación LIMS: pedido atómico, anti-dup material+fecha, permisos, idempotencia."""
from __future__ import annotations

import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from laboratorio.models import PanelExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_microbiologia import (
    EstudioMicrobiologia,
    TipoCultivoMicrobiologia,
    TipoMuestraMicrobiologia,
)
from pacientes.models import Paciente

User = get_user_model()


class TestPedidosCompletosRemediacion(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:6]
        self.client = APIClient()
        self.lab = User.objects.create_user(
            username=f"lab_pc_{suf}", password="x", rol="laboratorio", is_staff=True
        )
        self.medico = User.objects.create_user(
            username=f"med_pc_{suf}", password="x", rol="medico"
        )
        self.pac = Paciente.objects.create(
            dni=f"8{suf[:7]}", nombre="Pedro", apellido="Completo"
        )
        self.tm_suero, _ = TipoMuestra.objects.get_or_create(
            codigo="SUERO", defaults={"nombre": "Suero", "activo": True}
        )
        self.tm_orina, _ = TipoMuestra.objects.get_or_create(
            codigo="ORINA", defaults={"nombre": "Orina", "activo": True}
        )
        # Códigos canónicos allowlistados en guardia (no random): panel mixto
        # sangre+orina se valida por componentes, no por código de panel.
        self.glu, _ = TipoExamen.objects.get_or_create(
            codigo="GLU",
            defaults={
                "nombre": "Glucemia",
                "tipo_muestra_requerida": self.tm_suero,
                "tipo_resultado": "NUMERICO",
                "activo": True,
            },
        )
        if self.glu.tipo_muestra_requerida_id != self.tm_suero.id:
            self.glu.tipo_muestra_requerida = self.tm_suero
            self.glu.save(update_fields=["tipo_muestra_requerida"])
        self.crea = TipoExamen.objects.create(
            codigo=f"C{suf}",
            nombre="Crea PC",
            tipo_muestra_requerida=self.tm_suero,
            tipo_resultado="NUMERICO",
            activo=True,
        )
        self.orina_ex, _ = TipoExamen.objects.get_or_create(
            codigo="ORI_GLU",
            defaults={
                "nombre": "Glucosa (orina)",
                "tipo_muestra_requerida": self.tm_orina,
                "tipo_resultado": "CUALITATIVO",
                "activo": True,
            },
        )
        if self.orina_ex.tipo_muestra_requerida_id != self.tm_orina.id:
            self.orina_ex.tipo_muestra_requerida = self.tm_orina
            self.orina_ex.save(update_fields=["tipo_muestra_requerida"])
        # Orina fuera del allowlist de guardia (ORI_GLU sí está permitida).
        self.orina_no_guardia = TipoExamen.objects.create(
            codigo=f"ORIP{suf}",
            nombre="Proteinuria (test)",
            tipo_muestra_requerida=self.tm_orina,
            tipo_resultado="NUMERICO",
            activo=True,
        )
        self.panel_mixto = PanelExamen.objects.create(
            codigo=f"PM{suf}", nombre="Panel mixto PC", activo=True
        )
        self.panel_mixto.tipos_examen.add(self.glu, self.orina_ex)
        self.hoy = timezone.localdate()
        self.manana = self.hoy + timedelta(days=1)
        self.cultivo, _ = TipoCultivoMicrobiologia.objects.get_or_create(
            codigo="HEMOCULTIVO",
            defaults={"nombre": "Hemocultivo", "activo": True},
        )
        self.muestra_micro, _ = TipoMuestraMicrobiologia.objects.get_or_create(
            codigo="SANGRE",
            defaults={"nombre": "Sangre", "activo": True},
        )

    def test_medico_create_granular_403(self):
        self.client.force_authenticate(self.medico)
        r = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "material_pedido": "SANGRE",
                "examenes_ids": [self.glu.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

    def test_medico_pedido_completo_atomico(self):
        self.client.force_authenticate(self.medico)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    },
                    {
                        "material_pedido": "ORINA",
                        "examenes_ids": [self.orina_ex.pk],
                        "paneles_ids": [],
                    },
                ],
                "estudios_micro": [
                    {
                        "material_pedido": "SANGRE",
                        "tipo_cultivo_id": self.cultivo.pk,
                        "tipo_muestra_micro_id": self.muestra_micro.pk,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        # Ambulatorio (origen inferido): sangre+orina → 1 orden unificada.
        self.assertEqual(len(r.data["solicitudes_ids"]), 1)
        self.assertEqual(len(r.data["estudios_micro_ids"]), 1)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.material_pedido, "")
        tipos = set(sol.resultados.values_list("tipo_examen_id", flat=True))
        self.assertEqual(tipos, {self.glu.pk, self.orina_ex.pk})
        self.assertEqual(EstudioMicrobiologia.objects.filter(paciente=self.pac).count(), 1)

    def test_panel_mixto_repartido_sin_expansion_total(self):
        """Guardia: panel multi-material sigue repartido en N órdenes."""
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "GUARDIA",
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [],
                        "paneles_ids": [self.panel_mixto.pk],
                    },
                    {
                        "material_pedido": "ORINA",
                        "examenes_ids": [],
                        "paneles_ids": [self.panel_mixto.pk],
                    },
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol_s = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        sol_o = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][1])
        if sol_s.material_pedido != "SANGRE":
            sol_s, sol_o = sol_o, sol_s
        tipos_s = set(sol_s.resultados.values_list("tipo_examen_id", flat=True))
        tipos_o = set(sol_o.resultados.values_list("tipo_examen_id", flat=True))
        self.assertEqual(tipos_s, {self.glu.pk})
        self.assertEqual(tipos_o, {self.orina_ex.pk})
        self.assertTrue(sol_s.paneles.filter(pk=self.panel_mixto.pk).exists())
        self.assertTrue(sol_o.paneles.filter(pk=self.panel_mixto.pk).exists())

    def test_ambulatorio_unifica_sangre_orina_mf(self):
        tm_fecal, _ = TipoMuestra.objects.get_or_create(
            codigo="MATERIA_FECAL", defaults={"nombre": "Materia fecal", "activo": True}
        )
        soh = TipoExamen.objects.create(
            codigo=f"SOH{self.pac.dni[-4:]}",
            nombre="Sangre oculta",
            tipo_muestra_requerida=tm_fecal,
            tipo_resultado="CUALITATIVO",
            activo=True,
        )
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "AMBULATORIO_CEHTA",
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {"material_pedido": "SANGRE", "examenes_ids": [self.glu.pk]},
                    {"material_pedido": "ORINA", "examenes_ids": [self.orina_ex.pk]},
                    {"material_pedido": "MATERIA_FECAL", "examenes_ids": [soh.pk]},
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        self.assertEqual(len(r.data["solicitudes_ids"]), 1)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.material_pedido, "")
        self.assertEqual(
            set(sol.resultados.values_list("tipo_examen_id", flat=True)),
            {self.glu.pk, self.orina_ex.pk, soh.pk},
        )

    def test_guardia_pedido_completo_rechaza_orina(self):
        """Catálogo de guardia: orina fuera del allowlist se rechaza (ORI_GLU sí está permitida)."""
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "GUARDIA",
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {"material_pedido": "SANGRE", "examenes_ids": [self.glu.pk]},
                    {"material_pedido": "ORINA", "examenes_ids": [self.orina_no_guardia.pk]},
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST, r.data)
        detail = str(r.data.get("detail") or r.data)
        self.assertIn("guardia", detail.lower())

    def test_internacion_no_unifica_sangre_orina(self):
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "INTERNACION_UCO",
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {"material_pedido": "SANGRE", "examenes_ids": [self.glu.pk]},
                    {"material_pedido": "ORINA", "examenes_ids": [self.orina_ex.pk]},
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        self.assertEqual(len(r.data["solicitudes_ids"]), 2)
        mats = {
            SolicitudExamen.objects.get(pk=i).material_pedido
            for i in r.data["solicitudes_ids"]
        }
        self.assertEqual(mats, {"SANGRE", "ORINA"})

    def test_agregar_orina_a_orden_sangre_ambulatoria(self):
        self.client.force_authenticate(self.lab)
        r1 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "AMBULATORIO_ICPL",
                "material_pedido": "SANGRE",
                "examenes_ids": [self.glu.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        sol_id = r1.data["id"]
        r2 = self.client.post(
            f"/api/lab/solicitudes/{sol_id}/agregar-examenes/",
            {"examenes_ids": [self.orina_ex.pk]},
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_200_OK, r2.data)
        sol = SolicitudExamen.objects.get(pk=sol_id)
        self.assertEqual(sol.material_pedido, "")
        self.assertEqual(
            set(sol.resultados.values_list("tipo_examen_id", flat=True)),
            {self.glu.pk, self.orina_ex.pk},
        )

    def test_agregar_orina_a_orden_sangre_guardia_bloqueado_por_catalogo(self):
        """Guardia: orina fuera del allowlist se rechaza al agregar (aunque el material se pueda mezclar)."""
        self.client.force_authenticate(self.lab)
        glu_canon, _ = TipoExamen.objects.get_or_create(
            codigo="GLU",
            defaults={
                "nombre": "Glucemia",
                "tipo_muestra_requerida": self.tm_suero,
                "tipo_resultado": "NUMERICO",
                "activo": True,
            },
        )
        r1 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "GUARDIA",
                "material_pedido": "SANGRE",
                "examenes_ids": [glu_canon.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        sol_id = r1.data["id"]
        r2 = self.client.post(
            f"/api/lab/solicitudes/{sol_id}/agregar-examenes/",
            {"examenes_ids": [self.orina_no_guardia.pk]},
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_400_BAD_REQUEST, r2.data)
        detail = str(r2.data.get("detail") or r2.data)
        self.assertIn("guardia", detail.lower())

    def test_agregar_orina_bloquea_si_ya_hay_orden_orina_activa(self):
        self.client.force_authenticate(self.lab)
        r_sangre = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "AMBULATORIO_CEHTA",
                "material_pedido": "SANGRE",
                "examenes_ids": [self.glu.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r_sangre.status_code, status.HTTP_201_CREATED, r_sangre.data)
        r_orina = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "origen_solicitud": "AMBULATORIO_CEHTA",
                "material_pedido": "ORINA",
                "examenes_ids": [self.orina_ex.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r_orina.status_code, status.HTTP_201_CREATED, r_orina.data)
        r_add = self.client.post(
            f"/api/lab/solicitudes/{r_sangre.data['id']}/agregar-examenes/",
            {"examenes_ids": [self.orina_ex.pk]},
            format="json",
        )
        self.assertEqual(r_add.status_code, status.HTTP_400_BAD_REQUEST)

    def test_anti_dup_sangre_hoy_bloquea_segunda(self):
        self.client.force_authenticate(self.lab)
        r1 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "material_pedido": "SANGRE",
                "examenes_ids": [self.glu.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        r2 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "material_pedido": "SANGRE",
                "examenes_ids": [self.crea.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_400_BAD_REQUEST)
        # Mañana OK
        r3 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "material_pedido": "SANGRE",
                "examenes_ids": [self.crea.pk],
                "fecha_programada_toma": self.manana.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r3.status_code, status.HTTP_201_CREATED, r3.data)
        # Orina hoy OK
        r4 = self.client.post(
            "/api/lab/solicitudes/",
            {
                "paciente_id": self.pac.pk,
                "material_pedido": "ORINA",
                "examenes_ids": [self.orina_ex.pk],
                "fecha_programada_toma": self.hoy.isoformat(),
            },
            format="json",
        )
        self.assertEqual(r4.status_code, status.HTTP_201_CREATED, r4.data)

    def test_idempotencia_misma_clave_mismo_payload(self):
        self.client.force_authenticate(self.medico)
        body = {
            "paciente_id": self.pac.pk,
            "fecha_programada_toma": self.hoy.isoformat(),
            "solicitudes_lab": [
                {
                    "material_pedido": "SANGRE",
                    "examenes_ids": [self.glu.pk],
                    "paneles_ids": [],
                }
            ],
        }
        key = f"idem-{uuid.uuid4().hex}"
        r1 = self.client.post(
            "/api/lab/pedidos-completos/",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        ids1 = r1.data["solicitudes_ids"]
        r2 = self.client.post(
            "/api/lab/pedidos-completos/",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        self.assertEqual(r2.data["solicitudes_ids"], ids1)
        self.assertEqual(SolicitudExamen.objects.filter(paciente=self.pac).count(), 1)

    def test_idempotencia_misma_clave_otro_payload_409(self):
        self.client.force_authenticate(self.medico)
        key = f"idem-{uuid.uuid4().hex}"
        body1 = {
            "paciente_id": self.pac.pk,
            "fecha_programada_toma": self.hoy.isoformat(),
            "solicitudes_lab": [
                {
                    "material_pedido": "SANGRE",
                    "examenes_ids": [self.glu.pk],
                    "paneles_ids": [],
                }
            ],
        }
        body2 = {
            "paciente_id": self.pac.pk,
            "fecha_programada_toma": self.hoy.isoformat(),
            "solicitudes_lab": [
                {
                    "material_pedido": "ORINA",
                    "examenes_ids": [self.orina_ex.pk],
                    "paneles_ids": [],
                }
            ],
        }
        r1 = self.client.post(
            "/api/lab/pedidos-completos/",
            body1,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        r2 = self.client.post(
            "/api/lab/pedidos-completos/",
            body2,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(r2.status_code, status.HTTP_409_CONFLICT)

    def test_clearance_orina_incluye_creatininemia(self):
        """PAN_CLEAR en orden ORINA trae CREATI (suero) para calcular e informar."""
        from io import StringIO

        from django.core.management import call_command

        call_command("seed_catalogo_solicitud_papel", stdout=StringIO())
        panel = PanelExamen.objects.get(codigo="PAN_CLEAR")
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "ORINA",
                        "examenes_ids": [],
                        "paneles_ids": [panel.pk],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.material_pedido, "ORINA")
        codigos = set(
            sol.resultados.values_list("tipo_examen__codigo", flat=True)
        )
        self.assertTrue(
            {"CREATI", "CREA_U", "DIUR", "CLEAR_CREA"} <= codigos,
            codigos,
        )

    def test_clinica_y_micro_mismo_material_coexisten(self):
        self.client.force_authenticate(self.medico)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    }
                ],
                "estudios_micro": [
                    {
                        "material_pedido": "SANGRE",
                        "tipo_cultivo_id": self.cultivo.pk,
                        "tipo_muestra_micro_id": self.muestra_micro.pk,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        self.assertEqual(len(r.data["solicitudes_ids"]), 1)
        self.assertEqual(len(r.data["estudios_micro_ids"]), 1)

    def test_medico_merge_mismo_material_pendiente_sin_etiqueta(self):
        """Misma muestra + PENDIENTE sin etiquetas → agrega a la orden existente."""
        self.client.force_authenticate(self.medico)
        r1 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        sol_id = r1.data["solicitudes_ids"][0]
        r2 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.crea.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        self.assertEqual(r2.data["solicitudes_ids"], [sol_id])
        self.assertEqual(SolicitudExamen.objects.filter(paciente=self.pac).count(), 1)
        sol = SolicitudExamen.objects.get(pk=sol_id)
        tipos = set(sol.resultados.values_list("tipo_examen_id", flat=True))
        self.assertEqual(tipos, {self.glu.pk, self.crea.pk})

    def test_medico_otro_material_crea_orden_nueva(self):
        self.client.force_authenticate(self.medico)
        r1 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        r2 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "ORINA",
                        "examenes_ids": [self.orina_ex.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        self.assertEqual(SolicitudExamen.objects.filter(paciente=self.pac).count(), 2)

    def test_medico_bloquea_si_orden_ya_tiene_etiquetas(self):
        from laboratorio.models import Muestra

        self.client.force_authenticate(self.medico)
        r1 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        sol = SolicitudExamen.objects.get(pk=r1.data["solicitudes_ids"][0])
        Muestra.objects.create(
            solicitud=sol,
            paciente=self.pac,
            tipo_muestra=self.tm_suero,
            estado="PENDIENTE_TOMA",
        )
        r2 = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.crea.pk],
                        "paneles_ids": [],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(SolicitudExamen.objects.filter(paciente=self.pac).count(), 1)

    def test_pedido_completo_afiliacion_id_normaliza_fk_os_con_micro(self):
        """afiliacion_id → FK ObraSocial debe normalizarse a str (no .strip() sobre modelo)."""
        from pacientes.afiliaciones import upsert_afiliacion
        from pacientes.obras_sociales import ensure_seed_obras_sociales

        ensure_seed_obras_sociales()
        afil = upsert_afiliacion(
            self.pac, obra_social="OSDE", numero_afiliado="AF-PC-1", marcar_principal=True
        )
        self.assertIsNotNone(afil)
        self.client.force_authenticate(self.lab)
        r = self.client.post(
            "/api/lab/pedidos-completos/",
            {
                "paciente_id": self.pac.pk,
                "fecha_programada_toma": self.hoy.isoformat(),
                "afiliacion_id": afil.pk,
                "solicitudes_lab": [
                    {
                        "material_pedido": "SANGRE",
                        "examenes_ids": [self.glu.pk],
                        "paneles_ids": [],
                    }
                ],
                "estudios_micro": [
                    {
                        "material_pedido": "SANGRE",
                        "tipo_cultivo_id": self.cultivo.pk,
                        "tipo_muestra_micro_id": self.muestra_micro.pk,
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        sol = SolicitudExamen.objects.get(pk=r.data["solicitudes_ids"][0])
        self.assertEqual(sol.obra_social_orden, "OSDE")
        self.assertEqual(sol.afiliado_orden, "AF-PC-1")
        est = EstudioMicrobiologia.objects.get(pk=r.data["estudios_micro_ids"][0])
        self.assertEqual(est.obra_social_orden, "OSDE")
        self.assertEqual(est.afiliado_orden, "AF-PC-1")
