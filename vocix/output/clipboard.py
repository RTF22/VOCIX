"""Zwischenablage mit allen Formaten sichern, durch Text ersetzen und wiederherstellen.

Direkt über die Win32-API: Reine Textbibliotheken verlieren Excel-Zellen,
formatierten Text, Bilder und kopierte Dateien.
"""
from __future__ import annotations

import ctypes
import logging
import time
from contextlib import contextmanager
from ctypes import wintypes
from typing import Iterator

logger = logging.getLogger(__name__)

CF_UNICODETEXT = 13

Items = list[tuple[int, bytes]]  # (Format, Inhalt) in der Reihenfolge der Zwischenablage

# Andere Programme (Passwortmanager, RDP, Clipboard-Verlauf) sperren die
# Zwischenablage oft nur kurz.
_OPEN_SECONDS = 2.0
_OPEN_RETRY_DELAY = 0.02

# Keine Speicherblöcke, sondern GDI-Handles oder nur dem Besitzer bekannt. Ein
# Bild liefert Windows zusätzlich als CF_DIB, das genügt.
_HANDLE_FORMATS = frozenset({2, 3, 9, 14, 0x80, *range(0x81, 0x90), *range(0x200, 0x400)})

# OLE-Verweise auf das Programm, aus dem kopiert wurde. Ohne dessen Datenobjekt
# sind sie wertlos, und ihr Abruf kann Office lange beschäftigen.
_OLE_FORMATS = frozenset({
    "DataObject", "Ole Private Data", "Link Source", "Link Source Descriptor", "ObjectLink", "OwnerLink",
    "Native", "Embed Source",
})

# https://learn.microsoft.com/windows/win32/dataxchg/clipboard-formats#cloud-clipboard-and-clipboard-history-formats
_NO_HISTORY = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")
_NO_MONITORING = "ExcludeClipboardContentFromMonitorProcessing"

_GMEM_MOVEABLE = 0x0002
_HWND_MESSAGE = -3

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _declare(function, restype, *argtypes) -> None:
    function.restype = restype
    function.argtypes = argtypes


_declare(_user32.CreateWindowExW, wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
         ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
         wintypes.HINSTANCE, wintypes.LPVOID)
_declare(_user32.DestroyWindow, wintypes.BOOL, wintypes.HWND)
_declare(_user32.OpenClipboard, wintypes.BOOL, wintypes.HWND)
_declare(_user32.CloseClipboard, wintypes.BOOL)
_declare(_user32.EmptyClipboard, wintypes.BOOL)
_declare(_user32.EnumClipboardFormats, wintypes.UINT, wintypes.UINT)
_declare(_user32.GetClipboardData, wintypes.HANDLE, wintypes.UINT)
_declare(_user32.SetClipboardData, wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
_declare(_user32.RegisterClipboardFormatW, wintypes.UINT, wintypes.LPCWSTR)
_declare(_user32.GetClipboardFormatNameW, ctypes.c_int, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int)
_declare(_kernel32.GlobalAlloc, wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
_declare(_kernel32.GlobalFree, wintypes.HGLOBAL, wintypes.HGLOBAL)
_declare(_kernel32.GlobalLock, wintypes.LPVOID, wintypes.HGLOBAL)
_declare(_kernel32.GlobalUnlock, wintypes.BOOL, wintypes.HGLOBAL)
_declare(_kernel32.GlobalSize, ctypes.c_size_t, wintypes.HGLOBAL)


class ClipboardError(RuntimeError):
    """Die Zwischenablage ist gesperrt oder nimmt den Inhalt nicht an."""


def replace_with_text(text: str) -> Items:
    """Ersetzt den Inhalt durch `text` und liefert den bisherigen für `restore`.

    Win+V-Verlauf, Cloud-Synchronisierung und Programme, die die Zwischenablage
    mitlesen, sollen den Text übergehen."""
    data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    with _opened():
        previous = _read()
        _write([(CF_UNICODETEXT, data), (format_id(_NO_MONITORING), bytes(4)), *_no_history_items()])
    return previous


def restore(items: Items) -> None:
    """Stellt einen Inhalt aus `replace_with_text` wieder her."""
    if items:
        # Im Verlauf steht er schon, seit der Nutzer ihn kopiert hat
        present = {fmt for fmt, _ in items}
        items = [*items, *(item for item in _no_history_items() if item[0] not in present)]
    with _opened():
        _write(items)


def format_id(name: str) -> int:
    return _user32.RegisterClipboardFormatW(name)


def _no_history_items() -> Items:
    return [(format_id(name), bytes(4)) for name in _NO_HISTORY]


@contextmanager
def _opened() -> Iterator[None]:
    # Ohne eigenes Fenster hätte die Zwischenablage nach EmptyClipboard keinen Besitzer
    owner = _user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None)
    try:
        deadline = time.monotonic() + _OPEN_SECONDS
        while not _user32.OpenClipboard(owner):
            if time.monotonic() > deadline:
                raise ClipboardError(f"OpenClipboard failed (error {ctypes.get_last_error()})")
            time.sleep(_OPEN_RETRY_DELAY)
        try:
            yield
        finally:
            _user32.CloseClipboard()
    finally:
        _user32.DestroyWindow(owner)


def _read() -> Items:
    items: Items = []
    fmt = 0
    while fmt := _user32.EnumClipboardFormats(fmt):
        if fmt in _HANDLE_FORMATS or _format_name(fmt) in _OLE_FORMATS:
            continue
        data = _read_format(fmt)
        if data is None:
            logger.debug("Clipboard format %d could not be saved", fmt)
        else:
            items.append((fmt, data))
    return items


def _format_name(fmt: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    _user32.GetClipboardFormatNameW(fmt, buffer, len(buffer))  # leer bei Standardformaten
    return buffer.value


def _read_format(fmt: int) -> bytes | None:
    handle = _user32.GetClipboardData(fmt)
    address = _kernel32.GlobalLock(handle) if handle else None
    if not address:
        return None
    try:
        return ctypes.string_at(address, _kernel32.GlobalSize(handle))
    finally:
        _kernel32.GlobalUnlock(handle)


def _write(items: Items) -> None:
    if not _user32.EmptyClipboard():
        raise ClipboardError(f"EmptyClipboard failed (error {ctypes.get_last_error()})")
    for fmt, data in items:
        handle = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, max(len(data), 1))
        address = _kernel32.GlobalLock(handle) if handle else None
        if not address:
            raise ClipboardError("out of memory")
        ctypes.memmove(address, data, len(data))
        _kernel32.GlobalUnlock(handle)
        if not _user32.SetClipboardData(fmt, handle):  # bei Erfolg gehört der Block Windows
            error = ctypes.get_last_error()
            _kernel32.GlobalFree(handle)
            raise ClipboardError(f"SetClipboardData failed (format {fmt}, error {error})")
