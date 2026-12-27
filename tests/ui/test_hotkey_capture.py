import tkinter as tk
from types import SimpleNamespace

import keyboard
import pytest

from vocix.ui.hotkey_capture import HotkeyCaptureDialog, keysym_to_hotkey, format_hotkey


def test_keysym_to_hotkey_single_key():
    assert keysym_to_hotkey("Pause", set()) == "pause"
    assert keysym_to_hotkey("F9", set()) == "f9"
    assert keysym_to_hotkey("Scroll_Lock", set()) == "scroll lock"


def test_keysym_to_hotkey_with_modifiers():
    assert keysym_to_hotkey("1", {"ctrl", "shift"}) == "ctrl+shift+1"
    assert keysym_to_hotkey("F4", {"alt"}) == "alt+f4"


def test_keysym_to_hotkey_ignores_pure_modifier():
    assert keysym_to_hotkey("Control_L", set()) is None
    assert keysym_to_hotkey("Shift_R", set()) is None


def test_format_hotkey_human_readable():
    assert format_hotkey("ctrl+shift+1") == "Ctrl+Shift+1"
    assert format_hotkey("pause") == "Pause"


@pytest.mark.parametrize("keysym, expected", [
    ("KP_1", "1"), ("KP_Add", "plus"), ("KP_Subtract", "-"), ("KP_Multiply", "*"),
    ("KP_Divide", "/"), ("KP_Decimal", "decimal"), ("KP_Enter", "enter"),
    ("KP_End", "end"), ("KP_Next", "page down"), ("minus", "-"),
])
def test_keysym_to_hotkey_translates_names_unknown_to_keyboard(keysym, expected):
    assert keysym_to_hotkey(keysym, set()) == expected
    assert keyboard.key_to_scan_codes(expected)


def test_keysym_to_hotkey_ignores_windows_key():
    assert keysym_to_hotkey("Win_L", set()) is None


@pytest.fixture(scope="module")
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("Kein Display verfuegbar")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def capture(root):
    """Öffnet den Dialog, liefert (dialog, results). Tasten kommen als Fake-Event."""
    results = []

    def open_dialog(allow_combos):
        return HotkeyCaptureDialog(root, allow_combos=allow_combos, on_result=results.append), results

    return open_dialog


def _key(keysym, state=0):
    return SimpleNamespace(keysym=keysym, state=state)


# Tk unter Windows: Mod1 (0x8) = NumLock, Alt = 0x20000
_NUMLOCK, _ALT, _CTRL = 0x0008, 0x20000, 0x0004


@pytest.mark.parametrize("keysym", ["Multi_key", "??", "XF86AudioPlay"])
def test_capture_rejects_keys_that_cannot_be_bound(capture, keysym):
    dlg, results = capture(allow_combos=True)
    dlg._on_key(_key(keysym))
    assert results == []
    assert dlg._error_var.get() != ""
    dlg._on_key(_key("F9"))  # Dialog bleibt offen, nächster Versuch zählt
    assert results == ["f9"]


def test_capture_rejects_combo_for_ptt(capture):
    dlg, results = capture(allow_combos=False)
    dlg._on_key(_key("F9", _CTRL))
    assert results == []
    assert "ctrl+f9" in dlg._error_var.get()


def test_capture_numlock_is_not_alt(capture):
    dlg, results = capture(allow_combos=False)
    dlg._on_key(_key("KP_1", _NUMLOCK))
    assert results == ["1"]


def test_capture_detects_alt(capture):
    dlg, results = capture(allow_combos=True)
    dlg._on_key(_key("1", _CTRL | _ALT | _NUMLOCK))
    assert results == ["ctrl+alt+1"]
