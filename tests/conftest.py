import os

import pytest


@pytest.fixture(autouse=True)
def _restore_environment():
    """`Config.load()` liest eine `.env` in die Umgebung des Prozesses. Ohne
    Zurücksetzen hinge das Ergebnis der folgenden Tests davon ab, ob auf dem
    Rechner eine liegt."""
    before = dict(os.environ)
    yield
    if dict(os.environ) != before:
        os.environ.clear()
        os.environ.update(before)
