import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from core.models import Novedad

User = get_user_model()


@pytest.fixture
def api():
    return APIClient()


def _user(**kwargs):
    defaults = {
        'username': 'u',
        'password': 'x',
        'rol': 'medico',
    }
    defaults.update(kwargs)
    return User.objects.create_user(**defaults)


@pytest.mark.django_db
def test_no_auth_denied(api):
    r = api.get('/api/novedades/')
    assert r.status_code in (401, 403)


@pytest.mark.django_db
def test_staff_ve_solo_activas_de_su_audiencia(api):
    Novedad.objects.create(titulo='Staff', cuerpo='a', activo=True, audiencia='staff')
    Novedad.objects.create(titulo='Pac', cuerpo='b', activo=True, audiencia='paciente')
    Novedad.objects.create(titulo='Off', cuerpo='c', activo=False, audiencia='all')
    Novedad.objects.create(titulo='Todos', cuerpo='d', activo=True, audiencia='all')

    u = _user(username='med', rol='medico')
    api.force_authenticate(u)
    r = api.get('/api/novedades/')
    assert r.status_code == 200
    titles = {x['titulo'] for x in r.data}
    assert {'Staff', 'Todos'}.issubset(titles)
    assert 'Pac' not in titles
    assert 'Off' not in titles


@pytest.mark.django_db
def test_paciente_audiencia(api):
    Novedad.objects.create(titulo='Staff', cuerpo='a', activo=True, audiencia='staff')
    Novedad.objects.create(titulo='Pac', cuerpo='b', activo=True, audiencia='paciente')

    u = _user(username='pac', rol='paciente')
    api.force_authenticate(u)
    r = api.get('/api/novedades/')
    assert r.status_code == 200
    titles = {x['titulo'] for x in r.data}
    assert 'Pac' in titles
    assert 'Staff' not in titles


@pytest.mark.django_db
def test_medico_no_puede_crear(api):
    u = _user(username='med2', rol='medico')
    api.force_authenticate(u)
    r = api.post(
        '/api/novedades/',
        {'titulo': 'X', 'cuerpo': 'Y', 'activo': True, 'audiencia': 'all'},
        format='json',
    )
    assert r.status_code == 403


@pytest.mark.django_db
def test_admin_crud(api):
    admin = _user(username='adm', rol='admin')
    api.force_authenticate(admin)

    r = api.post(
        '/api/novedades/',
        {
            'titulo': 'Aviso',
            'cuerpo': 'Detalle',
            'activo': True,
            'audiencia': 'staff',
            'fecha': '2026-12-15',
            'orden': 1,
        },
        format='json',
    )
    assert r.status_code == 201, r.data
    nid = r.data['id']

    r2 = api.get('/api/novedades/')
    assert r2.status_code == 200
    assert any(x['id'] == nid for x in r2.data)

    r3 = api.patch(f'/api/novedades/{nid}/', {'activo': False}, format='json')
    assert r3.status_code == 200
    assert r3.data['activo'] is False

    r4 = api.delete(f'/api/novedades/{nid}/')
    assert r4.status_code == 204
    assert not Novedad.objects.filter(id=nid).exists()
