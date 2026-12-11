import pytest
from django.test import SimpleTestCase, TransactionTestCase

from pacientes.obras_sociales import ensure_seed_obras_sociales


@pytest.fixture(autouse=True)
def _seed_obras_sociales(request):
    """Catálogo de obras sociales para tests con BD.

    Los tests puros (SimpleTestCase, p. ej. parsers CSV) no tocan la BD: no se
    les fuerza el fixture ``db`` (antes fallaban con DatabaseOperationForbidden).
    """
    inst = getattr(request, "instance", None)
    if isinstance(inst, SimpleTestCase) and not isinstance(inst, TransactionTestCase):
        return
    request.getfixturevalue("db")
    ensure_seed_obras_sociales()
