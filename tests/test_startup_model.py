"""Programmstart ohne ladbares Wunschmodell: Ausweichmodell oder passende Meldung."""
from __future__ import annotations

from unittest.mock import MagicMock

import httpx
import pytest
from huggingface_hub.errors import LocalEntryNotFoundError

from vocix import i18n
from vocix import main as main_module
from vocix.config import Config
from vocix.main import VocixApp
from vocix.stt import whisper_stt


def _offline_error() -> Exception:
    """So kommt ein fehlgeschlagener Download aus faster-whisper an."""
    error = LocalEntryNotFoundError("Got: ConnectError. An error happened while trying to locate the files")
    error.__cause__ = httpx.ConnectError("[WinError 10061] Verbindung verweigert")
    return error


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Startet nur den Modell-Teil der App. `disk` = {Ordner: lokale Modelle}."""
    previous = i18n.get_language()
    i18n.set_language("de")
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(whisper_stt, "cuda_available", lambda: False)
    dialogs = []
    monkeypatch.setattr(main_module.native_dialog, "show_error", lambda *a: dialogs.append(a))

    def run(*, disk=None, error=None, has_avx=True, model="large-v3"):
        disk = {str(k): v for k, v in (disk or {}).items()}

        def load(name, *, download_root, local_files_only=False, **_kw):
            if name in disk.get(download_root, ()):
                return MagicMock()
            raise (LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")
                   if local_files_only else error or _offline_error())

        monkeypatch.setattr(whisper_stt, "WhisperModel", load)
        monkeypatch.setattr(whisper_stt, "cpu_supports_avx", lambda: has_avx)
        app = VocixApp.__new__(VocixApp)
        app._config = Config(language="de", whisper_model=model, whisper_acceleration="auto",
                             whisper_model_dir=str(tmp_path / "models"))
        app._overlay = MagicMock()
        app._startup_notice = None
        app._load_initial_stt()
        return app

    run.dialogs = dialogs
    yield run
    i18n.set_language(previous)


def test_falls_back_to_model_on_disk(start, tmp_path):
    app = start(disk={tmp_path / "models": ["tiny", "small"]})

    assert app._config.whisper_model == "small"  # das bessere der beiden
    assert app._stt._config is app._config
    assert "large-v3" in app._startup_notice and "small" in app._startup_notice
    assert start.dialogs == []


def test_fallback_does_not_change_the_saved_choice(start, tmp_path):
    """Beim nächsten Start mit Internet soll das gewünschte Modell geladen werden."""
    start(disk={tmp_path / "models": ["small"]})
    assert not (tmp_path / "state.json").exists()


def test_uses_default_folder_when_configured_one_is_gone(start, tmp_path, monkeypatch):
    default = tmp_path / "standard"
    monkeypatch.setattr(whisper_stt, "DEFAULT_MODEL_DIR", default)
    (tmp_path / "models").write_text("Datei statt Ordner")

    app = start(disk={default: ["large-v3"]})

    assert (app._config.whisper_model, app._config.whisper_model_dir) == ("large-v3", str(default))
    # Das Modell ist ja da, es fehlt der Ordner
    assert "Modellordner" in app._startup_notice and "large-v3" not in app._startup_notice


def _caused_by(error: Exception, cause: Exception) -> Exception:
    error.__cause__ = cause
    return error


@pytest.mark.parametrize("error,expected,unexpected", [
    (_offline_error(), "Internetverbindung", "Schreibrechte"),
    # Eine Firewall meldet sich als PermissionError, ist aber kein Ordnerproblem
    (_caused_by(httpx.ConnectError("blockiert"), PermissionError(13, "[WinError 10013] Socketzugriff verboten")),
     "Internetverbindung", "Schreibrechte"),
    # Abgebrochener Download: Ordner da, Modelldatei fehlt
    (RuntimeError("Unable to open file 'model.bin' in model 'C:\\models\\x'"), "Internetverbindung", "Schreibrechte"),
    (PermissionError(13, "Zugriff verweigert"), "Schreibrechte", "Internetverbindung"),
    (OSError(28, "No space left on device"), "Schreibrechte", "Internetverbindung"),
    (RuntimeError("etwas anderes"), "etwas anderes", "Internetverbindung"),
])
def test_message_names_the_cause(start, error, expected, unexpected):
    with pytest.raises(SystemExit) as exit_info:
        start(error=error)
    assert exit_info.value.code == 1
    [(_title, body)] = start.dialogs
    assert expected in body
    assert unexpected not in body and "AVX" not in body


def test_unusable_folder_is_named(start, tmp_path, monkeypatch):
    monkeypatch.setattr(whisper_stt, "DEFAULT_MODEL_DIR", tmp_path / "leer")
    (tmp_path / "models").write_text("Datei statt Ordner")
    with pytest.raises(SystemExit):
        start()
    assert str(tmp_path / "models") in start.dialogs[0][1]
    assert "Schreibrechte" in start.dialogs[0][1]


def test_avx_message_for_cpu_without_avx(start, tmp_path):
    with pytest.raises(SystemExit):
        start(error=RuntimeError("illegal instruction"), has_avx=False)
    assert "AVX" in start.dialogs[0][1]


def test_interrupted_download_is_completed(monkeypatch, tmp_path):
    """Nach einem Abbruch gibt es den Modellordner schon, aber keine model.bin.
    Der Offline-Versuch scheitert dann mit RuntimeError statt „nicht gefunden“."""
    attempts = []

    def load(_name, *, local_files_only=False, **_kw):
        attempts.append(local_files_only)
        if local_files_only:
            raise RuntimeError("Unable to open file 'model.bin' in model 'x'")
        return MagicMock()

    monkeypatch.setattr(whisper_stt, "WhisperModel", load)
    whisper_stt.WhisperSTT(Config(whisper_acceleration="cpu", whisper_model_dir=str(tmp_path)))
    assert attempts == [True, False]


def test_missing_network_is_no_reason_to_give_up_the_gpu(monkeypatch, tmp_path):
    def load(*_a, **_kw):
        raise _offline_error()

    monkeypatch.setattr(whisper_stt, "WhisperModel", load)
    monkeypatch.setattr(whisper_stt, "cuda_available", lambda: True)
    config = Config(whisper_acceleration="gpu", whisper_model_dir=str(tmp_path))
    with pytest.raises(LocalEntryNotFoundError):
        whisper_stt.load_stt(config)
    assert config.whisper_acceleration == "gpu"
