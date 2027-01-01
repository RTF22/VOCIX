import pytest

from vocix.processing.providers.factory import build_provider


@pytest.fixture(autouse=True)
def fresh_providers():
    """Die App verwendet Clients wieder, jeder Test hat aber seinen eigenen Server."""
    build_provider.cache_clear()
    yield
    build_provider.cache_clear()
