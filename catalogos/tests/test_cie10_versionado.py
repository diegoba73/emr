"""
Versionado del catálogo CIE-10 con dos ediciones sintéticas (sin datos reales ni red).

Base: A00.0, A00.1, A00.2, A01.0. Edición nueva: A00.2 sale, A00.3 es alta, A00.1 cambia
la descripción y A01.0 solo metadatos.
"""
import hashlib
from dataclasses import replace
from io import StringIO

import openpyxl
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from auditoria.tests.compat import capture_on_commit_callbacks
from catalogos import cie10_versionado as versionado
from catalogos.models import CatalogoCIE10Protegido, DiagnosticoCIE10, EdicionCIE10
from core.maintenance_admin import maintenance_site
from historias_clinicas.models import Consulta, Diagnostico, HistoriaClinica
from internacion.models import Cama, Internacion, Sector
from laboratorio.models import SolicitudExamen
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente, ProblemaClinico
from pacientes.problemas import diagnostico_vigente_snapshot
from usuarios.models import User

pytestmark = pytest.mark.django_db

HOJA_BASE, HOJA_NUEVA = 'Base sintética', 'Nueva sintética'
FILAS_BASE = [
    ('Cap.01', 'Capítulo uno', 0),
    ('A00-A09', 'Bloque A', 0),
    ('A00', 'Enfermedad A', 0),
    ('A00.0', 'Sin cambios', 1),
    ('A00.1', 'Texto viejo', 1),
    ('A00.2', 'Código que sale', 1),
    ('A01', 'Enfermedad B', 0),
    ('A01.0', 'Solo metadatos', 1),
]
FILAS_NUEVA = [
    ('Cap.01', 'Capítulo uno', 0),
    ('A00-A09', 'Bloque A', 0),
    ('A00', 'Enfermedad A', 0),
    ('A00.0', 'Sin cambios', 1),
    ('A00.1', 'Texto nuevo', 1),
    ('A00.3', 'Código de alta', 1),
    ('A01', 'Enfermedad B renombrada', 0),
    ('A01.0', 'Solo metadatos', 1),
]


def _xlsx(ruta, hoja, filas):
    libro = openpyxl.Workbook()
    libro.active.title = hoja
    libro.active.append(('Código', 'Descripción', 'Nodo final'))
    for fila in filas:
        libro.active.append(fila)
    libro.save(ruta)
    return ruta, hashlib.sha256(ruta.read_bytes()).hexdigest()


@pytest.fixture
def archivos(tmp_path, monkeypatch):
    base, sha_base = _xlsx(tmp_path / 'base.xlsx', HOJA_BASE, FILAS_BASE)
    nueva, sha_nueva = _xlsx(tmp_path / 'nueva.xlsx', HOJA_NUEVA, FILAS_NUEVA)
    monkeypatch.setattr(versionado, 'ES2026', replace(
        versionado.ES2026,
        hoja=HOJA_NUEVA, sha256=sha_nueva, total=4,
        base_hoja=HOJA_BASE, base_sha256=sha_base, base_total=4,
        altas=1, salen=1, descripcion=1, metadatos=1,
    ))
    return base, nueva


@pytest.fixture
def plan(archivos):
    return versionado.preparar_plan(versionado.ES2026, *archivos)


@pytest.fixture
def catalogo(plan):
    DiagnosticoCIE10.objects.bulk_create([
        DiagnosticoCIE10(codigo=codigo, **dict(zip(versionado.CAMPOS, campos)))
        for codigo, campos in plan.base.items()
    ])
    return plan


@pytest.fixture
def admin_user():
    return User.objects.create_user(
        username='cie10_admin', password='x', rol='admin', is_staff=True, is_superuser=True
    )


@pytest.fixture
def api(admin_user):
    cliente = APIClient()
    cliente.force_authenticate(admin_user)
    return cliente


def _tabla():
    return list(DiagnosticoCIE10.objects.order_by('pk').values())


def _ficha(codigo, version=''):
    return DiagnosticoCIE10.objects.get(codigo=codigo, version=version)


