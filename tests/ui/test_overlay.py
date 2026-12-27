"""Tests für Anzeigedauer und Breite des Status-Overlays."""
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from vocix import i18n
from vocix.config import Config
from vocix.ui.overlay import StatusOverlay


@pytest.fixture
def overlay():
    """Overlay mit Fake-Root: `after(0, …)` läuft sofort, alles andere landet
    als (Verzögerung, Callback) in `timers`."""
    ov = StatusOverlay.__new__(StatusOverlay)
    ov._config = SimpleNamespace(overlay_display_seconds=1.5)
    ov._label = MagicMock()
    ov._meter_canvas = None
    ov._meter_active = False
    ov._message_id = 0
    ov._level_source = None
    ov.timers = []
    ov._root = MagicMock()
    ov._root.after = lambda ms, func: func() if ms == 0 else ov.timers.append((ms, func))
    return ov


def test_message_hides_after_configured_time(overlay):
    overlay.show_temporary("bereit")
    [(delay, hide)] = overlay.timers
    assert delay == 1500
    hide()
    overlay._root.withdraw.assert_called_once()


def test_older_timer_does_not_hide_newer_message(overlay):
    overlay.show_temporary("bereit")
    overlay.show_temporary("Hotkey ersetzt", "error", seconds=8.0)
    (_, hide_first), (delay, hide_second) = overlay.timers
    assert delay == 8000
    hide_first()
    overlay._root.withdraw.assert_not_called()
    hide_second()
    overlay._root.withdraw.assert_called_once()


@pytest.mark.parametrize("language", ["de", "en"])
def test_every_message_fits_on_the_screen(language):
    """Das Fenster beginnt 300 px vor dem rechten Bildschirmrand."""
    texts = json.loads((Path(i18n.__file__).parent / "locales" / f"{language}.json").read_text(encoding="utf-8"))
    messages = {key: re.sub(r"{\w+}", "large-v3-turbo", text) for key, text in texts.items()
                if key.startswith(("overlay.", "toast."))}
    assert len(messages) > 20
    too_wide, measured = {}, threading.Event()
    overlay = StatusOverlay(Config())

    def measure():
        for key, text in messages.items():
            overlay._label.configure(text=text)
            overlay._root.update_idletasks()
            if overlay._root.winfo_reqwidth() > 300:
                too_wide[key] = overlay._root.winfo_reqwidth()
        measured.set()

    overlay._schedule(measure)
    assert measured.wait(10)
    overlay.destroy()
    assert too_wide == {}


def test_recording_display_returns_after_a_message(overlay):
    """Moduswechsel bei gehaltener Taste: Die Aufnahme läuft weiter."""
    recording = [True]
    overlay.set_level_source(None, is_recording=lambda: recording[0])
    overlay.show("Aufnahme…", "recording", badge="→ EN")
    overlay.show_temporary("Modus: Business")
    overlay.timers.pop()[1]()
    assert overlay._label.configure.call_args.kwargs["text"] == "Aufnahme…   → EN"
    overlay._root.withdraw.assert_not_called()

    recording[0] = False
    overlay.show_temporary("Eingefügt")
    overlay.timers.pop()[1]()
    overlay._root.withdraw.assert_called_once()
