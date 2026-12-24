"""TURNOS-M05: condiciones del servicio de turnos online (texto vigente, sin resumir).

Texto suministrado por la institución (PDF vigente), estructurado en cláusulas en el
servidor. La app debe mostrarlas completas y el paciente aceptarlas explícitamente;
la retención guarda la versión y el hash aceptados (inmutables).

Cualquier cambio de texto exige nueva ``VERSION``: el hash cambia y las cotizaciones
emitidas con la versión anterior dejan de valer (se pide recotizar).
"""
from __future__ import annotations

import hashlib
import json

VERSION = 'CEHTA-TURNOS-ONLINE-2026-12-v1'
TITULO = 'CONDICIONES DEL SERVICIO (LEER Y ACEPTAR)'

CLAUSULAS: tuple[tuple[int, str], ...] = (
    (1, 'El servicio de gestión online de turnos solo está disponible realizando el '
        'correspondiente pago monetario. Es decir, sin intermediación de obra social alguna.'),
    (2, 'Los turnos que se otorgan NO obedecen a situaciones de salud de extrema urgencia, '
        'en la cual la vida del paciente está en riesgo inminente (ante una situación de '
        'urgencia diríjase a la guardia del Instituto de Cardiología Pueblo de Luis, '
        'inmigrantes 50, Trelew).'),
    (3, 'El turno quedará confirmado al realizar el pago correspondiente (mediante mercado '
        'pago, transferencia o en efectivo).'),
    (4, 'En caso de abonar en efectivo deberá hacerlo hasta 48 hs. antes del turno en CEHTA '
        'CARDIOVASCULAR SRL (Av. Roca 850, Trelew, Chubut)'),
    (5, 'La solicitud de factura por la prestación debe realizarse al profesional al momento '
        'de la consulta, siendo responsabilidad del paciente el pago adicional de los '
        'impuestos correspondientes. Allí también se acordará el medio de envío de dicho '
        'comprobante (aplicación, email, whatsapp).'),
    (6, 'Reagendar un turno: solo es posible reagendar cada turno una sola vez. Para ello '
        'debe presionar el botón reagendar, allí se desplegará el calendario con los días y '
        'horarios posibles. Esta opción estará disponible solo hasta las 14:00 hs. del día '
        'hábil anterior al día del turno.'),
    (7, 'Cancelar un turno: no es posible cancelar el turno. Al agendar (o reagendar) un '
        'turno recuerde estar seguro de poder asistir al mismo, puesto que en caso de no '
        'asistir NO SE DEVOLVERÁ EL DINERO BAJO NINGÚN CONCEPTO.'),
    (8, 'Inasistencia al turno: en caso de inasistencia NO SE DEVOLVERÁ EL DINERO BAJO '
        'NINGÚN CONCEPTO.'),
    (9, 'Toda la información que reciba por este y otros servicios de Cehta Cardiovascular '
        'S.R.L vendrá solo de sus medios de comunicación habilitados: • Email: '
        'cehtacardiovascular@gmail.com • TEL.: (280) 4422666 -4422228 • WhatsApp: (280) '
        '4611667 • Aplicación SYNESIS'),
)

# Aclaraciones del piloto que la app muestra JUNTO a las condiciones (no las reemplazan).
AVISO_PILOTO = (
    'Durante el piloto, desde la app el pago se realiza únicamente por transferencia '
    'bancaria al CBU del profesional, por el importe total de la consulta. No se acepta '
    'efectivo, Mercado Pago ni seña.'
)
AVISO_SIN_OBRA_SOCIAL = (
    'La consulta es particular: no se factura a tu obra social ni se requiere su autorización.'
)


def _canonico() -> str:
    return json.dumps(
        {'version': VERSION, 'titulo': TITULO, 'clausulas': [list(c) for c in CLAUSULAS]},
        ensure_ascii=False, separators=(',', ':'), sort_keys=True,
    )


def condiciones_hash() -> str:
    return hashlib.sha256(_canonico().encode('utf-8')).hexdigest()


def condiciones_payload() -> dict:
    return {
        'version': VERSION,
        'hash': condiciones_hash(),
        'titulo': TITULO,
        'clausulas': [{'numero': n, 'texto': t} for n, t in CLAUSULAS],
        'aviso_piloto': AVISO_PILOTO,
        'aviso_obra_social': AVISO_SIN_OBRA_SOCIAL,
        'requiere_aceptacion': True,
    }
