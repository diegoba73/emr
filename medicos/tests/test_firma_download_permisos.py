"""Permisos de descarga de firma: URL autenticada no alcanza frente a roles indebidos."""
from __future__ import annotations

import uuid
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework import status
from rest_framework.test import APIClient

from medicos.models import Medico
from pacientes.models import Paciente

User = get_user_model()


def _png_bytes(size=(80, 30)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, (10, 10, 10)).save(buf, format="PNG")
    return buf.getvalue()


class TestFirmaDownloadPermisos(TestCase):
    def setUp(self):
        self.suf = uuid.uuid4().hex[:8]
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username=f"adm_fd_{self.suf}",
            password="x",
            rol="admin",
            is_staff=True,
        )
        self.medico = Medico.objects.create(
            nombre="Ana",
            apellido="Firma",
            matricula=f"FD-{self.suf}",
            sedes=["ICPL"],
        )
        self.client.force_authenticate(user=self.admin)
        uploaded = SimpleUploadedFile(
            f"firma_{self.suf}.png",
            _png_bytes(),
            content_type="image/png",
        )
        up = self.client.post(
            f"/api/medicos/{self.medico.pk}/firma/",
            {"firma": uploaded},
            format="multipart",
        )
        self.assertEqual(up.status_code, status.HTTP_200_OK, up.data)
        self.url = f"/api/medicos/{self.medico.pk}/firma/download/"
        self.client.force_authenticate(user=None)

    def test_anonimo_no_descarga(self):
        r = self.client.get(self.url)
        self.assertIn(r.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_paciente_no_descarga_aunque_vea_catalogo(self):
        pac_user = User.objects.create_user(
            username=f"pac_fd_{self.suf}",
            password="x",
            rol="paciente",
        )
        Paciente.objects.create(
            user=pac_user,
            dni=f"9{self.suf[:7]}",
            nombre="Pac",
            apellido="Firma",
        )
        self.client.force_authenticate(user=pac_user)
        catalogo = self.client.get("/api/medicos/")
        self.assertEqual(catalogo.status_code, status.HTTP_200_OK)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

    def test_autenticado_sin_rol_autorizado_no_descarga(self):
        enf = User.objects.create_user(
            username=f"enf_fd_{self.suf}",
            password="x",
            rol="enfermeria",
        )
        self.client.force_authenticate(user=enf)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

        sin_rol = User.objects.create_user(
            username=f"norol_fd_{self.suf}",
            password="x",
            rol="",
        )
        self.client.force_authenticate(user=sin_rol)
        r2 = self.client.get(self.url)
        self.assertEqual(r2.status_code, status.HTTP_403_FORBIDDEN)

    def test_roles_autorizados_descargan(self):
        for rol in ("admin", "secretaria", "secretaria_lab", "laboratorio", "bioquimico"):
            with self.subTest(rol=rol):
                u = User.objects.create_user(
                    username=f"{rol}_fd_{self.suf}",
                    password="x",
                    rol=rol,
                )
                self.client.force_authenticate(user=u)
                r = self.client.get(self.url)
                self.assertEqual(r.status_code, status.HTTP_200_OK, r)
                body = b"".join(r.streaming_content)
                self.assertTrue(body)
                self.assertIn("filename=", r.get("Content-Disposition", ""))

    def test_medico_ajeno_no_descarga_firma_de_colega(self):
        otro_user = User.objects.create_user(
            username=f"med_fd_{self.suf}",
            password="x",
            rol="medico",
        )
        Medico.objects.create(
            user=otro_user,
            nombre="Otro",
            apellido="Med",
            matricula=f"FD-O-{self.suf}",
        )
        self.client.force_authenticate(user=otro_user)
        r = self.client.get(self.url)
        self.assertIn(r.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))

    def test_aislamiento_sede_impide_descarga(self):
        sec_cehta = User.objects.create_user(
            username=f"sec_cehta_fd_{self.suf}",
            password="x",
            rol="secretaria",
            sedes=["CEHTA"],
        )
        self.client.force_authenticate(user=sec_cehta)
        # Médico solo ICPL → fuera del queryset de sede
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, status.HTTP_404_NOT_FOUND)

    def test_upload_y_delete_siguen_protegidos(self):
        pac_user = User.objects.create_user(
            username=f"pac_up_{self.suf}",
            password="x",
            rol="paciente",
        )
        self.client.force_authenticate(user=pac_user)
        uploaded = SimpleUploadedFile(
            f"bad_{self.suf}.png",
            _png_bytes(),
            content_type="image/png",
        )
        up = self.client.post(
            f"/api/medicos/{self.medico.pk}/firma/",
            {"firma": uploaded},
            format="multipart",
        )
        self.assertEqual(up.status_code, status.HTTP_403_FORBIDDEN)
        dl = self.client.delete(f"/api/medicos/{self.medico.pk}/firma/")
        self.assertEqual(dl.status_code, status.HTTP_403_FORBIDDEN)

        enf = User.objects.create_user(
            username=f"enf_up_{self.suf}",
            password="x",
            rol="enfermeria",
        )
        self.client.force_authenticate(user=enf)
        up2 = self.client.post(
            f"/api/medicos/{self.medico.pk}/firma/",
            {"firma": uploaded},
            format="multipart",
        )
        self.assertEqual(up2.status_code, status.HTTP_403_FORBIDDEN)
