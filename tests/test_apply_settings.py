import json
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vocix.config import DEFAULT_LOG_FILE, Config
from vocix.main import VocixApp


def _make_app(config):
    app = VocixApp.__new__(VocixApp)
    app._config = config
    app._tray = MagicMock()
    app._overlay = MagicMock()
    app._stt = MagicMock()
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
    assert {f: state[f] for f in fields if f in state} == {"whisper_model": "small"}  # unverändert
    assert tuple(getattr(app._config, f) for f in fields) == active
    assert "small" in text and "large-v3" not in text and status == "error"
    # Alles andere aus dem Dialog gilt trotzdem
    assert state["overlay_display_seconds"] == app._config.overlay_display_seconds == 3.0


def test_successful_model_change_is_saved(dialog_change, tmp_path):
    new_stt = MagicMock(device="cpu")
    app, state, (text, status) = dialog_change(lambda _config, **_kw: new_stt)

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


@pytest.fixture
def fallback_app(tmp_path, monkeypatch):
    """Gewünscht ist large-v3 auf einem fehlenden Laufwerk, small sprang ein."""
    state_file = tmp_path / "state.json"
    wanted = {"whisper_model": "large-v3", "whisper_model_dir": "X:/weg", "whisper_acceleration": "auto"}
    state_file.write_text(json.dumps(wanted))
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    app = _make_app(Config(language="de", whisper_model="small", whisper_acceleration="cpu",
                           whisper_model_dir=str(tmp_path / "models")))
    app._stt = MagicMock()
    app._stt_reload_lock = threading.Lock()

    def saved():
        state = json.loads(state_file.read_text())
        return {name: state[name] for name in wanted}
    return app, saved, wanted


def test_saving_other_settings_keeps_the_wanted_model(fallback_app):
    app, saved, wanted = fallback_app
    app.apply_settings(replace(app._config, overlay_display_seconds=3.0))
    assert saved() == wanted
    app._reload_stt.assert_not_called()


def test_changing_acceleration_keeps_the_wanted_model(fallback_app):
    app, saved, wanted = fallback_app
    del app._reload_stt
    with patch("vocix.main.WhisperSTT", return_value=MagicMock(device="cpu")):
        app._set_whisper_acceleration("gpu")
        with app._stt_reload_lock:
            pass
    assert saved() == {**wanted, "whisper_acceleration": "gpu"}


def test_model_choice_survives_the_offered_restart(tmp_path, monkeypatch):
    """Neues Modell und neues Log-Level zusammen: Der Neustart bricht das Laden ab."""
    state_file = tmp_path / "state.json"
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    app = _make_app(Config(language="de", whisper_model="small", log_level="INFO"))
    del app._reload_stt
    app._stt_reload_lock = threading.Lock()
    app._quit = MagicMock()
    loading, seen = threading.Event(), []
    monkeypatch.setattr("vocix.main.single_instance", MagicMock())
    monkeypatch.setattr("vocix.main.threading.Timer", MagicMock())
    monkeypatch.setattr("vocix.main.subprocess.Popen",
                        lambda *a, **k: seen.append(json.loads(state_file.read_text())["whisper_model"]))

    def load(_config, **_kw):
        loading.wait(3)
        return MagicMock(device="cpu")

    with patch("vocix.main.WhisperSTT", side_effect=load):
        assert app.apply_settings(replace(app._config, whisper_model="medium", log_level="DEBUG"))
        app.restart()
        loading.set()
        with app._stt_reload_lock:
            pass
    assert seen == ["medium"]


# ---- Log-Pfad ---------------------------------------------------------------

@pytest.fixture
def saved_log_file(tmp_path, monkeypatch):
    """Speichert die Einstellungen mit diesem Log-Pfad und liefert, was in
    state.json steht."""
    state_file = tmp_path / "state.json"
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)

    def save(log_file):
        app = _make_app(Config(language="de"))
        app.apply_settings(replace(app._config, log_file=str(log_file)))
        return json.loads(state_file.read_text()).get("log_file")
    return save


def test_default_log_path_is_not_saved(saved_log_file, tmp_path):
    """Sonst zeigte er nach einem Umzug des Programmordners auf den alten."""
    assert saved_log_file(tmp_path / "eigenes.log") == str(tmp_path / "eigenes.log")
    assert saved_log_file(DEFAULT_LOG_FILE) is None  # entfernt auch den alten Wert


def test_log_path_in_a_deleted_folder_falls_back(tmp_path, monkeypatch):
    """Bis 1.5.3 wurde auch der Standardpfad gespeichert, samt altem Ordner."""
    state_file = tmp_path / "state.json"
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    monkeypatch.delenv("VOCIX_LOG_FILE", raising=False)
    old_folder = tmp_path / "VOCIX alt"
    old_folder.mkdir()
    state_file.write_text(json.dumps({"language": "de", "log_file": str(old_folder / "vocix.log")}))
    assert Config.load(tmp_path / "keine.env").log_file == str(old_folder / "vocix.log")
    old_folder.rmdir()
    assert Config.load(tmp_path / "keine.env").log_file == str(DEFAULT_LOG_FILE)


@pytest.fixture
def load_paths(tmp_path, monkeypatch):
    """Lädt die Konfiguration mit gespeicherten Pfaden; der Standardordner liegt in tmp_path."""
    state_file = tmp_path / "state.json"
    monkeypatch.setattr("vocix.config.STATE_FILE", state_file)
    monkeypatch.setattr("vocix.config.DEFAULT_MODEL_DIR", tmp_path / "VOCIX neu" / "models")
    monkeypatch.setenv("VOCIX_MODEL_DIR", str(tmp_path / "VOCIX neu" / "models"))
    monkeypatch.delenv("VOCIX_LOG_FILE", raising=False)

    def load(**stored):
        state_file.write_text(json.dumps({"language": "de"} | {k: str(v) for k, v in stored.items()}))
        return Config.load(tmp_path / "keine.env")
    return load


def test_models_are_found_after_moving_the_program_folder(load_paths, tmp_path):
    """1.5.0 bis 1.5.2 speicherten auch den Standardordner der Modelle. Wer danach
    den alten Programmordner löscht, soll die mitgenommenen Modelle behalten."""
    old, new = tmp_path / "VOCIX alt" / "models", tmp_path / "VOCIX neu" / "models"
    old.mkdir(parents=True)
    assert load_paths(whisper_model_dir=old).whisper_model_dir == str(old)
    old.rmdir()
    assert load_paths(whisper_model_dir=old).whisper_model_dir == str(old), "wird neu angelegt"
    new.mkdir(parents=True)  # Modelle verschoben, Rest des alten Ordners noch da
    assert load_paths(whisper_model_dir=old).whisper_model_dir == str(new)
    new.rmdir()
    old.parent.rmdir()
    assert load_paths(whisper_model_dir=old).whisper_model_dir == str(new)


def test_paths_on_a_disconnected_drive_are_kept(load_paths, tmp_path):
    """Sonst gingen sie beim nächsten Speichern verloren, obwohl die Platte nur fehlt."""
    (tmp_path / "VOCIX neu" / "models").mkdir(parents=True)
    drive = next(f"{letter}:\\" for letter in "ZYXWVUTSRQP" if not Path(f"{letter}:\\").exists())
    config = load_paths(whisper_model_dir=drive + "Modelle", log_file=drive + "Logs\\vocix.log")
    assert config.whisper_model_dir == drive + "Modelle"
    assert config.log_file == drive + "Logs\\vocix.log"
