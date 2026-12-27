"""Tests für die Anzeigedauer im Status-Overlay — ohne echtes Fenster."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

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
