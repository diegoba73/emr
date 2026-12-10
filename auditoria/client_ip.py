"""
Resolución de IP de cliente para auditoría y throttles (auditoría A02).

Reglas:
- ``X-Forwarded-For`` solo se considera si ``REMOTE_ADDR`` es privada/loopback
  (nginx clínico o gateway móvil dentro de Docker, sin depender del rango exacto
  que asigne Docker) o está en ``TRUSTED_PROXY_CIDRS``. Un cliente directo desde
  una IP pública no puede falsificar su IP con la cabecera.
- Al recorrer XFF solo se saltean proxies conocidos (``TRUSTED_PROXY_CIDRS``, por
  defecto loopback y 172.16.0.0/12 de Docker): una PC de la LAN (192.168.x) queda
  registrada con su IP real.
- Con proxy confiable se recorre XFF de derecha a izquierda y se toma la primera
  IP válida que NO sea proxy confiable (nginx usa ``$proxy_add_x_forwarded_for``,
  que agrega la IP real al final: lo que el cliente inyecta queda a la izquierda).
- Si todas las entradas son proxies confiables, se usa la más cercana al cliente
  (comportamiento equivalente al anterior para accesos LAN vía Docker).
- Entradas no válidas se descartan; si no hay ninguna IP válida se devuelve
  ``None`` (el evento de auditoría se guarda igual, con IP nula).
"""
from __future__ import annotations

import ipaddress
from functools import lru_cache

from django.conf import settings

DEFAULT_TRUSTED_PROXY_CIDRS = (
    "127.0.0.0/8",
    "::1/128",
    "172.16.0.0/12",
)


# Redes internas (RFC 1918, loopback, ULA IPv6): solo desde ellas se acepta XFF.
_REDES_INTERNAS = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "::1/128",
    "fc00::/7",
)


@lru_cache(maxsize=8)
def _redes(cidrs: tuple[str, ...]) -> tuple[ipaddress._BaseNetwork, ...]:
    out = []
    for c in cidrs:
        c = (c or "").strip()
        if not c:
            continue
        try:
            out.append(ipaddress.ip_network(c, strict=False))
        except ValueError:
            continue
    return tuple(out)


def _redes_confiables() -> tuple[ipaddress._BaseNetwork, ...]:
    cidrs = getattr(settings, "TRUSTED_PROXY_CIDRS", None) or DEFAULT_TRUSTED_PROXY_CIDRS
    if isinstance(cidrs, str):
        cidrs = tuple(x for x in cidrs.split(","))
    return _redes(tuple(cidrs))


def ip_valida(value) -> str | None:
    """Normaliza una IP (v4/v6); None si no es válida."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    # Quitar puerto en IPv4 "1.2.3.4:5678" y corchetes IPv6 "[::1]:80".
    if s.startswith("[") and "]" in s:
        s = s[1 : s.index("]")]
    elif s.count(":") == 1 and "." in s:
        s = s.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        return None


def es_proxy_confiable(ip: str | None) -> bool:
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in red for red in _redes_confiables())


def _remote_puede_reenviar(remote: str | None) -> bool:
    if not remote:
        return False
    if es_proxy_confiable(remote):
        return True
    try:
        addr = ipaddress.ip_address(remote)
    except ValueError:
        return False
    return any(addr in red for red in _redes(_REDES_INTERNAS))


def resolver_ip_cliente(meta) -> str | None:
    """IP del cliente a partir de ``request.META`` (ver reglas del módulo)."""
    remote = ip_valida(meta.get("REMOTE_ADDR"))
    xff = meta.get("HTTP_X_FORWARDED_FOR") or ""
    if not xff or not _remote_puede_reenviar(remote):
        return remote
    entradas = [ip_valida(x) for x in xff.split(",")]
    validas = [x for x in entradas if x]
    for ip in reversed(validas):
        if not es_proxy_confiable(ip):
            return ip
    if validas:
        return validas[0]
    return remote