def _registros(cie):
    """Un registro de cada una de las cuatro relaciones clínicas con CIE-10."""
    paciente = Paciente.objects.create(dni='CIE-1', nombre='Ana', apellido='Sintética')
    medico = Medico.objects.create(
        matricula='CIE-M1', nombre='Médico', apellido='Sintético',
        especialidad=Especialidad.objects.get_or_create(nombre='Clínica CIE')[0],
    )
    consulta = Consulta.objects.create(
        historia_clinica=HistoriaClinica.objects.create(paciente=paciente),
        medico=medico,
        fecha_hora_consulta=timezone.now(),
        motivo_consulta_detalle='Control',
    )
    cama = Cama.objects.create(nombre='C-CIE', sector=Sector.objects.create(nombre='S-CIE'))
    return {
        'problema': ProblemaClinico.objects.create(
            paciente=paciente, texto='Texto original', diagnostico_cie=cie, es_principal=True
        ),
        'diagnostico': Diagnostico.objects.create(
            consulta=consulta, nombre_diagnostico='Texto original', diagnostico_cie=cie
        ),
        'internacion': Internacion.objects.create(
            paciente=paciente, cama=cama, diagnostico_cie=cie, diagnostico_ingreso='Ingreso'
        ),
        'orden': SolicitudExamen.objects.create(
            paciente=paciente, diagnostico_orden='Texto original', diagnostico_cie_orden=cie,
            origen_solicitud='AMBULATORIO_CEHTA', estado='PENDIENTE',
        ),
    }


def _urls(r):
    """(url, campo de escritura, datos extra obligatorios) de cada relación."""
    paciente = r['problema'].paciente_id
    return {
        'problema': (
            f"/api/pacientes/{paciente}/problemas-clinicos/{r['problema'].pk}/",
            'diagnostico_cie_id', {},
        ),
        'diagnostico': (f"/api/diagnosticos/{r['diagnostico'].pk}/", 'diagnostico_cie', {}),
        'internacion': (
            f"/api/internacion/internaciones/{r['internacion'].pk}/", 'diagnostico_cie_id', {},
        ),
        'orden': (
            f"/api/lab/solicitudes/{r['orden'].pk}/diagnostico-orden/",
            'diagnostico_cie_orden_id',
            {'diagnostico_orden': 'Corregido', 'motivo': 'Prueba'},
        ),
    }


def _fk(registro):
    registro.refresh_from_db()
    campo = 'diagnostico_cie_orden_id' if isinstance(registro, SolicitudExamen) else 'diagnostico_cie_id'
    return getattr(registro, campo)


# --- Especificación y planillas ---------------------------------------------------------


def test_especificacion_2026_es_consistente():
    spec = versionado.ES2026
    assert spec.base_total + spec.altas - spec.salen == spec.total


def test_balance_y_hash(archivos, plan):
    assert (plan.altas, plan.salen) == (('A00.3',), ('A00.2',))
    assert (plan.descripcion, plan.metadatos) == (('A00.1',), ('A01.0',))
    with pytest.raises(versionado.VersionadoCIE10Error, match='SHA-256'):
        versionado.preparar_plan(replace(versionado.ES2026, sha256='0' * 64), *archivos)
    with pytest.raises(versionado.VersionadoCIE10Error, match='Balance'):
        versionado.preparar_plan(replace(versionado.ES2026, altas=2), *archivos)


# --- Aplicar, revertir y reaplicar ------------------------------------------------------


def test_simulacion_no_escribe(catalogo, archivos):
    antes = _tabla()
    salida = StringIO()
    call_command(
        'actualizar_cie10_es2026', base=str(archivos[0]), archivo=str(archivos[1]), stdout=salida
    )
    assert 'SIMULACIÓN' in salida.getvalue()
    assert _tabla() == antes
    assert not EdicionCIE10.objects.exists()


