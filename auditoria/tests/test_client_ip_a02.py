"""A02: IP de cliente no falsificable vía X-Forwarded-For; IP inválida no pierde el evento."""
import pytest
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from auditoria.audit_service import log_event
from auditoria.client_ip import ip_valida, resolver_ip_cliente
from auditoria.context import ip_address_var
from auditoria.models import AuditEvent
from auditoria.tests.compat import capture_on_commit_callbacks

NGINX_DOCKER = "172.18.0.5"  # nginx clínico / gateway móvil en red Docker


class TestResolverIpCliente:
    def test_cliente_directo_publico_ignora_xff(self):
        meta = {"REMOTE_ADDR": "200.45.10.50", "HTTP_X_FORWARDED_FOR": "190.1.2.3"}
        assert resolver_ip_cliente(meta) == "200.45.10.50"

    def test_detras_de_nginx_toma_ip_real_agregada_por_nginx(self):
        # nginx: $proxy_add_x_forwarded_for = "<lo que mandó el cliente>, <remote_addr real>"
        meta = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "203.0.113.1, 200.45.10.20"}
        assert resolver_ip_cliente(meta) == "200.45.10.20"

    def test_rotar_xff_no_cambia_la_ip(self):
        a = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "203.0.113.1, 200.45.10.20"}
        b = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "203.0.113.2, 200.45.10.20"}
        assert resolver_ip_cliente(a) == resolver_ip_cliente(b) == "200.45.10.20"

    def test_pc_de_la_lan_queda_con_su_ip(self):
        meta = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "192.168.1.20"}
        assert resolver_ip_cliente(meta) == "192.168.1.20"

    def test_gateway_movil_sobrescribe_xff(self):
        meta = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "181.10.20.30"}
        assert resolver_ip_cliente(meta) == "181.10.20.30"

    def test_todo_docker_conserva_comportamiento_previo(self):
        meta = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "172.17.0.1"}
        assert resolver_ip_cliente(meta) == "172.17.0.1"

    def test_entradas_invalidas_se_descartan(self):
        meta = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "invalid-audit-ip, 200.45.10.20"}
        assert resolver_ip_cliente(meta) == "200.45.10.20"
        meta2 = {"REMOTE_ADDR": NGINX_DOCKER, "HTTP_X_FORWARDED_FOR": "invalid-audit-ip"}
        assert resolver_ip_cliente(meta2) == NGINX_DOCKER

    def test_sin_xff_usa_remote(self):
        assert resolver_ip_cliente({"REMOTE_ADDR": "127.0.0.1"}) == "127.0.0.1"

    @override_settings(TRUSTED_PROXY_CIDRS=("10.0.0.0/8",))
    def test_proxies_configurables(self):
        meta = {"REMOTE_ADDR": "10.1.1.1", "HTTP_X_FORWARDED_FOR": "200.45.10.20, 10.9.9.9"}
        assert resolver_ip_cliente(meta) == "200.45.10.20"

    def test_ip_valida(self):
        assert ip_valida("1.2.3.4") == "1.2.3.4"
        assert ip_valida("1.2.3.4:8080") == "1.2.3.4"
        assert ip_valida("[::1]:80") == "::1"
        assert ip_valida("invalid-audit-ip") is None
        assert ip_valida("") is None


@pytest.mark.django_db
def test_ip_invalida_en_contexto_no_pierde_el_evento():
    token = ip_address_var.set("invalid-audit-ip")
    try:
        with capture_on_commit_callbacks(execute=True):
            log_event(action="TEST_A02", entity_type="test.Entidad", entity_id=1)
    finally:
        ip_address_var.reset(token)
    ev = AuditEvent.objects.get(action="TEST_A02")
    assert ev.ip_address is None


@pytest.mark.django_db
def test_xff_manipulado_no_elimina_auditoria_via_middleware():
    """Request real por el middleware: XFF con basura no pierde el evento y guarda la IP real."""
    from django.http import HttpResponse
    from django.test import RequestFactory

    from auditoria.middleware import RequestContextMiddleware

    def vista(request):
        log_event(action="TEST_A02_MW", entity_type="test.Entidad", entity_id=2)
        return HttpResponse("ok")

    req = RequestFactory().post(
        "/x/",
        REMOTE_ADDR=NGINX_DOCKER,
        HTTP_X_FORWARDED_FOR="invalid-audit-ip, 200.45.10.20",
    )
    with capture_on_commit_callbacks(execute=True):
        RequestContextMiddleware(vista)(req)
    ev = AuditEvent.objects.get(action="TEST_A02_MW")
    assert ev.ip_address == "200.45.10.20"


@pytest.mark.django_db
def test_cuota_login_no_se_evade_rotando_xff():
    from api.throttles import AuthLoginThrottle

    cache.clear()
    original = AuthLoginThrottle.rate
    AuthLoginThrottle.rate = "3/min"
    try:
        c = APIClient()
        codes = []
        for i in range(5):
            r = c.post(
                "/api/auth/login/",
                {"username": "nadie", "password": "x"},
                format="json",
                REMOTE_ADDR=NGINX_DOCKER,
                HTTP_X_FORWARDED_FOR=f"203.0.113.{i}, 200.45.10.20",
            )
            codes.append(r.status_code)
        assert codes[-1] == 429, codes
        # Otro cliente real (otra IP agregada por nginx) conserva su cuota.
        r2 = c.post(
            "/api/auth/login/",
            {"username": "nadie", "password": "x"},
            format="json",
            REMOTE_ADDR=NGINX_DOCKER,
            HTTP_X_FORWARDED_FOR="200.45.10.99",
        )
        assert r2.status_code != 429
    finally:
        AuthLoginThrottle.rate = original
        cache.clear()
