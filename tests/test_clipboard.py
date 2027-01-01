"""Sichern, Ersetzen und Wiederherstellen der Zwischenablage mit der echten Windows-Schnittstelle.

Jeder Ablauf läuft in einem eigenen Prozess mit eigener „Window Station“. Die
hat eine eigene Zwischenablage, die des Nutzers bleibt also unberührt.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows")

_PRELUDE = '''
import ctypes, struct, threading, time
from ctypes import wintypes
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.CreateWindowStationW.restype = user32.CreateDesktopW.restype = wintypes.HANDLE
station = user32.CreateWindowStationW(None, 0, 0x37F, None)
assert station and user32.SetProcessWindowStation(wintypes.HANDLE(station))
desktop = user32.CreateDesktopW("vocix-test", None, None, 0, 0x1FF, None)
assert desktop and user32.SetThreadDesktop(wintypes.HANDLE(desktop))

from vocix.output import clipboard
from vocix.output.clipboard import CF_UNICODETEXT, format_id

def put(items):
    """Wie ein fremdes Programm: legt [(Format, Bytes)] in die Zwischenablage."""
    with clipboard._opened():
        clipboard._write(items)

def content():
    with clipboard._opened():
        return dict(clipboard._read())

def text():
    return content()[CF_UNICODETEXT].decode("utf-16-le").rstrip("\\0")

put([])  # Windows gibt je Anmeldung dieselbe Station heraus, samt Inhalt des vorigen Tests
HTML, RTF, CF_DIB, CF_HDROP = format_id("HTML Format"), format_id("Rich Text Format"), 8, 15
DIB = struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 24, 0, 8, 0, 0, 0, 0) + b"\\1\\2\\3\\4\\5\\6\\0\\0"
FILES = struct.pack("<IiiII", 20, 0, 0, 0, 1) + "C:\\\\a.txt\\0\\0".encode("utf-16-le")
'''


def _run(body: str) -> None:
    result = subprocess.run([sys.executable, "-c", _PRELUDE + textwrap.dedent(body)], capture_output=True,
                            text=True, timeout=30, cwd=Path(__file__).resolve().parent.parent)
    assert result.returncode == 0, result.stderr


def test_all_formats_come_back():
    """Zellen aus Excel, formatierter Text, Bilder und kopierte Dateien."""
    _run('''
        before = [(HTML, b"<b>fett</b>"), (RTF, rb"{\\rtf1 fett}"), (CF_DIB, DIB), (CF_HDROP, FILES),
                  (CF_UNICODETEXT, "fett\\0".encode("utf-16-le"))]
        put(before)
        previous = clipboard.replace_with_text("Diktat mit Ä und 😀")
        assert text() == "Diktat mit Ä und 😀"
        assert HTML not in content() and CF_HDROP not in content()
        clipboard.restore(previous)
        after = content()
        for fmt, data in before:
            assert after[fmt][:len(data)] == data, fmt
    ''')


def test_dictation_stays_out_of_history_and_cloud():
    _run('''
        clipboard.replace_with_text("geheim")
        now = content()
        assert format_id("ExcludeClipboardContentFromMonitorProcessing") in now
        for name in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
            assert now[format_id(name)][:4] == bytes(4), name
    ''')


def test_restored_content_is_not_a_second_history_entry():
    _run('''
        put([(CF_UNICODETEXT, "kopiert\\0".encode("utf-16-le"))])
        clipboard.restore(clipboard.replace_with_text("Diktat"))
        assert text() == "kopiert"
        assert content()[format_id("CanIncludeInClipboardHistory")][:4] == bytes(4)
    ''')


def test_empty_clipboard_is_empty_again():
    _run('''
        clipboard.restore(clipboard.replace_with_text("Diktat"))
        assert content() == {}
    ''')


_LOCK = '''
    def lock(seconds, ready):
        user32.SetThreadDesktop(wintypes.HANDLE(desktop))
        with clipboard._opened():
            ready.set()
            time.sleep(seconds)

    def locked(seconds):
        ready = threading.Event()
        threading.Thread(target=lock, args=(seconds, ready), daemon=True).start()
        assert ready.wait(5)
'''


def test_briefly_locked_clipboard_is_waited_for():
    _run(textwrap.dedent(_LOCK) + textwrap.dedent('''
        put([(CF_UNICODETEXT, "kopiert\\0".encode("utf-16-le"))])
        locked(0.5)
        previous = clipboard.replace_with_text("Diktat")
        assert text() == "Diktat"
        locked(0.5)
        clipboard.restore(previous)
        assert text() == "kopiert"
    '''))


def test_permanently_locked_clipboard_raises():
    _run(textwrap.dedent(_LOCK) + textwrap.dedent('''
        locked(20)
        start = time.monotonic()
        try:
            clipboard.replace_with_text("Diktat")
        except clipboard.ClipboardError:
            assert 1 < time.monotonic() - start < 5
        else:
            raise AssertionError("kein Fehler")
    '''))