def test_aplicar_conserva_filas_y_pk(catalogo):
    antes = {f['id']: f for f in _tabla()}
    with capture_on_commit_callbacks(execute=True):
        assert versionado.aplicar(catalogo) is True

    despues = {f['id']: f for f in _tabla()}
    for pk, fila in antes.items():
        activo = fila['codigo'] == 'A00.0'
        assert despues[pk] == {**fila, 'activo': activo}
    nuevas = {f['codigo'] for pk, f in despues.items() if pk not in antes}
    assert nuevas == {'A00.1', 'A00.3', 'A01.0'}
    assert DiagnosticoCIE10.objects.filter(activo=True).count() == 4
    assert _ficha('A01.0', 'ES2026').enfermedad == 'Enfermedad B renombrada'

    edicion = EdicionCIE10.objects.get()
    assert edicion.estado == 'APLICADA'
    assert edicion.archivo_sha256 == catalogo.spec.sha256
    assert edicion.fuente_fecha == catalogo.spec.fuente_fecha
    assert edicion.balance == {
        'base': 4, 'altas': 1, 'salen': 1, 'cambia_descripcion': 1, 'solo_metadatos': 1,
        'filas_nuevas': 3, 'filas_desactivadas': 3, 'activos_final': 4,
    }
    assert AuditEvent.objects.filter(entity_type='catalogos.EdicionCIE10').count() == 1


def test_idempotencia_reversion_y_reaplicacion(catalogo):
    original = _tabla()
    with pytest.raises(versionado.VersionadoCIE10Error, match='nunca se aplicó'):
        versionado.revertir(catalogo)

    versionado.aplicar(catalogo)
    aplicada = _tabla()
    assert versionado.aplicar(catalogo) is False
    assert _tabla() == aplicada

    usada = _ficha('A00.3', 'ES2026')
    registros = _registros(usada)
    assert versionado.revertir(catalogo) is True
    assert _tabla()[:4] == original
    assert not DiagnosticoCIE10.objects.filter(version='ES2026', activo=True).exists()
    assert {_fk(r) for r in registros.values()} == {usada.pk}
    assert versionado.revertir(catalogo) is False

    assert versionado.aplicar(catalogo) is True
    assert _tabla() == aplicada
    edicion = EdicionCIE10.objects.get()
    assert [h['accion'] for h in edicion.historial] == ['APLICAR', 'REVERTIR', 'REAPLICAR']


@pytest.mark.parametrize('desvio', [
    lambda: DiagnosticoCIE10.objects.filter(codigo='A00.0').update(descripcion='Editada'),
    lambda: DiagnosticoCIE10.objects.filter(codigo='A00.0').update(activo=False),
    lambda: DiagnosticoCIE10.objects.filter(codigo='A00.0').delete(),
    lambda: DiagnosticoCIE10.objects.create(codigo='Z99.9', descripcion='Ajena', categoria='Z'),
])
def test_aborta_si_la_base_no_es_exacta(catalogo, desvio):
    desvio()
    antes = _tabla()
    with pytest.raises(versionado.VersionadoCIE10Error, match='no coincide'):
        versionado.aplicar(catalogo)
    assert _tabla() == antes


def test_aborta_si_se_altero_lo_aplicado(catalogo):
    versionado.aplicar(catalogo)
    DiagnosticoCIE10._base_manager.filter(codigo='A00.3').update(descripcion='Alterada')
    for operacion in (versionado.aplicar, versionado.revertir):
        with pytest.raises(versionado.VersionadoCIE10Error, match='no coincide'):
            operacion(catalogo)


def test_falla_intermedia_deshace_todo(catalogo, monkeypatch):
    antes = _tabla()

    def fallar(*args, **kwargs):
        raise RuntimeError('corte simulado')

    monkeypatch.setattr(versionado, '_cerrar', fallar)
    with pytest.raises(RuntimeError):
        versionado.aplicar(catalogo)
    assert _tabla() == antes
    assert not EdicionCIE10.objects.exists()


def test_comando_aplica_y_revierte(catalogo, archivos):
    opciones = {'base': str(archivos[0]), 'archivo': str(archivos[1]), 'stdout': StringIO()}
    call_command('actualizar_cie10_es2026', aplicar=True, **opciones)
    assert EdicionCIE10.objects.get().estado == 'APLICADA'
    call_command('actualizar_cie10_es2026', revertir=True, **opciones)
    assert EdicionCIE10.objects.get().estado == 'REVERTIDA'
    with pytest.raises(CommandError, match='No se modificó'):
        call_command('actualizar_cie10_es2026', **{**opciones, 'archivo': str(archivos[0])})


