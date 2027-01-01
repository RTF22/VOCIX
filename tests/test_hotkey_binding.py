"""Tests für das Binden der Hotkeys: Übernahme aus dem Dialog und Start.

Die Bindefunktionen von `keyboard` sind ersetzt, die Fakes rufen aber dieselben
Parser auf wie das Original und werfen damit an denselben Stellen ValueError.
"""
import json
import threading
import time
from dataclasses import replace
from unittest.mock import MagicMock

import keyboard
import pytest

from vocix import i18n
from vocix.config import Config
from vocix.main import VocixApp

_FIELDS = ("hotkey_record", "hotkey_mode_a", "hotkey_mode_b", "hotkey_mode_c", "hotkey_mode_d")


@pytest.fixture
def bound(monkeypatch):
    """Liste der aktuell gebundenen Hotkeys."""
    active = []

    def on_key(key, _callback, suppress=False):
        keyboard.key_to_scan_codes(key)
        active.append(key)

    def add_hotkey(hotkey, _callback):
        keyboard.parse_hotkey_combinations(hotkey)
        active.append(hotkey)

    monkeypatch.setattr(keyboard, "on_press_key", on_key)
    monkeypatch.setattr(keyboard, "on_release_key", lambda *a, **k: None)
    monkeypatch.setattr(keyboard, "add_hotkey", add_hotkey)
    monkeypatch.setattr(keyboard, "unhook_all", active.clear)
    return active


