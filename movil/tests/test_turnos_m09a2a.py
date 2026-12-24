"""TURNOS-M09a2a: servicio interno de caja PRESENCIAL (sin API, pantallas ni agenda).

Datos ficticios. La concurrencia real está al final (solo PostgreSQL; se salta en SQLite).
"""
from __future__ import annotations

import threading
from datetime import datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import connection, transaction
from django.utils import timezone

from auditoria.models import AuditEvent
from estudios.models import (
    EstudioComplementario,
    HistorialTurnoSesionActividad,
    MedicoTipoEstudio,
    SesionActividad,
    TipoEstudioComplementario,
    TipoEstudioSala,
)
from medicos.models import Especialidad, Medico
from movil import caja
from movil import caja_presencial as cp
from movil import retenciones as ret_mod
from movil.models import (
    AsignacionSecretariaMedico,
    CobroPrestacionCaja,
    CondicionGarantiaCaja,
    CuentaPrestacionCaja,
    MovimientoCaja,
    PagoReservaTurno,
)
from movil.tests.test_turnos_m05 import _paciente, _secretaria, _user
from pacientes.models import Paciente
from turnos.models import HistorialReprogramacionTurno, Recurso, Turno

pytestmark = pytest.mark.django_db

CLAVE = 'OP-0000-0001'


@pytest.fixture
def on(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    settings.MOBILE_PUSH_ENABLED = False
    return settings


def _inicio(dias=3, hh=10):
    dia = timezone.localdate() + timedelta(days=dias)
    return timezone.make_aware(datetime.combine(dia, time(hh)))


def _turno(paciente, medico, recurso, *, dias=3, estado='RESERVADO', origen='PRESENCIAL',
           modalidad='PARTICULAR', **extra):
    ini = _inicio(dias)
    return Turno.objects.create(
        paciente=paciente, medico=medico, recurso=recurso, fecha_hora_inicio=ini,
        fecha_hora_fin=ini + timedelta(minutes=20), estado=estado, origen=origen,
        modalidad_cobertura=modalidad, **extra,
    )


def _consulta(tag, *, modalidad='PARTICULAR', ubicacion='CEHTA', tipo_recurso='CONSULTORIO', **kw):
    u = _user(f'doc-{tag}', 'medico')
    m = Medico.objects.create(
        user=u, nombre='Doc', apellido=tag, matricula=f'M9A2-{tag}',
        especialidad=Especialidad.objects.create(nombre=f'Esp {tag}'),
    )
    rec = Recurso.objects.create(
        nombre=f'Rec {tag}', ubicacion=ubicacion, tipo_recurso=tipo_recurso, activo=True,
    )
    _, p = _paciente(f'M9A2{tag}')
    t = _turno(p, m, rec, modalidad=modalidad, **kw)
    return SimpleNamespace(user=u, medico=m, recurso=rec, paciente=p, turno=t)


def _estudio(tag, *, modalidad='PARTICULAR', prestador=True, sala=True):
    env = _consulta(tag, modalidad=modalidad, tipo_recurso='SALA_PROCEDIMIENTO')
    tipo = TipoEstudioComplementario.objects.create(nombre=f'Eco {tag}', practica='IMAGEN_US')
    if prestador:
        MedicoTipoEstudio.objects.create(medico=env.medico, tipo_estudio=tipo)
    if sala:
        TipoEstudioSala.objects.create(tipo_estudio=tipo, recurso=env.recurso)
    e = EstudioComplementario.objects.create(
        paciente=env.paciente, tipo_estudio=tipo, estado='CONFIRMADO', turno=env.turno,
    )
    s, _ = SesionActividad.objects.get_or_create(estudio=e, numero_sesion=1)
    SesionActividad.objects.filter(pk=s.pk).update(turno=env.turno, estado_sesion='PROGRAMADA')
    env.estudio, env.sesion, env.tipo = e, SesionActividad.objects.get(pk=s.pk), tipo
    return env


def _reprogramar(t, *, dias=5, **cambios):
    datos = dict(paciente_id=t.paciente_id, medico_id=t.medico_id, recurso_id=t.recurso_id,
                 origen=t.origen, modalidad_cobertura=t.modalidad_cobertura)
    datos.update(cambios)
    ini = _inicio(dias)
    nuevo = Turno.objects.create(fecha_hora_inicio=ini, fecha_hora_fin=ini + timedelta(minutes=20),
                                 estado='RESERVADO', **datos)
    Turno.objects.filter(pk=t.pk).update(estado='CANCELADO')
    HistorialReprogramacionTurno.objects.create(turno_anterior=t, turno_nuevo=nuevo, motivo='prueba')
    return nuevo


def _reprogramar_sesion(env, *, dias=6):
    viejo = env.sesion.turno
    ini = _inicio(dias)
    nuevo = Turno.objects.create(
        paciente_id=viejo.paciente_id, medico_id=viejo.medico_id, recurso_id=viejo.recurso_id,
        fecha_hora_inicio=ini, fecha_hora_fin=ini + timedelta(minutes=20), estado='RESERVADO',
        origen=viejo.origen, modalidad_cobertura=viejo.modalidad_cobertura,
    )
    Turno.objects.filter(pk=viejo.pk).update(estado='CANCELADO')
    SesionActividad.objects.filter(pk=env.sesion.pk).update(turno=nuevo)
    EstudioComplementario.objects.filter(pk=env.estudio.pk).update(turno=nuevo)
    HistorialTurnoSesionActividad.objects.create(
        sesion=env.sesion, turno_anterior=viejo, turno_nuevo=nuevo, motivo='prueba',
    )
    return nuevo


def _codigo(fn, *args, **kwargs):
    with pytest.raises(cp.CajaPresencialError) as exc:
        fn(*args, **kwargs)
    return exc.value.code


def _sin_escrituras():
    assert not CuentaPrestacionCaja.objects.exists()
    assert not CobroPrestacionCaja.objects.exists()
    assert not MovimientoCaja.objects.exists()


# ============================================================ apagado por defecto

def test_apagado_por_defecto_sin_efectos(settings):
    assert not hasattr(settings, 'CAJA_PRESENCIAL_ENABLED') or not settings.CAJA_PRESENCIAL_ENABLED
    env = _consulta('OFF')
    assert _codigo(cp.resumen, env.user, env.turno.pk) == 'caja_apagada'
    assert _codigo(cp.fijar_valor, env.user, env.turno.pk, '100.00') == 'caja_apagada'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '100.00', CLAVE) == 'caja_apagada'
    assert _codigo(
        cp.configurar_garantia, env.user, consulta_habilitada=True, consulta_importe='10.00',
        estudio_habilitada=False, estudio_importe=None, version=0,
    ) == 'caja_apagada'
    _sin_escrituras()
    assert not CondicionGarantiaCaja.objects.exists()


# ============================================================ particular: valor, seña y saldo

def test_particular_valor_sena_y_saldo_al_llegar(on):
    env = _consulta('PAR')
    r = cp.resumen(env.user, env.turno.pk)
    assert r['cuenta_abierta'] is False and r['saldo'] is None
    assert not CuentaPrestacionCaja.objects.exists()  # leer no abre la cuenta

    r = cp.fijar_valor(env.user, env.turno.pk, '15000.00')
    assert r['importe_total'] == '15000.00' and r['saldo'] == '15000.00' and r['cobrado'] == '0.00'
    assert cp.fijar_valor(env.user, env.turno.pk, Decimal('15000.00'))['importe_total'] == '15000.00'
    assert _codigo(cp.fijar_valor, env.user, env.turno.pk, '15000.01') == 'valor_ya_fijado'

    r = cp.registrar_cobro(env.user, env.turno.pk, '5000.00', 'SENA-0000-01')
    assert r['creado'] and r['saldo'] == '10000.00' and r['cobros'][0]['concepto'] == 'SENA'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '10000.01', 'SALDO-000-01') == 'supera_saldo'
    r = cp.registrar_cobro(env.user, env.turno.pk, '10000.00', 'SALDO-000-01')
    assert r['saldo'] == '0.00' and r['cobrado'] == '15000.00' and r['cobros'][1]['concepto'] == 'SALDO'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '0.01', 'EXTRA-000-01') == 'supera_saldo'

    movs = list(MovimientoCaja.objects.order_by('id'))
    assert [m.tipo for m in movs] == ['COBRO_CAJA', 'COBRO_CAJA']
    for m in movs:
        assert m.medio == 'EFECTIVO' and m.origen == 'CAJA' and m.pago_id_origen is None
        assert m.retencion_id is None and m.sede == 'CEHTA' and m.sede_certeza == 'CONFIRMADA'
        assert m.clave_origen.startswith('CAJA-PRES-') and m.actor_usuario_id == env.user.pk
        assert m.turno_id_origen == env.turno.pk and m.paciente_id_origen == env.paciente.pk
        assert m.recurso_id_origen == env.recurso.pk and m.medico_id == env.medico.pk
    assert not PagoReservaTurno.objects.exists()  # nunca se usa ni se genera


def test_cobro_total_y_sin_valor(on):
    env = _consulta('TOT')
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '10.00', CLAVE) == 'sin_valor'
    assert not MovimientoCaja.objects.exists()
    cp.fijar_valor(env.user, env.turno.pk, '10.00')
    r = cp.registrar_cobro(env.user, env.turno.pk, '10.00', CLAVE)
    assert r['cobros'][0]['concepto'] == 'TOTAL' and r['saldo'] == '0.00'


@pytest.mark.parametrize('valor', [
    10.5, True, None, '0', '-1.00', '10.001', 'abc', 'NaN', 'Infinity', '99999999999.00', Decimal('1.234'),
])
def test_importes_invalidos(on, valor):
    env = _consulta('IMP')
    assert _codigo(cp.fijar_valor, env.user, env.turno.pk, valor) == 'importe_invalido'
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, valor, CLAVE) == 'importe_invalido'
    assert not MovimientoCaja.objects.exists()


# ============================================================ idempotencia y claves

