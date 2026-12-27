"""TextInjector gegen eine nachgebildete Zwischenablage — ohne die echte anzufassen."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from vocix.config import Config
from vocix.output import injector as module
from vocix.output.injector import TextInjector


class _Clipboard:
    """Zwischenablage, die bei den ersten `locked` Zugriffen gesperrt ist."""

    def __init__(self, content: str):
        self.content = content
        self.locked = 0
        self.pasted: list[str] = []

    def _access(self) -> None:
        if self.locked:
            self.locked -= 1
            raise module.pyperclip.PyperclipException("OpenClipboard failed")

    def copy(self, text: str) -> None:
        self._access()
        self.content = text

    def paste(self) -> str:
        self._access()
        return self.content


@pytest.fixture
def clipboard(monkeypatch):
    clip = _Clipboard("vorheriger Inhalt")
    monkeypatch.setattr(module.pyperclip, "copy", clip.copy)
    monkeypatch.setattr(module.pyperclip, "paste", clip.paste)
    monkeypatch.setattr(module.keyboard, "send", lambda _keys: clip.pasted.append(clip.content))
    clip.sleeps = []
    monkeypatch.setattr(module.time, "sleep", clip.sleeps.append)
    user32 = SimpleNamespace(IsClipboardFormatAvailable=lambda _f: 1, CountClipboardFormats=lambda: 1)
    monkeypatch.setattr(module.ctypes, "windll", SimpleNamespace(user32=user32))
    return clip


def test_inserts_and_restores_clipboard(clipboard):
    TextInjector(Config()).inject("Hallo")
    assert clipboard.pasted == ["Hallo"]
    assert clipboard.content == "vorheriger Inhalt"


def test_briefly_locked_clipboard_is_retried(clipboard):
    injector = TextInjector(Config())
    original_paste = clipboard.paste

    def paste_then_lock():
        value = original_paste()
        clipboard.locked = 2
        return value

    module.pyperclip.paste = paste_then_lock  # vom monkeypatch der Fixture zurückgesetzt
    injector.inject("Hallo")
    assert clipboard.pasted == ["Hallo"]
    assert clipboard.content == "vorheriger Inhalt"


def test_lock_while_reading_does_not_lose_previous_content(clipboard):
    clipboard.locked = 1
    TextInjector(Config()).inject("Hallo")
    assert clipboard.pasted == ["Hallo"]
    assert clipboard.content == "vorheriger Inhalt"


def test_permanently_locked_clipboard_raises_and_sends_no_paste(clipboard):
    """Ohne den neuen Text würde Strg+V den alten Inhalt einfügen."""
    clipboard.locked = 1000
    with pytest.raises(module.pyperclip.PyperclipException):
        TextInjector(Config()).inject("Hallo")
    assert clipboard.pasted == []


def test_delays_follow_the_settings_live(clipboard):
    config = Config(rdp_mode=True)
    injector = TextInjector(config)
    injector.inject("Hallo")
    assert clipboard.sleeps == pytest.approx([0.2, 0.401, 0.2])

    clipboard.sleeps.clear()
    config.rdp_mode = False
    injector.inject("Hallo")
    assert clipboard.sleeps == pytest.approx([0.05, 0.101, 0.05])
