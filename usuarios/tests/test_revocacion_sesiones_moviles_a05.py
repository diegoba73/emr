"""A05 (decisión del usuario 2026-12-10): cambiar la clave cierra las sesiones móviles.

Datos sintéticos. Se verifica que:
- tras cambiar la clave por cualquier flujo, el bearer móvil anterior deja de valer;
- la clave nueva permite iniciar sesión móvil otra vez;
- cambios de perfil sin clave y logins normales NO cierran sesiones.
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from auditoria.models import AuditEvent
from auditoria.tests.compat import capture_on_commit_callbacks
from movil.models import DispositivoPush, SesionMovil

pytestmark = pytest.mark.django_db
User = get_user_model()

CLAVE = 'Sintetica-Inicial-2026!'
CLAVE_NUEVA = 'Sintetica-Nueva-2026!'


def _usuario(username='pac_a05'):
    return User.objects.create_user(username=username, password=CLAVE, rol='paciente')


def _login_movil(username, password=CLAVE):
    cache.clear()
    c = APIClient()
    r = c.post('/api/movil/login/', {'username': username, 'password': password}, format='json')
    assert r.status_code == 200, r.data
    c.credentials(HTTP_AUTHORIZATION='Bearer ' + r.data['token'])
    return c


def _bearer_vale(c):
    return c.get('/api/movil/me/').status_code == 200


def test_login_movil_no_revoca_otras_sesiones():
    u = _usuario()
    c1 = _login_movil(u.username)
    c2 = _login_movil(u.username)
    assert _bearer_vale(c1) and _bearer_vale(c2)


def test_cambio_clave_perfil_propio_cierra_sesiones_moviles():
    u = _usuario()
    movil = _login_movil(u.username)
    ses = SesionMovil.objects.get(user=u)
    DispositivoPush.objects.create(sesion=ses, token='ExponentPushToken[sintetico-a05]')
    assert _bearer_vale(movil)

    web = APIClient()
    web.force_authenticate(u)
    with capture_on_commit_callbacks(execute=True):
        r = web.put(
            '/api/auth/current-user/',
            {'old_password': CLAVE, 'new_password': CLAVE_NUEVA, 'new_password_confirm': CLAVE_NUEVA},
            format='json',
        )
    assert r.status_code == 200, r.data

    assert not _bearer_vale(movil)
    assert not DispositivoPush.objects.filter(sesion=ses, activo=True).exists()
    assert _bearer_vale(_login_movil(u.username, CLAVE_NUEVA))
    ev = AuditEvent.objects.filter(
        entity_id=str(u.pk),
        metadata__accion='sesiones_moviles_revocadas_por_cambio_clave',
    ).first()
    assert ev is not None and ev.metadata['sesiones_revocadas'] == 1
    assert CLAVE not in str(ev.metadata) and CLAVE_NUEVA not in str(ev.metadata)


def test_editar_perfil_sin_clave_no_cierra_sesiones():
    u = _usuario()
    movil = _login_movil(u.username)
    web = APIClient()
    web.force_authenticate(u)
    r = web.patch('/api/auth/current-user/', {'first_name': 'Sintetico'}, format='json')
    assert r.status_code == 200, r.data
    assert _bearer_vale(movil)


def test_change_password_viewset_cierra_sesiones_moviles():
    u = _usuario()
    movil = _login_movil(u.username)
    # UserViewSet exige IsAdminUser (permiso sin cambios).
    staff = User.objects.create_user(username='staff_a05', password=CLAVE, rol='admin', is_staff=True)
    web = APIClient()
    web.force_authenticate(staff)
    r = web.post(
        f'/api/usuarios/users/{u.pk}/change_password/',
        {'old_password': CLAVE, 'new_password': CLAVE_NUEVA, 'new_password_confirm': CLAVE_NUEVA},
        format='json',
    )
    assert r.status_code == 200, r.data
    assert not _bearer_vale(movil)


def test_admin_cambio_clave_cierra_sesiones_moviles(client):
    admin = User.objects.create_superuser(username='adm_a05', email='a05@example.com', password=CLAVE)
    u = _usuario('pac_a05_admin')
    movil = _login_movil(u.username)
    client.force_login(admin)
    r = client.post(
        f'/admin/usuarios/user/{u.pk}/password/',
        {'password1': CLAVE_NUEVA, 'password2': CLAVE_NUEVA, 'usable_password': 'true'},
    )
    assert r.status_code == 302, getattr(r, 'context', None) and r.context['form'].errors
    assert not _bearer_vale(movil)
    assert _bearer_vale(_login_movil(u.username, CLAVE_NUEVA))
