from rest_framework.permissions import BasePermission, SAFE_METHODS

from api.permissions import get_normalized_role


def es_admin_novedades(user) -> bool:
    """Solo admin / superuser gestiona el ABM de novedades."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    return get_normalized_role(user) == 'admin'


class NovedadPermission(BasePermission):
    """
    Lectura: cualquier autenticado (el queryset acota activas para no-admin).
    Escritura: solo admin / superuser.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        return es_admin_novedades(user)
