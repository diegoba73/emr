"""
Pytest configuration for Django tests.
"""
import os
import django
from django.conf import settings

# Configure Django settings before importing models
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'synesis.settings')

# Setup Django
if not settings.configured:
    django.setup()




def pytest_collection_modifyitems(config, items):
    """
    Tests marcados ``@pytest.mark.postgres`` (concurrencia real con hilos,
    select_for_update, constraints) se saltean en SQLite con motivo explícito:
    SQLite en memoria bloquea la tabla completa y no es evidencia equivalente.
    Se ejecutan en el job PostgreSQL (ver .github/workflows/smoke.yml).
    """
    import pytest

    engine = settings.DATABASES.get('default', {}).get('ENGINE', '')
    if 'postgresql' in engine:
        return
    skip_pg = pytest.mark.skip(
        reason='Requiere PostgreSQL (concurrencia/locks reales); SQLite no es equivalente.'
    )
    for item in items:
        if item.get_closest_marker('postgres') is not None:
            item.add_marker(skip_pg)
