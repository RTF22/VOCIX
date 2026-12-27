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
    env = {**os.environ, "APPDATA": str(tmp_path), "PYTHONPATH": str(Path(vocix.__file__).parents[1])}
    return subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60)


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
