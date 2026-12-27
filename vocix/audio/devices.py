"""Mikrofone auflisten und öffnen.

PortAudio liest die Geräteliste nur bei seiner Initialisierung ein. Damit ein
später angestecktes Headset ohne Neustart funktioniert, vergleicht `open_input`
vor jeder Aufnahme den Stand von Windows (0,5 ms) und initialisiert PortAudio
nur nach einer Änderung neu (50 ms). Alle Streams müssen über `open_input` und
`close_input` laufen: Eine Neuinitialisierung risse offene Streams ab.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading

import sounddevice as sd

logger = logging.getLogger(__name__)

_MAX_NAME = 32  # MAXPNAMELEN: Windows kürzt Namen auf 31 Zeichen
_WAVE_MAPPER = 0xFFFFFFFF
_DRVM_MAPPER_PREFERRED_GET = 0x2015


class _WaveInCaps(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("vDriverVersion", ctypes.c_uint),
        ("szPname", ctypes.c_wchar * _MAX_NAME), ("dwFormats", ctypes.c_ulong),
        ("wChannels", ctypes.c_ushort), ("wReserved1", ctypes.c_ushort),
    ]


def _windows_state() -> tuple[tuple[str, ...], int | None]:
    """Namen aller Mikrofone und die Nummer des Windows-Standards."""
    if sys.platform != "win32":
        return (), None
    winmm = ctypes.WinDLL("winmm")
    found = []
    for index in range(winmm.waveInGetNumDevs()):
        caps = _WaveInCaps()
        if winmm.waveInGetDevCapsW(ctypes.c_size_t(index), ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            found.append(caps.szPname)
    default, flags = ctypes.c_ulong(), ctypes.c_ulong()
    failed = winmm.waveInMessage(ctypes.c_size_t(_WAVE_MAPPER), _DRVM_MAPPER_PREFERRED_GET,
                                 ctypes.byref(default), ctypes.byref(flags))
    return tuple(found), None if failed else default.value


_lock = threading.Lock()
_known = _windows_state()  # Stand, mit dem PortAudio zuletzt initialisiert wurde
_open_streams = 0


def names() -> tuple[str, ...]:
    """Derzeit angeschlossene Mikrofone, wie Windows sie nennt."""
    return _windows_state()[0]


def needs_reload() -> bool:
    """Hat sich die Geräteliste geändert und hält nur der Stream des Aufrufers
    PortAudio davon ab, sie neu einzulesen? Dann sollte er neu öffnen."""
    return _open_streams == 1 and _windows_state() != _known


def open_input(name: str, **options) -> tuple[sd.InputStream, bool]:
    """Startet einen Eingabestream auf dem Mikrofon `name`.

    Ohne Namen oder bei fehlendem Gerät dient das Standardmikrofon von Windows.
    Der zweite Wert sagt, ob es das verlangte Mikrofon ist. Wirft
    `sd.PortAudioError`, wenn sich keines öffnen lässt.
    """
    global _open_streams
    with _lock:
        state = _windows_state()
        if state != _known:
            _reload(state)
        try:
            result = _start(name, options)
        except sd.PortAudioError as e:
            logger.warning("Opening the microphone failed, reading the device list again: %s", e)
            if not _reload(state):
                raise
            result = _start(name, options)
        _open_streams += 1
        return result


def close_input(stream: sd.InputStream) -> None:
    global _open_streams
    with _lock:
        _open_streams -= 1
        try:
            stream.stop()
        except sd.PortAudioError as e:
            logger.warning("Stopping the stream failed: %s", e)  # etwa abgesteckt
        finally:
            stream.close()


def _start(name: str, options: dict) -> tuple[sd.InputStream, bool]:
    index = _find(name)
    stream = sd.InputStream(device=index, **options)
    try:
        stream.start()
    except Exception:
        stream.close()
        raise
    return stream, not name or index is not None


def _find(name: str) -> int | None:
    """PortAudio-Nummer des Mikrofons, None = Standard.

    Sucht nur in der ersten Host-API (MME). Sie rechnet jede Abtastrate um und
    nennt die Geräte wie `names()`.
    """
    if name:
        for index in sd.query_hostapis(0)["devices"]:
            device = sd.query_devices(index)
            if device["name"] == name and device["max_input_channels"] > 0:
                return index
    return None


def _reload(state) -> bool:
    global _known
    if _open_streams:
        return False
    logger.info("Audio devices changed: %s", ", ".join(state[0]) or "no microphone")
    _known = None  # Schlägt es fehl, versucht es die nächste Aufnahme erneut
    try:
        sd._terminate()
    except sd.PortAudioError:
        pass  # schon beendet, weil der letzte Versuch scheiterte
    sd._initialize()
    _known = state
    return True
