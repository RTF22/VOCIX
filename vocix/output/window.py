"""Das Fenster, in das eingefügt wird."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

_ERROR_ACCESS_DENIED = 5

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]

# Eigens registriert, daher kennt und beachtet sie kein Programm
_PROBE = _user32.RegisterWindowMessageW("VOCIX_INPUT_CHECK")


def foreground() -> int:
    """Handle des Vordergrundfensters, 0 wenn es gerade keines gibt."""
    return _user32.GetForegroundWindow() or 0


def accepts_input(hwnd: int) -> bool:
    """False, wenn das Fenster mit höheren Rechten läuft als VOCIX.

    Windows verwirft simulierte Tastendrücke dorthin ohne Fehlermeldung (UIPI).
    Nachrichten unterliegen derselben Regel, melden es aber."""
    return bool(_user32.PostMessageW(hwnd, _PROBE, 0, 0)) or ctypes.get_last_error() != _ERROR_ACCESS_DENIED
