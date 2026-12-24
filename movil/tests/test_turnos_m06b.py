"""TURNOS-M06b: revisión de integración de M06.

1. Descarga del comprobante con el MISMO ``Accept`` que envía la app (literal leído de
   ``mobile/src/lib/client.ts``): DRF negocia antes del GET y sin ``application/json``
   respondía 406. Bytes autorizados para el verificador; rechazos en JSON seguro.
2. Las decisiones (confirmar/corregir/descartar) llevan ``version_comprobante`` de la
   fila revisada y se verifican BAJO el cerrojo de la retención antes de cualquier efecto.
   Omitida equivale EXCLUSIVAMENTE a 1: con v2+ cargada, omitir se rechaza (409).

Datos ficticios; SQLite en memoria.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from django.conf import settings as dj_settings

from auditoria.models import AuditEvent
from movil import reserva_online as svc
from movil.models import AccionRetencion, ComprobanteRetencion, PagoReservaTurno, RetencionTurnoCBU
from movil.tests.test_turnos_m05 import (
    BASE,
    CBU_OK,
    TITULAR,
    _at,
    _entorno,
    _img,
    _movil,
    _paciente,
    _reservar,
    _subir,
    _user,
    flag_on,  # noqa: F401  (fixture)
)
from turnos.models import Turno

pytestmark = pytest.mark.django_db

PNG_FIRMA = b'\x89PNG\r\n\x1a\n'


def _accept_de_la_app() -> str:
    """El literal EXACTO del cliente móvil (si cambia en la app, este test lo sigue)."""
    fuente = (Path(dj_settings.BASE_DIR) / 'mobile' / 'src' / 'lib' / 'client.ts').read_text(encoding='utf-8')
    m = re.search(r"export const ACCEPT_DESCARGA_IMAGEN = '([^']+)';", fuente)
    assert m, 'No se encontró ACCEPT_DESCARGA_IMAGEN en client.ts'
    return m.group(1)


def _en_revision(tag):
    env = _entorno(tag)
    u, p = _paciente(f'M06B-{tag}')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    assert _subir(c, ret['id']).status_code == 201
    return env, u, p, c, ret['id']


def _con_v2(tag):
    """v1 → corrección (versión explícita) → v2 en revisión."""
    env, u, p, c, rid = _en_revision(tag)
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{rid}/corregir/', {'motivo': 'No se lee el importe', 'version_comprobante': 1},
                      format='json')
    assert r.status_code == 200 and r.data['estado'] == 'CORRECCION', r.data
    assert _subir(c, rid, _img(color=(9, 9, 9))).status_code == 201
    fila = next(x for x in medico_c.get(f'{BASE}/verificacion/').data['reservas'] if x['id'] == rid)
    assert fila['estado'] == 'EN_REVISION' and fila['ultima_version'] == 2
    return env, medico_c, rid


# ============================================================ 1. descarga

def test_descarga_con_el_accept_exacto_de_la_app(flag_on):
    accept = _accept_de_la_app()
    assert 'application/json' in accept and 'image/png' in accept and 'image/jpeg' in accept
    env, u, p, c, rid = _en_revision('DLOK')
    medico_c = _movil(env['user'].username)

    r = medico_c.get(f'{BASE}/{rid}/comprobante/', {'version': '1'}, HTTP_ACCEPT=accept)
    assert r.status_code == 200
    assert r['Content-Type'] == 'image/png'
    assert bytes(r.content).startswith(PNG_FIRMA)
    guardado = ComprobanteRetencion.objects.get(retencion_id=rid, version=1)
    assert hashlib.sha256(bytes(r.content)).hexdigest() == guardado.sha256
    assert 'no-store' in r['Cache-Control'] and r['X-Content-Type-Options'] == 'nosniff'
    assert r['Content-Security-Policy'] == "default-src 'none'"
    # Sin versión: la última (comportamiento previo intacto).
    assert medico_c.get(f'{BASE}/{rid}/comprobante/', HTTP_ACCEPT=accept).status_code == 200
    # El encabezado anterior de la app (solo imágenes) era el bloqueante: 406 antes del GET.
    viejo = medico_c.get(f'{BASE}/{rid}/comprobante/', {'version': '1'}, HTTP_ACCEPT='image/png, image/jpeg')
    assert viejo.status_code == 406


def test_descarga_rechazos_en_json_seguro_con_el_accept_de_la_app(flag_on):
    accept = _accept_de_la_app()
    env, u, p, c, rid = _en_revision('DLNO')
    otro = _entorno('DLNO2')
    _user('m06b-lab', 'laboratorio')
    casos = [
        (c, 403),  # el paciente dueño no descarga desde la bandeja
        (_movil(otro['user'].username), 404),  # médico ajeno: no revela existencia
        (_movil('m06b-lab'), 403),
    ]
    for cliente, esperado in casos:
        r = cliente.get(f'{BASE}/{rid}/comprobante/', {'version': '1'}, HTTP_ACCEPT=accept)
        assert r.status_code == esperado
        assert r['Content-Type'].startswith('application/json')
        assert not bytes(r.content).startswith(PNG_FIRMA)
        texto = r.content.decode()
        assert 'detail' in texto
        for sensible in (CBU_OK, TITULAR, p.dni, 'Traceback'):
            assert sensible not in texto
    # Versión inexistente / inválida: JSON, sin bytes de imagen.
    medico_c = _movil(env['user'].username)
    for version, esperado in (('2', 404), ('x', 400)):
        r = medico_c.get(f'{BASE}/{rid}/comprobante/', {'version': version}, HTTP_ACCEPT=accept)
        assert r.status_code == esperado and r['Content-Type'].startswith('application/json')


# ============================================================ 2. versión revisada

ACCIONES = {
    'confirmar': {'referencia': 'M06B-REF-1'},
    'corregir': {'motivo': 'Falta la fecha de la transferencia'},
    'descartar': {'motivo': 'Transferencia inexistente'},
}
TIPO_ACCION = {'confirmar': 'CONFIRMACION', 'corregir': 'CORRECCION', 'descartar': 'DESCARTE'}
ESTADO_FINAL = {'confirmar': 'CONFIRMADA', 'corregir': 'CORRECCION', 'descartar': 'DESCARTADA'}


@pytest.mark.parametrize('accion', list(ACCIONES))
def test_v2_accion_con_version_vieja_omitida_y_correcta(flag_on, accion, django_capture_on_commit_callbacks):
    env, medico_c, rid = _con_v2(f'V2{accion[:3].upper()}')
    url = f'{BASE}/{rid}/{accion}/'
    turnos_antes, pagos_antes = Turno.objects.count(), PagoReservaTurno.objects.count()
    acciones_antes = AccionRetencion.objects.filter(retencion_id=rid).count()

    # Vio v1 (vieja) u omitió (= v1): 409 seguro, sin efecto alguno.
    for cuerpo in ({**ACCIONES[accion], 'version_comprobante': 1}, dict(ACCIONES[accion])):
        r = medico_c.post(url, cuerpo, format='json')
        assert r.status_code == 409 and r.data['code'] == 'version_obsoleta', r.data
        assert 'Traceback' not in str(r.data) and CBU_OK not in str(r.data)
        ret = RetencionTurnoCBU.objects.get(pk=rid)
        assert ret.estado == 'EN_REVISION' and ret.turno_id is None and ret.pago_id is None
        assert Turno.objects.count() == turnos_antes and PagoReservaTurno.objects.count() == pagos_antes
        assert AccionRetencion.objects.filter(retencion_id=rid).count() == acciones_antes

    # Versión correcta (v2) con doble clic: una sola decisión aplicada.
    cuerpo = {**ACCIONES[accion], 'version_comprobante': 2}
    with django_capture_on_commit_callbacks(execute=True):
        r1 = medico_c.post(url, cuerpo, format='json')
        r2 = medico_c.post(url, cuerpo, format='json')
    assert r1.status_code == 200 and r1.data['estado'] == ESTADO_FINAL[accion], r1.data
    assert r2.status_code == 200 and r2.data['estado'] == ESTADO_FINAL[accion]
    if accion == 'confirmar':
        assert r1.data['aplicada'] is True and r2.data['aplicada'] is False
        assert Turno.objects.count() == turnos_antes + 1
        assert PagoReservaTurno.objects.count() == pagos_antes + 1
    else:
        assert Turno.objects.count() == turnos_antes and PagoReservaTurno.objects.count() == pagos_antes
    hechas = AccionRetencion.objects.filter(retencion_id=rid, tipo=TIPO_ACCION[accion]).order_by('id')
    assert hechas.last().comprobante_version == 2
    assert hechas.filter(comprobante_version=2).count() == 1  # el doble clic no duplica
    evento = AuditEvent.objects.filter(
        action__startswith='RESERVA_CBU_', entity_id=str(rid),
    ).order_by('-id').first()
    assert evento.metadata.get('version') == 2
    texto = f'{evento.metadata} {evento.entity_repr}'
    for sensible in (CBU_OK, TITULAR, 'M06B-REF-1', 'Transferencia inexistente'):
        assert sensible not in texto

    # Tras decidir, una versión vieja tampoco pasa (ni como "repetición").
    r = medico_c.post(url, {**ACCIONES[accion], 'version_comprobante': 1}, format='json')
    assert r.status_code == 409


def test_v1_omitida_equivale_a_1_y_queda_en_el_historial(flag_on):
    env, u, p, c, rid = _en_revision('V1OMIT')
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{rid}/confirmar/', {'referencia': 'M06B-OMIT-1'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'CONFIRMADA'
    accion = AccionRetencion.objects.get(retencion_id=rid, tipo='CONFIRMACION')
    assert accion.comprobante_version == 1


@pytest.mark.parametrize('valor', ['0', 'x', '1.0', -1, 0, 99999, True, '²', ''])
def test_version_invalida_400_sin_efecto(flag_on, valor):
    env, u, p, c, rid = _en_revision(f'VINV{abs(hash(str(valor))) % 997}')
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{rid}/confirmar/', {'referencia': 'M06B-INV-1', 'version_comprobante': valor},
                      format='json')
    assert r.status_code == 400 and r.data['code'] == 'datos_invalidos'
    assert RetencionTurnoCBU.objects.get(pk=rid).estado == 'EN_REVISION'
    assert not Turno.objects.filter(paciente=p).exists()


def test_version_se_verifica_bajo_el_cerrojo(flag_on, monkeypatch):
    """Entre la vista previa y el cerrojo entra v2: confirmar con v1 no genera turno ni pago."""
    env, u, p, c, rid = _en_revision('LOCK')
    original = svc._bloquear

    def bloquear_y_colar_v2(*args, **kwargs):
        ret = original(*args, **kwargs)
        if ret is not None and not ret.comprobantes.filter(version=2).exists():
            v1 = ret.comprobantes.get(version=1)
            ComprobanteRetencion.objects.create(
                retencion=ret, version=2, contenido=bytes(v1.contenido), formato=v1.formato,
                ancho=v1.ancho, alto=v1.alto, tamano=v1.tamano, sha256='0' * 64, subido_por=u,
            )
        return ret

    monkeypatch.setattr(svc, '_bloquear', bloquear_y_colar_v2)
    r = _movil(env['user'].username).post(
        f'{BASE}/{rid}/confirmar/', {'referencia': 'M06B-LOCK-1', 'version_comprobante': 1}, format='json',
    )
    assert r.status_code == 409 and r.data['code'] == 'version_obsoleta'
    ret = RetencionTurnoCBU.objects.get(pk=rid)
    assert ret.estado == 'EN_REVISION' and ret.turno_id is None and ret.pago_id is None
    assert not Turno.objects.filter(paciente=p).exists()
    assert not PagoReservaTurno.objects.filter(paciente=p).exists()
    # El rechazo revierte la transacción: v2 "colada" tampoco persiste a medias.
    assert not AccionRetencion.objects.filter(retencion_id=rid, tipo='CONFIRMACION').exists()


def test_roles_cruzados_con_version_correcta(flag_on):
    env, medico_c, rid = _con_v2('ROLV')
    otro = _entorno('ROLV2')
    u2, _ = _paciente('M06B-ROLV-P2')
    cuerpo = {'referencia': 'M06B-ROL-1', 'version_comprobante': 2}
    assert _movil(otro['user'].username).post(f'{BASE}/{rid}/confirmar/', cuerpo, format='json').status_code == 404
    assert _movil(u2.username).post(f'{BASE}/{rid}/confirmar/', cuerpo, format='json').status_code == 403
    assert RetencionTurnoCBU.objects.get(pk=rid).estado == 'EN_REVISION'
