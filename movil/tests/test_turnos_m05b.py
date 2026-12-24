"""TURNOS-M05b: regresiones de la revisión independiente (datos ficticios, sin red).

Cubre: cerrojos sin JOIN (PostgreSQL), unicidad CBU + referencia, revalidaciones bajo
cerrojo al retener y confirmar, separación en todos los canales con estado efectivo,
descarte, versión de comprobante, bandeja acotada, avisos y revocaciones.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from medicos.models import Medico
from movil import reserva_online as svc
from movil import retenciones as ret_mod
from movil.models import (
    ANTICIPACION_LIMITE_TECNICO_HORAS,
    ANTICIPACION_MAX_DIAS_HABILES,
    AccionRetencion,
    AsignacionSecretariaMedico,
    ComprobanteRetencion,
    PagoReservaTurno,
    RetencionTurnoCBU,
)
from movil.tests.test_turnos_m05 import (
    BASE,
    CBU_OK,
    CBU_OK_2,
    _at,
    _congelar,
    _cotizar,
    _entorno,
    _img,
    _movil,
    _paciente,
    _reservar,
    _retener,
    _secretaria,
    _sin_tecnico,
    _subir,
    _user,
    _web,
    avisos,  # noqa: F401  (fixture)
    flag_on,  # noqa: F401  (fixture)
)
from pacientes.models import Paciente
from turnos.models import Recurso, Turno

pytestmark = pytest.mark.django_db


def _en_revision(env, dni, hh=9, mm=0, color=(200, 220, 240)):
    u, p = _paciente(dni)
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], hh, mm))
    assert _subir(c, ret['id'], _img(color=color)).status_code == 201
    return u, p, c, ret['id']


def _confirmar(cli, rid, ref):
    return cli.post(f'{BASE}/{rid}/confirmar/', {'referencia': ref}, format='json')


def _envolver(monkeypatch, objetivo, nombre, antes):
    """Ejecuta ``antes()`` y luego la función original (simula una carrera)."""
    original = getattr(objetivo, nombre)

    def envuelta(*args, **kwargs):
        antes()
        return original(*args, **kwargs)

    monkeypatch.setattr(objetivo, nombre, envuelta)


# ============================================================ 1) cerrojos PostgreSQL

def test_cerrojos_sin_join_y_en_orden(flag_on, monkeypatch):
    env = _entorno('LCK')
    _, p, _, rid = _en_revision(env, 'M05B-LCK')
    # El Meta.ordering de Medico agrega un LEFT JOIN aun sin select_related: es lo que
    # PostgreSQL rechaza con FOR UPDATE (control de que la prueba detecta la regresión).
    assert 'JOIN' in str(Medico.objects.filter(pk=env['medico'].pk).order_by(*Medico._meta.ordering).query)

    with transaction.atomic(), CaptureQueriesContext(connection) as q:
        ret = svc._bloquear(p.pk, env['medico'].pk, env['recurso'].pk, rid)
    assert ret.pk == rid and ret.especialidad_id == env['medico'].especialidad_id
    cerrojos = [x['sql'] for x in q.captured_queries[:4]]
    for sql in cerrojos:
        assert 'JOIN' not in sql.upper(), sql
        if connection.vendor == 'postgresql':
            assert 'FOR UPDATE OF' in sql.upper(), sql
    tablas = ('pacientes_paciente', 'medicos_medico', 'turnos_recurso', 'movil_retencionturnocbu')
    for sql, tabla in zip(cerrojos, tablas):
        assert tabla in sql, sql

    orden = []
    original = ret_mod.bloquear_fila
    monkeypatch.setattr(
        ret_mod, 'bloquear_fila', lambda m, pk: orden.append(m.__name__) or original(m, pk),
    )
    with transaction.atomic():
        svc._bloquear(p.pk, env['medico'].pk, env['recurso'].pk, rid)
    assert orden == ['Paciente', 'Medico', 'Recurso', 'RetencionTurnoCBU']


def test_bloquear_paciente_sin_join(flag_on):
    from turnos.paciente_reserva import bloquear_paciente

    _, p = _paciente('M05B-LCKP')
    with transaction.atomic(), CaptureQueriesContext(connection) as q:
        assert bloquear_paciente(p).pk == p.pk
    assert len(q.captured_queries) == 1 and 'JOIN' not in q.captured_queries[0]['sql'].upper()


# ============================================================ 2) unicidad CBU + referencia

def test_referencia_unica_por_cbu_entre_profesionales_y_titulares(flag_on):
    env_a = _entorno('SHA', cbu=CBU_OK)
    env_b = _entorno('SHB', cbu=CBU_OK)  # otro profesional, MISMA cuenta
    env_b['cfg'].cbu_titular = 'Otro Titular Ficticio'
    env_b['cfg'].save()
    env_c = _entorno('SHC', cbu=CBU_OK_2)  # otra cuenta
    _, _, _, ra = _en_revision(env_a, 'M05B-SHA')
    _, _, _, rb = _en_revision(env_b, 'M05B-SHB')
    _, _, _, rc = _en_revision(env_c, 'M05B-SHC')
    assert (
        RetencionTurnoCBU.objects.get(pk=ra).destino_hash
        != RetencionTurnoCBU.objects.get(pk=rb).destino_hash
    )
    assert _confirmar(_movil(env_a['user'].username), ra, 'COMP-777').status_code == 200
    r = _confirmar(_movil(env_b['user'].username), rb, 'comp 777')
    assert r.status_code == 409 and r.data['code'] == 'referencia_usada'
    _sin_tecnico(r)
    assert CBU_OK not in str(r.data) and 'Titular' not in str(r.data)
    obj = RetencionTurnoCBU.objects.get(pk=rb)
    assert obj.estado == 'EN_REVISION' and obj.turno_id is None and obj.pago_id is None
    # En otra cuenta la misma referencia sí vale.
    assert _confirmar(_movil(env_c['user'].username), rc, 'COMP-777').status_code == 200

    # Corrección del titular de la misma cuenta: la referencia sigue usada.
    env_a['cfg'].cbu_titular = 'Titular Corregido Ficticio'
    env_a['cfg'].save()
    _, _, _, rd = _en_revision(env_a, 'M05B-SHD', hh=11)
    r = _confirmar(_movil(env_a['user'].username), rd, 'COMP-777')
    assert r.status_code == 409 and r.data['code'] == 'referencia_usada'


@pytest.mark.parametrize('segunda', ['COMP777', 'comp-777', ' C-O-M-P 7 7 7 ', 'COMP--777'])
def test_referencia_misma_clave_en_distintas_representaciones(flag_on, segunda):
    env_a = _entorno('RPA', cbu=CBU_OK)
    env_b = _entorno('RPB', cbu=CBU_OK)
    _, _, _, ra = _en_revision(env_a, 'M05B-RPA')
    _, _, _, rb = _en_revision(env_b, 'M05B-RPB')
    medico_a = _movil(env_a['user'].username)
    assert _confirmar(medico_a, ra, 'COMP-777').status_code == 200
    obj = RetencionTurnoCBU.objects.get(pk=ra)
    # Presentación/conciliación con guiones; clave canónica solo [A-Z0-9].
    assert obj.referencia_transferencia == 'COMP-777' and obj.referencia_clave == 'COMP777'
    assert PagoReservaTurno.objects.get(pk=obj.pago_id).referencia == 'COMP-777'
    r = _confirmar(_movil(env_b['user'].username), rb, segunda)
    assert r.status_code == 409 and r.data['code'] == 'referencia_usada'
    assert segunda.strip() not in str(r.data) and CBU_OK not in str(r.data)
    _sin_tecnico(r)
    # Reintento de la MISMA cuenta/retención con otra representación: idempotente.
    r = _confirmar(medico_a, ra, segunda)
    assert r.status_code == 200 and r.data['aplicada'] is False
    assert PagoReservaTurno.objects.count() == 1 and Turno.objects.count() == 1
    # Otra referencia en la ya confirmada: rechazo sin cambios.
    r = _confirmar(medico_a, ra, 'OTRA-1')
    assert r.status_code == 409 and r.data['code'] == 'estado_invalido'


@pytest.mark.parametrize('ref', ['----', ' - - - - ', '-', '', 'AB-C', 'ÑAND-1', 'A_B_C_D', 'X' * 41])
def test_referencia_vacia_o_de_solo_separadores_se_rechaza(flag_on, ref):
    env = _entorno(f'RV{abs(hash(ref)) % 9973}')
    _, _, _, rid = _en_revision(env, f'M05B-RV{abs(hash(ref)) % 9973}')
    r = _confirmar(_movil(env['user'].username), rid, ref)
    assert r.status_code == 400 and r.data['code'] in ('referencia_invalida', 'datos_invalidos')
    _sin_tecnico(r)
    obj = RetencionTurnoCBU.objects.get(pk=rid)
    assert obj.estado == 'EN_REVISION' and obj.referencia_clave == '' and not PagoReservaTurno.objects.exists()


def test_clave_referencia_canonica():
    assert svc.clave_referencia('comp 777') == svc.clave_referencia('COMP-777') == 'COMP777'
    assert svc.normalizar_referencia(' op123-456 ') == 'OP123-456'
    for mala in ('----', '- -', 'AB-'):
        with pytest.raises(svc.ReservaError):
            svc.normalizar_referencia(mala)


def test_constraint_bd_cbu_referencia(flag_on):
    """Directo en BD: misma cuenta + misma clave → IntegrityError; otra cuenta sí."""
    env_a = _entorno('CNA', cbu=CBU_OK)
    env_b = _entorno('CNB', cbu=CBU_OK)
    env_c = _entorno('CNC', cbu=CBU_OK_2)
    _, _, _, ra = _en_revision(env_a, 'M05B-CNA')
    _, _, _, rb = _en_revision(env_b, 'M05B-CNB')
    _, _, _, rc = _en_revision(env_c, 'M05B-CNC')
    RetencionTurnoCBU.objects.filter(pk=ra).update(referencia_transferencia='REF-BD-1', referencia_clave='REFBD1')
    with pytest.raises(IntegrityError), transaction.atomic():
        # Otra representación de presentación, misma clave canónica.
        RetencionTurnoCBU.objects.filter(pk=rb).update(referencia_transferencia='REFBD1', referencia_clave='REFBD1')
    RetencionTurnoCBU.objects.filter(pk=rc).update(referencia_transferencia='REF-BD-1', referencia_clave='REFBD1')
    # Clave vacía (sin confirmar) no participa de la unicidad.
    assert RetencionTurnoCBU.objects.filter(cbu=CBU_OK, referencia_clave='').count() == 1
    names = {c.name for c in RetencionTurnoCBU._meta.constraints}
    assert 'ret_cbu_referencia_uniq_cbu' in names and 'ret_cbu_referencia_uniq_cuenta' not in names
    uniq = next(c for c in RetencionTurnoCBU._meta.constraints if c.name == 'ret_cbu_referencia_uniq_cbu')
    assert tuple(uniq.fields) == ('cbu', 'referencia_clave')


# ============================================================ 3) confirmar bajo cerrojo

def test_confirmar_revalida_tope_de_especialidad_sin_perder_cobro(flag_on, avisos):
    env = _entorno('TOP')
    env_2 = _entorno('TOP2', especialidad=env['medico'].especialidad, dias_adelante=9)
    u, p, _, rid = _en_revision(env, 'M05B-TOP')
    # Mientras tanto, otra consulta de la MISMA especialidad entra por otro canal.
    otro = Turno.objects.create(
        paciente=p, medico=env_2['medico'], recurso=env_2['recurso'],
        fecha_hora_inicio=_at(env_2['dia'], 9), fecha_hora_fin=_at(env_2['dia'], 9, 20),
        estado='CONFIRMADO',
    )
    medico_c = _movil(env['user'].username)
    r = _confirmar(medico_c, rid, 'TOP-1')
    assert r.status_code == 409 and r.data['code'] == 'conflicto_especialidad'
    assert 'especialidad' in r.data['detail'] and 'pago no se pierde' in r.data['detail']
    assert p.apellido not in str(r.data) and p.dni not in str(r.data)
    # Error mínimo: sin datos personales ni bancarios.
    assert set(r.data) == {'id', 'estado', 'detail', 'code'}
    assert r.data['id'] == rid and r.data['estado'] == 'EN_REVISION'
    assert CBU_OK not in str(r.data) and 'TOP-1' not in str(r.data)
    _sin_tecnico(r)
    obj = RetencionTurnoCBU.objects.get(pk=rid)
    assert obj.estado == 'EN_REVISION' and obj.turno_id is None and obj.comprobantes.count() == 1
    assert not PagoReservaTurno.objects.exists()
    assert Turno.objects.filter(paciente=p).count() == 1
    assert AccionRetencion.objects.filter(retencion=obj, tipo='CONFLICTO').exists()
    # Resuelto el otro turno, se confirma (solo se excluye la PROPIA retención).
    Turno.objects.filter(pk=otro.pk).update(estado='CANCELADO')
    r = _confirmar(medico_c, rid, 'TOP-1')
    assert r.status_code == 200 and r.data['aplicada'] is True
    assert _confirmar(medico_c, rid, 'TOP-1').data['aplicada'] is False  # reintento idempotente
    assert PagoReservaTurno.objects.filter(paciente=p).count() == 1
    assert Turno.objects.filter(paciente=p, estado='CONFIRMADO').count() == 1  # el otro, cancelado
    assert AccionRetencion.objects.filter(retencion=obj, tipo='CONFIRMACION').count() == 1


def test_confirmar_no_crea_turno_en_el_pasado(flag_on, monkeypatch):
    env = _entorno('PAS')
    _, p, _, rid = _en_revision(env, 'M05B-PAS')
    inicio = _at(env['dia'], 9)
    _congelar(monkeypatch, inicio + timedelta(minutes=1))
    r = _confirmar(_movil(env['user'].username), rid, 'PAS-1')
    assert r.status_code == 409 and r.data['code'] == 'horario_pasado'
    obj = RetencionTurnoCBU.objects.get(pk=rid)
    assert obj.estado == 'EN_REVISION' and not Turno.objects.filter(paciente=p).exists()
    assert not PagoReservaTurno.objects.exists()


# ============================================================ 3) retener bajo cerrojo

@pytest.mark.parametrize('cambio', ['franja', 'recurso', 'tipo_recurso', 'vinculo', 'usuario'])
def test_retener_relee_bajo_cerrojo(flag_on, monkeypatch, cambio):
    env = _entorno(f'RL{cambio[:4]}')
    u, p = _paciente(f'M05B-RL-{cambio[:4]}')
    c = _movil(u.username)
    token = _cotizar(c, env, _at(env['dia'], 9)).data['cotizacion']

    def cambiar():
        if cambio == 'franja':
            type(env['horario']).objects.filter(pk=env['horario'].pk).update(activo=False)
        elif cambio == 'recurso':
            Recurso.objects.filter(pk=env['recurso'].pk).update(activo=False)
        elif cambio == 'tipo_recurso':
            Recurso.objects.filter(pk=env['recurso'].pk).update(tipo_recurso='SALA_PROCEDIMIENTO')
        elif cambio == 'vinculo':
            Paciente.objects.filter(pk=p.pk).update(user=None)
        else:
            type(u).objects.filter(pk=u.pk).update(is_active=False)

    _envolver(monkeypatch, svc, '_bloquear', cambiar)
    r = _retener(c, token)
    assert r.status_code in (400, 401, 403, 409), r.data
    assert not RetencionTurnoCBU.objects.exists()
    _sin_tecnico(r)


def test_retener_exige_recotizar_si_cambia_cobertura_no_atendida(flag_on):
    from movil.models import ReglaCoberturaConsulta
    from pacientes.tests.os_helpers import os_ref

    env = _entorno('NA')
    u, p = _paciente('M05B-NA', obra='OSDE', afiliado='77', plan='210')
    c = _movil(u.username)
    d = _cotizar(c, env, _at(env['dia'], 9)).data
    assert d['cobertura_no_atendida'] is False
    ReglaCoberturaConsulta.objects.create(configuracion=env['cfg'], obra_social=os_ref('OSDE'), no_atiende=True)
    r = _retener(c, d['cotizacion'])
    assert r.status_code == 409 and r.data['code'] == 'recotizar'
    assert not RetencionTurnoCBU.objects.exists()


def test_anticipacion_maxima_sin_desborde_e_informada(flag_on):
    env = _entorno('OVF')
    u, p = _paciente('M05B-OVF')
    c = _movil(u.username)
    # TURNOS-M06c: el plazo son días hábiles; las horas legadas (aun extremas) no deciden.
    env['cfg'].anticipacion_minima_horas = ANTICIPACION_LIMITE_TECNICO_HORAS
    env['cfg'].anticipacion_minima_dias_habiles = ANTICIPACION_MAX_DIAS_HABILES
    env['cfg'].save()
    r = c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}')
    assert r.status_code == 200 and r.data['slots'] == []
    assert r.data['anticipacion_minima_dias_habiles'] == ANTICIPACION_MAX_DIAS_HABILES
    assert r.data['fecha_minima_reserva'] > env['dia'].isoformat()
    r = _cotizar(c, env, _at(env['dia'], 9))
    assert r.status_code == 400 and r.data['code'] == 'anticipacion_minima'
    _sin_tecnico(r)
    env['cfg'].anticipacion_minima_dias_habiles = 2
    env['cfg'].save()
    r = c.get(f'{BASE}/medicos/{env["medico"].pk}/slots/?fecha={env["dia"]}')
    assert r.data['anticipacion_minima_dias_habiles'] == 2 and r.data['slots']


# ============================================================ 4) separación en otros canales

def _alta_sec(sec, p, env, hh, mm=0, **extra):
    return _web(sec).post('/api/turnos/', {
        'paciente_id': p.pk, 'medico_id': env['medico'].pk, 'recurso_id': env['recurso'].pk,
        'fecha_hora_inicio': _at(env['dia'], hh, mm).isoformat(),
        'fecha_hora_fin': _at(env['dia'], hh, mm + 20).isoformat(), **extra,
    }, format='json')


def test_alta_secretaria_con_estado_disponible_no_elude_separacion(flag_on):
    env_a, env_b = _entorno('DSA'), _entorno('DSB')
    u, p = _paciente('M05B-DS')
    _reservar(_movil(u.username), env_a, _at(env_a['dia'], 9))
    sec = _user('sec-ds', 'secretaria')
    r = _alta_sec(sec, p, env_b, 9, 20, estado='DISPONIBLE')
    assert r.status_code == 400 and 'minutos' in str(r.data)
    assert not Turno.objects.filter(paciente=p).exists()
    # Sin regla de especialidad móvil en este canal: otra hora del mismo médico/especialidad.
    r = _alta_sec(sec, p, env_a, 11)
    assert r.status_code == 201, r.data
    assert r.data['estado'] == 'CONFIRMADO'


def test_alta_secretaria_revalida_dentro_del_atomic(flag_on, monkeypatch):
    import turnos.paciente_reserva as pr

    env_a, env_b = _entorno('RCA'), _entorno('RCB')
    u, p = _paciente('M05B-RC')
    token = svc.cotizar(p, horario_id=env_a['horario'].pk, inicio=_at(env_a['dia'], 9))['cotizacion']
    v = svc.condiciones.VERSION

    def retencion_concurrente():
        if not RetencionTurnoCBU.objects.filter(paciente=p).exists():
            svc.retener(u, p, cotizacion=token, acepta_condiciones=True, condiciones_version=v)

    # La reserva CBU entra después de validar el serializer y antes del cerrojo. En una
    # sola conexión (SQLite/transacción de test) se crea dentro del atomic del alta y se
    # revierte con él: aquí solo se prueba que la revalidación ocurre DENTRO del atomic.
    # La persistencia de la retención de OTRA conexión se prueba con dos transacciones
    # reales en test_turnos_m05_concurrencia.py (PostgreSQL).
    _envolver(monkeypatch, pr, 'bloquear_paciente', retencion_concurrente)
    r = _alta_sec(_user('sec-rc', 'secretaria'), p, env_b, 9, 20)
    assert r.status_code == 400 and 'minutos' in str(r.data)
    _sin_tecnico(r)
    assert not Turno.objects.filter(paciente=p).exists()


def test_patch_cambio_de_paciente_valida_separacion(flag_on):
    env_a, env_b = _entorno('PTA'), _entorno('PTB')
    u, p = _paciente('M05B-PT')
    _, otro = _paciente('M05B-PT-O')
    _reservar(_movil(u.username), env_a, _at(env_a['dia'], 9))
    sec = _user('sec-pt', 'secretaria')
    r = _alta_sec(sec, otro, env_b, 9, 20)
    assert r.status_code == 201, r.data
    r = _web(sec).patch(f'/api/turnos/{r.data["id"]}/', {'paciente_id': p.pk}, format='json')
    assert r.status_code == 400 and 'minutos' in str(r.data)
    assert not Turno.objects.filter(paciente=p).exists()


def test_portal_bloquea_paciente_y_respeta_retenciones(flag_on, monkeypatch):
    import turnos.paciente_reserva as pr

    env_a, env_b = _entorno('POA'), _entorno('POB')
    u, p = _paciente('M05B-PO')
    _reservar(_movil(u.username), env_a, _at(env_a['dia'], 9))
    llamadas = []
    _envolver(monkeypatch, pr, 'bloquear_paciente', lambda: llamadas.append('paciente'))
    r = _web(u).post('/api/turnos/reservar-horario/', {
        'horario_id': env_b['horario'].pk, 'inicio': _at(env_b['dia'], 9, 20).isoformat(),
    }, format='json')
    assert r.status_code == 400 and 'minutos' in str(r.data)
    assert llamadas and not Turno.objects.filter(paciente=p).exists()


def test_reprogramacion_staff_bloquea_paciente_antes_que_agenda(flag_on, monkeypatch):
    import medicos.agenda as agenda
    import turnos.paciente_reserva as pr
    from turnos import turno_estado

    env = _entorno('RPS')
    _, p = _paciente('M05B-RPS')
    sec = _user('sec-rps', 'secretaria')
    r = _alta_sec(sec, p, env, 9)
    assert r.status_code == 201, r.data
    turno = Turno.objects.get(pk=r.data['id'])
    orden = []
    _envolver(monkeypatch, pr, 'bloquear_paciente', lambda: orden.append('paciente'))
    _envolver(monkeypatch, agenda, 'validar_reserva', lambda: orden.append('agenda'))
    with transaction.atomic():
        turno_estado.reprogramar_turno(
            turno, actor=sec, fecha_hora_inicio=_at(env['dia'], 11),
            fecha_hora_fin=_at(env['dia'], 11, 20), motivo='Cambio de horario',
        )
    assert orden and orden[0] == 'paciente' and 'agenda' in orden


def _datos_form(turno, **cambios):
    from django.forms.models import model_to_dict
    from django.utils import timezone

    from turnos.admin import TurnoForm

    valores = model_to_dict(turno, fields=list(TurnoForm.base_fields))
    valores.update(cambios)
    data = {}
    for k, v in valores.items():
        if k in ('fecha_hora_inicio', 'fecha_hora_fin'):
            lv = timezone.localtime(v) if v else None
            data[f'{k}_0'] = lv.date().isoformat() if lv else ''
            data[f'{k}_1'] = lv.strftime('%H:%M') if lv else ''
        elif isinstance(v, bool):
            if v:
                data[k] = 'on'
        elif v is None:
            data[k] = ''
        else:
            data[k] = v
    return data


def test_admin_activar_turno_sin_cambio_de_franja_y_sin_fin(flag_on):
    from turnos.admin import TurnoForm

    env = _entorno('ADM')
    _, otro = _paciente('M05B-ADM-O')
    inicio = _at(env['dia'], 9)
    cancelado = Turno.objects.create(
        paciente=otro, medico=env['medico'], recurso=env['recurso'], fecha_hora_inicio=inicio,
        fecha_hora_fin=inicio + timedelta(minutes=20), estado='CANCELADO',
    )
    u, p = _paciente('M05B-ADM')
    _reservar(_movil(u.username), env, inicio)  # el horario quedó retenido
    form = TurnoForm(data=_datos_form(cancelado, estado='CONFIRMADO'), instance=cancelado)
    assert not form.is_valid() and 'ocupado' in str(form.errors)
    form = TurnoForm(
        data=_datos_form(cancelado, estado='CONFIRMADO', fecha_hora_fin=None), instance=cancelado,
    )
    assert not form.is_valid() and 'ocupado' in str(form.errors)
    # Control: otro horario libre sí se activa (el resto del formulario es válido) y el fin
    # se deriva de la duración del médico.
    libre = _at(env['dia'], 11)
    form = TurnoForm(
        data=_datos_form(cancelado, estado='CONFIRMADO', fecha_hora_inicio=libre, fecha_hora_fin=None),
        instance=cancelado,
    )
    assert form.is_valid(), form.errors
    assert form.cleaned_data['fecha_hora_fin'] > libre
    assert Turno.objects.get(pk=cancelado.pk).estado == 'CANCELADO'


# ============================================================ 5) descarte, versión, mis reservas

def test_descarte_solo_con_comprobante_en_revision_o_correccion(flag_on, monkeypatch):
    env = _entorno('DSC')
    u, p = _paciente('M05B-DSC')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    medico_c = _movil(env['user'].username)
    r = medico_c.post(f'{BASE}/{ret["id"]}/descartar/', {'motivo': 'No llegó la transferencia'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'estado_invalido'
    obj = RetencionTurnoCBU.objects.get(pk=ret['id'])
    _congelar(monkeypatch, obj.vence_en + timedelta(seconds=1))
    r = medico_c.post(f'{BASE}/{ret["id"]}/descartar/', {'motivo': 'No llegó la transferencia'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'estado_invalido'
    obj.refresh_from_db()
    assert obj.estado == 'PENDIENTE_COMPROBANTE' and not obj.acciones.filter(tipo='DESCARTE').exists()
    monkeypatch.undo()
    _, _, _, rid = _en_revision(_entorno('DSC2'), 'M05B-DSC2')
    medico2 = _movil(RetencionTurnoCBU.objects.get(pk=rid).medico.user.username)
    r = medico2.post(f'{BASE}/{rid}/descartar/', {'motivo': 'Transferencia inexistente'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'DESCARTADA'
    r = medico2.post(f'{BASE}/{rid}/descartar/', {'motivo': 'Transferencia inexistente'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'DESCARTADA'  # reintento


@pytest.mark.parametrize('version', ['²', '0', '-1', ' 1', '1.0', '99999999', '32768', 'x', ''])
def test_version_de_comprobante_invalida_sin_error_tecnico(flag_on, version):
    env = _entorno(f'VER{abs(hash(version)) % 9973}')
    _, _, _, rid = _en_revision(env, f'M05B-VER{abs(hash(version)) % 9973}')
    medico_c = _movil(env['user'].username)
    r = medico_c.get(f'{BASE}/{rid}/comprobante/', {'version': version})
    assert r.status_code == 400 and r.data['code'] == 'datos_invalidos'
    _sin_tecnico(r)
    assert medico_c.get(f'{BASE}/{rid}/comprobante/', {'version': '1'}).status_code == 200


def test_mis_reservas_siempre_incluye_las_vigentes(flag_on):
    env = _entorno('MIS')
    u, p, c, rid = _en_revision(env, 'M05B-MIS')
    base = RetencionTurnoCBU.objects.get(pk=rid)
    copias = []
    for i in range(svc.MAX_HISTORICO_PACIENTE + 10):
        o = RetencionTurnoCBU(**{
            f.attname: getattr(base, f.attname) for f in base._meta.concrete_fields if f.name != 'id'
        })
        o.cotizacion_hash = f'{i:064d}'
        o.estado = 'DESCARTADA'
        o.creado_en = base.creado_en + timedelta(minutes=i + 1)
        copias.append(o)
    RetencionTurnoCBU.objects.bulk_create(copias)
    reservas = c.get(f'{BASE}/').data['reservas']
    ids = [x['id'] for x in reservas]
    assert rid in ids and len(ids) == svc.MAX_HISTORICO_PACIENTE + 1
    assert next(x for x in reservas if x['id'] == rid)['estado'] == 'EN_REVISION'


# ============================================================ 6) bandeja, revocaciones, avisos

def test_bandeja_solo_cola_operativa_y_descargas_de_secretaria(flag_on):
    env = _entorno('BAN', ubicacion='CEHTA')
    sec = _secretaria('sec-ban', env['medico'], sedes=['CEHTA'])
    _, _, _, r1 = _en_revision(env, 'M05B-BAN1')
    _, _, _, r2 = _en_revision(env, 'M05B-BAN2', hh=11, color=(3, 4, 5))
    medico_c, sec_c = _movil(env['user'].username), _movil(sec.username)
    assert _confirmar(medico_c, r1, 'BAN-1').status_code == 200
    for cli in (medico_c, sec_c):
        assert [x['id'] for x in cli.get(f'{BASE}/verificacion/').data['reservas']] == [r2]
        for estado in ('CONFIRMADA', 'DESCARTADA', 'PENDIENTE_COMPROBANTE', 'VENCIDA'):
            r = cli.get(f'{BASE}/verificacion/', {'estado': estado})
            assert r.status_code == 400 and r.data['code'] == 'datos_invalidos'
    assert sec_c.get(f'{BASE}/{r1}/comprobante/').status_code == 404  # histórico: no
    assert sec_c.get(f'{BASE}/{r2}/comprobante/').status_code == 200
    assert medico_c.get(f'{BASE}/{r1}/comprobante/').status_code == 200  # dueño


@pytest.mark.parametrize('revocacion', ['baja_usuario', 'cambio_rol', 'cambio_sede', 'medico_sin_usuario'])
def test_revocaciones_releidas_bajo_cerrojo(flag_on, monkeypatch, revocacion):
    env = _entorno(f'RV{revocacion[:6]}', ubicacion='CEHTA')
    _, _, _, rid = _en_revision(env, f'M05B-RV-{revocacion[:6]}')
    if revocacion in ('baja_usuario', 'cambio_sede'):
        actor = _secretaria(f'sec-{revocacion[:6]}', env['medico'], sedes=['CEHTA'])
    else:
        actor = env['user']
    cli = _movil(actor.username)
    User = type(actor)

    def revocar():
        if revocacion == 'baja_usuario':
            User.objects.filter(pk=actor.pk).update(is_active=False)
        elif revocacion == 'cambio_rol':
            User.objects.filter(pk=actor.pk).update(rol='paciente')
        elif revocacion == 'cambio_sede':
            User.objects.filter(pk=actor.pk).update(sedes=['ICPL'])
        else:
            Medico.objects.filter(pk=env['medico'].pk).update(user=None)

    _envolver(monkeypatch, svc, '_bloquear', revocar)
    r = _confirmar(cli, rid, 'REV-1')
    assert r.status_code == 403 and r.data['code'] == 'sin_acceso'
    assert RetencionTurnoCBU.objects.get(pk=rid).estado == 'EN_REVISION'
    assert not PagoReservaTurno.objects.exists()


def test_carga_de_comprobante_en_carrera_con_el_vencimiento(flag_on, monkeypatch):
    env = _entorno('CVE')
    u, p = _paciente('M05B-CVE')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    vence = RetencionTurnoCBU.objects.get(pk=ret['id']).vence_en
    reloj = {'t': vence - timedelta(seconds=1)}
    monkeypatch.setattr(ret_mod, 'ahora', lambda: reloj['t'])
    # La solicitud llega antes del vencimiento pero el cerrojo se obtiene después.
    _envolver(monkeypatch, svc, '_bloquear', lambda: reloj.update(t=vence + timedelta(microseconds=1)))
    r = _subir(c, ret['id'])
    assert r.status_code == 409 and r.data['code'] == 'vencida'
    assert not ComprobanteRetencion.objects.exists()
    assert RetencionTurnoCBU.objects.get(pk=ret['id']).estado == 'PENDIENTE_COMPROBANTE'


def test_avisos_revalidan_destinatario_y_estado(flag_on, avisos, django_capture_on_commit_callbacks):
    from movil.alertas_pagos import verificadores_user_ids

    env = _entorno('AVI')
    sec = _secretaria('sec-avi', env['medico'])
    u, p = _paciente('M05B-AVI')
    c = _movil(u.username)
    ret = _reservar(c, env, _at(env['dia'], 9))
    # Aviso obsoleto: se resolvió antes del envío post-commit.
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        assert _subir(c, ret['id']).status_code == 201
    RetencionTurnoCBU.objects.filter(pk=ret['id']).update(estado='DESCARTADA')
    for cb in callbacks:
        cb()
    assert not [a for a in avisos if a['data'].get('tipo') == 'reserva_cbu_nuevo_comprobante']
    RetencionTurnoCBU.objects.filter(pk=ret['id']).update(estado='EN_REVISION')

    obj = RetencionTurnoCBU.objects.select_related('medico', 'medico__user', 'recurso').get(pk=ret['id'])
    assert set(verificadores_user_ids(obj)) == {env['user'].pk, sec.pk}
    type(env['user']).objects.filter(pk=env['user'].pk).update(is_active=False)
    obj = RetencionTurnoCBU.objects.select_related('medico', 'medico__user', 'recurso').get(pk=ret['id'])
    assert verificadores_user_ids(obj) == [sec.pk]
    type(env['user']).objects.filter(pk=env['user'].pk).update(is_active=True, rol='paciente')
    obj = RetencionTurnoCBU.objects.select_related('medico', 'medico__user', 'recurso').get(pk=ret['id'])
    assert verificadores_user_ids(obj) == [sec.pk]

    # Paciente dado de baja: no se le envía el aviso de corrección.
    type(u).objects.filter(pk=u.pk).update(is_active=False)
    sec_c = _movil(sec.username)
    with django_capture_on_commit_callbacks(execute=True):
        r = sec_c.post(f'{BASE}/{ret["id"]}/corregir/', {'motivo': 'No se lee el importe'}, format='json')
    assert r.status_code == 200
    assert not [a for a in avisos if a['data'].get('tipo') == 'reserva_cbu_correccion']
    assert AsignacionSecretariaMedico.objects.filter(secretaria=sec, activo=True).exists()
    assert Decimal(RetencionTurnoCBU.objects.get(pk=ret['id']).importe) == Decimal('10000.00')