def test_reintento_misma_clave_tras_medianoche_y_reprogramacion(on, monkeypatch):
    env = _consulta('IDEM')
    cp.fijar_valor(env.user, env.turno.pk, '300.00')
    r1 = cp.registrar_cobro(env.user, env.turno.pk, '100.00', CLAVE)
    manana = ret_mod.ahora() + timedelta(days=1)
    monkeypatch.setattr(ret_mod, 'ahora', lambda: manana)
    nuevo = _reprogramar(env.turno)
    r2 = cp.registrar_cobro(env.user, nuevo.pk, '100.00', CLAVE)
    assert r2['creado'] is False and r2['cobro_id'] == r1['cobro_id']
    assert MovimientoCaja.objects.count() == 1 and CobroPrestacionCaja.objects.count() == 1
    # La deuda y el valor se conservan en la cuenta única de la cadena.
    assert r2['importe_total'] == '300.00' and r2['saldo'] == '200.00'
    assert CuentaPrestacionCaja.objects.get().turno_raiz_id == env.turno.pk
    # El turno sustituido ya no admite cobros.
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '1.00', 'OTRA-0000-01') == 'turno_no_cobrable'


@pytest.mark.parametrize('cambio', ['importe', 'actor', 'garantia'])
def test_misma_clave_otra_operacion_se_rechaza(on, cambio):
    env = _consulta('REU')
    sec = _secretaria('sec-reu', env.medico)
    cp.fijar_valor(env.user, env.turno.pk, '300.00')
    cp.registrar_cobro(env.user, env.turno.pk, '100.00', CLAVE)
    if cambio == 'importe':
        code = _codigo(cp.registrar_cobro, env.user, env.turno.pk, '100.01', CLAVE)
    elif cambio == 'actor':
        code = _codigo(cp.registrar_cobro, sec, env.turno.pk, '100.00', CLAVE)
    else:
        code = _codigo(cp.registrar_garantia, env.user, env.turno.pk, CLAVE)
    assert code == 'clave_reutilizada'
    assert MovimientoCaja.objects.count() == 1


def test_misma_clave_en_otra_prestacion_se_rechaza(on):
    a, b = _consulta('CLA'), _consulta('CLB')
    for env in (a, b):
        cp.fijar_valor(env.user, env.turno.pk, '50.00')
    cp.registrar_cobro(a.user, a.turno.pk, '50.00', CLAVE)
    assert _codigo(cp.registrar_cobro, b.user, b.turno.pk, '50.00', CLAVE) == 'clave_reutilizada'


@pytest.mark.parametrize('clave', ['corta', 'TRF-CBU-RET-12345', 'CAJA-PRES-12345', 'con espacio 1', 'x' * 41, 123, None])
def test_claves_invalidas_o_reservadas(on, clave):
    env = _consulta('CLV')
    cp.fijar_valor(env.user, env.turno.pk, '50.00')
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '10.00', clave) == 'clave_invalida'


def test_prefijos_reservados_en_otros_circuitos_del_libro(on):
    env = _consulta('PRE')
    base = dict(tipo='COBRO_CAJA', medio='EFECTIVO', importe='1.00', medico_id=env.medico.pk,
                sede='CEHTA', sede_certeza='CONFIRMADA')
    for clave in ('CAJA-PRES-OP-0000-0001', 'trf-cbu-ret-1'):
        with pytest.raises(caja.LibroCajaError), transaction.atomic():
            caja.registrar_movimiento(clave_origen=clave, **base)
    with transaction.atomic():
        mov, _ = caja.registrar_movimiento(clave_origen='CAJA-LIBRE-1', **base)
    for clave in ('CAJA-PRES-AJ-1', 'TRF-CBU-RET-AJ'):
        with pytest.raises(caja.LibroCajaError):
            caja.registrar_correccion(mov, tipo='AJUSTE_NEGATIVO', importe='1.00',
                                      motivo='Corrección de prueba', clave_origen=clave)
    assert MovimientoCaja.objects.count() == 1


# ============================================================ turnos no cobrables / ambiguos

@pytest.mark.parametrize('cambio,code', [
    ({'estado': 'CANCELADO'}, 'turno_no_cobrable'),
    ({'estado': 'DISPONIBLE'}, 'turno_no_cobrable'),
    ({'paciente': None}, 'turno_no_cobrable'),
    ({'requiere_aceptacion_paciente': True}, 'turno_no_cobrable'),
    ({'origen': 'TELEFONO'}, 'turno_no_cobrable'),
    ({'origen': 'SISTEMA'}, 'turno_no_cobrable'),
    ({'modalidad_cobertura': ''}, 'prestacion_ambigua'),
    ({'medico': None}, 'prestacion_ambigua'),
    ({'recurso': None}, 'prestacion_ambigua'),
])
def test_estados_no_cobrables(on, cambio, code):
    env = _consulta('EST')
    Turno.objects.filter(pk=env.turno.pk).update(**cambio)
    assert _codigo(cp.abrir_cuenta, env.user, env.turno.pk) in (code, 'sin_permiso')
    _sin_escrituras()


@pytest.mark.parametrize('tipo_recurso', ['EXTRACCIONES', 'GUARDIA', 'QUIROFANO', 'SALA_PROCEDIMIENTO'])
def test_recursos_que_no_son_consulta_ni_estudio_real(on, tipo_recurso):
    env = _consulta(f'R{tipo_recurso[:4]}', tipo_recurso=tipo_recurso)
    assert _codigo(cp.abrir_cuenta, env.user, env.turno.pk) == 'prestacion_ambigua'
    _sin_escrituras()


def test_pago_de_la_app_en_la_cadena_bloquea(on):
    env = _consulta('APP')
    PagoReservaTurno.objects.create(paciente=env.paciente, turno=env.turno, tipo='CONSULTA')
    nuevo = _reprogramar(env.turno)
    assert _codigo(cp.abrir_cuenta, env.user, nuevo.pk) == 'turno_no_cobrable'
    _sin_escrituras()


def test_cadena_con_rama_o_ciclo_se_rechaza(on):
    env = _consulta('RAMA')
    b = _reprogramar(env.turno)
    otro = _turno(env.paciente, env.medico, env.recurso, dias=9)
    HistorialReprogramacionTurno.objects.create(turno_anterior=env.turno, turno_nuevo=otro, motivo='rama')
    assert _codigo(cp.abrir_cuenta, env.user, b.pk) == 'prestacion_ambigua'
    assert _codigo(cp.abrir_cuenta, env.user, otro.pk) == 'prestacion_ambigua'

    env2 = _consulta('CICLO')
    x = _turno(env2.paciente, env2.medico, env2.recurso, dias=8)
    HistorialReprogramacionTurno.objects.create(turno_anterior=x, turno_nuevo=env2.turno, motivo='c')
    HistorialReprogramacionTurno.objects.create(turno_anterior=env2.turno, turno_nuevo=x, motivo='c')
    Turno.objects.filter(pk__in=[x.pk, env2.turno.pk]).update(estado='RESERVADO')
    assert _codigo(cp.abrir_cuenta, env2.user, x.pk) in ('prestacion_ambigua', 'turno_no_cobrable')
    _sin_escrituras()


def test_cadena_larga_no_se_trunca(on, monkeypatch):
    env = _consulta('LARGA')
    t = env.turno
    for i in range(25):
        t = _reprogramar(t, dias=10 + i)
    # La cuenta no se borra (condición congelada): el límite se prueba antes de abrirla.
    limite = cp.LIMITE_CADENA
    monkeypatch.setattr(cp, 'LIMITE_CADENA', 10)
    assert _codigo(cp.abrir_cuenta, env.user, t.pk) == 'prestacion_ambigua'
    assert not CuentaPrestacionCaja.objects.exists()
    monkeypatch.setattr(cp, 'LIMITE_CADENA', limite)
    r = cp.abrir_cuenta(env.user, t.pk)
    assert r['cuenta_abierta']
    assert CuentaPrestacionCaja.objects.get().turno_raiz_id == env.turno.pk


# ============================================================ permisos y sede

def test_secretaria_asignada_cobra_sin_permisos_de_totales(on):
    env = _consulta('SEC')
    sec = _secretaria('sec-ok', env.medico)
    a = AsignacionSecretariaMedico.objects.get(secretaria=sec)
    assert not a.puede_ver_totales and not a.puede_hacer_cierres
    cp.fijar_valor(sec, env.turno.pk, '80.00')
    r = cp.registrar_cobro(sec, env.turno.pk, '80.00', CLAVE)
    assert r['creado'] and MovimientoCaja.objects.get().actor_usuario_id == sec.pk


@pytest.mark.parametrize('quien', [
    'sin_asignar', 'asignacion_inactiva', 'admin_staff', 'laboratorio', 'secretaria_lab',
    'otro_medico', 'paciente', 'inactiva', 'otra_sede',
])
def test_operadores_no_autorizados(on, quien):
    env = _consulta('NOA')
    if quien == 'sin_asignar':
        actor = _secretaria('sec-x', env.medico, asignar=False)
    elif quien == 'asignacion_inactiva':
        actor = _secretaria('sec-x', env.medico)
        AsignacionSecretariaMedico.objects.filter(secretaria=actor).update(activo=False)
    elif quien == 'admin_staff':
        actor = _user('adm-x', 'admin', is_staff=True, is_superuser=True)
    elif quien == 'laboratorio':
        actor = _user('lab-x', 'laboratorio')
        AsignacionSecretariaMedico.objects.create(medico=env.medico, secretaria=actor, activo=True)
    elif quien == 'secretaria_lab':
        actor = _secretaria('seclab-x', env.medico, rol='secretaria_lab')
    elif quien == 'otro_medico':
        actor = _consulta('NOB').user
    elif quien == 'paciente':
        actor = env.paciente.user
    elif quien == 'inactiva':
        actor = _secretaria('sec-x', env.medico)
        type(actor).objects.filter(pk=actor.pk).update(is_active=False)
    else:
        actor = _secretaria('sec-x', env.medico, sedes=['ICPL'])
    assert _codigo(cp.resumen, actor, env.turno.pk) == 'sin_permiso'
    assert _codigo(cp.registrar_cobro, actor, env.turno.pk, '1.00', CLAVE) == 'sin_permiso'
    _sin_escrituras()


