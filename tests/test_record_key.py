"""Aufnahmetaste: Tastenwiederholung, laufende Verarbeitung und Höchstdauer."""
from __future__ import annotations

import threading
from unittest.mock import MagicMock

import numpy as np
import pytest

from vocix import i18n
from vocix.config import Config
from vocix.i18n import t
from vocix.main import VocixApp
from vocix.processing.clean import CleanProcessor


class FakeRecorder:
    def __init__(self):
        self.is_recording = False
        self.uses_replacement = False
        self.started = 0

    def start(self):
        self.is_recording = True
        self.started += 1

    def stop(self):
        self.is_recording = False
        return np.zeros(16000, dtype=np.float32)


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("vocix.main.time.monotonic", lambda: now[0])
    return now


@pytest.fixture
def app(clock):
    previous = i18n.get_language()
    i18n.set_language("de")
    app = VocixApp.__new__(VocixApp)
    app._config = Config(language="de")
    app._recorder = FakeRecorder()
    app._stt = MagicMock()
    app._stt.transcribe.return_value = "Wir treffen uns um zehn."
    app._snippets = MagicMock()
    app._snippets.expand.side_effect = lambda text: text
    for name in ("_overlay", "_tray", "_injector", "_history", "_stats"):
        setattr(app, name, MagicMock())
    app._state_lock = threading.Lock()
    app._processing = False
    app._current_mode = "clean"
    app._processors = {"clean": CleanProcessor(app._config)}
    yield app
    i18n.set_language(previous)


def _shown(app) -> list[str]:
    """Alle Overlay-Texte in der Reihenfolge ihrer Anzeige."""
    return [c.args[0] for c in app._overlay.method_calls if c[0] in ("show", "show_temporary")]


def _hold(app, clock, seconds: float) -> None:
    """Windows wiederholt den Tastendruck, solange die Taste gehalten wird."""
    for _ in range(round(seconds / 0.05)):
        clock[0] += 0.05
        app._on_record_key_down()


def _wait_until_idle(app) -> None:
    for thread in threading.enumerate():
        if thread.name == "Pipeline":
            thread.join(5)
    assert not app._processing


def test_press_while_busy_is_reported_once(app, clock):
    app._processing = True
    app._on_record_key_down()
    _hold(app, clock, 1)
    assert _shown(app) == [t("overlay.busy")]
    assert app._recorder.started == 0

    app._on_record_key_up()
    clock[0] += 0.1
    app._on_record_key_down()
    assert _shown(app) == [t("overlay.busy")] * 2


def test_press_during_the_first_download_shows_nothing_extra(app, clock):
    """Der Stand steht schon im Fenster, und nichts blendete das Overlay wieder aus."""
    app._stt = None
    app._loading_text = "Lade Modell…"
    app._setup_open = True
    app._on_record_key_down()
    _hold(app, clock, 1)
    app._on_record_key_up()
    assert _shown(app) == [] and app._recorder.started == 0


def test_press_while_the_model_loads_shows_the_state(app, clock):
    app._stt = None
    app._loading_text = "Lade Modell… 42 %"
    app._on_record_key_down()
    _hold(app, clock, 1)
    app._on_record_key_up()
    assert _shown(app) == ["Lade Modell… 42 %"]
    assert app._recorder.started == 0


def test_result_replaces_the_busy_message(app, clock):
    """Sonst bliebe „Noch beschäftigt“ nach dem Einfügen stehen."""
    pressed = []

    def press(*_args):
        app._on_record_key_down()
        pressed.append(1)

    app._stats.record.side_effect = press  # letzter Schritt der Verarbeitung
    app._processing = True
    app._process_pipeline("clean")
    assert pressed and _shown(app)[-1] == t("overlay.inserted")


def test_target_window_is_the_one_at_the_end_of_recording(app, clock):
    app._on_record_key_down()
    app._injector.remember_target.assert_not_called()
    app._on_record_key_up()
    app._injector.remember_target.assert_called_once()
    _wait_until_idle(app)


def test_limit_inserts_what_was_said_and_says_so(app, clock):
    app._on_record_key_down()
    app._on_record_limit()
    _wait_until_idle(app)
    app._injector.inject.assert_called_once_with("Wir treffen uns um zehn.")
    last = _shown(app)[-1]
    assert "10 Minuten" in last and t("overlay.inserted") in last


def test_held_key_does_not_start_again_after_the_limit(app, clock):
    app._on_record_key_down()
    app._on_record_limit()
    _wait_until_idle(app)
    _hold(app, clock, 5)
    assert app._recorder.started == 1
    app._on_record_key_up()
    app._on_record_key_down()
    assert app._recorder.started == 2


def test_lost_release_does_not_block_the_next_press(app, clock):
    """Der Sperrbildschirm verschluckt das Loslassen."""
    app._on_record_key_down()
    app._on_record_limit()
    _wait_until_idle(app)
    clock[0] += 60
    app._on_record_key_down()
    assert app._recorder.started == 2


def test_normal_dictation(app, clock):
    app._on_record_key_down()
    _hold(app, clock, 2)
    app._on_record_key_up()
    _wait_until_idle(app)
    assert app._recorder.started == 1
    assert _shown(app)[0] == t("overlay.recording")
    assert _shown(app)[-1] == t("overlay.inserted")


def test_replacement_microphone_is_mentioned(app, clock):
    app._recorder.uses_replacement = True
    app._on_record_key_down()
    assert _shown(app) == [t("overlay.recording_default_mic")]


def test_record_key_is_bound(app, clock, monkeypatch):
    bound = {}
    keyboard = MagicMock()
    keyboard.on_press_key.side_effect = lambda key, callback, **_k: bound.update(down=callback)
    keyboard.on_release_key.side_effect = lambda key, callback, **_k: bound.update(up=callback)
    monkeypatch.setattr("vocix.main.keyboard", keyboard)
    app._register_hotkeys()
    bound["down"](None)
    assert app._recorder.is_recording
    bound["up"](None)
    _wait_until_idle(app)
    app._injector.inject.assert_called_once()


def test_held_key_does_not_retry_a_failed_microphone(app, clock):
    """Jeder Versuch liest die Geräteliste neu ein, das kostet Zeit."""
    def fail():
        app._recorder.started += 1
        raise RuntimeError("Mikrofon nicht verfügbar")

    app._recorder.start = fail
    app._on_record_key_down()
    _hold(app, clock, 2)
    assert app._recorder.started == 1
    app._on_record_key_up()
    app._on_record_key_down()
    assert app._recorder.started == 2
