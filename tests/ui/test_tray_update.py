"""Update-Suche und Update-Einträge im Tray, Meldung nach einem gescheiterten Update."""
from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest

from vocix import i18n, updater
from vocix.config import Config
from vocix.main import VocixApp
from vocix.ui.tray import TrayApp


@pytest.fixture(autouse=True)
def german():
    previous = i18n.get_language()
    i18n.set_language("de")
    yield
    i18n.set_language(previous)


@pytest.fixture
def tray():
    return TrayApp(current_mode="clean", on_mode_change=MagicMock(), on_quit=MagicMock(),
                   config=Config(language="de"), on_overlay_message=MagicMock(), on_install_update=MagicMock())


def _search(tray) -> tuple[str, str]:
    """Führt die manuelle Suche aus und liefert die letzte Meldung."""
    tray._on_manual_check()
    for thread in threading.enumerate():
        if thread.name == "ManualUpdateCheck":
            thread.join(5)
    return tray._on_overlay_message.call_args.args


def test_manual_search_without_network_reports_an_error(tray, monkeypatch):
    monkeypatch.setattr(updater, "check_latest", MagicMock(side_effect=updater.UpdateCheckError("no net")))
    message, status = _search(tray)
    assert status == "error"
    assert message != i18n.t("toast.up_to_date")
    assert "toast." not in message  # Text ist übersetzt


def test_manual_search_up_to_date(tray, monkeypatch):
    monkeypatch.setattr(updater, "check_latest", lambda *_a, **_kw: None)
    assert _search(tray) == (i18n.t("toast.up_to_date"), "done")


@pytest.mark.parametrize("sha256, offered", [("a" * 64, True), (None, False)])
def test_install_is_only_offered_with_checksum(tray, monkeypatch, sha256, offered):
    monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
    tray._update_info = updater.UpdateInfo(version="9.9.9", url="https://x", notes="",
                                           asset_url="https://x/zip", sha256=sha256)
    texts = [item.text for item in tray._build_menu().items]
    assert i18n.t("tray.update_available", version="9.9.9") in texts  # öffnet die Release-Seite
    assert (i18n.t("tray.update_install", version="9.9.9") in texts) is offered


@pytest.mark.parametrize("result, reported", [(False, True), (True, False), (None, False)])
def test_failed_update_is_reported_on_start(monkeypatch, result, reported):
    monkeypatch.setattr(updater, "finish_update", lambda: result)
    app = VocixApp.__new__(VocixApp)
    app._overlay = MagicMock()
    app._finish_update()
    assert app._overlay.show_temporary.called is reported
    if reported:
        assert app._overlay.show_temporary.call_args.args[:2] == (i18n.t("overlay.update_rolled_back"), "error")