@pytest.fixture
def state_file(monkeypatch, tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", path)
    monkeypatch.setattr("vocix.config.APP_DIR", tmp_path)  # keine echte .env lesen
    for name in _FIELDS:
        monkeypatch.delenv(f"VOCIX_{name.upper()}", raising=False)
    return path


def _hotkeys(config):
    return [getattr(config, name) for name in _FIELDS]


# ---- apply_settings -----------------------------------------------------

def _make_app(config):
    app = VocixApp.__new__(VocixApp)
    app._config = config
    app._tray = MagicMock()
    app._overlay = MagicMock()
    app._injector = None
    app._reload_stt = MagicMock()
    app._register_hotkeys()
    return app


def test_apply_settings_binds_and_saves_new_hotkeys(state_file, bound):
    app = _make_app(Config(language="de"))

    app.apply_settings(replace(app._config, hotkey_record="f9", hotkey_mode_a="ctrl+alt+1"))

    assert bound == ["f9", "ctrl+alt+1", "ctrl+shift+2", "ctrl+shift+3", "ctrl+shift+l"]
    assert app._config.hotkey_record == "f9"
    assert json.loads(state_file.read_text())["hotkey_mode_a"] == "ctrl+alt+1"


@pytest.mark.parametrize("change", [
    {"hotkey_mode_c": "strg+umschalt+foo"},
    {"hotkey_mode_a": ""},
    {"hotkey_record": "foo"},
])
def test_apply_settings_keeps_everything_when_binding_fails(state_file, bound, change):
    state_file.write_text('{"language": "de"}')
    app = _make_app(Config(language="de", overlay_display_seconds=1.5))
    before = replace(app._config)
    old_hotkeys = list(bound)

    with pytest.raises(ValueError):
        app.apply_settings(replace(app._config, overlay_display_seconds=4.0, **change))

    assert bound == old_hotkeys  # alte Hotkeys wieder aktiv, keine doppelt
    assert app._config == before
    assert json.loads(state_file.read_text()) == {"language": "de"}
    app._reload_stt.assert_not_called()
    app._overlay.show_temporary.assert_not_called()  # kein „Gespeichert"


def test_failed_apply_raises_dedicated_error(state_file, bound):
    from vocix.hotkeys import HotkeyBindError
    app = _make_app(Config(language="de"))
    with pytest.raises(HotkeyBindError, match="foo"):
        app.apply_settings(replace(app._config, hotkey_mode_c="foo"))


def test_dialog_gets_error_even_if_restoring_fails(state_file, bound, monkeypatch):
    from vocix.hotkeys import HotkeyBindError
    app = _make_app(Config(language="de"))

    def broken(*_a, **_k):
        raise OSError("Hook abgelehnt")

    monkeypatch.setattr(keyboard, "on_press_key", broken)
    with pytest.raises(HotkeyBindError, match="Hook abgelehnt"):
        app.apply_settings(replace(app._config, hotkey_record="f9"))
    assert app._config.hotkey_record == "pause"
    assert json.loads(state_file.read_text()) == {}


# ---- Start --------------------------------------------------------------

@pytest.fixture
def start_app(monkeypatch, state_file, bound):
    """Startet VOCIX bis zum Ende von run(), ohne Modell, Tray, Mikrofon, Netz."""
    for name in ("_setup_logging", "StatusOverlay", "AudioRecorder", "TextInjector",
                 "History", "Stats", "SnippetExpander", "TrayApp"):
        monkeypatch.setattr(f"vocix.main.{name}", MagicMock())
    monkeypatch.setattr("vocix.main.load_stt", lambda _c, **_kw: (MagicMock(), False))
    monkeypatch.setattr("vocix.main.cuda_available", lambda: False)
    monkeypatch.setattr("vocix.main.wakeword.is_available", lambda: False)
    monkeypatch.setattr("vocix.main.updater.check_async", MagicMock())
    language = i18n.get_language()

    def start():
        app = VocixApp()
        running = threading.Thread(target=app.run)
        running.start()
        while app._stt is None or app.is_loading:
            time.sleep(0.01)
        # Die Hinweise kommen erst nach dem Laden. Ein früheres Beenden würde sie abschneiden.
        for thread in threading.enumerate():
            if thread.name == "Start":
                thread.join(10)
                assert not thread.is_alive()
        app._quit_event.set()
        running.join(5)
        return app

    yield start
    i18n.set_language(language)


def _notices(app):
    return [c.args[0] for c in app._overlay.show_temporary.call_args_list]


def test_start_with_invalid_hotkey_in_state(state_file, bound, start_app, caplog):
    state_file.write_text(json.dumps({"language": "de", "hotkey_mode_a": "strg+umschalt+foo"}))

    app = start_app()

    assert bound == ["pause", "ctrl+shift+1", "ctrl+shift+2", "ctrl+shift+3", "ctrl+shift+l"]
    notice = _notices(app)[-1]  # letzte Meldung, sonst überdeckt „VOCIX bereit" sie
    assert "strg+umschalt+foo" in notice
    assert "ctrl+shift+1" in notice
    assert "Hotkey Modus Clean" in notice
    assert "strg+umschalt+foo" in caplog.text
    # state.json ist korrigiert, der Rest bleibt
    assert json.loads(state_file.read_text())["hotkey_mode_a"] == "ctrl+shift+1"
    assert json.loads(state_file.read_text())["language"] == "de"

    # Zweiter Start: kein Hinweis mehr
    app._overlay.show_temporary.reset_mock()
    app = start_app()
    assert not any("foo" in n for n in _notices(app))


def test_start_with_ptt_combo_in_env(state_file, bound, start_app, monkeypatch):
    monkeypatch.setenv("VOCIX_HOTKEY_RECORD", "ctrl+shift+space")

    app = start_app()

    assert bound[0] == "pause"
    assert "ctrl+shift+space" in _notices(app)[-1]
    # Nicht nach state.json schreiben: das würde eine spätere Korrektur der .env überdecken
    assert "hotkey_record" not in json.loads(state_file.read_text())


def test_start_with_default_already_taken(state_file, bound, start_app):
    state_file.write_text(json.dumps({"hotkey_mode_a": "ctrl+shift+2", "hotkey_mode_b": "foo"}))
    start_app()
    assert len(bound) == 5
    assert len(set(bound)) == 5


def test_ready_page_appears_once_the_hotkeys_work(bound, start_app, monkeypatch):
    """Vorher stimmte „VOCIX ist bereit“ noch nicht."""
    def load_stt(_config, *, on_progress):
        on_progress(0, 0)
        return MagicMock(), False

    monkeypatch.setattr("vocix.main.load_stt", load_stt)
    bound_when_ready = []
    monkeypatch.setattr("vocix.main.StatusOverlay", lambda _c: MagicMock(
        setup_ready=lambda hotkey: bound_when_ready.append((hotkey, len(bound)))))
    app = start_app()
    assert bound_when_ready == [("pause", 5)]
    assert i18n.t("overlay.ready") not in _notices(app), "steht schon im Fenster"


def test_start_without_problems_shows_no_notice(bound, start_app):
    app = start_app()
    assert len(_notices(app)) == 1  # nur „VOCIX bereit"
