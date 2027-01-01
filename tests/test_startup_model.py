"""Programmstart ohne ladbares Wunschmodell: Ausweichmodell oder passende Meldung."""
from __future__ import annotations

import errno
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path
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
    """Startet nur den Modell-Teil der App. `disk` = {Ordner: lokale Modelle},
    `online` = das gewünschte Modell lässt sich herunterladen."""
    previous = i18n.get_language()
    i18n.set_language("de")
    monkeypatch.setattr("vocix.config.STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(whisper_stt, "cuda_available", lambda: False)
    dialogs, downloads = [], []
    monkeypatch.setattr(main_module.native_dialog, "show_error", lambda *a: dialogs.append(a))

    run_overlay = MagicMock()

    def run(*, disk=None, error=None, has_avx=True, model="large-v3", online=False):
        disk = {str(k): v for k, v in (disk or {}).items()}

        def load(name, *, download_root, **_kw):
            if name in disk.get(download_root, ()):
                return MagicMock()
            raise LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")

        def download(name, folder, on_progress):
            downloads.append(name)
            if not online:
                raise error or _offline_error()
            on_progress(121_000_000, 484_000_000)
            on_progress(484_000_000, 484_000_000)
            disk[folder] = [name]

        monkeypatch.setattr(whisper_stt, "WhisperModel", load)
        monkeypatch.setattr(whisper_stt, "_download", download)
        monkeypatch.setattr(whisper_stt, "cpu_supports_avx", lambda: has_avx)
        app = VocixApp.__new__(VocixApp)
        app._config = Config(language="de", whisper_model=model, whisper_acceleration="auto",
                             whisper_model_dir=str(tmp_path / "models"))
        app._overlay = run_overlay
        app._quit_event = threading.Event()
        app._startup_notice = None
        run.loaded = app._load_initial_stt()
        return app

    run.dialogs, run.downloads, run.overlay = dialogs, downloads, run_overlay
    yield run
    i18n.set_language(previous)


def test_falls_back_to_model_on_disk(start, tmp_path):
    app = start(disk={tmp_path / "models": ["tiny", "small"]})

    assert start.loaded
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
    start(error=error)
    assert not start.loaded
    [(_title, body)] = start.dialogs
    assert expected in body
    assert unexpected not in body and "AVX" not in body


def test_unusable_folder_is_named(start, tmp_path, monkeypatch):
    monkeypatch.setattr(whisper_stt, "DEFAULT_MODEL_DIR", tmp_path / "leer")
    (tmp_path / "models").write_text("Datei statt Ordner")
    start()
    assert not start.loaded
    assert str(tmp_path / "models") in start.dialogs[0][1]
    assert "Schreibrechte" in start.dialogs[0][1]


def test_avx_message_for_cpu_without_avx(start, tmp_path):
    start(error=RuntimeError("illegal instruction"), has_avx=False)
    assert not start.loaded
    assert "AVX" in start.dialogs[0][1]


def test_interrupted_download_is_completed(monkeypatch, tmp_path):
    """Nach einem Abbruch gibt es den Modellordner schon, aber keine model.bin.
    Das Laden scheitert dann mit RuntimeError statt „nicht gefunden“."""
    downloads = []

    def load(_name, **_kw):
        if not downloads:
            raise RuntimeError("Unable to open file 'model.bin' in model 'x'")
        return MagicMock()

    monkeypatch.setattr(whisper_stt, "WhisperModel", load)
    monkeypatch.setattr(whisper_stt, "_download", lambda name, folder, _progress: downloads.append((name, folder)))
    whisper_stt.WhisperSTT(Config(whisper_model="small", whisper_acceleration="cpu", whisper_model_dir=str(tmp_path)))
    assert downloads == [("small", str(tmp_path))]


def test_download_reports_progress(monkeypatch, tmp_path):
    """So ruft huggingface_hub die Fortschrittsanzeige auf: ein Balken für die
    Bytes, dessen Gesamtgröße erst nach und nach feststeht, und einer für die Dateien."""
    def snapshot_download(repo, *, cache_dir, allow_patterns, tqdm_class):
        assert (repo, cache_dir) == ("Systran/faster-whisper-small", str(tmp_path))
        assert "model.bin" in allow_patterns
        data = tqdm_class(desc="Downloading", total=0, initial=0, unit="B", unit_scale=True)
        files = tqdm_class([1, 2], desc="Fetching 2 files", total=2)
        data.total += 2_000
        data.update(2_000)
        data.total += 484_000_000
        data.refresh()
        for _ in files:
            data.update(121_000_000)
        data.set_description("Download complete")

    monkeypatch.setattr("huggingface_hub.snapshot_download", snapshot_download)
    seen = []
    whisper_stt._download("small", str(tmp_path), lambda done, total: seen.append((done, total)))
    assert seen == [(121_002_000, 484_002_000), (242_002_000, 484_002_000)]


@pytest.fixture
def starting(monkeypatch):
    """App kurz vor dem Laden des Modells, mit Protokoll der Schritte."""
    app = VocixApp.__new__(VocixApp)
    steps = []
    app._config = Config(language="de")
    app._overlay = MagicMock()
    app._overlay.show_temporary.side_effect = lambda text, *_a, **_kw: steps.append(text)
    app._tray = MagicMock()
    app._quit_event = threading.Event()
    app._stt_reload_lock = threading.Lock()
    app._stt_reload_lock.acquire()
    app._startup_notice = None
    app._current_mode = "clean"
    app._wakeword_enabled = False
    app._processors = {m: MagicMock(**{"warm_up.side_effect": partial(steps.append, f"warm_up {m}")})
                       for m in ("business", "rage", "latex")}
    app._quit = lambda: steps.append("quit")
    app._maybe_show_llm_migration_hint = app._report_replaced_hotkeys = lambda: None
    app._finish_update = lambda: steps.append("finish_update")
    return app, steps


def test_update_is_confirmed_only_after_the_model_works(starting):
    """Bis dahin kann der Update-Helfer noch zur alten Version zurück."""
    app, steps = starting
    app._load_initial_stt = lambda: steps.append("geladen") or True
    app._finish_start()
    assert steps == ["geladen", i18n.t("overlay.ready"), "finish_update",
                     "warm_up business", "warm_up rage", "warm_up latex"]
    assert app._exit_code == 0 and not app.is_loading


@pytest.mark.parametrize("packaged", [True, False])
def test_installed_version_is_synced_by_the_packaged_app_only(starting, monkeypatch, packaged):
    app, steps = starting
    app._load_initial_stt = lambda: True
    monkeypatch.setattr(main_module.updater, "is_frozen_bundle", lambda: packaged)
    sync = MagicMock(side_effect=PermissionError("Registry gesperrt"))
    monkeypatch.setattr(main_module.install_info, "sync_display_version", sync)
    app._finish_start()
    assert sync.called == packaged
    assert steps[-1] == "warm_up latex", "ein Fehler dabei hält den Start nicht auf"


@pytest.mark.parametrize("load", [lambda: False, MagicMock(side_effect=ValueError("unerwartet"))])
def test_failed_start_ends_with_error_code(starting, load):
    app, steps = starting
    app._load_initial_stt = load
    app._finish_start()
    assert steps == ["quit"]
    assert app._exit_code == 1


def test_quit_while_loading_stops_the_rest(starting):
    app, steps = starting
    app._load_initial_stt = lambda: app._quit_event.set() or True
    app._finish_start()
    assert steps == []


def test_missing_network_is_no_reason_to_give_up_the_gpu(monkeypatch, tmp_path):
    def fail(*_a, **_kw):
        raise _offline_error()

    monkeypatch.setattr(whisper_stt, "WhisperModel", fail)
    monkeypatch.setattr(whisper_stt, "_download", fail)
    monkeypatch.setattr(whisper_stt, "cuda_available", lambda: True)
    config = Config(whisper_acceleration="gpu", whisper_model_dir=str(tmp_path))
    with pytest.raises(LocalEntryNotFoundError):
        whisper_stt.load_stt(config)
    assert config.whisper_acceleration == "gpu"


def test_downloads_use_plain_http():
    """Über Xet meldet huggingface_hub nur etwa alle 65 MB einen Fortschritt."""
    code = "import vocix.main, huggingface_hub.constants as c; assert c.HF_HUB_DISABLE_XET"
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60, cwd=Path(__file__).resolve().parent.parent)


