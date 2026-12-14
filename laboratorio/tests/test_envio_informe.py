"""Tests envío de informes LIMS (email / WhatsApp)."""
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

import pytest
from django.core import mail
from django.utils import timezone
from django.test import override_settings
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from auditoria.models import AuditEvent
from laboratorio.informe_entrega_token import (
    asignar_token_entrega,
    crear_token_entrega_informe,
    verificar_token_entrega_informe,
)
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.services_envio_informe import (
    _enlace_whatsapp_web,
    _mensaje_whatsapp_con_enlace,
    enviar_informe_solicitud,
    resolver_base_url_publica,
    url_alcanzable_por_destinatario,
)
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()


@pytest.mark.django_db
class TestInformeEntregaToken:
    def test_token_roundtrip(self):
        tok = crear_token_entrega_informe(42)
        assert verificar_token_entrega_informe(tok) == 42

    def test_token_opaco_no_caduca_ni_rota_al_reutilizar(self):
        from datetime import timedelta

        from django.utils import timezone

        from laboratorio.informe_entrega_token import asignar_token_entrega

        paciente = Paciente.objects.create(
            dni="999000111", nombre="Tok", apellido="Perm"
        )
        sol = SolicitudExamen.objects.create(
            paciente=paciente,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="FINALIZADO",
        )
        tok = asignar_token_entrega(sol, renovar=True)
        sol.informe_entrega_token_expira = timezone.now() - timedelta(days=30)
        sol.save(update_fields=["informe_entrega_token", "informe_entrega_token_expira"])

        assert verificar_token_entrega_informe(tok) == sol.pk

        tok2 = asignar_token_entrega(sol, renovar=False)
        assert tok2 == tok
        assert sol.informe_entrega_token_expira is None


class TestResolverBaseUrlPublica:
    def test_settings_precede_request_host(self, settings, monkeypatch):
        settings.PUBLIC_API_BASE_URL = "https://emr.example.com"
        monkeypatch.setenv("PUBLIC_API_BASE_URL", "http://env-should-not-win")
        assert (
            resolver_base_url_publica(public_base_url="http://localhost:8000")
            == "https://emr.example.com"
        )

    def test_sin_settings_usa_argumento(self, settings, monkeypatch):
        settings.PUBLIC_API_BASE_URL = ""
        monkeypatch.delenv("PUBLIC_API_BASE_URL", raising=False)
        assert (
            resolver_base_url_publica(public_base_url="http://localhost:8000")
            == "http://localhost:8000"
        )

    def test_quita_barra_final(self, settings, monkeypatch):
        settings.PUBLIC_API_BASE_URL = "https://emr.example.com/"
        monkeypatch.delenv("PUBLIC_API_BASE_URL", raising=False)
        assert (
            resolver_base_url_publica(public_base_url="http://interno")
            == "https://emr.example.com"
        )


class TestMensajeWhatsappEnlace:
    def test_url_en_linea_propia_sin_query(self):
        from urllib.parse import parse_qs, urlparse

        url = "https://emr.example.com/api/lab/solicitudes/informe-entrega/abcTOKEN/"
        msg = _mensaje_whatsapp_con_enlace("Hola, resultados listos.", url, "fallback")
        assert msg.endswith(url)
        assert "?t=" not in msg
        encoded = _enlace_whatsapp_web("5491112345678", msg)
        text = parse_qs(urlparse(encoded).query)["text"][0]
        assert text.endswith(url)
        assert f"\n\n{url}" in text


class TestUrlAlcanzableDestinatario:
    def test_localhost_no_es_alcanzable(self):
        assert url_alcanzable_por_destinatario("http://localhost:8000/api/x") is None
        assert url_alcanzable_por_destinatario("http://127.0.0.1:8000/api/x") is None

    def test_host_publico_si(self):
        url = "https://emr.icpueblodeluis.com.ar:8080/api/lab/solicitudes/informe-entrega/abc/"
        assert url_alcanzable_por_destinatario(url) == url


