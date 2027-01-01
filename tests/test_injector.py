"""TextInjector gegen eine nachgebildete Zwischenablage — ohne die echte anzufassen.

Die echte Windows-Schnittstelle prüft test_clipboard.py.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from vocix import i18n
from vocix.config import Config
from vocix.output import injector as module
from vocix.output import window
from vocix.output.clipboard import ClipboardError
from vocix.output.injector import InsertBlocked, TextInjector

EDITOR, TERMINAL = 100, 200


@pytest.fixture
def desktop(monkeypatch):
    """Zwischenablage, Vordergrundfenster und was wo eingefügt wurde."""
    state = SimpleNamespace(content="vorheriger Inhalt", foreground=EDITOR, elevated=set(), pasted=[], sleeps=[],
                            locked=False)

    def replace_with_text(text):
        if state.locked:
            raise ClipboardError("gesperrt")
        previous, state.content = state.content, text
        return previous

    def restore(previous):
        if state.locked:
            raise ClipboardError("gesperrt")
        state.content = previous

    monkeypatch.setattr(module.clipboard, "replace_with_text", replace_with_text)
    monkeypatch.setattr(module.clipboard, "restore", restore)
    monkeypatch.setattr(module.window, "foreground", lambda: state.foreground)
    monkeypatch.setattr(module.window, "accepts_input", lambda hwnd: hwnd not in state.elevated)
    monkeypatch.setattr(module.keyboard, "send", lambda _keys: state.pasted.append((state.foreground, state.content)))
    monkeypatch.setattr(module.time, "sleep", state.sleeps.append)
    return state


def test_inserts_and_restores_clipboard(desktop):
    injector = TextInjector(Config())
    injector.remember_target()
    injector.inject("Hallo")
    assert desktop.pasted == [(EDITOR, "Hallo")]
    assert desktop.content == "vorheriger Inhalt"


def _assert_blocked(desktop, injector, word: str) -> None:
    previous = i18n.get_language()
    i18n.set_language("de")
    try:
        with pytest.raises(InsertBlocked) as error:
            injector.inject("rm -rf build\n")
        message = i18n.t(error.value.message_key)
    finally:
        i18n.set_language(previous)
    assert desktop.pasted == []
    assert desktop.content == "rm -rf build\n"  # zum Einfügen von Hand
    assert word in message and "Strg+V" in message


def test_nothing_is_inserted_after_a_window_change(desktop):
    injector = TextInjector(Config())
    injector.remember_target()
    desktop.foreground = TERMINAL
    _assert_blocked(desktop, injector, "Fenster")


def test_window_change_just_before_pasting_counts(desktop, monkeypatch):
    """Geprüft wird nach der Wartezeit für die Zwischenablage, nicht davor."""
    injector = TextInjector(Config())
    injector.remember_target()
    monkeypatch.setattr(module.time, "sleep", lambda _s: setattr(desktop, "foreground", TERMINAL))
    _assert_blocked(desktop, injector, "Fenster")


def test_window_with_admin_rights_is_reported(desktop):
    injector = TextInjector(Config())
    injector.remember_target()
    desktop.elevated.add(EDITOR)
    _assert_blocked(desktop, injector, "Administratorrechten")


def test_unknown_target_does_not_prevent_inserting(desktop):
    """Während eines Fensterwechsels nennt Windows kurz kein Vordergrundfenster."""
    injector = TextInjector(Config())
    desktop.foreground = 0
    injector.remember_target()
    desktop.foreground = EDITOR
    injector.inject("Hallo")
    assert desktop.pasted == [(EDITOR, "Hallo")]


def test_locked_clipboard_raises_and_sends_no_paste(desktop):
    """Ohne den neuen Text würde Strg+V den alten Inhalt einfügen."""
    desktop.locked = True
    with pytest.raises(ClipboardError):
        TextInjector(Config()).inject("Hallo")
    assert desktop.pasted == []


def test_lock_while_restoring_is_no_error(desktop, monkeypatch):
    monkeypatch.setattr(module.keyboard, "send", lambda _keys: setattr(desktop, "locked", True))
    TextInjector(Config()).inject("Hallo")  # Text ist eingefügt


def test_delays_follow_the_settings_live(desktop):
    config = Config(rdp_mode=True)
    injector = TextInjector(config)
    injector.inject("Hallo")
    assert desktop.sleeps == pytest.approx([0.2, 0.401, 0.2])

    desktop.sleeps.clear()
    config.rdp_mode = False
    injector.inject("Hallo")
    assert desktop.sleeps == pytest.approx([0.05, 0.101, 0.05])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_only_rejected_messages_count_as_admin_window(monkeypatch):
    assert window.accepts_input(0x7FFFFFF0)  # Fenster gibt es nicht mehr: kein Rechteproblem

    def denied(*_args):
        window.ctypes.set_last_error(5)
        return 0

    monkeypatch.setattr(window, "_user32", SimpleNamespace(PostMessageW=denied))
    assert not window.accepts_input(1)
