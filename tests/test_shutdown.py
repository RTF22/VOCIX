"""Beenden und Neustarten mit echtem Overlay-Thread.

Läuft in eigenen Prozessen: Ein Fehler beim Abbau von Tk zeigt sich erst am
Exit-Code (`Tcl_AsyncDelete: async handler deleted by the wrong thread`).
"""
import os
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import vocix
from vocix import single_instance
from vocix.main import VocixApp

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows")


def _run(tmp_path, body: str) -> subprocess.CompletedProcess:
    script = tmp_path / "ablauf.py"
    script.write_text(textwrap.dedent("""\
        import threading, time
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from vocix import single_instance
        from vocix.config import Config
        from vocix.main import VocixApp
        from vocix.ui.overlay import StatusOverlay

        def make_app():
            app = VocixApp.__new__(VocixApp)
            app._config = Config()
            app._overlay = StatusOverlay(app._config)
            app._tray = MagicMock()
            app._wakeword = None
            app._running = True
            app._quit_event = threading.Event()
            return app

        def wait_for(condition):
            deadline = time.monotonic() + 5
            while not condition() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert condition()
        """) + textwrap.dedent(body), encoding="utf-8")
    env = {**os.environ, "APPDATA": str(tmp_path), "VOCIX_LOG_FILE": str(tmp_path / "vocix.log"),
           "PYTHONPATH": str(Path(vocix.__file__).parents[1])}
    return subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=45)


@pytest.mark.parametrize("window", ["", "app.open_settings()\nwait_for(lambda: app._overlay._settings_dialog)",
                                    "app._overlay.show_stats('Statistik', 'Text')\nwait_for(lambda: app._overlay._stats_window)"],
                         ids=["overlay", "settings", "stats"])
def test_quit_ends_with_exit_code_0(tmp_path, window):
    result = _run(tmp_path, f"""
app = make_app()
app._overlay.show("Aufnahme", "recording")
{window}
with patch("vocix.main.keyboard"):
    app._quit()
assert not app._overlay._thread.is_alive()
app._overlay.show("nach dem Ende")
print("fertig")
""")
    assert (result.returncode, result.stdout.strip()) == (0, "fertig"), result.stderr


def test_restart_from_dialog_ends_this_instance(tmp_path):
    """Der Dialog ruft restart() im Tk-Thread auf, auf den _quit() wartet."""
    result = _run(tmp_path, """
        single_instance._MUTEX_NAME += "-test"
        assert single_instance.acquire()
        app = make_app()
        free = []

        def start_new_instance(*args, **kwargs):
            single_instance._handle, own = None, single_instance._handle
            free.append(single_instance.acquire())
            single_instance._handle = own

        with patch("vocix.main.subprocess.Popen", start_new_instance), \\
                patch("vocix.main.keyboard"), patch("vocix.main.threading.Timer") as timer:
            app._overlay._schedule(app.restart)
            wait_for(app._quit_event.is_set)
            assert timer.called
        assert free == [True], "die neue Instanz würde sich als Zweitstart beenden"
        print("fertig")
        """)
    assert (result.returncode, result.stdout.strip()) == (0, "fertig"), result.stderr


def test_failed_restart_keeps_this_instance(monkeypatch):
    monkeypatch.setattr(single_instance, "_MUTEX_NAME", f"VOCIX-Test-{uuid.uuid4()}")
    monkeypatch.setattr(single_instance, "_handle", None)
    assert single_instance.acquire()
    monkeypatch.setattr("vocix.main.subprocess.Popen", MagicMock(side_effect=OSError("kein Start")))
    app = VocixApp.__new__(VocixApp)
    app._overlay = MagicMock()
    app._quit = MagicMock()

    app.restart()

    app._quit.assert_not_called()
    assert single_instance._handle is not None
    app._overlay.show_temporary.assert_called_once()
    single_instance.release()
    assert single_instance._handle is None