# ---- Fenster für den ersten Start -----------------------------------------

def _steps(overlay):
    return list(dict.fromkeys(call[0] for call in overlay.method_calls))


def test_first_start_shows_the_download_in_a_window(start):
    app = start(model="small", online=True)
    assert start.loaded and app._setup_open
    assert _steps(start.overlay) == ["open_setup", "setup_progress", "setup_preparing"]
    # Schon vor der ersten Meldung des Downloads, die auf langsamen Leitungen dauert
    assert [c.args for c in start.overlay.setup_progress.call_args_list] == [(0, 0), (121_000_000, 484_000_000)]


def test_no_window_when_the_model_is_there(start, tmp_path):
    app = start(model="small", disk={tmp_path / "models": ["small"]})
    assert start.overlay.method_calls == [] and not app._setup_open


def test_failed_download_closes_the_window_and_names_the_cause(start):
    app = start(model="small")
    assert not start.loaded and not app._setup_open
    assert _steps(start.overlay)[-1] == "close_setup"
    assert "Internetverbindung" in start.dialogs[0][1]


@pytest.mark.parametrize("after_interruption", [False, True])
def test_full_disk_is_not_reported_as_a_network_problem(start, after_interruption):
    error = OSError(errno.ENOSPC, "No space left on device")
    if after_interruption:  # huggingface_hub setzt den Download im except-Zweig fort
        error.__context__ = TimeoutError("read timed out")
    start(model="small", error=error)
    assert "genug Platz" in start.dialogs[0][1] and "Internet" not in start.dialogs[0][1]


def test_substitute_model_after_a_failed_download(start, tmp_path):
    app = start(model="small", disk={tmp_path / "models": ["tiny"]})
    assert start.loaded and "tiny" in app._startup_notice
    assert not app._setup_open and _steps(start.overlay)[-1] == "close_setup"


def test_cpu_without_avx_is_told_before_the_download(start):
    """Sonst lüde der Nutzer 500 MB, um danach zu erfahren, dass es nicht geht."""
    start(model="small", online=True, has_avx=False)
    assert "AVX" in start.dialogs[0][1]
    assert start.downloads == [] and start.overlay.method_calls == []


def test_ready_page_replaces_the_ready_message(starting):
    app, steps = starting
    app._setup_open = True
    app._load_initial_stt = lambda: True
    app._finish_start()
    app._overlay.setup_ready.assert_called_once_with("pause")
    assert i18n.t("overlay.ready") not in steps


def test_model_switch_shows_nothing_before_the_size_is_known(starting):
    app, _steps = starting
    show = app._show_download("medium")
    show(0, 0)
    app._overlay.show.assert_not_called()
    show(121_000_000, 484_000_000)
    assert "25" in app._overlay.show.call_args.args[0]
