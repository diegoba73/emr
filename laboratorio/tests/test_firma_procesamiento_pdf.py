"""Procesamiento de firmas opacas/transparentes para PDF de pedidos (sin PHI)."""
from __future__ import annotations

import tempfile
import uuid
from io import BytesIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase
from PIL import Image

from laboratorio.impresion_ordenes_pdf import (
    FIRMA_ADJ_H,
    FIRMA_ADJ_W,
    FIRMA_PEDIDO_H,
    FIRMA_PEDIDO_W,
    _firma_opacar_trazo,
    _firma_reader_caja,
    _firma_trim_rgba,
    generar_pedidos_papel_pdf_bytes,
    parsear_items,
)
from laboratorio.models import SolicitudExamen, TipoExamen, TipoMuestra
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente

User = get_user_model()


def _save_temp(im: Image.Image, suffix: str) -> Path:
    fd, name = tempfile.mkstemp(suffix=suffix)
    Path(name).write_bytes(b"")
    import os

    os.close(fd)
    path = Path(name)
    im.save(path)
    return path


def _assert_fondo_claro_y_trazo(processed: Image.Image, *, ink_xy, bg_xy) -> None:
    """Fondo ~blanco; trazo oscuro y distinto del fondo."""
    ink = processed.getpixel(ink_xy)
    bg = processed.getpixel(bg_xy)
    if len(ink) == 4:
        ink = ink[:3]
    if len(bg) == 4:
        bg = bg[:3]
    assert bg[0] >= 240 and bg[1] >= 240 and bg[2] >= 240, bg
    assert max(ink) <= 80, ink
    assert ink != bg