_MAIN = """
    from vocix import main
    from vocix.stt import whisper_stt
    single_instance._MUTEX_NAME += f"-start-test-{os.getpid()}"

    def start(download, dialog=None):
        with patch.multiple("vocix.main", TrayApp=MagicMock(), AudioRecorder=MagicMock(), keyboard=MagicMock()), \\
                patch("vocix.main.updater.check_async"), patch("vocix.main.updater.finish_update") as finish, \\
                patch("vocix.main.native_dialog.show_error", dialog), \\
                patch.object(whisper_stt, "_download", download):
            main.main()
"""


def _run_main(tmp_path, body: str) -> subprocess.CompletedProcess:
    # Leerer Modellordner: Das eingestellte Modell muss heruntergeladen werden
    settings = f"import os\nos.environ['VOCIX_MODEL_DIR'] = {str(tmp_path / 'models')!r}\n"
    settings += "os.environ['VOCIX_WHISPER_ACCELERATION'] = 'cpu'\n"
    # Sonst fände VOCIX als Ersatz ein Modell im Projektordner
    settings += f"import vocix.stt.whisper_stt as w\nw.DEFAULT_MODEL_DIR = Path({str(tmp_path / 'models')!r})\n"
    return _run(tmp_path, settings + textwrap.dedent(_MAIN) + textwrap.dedent(body))


def test_quit_works_while_the_model_downloads(tmp_path):
    """huggingface_hub lädt in einem Thread-Pool, auf den Python beim Beenden wartet."""
    result = _run_main(tmp_path, """
        from concurrent.futures import ThreadPoolExecutor
        downloading = threading.Event()

        def download(name, folder, on_progress):
            on_progress(121_000_000, 484_000_000)
            with ThreadPoolExecutor() as pool:
                job = pool.submit(time.sleep, 50)
                downloading.set()
                job.result()

        def user():
            assert downloading.wait(20)
            assert main.TrayApp.return_value.start.called
            print("beenden", flush=True)
            main.TrayApp.call_args.kwargs["on_quit"]()

        threading.Thread(target=user, daemon=True).start()
        start(download)
        """)
    assert result.returncode == 0, result.stderr
    assert "beenden" in result.stdout.splitlines()


def test_start_without_any_model_ends_with_exit_code_1(tmp_path):
    """Daran erkennt der Update-Helfer, dass die neue Version nicht läuft."""
    result = _run_main(tmp_path, """
        def download(*_args):
            raise ConnectionError("offline")

        start(download, dialog=lambda title, text: print("Dialog", flush=True))
        """)
    assert result.returncode == 1, result.stderr
    assert "Dialog" in result.stdout.splitlines()


@pytest.mark.parametrize("after_cancel", [
    "pool = ThreadPoolExecutor(); pool.submit(time.sleep, 50).result()",  # Verbindung steht, nichts kommt an
    "complete.set()",  # Download wird noch fertig, bevor der Prozess endet
    "raise ConnectionError('getrennt')",
], ids=["hangs", "finishes", "fails"])
def test_cancelling_the_first_download_ends_vocix(tmp_path, after_cancel):
    """Nach „Abbrechen“ kommt nichts mehr: kein Start, keine Fehlermeldung."""
    result = _run_main(tmp_path, """
        from concurrent.futures import ThreadPoolExecutor
        complete = threading.Event()

        def load_model(*_args, **_kw):
            if not complete.is_set():
                raise RuntimeError("Unable to open file 'model.bin'")
            return MagicMock()

        def download(name, folder, on_progress):
            on_progress(121_000_000, 484_000_000)
            app = main.TrayApp.call_args.kwargs["on_quit"].__self__
            wait_for(lambda: app._overlay._setup_window)
            app._overlay._schedule(app._overlay._setup_window._button.invoke)
            wait_for(lambda: app._setup_cancelled)
            print("abgebrochen", flush=True)
            AFTER_CANCEL

        whisper_stt.WhisperModel = load_model
        main.VocixApp._finish_update = lambda _self: print("gestartet", flush=True)
        start(download, dialog=lambda *_: print("Dialog", flush=True))
        """.replace("AFTER_CANCEL", after_cancel))
    assert result.returncode == 0, result.stderr
    steps = [line for line in result.stdout.splitlines() if line in ("abgebrochen", "gestartet", "Dialog")]
    assert steps == ["abgebrochen"]
