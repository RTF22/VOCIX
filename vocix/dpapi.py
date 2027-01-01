"""Verschlüsselt kurze Geheimnisse mit Windows DPAPI.

Den Schlüssel verwaltet Windows je Benutzerkonto: Wer die Datei kopiert, kann
mit dem Inhalt auf einem anderen Rechner oder unter einem anderen Konto nichts
anfangen. Gegen Programme, die unter demselben Konto laufen, schützt das nicht.
"""
from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

PREFIX = "dpapi:"

_UI_FORBIDDEN = 0x1


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _call(name: str, data: bytes) -> bytes:
    """Ruft CryptProtectData oder CryptUnprotectData auf. Wirft OSError."""
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    function = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    function.restype = wintypes.BOOL
    function.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not function(ctypes.byref(source), None, None, None, None, _UI_FORBIDDEN, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(result.data)


def is_protected(value: str) -> bool:
    return value.startswith(PREFIX)


def protect(secret: str) -> str:
    """Liefert den verschlüsselten Text mit `PREFIX`. Wirft OSError."""
    return PREFIX + base64.b64encode(_call("CryptProtectData", secret.encode("utf-8"))).decode("ascii")


def unprotect(value: str) -> str:
    """Gegenstück zu `protect`. Wirft OSError oder ValueError."""
    return _call("CryptUnprotectData", base64.b64decode(value.removeprefix(PREFIX), validate=True)).decode("utf-8")
