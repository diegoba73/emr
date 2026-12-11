"""A01 (auditoría 2026-12-10): el Admin de laboratorio deja trazabilidad sin bloquear.

Compatibilidad: el Admin sigue pudiendo editar como antes (no se agregan campos
readonly ni validaciones). El bloqueo/reapertura con motivo queda pendiente de
aprobación; acá se verifica sólo la evidencia antes/después.
"""
import uuid

import pytest
from django.contrib.auth import get_user_model

from auditoria.models import AuditEvent
from auditoria.tests.compat import capture_on_commit_callbacks
from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from pacientes.models import Paciente

User = get_user_model()


@pytest.fixture
def contexto(db):
    suf = uuid.uuid4().hex[:6]
    admin = User.objects.create_superuser(
        username=f'adm_a01_{suf}', email=f'a01{suf}@example.com', password='Sintetico-123!'
    )
    validador = User.objects.create_user(username=f'val_a01_{suf}', password='Sintetico-123!', rol='laboratorio')
    pac = Paciente.objects.create(nombre='Sint', apellido='Etico', dni=f'9{suf}', fecha_nacimiento='1990-01-01')
    tm = TipoMuestra.objects.create(codigo=f'TM{suf}', nombre='Suero sint')
    te = TipoExamen.objects.create(
        codigo=f'GL{suf}', nombre='Glucemia sint', tipo_muestra_requerida=tm, tipo_resultado='NUMERICO'
    )
    sol = SolicitudExamen.objects.create(paciente=pac, origen_solicitud='AMBULATORIO_CEHTA')
    res = ResultadoExamen.objects.create(solicitud=sol, tipo_examen=te, valor_obtenido='10', validado_por=validador)
    return admin, sol, res


def _post_change(client, res, valor):
    url = f'/admin/laboratorio/resultadoexamen/{res.pk}/change/'
    data = {
        'solicitud': res.solicitud_id,
        'tipo_examen': res.tipo_examen_id,
        'valor_obtenido': valor,
        'validado_por': res.validado_por_id or '',
        'observaciones': res.observaciones or '',
        '_save': 'Guardar',
    }
    if res.es_patologico:
        data['es_patologico'] = 'on'
    return client.post(url, data)


@pytest.mark.django_db
def test_admin_sigue_pudiendo_editar_y_queda_auditado(client, contexto):
    admin, _sol, res = contexto
    client.force_login(admin)
    with capture_on_commit_callbacks(execute=True):
        r = _post_change(client, res, '999')
    assert r.status_code == 302, getattr(r, 'context', None) and r.context['adminform'].form.errors
    res.refresh_from_db()
    assert res.valor_obtenido == '999'  # capacidad preservada
    ev = AuditEvent.objects.filter(
        entity_type='laboratorio.ResultadoExamen', entity_id=str(res.pk), action='UPDATE'
    ).order_by('-id').first()
    assert ev is not None
    assert ev.actor_id == admin.pk
    assert ev.metadata['origen'] == 'django_admin'
    assert 'valor_obtenido' in ev.metadata['campos_modificados']
    assert ev.metadata.get('editado_estando_validado') is True
    assert ev.before_state is not None and ev.after_state is not None


@pytest.mark.django_db
def test_admin_borrado_queda_auditado(client, contexto):
    admin, _sol, res = contexto
    client.force_login(admin)
    pk = res.pk
    with capture_on_commit_callbacks(execute=True):
        r = client.post(f'/admin/laboratorio/resultadoexamen/{pk}/delete/', {'post': 'yes'})
    assert r.status_code == 302
    assert not ResultadoExamen.objects.filter(pk=pk).exists()
    assert AuditEvent.objects.filter(
        entity_type='laboratorio.ResultadoExamen', entity_id=str(pk), action='DELETE'
    ).exists()


@pytest.mark.django_db
def test_admin_readonly_fields_sin_cambios(contexto):
    """Compatibilidad: no se restringieron campos editables del Admin."""
    from django.contrib import admin as dj_admin
    assert dj_admin.site._registry[ResultadoExamen].readonly_fields == ('fecha_validacion',)
    assert dj_admin.site._registry[SolicitudExamen].readonly_fields == ('numero', 'fecha_solicitud')
