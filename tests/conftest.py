import os
import socket

import pytest


@pytest.fixture(autouse=True)
def _neutral_user(monkeypatch, tmp_path_factory):
    """Windows auf Deutsch und ein leerer Ordner für die Einstellungen.
    `Config.load()` schreibt beim ersten Start die Sprache nach state.json, das
    darf nie die echte Datei treffen."""
    monkeypatch.setattr("vocix.config.windows_ui_language", lambda: "de")
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path_factory.mktemp("appdata") / "VOCIX" / "state.json")


@pytest.fixture(autouse=True)
def _no_internet(monkeypatch):
    """Tests sprechen nur mit dem eigenen Rechner. Sonst lädt einer unbemerkt
    ein Sprachmodell und scheitert, sobald der Server dort nicht antwortet.
    `pytest.fail` kommt auch durch ein `except Exception` im geprüften Code."""
    lookup = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        if host not in ("localhost", "127.0.0.1", "::1", None):
            pytest.fail(f"Test greift auf das Internet zu: {host}")
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)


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