@pytest.mark.django_db
class TestEnvioInformeAPI(APITestCase):
    def setUp(self):
        suf = "ENV"
        self.user_lab = User.objects.create_user(
            username="lab_env",
            email="lab-env@test.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.tipo_muestra = TipoMuestra.objects.create(
            codigo=f"SNG{suf}", nombre="Sangre", activo=True
        )
        self.tipo_examen = TipoExamen.objects.create(
            codigo=f"GLU{suf}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tipo_muestra,
            precio=1,
            activo=True,
        )
        self.paciente = Paciente.objects.create(
            dni="99887766",
            nombre="Ana",
            apellido="Env",
            email="paciente.env@test.com",
            telefono="01155556666",
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Dr", apellido="E", matricula=f"M{suf}", especialidad=esp
        )
        self.client.force_authenticate(user=self.user_lab)

    def _sol_finalizada(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        res = ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=self.tipo_examen, valor_obtenido="100"
        )
        sol.estado = "FINALIZADO"
        sol.save(update_fields=["estado"])
        return sol

    def _sol_parcial(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=self.tipo_examen, valor_obtenido="100"
        )
        sol.estado = "INFORMADO_PARCIAL"
        sol.save(update_fields=["estado"])
        return sol

    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_enviar_email_adjunta_pdf(self, mock_send):
        sol = self._sol_finalizada()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {"email": True, "whatsapp": False},
            format="json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(r.json()["envio"]["email_enviado"])
        self.assertTrue(r.json()["envio"]["email_adjunto_pdf"])
        mock_send.assert_called_once()

    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_enviar_email_informe_parcial(self, mock_send):
        sol = self._sol_parcial()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {"email": True, "whatsapp": False},
            format="json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertTrue(r.json()["envio"]["email_enviado"])
        self.assertTrue(r.json()["envio"]["email_adjunto_pdf"])
        mock_send.assert_called_once()

    @override_settings(
        PUBLIC_API_BASE_URL="https://lab.example.com",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    )
    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp")
    def test_parcial_pdf_sin_enlace_para_ambos_destinatarios(self, twilio):
        self.medico.user = User.objects.create_user(
            username="med_parcial", email="med-parcial@example.com", rol="medico",
            telefono="01166667777",
        )
        self.medico.save(update_fields=["user"])
        sol = self._sol_parcial()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/enviar-informe/",
                {"email": True, "whatsapp": True, "email_medico": True,
                 "whatsapp_medico": True, "estado_esperado": "INFORMADO_PARCIAL"},
                format="json",
            )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["tipo_ultimo_informe_enviado"], "PARCIAL")
        envio = r.data["envio"]
        self.assertIsNone(envio["informe_enlace_descarga"])
        self.assertFalse(envio["whatsapp_enviado"])
        self.assertFalse(envio["whatsapp_pdf_adjunto"])
        twilio.assert_not_called()
        self.assertEqual(len(mail.outbox), 2)
        for msg in mail.outbox:
            self.assertIn("INFORME PARCIAL", msg.body)
            self.assertNotIn("https://", msg.body)
            self.assertEqual(len(msg.attachments), 1)
            self.assertTrue(msg.attachments[0][1].startswith(b"%PDF"))
        self.assertEqual({e["rol"] for e in envio["whatsapp_enlaces"]}, {"paciente", "medico"})
        for item in envio["whatsapp_enlaces"]:
            texto = unquote(item["enlace"].split("?text=")[1])
            self.assertIn("INFORME PARCIAL", texto)
            self.assertNotIn("http", texto)
        sol.refresh_from_db()
        self.assertIsNone(sol.informe_entrega_token)
        self.assertFalse(sol.informe_enviado_whatsapp)
        self.assertTrue(sol.informe_enviado_email)
        evento = AuditEvent.objects.get(entity_id=str(sol.pk), metadata__accion="enviar_informe")
        self.assertEqual(evento.metadata["tipo_informe"], "PARCIAL")
        self.assertNotIn("email_destinos", evento.metadata)
        self.assertNotIn("@", str(evento.metadata))
        # La validación posterior no convierte el envío en definitivo.
        sol.estado = "FINALIZADO"
        sol.save(update_fields=["estado"])
        detalle = self.client.get(f"/api/lab/solicitudes/{sol.pk}/")
        self.assertEqual(detalle.data["tipo_ultimo_informe_enviado"], "PARCIAL")

    @override_settings(PUBLIC_API_BASE_URL="https://lab.example.com")
    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp")
    def test_whatsapp_parcial_manual_preserva_enlace_historico_sin_compartirlo(self, twilio):
        sol = self._sol_parcial()
        previo = asignar_token_entrega(sol)
        expira = timezone.now()
        sol.informe_entrega_token_expira = expira
        sol.save(update_fields=["informe_entrega_token", "informe_entrega_token_expira"])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/enviar-informe/", {"whatsapp": True}, format="json",
            )
        self.assertEqual(r.status_code, 200)
        twilio.assert_not_called()
        self.assertIsNone(r.data["envio"]["informe_enlace_descarga"])
        self.assertNotIn(previo, str(r.data))
        self.assertNotIn("informe-entrega", str(r.data))
        self.assertIsNone(r.data["tipo_ultimo_informe_enviado"])
        sol.refresh_from_db()
        self.assertIsNone(sol.fecha_informe_enviado)
        self.assertFalse(sol.informe_enviado_whatsapp)
        self.assertEqual(sol.informe_entrega_token, previo)
        self.assertEqual(sol.informe_entrega_token_expira, expira)
        self.assertTrue(AuditEvent.objects.filter(
            entity_id=str(sol.pk), metadata__accion="preparar_whatsapp_informe",
            metadata__tipo_informe="PARCIAL",
        ).exists())
        self.assertEqual(self.client.get(f"/api/lab/solicitudes/informe-entrega/{previo}/").status_code, 404)

    @override_settings(PUBLIC_API_BASE_URL="https://lab.example.com")
    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp", return_value=(False, None))
    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_definitivo_reutiliza_link_permanente_y_distingue_envio(self, correo, twilio):
        from datetime import timedelta

        sol = self._sol_finalizada()
        sol.fecha_informe_enviado = timezone.now() - timedelta(days=7)
        sol.save(update_fields=["fecha_informe_enviado"])
        ruta = f"/api/lab/solicitudes/{sol.pk}/"
        self.assertIsNone(self.client.get(ruta).data["tipo_ultimo_informe_enviado"])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(ruta + "enviar-informe/", {"email": True}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["tipo_ultimo_informe_enviado"], "DEFINITIVO")
        url = r.data["envio"]["informe_enlace_descarga"]
        sol.refresh_from_db()
        self.assertIn(sol.informe_entrega_token, url)
        self.assertIsNone(sol.informe_entrega_token_expira)
        with self.captureOnCommitCallbacks(execute=True):
            segundo = self.client.post(ruta + "enviar-informe/", {"whatsapp": True}, format="json")
        self.assertEqual(segundo.data["envio"]["informe_enlace_descarga"], url)
        self.assertIn(url, unquote(segundo.data["envio"]["whatsapp_enlace"]))
        self.assertEqual(self.client.get(ruta).data["tipo_ultimo_informe_enviado"], "DEFINITIVO")
        self.client.force_authenticate(user=None)
        futuro = timezone.now() + timedelta(days=3650)
        with patch("django.utils.timezone.now", return_value=futuro):
            r = self.client.get(f"/api/lab/solicitudes/informe-entrega/{sol.informe_entrega_token}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")

    @patch("laboratorio.views.enviar_informe_solicitud")
    def test_permiso_de_objeto_antes_de_emitir(self, enviar):
        sol = self._sol_parcial()
        secretaria = User.objects.create_user(username="sec_parcial", rol="secretaria")
        self.client.force_authenticate(user=secretaria)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/enviar-informe/",
            {"email": True, "whatsapp": True}, format="json",
        )
        self.assertEqual(r.status_code, 403)
        enviar.assert_not_called()

    @patch("laboratorio.views.enviar_informe_solicitud")
    def test_estado_esperado_impide_cambiar_de_informe_entre_pasos(self, enviar):
        sol = self._sol_finalizada()
        ruta = f"/api/lab/solicitudes/{sol.pk}/"
        r = self.client.post(ruta + "enviar-informe/", {
            "whatsapp": True, "estado_esperado": "INFORMADO_PARCIAL",
        }, format="json")
        self.assertEqual(r.status_code, 409)
        enviar.assert_not_called()
        self.assertEqual(self.client.get(
            ruta + "informe-pdf/?estado_esperado=INFORMADO_PARCIAL"
        ).status_code, 409)
        self.assertEqual(self.client.get(
            ruta + "informe-pdf/?estado_esperado=FINALIZADO"
        ).status_code, 200)

    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=0)
    def test_correo_sin_aceptacion_no_marca_envio(self, correo):
        sol = self._sol_parcial()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/enviar-informe/", {"email": True}, format="json",
        )
        self.assertEqual(r.status_code, 400)
        correo.assert_called_once()
        sol.refresh_from_db()
        self.assertIsNone(sol.fecha_informe_enviado)
        self.assertFalse(sol.informe_enviado_email)

    @patch("laboratorio.views.enviar_informe_solicitud")
    def test_filtro_de_orden_excluida_no_envia(self, enviar):
        sol = self._sol_parcial()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/enviar-informe/?fecha_muestra=2000-01-01",
            {"email": True}, format="json",
        )
        self.assertEqual(r.status_code, 404)
        enviar.assert_not_called()

    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_enviar_email_medico_solicitante(self, mock_send):
        user_med = User.objects.create_user(
            username="med_env",
            email="medico.env@test.com",
            password="x",
            rol="medico",
            telefono="01144445555",
        )
        self.medico.user = user_med
        self.medico.save(update_fields=["user"])
        sol = self._sol_finalizada()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {
                "email": False,
                "whatsapp": False,
                "email_medico": True,
                "whatsapp_medico": False,
            },
            format="json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        envio = r.json()["envio"]
        self.assertTrue(envio["email_enviado"])
        self.assertIn("medico.env@test.com", envio["email_destino"])
        self.assertEqual(envio["email_destinos"], ["medico.env@test.com"])
        mock_send.assert_called_once()

    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp")
    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_enviar_paciente_y_medico(self, mock_send, mock_wa):
        mock_wa.return_value = (True, None)
        user_med = User.objects.create_user(
            username="med_env2",
            email="medico2.env@test.com",
            password="x",
            rol="medico",
            telefono="01166667777",
        )
        self.medico.user = user_med
        self.medico.save(update_fields=["user"])
        sol = self._sol_finalizada()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {
                "email": True,
                "whatsapp": False,
                "email_medico": True,
                "whatsapp_medico": True,
            },
            format="json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        envio = r.json()["envio"]
        self.assertTrue(envio["email_enviado"])
        self.assertEqual(len(envio["email_destinos"]), 2)
        self.assertTrue(envio["whatsapp_enviado"])
        roles = {e["rol"] for e in envio["whatsapp_enlaces"]}
        self.assertIn("medico", roles)
        self.assertEqual(mock_send.call_count, 2)
        self.assertEqual(mock_wa.call_count, 1)

    @override_settings(PUBLIC_API_BASE_URL="https://emr.example.com")
    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp")
    def test_enviar_whatsapp_incluye_url_pdf(self, mock_wa):
        sol = self._sol_finalizada()
        mock_wa.return_value = (True, None)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {"email": False, "whatsapp": True},
            format="json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        envio = r.json()["envio"]
        self.assertTrue(envio["whatsapp_enviado"])
        self.assertIn("informe-entrega", envio["informe_enlace_descarga"])
        mock_wa.assert_called_once()
        media_url = mock_wa.call_args.kwargs.get("media_url") or mock_wa.call_args[1].get("media_url")
        assert media_url and "informe-entrega" in media_url

    def test_informe_entrega_publico_con_token(self):
        sol = self._sol_finalizada()
        from auditoria.models import AuditEvent
        from laboratorio.informe_entrega_token import asignar_token_entrega

        tok = asignar_token_entrega(sol, renovar=True)
        sol.save(update_fields=["informe_entrega_token", "informe_entrega_token_expira"])
        self.client.force_authenticate(user=None)
        # log_event usa on_commit; en TestCase hay que ejecutar callbacks.
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(f"/api/lab/solicitudes/informe-entrega/?t={tok}")
            self.assertEqual(r.status_code, status.HTTP_200_OK)
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertIn(b"%PDF", r.content[:10])
            r2 = self.client.get(f"/api/lab/solicitudes/informe-entrega/{tok}/")
            self.assertEqual(r2.status_code, status.HTTP_200_OK)
            self.assertIn(b"%PDF", r2.content[:10])
            # A07: el enlace es la credencial → sin caché compartida ni Referer.
            for resp in (r, r2):
                self.assertIn("no-store", resp["Cache-Control"])
                self.assertEqual(resp["Referrer-Policy"], "no-referrer")
        eventos = [
            e
            for e in AuditEvent.objects.filter(
                module="laboratorio",
                action="UPDATE",
                entity_id=str(sol.pk),
            )
            if (e.metadata or {}).get("accion") == "lims_informe_entrega_publico"
        ]
        self.assertGreaterEqual(len(eventos), 2)

    @patch("laboratorio.services_envio_informe.EmailMessage.send", return_value=1)
    def test_secretaria_envia_informe_finalizado(self, mock_send):
        for rol, uname in (
            ("secretaria_lab", "sec_env_lab"),
            ("secretaria", "sec_env_inst"),
        ):
            mock_send.reset_mock()
            sec = User.objects.create_user(
                username=uname,
                email=f"{uname}@test.com",
                password="x",
                rol=rol,
            )
            sol = self._sol_finalizada()
            self.client.force_authenticate(user=sec)
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
                {"email": True, "whatsapp": False},
                format="json",
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(r.status_code, status.HTTP_200_OK, f"{rol}: {r.data}")
            self.assertTrue(r.json()["envio"]["email_enviado"], rol)
            mock_send.assert_called_once()

    def test_secretaria_no_envia_si_no_finalizado(self):
        sec = User.objects.create_user(
            username="sec_env2",
            email="sec.env2@test.com",
            password="x",
            rol="secretaria_lab",
        )
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        self.client.force_authenticate(user=sec)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {"email": True, "whatsapp": False},
            format="json",
        )
        self.assertIn(
            r.status_code,
            (status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN),
        )

    def test_enfermeria_no_envia_informe(self):
        enf = User.objects.create_user(
            username="enf_env",
            email="enf.env@test.com",
            password="x",
            rol="enfermeria",
        )
        sol = self._sol_finalizada()
        self.client.force_authenticate(user=enf)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.id}/enviar-informe/",
            {"email": True, "whatsapp": False},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)