# --- Protección del catálogo ------------------------------------------------------------


def test_restricciones_de_unicidad():
    datos = {'descripcion': 'x', 'categoria': 'x'}
    DiagnosticoCIE10.objects.create(codigo='B00', **datos)
    for version, activo in (('', False), ('ES2026', True)):
        with pytest.raises(IntegrityError), transaction.atomic():
            DiagnosticoCIE10.objects.create(codigo='B00', version=version, activo=activo, **datos)
    DiagnosticoCIE10.objects.create(codigo='B00', version='ES2026', activo=False, **datos)


@pytest.mark.parametrize('revertida', [False, True])
def test_orm_protegido_desde_la_primera_aplicacion(catalogo, revertida):
    versionado.aplicar(catalogo)
    if revertida:
        versionado.revertir(catalogo)
    antes = _tabla()
    ficha = _ficha('A00.0')
    todas = DiagnosticoCIE10.objects.all()
    for escritura in (
        ficha.save,
        ficha.delete,
        todas.delete,
        EdicionCIE10.objects.get().delete,
        EdicionCIE10.objects.all().delete,
        lambda: todas.update(activo=True),
        lambda: DiagnosticoCIE10.objects.bulk_update([ficha], ['descripcion']),
        lambda: DiagnosticoCIE10.objects.bulk_create([DiagnosticoCIE10(codigo='Z')]),
        lambda: DiagnosticoCIE10.objects.get_or_create(codigo='Z', defaults={'descripcion': 'x'}),
    ):
        with pytest.raises(CatalogoCIE10Protegido):
            escritura()
    assert _tabla() == antes


def test_importadores_viejos_rechazados(catalogo, archivos, tmp_path):
    csv = tmp_path / 'viejo.csv'
    csv.write_text('codigo,descripcion\nA00.0,Pisada\n', encoding='utf-8')
    versionado.aplicar(catalogo)
    antes = _tabla()
    for comando, args in (
        ('poblar_cie10', ['--file', str(archivos[0]), '--sheet', HOJA_BASE, '--clear']),
        ('actualizar_diagnosticos_cie10', ['--csv-file', str(csv), '--clear']),
        ('cargar_diagnosticos_cie10', [str(csv), '--clear']),
    ):
        with pytest.raises(CommandError, match='solo lectura'):
            call_command(comando, *args, stdout=StringIO())
    assert _tabla() == antes


def test_api_normal_antes_y_bloqueada_despues(catalogo, api):
    url = '/api/diagnosticos-cie10/'
    nuevo = {'codigo': 'Z99.9', 'descripcion': 'Propio', 'categoria': 'Z'}
    alta = api.post(url, nuevo, format='json')
    assert alta.status_code == 201, alta.data
    assert alta.data['version'] == ''
    assert 'codigo' in api.post(url, nuevo, format='json').data
    propio = f"{url}{alta.data['id']}/"
    assert api.patch(propio, {'activo': False}, format='json').status_code == 200
    # Igual que con el unique global: tampoco se repite el código de una ficha inactiva.
    assert api.post(url, nuevo, format='json').status_code == 400
    assert api.delete(propio).status_code == 204

    versionado.aplicar(catalogo)
    ficha = f"{url}{_ficha('A00.0').pk}/"
    respuestas = (
        api.post(url, nuevo, format='json'),
        api.patch(ficha, {'descripcion': 'Pisada'}, format='json'),
        api.delete(ficha),
    )
    assert [r.status_code for r in respuestas] == [409, 409, 409]
    assert api.get(ficha).data['descripcion'] == 'Sin cambios'


