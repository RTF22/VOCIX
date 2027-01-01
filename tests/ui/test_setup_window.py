"""Fenster für den ersten Start: Fortschritt, Abbrechen, kurze Anleitung."""
import tkinter as tk
from tkinter import ttk
from unittest.mock import MagicMock

import pytest

from vocix import i18n
from vocix.ui.overlay import StatusOverlay
from vocix.ui.setup_window import SetupWindow


@pytest.fixture(autouse=True)
def german():
    previous = i18n.get_language()
    i18n.set_language("de")
    yield
    i18n.set_language(previous)


@pytest.fixture
def cancelled():
    return []


class _Driver:
    """Bedient das Fenster wie ein Nutzer und liest, was darauf steht."""

    def __init__(self, root, cancelled):
        self.win = tk.Toplevel(root)
        self.setup = SetupWindow(self.win, on_cancel=lambda: cancelled.append(True))
        self.win.update()

    def _widgets(self, kind):
        def walk(w):
            for child in w.winfo_children():
                yield child
                yield from walk(child)
        return [w for w in walk(self.win) if isinstance(w, kind) and w.winfo_ismapped()]

    def text(self):
        self.win.update()
        return "\n".join(str(w.cget("text")) for w in self._widgets(tk.Label))

    def bar(self):
        self.win.update()
        bars = self._widgets(ttk.Progressbar)
        return bars[0] if bars else None

    def trigger(self, how):
        if not self.exists():
            return
        if how == "button":
            for button in self._widgets(tk.Button):
                button.invoke()
        elif how == "close":
            self.win.tk.call(self.win.protocol("WM_DELETE_WINDOW"))
        else:
            self.win.focus_force()
            self.win.update()
            self.win.event_generate({"escape": "<Escape>", "return": "<Return>"}[how])
        if self.exists():
            self.win.update()

    def exists(self):
        return bool(self.win.winfo_exists())


@pytest.fixture
def window(root, cancelled):
    driver = _Driver(root, cancelled)
    yield driver
    if driver.exists():
        driver.win.destroy()


def test_progress_shows_percent_and_megabytes(window):
    window.setup.set_progress(232_000_000, 484_000_000)
    assert "48 %" in window.text()
    assert "232 von 484 MB" in window.text()
    assert float(window.bar()["value"]) == pytest.approx(232 / 484 * 100)


def test_hundred_percent_only_when_complete(window):
    window.setup.set_progress(483_900_000, 484_000_000)
    assert "99 %" in window.text()
    window.setup.set_progress(484_000_000, 484_000_000)
    assert "100 %" in window.text()


def test_unknown_size_shows_no_percent(window):
    window.setup.set_progress(0, 0)
    assert "%" not in window.text()
    assert str(window.bar()["mode"]) == "indeterminate"


@pytest.mark.parametrize("how", ["button", "close", "escape"])
def test_cancel_reports_once_and_says_that_it_resumes(window, cancelled, how):
    window.trigger(how)
    window.trigger(how)
    assert cancelled == [True]
    assert "Beim nächsten Start geht der Download weiter" in window.text()


def test_late_progress_does_not_replace_the_cancel_message(window):
    window.trigger("button")
    window.setup.set_progress(1_000_000, 2_000_000)
    window.setup.show_preparing()
    window.setup.show_ready("pause")
    assert "wird beendet" in window.text() and "%" not in window.text()


def test_enter_does_not_cancel_a_running_download(window, cancelled):
    window.trigger("return")
    assert cancelled == []


@pytest.mark.parametrize("how", ["button", "close", "escape", "return"])
def test_no_cancelling_while_preparing(window, cancelled, how):
    window.setup.show_preparing()
    assert "wird vorbereitet" in window.text()
    window.trigger(how)
    assert cancelled == [] and window.exists()


@pytest.mark.parametrize("how", ["button", "close", "escape", "return"])
def test_closing_the_ready_page_only_closes_the_window(window, cancelled, how):
    window.setup.show_preparing()
    window.setup.show_ready("scroll lock")
    assert "VOCIX ist bereit" in window.text() and "„Scroll Lock“" in window.text()
    assert window.bar() is None
    window.trigger(how)
    assert cancelled == [] and not window.exists()


def test_ready_page_brings_back_a_minimized_window(window):
    """Wer den Download wegklickt, erfährt sonst nicht, dass VOCIX bereit ist."""
    window.win.iconify()
    window.win.update()
    window.setup.show_preparing()
    assert window.win.state() == "iconic"
    window.setup.show_ready("pause")
    window.win.update()
    assert window.win.state() == "normal"
    assert not window.win.attributes("-topmost")


def test_calls_after_closing_are_harmless(window):
    window.setup.close()
    window.setup.set_progress(1, 2)
    window.setup.show_ready("pause")
    window.setup.close()


def test_long_texts_keep_the_window_on_small_screens(window):
    window.setup.show_ready("ctrl+shift+scroll lock")
    window.win.update()
    assert window.win.winfo_reqwidth() <= 560 and window.win.winfo_reqheight() <= 360


# ---- Anbindung an das Overlay --------------------------------------------

@pytest.fixture
def overlay(root):
    ov = StatusOverlay.__new__(StatusOverlay)
    ov._root = root
    ov._label = MagicMock()
    ov._meter_canvas = None
    ov._meter_active = False
    ov._message_id = 0
    ov._schedule = lambda func: func()
    return ov


def test_overlay_drives_the_window(overlay, root, cancelled):
    overlay.open_setup(lambda: cancelled.append(True))
    root.update()
    win = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
    assert not win.attributes("-topmost"), "stört sonst bei langen Downloads"
    overlay.setup_progress(1_000_000, 2_000_000)
    overlay.setup_preparing()
    overlay.setup_ready("pause")
    overlay.close_setup()
    assert not win.winfo_exists() and cancelled == []


def test_overlay_without_setup_window_ignores_the_calls(overlay, root):
    overlay.setup_progress(1, 2)
    overlay.setup_preparing()
    overlay.setup_ready("pause")
    overlay.close_setup()
    assert not [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
