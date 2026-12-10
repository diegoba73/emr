"""Throttles de autenticación pública (login / registro).

Rates generosos a propósito: frenar spraying sin bloquear operativa clínica
en PCs compartidas. Ajustables vía atributo ``rate`` o tests.
"""
from __future__ import annotations

from rest_framework.throttling import SimpleRateThrottle

from auditoria.client_ip import resolver_ip_cliente


class _IdentPorIpConfiable:
    """
    A02: la clave del límite usa la misma IP que auditoría (XFF solo detrás de
    proxy confiable). Mismas cuotas; un cliente ya no cambia de clave rotando
    X-Forwarded-For.
    """

    def get_ident(self, request):  # noqa: D401
        return resolver_ip_cliente(request.META) or super().get_ident(request)


class AuthLoginThrottle(_IdentPorIpConfiable, SimpleRateThrottle):
    """Límite por IP para POST /api/auth/login/."""

    scope = 'auth_login'
    rate = '30/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {
            'scope': self.scope,
            'ident': self.get_ident(request),
        }


class AuthRegisterThrottle(_IdentPorIpConfiable, SimpleRateThrottle):
    """Límite por IP para registro público de pacientes."""

    scope = 'auth_register'
    rate = '10/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {
            'scope': self.scope,
            'ident': self.get_ident(request),
        }