def test_admin_solo_lectura_despues(catalogo, admin_user, client, rf):
    client.force_login(admin_user)
    pk = _ficha('A00.0').pk
    request = rf.get('/')
    request.user = admin_user
    consola = maintenance_site._registry[DiagnosticoCIE10]
    assert consola.has_change_permission(request)

    versionado.aplicar(catalogo)
    assert not consola.has_add_permission(request)
    assert not consola.has_change_permission(request)
    assert not consola.has_delete_permission(request)
    assert not {'retirar', 'recuperar'} & set(consola.get_actions(request))
    for prefijo in ('/admin', '/api/administracion'):
        url = f'{prefijo}/catalogos/diagnosticocie10/{pk}/change/'
        assert client.get(url).status_code == 200
        assert client.post(url, {'descripcion': 'Pisada'}).status_code == 403
        edicion = f'{prefijo}/catalogos/edicioncie10/{EdicionCIE10.objects.get().pk}/change/'
        assert client.get(edicion).status_code == 200
        assert client.post(edicion, {'estado': 'REVERTIDA'}).status_code == 403


# --- Registros clínicos -----------------------------------------------------------------


def test_busqueda_solo_ofrece_activos(catalogo, api):
    def buscar(q):
        datos = api.get('/api/diagnosticos-cie10/buscar/', {'q': q}).data['results']
        return [(d['codigo'], d['version']) for d in datos]

    assert buscar('A00.1') == [('A00.1', '')]
    versionado.aplicar(catalogo)
    assert buscar('A00.1') == [('A00.1', 'ES2026')]
    assert buscar('A00.2') == []
    assert buscar('texto viejo') == []
    versionado.revertir(catalogo)
    assert buscar('A00.1') == [('A00.1', '')]
    assert buscar('A00.3') == []


def test_lecturas_historicas_sin_cambios(catalogo, api):
    vieja = _ficha('A00.1')
    registros = _registros(vieja)
    paciente = registros['problema'].paciente_id
    urls = [
        f'/api/pacientes/{paciente}/problemas-clinicos/',
        f"/api/diagnosticos/{registros['diagnostico'].pk}/",
        f"/api/consultas/{registros['diagnostico'].consulta_id}/",
        f"/api/internacion/internaciones/{registros['internacion'].pk}/",
        f"/api/lab/solicitudes/{registros['orden'].pk}/",
    ]
    antes = [api.get(u) for u in urls]
    assert [r.status_code for r in antes] == [200] * len(urls)
    contenidos = [r.content for r in antes]

    versionado.aplicar(catalogo)
    assert [api.get(u).content for u in urls] == contenidos
    assert {_fk(r) for r in registros.values()} == {vieja.pk}
    assert registros['problema'].display_texto() == 'A00.1 - Texto viejo'


@pytest.mark.parametrize('relacion', ['problema', 'diagnostico', 'internacion', 'orden'])
def test_patch_conserva_la_misma_ficha_y_rechaza_otra_inactiva(catalogo, api, relacion):
    vieja, otra = _ficha('A00.1'), _ficha('A00.2')
    registros = _registros(vieja)
    versionado.aplicar(catalogo)
    registro = registros[relacion]
    url, campo, extra = _urls(registros)[relacion]

    def patch(pk):
        return api.patch(url, {**extra, campo: pk}, format='json')

    misma = patch(vieja.pk)
    assert misma.status_code == 200, misma.data
    assert _fk(registro) == vieja.pk
    assert patch(otra.pk).status_code == 400
    assert _fk(registro) == vieja.pk

    vigente = _ficha('A00.1', 'ES2026')
    assert patch(vigente.pk).status_code == 200
    assert _fk(registro) == vigente.pk
    # Una vez cambiada, la ficha vieja ya no es "la misma".
    assert patch(vieja.pk).status_code == 400


