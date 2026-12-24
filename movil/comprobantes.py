"""TURNOS-M05: validación y normalización del comprobante de transferencia.

Todo ocurre ANTES de abrir la transacción (decodificar es costoso y no debe tener
locks tomados). Solo JPG/PNG reales: tipo detectado por contenido (no por nombre ni
Content-Type), decodificación completa, dimensiones acotadas y protección contra
bombas de descompresión. Se reencodea desde los píxeles: no se conserva EXIF, GPS,
perfiles ni texto incrustado. Nunca se expone el nombre original del archivo.
"""
from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass

MAX_BYTES_SUBIDA = 8 * 1024 * 1024
MAX_BYTES_GUARDADO = 4 * 1024 * 1024
MAX_PIXELES = 40_000_000
MIN_LADO = 200
MAX_LADO_ENTRADA = 10_000
MAX_LADO_GUARDADO = 2400
FORMATOS = ('JPEG', 'PNG')

MSG_INVALIDO = 'El comprobante debe ser una imagen JPG o PNG legible. Probá con otra foto o captura.'
MSG_GRANDE = 'La imagen es demasiado grande. Probá con una captura de pantalla del comprobante.'
MSG_CHICA = 'La imagen es demasiado chica para leer el comprobante. Probá con otra foto.'


class ComprobanteInvalido(Exception):
    def __init__(self, mensaje: str):
        self.mensaje = mensaje
        super().__init__(mensaje)


@dataclass(frozen=True)
class ImagenNormalizada:
    contenido: bytes
    formato: str
    ancho: int
    alto: int
    sha256: str

    @property
    def tamano(self) -> int:
        return len(self.contenido)

    @property
    def content_type(self) -> str:
        return 'image/png' if self.formato == 'PNG' else 'image/jpeg'


def leer_subida(archivo) -> bytes:
    """Lee el archivo subido con tope duro (sin cargar más de lo permitido)."""
    if archivo is None:
        raise ComprobanteInvalido(MSG_INVALIDO)
    size = getattr(archivo, 'size', None)
    if size is not None and size > MAX_BYTES_SUBIDA:
        raise ComprobanteInvalido(MSG_GRANDE)
    datos = archivo.read(MAX_BYTES_SUBIDA + 1)
    if len(datos) > MAX_BYTES_SUBIDA:
        raise ComprobanteInvalido(MSG_GRANDE)
    if not datos:
        raise ComprobanteInvalido(MSG_INVALIDO)
    return datos


def normalizar_imagen(datos: bytes) -> ImagenNormalizada:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(datos)) as probe:
                formato = probe.format
                ancho, alto = probe.size
                if formato not in FORMATOS:
                    raise ComprobanteInvalido(MSG_INVALIDO)
                if max(ancho, alto) > MAX_LADO_ENTRADA or ancho * alto > MAX_PIXELES:
                    raise ComprobanteInvalido(MSG_GRANDE)
                if min(ancho, alto) < MIN_LADO:
                    raise ComprobanteInvalido(MSG_CHICA)
                probe.verify()
            with Image.open(io.BytesIO(datos)) as img:
                img.load()
                img = ImageOps.exif_transpose(img)
                modo = 'RGBA' if formato == 'PNG' and ('A' in img.getbands() or 'transparency' in img.info) else 'RGB'
                limpia = img.convert(modo)
    except ComprobanteInvalido:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ComprobanteInvalido(MSG_GRANDE) from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, MemoryError):
        raise ComprobanteInvalido(MSG_INVALIDO) from None

    limpia.thumbnail((MAX_LADO_GUARDADO, MAX_LADO_GUARDADO))
    # Imagen nueva solo con píxeles: no hereda EXIF, ICC, texto ni otros bloques.
    pura = Image.new(limpia.mode, limpia.size)
    pura.paste(limpia)
    salida = io.BytesIO()
    if formato == 'PNG':
        pura.save(salida, format='PNG', optimize=True)
    else:
        pura.save(salida, format='JPEG', quality=85, optimize=True)
    contenido = salida.getvalue()
    if len(contenido) > MAX_BYTES_GUARDADO and formato == 'PNG':
        salida = io.BytesIO()
        pura.convert('RGB').save(salida, format='JPEG', quality=85, optimize=True)
        contenido, formato = salida.getvalue(), 'JPEG'
    if len(contenido) > MAX_BYTES_GUARDADO:
        raise ComprobanteInvalido(MSG_GRANDE)
    return ImagenNormalizada(
        contenido=contenido,
        formato=formato,
        ancho=pura.size[0],
        alto=pura.size[1],
        sha256=hashlib.sha256(contenido).hexdigest(),
    )


def preparar_comprobante(archivo) -> ImagenNormalizada:
    return normalizar_imagen(leer_subida(archivo))