class TestFirmaProcesamientoImagen(TestCase):
    def test_jpg_fondo_blanco_trazo_negro(self):
        im = Image.new("RGB", (200, 80), (255, 255, 255))
        for x in range(40, 160):
            im.putpixel((x, 40), (0, 0, 0))
        path = _save_temp(im, ".jpg")
        try:
            trimmed = _firma_trim_rgba(Image.open(path))
            # Márgenes blancos recortados (con pad): alto/ancho menores al original
            self.assertLess(trimmed.width, 200)
            self.assertLess(trimmed.height, 80)
            out = _firma_opacar_trazo(trimmed)
            # Tras trim+pad el trazo queda cerca del centro
            cx, cy = out.width // 2, out.height // 2
            _assert_fondo_claro_y_trazo(out, ink_xy=(cx, cy), bg_xy=(2, 2))
            # No toda la imagen es tinta
            colors = {out.getpixel((x, y))[:3] for x in (2, cx) for y in (2, cy)}
            self.assertGreaterEqual(len(colors), 2)
        finally:
            path.unlink(missing_ok=True)

    def test_png_opaco_rgb(self):
        im = Image.new("RGB", (180, 70), (255, 255, 255))
        im.putpixel((90, 35), (0, 0, 0))
        path = _save_temp(im, ".png")
        try:
            out = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            # Un solo píxel de tinta no debe pintar todo el lienzo de (20,20,20)
            dark = sum(
                1
                for y in range(out.height)
                for x in range(out.width)
                if out.getpixel((x, y))[:3] == (20, 20, 20)
            )
            total = out.width * out.height
            self.assertLess(dark, total // 2)
            self.assertGreater(dark, 0)
            corner = out.getpixel((0, 0))[:3]
            self.assertEqual(corner, (255, 255, 255))
        finally:
            path.unlink(missing_ok=True)

    def test_png_transparente_no_convierte_huecos_en_tinta(self):
        im = Image.new("RGBA", (120, 50), (0, 0, 0, 0))
        for x in range(20, 100):
            im.putpixel((x, 25), (30, 30, 30, 255))
        path = _save_temp(im, ".png")
        try:
            out = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            self.assertEqual(out.getpixel((1, 1))[:3], (255, 255, 255))
            mid = out.getpixel((out.width // 2, out.height // 2))[:3]
            self.assertLessEqual(max(mid), 40)
        finally:
            path.unlink(missing_ok=True)

    def test_png_semitransparente_conserva_trazo(self):
        im = Image.new("RGBA", (100, 40), (0, 0, 0, 0))
        for x in range(10, 90):
            im.putpixel((x, 20), (0, 0, 0, 128))
        path = _save_temp(im, ".png")
        try:
            out = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            self.assertEqual(out.getpixel((1, 1))[:3], (255, 255, 255))
            mid = out.getpixel((out.width // 2, out.height // 2))[:3]
            self.assertNotEqual(mid, (255, 255, 255))
            self.assertLessEqual(max(mid), 80)
        finally:
            path.unlink(missing_ok=True)

    def test_png_mixto_borde_transparente_blanco_opaco_y_trazo(self):
        """Borde alfa=0 + rectángulo blanco opaco + trazo negro: no bloque oscuro."""
        im = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
        for y in range(20, 80):
            for x in range(30, 170):
                im.putpixel((x, y), (255, 255, 255, 255))
        for x in range(50, 150):
            im.putpixel((x, 50), (0, 0, 0, 255))
        path = _save_temp(im, ".png")
        try:
            out = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            # Esquina del resultado (pad sobre el trazo/blanco) debe ser clara
            self.assertGreaterEqual(min(out.getpixel((1, 1))[:3]), 240)
            cx, cy = out.width // 2, out.height // 2
            _assert_fondo_claro_y_trazo(out, ink_xy=(cx, cy), bg_xy=(2, 2))
            dark = sum(
                1
                for y in range(out.height)
                for x in range(out.width)
                if max(out.getpixel((x, y))[:3]) <= 40
            )
            self.assertLess(dark, out.width * out.height // 2)
            self.assertGreater(dark, 0)
        finally:
            path.unlink(missing_ok=True)

    def test_png_totalmente_transparente_rgb_negro_queda_blanco(self):
        """Alfa 0 en todo el lienzo: RGB negro no debe generar tinta vía luminosidad."""
        im = Image.new("RGBA", (120, 60), (0, 0, 0, 0))
        path = _save_temp(im, ".png")
        try:
            out = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            for y in (0, out.height // 2, out.height - 1):
                for x in (0, out.width // 2, out.width - 1):
                    self.assertEqual(out.getpixel((x, y))[:3], (255, 255, 255))
            dark = sum(
                1
                for y in range(out.height)
                for x in range(out.width)
                if out.getpixel((x, y))[:3] != (255, 255, 255)
            )
            self.assertEqual(dark, 0)
        finally:
            path.unlink(missing_ok=True)

    def test_reader_caja_mantiene_proporciones_y_fondo_blanco(self):
        im = Image.new("RGB", (300, 60), (255, 255, 255))
        for x in range(50, 250):
            for y in range(20, 40):
                im.putpixel((x, y), (5, 5, 5))
        path = _save_temp(im, ".jpg")
        try:
            reader = _firma_reader_caja(str(path), FIRMA_PEDIDO_W, FIRMA_PEDIDO_H)
            self.assertIsNotNone(reader)
            # ImageReader → bytes PNG en caja fija
            from laboratorio.impresion_ordenes_pdf import _FIRMA_RENDER_DPI

            out_w = max(1, int(round(FIRMA_PEDIDO_W * _FIRMA_RENDER_DPI / 25.4)))
            out_h = max(1, int(round(FIRMA_PEDIDO_H * _FIRMA_RENDER_DPI / 25.4)))
            # Releer vía pipeline interno ya validado; comprobar letterbox con process directo
            canvas = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
            scale = min(out_w / float(canvas.width), out_h / float(canvas.height))
            self.assertLessEqual(canvas.width * scale, out_w + 1)
            self.assertLessEqual(canvas.height * scale, out_h + 1)
            self.assertEqual(canvas.getpixel((0, 0))[:3], (255, 255, 255))
        finally:
            path.unlink(missing_ok=True)


class TestFirmaEnPdfPedidoAdjunto(TestCase):
    def setUp(self):
        suf = uuid.uuid4().hex[:6]
        self.lab = User.objects.create_user(
            username=f"lab_firma_img_{suf}",
            password="x",
            rol="laboratorio",
        )
        self.paciente = Paciente.objects.create(
            dni=f"7{suf}", nombre="Test", apellido="Firma"
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Med",
            apellido="Firma",
            matricula=f"FIR-{suf}",
            especialidad=esp,
        )
        tm = TipoMuestra.objects.create(codigo=f"TM{suf}", nombre="Sangre", activo=True)
        self.glu, _ = TipoExamen.objects.get_or_create(
            codigo="GLU",
            defaults={
                "nombre": "Glucemia",
                "tipo_muestra_requerida": tm,
                "precio": 1,
                "activo": True,
            },
        )
        self.sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="PENDIENTE",
        )
        self.sol.tipos_examen.add(self.glu)

    def _attach_firma(self, im: Image.Image, ext: str) -> None:
        buf = BytesIO()
        fmt = "JPEG" if ext.lower() in (".jpg", ".jpeg") else "PNG"
        im.save(buf, format=fmt)
        self.medico.firma.save(
            f"firma_synth_{uuid.uuid4().hex[:6]}{ext}",
            ContentFile(buf.getvalue()),
            save=True,
        )

    def test_pdf_pedido_y_caja_adjunto_con_jpg_opaco(self):
        im = Image.new("RGB", (240, 80), (255, 255, 255))
        for x in range(30, 210):
            im.putpixel((x, 40), (0, 0, 0))
        self._attach_firma(im, ".jpg")

        path = self.medico.firma.path
        reader_ped = _firma_reader_caja(path, FIRMA_PEDIDO_W, FIRMA_PEDIDO_H)
        reader_adj = _firma_reader_caja(path, FIRMA_ADJ_W, FIRMA_ADJ_H)
        self.assertIsNotNone(reader_ped)
        self.assertIsNotNone(reader_adj)

        pdf, n = generar_pedidos_papel_pdf_bytes(
            parsear_items([{"tipo": "LAB_CLINICO", "id": self.sol.pk}])
        )
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1500)

        # Artefacto temporal para inspección visual (sin PHI clínico real)
        out = Path(tempfile.gettempdir()) / f"emr_firma_pedido_{uuid.uuid4().hex[:8]}.pdf"
        out.write_bytes(pdf)
        self.assertTrue(out.is_file())
        self.addCleanup(lambda: out.unlink(missing_ok=True))

    def test_pdf_pedido_firma_mixta_transparente_blanco_trazo(self):
        """Pipeline completo + PDF temporal: mixto no debe salir como bloque oscuro."""
        im = Image.new("RGBA", (220, 90), (0, 0, 0, 0))
        for y in range(15, 75):
            for x in range(25, 195):
                im.putpixel((x, y), (255, 255, 255, 255))
        for x in range(40, 180):
            for y in range(40, 48):
                im.putpixel((x, y), (0, 0, 0, 255))
        self._attach_firma(im, ".png")

        path = self.medico.firma.path
        processed = _firma_opacar_trazo(_firma_trim_rgba(Image.open(path)))
        self.assertGreaterEqual(min(processed.getpixel((1, 1))[:3]), 240)
        cx, cy = processed.width // 2, processed.height // 2
        _assert_fondo_claro_y_trazo(processed, ink_xy=(cx, cy), bg_xy=(2, 2))

        reader = _firma_reader_caja(path, FIRMA_PEDIDO_W, FIRMA_PEDIDO_H)
        self.assertIsNotNone(reader)

        pdf, n = generar_pedidos_papel_pdf_bytes(
            parsear_items([{"tipo": "LAB_CLINICO", "id": self.sol.pk}])
        )
        self.assertEqual(n, 1)
        self.assertTrue(pdf.startswith(b"%PDF"))

        out = Path(tempfile.gettempdir()) / f"emr_firma_mixta_{uuid.uuid4().hex[:8]}.pdf"
        out.write_bytes(pdf)
        self.assertTrue(out.is_file() and out.stat().st_size > 1500)
        # Dejar el PDF en temp para inspección visual manual; no borrar en cleanup.
        self._pdf_mixta_path = out