def test_altas_rechazan_inactivos(catalogo, api):
    registros = _registros(_ficha('A00.0'))
    versionado.aplicar(catalogo)
    inactiva, activa = _ficha('A00.1').pk, _ficha('A00.1', 'ES2026').pk
    problema, diagnostico = registros['problema'], registros['diagnostico']
    otro = Paciente.objects.create(dni='CIE-2', nombre='Luis', apellido='Sintético')
    cama = Cama.objects.create(nombre='C-CIE2', sector=registros['internacion'].cama.sector)
    consulta = {
        'historia_clinica': diagnostico.consulta.historia_clinica_id,
        'medico': diagnostico.consulta.medico_id,
        'fecha_hora_consulta': timezone.now().isoformat(),
        'motivo_consulta_detalle': 'Control',
    }
    base = f'/api/pacientes/{problema.paciente_id}/problemas-clinicos'
    casos = [
        (f'{base}/crear/', lambda pk: {'texto': 'Nuevo', 'diagnostico_cie_id': pk}),
        (f'{base}/establecer-principal/', lambda pk: {'texto': 'P', 'diagnostico_cie_id': pk}),
        ('/api/diagnosticos/', lambda pk: {
            'consulta': diagnostico.consulta_id, 'nombre_diagnostico': 'D', 'diagnostico_cie': pk,
        }),
        ('/api/consultas/', lambda pk: {
            **consulta, 'diagnosticos': [{'nombre_diagnostico': 'D', 'diagnostico_cie_id': pk}],
        }),
        ('/api/internacion/internaciones/', lambda pk: {
            'paciente': otro.pk, 'cama': cama.pk, 'diagnostico_cie_id': pk,
        }),
    ]
    for url, datos in casos:
        rechazo = api.post(url, datos(inactiva), format='json')
        assert rechazo.status_code == 400, (url, rechazo.data)
        aceptado = api.post(url, datos(activa), format='json')
        assert aceptado.status_code in (200, 201), (url, aceptado.data)


def test_orden_rechaza_cie_invalido(catalogo, api):
    orden = _registros(_ficha('A00.0'))['orden']
    url = f'/api/lab/solicitudes/{orden.pk}/diagnostico-orden/'
    datos = {'diagnostico_orden': 'X', 'motivo': 'Prueba'}
    for invalido in ('abc', 99999999):
        r = api.patch(url, {**datos, 'diagnostico_cie_orden_id': invalido}, format='json')
        assert r.status_code == 400
    orden.refresh_from_db()
    assert orden.diagnostico_orden == 'Texto original'
    assert api.patch(
        url, {**datos, 'diagnostico_cie_orden_id': ''}, format='json'
    ).status_code == 200
    assert _fk(orden) is None


def test_copias_literales_conservan_la_ficha_inactiva(catalogo, api):
    """Snapshot de una orden nueva y alta de internación: se copia, no se elige ni se cambia."""
    vieja = _ficha('A00.1')
    internacion = _registros(vieja)['internacion']
    ProblemaClinico.objects.all().delete()
    versionado.aplicar(catalogo)

    alta = api.post(
        f'/api/internacion/internaciones/{internacion.pk}/alta/',
        {'diagnostico_egreso': 'Egreso'}, format='json',
    )
    assert alta.status_code == 200, alta.data
    problema = ProblemaClinico.objects.get(paciente=internacion.paciente)
    assert (problema.texto, problema.diagnostico_cie_id) == ('Egreso', vieja.pk)

    texto, cie_id = diagnostico_vigente_snapshot(internacion.paciente_id)
    assert (texto, cie_id) == ('A00.1 - Texto viejo', vieja.pk)
    orden = SolicitudExamen.objects.create(
        paciente=internacion.paciente, origen_solicitud='AMBULATORIO_CEHTA', estado='PENDIENTE',
        diagnostico_orden=texto, diagnostico_cie_orden_id=cie_id,
    )
    assert _fk(orden) == vieja.pk


def test_admin_rechaza_inactivo_y_conserva_el_propio(catalogo, client, admin_user):
    vieja, otra = _ficha('A00.1'), _ficha('A00.2')
    problema = _registros(vieja)['problema']
    versionado.aplicar(catalogo)
    client.force_login(admin_user)
    for prefijo in ('/admin', '/api/administracion'):
        url = f'{prefijo}/pacientes/problemaclinico/{problema.pk}/change/'
        datos = {
            'paciente': problema.paciente_id, 'texto': f'Editado {prefijo}', 'estado': 'ACTIVO',
            'es_principal': 'on', 'notas': '', 'diagnostico_cie': vieja.pk,
        }
        assert client.post(url, datos).status_code == 302
        problema.refresh_from_db()
        assert problema.texto == f'Editado {prefijo}'
        rechazo = client.post(url, {**datos, 'diagnostico_cie': otra.pk})
        assert rechazo.status_code == 200
        assert 'diagnostico_cie' in rechazo.context['adminform'].form.errors
        assert _fk(problema) == vieja.pk
