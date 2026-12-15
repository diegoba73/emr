from django.db.models import Q
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied

from .models import Novedad
from .permissions import NovedadPermission, es_admin_novedades
from .serializers import NovedadSerializer


class NovedadViewSet(viewsets.ModelViewSet):
    """
    ABM de novedades del home.

    - Admin: lista completa + create/update/delete.
    - Resto autenticado: solo ``activo=True`` filtrado por ``audiencia``
      (query ``?audiencia=staff|paciente``; por defecto según rol).
    """

    serializer_class = NovedadSerializer
    permission_classes = [NovedadPermission]
    pagination_class = None

    def get_queryset(self):
        qs = Novedad.objects.all()
        user = self.request.user
        admin = es_admin_novedades(user)

        audiencia = (self.request.query_params.get('audiencia') or '').strip().lower()
        if audiencia not in ('staff', 'paciente', 'all', ''):
            audiencia = ''

        if not admin:
            qs = qs.filter(activo=True)
            if not audiencia:
                from api.permissions import get_normalized_role

                audiencia = 'paciente' if get_normalized_role(user) == 'paciente' else 'staff'
            qs = qs.filter(Q(audiencia='all') | Q(audiencia=audiencia))
        else:
            # Admin en banner: puede pedir solo activas para una audiencia.
            activas = self.request.query_params.get('activas')
            if activas in ('1', 'true', 'True'):
                qs = qs.filter(activo=True)
            if audiencia and audiencia != 'all':
                qs = qs.filter(Q(audiencia='all') | Q(audiencia=audiencia))
            elif audiencia == 'all':
                pass

        return qs.order_by('orden', '-fecha', '-id')

    def perform_create(self, serializer):
        if not es_admin_novedades(self.request.user):
            raise PermissionDenied('Solo administradores pueden crear novedades.')
        serializer.save()

    def perform_update(self, serializer):
        if not es_admin_novedades(self.request.user):
            raise PermissionDenied('Solo administradores pueden editar novedades.')
        serializer.save()

    def perform_destroy(self, instance):
        if not es_admin_novedades(self.request.user):
            raise PermissionDenied('Solo administradores pueden eliminar novedades.')
        instance.delete()