@pytest.mark.django_db
class TestEnvioInformeServicio:
    @patch("laboratorio.services_envio_informe._intentar_twilio_whatsapp")
    @patch("laboratorio.services_envio_informe.EmailMessage.send")
    def test_whatsapp_recibe_media_url(self, mock_mail, mock_wa):
        mock_wa.return_value = (True, None)
        user = User.objects.create_user(username="u", password="x", rol="laboratorio")
        tm = TipoMuestra.objects.create(codigo="T1", nombre="S", activo=True)
        te = TipoExamen.objects.create(
            codigo="E1", nombre="E", tipo_muestra_requerida=tm, precio=1, activo=True
        )
        p = Paciente.objects.create(
            dni="111", nombre="P", apellido="X", telefono="5491111222233", email="a@b.com"
        )
        sol = SolicitudExamen.objects.create(
            paciente=p, origen_solicitud="AMBULATORIO_CEHTA", estado="EN_PROCESO"
        )
        sol.tipos_examen.add(te)
        ResultadoExamen.objects.create(solicitud=sol, tipo_examen=te, valor_obtenido="1")
        sol.estado = "FINALIZADO"
        sol.save(update_fields=["estado"])
        res = enviar_informe_solicitud(
            sol,
            enviar_email=False,
            enviar_whatsapp=True,
            actor=user,
            view="test",
            public_base_url="https://api.clinica.test",
        )
        assert res.whatsapp_enviado
        assert res.informe_enlace_descarga
        mock_wa.assert_called_once()
        media_url = mock_wa.call_args.kwargs.get("media_url")
        assert media_url and "informe-entrega" in media_url
        sol.refresh_from_db()
        assert sol.informe_entrega_token
        assert f"informe-entrega/{sol.informe_entrega_token}" in media_url
        assert "?t=" not in media_url
        body = mock_wa.call_args.kwargs.get("mensaje") or mock_wa.call_args[0][1]
        assert body.endswith(media_url)
        assert "\n\n" in body
