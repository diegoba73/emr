"""Firma digital del médico: mismo storage FileField que el resto de uploads EMR."""
from __future__ import annotations

import uuid
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework import status
from rest_framework.test import APIClient

from medicos.models import Medico

User = get_user_model()


def _png_bytes(size=(120, 40)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class TestFirmaMedicoUploadStorage(TestCase):
    def setUp(self):
        self.suf = uuid.uuid4().hex[:8]
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username=f"adm_firma_{self.suf}",
            password="x",
            rol="admin",
            is_staff=True,
        )
        self.medico = Medico.objects.create(
            nombre="Ana",
            apellido="Firma",
            matricula=f"MF-{self.suf}",
        )

    def test_upload_firma_crea_archivo_bajo_media_medicos_firmas(self):
        """POST multipart guarda en MEDIA_ROOT/medicos/firmas/… (default storage)."""
        media_root = Path(settings.MEDIA_ROOT).resolve()
        self.client.force_authenticate(user=self.admin)
        uploaded = SimpleUploadedFile(
            f"firma_{self.suf}.png",
            _png_bytes(),
            content_type="image/png",
        )
        r = self.client.post(
            f"/api/medicos/{self.medico.pk}/firma/",
            {"firma": uploaded},
            format="multipart",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertTrue(r.data.get("tiene_firma"))
        self.assertIn("firma_download_url", r.data)
        self.assertNotIn("/media/", (r.data.get("firma_download_url") or ""))

        self.medico.refresh_from_db()
        self.assertTrue(self.medico.firma)
        rel = self.medico.firma.name.replace("\\", "/")
        self.assertTrue(
            rel.startswith("medicos/firmas/"),
            f"ruta inesperada: {rel}",
        )
        abs_path = Path(self.medico.firma.path).resolve()
        self.assertTrue(abs_path.is_file(), abs_path)
        # …/media/medicos/firmas/YYYY/MM/archivo.png
        self.assertEqual(abs_path.parent.parent.parent.name, "firmas")
        # Bajo el volumen/media real (MEDIA_ROOT = default FileSystemStorage).
        self.assertTrue(str(abs_path).startswith(str(media_root)))

    def test_download_firma_sin_exponer_media_url(self):
        self.client.force_authenticate(user=self.admin)
        uploaded = SimpleUploadedFile(
            f"firma_dl_{self.suf}.png",
            _png_bytes(),
            content_type="image/png",
        )
        up = self.client.post(
            f"/api/medicos/{self.medico.pk}/firma/",
            {"firma": uploaded},
            format="multipart",
        )
        self.assertEqual(up.status_code, status.HTTP_200_OK, up.data)
        dl = self.client.get(f"/api/medicos/{self.medico.pk}/firma/download/")
        self.assertEqual(dl.status_code, status.HTTP_200_OK)
        disposition = dl.get("Content-Disposition", "")
        self.assertIn("filename=", disposition)
        # No URL pública /media/ en la API de descarga.
        self.assertFalse(disposition.lower().startswith("http"))
