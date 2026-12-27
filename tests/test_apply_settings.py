import json
import threading
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest

from vocix.config import Config
from vocix.main import VocixApp


def _make_app(config):
    app = VocixApp.__new__(VocixApp)
    app._config = config
    app._tray = MagicMock()
    app._overlay = MagicMock()
    app._reload_stt = MagicMock()
    app._rebind_hotkeys = MagicMock()
    return app


@pytest.fixture
def dialog_change(tmp_path, monkeypatch):
    """Wechselt im Dialog von small auf large-v3 und wartet das Laden ab.
    Liefert (App, state.json, letzte Overlay-Meldung)."""
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps({"whisper_model": "small"}))
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    def run(load):
        app = _make_app(Config(language="de", whisper_model="small", whisper_acceleration="cpu",
                               whisper_model_dir=str(tmp_path / "alt")))
        del app._reload_stt  # die echte Methode
        app._stt = MagicMock(name="altes Modell")
        app._stt_reload_lock = threading.Lock()
        done = threading.Event()
        messages = []

        def show_temporary(text, status="done", seconds=None):
            messages.append((text, status))
            if status == "error" or "large-v3" in text:
                done.set()

        app._overlay.show_temporary.side_effect = show_temporary
        with patch("vocix.main.WhisperSTT", side_effect=load):
            app.apply_settings(replace(
                app._config, whisper_model="large-v3", whisper_acceleration="auto",
                whisper_model_dir=str(tmp_path / "neu"), overlay_display_seconds=3.0))
            assert done.wait(3)
            with app._stt_reload_lock:  # Worker ist fertig
                pass
        return app, json.loads(state_file.read_text()), messages[-1]
    return run


def test_failed_model_change_keeps_active_model(dialog_change, tmp_path):
    app, state, (text, status) = dialog_change(RuntimeError("Download abgebrochen"))

    active = ("small", "cpu", str(tmp_path / "alt"))
    fields = ("whisper_model", "whisper_acceleration", "whisper_model_dir")
    assert tuple(state[f] for f in fields) == active
    assert tuple(getattr(app._config, f) for f in fields) == active
    assert "small" in text and "large-v3" not in text and status == "error"
    # Alles andere aus dem Dialog gilt trotzdem
    assert state["overlay_display_seconds"] == app._config.overlay_display_seconds == 3.0


def test_successful_model_change_is_saved(dialog_change, tmp_path):
    new_stt = MagicMock(device="cpu")
    app, state, (text, status) = dialog_change(lambda _config: new_stt)

    wanted = ("large-v3", "auto", str(tmp_path / "neu"))
    fields = ("whisper_model", "whisper_acceleration", "whisper_model_dir")
    assert tuple(state[f] for f in fields) == wanted
    assert tuple(getattr(app._config, f) for f in fields) == wanted
    assert app._stt is new_stt
    assert "large-v3" in text and status == "done"


def test_apply_settings_writes_state(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    app = _make_app(Config(language="de", whisper_model="small"))

    new_cfg = replace(app._config, language="en", hotkey_record="f9")
    restart = app.apply_settings(new_cfg)

    saved = json.loads(state_file.read_text())
    assert saved["language"] == "en"
    assert saved["hotkey_record"] == "f9"
    app._rebind_hotkeys.assert_called_once()
    app._tray.refresh.assert_called_once()
    assert restart is False


def test_apply_settings_updates_config_in_place(tmp_path, monkeypatch):
    """Die gemeinsame Config-Instanz wird in-place aktualisiert (nicht ersetzt),
    damit Komponenten mit eigener Referenz den neuen Stand live sehen."""
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    app = _make_app(Config(language="de", whisper_model="small"))
    shared_ref = app._config

    app.apply_settings(replace(app._config, language="en"))

    assert app._config is shared_ref  # gleiche Instanz
    assert app._config.language == "en"


def test_apply_settings_rebinds_only_on_hotkey_change(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    app = _make_app(Config(language="de", overlay_display_seconds=1.5))

    # Nur ein Nicht-Hotkey-Feld ändern → kein Rebind
    app.apply_settings(replace(app._config, overlay_display_seconds=3.0))

    app._rebind_hotkeys.assert_not_called()


def test_apply_settings_reports_restart_for_log_change(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    app = _make_app(Config(language="de", log_level="INFO"))

    restart = app.apply_settings(replace(app._config, log_level="DEBUG"))

    assert restart is True


def test_apply_settings_skips_reload_when_unchanged(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    state_file.write_text("{}")
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    app = _make_app(Config(language="de", whisper_model="small"))

    app.apply_settings(replace(app._config))

    app._reload_stt.assert_not_called()
    app._rebind_hotkeys.assert_not_called()


@pytest.mark.parametrize("running", [True, False])
def test_new_microphone_applies_to_wakeword(tmp_path, monkeypatch, running):
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    app = _make_app(Config(language="de"))
    app._wakeword = MagicMock(is_running=running)
    app.apply_settings(replace(app._config, input_device="Mikrofon (Headset)"))
    assert json.loads((tmp_path / "state.json").read_text())["input_device"] == "Mikrofon (Headset)"
    assert [c[0] for c in app._wakeword.method_calls] == (["stop", "start"] if running else [])
