"""Regresión: permisos de ambas secretarías (commit 6966f87).

- `secretaria` (institucional) recupera la lectura de catálogos de procedimientos
  y cirugías (docs_synesis/reglas/usuarios-y-permisos.md, filas 78-79), sin escritura.
- `secretaria_lab` es LIMS write: opera microbiología como laboratorio (sin validar);
  la secretaría institucional sigue limitada a lectura + informe liberado.

Los estudios se crean por ORM para no depender del alta por API.
"""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from catalogos.models import ProcedimientoCatalogo
from laboratorio.models_microbiologia import EstudioMicrobiologia
from laboratorio.tests import test_microbiologia_api as _micro_base

User = get_user_model()

_PATHS_TECNICOS_MICRO = (
    "/api/lab/microbiologia/siembras/",
    "/api/lab/microbiologia/lecturas/",
    "/api/lab/microbiologia/aislados/",
    "/api/lab/microbiologia/antibiogramas/",
)


class TestMicrobiologiaPermisosSecretarias(TestCase):
    def setUp(self):
        # Reutiliza el armado de datos del módulo micro (usuarios, paciente, orden, muestra).
        _micro_base.TestEstudioMicrobiologiaAPI.setUp(self)
        self.estudio = EstudioMicrobiologia.objects.create(
            solicitud=self.sol,
            muestra=self.muestra,
            paciente=self.paciente,
            medico_interno=self.medico,
            estado="RECIBIDO",
        )

    def _user(self, rol):
        return User.objects.create_user(
            username=f"{rol}_{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex[:8]}@t.com",
            password="x",
            rol=rol,
        )

    def test_secretaria_lab_lee_recursos_tecnicos_micro(self):
        self.client.force_authenticate(self._user("secretaria_lab"))
        for path in _PATHS_TECNICOS_MICRO:
            r = self.client.get(path)
            self.assertEqual(r.status_code, status.HTTP_200_OK, msg=path)

    def test_secretaria_lab_inicia_estudio(self):
        self.client.force_authenticate(self._user("secretaria_lab"))
        r = self.client.post(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/iniciar/",
            {},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)

    def test_secretaria_institucional_lee_estudio_micro(self):
        self.client.force_authenticate(self._user("secretaria"))
        r = self.client.get("/api/lab/microbiologia/estudios/")
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        body = r.json()
        ids = {row["id"] for row in (body["results"] if isinstance(body, dict) else body)}
        self.assertIn(self.estudio.pk, ids)
        r = self.client.get(f"/api/lab/microbiologia/estudios/{self.estudio.pk}/")
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)

    def test_secretaria_institucional_sin_pdf_ni_envio_si_no_hay_informe_validado(self):
        self.client.force_authenticate(self._user("secretaria"))
        r = self.client.get(f"/api/lab/microbiologia/estudios/{self.estudio.pk}/informe-pdf/")
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, r.content)
        r = self.client.post(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/enviar-informe/",
            {"email": True},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, r.content)

    def test_secretaria_institucional_no_opera_micro(self):
        self.client.force_authenticate(self._user("secretaria"))
        for accion in ("iniciar", "cancelar"):
            r = self.client.post(
                f"/api/lab/microbiologia/estudios/{self.estudio.pk}/{accion}/",
                {"motivo": "x"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, msg=accion)
        r = self.client.patch(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/",
            {"observaciones": "x"},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)
        r = self.client.post(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/iniciar/",
            {},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)
        for path in _PATHS_TECNICOS_MICRO:
            r = self.client.get(path)
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, msg=path)
        self.estudio.refresh_from_db()
        self.assertEqual(self.estudio.estado, "RECIBIDO")

    def test_secretaria_lab_no_desvalida(self):
        self.client.force_authenticate(self._user("secretaria_lab"))
        r = self.client.post(
            f"/api/lab/microbiologia/estudios/{self.estudio.pk}/desvalidar/",
            {"motivo": "x"},
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN)

    def test_ultimos_resultados_paciente_por_rol(self):
        url = f"/api/lab/pacientes/{self.paciente.pk}/ultimos-resultados/"
        for rol in ("secretaria", "secretaria_lab", "enfermeria"):
            self.client.force_authenticate(self._user(rol))
            r = self.client.get(url)
            self.assertEqual(r.status_code, status.HTTP_200_OK, msg=rol)
        # Otro paciente y un rol sin lectura LIMS siguen sin acceso.
        self.client.force_authenticate(self._user("paciente"))
        self.assertEqual(self.client.get(url).status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(self._user("kinesiologo"))
        self.assertEqual(self.client.get(url).status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(url).status_code, (401, 403))


class TestCatalogosProcedimientoCirugiaSecretarias(TestCase):
    def setUp(self):
        self.client = APIClient()

    def _user(self, rol):
        return User.objects.create_user(
            username=f"{rol}_{uuid.uuid4().hex[:8]}", password="x", rol=rol,
        )

    def test_ambas_secretarias_leen_catalogos(self):
        ProcedimientoCatalogo.objects.create(
            nombre=f"Proc {uuid.uuid4().hex[:8]}",
            activo=True,
            clasificacion_quirurgica="NO_QUIRURGICO",
        )
        for rol in ("secretaria", "secretaria_lab"):
            self.client.force_authenticate(self._user(rol))
            for path in (
                "/api/procedimientos-catalogo/",
                "/api/cirugia-especialidades/",
                "/api/cirugia-procedimientos/",
                "/api/cirugia-abordajes/",
            ):
                r = self.client.get(path, {"activo": "true"})
                self.assertEqual(r.status_code, status.HTTP_200_OK, msg=f"{rol} {path}")

    def test_secretarias_no_escriben_catalogos(self):
        for rol in ("secretaria", "secretaria_lab"):
            self.client.force_authenticate(self._user(rol))
            r = self.client.post(
                "/api/procedimientos-catalogo/",
                {"nombre": f"X {uuid.uuid4().hex[:8]}", "activo": True},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, msg=rol)
            r = self.client.post(
                "/api/cirugia-especialidades/",
                {"nombre": f"X {uuid.uuid4().hex[:8]}", "activo": True},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, msg=rol)

    def test_paciente_no_lee_catalogos(self):
        self.client.force_authenticate(self._user("paciente"))
        for path in ("/api/procedimientos-catalogo/", "/api/cirugia-especialidades/"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, msg=path)