@pytest.mark.parametrize('cambio', ['medico_inactivo', 'medico_sin_rol', 'medico_otra_sede', 'usuario_medico_otra_sede'])
def test_prestador_sin_cuenta_vigente_o_de_otra_sede(on, cambio):
    env = _consulta('PRS')
    sec = _secretaria('sec-prs', env.medico)
    User = type(env.user)
    if cambio == 'medico_inactivo':
        User.objects.filter(pk=env.user.pk).update(is_active=False)
    elif cambio == 'medico_sin_rol':
        User.objects.filter(pk=env.user.pk).update(rol='secretaria')
    elif cambio == 'medico_otra_sede':
        Medico.objects.filter(pk=env.medico.pk).update(sedes=['ICPL'])
    else:
        User.objects.filter(pk=env.user.pk).update(sedes=['ICPL'])
    assert _codigo(cp.resumen, sec, env.turno.pk) == 'sin_permiso'


@pytest.mark.parametrize('donde', ['medico', 'operador'])
def test_sedes_corruptas_se_rechazan(on, donde):
    env = _consulta('COR')
    sec = _secretaria('sec-cor', env.medico)
    if donde == 'medico':
        Medico.objects.filter(pk=env.medico.pk).update(sedes=['XXX'])
    else:
        type(sec).objects.filter(pk=sec.pk).update(sedes=['CEHTA', 'NO-SEDE'])
    assert _codigo(cp.resumen, sec, env.turno.pk) == 'sede_invalida'


def test_sedes_validas_coincidentes_y_listas_vacias(on):
    env = _consulta('SED', ubicacion='ICPL')
    Medico.objects.filter(pk=env.medico.pk).update(sedes=['ICPL', 'CEHTA'])
    sec = _secretaria('sec-sed', env.medico, sedes=['ICPL'])
    assert cp.resumen(sec, env.turno.pk)['sede'] == 'ICPL'


def test_revocacion_mientras_espera_el_cerrojo_gana(on, monkeypatch):
    """Simula en SQLite la revocación que se confirma mientras se espera al médico."""
    from medicos.models import Medico as M

    env = _consulta('REV')
    sec = _secretaria('sec-rev', env.medico)
    original = ret_mod.bloquear_fila

    def bloquear(modelo, pk):
        if modelo is M:
            AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)
        return original(modelo, pk)

    monkeypatch.setattr(ret_mod, 'bloquear_fila', bloquear)
    assert _codigo(cp.registrar_cobro, sec, env.turno.pk, '1.00', CLAVE) == 'sin_permiso'
    _sin_escrituras()


def test_baja_de_secretaria_tambien_al_reintentar(on):
    env = _consulta('BAJA')
    sec = _secretaria('sec-baja', env.medico)
    cp.fijar_valor(sec, env.turno.pk, '20.00')
    cp.registrar_cobro(sec, env.turno.pk, '10.00', CLAVE)
    AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)
    assert _codigo(cp.registrar_cobro, sec, env.turno.pk, '10.00', CLAVE) == 'sin_permiso'
    assert _codigo(cp.resumen, sec, env.turno.pk) == 'sin_permiso'


# ============================================================ cambios materiales y fusión

@pytest.mark.parametrize('cambio', ['medico', 'sede', 'paciente', 'modalidad'])
def test_cambio_material_tras_abrir_la_cuenta(on, cambio):
    env = _consulta('MAT')
    cp.fijar_valor(env.user, env.turno.pk, '40.00')
    if cambio == 'medico':
        otro = _consulta('MAT2')
        Turno.objects.filter(pk=env.turno.pk).update(medico=otro.medico)
        actor = otro.user
    elif cambio == 'sede':
        Recurso.objects.filter(pk=env.recurso.pk).update(ubicacion='ICPL')
        actor = env.user
    elif cambio == 'paciente':
        _, p2 = _paciente('M9A2MAT-OTRO')
        Turno.objects.filter(pk=env.turno.pk).update(paciente=p2)
        actor = env.user
    else:
        Turno.objects.filter(pk=env.turno.pk).update(modalidad_cobertura='OBRA_SOCIAL')
        actor = env.user
    assert _codigo(cp.registrar_cobro, actor, env.turno.pk, '1.00', CLAVE) == 'cambio_material'
    assert not MovimientoCaja.objects.exists()


def test_reprogramacion_a_otro_medico_no_cobra(on):
    env = _consulta('RMED')
    cp.fijar_valor(env.user, env.turno.pk, '40.00')
    otro = _consulta('RMED2')
    nuevo = _reprogramar(env.turno, medico_id=otro.medico.pk)
    assert _codigo(cp.registrar_cobro, otro.user, nuevo.pk, '1.00', CLAVE) == 'cambio_material'


def test_fusion_de_pacientes_conserva_cuenta_y_dato_historico(on):
    from pacientes.fusion import ejecutar_fusion

    env = _consulta('FUS')
    cp.fijar_valor(env.user, env.turno.pk, '90.00')
    cp.registrar_cobro(env.user, env.turno.pk, '30.00', CLAVE)
    cons = Paciente.objects.create(nombre='Conserva', apellido='Ficticio', dni='M9A2FUSC')
    dup_id = env.paciente.pk
    ejecutar_fusion(conservar_id=cons.pk, duplicado_id=dup_id)
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.paciente_id == cons.pk and cuenta.paciente_id_origen == dup_id
    assert MovimientoCaja.objects.get().paciente_id_origen == dup_id  # histórico intacto
    r = cp.registrar_cobro(env.user, env.turno.pk, '60.00', 'POSFUSION-01')
    assert r['saldo'] == '0.00' and MovimientoCaja.objects.latest('id').paciente_id_origen == cons.pk


# ============================================================ rollback y auditoría

def test_rollback_total_si_falla_el_libro(on, monkeypatch):
    env = _consulta('RB')

    def romper(**kw):
        raise RuntimeError('db')

    monkeypatch.setattr(caja, 'registrar_cobro_presencial', romper)
    cp.fijar_valor(env.user, env.turno.pk, '10.00')
    with pytest.raises(RuntimeError):
        cp.registrar_cobro(env.user, env.turno.pk, '10.00', CLAVE)
    assert CuentaPrestacionCaja.objects.get().importe_total == Decimal('10.00')
    assert not CobroPrestacionCaja.objects.exists() and not MovimientoCaja.objects.exists()

    env2 = _consulta('RB2', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(env2.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    with pytest.raises(RuntimeError):
        cp.registrar_garantia(env2.user, env2.turno.pk, CLAVE)
    assert not CuentaPrestacionCaja.objects.filter(medico=env2.medico).exists()  # ni la cuenta


def test_auditoria_sin_importes_ni_datos_personales(on, django_capture_on_commit_callbacks):
    env = _consulta('AUD')
    with django_capture_on_commit_callbacks(execute=True):
        cp.fijar_valor(env.user, env.turno.pk, '12345.67')
    with django_capture_on_commit_callbacks(execute=True):
        cp.registrar_cobro(env.user, env.turno.pk, '2345.67', CLAVE)
    eventos = AuditEvent.objects.filter(action__startswith='CAJA_')
    assert {'CAJA_PRESENCIAL_CUENTA_ABIERTA', 'CAJA_PRESENCIAL_VALOR_FIJADO',
            'CAJA_PRESENCIAL_COBRO', 'CAJA_MOVIMIENTO_REGISTRADO'} <= set(eventos.values_list('action', flat=True))
    texto = ' '.join(str(e.metadata) + str(e.entity_repr) for e in eventos)
    for prohibido in ('12345', '2345', env.paciente.dni, env.paciente.apellido, CLAVE):
        assert prohibido not in texto


def test_errores_sin_detalles_tecnicos(on):
    env = _consulta('ERR')
    with pytest.raises(cp.CajaPresencialError) as exc:
        cp.registrar_cobro(env.user, env.turno.pk, '1.00', CLAVE)
    msg = exc.value.message
    for palabra in ('Traceback', 'Integrity', 'ENABLED', env.paciente.dni, str(env.turno.pk)):
        assert palabra not in msg


# ============================================================ obra social: garantía

def test_garantia_solo_la_configura_el_medico_titular(on):
    env = _consulta('GCF', modalidad='OBRA_SOCIAL')
    sec = _secretaria('sec-gcf', env.medico)
    kw = dict(consulta_habilitada=True, consulta_importe='500.00', estudio_habilitada=False,
              estudio_importe=None, version=0)
    assert _codigo(cp.configurar_garantia, sec, **kw) == 'sin_permiso'
    adm = _user('adm-gcf', 'admin', is_staff=True, is_superuser=True)
    assert _codigo(cp.configurar_garantia, adm, **kw) == 'sin_permiso'
    assert _codigo(cp.configurar_garantia, env.user, **{**kw, 'consulta_importe': None}) == 'datos_invalidos'
    assert _codigo(cp.configurar_garantia, env.user, **{**kw, 'consulta_habilitada': 'si'}) == 'datos_invalidos'
    cond = cp.configurar_garantia(env.user, **kw)
    assert cond.version == 1 and cond.medico_id == env.medico.pk
    assert _codigo(cp.configurar_garantia, env.user, **kw) == 'version_desactualizada'


def test_garantia_apagada_por_defecto(on):
    env = _consulta('GOFF', modalidad='OBRA_SOCIAL')
    assert _codigo(cp.registrar_garantia, env.user, env.turno.pk, CLAVE) == 'garantia_no_aplica'
    _sin_escrituras()  # el rechazo revierte también la apertura de la cuenta
    assert cp.abrir_cuenta(env.user, env.turno.pk)['garantia'] == {'estado': 'NO_APLICA', 'importe': None}


def test_garantia_congelada_unica_y_separada_del_ingreso(on):
    env = _consulta('GAR', modalidad='OBRA_SOCIAL')
    sec = _secretaria('sec-gar', env.medico)
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    r = cp.abrir_cuenta(sec, env.turno.pk)
    assert r['garantia'] == {'estado': 'ACORDADA', 'importe': '500.00'}
    # El médico cambia la configuración: la cuenta ya tomada no cambia.
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='900.00',
                           estudio_habilitada=False, estudio_importe=None, version=1)
    assert _codigo(cp.fijar_valor, sec, env.turno.pk, '100.00') == 'no_particular'
    assert _codigo(cp.registrar_cobro, sec, env.turno.pk, '100.00', CLAVE) == 'no_particular'
    r = cp.registrar_garantia(sec, env.turno.pk, CLAVE)
    assert r['creado'] and r['garantia'] == {'estado': 'PENDIENTE_RESOLUCION', 'importe': '500.00'}
    assert r['cobrado'] == '0.00' and r['importe_total'] is None  # no es ingreso de la consulta
    assert cp.registrar_garantia(sec, env.turno.pk, CLAVE)['creado'] is False
    assert _codigo(cp.registrar_garantia, sec, env.turno.pk, 'OTRA-GAR-0001') == 'garantia_ya_cobrada'
    mov = MovimientoCaja.objects.get()
    assert mov.tipo == 'GARANTIA_COBRADA' and mov.importe == Decimal('500.00') and mov.medio == 'EFECTIVO'
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.garantia_resolucion_id is None  # devolución/pérdida no se ejecutan acá
    assert not MovimientoCaja.objects.filter(tipo__in=['DEVOLUCION_GARANTIA', 'PERDIDA']).exists()


def test_garantia_nueva_configuracion_aplica_a_cuentas_nuevas(on):
    env = _consulta('GNV', modalidad='OBRA_SOCIAL')
    cp.abrir_cuenta(env.user, env.turno.pk)  # sin garantía al abrir
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    assert _codigo(cp.registrar_garantia, env.user, env.turno.pk, CLAVE) == 'garantia_no_aplica'
    otro = _turno(env.paciente, env.medico, env.recurso, dias=12, modalidad='OBRA_SOCIAL')
    assert cp.registrar_garantia(env.user, otro.pk, CLAVE)['garantia']['importe'] == '500.00'


# ============================================================ estudios por sesión

def test_estudio_cuenta_por_sesion_y_reprogramacion(on):
    env = _estudio('ES1')
    cp.fijar_valor(env.user, env.turno.pk, '700.00')
    cp.registrar_cobro(env.user, env.turno.pk, '200.00', CLAVE)
    nuevo = _reprogramar_sesion(env)
    r = cp.registrar_cobro(env.user, nuevo.pk, '500.00', 'ES1-SALDO-01')
    assert r['tipo_prestacion'] == 'ESTUDIO' and r['saldo'] == '0.00'
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.sesion_id == env.sesion.pk and cuenta.turno_raiz_id is None
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '1.00', 'ES1-VIEJO-01') == 'turno_no_cobrable'


def test_estudio_garantia_obra_social(on):
    env = _estudio('ESG', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(env.user, consulta_habilitada=False, consulta_importe=None,
                           estudio_habilitada=True, estudio_importe='1500.00', version=0)
    r = cp.registrar_garantia(env.user, env.turno.pk, CLAVE)
    assert r['garantia'] == {'estado': 'PENDIENTE_RESOLUCION', 'importe': '1500.00'}


@pytest.mark.parametrize('falla', ['prestador', 'sala', 'anulado', 'sesion_pendiente', 'paciente', 'procedimiento'])
def test_estudio_sin_vinculos_validos_se_rechaza(on, falla):
    env = _estudio(f'EF{falla[:3]}', prestador=falla != 'prestador', sala=falla != 'sala')
    if falla == 'anulado':
        EstudioComplementario.objects.filter(pk=env.estudio.pk).update(estado='ANULADO')
    elif falla == 'sesion_pendiente':
        SesionActividad.objects.filter(pk=env.sesion.pk).update(estado_sesion='PENDIENTE')
    elif falla == 'paciente':
        _, p2 = _paciente(f'M9A2EF-{falla}')
        EstudioComplementario.objects.filter(pk=env.estudio.pk).update(paciente=p2)
    elif falla == 'procedimiento':
        EstudioComplementario.objects.filter(pk=env.estudio.pk).update(tipo_actividad='PROCEDIMIENTO')
    assert _codigo(cp.abrir_cuenta, env.user, env.turno.pk) == 'prestacion_ambigua'
    _sin_escrituras()


def test_estudio_no_confunde_dos_sesiones_de_una_orden(on):
    env = _estudio('ES2')
    EstudioComplementario.objects.filter(pk=env.estudio.pk).update(permite_multi_sesion=True)
    s2 = SesionActividad.objects.create(estudio=env.estudio, numero_sesion=2)
    t2 = _turno(env.paciente, env.medico, env.recurso, dias=14)
    SesionActividad.objects.filter(pk=s2.pk).update(turno=t2, estado_sesion='PROGRAMADA')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.fijar_valor(env.user, t2.pk, '200.00')
    assert CuentaPrestacionCaja.objects.count() == 2
    assert set(CuentaPrestacionCaja.objects.values_list('sesion_id', flat=True)) == {env.sesion.pk, s2.pk}
    # Un historial que mezcla turnos de otra sesión es ambiguo.
    HistorialTurnoSesionActividad.objects.create(sesion=s2, turno_anterior=None, turno_nuevo=env.turno, motivo='x')
    assert _codigo(cp.resumen, env.user, env.turno.pk) == 'prestacion_ambigua'


def test_consulta_no_se_deduce_de_un_turno_de_estudio(on):
    env = _estudio('ES3')
    SesionActividad.objects.filter(pk=env.sesion.pk).update(turno=None)
    Recurso.objects.filter(pk=env.recurso.pk).update(tipo_recurso='CONSULTORIO')
    # El espejo del estudio sigue apuntando al turno: no es una consulta.
    assert _codigo(cp.abrir_cuenta, env.user, env.turno.pk) == 'prestacion_ambigua'


# ============================================================ concurrencia real (PostgreSQL)

pg = pytest.mark.skipif(connection.vendor != 'postgresql', reason='concurrencia real solo en PostgreSQL')


def _en_hilo(fn, resultados, *args):
    from django.db import connections

    try:
        resultados.append(('ok', fn(*args)))
    except cp.CajaPresencialError as exc:
        resultados.append(('error', exc.code))
    except Exception as exc:  # noqa: BLE001
        resultados.append(('excepcion', type(exc).__name__))
    finally:
        connections.close_all()


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_claves_distintas_no_cobran_dos_veces_el_saldo(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('PGC')
    sec = _secretaria('sec-pgc', env.medico)
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    res = []
    hilos = [
        threading.Thread(target=_en_hilo, args=(cp.registrar_cobro, res, env.user, env.turno.pk, '100.00', 'PG-CLAVE-A1')),
        threading.Thread(target=_en_hilo, args=(cp.registrar_cobro, res, sec, env.turno.pk, '100.00', 'PG-CLAVE-B1')),
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r[0] for r in res) == ['error', 'ok'], res
    assert [r[1] for r in res if r[0] == 'error'] == ['supera_saldo']
    assert MovimientoCaja.objects.count() == 1 and CobroPrestacionCaja.objects.count() == 1


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_misma_clave_concurrente_un_solo_cobro(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('PGM')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    res = []
    hilos = [
        threading.Thread(target=_en_hilo, args=(cp.registrar_cobro, res, env.user, env.turno.pk, '40.00', 'PG-MISMA-01'))
        for _ in range(2)
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert [r[0] for r in res] == ['ok', 'ok'], res
    assert {r[1]['cobro_id'] for r in res} == {CobroPrestacionCaja.objects.get().pk}
    assert MovimientoCaja.objects.count() == 1


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_garantia_concurrente_una_sola(settings):
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('PGG', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    res = []
    hilos = [
        threading.Thread(target=_en_hilo, args=(cp.registrar_garantia, res, env.user, env.turno.pk, f'PG-GAR-{i}000'))
        for i in range(2)
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r[0] for r in res) == ['error', 'ok'], res
    assert MovimientoCaja.objects.filter(tipo='GARANTIA_COBRADA').count() == 1


@pg
@pytest.mark.django_db(transaction=True)
def test_pg_revocacion_concurrente_mientras_espera(settings):
    """La revocación (views_configuracion) toma el cerrojo del médico primero; el cobro espera y la ve."""
    settings.CAJA_PRESENCIAL_ENABLED = True
    env = _consulta('PGR')
    sec = _secretaria('sec-pgr', env.medico)
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    tomado, liberar, res = threading.Event(), threading.Event(), []

    def revocar():
        from django.db import connections

        try:
            with transaction.atomic():
                ret_mod.bloquear_fila(Medico, env.medico.pk)
                AsignacionSecretariaMedico.objects.filter(secretaria=sec).update(activo=False)
                tomado.set()
                liberar.wait(5)
        finally:
            connections.close_all()

    h1 = threading.Thread(target=revocar)
    h1.start()
    assert tomado.wait(5)
    h2 = threading.Thread(target=_en_hilo, args=(cp.registrar_cobro, res, sec, env.turno.pk, '10.00', 'PG-REV-0001'))
    h2.start()
    h2.join(0.5)
    assert h2.is_alive()  # espera el cerrojo del médico
    liberar.set()
    h1.join()
    h2.join()
    assert res == [('error', 'sin_permiso')]
    assert not MovimientoCaja.objects.exists()


# ============================================================ revisión: vínculo inmutable (ORM)

def _cobrada_completa(tag='INM'):
    """Cuenta de 100 con cobros de 25 y 75 (saldo 0)."""
    env = _consulta(tag)
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.registrar_cobro(env.user, env.turno.pk, '25.00', 'PRIMERO-0001')
    cp.registrar_cobro(env.user, env.turno.pk, '75.00', 'SEGUNDO-0001')
    primero, segundo = CobroPrestacionCaja.objects.order_by('id')
    return env, primero, segundo


def _sin_cambios(env, primero, segundo):
    assert list(CobroPrestacionCaja._base_manager.order_by('id').values_list('pk', 'importe')) == [
        (primero.pk, Decimal('25.00')), (segundo.pk, Decimal('75.00')),
    ]
    r = cp.resumen(env.user, env.turno.pk)
    assert r['saldo'] == '0.00' and r['cobrado'] == '100.00'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '24.00', 'EXTRA-00024') == 'supera_saldo'
    assert MovimientoCaja.objects.count() == 2


def _operaciones_bloqueadas(primero, segundo):
    M = CobroPrestacionCaja
    cuenta = primero.cuenta
    clon = dict(cuenta=cuenta, movimiento=primero.movimiento, concepto='SENA', importe=Decimal('1.00'),
                clave_operacion=primero.clave_operacion, turno_id_origen=primero.turno_id_origen,
                actor_usuario_id=primero.actor_usuario_id, creado_en=primero.creado_en)
    return {
        'objects_update': lambda: M.objects.filter(pk=primero.pk).update(importe=Decimal('1.00')),
        'base_update': lambda: M._base_manager.filter(pk=primero.pk).update(importe=Decimal('1.00')),
        'default_update': lambda: M._default_manager.filter(pk=primero.pk).update(importe=Decimal('1.00')),
        'base_delete': lambda: M._base_manager.filter(pk=segundo.pk).delete(),
        'objects_delete': lambda: M.objects.filter(pk=segundo.pk).delete(),
        'relacion_delete': lambda: cuenta.cobros.all().delete(),
        'relacion_update': lambda: cuenta.cobros.update(importe=Decimal('1.00')),
        'raw_delete': lambda: M._base_manager.filter(pk=segundo.pk)._raw_delete(M.objects.db),
        'bulk_update': lambda: M.objects.bulk_update(
            [M(pk=primero.pk, importe=Decimal('1.00'))], ['importe'],
        ),
        'bulk_upsert': lambda: M.objects.bulk_create(
            [M(**clon)], update_conflicts=True, unique_fields=['clave_operacion'], update_fields=['importe'],
        ),
        'update_or_create': lambda: M.objects.update_or_create(pk=primero.pk, defaults={'importe': 1}),
        'instancia_save': lambda: (setattr(primero, 'importe', Decimal('1.00')), primero.save()),
        'instancia_delete': lambda: segundo.delete(),
        'pk_existente': lambda: M(pk=primero.pk, **clon).save(),
        'create_pk_existente': lambda: M.objects.create(pk=primero.pk, **clon),
    }


@pytest.mark.parametrize('operacion', [
    'objects_update', 'base_update', 'default_update', 'base_delete', 'objects_delete',
    'relacion_delete', 'relacion_update', 'raw_delete', 'bulk_update', 'bulk_upsert',
    'update_or_create', 'instancia_save', 'instancia_delete', 'pk_existente', 'create_pk_existente',
])
def test_vinculo_inmutable_en_orm(on, operacion):
    """Reproducción de la revisión: alterar o borrar vínculos no crea deuda falsa."""
    env, primero, segundo = _cobrada_completa(f'I{operacion[:6]}')
    fn = _operaciones_bloqueadas(primero, segundo)[operacion]
    with pytest.raises(ValueError), transaction.atomic():
        fn()
    _sin_cambios(env, CobroPrestacionCaja.objects.get(pk=primero.pk), segundo)


@pg
def test_pg_vinculo_inmutable_con_sql_directo(on):
    env, primero, segundo = _cobrada_completa('PGSQL')
    from django.db import DatabaseError

    sentencias = [
        ('UPDATE movil_cobroprestacioncaja SET importe = 1 WHERE id = %s', [primero.pk]),
        ('DELETE FROM movil_cobroprestacioncaja WHERE id = %s', [segundo.pk]),
        (
            'INSERT INTO movil_cobroprestacioncaja (id, concepto, importe, clave_operacion, '
            'turno_id_origen, actor_usuario_id, creado_en, cuenta_id, movimiento_id) '
            'SELECT id, concepto, 1, clave_operacion, turno_id_origen, actor_usuario_id, creado_en, '
            'cuenta_id, movimiento_id FROM movil_cobroprestacioncaja WHERE id = %s '
            'ON CONFLICT (id) DO UPDATE SET importe = 1',
            [primero.pk],
        ),
    ]
    for sql, params in sentencias:
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql, params)
    _sin_cambios(env, primero, segundo)


# ============================================================ revisión: integridad del enlace

def _asiento(env, *, clave='MANUAL-00001', importe='25.00', tipo='COBRO_CAJA', medico_id=None,
             sede='CEHTA', turno_id=None, actor=None):
    with transaction.atomic():
        mov, _ = caja.registrar_cobro_presencial(
            clave_operacion=clave, tipo=tipo, importe=importe, medico_id=medico_id or env.medico.pk,
            sede=sede, paciente_id_origen=env.paciente.pk, turno_id_origen=turno_id or env.turno.pk,
            recurso_id_origen=env.recurso.pk, actor=actor or env.user,
        )
    return mov


def _vinculo(cuenta, mov, **cambios):
    datos = dict(
        cuenta=cuenta, movimiento=mov, concepto='SENA', importe=mov.importe,
        clave_operacion=mov.clave_origen[len(caja.PREFIJO_PRESENCIAL):],
        turno_id_origen=mov.turno_id_origen, actor_usuario_id=mov.actor_usuario_id,
        creado_en=ret_mod.ahora(),
    )
    datos.update(cambios)
    return CobroPrestacionCaja.objects.create(**datos)


def _cuenta_sintetica(env, **campos):
    """Cuenta ficticia por inserción inicial (nunca se modifica una cuenta existente)."""
    datos = dict(
        tipo_prestacion='CONSULTA', modalidad=env.turno.modalidad_cobertura, turno_raiz=env.turno,
        paciente=env.paciente, paciente_id_origen=env.paciente.pk, medico=env.medico,
        sede=env.recurso.ubicacion, creado_por_usuario_id=env.user.pk, creado_en=ret_mod.ahora(),
    )
    datos.update(campos)
    return CuentaPrestacionCaja.objects.create(**datos)


def _inconsistente(env, turno_id=None):
    t = turno_id or env.turno.pk
    antes = MovimientoCaja.objects.count()
    assert _codigo(cp.resumen, env.user, t) == 'inconsistencia'
    assert _codigo(cp.registrar_cobro, env.user, t, '1.00', 'NUEVO-000001') == 'inconsistencia'
    assert MovimientoCaja.objects.count() == antes


@pytest.mark.parametrize('falla', [
    'importe', 'concepto_garantia', 'tipo_garantia', 'clave', 'medico', 'sede', 'actor',
    'turno_vinculo', 'otro_turno', 'sin_vinculo', 'asiento_ajeno', 'supera_valor', 'total_y_sena',
])
def test_enlace_inconsistente_se_rechaza(on, falla):
    env = _consulta(f'INC{falla[:5]}')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cuenta = CuentaPrestacionCaja.objects.get()
    if falla == 'importe':
        _vinculo(cuenta, _asiento(env), importe=Decimal('1.00'))
    elif falla == 'concepto_garantia':  # garantía disfrazada de cobro en una particular
        _vinculo(cuenta, _asiento(env), concepto='GARANTIA')
    elif falla == 'tipo_garantia':
        _vinculo(cuenta, _asiento(env, tipo='GARANTIA_COBRADA'))
    elif falla == 'clave':
        _vinculo(cuenta, _asiento(env), clave_operacion='OTRACLAVE-01')
    elif falla == 'medico':
        _vinculo(cuenta, _asiento(env, medico_id=_consulta('INCOTRO').medico.pk))
    elif falla == 'sede':
        _vinculo(cuenta, _asiento(env, sede='ICPL'))
    elif falla == 'actor':
        otro = _user('inc-actor', 'secretaria')
        _vinculo(cuenta, _asiento(env, actor=otro), actor_usuario_id=env.user.pk)
    elif falla == 'turno_vinculo':
        ajeno = _turno(env.paciente, env.medico, env.recurso, dias=20)
        _vinculo(cuenta, _asiento(env), turno_id_origen=ajeno.pk)
    elif falla == 'otro_turno':  # cobro de un turno fuera de la cadena
        ajeno = _turno(env.paciente, env.medico, env.recurso, dias=20)
        _vinculo(cuenta, _asiento(env, turno_id=ajeno.pk))
    elif falla == 'sin_vinculo':  # asiento presencial de la cadena sin vínculo (vínculo borrado)
        _asiento(env)
    elif falla == 'asiento_ajeno':  # vínculo a un asiento de caja genérico
        with transaction.atomic():
            mov, _ = caja.registrar_movimiento(
                clave_origen='LIBRE-000001', tipo='COBRO_CAJA', medio='EFECTIVO', importe='25.00',
                medico_id=env.medico.pk, sede='CEHTA', sede_certeza='CONFIRMADA',
                turno_id_origen=env.turno.pk, actor=env.user,
            )
        _vinculo(cuenta, mov, clave_operacion='LIBRE-000001')
    elif falla == 'supera_valor':
        _vinculo(cuenta, _asiento(env, importe='150.00'))
    else:
        _vinculo(cuenta, _asiento(env, importe='100.00'), concepto='TOTAL')
        _vinculo(cuenta, _asiento(env, clave='MANUAL-00002', importe='1.00'), concepto='SENA')
    _inconsistente(env)


def test_cobro_de_otra_cuenta_bloquea_ambas(on):
    a, b = _consulta('OCA'), _consulta('OCB')
    for env in (a, b):
        cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cuenta_b = CuentaPrestacionCaja.objects.get(medico=b.medico)
    # Asiento del turno de A (mismo médico/sede que B para aislar el cruce de cuenta).
    mov = _asiento(a, medico_id=b.medico.pk, actor=b.user)
    _vinculo(cuenta_b, mov)
    _inconsistente(a)  # asiento de su cadena vinculado a otra cuenta
    _inconsistente(b)  # vínculo a un turno ajeno a su cadena


def test_asiento_presencial_sin_cuenta_bloquea(on):
    env = _consulta('SINCTA')
    _asiento(env)
    _inconsistente(env)
    assert not CuentaPrestacionCaja.objects.exists()


@pytest.mark.parametrize('falla', ['estado_sin_asiento', 'asiento_sin_estado', 'importe'])
def test_garantia_incoherente_se_rechaza(on, falla):
    env = _consulta(f'GIN{falla[:4]}', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    if falla == 'asiento_sin_estado':
        cp.abrir_cuenta(env.user, env.turno.pk)
        cuenta = CuentaPrestacionCaja.objects.get()
        _vinculo(cuenta, _asiento(env, tipo='GARANTIA_COBRADA', importe='500.00'), concepto='GARANTIA')
    else:
        # Datos inconsistentes por inserción inicial ficticia (la cuenta ya no se altera por lote).
        cuenta = _cuenta_sintetica(
            env, garantia_estado='PENDIENTE_RESOLUCION', garantia_importe=Decimal('500.00'),
            garantia_condicion_version=1,
        )
        if falla == 'importe':
            _vinculo(cuenta, _asiento(env, tipo='GARANTIA_COBRADA', importe='400.00'), concepto='GARANTIA')
    assert _codigo(cp.resumen, env.user, env.turno.pk) == 'inconsistencia'
    assert _codigo(cp.registrar_garantia, env.user, env.turno.pk, 'GAR-NUEVA-01') == 'inconsistencia'


def test_saldo_sale_del_asiento_y_la_garantia_no_es_ingreso(on):
    env = _consulta('DERIV')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    r = cp.registrar_cobro(env.user, env.turno.pk, '40.00', 'DERIV-00001')
    assert r['cobrado'] == '40.00' and r['saldo'] == '60.00'
    assert r['cobros'][0]['importe'] == str(MovimientoCaja.objects.get().importe)


def test_ajuste_del_libro_no_crea_deuda_nueva(on):
    env = _consulta('AJU')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.registrar_cobro(env.user, env.turno.pk, '100.00', 'AJUSTE-0001')
    caja.registrar_correccion(MovimientoCaja.objects.get(), tipo='AJUSTE_NEGATIVO', importe='100.00',
                              motivo='Corrección de prueba', clave_origen='CORR-AJU-0001', actor=env.user)
    r = cp.resumen(env.user, env.turno.pk)
    assert r['saldo'] == '0.00' and r['cobrado'] == '100.00'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '1.00', 'AJUSTE-0002') == 'supera_saldo'


def test_integridad_mantiene_reprogramaciones_y_fusion(on):
    from pacientes.fusion import ejecutar_fusion

    env = _consulta('INTREP')
    cp.fijar_valor(env.user, env.turno.pk, '90.00')
    cp.registrar_cobro(env.user, env.turno.pk, '30.00', 'INTREP-0001')
    nuevo = _reprogramar(env.turno)
    cons = Paciente.objects.create(nombre='Conserva', apellido='Ficticio', dni='M9A2INTC')
    ejecutar_fusion(conservar_id=cons.pk, duplicado_id=env.paciente.pk)
    assert cp.resumen(env.user, nuevo.pk)['saldo'] == '60.00'
    r = cp.registrar_cobro(env.user, nuevo.pk, '60.00', 'INTREP-0002')
    assert r['saldo'] == '0.00' and len(r['cobros']) == 2

    est = _estudio('INTES')
    cp.fijar_valor(est.user, est.turno.pk, '50.00')
    cp.registrar_cobro(est.user, est.turno.pk, '20.00', 'INTES-00001')
    t2 = _reprogramar_sesion(est)
    assert cp.resumen(est.user, t2.pk)['saldo'] == '30.00'


# ============================================================ revisión: claves con caracteres de control

@pytest.mark.parametrize('clave', [
    f'{CLAVE}\n', f'{CLAVE} ', f' {CLAVE}', f'{CLAVE}\t', f'{CLAVE}\r\n', 'OP-0000\x00-0001', f'{CLAVE}\x0b',
])
def test_clave_con_control_o_espacios_se_rechaza(on, clave):
    env = _consulta('CTRL')
    cp.fijar_valor(env.user, env.turno.pk, '50.00')
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '10.00', clave) == 'clave_invalida'
    gar = _consulta('CTRLG', modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(gar.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    assert _codigo(cp.registrar_garantia, gar.user, gar.turno.pk, clave) == 'clave_invalida'
    assert not MovimientoCaja.objects.exists() and not CobroPrestacionCaja.objects.exists()


# ============================================================ revisión: historial de sesión

def test_historial_sesion_con_ciclo_desconectado_se_rechaza(on):
    env = _estudio('HCIC')
    nuevo = _reprogramar_sesion(env)  # X → Y (Y = turno actual de la sesión)
    a = _turno(env.paciente, env.medico, env.recurso, dias=30)
    b = _turno(env.paciente, env.medico, env.recurso, dias=31)
    for ant, nue in ((a, b), (b, a)):
        HistorialTurnoSesionActividad.objects.create(
            sesion=env.sesion, turno_anterior=ant, turno_nuevo=nue, motivo='ciclo',
        )
    assert _codigo(cp.resumen, env.user, nuevo.pk) == 'prestacion_ambigua'
    assert _codigo(cp.abrir_cuenta, env.user, nuevo.pk) == 'prestacion_ambigua'
    _sin_escrituras()


@pytest.mark.parametrize('caso', ['secuencia_ajena', 'ciclo_con_actual', 'alta_nula_suelta'])
def test_historial_sesion_no_lineal_se_rechaza(on, caso):
    env = _estudio(f'HNL{caso[:4]}')
    nuevo = _reprogramar_sesion(env)
    p = _turno(env.paciente, env.medico, env.recurso, dias=30)
    q = _turno(env.paciente, env.medico, env.recurso, dias=31)
    if caso == 'secuencia_ajena':
        filas = [(p, q)]
    elif caso == 'ciclo_con_actual':
        filas = [(nuevo, env.turno)]
    else:
        filas = [(None, p)]
    for ant, nue in filas:
        HistorialTurnoSesionActividad.objects.create(
            sesion=env.sesion, turno_anterior=ant, turno_nuevo=nue, motivo='x',
        )
    assert _codigo(cp.abrir_cuenta, env.user, nuevo.pk) in ('prestacion_ambigua', 'turno_no_cobrable')
    _sin_escrituras()


def test_historial_sesion_alta_inicial_y_reprogramaciones_validas(on):
    env = _estudio('HOK')
    HistorialTurnoSesionActividad.objects.create(
        sesion=env.sesion, turno_anterior=None, turno_nuevo=env.turno, motivo='alta',
    )
    cp.fijar_valor(env.user, env.turno.pk, '80.00')
    cp.registrar_cobro(env.user, env.turno.pk, '30.00', 'HOK-000001')
    t2 = _reprogramar_sesion(env, dias=7)
    env.sesion.refresh_from_db()
    t3 = _reprogramar_sesion(env, dias=8)
    r = cp.registrar_cobro(env.user, t3.pk, '50.00', 'HOK-000002')
    assert r['saldo'] == '0.00' and t2.pk != t3.pk


# ============================================================ revisión 2: condición congelada de la cuenta

def _cuenta_con_cobros(tag, escenario):
    """Valor 100 y seña 25 (+ saldo 75 en ``sena_saldo``)."""
    env = _consulta(tag)
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.registrar_cobro(env.user, env.turno.pk, '25.00', 'SENA-000025')
    if escenario == 'sena_saldo':
        cp.registrar_cobro(env.user, env.turno.pk, '75.00', 'SALDO-00075')
    return env, CuentaPrestacionCaja.objects.get()


def _valor_intacto(env, escenario):
    cuenta = CuentaPrestacionCaja._base_manager.get()
    assert cuenta.importe_total == Decimal('100.00') and cuenta.modalidad == 'PARTICULAR'
    assert cuenta.sede == 'CEHTA' and cuenta.medico_id == env.medico.pk
    assert cuenta.paciente_id == cuenta.paciente_id_origen == env.paciente.pk
    assert cuenta.turno_raiz_id == env.turno.pk and cuenta.valor_fijado_por_usuario_id == env.user.pk
    r = cp.resumen(env.user, env.turno.pk)
    assert r['importe_total'] == '100.00'
    assert r['saldo'] == ('0.00' if escenario == 'sena_saldo' else '75.00')
    extra = '20.00' if escenario == 'sena_saldo' else '75.01'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, extra, 'EXTRA-00020') == 'supera_saldo'
    assert MovimientoCaja.objects.count() == (2 if escenario == 'sena_saldo' else 1)


def _guardar(cuenta, update_fields=None, **cambios):
    for campo, valor in cambios.items():
        setattr(cuenta, campo, valor)
    cuenta.save(update_fields=update_fields)


def _ataques_cuenta(env, cuenta):
    M = CuentaPrestacionCaja
    clon = {f.attname: getattr(cuenta, f.attname) for f in M._meta.concrete_fields if not f.primary_key}
    clon['importe_total'] = Decimal('120.00')
    sube = {'importe_total': Decimal('120.00')}
    otro = lambda: _consulta('VALOTRO')  # noqa: E731
    return {
        # Reproducción de la revisión: subir el valor por lote tras seña y saldo.
        'objects_update': lambda: M.objects.filter(turno_raiz_id=env.turno.pk).update(**sube),
        'base_update': lambda: M._base_manager.filter(pk=cuenta.pk).update(**sube),
        'default_update': lambda: M._default_manager.filter(pk=cuenta.pk).update(**sube),
        'relacion_update': lambda: env.medico.cuentas_caja_presencial.update(**sube),
        'fusion_mas_valor': lambda: M._base_manager.filter(pk=cuenta.pk).update(
            paciente=env.paciente, importe_total=Decimal('120.00'),
        ),
        'bulk_update': lambda: M.objects.bulk_update(
            [M(pk=cuenta.pk, importe_total=Decimal('120.00'))], ['importe_total'],
        ),
        'update_or_create': lambda: M.objects.update_or_create(pk=cuenta.pk, defaults=sube),
        'bulk_upsert': lambda: M.objects.bulk_create(
            [M(**clon)], update_conflicts=True, unique_fields=['turno_raiz'], update_fields=['importe_total'],
        ),
        'instancia_save': lambda: _guardar(cuenta, importe_total=Decimal('120.00')),
        'save_update_fields': lambda: _guardar(
            cuenta, update_fields=['importe_total'], importe_total=Decimal('120.00'),
        ),
        'pk_existente': lambda: M(pk=cuenta.pk, **clon).save(),
        'create_pk_existente': lambda: M.objects.create(pk=cuenta.pk, **clon),
        'operador_fijacion': lambda: _guardar(cuenta, valor_fijado_por_usuario_id=otro().user.pk),
        'momento_fijacion': lambda: _guardar(
            cuenta, valor_fijado_en=cuenta.valor_fijado_en + timedelta(days=1),
        ),
        'modalidad': lambda: M._base_manager.filter(pk=cuenta.pk).update(modalidad='OBRA_SOCIAL'),
        'sede': lambda: _guardar(cuenta, sede='ICPL'),
        'medico': lambda: _guardar(cuenta, medico_id=otro().medico.pk),
        'titular_original': lambda: _guardar(cuenta, paciente_id_origen=otro().paciente.pk),
        'paciente_por_save': lambda: _guardar(cuenta, paciente_id=otro().paciente.pk),
        'raiz': lambda: _guardar(cuenta, turno_raiz_id=otro().turno.pk),
        'tipo': lambda: _guardar(cuenta, tipo_prestacion='ESTUDIO'),
        'objects_delete': lambda: M.objects.filter(pk=cuenta.pk).delete(),
        'base_delete': lambda: M._base_manager.filter(pk=cuenta.pk).delete(),
        'relacion_delete': lambda: env.paciente.cuentas_caja_presencial.all().delete(),
        'raw_delete': lambda: M._base_manager.filter(pk=cuenta.pk)._raw_delete(M.objects.db),
        'instancia_delete': lambda: cuenta.delete(),
    }


ATAQUES_CUENTA = [
    'objects_update', 'base_update', 'default_update', 'relacion_update', 'fusion_mas_valor',
    'bulk_update', 'update_or_create', 'bulk_upsert', 'instancia_save', 'save_update_fields',
    'pk_existente', 'create_pk_existente', 'operador_fijacion', 'momento_fijacion', 'modalidad',
    'sede', 'medico', 'titular_original', 'paciente_por_save', 'raiz', 'tipo', 'objects_delete',
    'base_delete', 'relacion_delete', 'raw_delete', 'instancia_delete',
]


@pytest.mark.parametrize('escenario', ['sena_saldo', 'una_sena'])
@pytest.mark.parametrize('ataque', ATAQUES_CUENTA)
def test_valor_acordado_y_condicion_congelados_en_orm(on, escenario, ataque):
    """Reproducción: subir el valor a 120 tras seña+saldo (o una sola seña) no crea deuda."""
    env, cuenta = _cuenta_con_cobros('VAL' + ('S' if escenario == 'sena_saldo' else 'U'), escenario)
    with pytest.raises(ValueError), transaction.atomic():
        _ataques_cuenta(env, cuenta)[ataque]()
    _valor_intacto(env, escenario)


@pytest.mark.skipif(connection.vendor == 'postgresql',
                    reason='en PostgreSQL el trigger de la 0012 impide la escritura (ver test_pg_*)')
def test_valor_elevado_por_fuera_del_orm_se_detecta_por_conceptos(on):
    """Sin triggers (SQLite): seña+saldo ya no agotan el valor alterado → inconsistencia."""
    env, cuenta = _cuenta_con_cobros('SQLSUB', 'sena_saldo')
    with connection.cursor() as cur:
        cur.execute('UPDATE movil_cuentaprestacioncaja SET importe_total = %s WHERE id = %s',
                    ['120.00', cuenta.pk])
    _inconsistente(env)


def test_primer_fijado_completo_y_sin_sobrescritura(on):
    env = _consulta('FIJA')
    cp.abrir_cuenta(env.user, env.turno.pk)
    cuenta = CuentaPrestacionCaja.objects.get()
    with pytest.raises(ValueError), transaction.atomic():
        _guardar(cuenta, importe_total=Decimal('50.00'))  # sin operador ni momento
    with pytest.raises(ValueError), transaction.atomic():
        CuentaPrestacionCaja.objects.filter(pk=cuenta.pk).update(
            importe_total=Decimal('50.00'), valor_fijado_por_usuario_id=env.user.pk,
            valor_fijado_en=ret_mod.ahora(),
        )
    assert CuentaPrestacionCaja.objects.get().importe_total is None
    r = cp.fijar_valor(env.user, env.turno.pk, '50.00')
    cuenta = CuentaPrestacionCaja.objects.get()
    assert r['importe_total'] == '50.00' and cuenta.valor_fijado_por_usuario_id == env.user.pk
    assert cuenta.valor_fijado_en is not None
    assert _codigo(cp.fijar_valor, env.user, env.turno.pk, '60.00') == 'valor_ya_fijado'
    with pytest.raises(ValueError), transaction.atomic():
        _guardar(cuenta, importe_total=None, valor_fijado_por_usuario_id=None, valor_fijado_en=None)
    assert CuentaPrestacionCaja.objects.get().importe_total == Decimal('50.00')


def _garantia_acordada(tag):
    env = _consulta(tag, modalidad='OBRA_SOCIAL')
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='500.00',
                           estudio_habilitada=False, estudio_importe=None, version=0)
    cp.abrir_cuenta(env.user, env.turno.pk)
    return env, CuentaPrestacionCaja.objects.get()


@pytest.mark.parametrize('ataque', [
    'importe', 'version', 'sin_garantia', 'cobrada_sin_cobro', 'resuelta_sin_cobro', 'modalidad',
    'fijar_valor', 'update_estado', 'borrado',
])
def test_garantia_acordada_sin_cobrar_congelada(on, ataque):
    env, cuenta = _garantia_acordada(f'GAC{ataque[:4]}')
    M = CuentaPrestacionCaja
    ataques = {
        'importe': lambda: _guardar(cuenta, garantia_importe=Decimal('1.00')),
        'version': lambda: _guardar(cuenta, garantia_condicion_version=7),
        'sin_garantia': lambda: _guardar(cuenta, garantia_estado='NO_APLICA', garantia_importe=None),
        'cobrada_sin_cobro': lambda: _guardar(cuenta, garantia_estado='PENDIENTE_RESOLUCION'),
        'resuelta_sin_cobro': lambda: _guardar(cuenta, garantia_estado='PERDIDA'),
        'modalidad': lambda: _guardar(
            cuenta, modalidad='PARTICULAR', garantia_estado='NO_APLICA', garantia_importe=None,
        ),
        'fijar_valor': lambda: _guardar(
            cuenta, importe_total=Decimal('10.00'), valor_fijado_por_usuario_id=env.user.pk,
            valor_fijado_en=ret_mod.ahora(),
        ),
        'update_estado': lambda: M.objects.filter(pk=cuenta.pk).update(garantia_estado='PENDIENTE_RESOLUCION'),
        'borrado': lambda: cuenta.delete(),
    }
    with pytest.raises(ValueError), transaction.atomic():
        ataques[ataque]()
    cuenta = M.objects.get()
    assert (cuenta.garantia_estado, cuenta.garantia_importe, cuenta.garantia_condicion_version) == (
        'ACORDADA', Decimal('500.00'), 1,
    )
    assert cuenta.modalidad == 'OBRA_SOCIAL' and cuenta.importe_total is None
    r = cp.registrar_garantia(env.user, env.turno.pk, 'GAC-COBRO-01')
    assert r['garantia'] == {'estado': 'PENDIENTE_RESOLUCION', 'importe': '500.00'}


def test_garantia_transiciones_validas_y_resolucion_futura(on):
    env, _ = _garantia_acordada('GTRAN')
    # La configuración del médico no se congela y no afecta la cuenta ya abierta.
    cp.configurar_garantia(env.user, consulta_habilitada=True, consulta_importe='900.00',
                           estudio_habilitada=False, estudio_importe=None, version=1)
    assert CondicionGarantiaCaja.objects.get().consulta_importe == Decimal('900.00')
    cp.registrar_garantia(env.user, env.turno.pk, 'GTRAN-00001')
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.garantia_estado == 'PENDIENTE_RESOLUCION' and cuenta.garantia_importe == Decimal('500.00')
    with pytest.raises(ValueError), transaction.atomic():
        _guardar(cuenta, garantia_estado='ACORDADA')
    # Resolución futura (M09a2b): el modelo admite PENDIENTE → DEVUELTA con su asiento.
    with transaction.atomic():
        mov, _ = caja.registrar_movimiento(
            clave_origen='RESOL-GTRAN-01', tipo='DEVOLUCION_GARANTIA', medio='EFECTIVO',
            importe='500.00', medico_id=env.medico.pk, sede='CEHTA', sede_certeza='CONFIRMADA',
            actor=env.user,
        )
    cuenta = CuentaPrestacionCaja.objects.get()
    _guardar(cuenta, update_fields=['garantia_estado', 'garantia_resolucion', 'actualizado_en'],
             garantia_estado='DEVUELTA', garantia_resolucion=mov)
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.garantia_estado == 'DEVUELTA' and cuenta.garantia_resolucion_id == mov.pk
    with pytest.raises(ValueError), transaction.atomic():
        _guardar(cuenta, garantia_estado='PERDIDA')
    assert CuentaPrestacionCaja.objects.get().garantia_estado == 'DEVUELTA'


def test_fusion_reapunta_paciente_sin_abrir_otras_escrituras(on):
    from pacientes.fusion import ejecutar_fusion

    env, _ = _cuenta_con_cobros('FUSCG', 'una_sena')
    cons = Paciente.objects.create(nombre='Conserva', apellido='Ficticio', dni='M9A2FCGC')
    dup = env.paciente.pk
    ejecutar_fusion(conservar_id=cons.pk, duplicado_id=dup)
    cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.paciente_id == cons.pk and cuenta.paciente_id_origen == dup
    assert cuenta.importe_total == Decimal('100.00')
    otro = Paciente.objects.create(nombre='Otro', apellido='Ficticio', dni='M9A2FCGO')
    for fn in (
        lambda: CuentaPrestacionCaja._base_manager.filter(pk=cuenta.pk).update(
            paciente=otro, importe_total=Decimal('120.00'),
        ),
        lambda: _guardar(cuenta, paciente_id=otro.pk),
        lambda: _guardar(cuenta, paciente_id_origen=cons.pk),
    ):
        with pytest.raises(ValueError), transaction.atomic():
            fn()
        cuenta = CuentaPrestacionCaja.objects.get()
    assert cuenta.paciente_id == cons.pk and cuenta.paciente_id_origen == dup
    assert cp.resumen(env.user, env.turno.pk)['saldo'] == '75.00'


SECUENCIAS_FUERA_DE_ORDEN = {
    'saldo_sin_sena': [('SALDO', '100.00')],
    'saldo_parcial': [('SENA', '25.00'), ('SALDO', '50.00')],
    'sena_que_salda': [('SENA', '100.00')],
    'senas_que_saldan': [('SENA', '25.00'), ('SENA', '75.00')],
    'total_parcial': [('TOTAL', '40.00')],
    'total_tras_sena': [('SENA', '25.00'), ('TOTAL', '75.00')],
}


@pytest.mark.parametrize('caso', list(SECUENCIAS_FUERA_DE_ORDEN))
def test_conceptos_fuera_de_orden_se_rechazan(on, caso):
    env = _consulta(f'ORD{caso[:3]}{caso[-3:]}')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cuenta = CuentaPrestacionCaja.objects.get()
    for i, (concepto, importe) in enumerate(SECUENCIAS_FUERA_DE_ORDEN[caso], 1):
        _vinculo(cuenta, _asiento(env, clave=f'ORDEN-{i:05d}', importe=importe), concepto=concepto)
    _inconsistente(env)


def test_conceptos_en_orden_y_correccion_independiente(on):
    env = _consulta('ORDOK')
    cp.fijar_valor(env.user, env.turno.pk, '100.00')
    cp.registrar_cobro(env.user, env.turno.pk, '25.00', 'ORDOK-00001')
    cp.registrar_cobro(env.user, env.turno.pk, '30.00', 'ORDOK-00002')
    r = cp.registrar_cobro(env.user, env.turno.pk, '45.00', 'ORDOK-00003')
    assert [c['concepto'] for c in r['cobros']] == ['SENA', 'SENA', 'SALDO'] and r['saldo'] == '0.00'
    assert _codigo(cp.registrar_cobro, env.user, env.turno.pk, '0.01', 'ORDOK-00004') == 'supera_saldo'
    caja.registrar_correccion(MovimientoCaja.objects.order_by('id').first(), tipo='AJUSTE_NEGATIVO',
                              importe='5.00', motivo='Corrección de prueba', clave_origen='CORR-ORD-0001',
                              actor=env.user)
    r = cp.resumen(env.user, env.turno.pk)
    assert r['saldo'] == '0.00' and len(r['cobros']) == 3


def test_integridad_garantia_reprogramacion_y_fusion(on):
    from pacientes.fusion import ejecutar_fusion

    env, _ = _garantia_acordada('IGRF')
    cp.registrar_garantia(env.user, env.turno.pk, 'IGRF-000001')
    nuevo = _reprogramar(env.turno)
    cons = Paciente.objects.create(nombre='Conserva', apellido='Ficticio', dni='M9A2IGRC')
    ejecutar_fusion(conservar_id=cons.pk, duplicado_id=env.paciente.pk)
    r = cp.resumen(env.user, nuevo.pk)
    assert r['garantia'] == {'estado': 'PENDIENTE_RESOLUCION', 'importe': '500.00'}
    assert r['cobrado'] == '0.00'
    assert _codigo(cp.registrar_garantia, env.user, nuevo.pk, 'IGRF-000002') == 'garantia_ya_cobrada'
    cuenta = CuentaPrestacionCaja.objects.get()
    with pytest.raises(ValueError), transaction.atomic():
        CuentaPrestacionCaja.objects.filter(pk=cuenta.pk).update(garantia_importe=Decimal('1.00'))
    assert CuentaPrestacionCaja.objects.get().garantia_importe == Decimal('500.00')

    # Concepto fuera de orden asentado en un turno reprogramado de la cadena.
    par = _consulta('IGRFP')
    cp.fijar_valor(par.user, par.turno.pk, '100.00')
    t2 = _reprogramar(par.turno)
    cta = CuentaPrestacionCaja.objects.get(medico=par.medico)
    _vinculo(cta, _asiento(par, turno_id=t2.pk, importe='100.00'), concepto='SALDO')
    _inconsistente(par, t2.pk)


# ============================================================ revisión 2: SQL directo (PostgreSQL)

_T_CUENTA = 'movil_cuentaprestacioncaja'
_COLS_CUENTA = (
    'id, tipo_prestacion, modalidad, paciente_id_origen, sede, importe_total, '
    'valor_fijado_por_usuario_id, valor_fijado_en, garantia_estado, garantia_importe, '
    'garantia_condicion_version, creado_por_usuario_id, creado_en, actualizado_en, '
    'garantia_resolucion_id, medico_id, paciente_id, sesion_id, turno_raiz_id'
)


def _sql_rechazado(sql, params):
    from django.db import DatabaseError

    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql, params)


@pg
@pytest.mark.parametrize('escenario', ['sena_saldo', 'una_sena'])
def test_pg_condicion_congelada_con_sql_directo(on, escenario):
    env, cuenta = _cuenta_con_cobros('PGV' + escenario[0].upper(), escenario)
    otro = _consulta('PGVOTRO')
    T = _T_CUENTA
    for sql, params in [
        (f'UPDATE {T} SET importe_total = 120 WHERE turno_raiz_id = %s', [env.turno.pk]),
        (f'UPDATE {T} SET valor_fijado_por_usuario_id = %s WHERE id = %s', [otro.user.pk, cuenta.pk]),
        (f'UPDATE {T} SET valor_fijado_en = now() WHERE id = %s', [cuenta.pk]),
        (f'UPDATE {T} SET importe_total = NULL, valor_fijado_por_usuario_id = NULL, '
         f'valor_fijado_en = NULL WHERE id = %s', [cuenta.pk]),
        (f"UPDATE {T} SET sede = 'ICPL' WHERE id = %s", [cuenta.pk]),
        (f'UPDATE {T} SET medico_id = %s WHERE id = %s', [otro.medico.pk, cuenta.pk]),
        (f'UPDATE {T} SET paciente_id_origen = %s WHERE id = %s', [otro.paciente.pk, cuenta.pk]),
        (f'UPDATE {T} SET turno_raiz_id = %s WHERE id = %s', [otro.turno.pk, cuenta.pk]),
        (f'UPDATE {T} SET creado_en = now() WHERE id = %s', [cuenta.pk]),
        (f'DELETE FROM {T} WHERE id = %s', [cuenta.pk]),
        (f'INSERT INTO {T} ({_COLS_CUENTA}) SELECT {_COLS_CUENTA} FROM {T} WHERE id = %s '
         f'ON CONFLICT (id) DO UPDATE SET importe_total = 120', [cuenta.pk]),
    ]:
        _sql_rechazado(sql, params)
    _valor_intacto(env, escenario)


@pg
def test_pg_garantia_acordada_y_transiciones_con_sql_directo(on):
    env, cuenta = _garantia_acordada('PGGA')
    T = _T_CUENTA
    for sql, params in [
        (f'UPDATE {T} SET garantia_importe = 1 WHERE id = %s', [cuenta.pk]),
        (f'UPDATE {T} SET garantia_condicion_version = 9 WHERE id = %s', [cuenta.pk]),
        (f"UPDATE {T} SET garantia_estado = 'PENDIENTE_RESOLUCION' WHERE id = %s", [cuenta.pk]),
        (f"UPDATE {T} SET modalidad = 'PARTICULAR', garantia_estado = 'NO_APLICA', "
         f'garantia_importe = NULL WHERE id = %s', [cuenta.pk]),
        (f'DELETE FROM {T} WHERE id = %s', [cuenta.pk]),
    ]:
        _sql_rechazado(sql, params)
    # La configuración del médico no se congela.
    with connection.cursor() as cur:
        cur.execute('UPDATE movil_condiciongarantiacaja SET consulta_importe = 900 WHERE medico_id = %s',
                    [env.medico.pk])
    r = cp.registrar_garantia(env.user, env.turno.pk, 'PGGA-000001')
    assert r['garantia'] == {'estado': 'PENDIENTE_RESOLUCION', 'importe': '500.00'}
    _sql_rechazado(f"UPDATE {T} SET garantia_estado = 'ACORDADA' WHERE id = %s", [cuenta.pk])
    assert CuentaPrestacionCaja.objects.get().garantia_estado == 'PENDIENTE_RESOLUCION'


@pg
def test_pg_primer_fijado_y_fusion_con_sql_directo(on):
    from pacientes.fusion import ejecutar_fusion

    env = _consulta('PGFF')
    cp.abrir_cuenta(env.user, env.turno.pk)
    cuenta = CuentaPrestacionCaja.objects.get()
    T = _T_CUENTA
    _sql_rechazado(f'UPDATE {T} SET importe_total = 50 WHERE id = %s', [cuenta.pk])  # incompleto
    with connection.cursor() as cur:
        cur.execute(f'UPDATE {T} SET importe_total = 50, valor_fijado_por_usuario_id = %s, '
                    f'valor_fijado_en = now() WHERE id = %s', [env.user.pk, cuenta.pk])
    assert cp.resumen(env.user, env.turno.pk)['importe_total'] == '50.00'
    otro = Paciente.objects.create(nombre='Otro', apellido='Ficticio', dni='M9A2PGFO')
    from django.db import DatabaseError

    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(f'UPDATE {T} SET paciente_id = %s WHERE id = %s', [otro.pk, cuenta.pk])
        cur.execute('SET CONSTRAINTS movil_cuentaprestacioncaja_fusion IMMEDIATE')
    with connection.cursor() as cur:
        cur.execute('SET CONSTRAINTS movil_cuentaprestacioncaja_fusion DEFERRED')
    cons = Paciente.objects.create(nombre='Conserva', apellido='Ficticio', dni='M9A2PGFC')
    ejecutar_fusion(conservar_id=cons.pk, duplicado_id=env.paciente.pk)
    with connection.cursor() as cur:
        cur.execute('SET CONSTRAINTS movil_cuentaprestacioncaja_fusion IMMEDIATE')
    assert CuentaPrestacionCaja.objects.get().paciente_id == cons.pk
